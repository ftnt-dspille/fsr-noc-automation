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
from typing import Any, Callable, Generator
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
CHANNEL = "teams"  # the stand-in's External Channel value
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
                        return c["id"]
        raise SystemExit(f"the mock has no channel {name!r}")

    def user(self, upn: str) -> dict[str, Any]:
        return self.call("GET", f"/v1.0/users/{upn}")


# ---------------------------------------------------------------- a stand-in for FortiSOAR
@dataclass
class Run:
    """One playbook run: a generator that yields its questions and is sent the answers."""

    id: int
    name: str
    steps: Walk
    waiting: dict[str, Any] | None = None
    path: list[str] = field(default_factory=list)


class StandInFortiSOAR:
    """The pyfsr calls the sender and the listener make, answered by walking the exported playbooks."""

    def __init__(self, teams: MockTeams, assign: str = ""):
        from jinja2.nativetypes import NativeEnvironment

        self.teams, self.assign, self.jinja = teams, assign, NativeEnvironment()
        data = json.loads(EXPORT.read_text(encoding="utf-8"))["data"]
        self.playbooks = {w["name"]: w for c in data for w in c["workflows"]}
        self.next_id = int(time.time()) % 10**6 * 100  # new ids every start, as on a box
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

    def start(self, name: str, steps: Walk) -> None:
        run = Run(self._id(), name, steps)
        self.runs.append(run)
        self._advance(run, None)

    def _advance(self, run: Run, answer: Any) -> None:
        try:
            question = run.steps.send(answer)
        except StopIteration:
            run.waiting = None
            log.info("run %s %r finished: %s", run.id, run.name, " > ".join(run.path))
            return
        run.path.append(question.pop("step"))
        run.waiting = {"id": self._id(), "workflow": run.id, "step_id": self._id(),
                       "external_channel_list": [CHANNEL], **question}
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
def collect(teams: MockTeams, receiver: Any) -> None:
    """Take what people did in the mock's Teams to the receiver, the way Bot Framework posts it."""
    for item in teams.call("GET", "/mock/bot/activities")["value"]:
        auth = {"Authorization": f"Bearer {item['token']}"}
        r = receiver.post("/api/messages", json=item["activity"], headers=auth)  # pyfsr-gap: the receiver's own route, not FortiSOAR
        if r.status_code != 200:
            log.error("the receiver refused activity %s: %s %s", item["id"], r.status_code, r.text)
        teams.call("POST", f"/mock/bot/activities/{item['id']}/result", json={"status": r.status_code, "detail": r.text})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--mock", required=True, help="base URL of the mock's msgraph-teams pack")
    ap.add_argument("--channel", default="SOC/Incidents", help="Team/Channel that receives the cards")
    ap.add_argument("--flow", choices=[*FLOWS, "kinds", "none"], action="append",
                    help="what the stand-in starts (default: soc, noc and kinds)")
    ap.add_argument("--no-threads", action="store_true", help="a post per question instead of one thread per run")
    ap.add_argument("--oncall", metavar="UPN", help="@mention this person in every channel card")
    ap.add_argument("--assign", metavar="UPN", help="send the stand-in's questions to this person's 1:1 chat")
    ap.add_argument("--fsr", metavar="ALIAS", help="use this FortiSOAR from the pyfsr instance registry, not the stand-in")
    ap.add_argument("--channel-iri", help="with --fsr: the IRI of the External Channel value for Teams")
    ap.add_argument("--insecure", action="store_true", help="accept the mock's self-signed certificate")
    ap.add_argument("--interval", type=float, default=1.0)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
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
        for flow in args.flow or [*FLOWS, "kinds"]:
            if flow == "kinds":
                fsr.start("One question of every kind", fsr.kinds())
            elif flow in FLOWS:
                fsr.start(FLOWS[flow], fsr.walk(FLOWS[flow]))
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
    channel = teams.channel(args.channel)
    portal = urlsplit(args.mock)
    log.info("answer in %s://%s/portal/%s", portal.scheme, portal.netloc, portal.path.strip("/"))
    try:
        while True:
            send_pending(fsr, replies, cards, sent, {args.channel_iri or CHANNEL}, teams.base + "/", channel,
                         options=options)
            collect(teams, receiver)
            listener.process_once()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
