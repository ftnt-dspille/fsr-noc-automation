"""One capture cycle for the teams-soar tour's docubot steps.

Triggers a demo run, delivers its card(s) through the sender in a chosen
delivery mode, and (by default) cleans up the way the listener would: resume
the pending input through the manual-input API, then delete the delivered
card(s) via the Bot Connector. Prints one JSON line with the ids and card
identities so the caller can keep or re-deliver them.

Modes (one per invocation):
  channel   default card in the configured channel conversation
  mention   channel card that @mentions the on-call (TEAMS_ONCALL_*)
  personal  card in a 1:1 chat with the operator (TEAMS_PERSONAL_AAD_OBJECT_ID)
  thread    the lab NOC run's first question as a thread root, then resume it
            through the API and deliver the next question as a thread reply

The playbook to trigger: the single-question capture wrapper (Docubot Card
Capture, a Teams Ask One Question child) for channel/mention/personal, and the
lab NOC Change and Outage against the demo incident for thread.

Runs under a python that has pyfsr (the toolkit venv) - the sender subprocess
reuses the same interpreter (it needs pyfsr + requests only; the listener's
azure deps live in the listener's own venv).

Usage (from anywhere; the env file comes in via --env-file):
  .venv/bin/python tools/capture_cycle.py --env-file <file> --mode channel
  .venv/bin/python tools/capture_cycle.py --env-file <file> --mode thread --keep
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

# Set these to YOUR box's ids (run ids from the execution log, the demo
# incident record, the demo team). Placeholders on purpose: a wrong id fails
# fast with a named error instead of acting on the wrong run.
WRAPPER = "00000000-0000-4000-8000-000000000001"  # the single-question capture wrapper playbook
LAB_NOC = "00000000-0000-4000-8000-000000000002"  # the NOC Change and Outage playbook
DEMO_INCIDENT = "00000000-0000-4000-8000-000000000003"  # the demo incident record
DEMO_TEAM_ID = "00000000-0000-4000-8000-000000000004"  # the demo team
ADMIN_ANSWER = {"answer": "2026-01-02 09:00"}
DEFAULT_SERVICE_URL = "https://smba.trafficmanager.net/amer/"


def load_env_file(path: str) -> None:
    """KEY=VALUE lines into os.environ (no quotes stripping beyond a symmetric pair)."""
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def fsr():
    from pyfsr.instances import InstanceRegistry  # noqa: PLC0415

    return InstanceRegistry.load().client(os.environ.get("FSR_INSTANCE") or None)


def run_sender(mode: str) -> list[int]:
    """Run the sender once in the chosen mode; return the manual-input ids it delivered."""
    env = dict(os.environ)
    # pin the sender's own env file: without it the sender falls back to the
    # your env file, whose stale TEAMS_PERSONAL_AAD_OBJECT_ID
    # would silently turn every delivery into a 1:1 chat delivery
    env["TEAMS_LISTENER_ENV_FILE"] = os.environ["_CYCLE_ENV_FILE"]
    # pin the rehearsal state files unless the caller already chose others -
    # an unpinned sender would read the lab store and re-deliver stale inputs
    env.setdefault("TEAMS_SENDER_DB", str(REPO / "teams_sender_state_rehearsal.sqlite3"))
    env.setdefault("TEAMS_CARD_MAP_FILE", str(REPO / "teams_card_map_rehearsal.json"))
    # one mode at a time: drop the other modes' switches from the inherited env
    for stale in ("TEAMS_ONCALL_AAD_OBJECT_ID", "TEAMS_ONCALL_NAME",
                  "TEAMS_PERSONAL_AAD_OBJECT_ID", "TEAMS_THREAD_PER_INCIDENT"):
        if stale in env:
            del env[stale]
    if mode == "mention":
        env["TEAMS_ONCALL_AAD_OBJECT_ID"] = os.environ["OPERATOR_AAD_ID"]
        env["TEAMS_ONCALL_NAME"] = "On-call"
    elif mode == "personal":
        env["TEAMS_PERSONAL_AAD_OBJECT_ID"] = os.environ["OPERATOR_AAD_ID"]
    elif mode == "thread":
        env["TEAMS_THREAD_PER_INCIDENT"] = "1"
    out = subprocess.run(
        [sys.executable, "-m", "listener.sender", "--once"],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)
    ids: list[int] = []
    for line in (out.stdout + out.stderr).splitlines():
        if "delivered input" in line and " as card " in line:
            ids.append(int(line.split("delivered input ")[1].split(" as card ")[0]))
    if out.returncode != 0 and not ids:
        sys.stderr.write(out.stdout[-800:] + out.stderr[-800:])
        raise SystemExit(f"sender failed (mode {mode})")
    return ids


def trigger(c, playbook: str) -> str:
    if playbook == LAB_NOC:
        resp = c.playbooks.trigger_action(
            DEMO_INCIDENT, module="incidents",
            record_uuid=DEMO_INCIDENT, playbook_uuid=LAB_NOC,
            env={"delegated_config": "Teams Delegated",
                 "soc_team_id": DEMO_TEAM_ID,
                 "responders": os.environ["OPERATOR_UPN"],
                 "organizer_upn": os.environ["OPERATOR_UPN"],
                 "soar_base_url": "https://fortisoar.example.com"})
    else:
        resp = c.playbooks.trigger(playbook)
    return resp.task_ids[0]


def admin_user_iri(c) -> str:
    r = c.post('/api/query/people', data={"logic": "AND", "filters": [
        {"field": "firstname", "operator": "eq", "value": "CS"}]}, params={"$limit": 1})
    return r["hydra:member"][0]["@id"]


def resume_input(c, input_id: int) -> str:
    det = c.manual_input.retrieve(input_id)
    options = (det.response_mapping or {}).get("options", [])
    res = c.manual_input.resume(
        workflow_id=det.workflow, step_iri=options[0]["step_iri"], step_id=det.step_id,
        manual_input_id=input_id, user=admin_user_iri(c), input=ADMIN_ANSWER)
    return res.task_id


def delete_cards(input_ids: list[int]) -> int:
    from listener.replies import BotConnectorClient  # noqa: PLC0415
    from listener.token import ReplyTokenProvider  # noqa: PLC0415

    db = sqlite3.connect(os.environ.get("TEAMS_SENDER_DB", str(REPO / "teams_sender_state_rehearsal.sqlite3")))
    cols = [r[1] for r in db.execute("PRAGMA table_info(sent_inputs)")]
    client = BotConnectorClient(ReplyTokenProvider(
        os.environ["M365_TENANT_ID"], os.environ["M365_BOT_CLIENT_ID"], os.environ["M365_BOT_CLIENT_SECRET"]))
    service_url = os.environ.get("TEAMS_SERVICE_URL") or DEFAULT_SERVICE_URL
    deleted = 0
    for rid in input_ids:
        row = db.execute("SELECT * FROM sent_inputs WHERE manual_input_id=?", (rid,)).fetchone()
        if not row:
            continue
        d = dict(zip(cols, row))
        # the store keeps placeholder rows for inputs the sender deliberately skipped - a delete
        # against conversation "skipped" is a guaranteed 400, not a signal anything is wrong
        conv, act = str(d.get("conversation_id") or ""), str(d.get("activity_id") or "")
        if not conv or not act or conv == "skipped" or act == "skipped" or not act.isdigit():
            continue
        client.delete_card(service_url, conv, act)
        deleted += 1
    return deleted


def wait_new_inputs(c, floor: int, want: int, timeout: float = 90.0) -> list[dict]:
    end = time.time() + timeout
    while time.time() < end:
        rows = c.manual_input.find()
        data = rows.get("data", []) if isinstance(rows, dict) else rows
        fresh = [r for r in data if (r.get("id") or 0) > floor]
        if len(fresh) >= want:
            return fresh
        time.sleep(3)
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env-file", required=True, help="the rehearsal sender env file")
    ap.add_argument("--mode", choices=("channel", "mention", "personal", "thread"), required=True)
    ap.add_argument("--keep", action="store_true", help="skip cleanup (leave cards + inputs pending)")
    ap.add_argument("--cleanup-only", action="store_true",
                    help="resume + delete already-delivered inputs (with --inputs), trigger nothing")
    ap.add_argument("--inputs", help="comma-separated manual-input ids (required with --cleanup-only)")
    ap.add_argument("--operator-aad-id", required=False)
    ap.add_argument("--operator-upn", required=False)
    args = ap.parse_args()

    load_env_file(args.env_file)
    os.environ["_CYCLE_ENV_FILE"] = str(Path(args.env_file).resolve())
    if args.operator_aad_id:
        os.environ["OPERATOR_AAD_ID"] = args.operator_aad_id
    if args.operator_upn:
        os.environ["OPERATOR_UPN"] = args.operator_upn

    c = fsr()

    if args.cleanup_only:
        ids_arg = (args.inputs or "").strip()
        sweep = not ids_arg or ids_arg.lower() == "all"
        todo = None if sweep else [int(x) for x in ids_arg.split(",") if x.strip()]
        resumed: list[int] = []
        attempted: set[int] = set()
        for _ in range(15 if sweep else 1):
            if todo is None:
                rows = c.manual_input.find()
                data = rows.get("data", []) if isinstance(rows, dict) else rows
                todo = [int(r["id"]) for r in data if r.get("id") and int(r["id"]) not in attempted]
                if not todo:
                    break
            for rid in todo:
                attempted.add(rid)
                try:
                    resume_input(c, rid)
                    resumed.append(rid)
                except Exception as exc:  # noqa: BLE001 - already-resumed is normal here
                    print(f"resume of {rid} skipped: {exc}", file=sys.stderr)
            todo = None
            # sweeping: a resume can advance its run to the next prompt, which raises a new
            # pending input - loop until a pass finds nothing new, or the pass budget runs out
            time.sleep(3)
        time.sleep(2)
        deleted = delete_cards(sorted(attempted))
        print(json.dumps({"mode": "cleanup", "inputs": sorted(attempted), "resumed": resumed,
                          "deleted_cards": deleted}))
        return 0

    if not args.operator_aad_id or not args.operator_upn:
        raise SystemExit("--operator-aad-id and --operator-upn are required outside --cleanup-only")

    rows = c.manual_input.find()
    data = rows.get("data", []) if isinstance(rows, dict) else rows
    floor = max((int(r.get("id") or 0) for r in data), default=0)

    playbook = LAB_NOC if args.mode == "thread" else WRAPPER
    task = trigger(c, playbook)
    print(f"triggered {playbook[:8]} task {task}", file=sys.stderr)

    # the run needs a few seconds to reach its prompt; wait for the new
    # pending input before the sender polls, or the round delivers nothing
    fresh = wait_new_inputs(c, floor, 1)
    if not fresh:
        print("the run never raised a pending input", file=sys.stderr)
        return 1

    want = 1
    ids = run_sender(args.mode)
    print(f"delivered round 1: {json.dumps(ids)}", file=sys.stderr)
    if not ids:
        return 1

    if args.mode == "thread":
        # resume the root question so the run advances to its second prompt,
        # then deliver that prompt as a thread reply
        resume_input(c, ids[0])
        print(f"resumed root input {ids[0]}", file=sys.stderr)
        fresh = wait_new_inputs(c, max(ids), 1)
        if not fresh:
            print("no second input appeared", file=sys.stderr)
            return 1
        ids2 = run_sender(args.mode)
        print(f"delivered round 2: {json.dumps(ids2)}", file=sys.stderr)
        ids = ids + ids2
        want = 2

    result = {"mode": args.mode, "task": task, "inputs": ids, "kept": bool(args.keep)}
    if not args.keep:
        resumed = []
        for rid in ids:
            try:
                resume_input(c, rid)
                resumed.append(rid)
            except Exception as exc:  # noqa: BLE001 - cleanup is best effort
                print(f"resume of {rid} failed: {exc}", file=sys.stderr)
        time.sleep(2)
        deleted = delete_cards(ids)
        result["resumed"] = resumed
        result["deleted_cards"] = deleted
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
