"""Run this chapter's playbooks, sender, receiver and listener with no Microsoft 365 tenant.

Teams is played by a mockpack server (the ``msgraph-teams`` pack). Everything else is the code of
this project, unchanged:

* ``listener.sender`` posts each pending question as an Adaptive Card,
* a person answers it in the mock's Teams portal (or posts ``@FortiSOAR Lab Bot status INC-7001``),
* ``receiver`` validates the signed token of what the mock sends back, and queues it,
* ``listener.poller`` resumes the run, rewrites the card in place and replies.

FortiSOAR is either a real one (``--fsr``: start the playbooks there as usual) or, by default,
a stand-in in this process that walks the playbooks of the chapter's own export: their questions,
their decisions and their Teams lookups.

    pip install -r requirements.txt jinja2
    python tools/offline_demo.py --mock http://127.0.0.1:8765/msgraph-teams --channel SOC/Incidents

Then open the mock's portal, for example http://127.0.0.1:8765/portal/msgraph-teams.

To leave it running beside the mock, give each flow its channel and start finished flows again:

    python tools/offline_demo.py --mock ... --repeat --flow soc=SOC/Incidents --flow noc=NOC/Incidents

It then leaves the answers to a real FortiSOAR's cards for the listener of that FortiSOAR. Give that one a channel
of its own with ``--channel``, and name the same channel here with ``--leave``.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Generator, Iterator
from urllib.parse import urlsplit

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from listener.cardmap import CardMap  # noqa: E402
from listener.commands import CommandHandler  # noqa: E402
from listener.dedupe import DedupeStore  # noqa: E402
from listener.features import Mention  # noqa: E402
from listener.poller import Listener  # noqa: E402
from listener.replies import BotConnectorClient  # noqa: E402
from listener.resume import PlaybookResumer  # noqa: E402
from listener.sender import DeliveryOptions, SentStore, send_pending  # noqa: E402
from listener.token import ReplyTokenProvider  # noqa: E402
from receiver.app import create_app  # noqa: E402
from receiver.jwks import StaticJWKSKeySource  # noqa: E402
from receiver.jwt_validator import BotFrameworkJwtValidator, JwtValidatorConfig  # noqa: E402
from receiver.queueing import InMemoryQueueSink  # noqa: E402

EXPORT = (REPO.parents[1] / "content" / "chapter-10-microsoft-teams" / "01-setup-and-requirements"
          / "microsoft-teams-forms-1.0.0.json")
STAND_IN_IDS = 10**9  # the stand-in's ids start here, far above a real box's, so each side knows its own cards
APP_ID = "fortisoar-lab-bot"
FLOWS = {"soc": "SOC Containment and Handoff", "noc": "NOC Change and Outage"}
KINDS = ("text", "textarea", "integer", "email", "url", "checkbox", "datetime")
Walk = Generator[dict[str, Any], tuple[str, dict[str, Any]], None]
log = logging.getLogger("offline_demo")


def _uuid(iri: str) -> str:
    return iri.rsplit("/", 1)[-1]


class MockTeams:
    """The mock's Graph, its token endpoint and its bot routes."""

    def __init__(self, base: str, verify: bool):
        self.base = base.rstrip("/")
        self.team_of: dict[str, str] = {}
        self.http = requests.Session()
        self.http.verify = verify
        self.tokens = ReplyTokenProvider("lab", APP_ID, "offline", session=self.http,
                                         token_url=f"{self.base}/lab/oauth2/v2.0/token")
        part = self.tokens.get_token().split(".")[1]
        self.tenant = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["tid"]

    def call(self, method: str, path: str, **kw: Any) -> Any:
        headers = {"Authorization": "Bearer " + self.tokens.get_token()}
        r = self.http.request(method, self.base + path, headers=headers, timeout=30, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    def channel(self, name: str) -> str:
        """``Team/Channel`` -> the channel's conversation id."""
        team, _, channel = name.partition("/")
        for g in self.call("GET", "/v1.0/groups")["value"]:
            if g["displayName"] == team:
                for c in self.call("GET", f"/v1.0/teams/{g['id']}/channels")["value"]:
                    if c["displayName"] == channel:
                        self.team_of[c["id"]] = g["id"]
                        return c["id"]
        raise SystemExit(f"the mock has no channel {name!r}")

    def pages(self, path: str) -> Iterator[dict[str, Any]]:
        page = self.call("GET", path)
        while True:
            yield from page["value"]
            if not page.get("@odata.nextLink"):
                return
            page = self.call("GET", page["@odata.nextLink"].removeprefix(self.base))

    def posts(self, channel: str) -> Iterator[dict[str, Any]]:
        """Every post of a channel and the replies under it."""
        path = f"/v1.0/teams/{self.team_of[channel]}/channels/{channel}/messages"
        for post in list(self.pages(path)):
            yield post
            yield from self.pages(f"{path}/{post['id']}/replies")

    def user(self, upn: str) -> dict[str, Any]:
        return self.call("GET", f"/v1.0/users/{upn}")


# ---------------------------------------------------------------- a stand-in for FortiSOAR
@dataclass
class Run:
    """One playbook run: a generator that yields its questions and is sent the answers."""

    id: int
    name: str
    steps: Walk
    channel: str
    again: Callable[[], Walk] | None = None  # starts the flow over once it finished
    waiting: dict[str, Any] | None = None
    path: list[str] = field(default_factory=list)


class StandInFortiSOAR:
    """The pyfsr calls the sender and the listener make, answered by walking the exported playbooks."""

    def __init__(self, teams: MockTeams, assign: str = ""):
        from jinja2.nativetypes import NativeEnvironment

        self.teams, self.assign, self.jinja = teams, assign, NativeEnvironment()
        data = json.loads(EXPORT.read_text(encoding="utf-8"))["data"]
        self.playbooks = {w["name"]: w for c in data for w in c["workflows"]}
        self.next_id = STAND_IN_IDS + int(time.time()) % 10**6 * 100  # new ids every start, as on a box
        self.runs: list[Run] = []
        self.notes: list[str] = []
        self.known = {"INC-7001": {"@id": "incident-7001", "ticketID": "INC-7001",
                                   "name": "Core switch outage, building 4",
                                   "status": {"itemValue": "In Progress"}, "severity": {"itemValue": "High"}}}
        self.manual_input = SimpleNamespace(find=self._find, resume=self._resume)
        self.incidents = SimpleNamespace(
            list=lambda q: {"hydra:member": [self.known[q["ticketID"]]] if q["ticketID"] in self.known else []})
        self.comments = SimpleNamespace(create=lambda text, record: self.notes.append(f"{record}: {text}"))
        self.connectors = SimpleNamespace(
            execute=lambda _connector, _operation, config, params: SimpleNamespace(data=teams.user(params["id"])))

    def get(self, _path: str) -> dict[str, Any]:
        return {}  # no parent run: the questions of a run all carry the run's own id

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    def start(self, flow: str, channel: str, repeat: bool = False) -> None:
        name = FLOWS.get(flow, "One question of every kind")
        self._start(name, (lambda: self.walk(name)) if flow in FLOWS else self.kinds, channel, repeat)

    def _start(self, name: str, steps: Callable[[], Walk], channel: str, repeat: bool) -> None:
        run = Run(self._id(), name, steps(), channel, again=steps if repeat else None)
        self.runs.append(run)
        self._advance(run, None)

    def _advance(self, run: Run, answer: Any) -> None:
        try:
            question = run.steps.send(answer)
        except StopIteration:
            run.waiting = None
            log.info("run %s %r finished: %s", run.id, run.name, " > ".join(run.path))
            self.runs.remove(run)
            if run.again:
                self._start(run.name, run.again, run.channel, True)
            return
        run.path.append(question.pop("step"))
        run.waiting = {"id": self._id(), "workflow": run.id, "step_id": self._id(),
                       "external_channel_list": [run.channel], **question}
        if self.assign:
            run.waiting["owner_details"] = {"assignedToPerson": [self.assign]}

    def _find(self) -> list[dict[str, Any]]:
        return [r.waiting for r in self.runs if r.waiting]

    def _resume(self, *, workflow_id: int, step_iri: str, manual_input_id: int, input: dict[str, Any],
                **_ignored: Any) -> None:
        run = next((r for r in self.runs if r.id == workflow_id and r.waiting
                    and r.waiting["id"] == manual_input_id), None)
        if run is None:
            raise RuntimeError("The linked playbook is either no longer active or has already been resumed.")
        log.info("run %s %r: %s answered %s", run.id, run.name, input.get("responder_display_name"),
                 {k: v for k, v in input.items() if not k.startswith("responder_")})
        self._advance(run, (step_iri, input))

    # -- walking a playbook
    def question(self, step: str, kind: str, title: str, detail: str) -> dict[str, Any]:
        """The question the reusable child playbook asks for this kind."""
        child = self.playbooks["Teams Ask One Question"]["steps"]
        ask = next(s for s in child if s["name"] == f"Ask {kind.capitalize()}")["arguments"]
        form = json.loads(json.dumps(ask["input"]))
        form["schema"].update(title=title, description=detail)
        return {"step": step, "input": form, "response_mapping": ask["response_mapping"]}

    def kinds(self) -> Walk:
        for kind in KINDS:
            yield self.question(kind, kind, f"Example question: {kind}", f"The control Teams shows for a {kind} answer.")

    def walk(self, name: str) -> Walk:
        book = self.playbooks[name]
        by_id = {s["uuid"]: s for s in book["steps"]}
        route = {_uuid(r["sourceStep"]): _uuid(r["targetStep"]) for r in book["routes"]}
        done: dict[str, Any] = {}  # vars.steps
        at: str | None = _uuid(book["triggerStep"])
        while at:
            step = by_id[at]
            args = step.get("arguments") or {}
            child = args.get("arguments") if isinstance(args.get("arguments"), dict) else {}
            result: dict[str, Any] = {}
            at = route.get(at)
            if args.get("response_mapping"):
                iri, answer = yield {"step": step["name"], "input": args["input"],
                                     "response_mapping": args["response_mapping"]}
                result, at = {"input": answer}, _uuid(iri)
            elif child.get("question_kind"):
                _iri, answer = yield self.question(step["name"], child["question_kind"], child["question_title"],
                                                   child["question_detail"])
                result = {"answer": answer.get("answer")}
            elif args.get("conditions"):
                hit = next((c for c in args["conditions"] if c.get("condition") and self._render(c["condition"], done)),
                           None) or next(c for c in args["conditions"] if c.get("default"))
                at = _uuid(hit["step_iri"])
            elif args.get("connector") == "microsoft-teams-v2":
                result = {"data": self._teams(args["operation"], self._render(args["params"], done))}
            done[step["name"].replace(" ", "_")] = result

    def _render(self, node: Any, done: dict[str, Any]) -> Any:
        if isinstance(node, dict):
            return {k: self._render(v, done) for k, v in node.items()}
        if isinstance(node, str) and "{{" in node:
            return self.jinja.from_string(node).render(vars={"steps": done})
        return node

    def _teams(self, operation: str, params: dict[str, Any]) -> Any:
        """The two connector operations the flows use, as the calls the connector makes."""
        if operation == "get_groups":
            return self.teams.call("GET", "/v1.0/groups", params=params["custom_attributes"])
        if operation == "get_team":
            return self.teams.call("GET", f"/v1.0/teams/{params['group_id']}")
        raise NotImplementedError(operation)


def real_fortisoar(alias: str) -> Any:
    """A real FortiSOAR from the pyfsr instance registry, limited to questions asked after this start."""
    from pyfsr.instances import InstanceRegistry

    fsr = InstanceRegistry.load().client(alias)
    find: Callable[[], list[Any]] = fsr.manual_input.find
    old = {r.id for r in find()}
    fsr.manual_input.find = lambda: [r for r in find() if r.id not in old]
    return fsr


# ---------------------------------------------------------------- the bot
@dataclass
class Share:
    """What this process takes from the mock when a second one serves another FortiSOAR beside it: the answers to
    its own cards, and the chat commands of its own channels (``only``) or of all but the other's (``leave``)."""

    stand_in: bool
    only: set[str] = field(default_factory=set)
    leave: set[str] = field(default_factory=set)

    def takes(self, activity: dict[str, Any]) -> bool:
        value = activity.get("value")
        data = (value.get("action") or {}).get("data", value) if isinstance(value, dict) else {}
        run = str(data.get("action_id") or "").partition("_")[0]
        if run.isdigit():
            return (int(run) >= STAND_IN_IDS) == self.stand_in
        place = str((activity.get("conversation") or {}).get("id") or "").partition(";")[0]
        return place not in self.leave and (not self.only or place in self.only)


def collect(teams: MockTeams, receiver: Any, share: Share) -> None:
    """Take what people did in the mock's Teams to the receiver, the way Bot Framework posts it."""
    for item in teams.call("GET", "/mock/bot/activities")["value"]:
        if not share.takes(item["activity"]):
            continue
        auth = {"Authorization": f"Bearer {item['token']}"}
        r = receiver.post("/api/messages", json=item["activity"], headers=auth)  # pyfsr-gap: the receiver's own route, not FortiSOAR
        if r.status_code != 200:
            log.error("the receiver refused activity %s: %s %s", item["id"], r.status_code, r.text)
        teams.call("POST", f"/mock/bot/activities/{item['id']}/result", json={"status": r.status_code, "detail": r.text})


def expire_old_cards(teams: MockTeams, replies: BotConnectorClient, channel: str) -> int:
    """The runs of an earlier start are gone: say so on the cards they left open, so nobody answers them in vain."""
    old = 0
    for post in teams.posts(channel):
        for attachment in post.get("attachments") or []:
            if not str(attachment.get("contentType")).endswith("card.adaptive") or not attachment.get("content"):
                continue
            card = json.loads(attachment["content"])
            data = ((card.get("actions") or [{}])[0].get("data") or {})
            run = str(data.get("action_id") or "").partition("_")[0]
            if run.isdigit() and int(run) >= STAND_IN_IDS:
                replies.update_card(teams.base + "/", channel, post["id"], {
                    "type": "AdaptiveCard", "version": "1.4", "body": [
                        *[b for b in card["body"] if b.get("type") == "TextBlock"][:1],
                        {"type": "TextBlock", "wrap": True, "isSubtle": True,
                         "text": "No longer waiting: the demo was restarted. Answer the newest card."}]})
                old += 1
    return old


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--mock", required=True, help="base URL of the mock's msgraph-teams pack")
    ap.add_argument("--channel", default="SOC/Incidents", help="Team/Channel that receives the cards")
    ap.add_argument("--flow", metavar="FLOW[=Team/Channel]", action="append",
                    help="what the stand-in starts: soc, noc, kinds or none (default: the first three)")
    ap.add_argument("--repeat", action="store_true", help="start a flow again when it finished")
    ap.add_argument("--no-threads", action="store_true", help="a post per question instead of one thread per run")
    ap.add_argument("--oncall", metavar="UPN", help="@mention this person in every channel card")
    ap.add_argument("--assign", metavar="UPN", help="send the stand-in's questions to this person's 1:1 chat")
    ap.add_argument("--fsr", metavar="ALIAS", help="use this FortiSOAR from the pyfsr instance registry, not the stand-in")
    ap.add_argument("--leave", metavar="Team/Channel", action="append", default=[],
                    help="a channel whose chat commands another listener answers")
    ap.add_argument("--channel-iri", help="with --fsr: the IRI of the External Channel value for Teams")
    ap.add_argument("--insecure", action="store_true", help="accept the mock's self-signed certificate")
    ap.add_argument("--interval", type=float, default=1.0)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    flows = [f.partition("=") for f in args.flow or [*FLOWS, "kinds"]]
    if bad := [f for f, _, _ in flows if f not in (*FLOWS, "kinds", "none")]:
        ap.error(f"unknown flow {', '.join(bad)}")
    if args.fsr and not args.channel_iri:
        ap.error("--fsr needs --channel-iri")
    if args.insecure:
        import urllib3

        urllib3.disable_warnings()

    from fastapi.testclient import TestClient

    teams = MockTeams(args.mock, verify=not args.insecure)
    replies = BotConnectorClient(teams.tokens, session=teams.http)
    sink = InMemoryQueueSink()
    validator = BotFrameworkJwtValidator(JwtValidatorConfig(app_id=APP_ID, tenant_id=teams.tenant),
                                         StaticJWKSKeySource(teams.call("GET", "/mock/bot/keys")))
    receiver = TestClient(create_app(sink=sink, validator=validator, queue_name="offline"))

    if args.fsr:
        fsr: Any = real_fortisoar(args.fsr)
    else:
        fsr = StandInFortiSOAR(teams, args.assign or "")
        for flow, _, channel in flows:
            if flow != "none":
                fsr.start(flow, channel or args.channel, args.repeat)
    mention = None
    if args.oncall:
        person = teams.user(args.oncall)
        mention = Mention(aad_object_id=person["id"], name=person["displayName"])

    state = Path(tempfile.mkdtemp(prefix="teams-offline-"))
    cards, sent = CardMap(state / "cards.json"), SentStore(state / "sender.sqlite3")
    listener = Listener(sink=sink, resumer=PlaybookResumer(fsr), replies=replies,
                        dedupe=DedupeStore(state / "dedupe.sqlite3"), card_map=cards,
                        expected_tenant_id=teams.tenant, command_handler=CommandHandler(fsr))
    options = DeliveryOptions(mention=mention, thread_per_incident=not args.no_threads, bot_app_id=APP_ID,
                              tenant_id=teams.tenant)
    # External Channel value -> the conversation that gets its cards; the stand-in's values are the channel names
    names = {args.channel_iri: args.channel} if args.fsr else {c: c for c in (c or args.channel for _, _, c in flows)}
    targets = {value: teams.channel(name) for value, name in names.items()}
    if not args.fsr:
        log.info("closed %d cards of an earlier start", sum(expire_old_cards(teams, replies, c) for c in set(targets.values())))
    share = Share(stand_in=not args.fsr, only=set(targets.values()) if args.fsr else set(),
                  leave={teams.channel(c) for c in args.leave})
    portal = urlsplit(args.mock)
    log.info("answer in %s://%s/portal/%s", portal.scheme, portal.netloc, portal.path.strip("/"))
    try:
        while True:
            try:
                for value, conversation in targets.items():
                    send_pending(fsr, replies, cards, sent, {value}, teams.base + "/", conversation, options=options)
                collect(teams, receiver, share)
                listener.process_once()
            except requests.RequestException as e:  # the mock restarts now and then
                log.warning("the mock did not answer, trying again: %s", e)
                time.sleep(5)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
