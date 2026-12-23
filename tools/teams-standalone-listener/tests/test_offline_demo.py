"""The offline runner's stand-in FortiSOAR: it walks the exported playbooks, repeats them and knows its own cards."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("jinja2")
_spec = importlib.util.spec_from_file_location("offline_demo", Path(__file__).parents[1] / "tools" / "offline_demo.py")
demo = importlib.util.module_from_spec(_spec)
sys.modules["offline_demo"] = demo
_spec.loader.exec_module(demo)


def answer_all(fsr, limit=20):
    titles = []
    run_id = fsr.runs[0].id
    while fsr.runs and fsr.runs[0].id == run_id and len(titles) < limit:
        q = fsr.manual_input.find()[0]
        titles.append(q["input"]["schema"]["title"])
        options = q["response_mapping"]["options"]
        fsr.manual_input.resume(workflow_id=q["workflow"], step_iri=options[0]["step_iri"],
                                manual_input_id=q["id"], input={"answer": "x"})
    return titles


def test_every_kind_is_asked_once_and_the_run_ends():
    fsr = demo.StandInFortiSOAR(SimpleNamespace())
    fsr.start("kinds", "SOC/Incidents")
    assert len(answer_all(fsr)) == len(demo.KINDS)
    assert fsr.runs == []


def test_repeat_asks_again_in_the_same_channel_with_new_ids():
    fsr = demo.StandInFortiSOAR(SimpleNamespace())
    fsr.start("kinds", "NOC/Incidents", repeat=True)
    first = fsr.manual_input.find()[0]
    answer_all(fsr)
    again = fsr.manual_input.find()[0]
    assert again["workflow"] > first["workflow"] >= demo.STAND_IN_IDS
    assert again["external_channel_list"] == first["external_channel_list"] == ["NOC/Incidents"]


@pytest.mark.parametrize("wrap", [lambda d: d, lambda d: {"action": {"type": "Action.Submit", "data": d}}])
def test_each_side_leaves_the_other_sides_cards(wrap):
    real = {"value": wrap({"action_id": "720598_2009_5833297"})}
    ours = {"value": wrap({"action_id": f"{demo.STAND_IN_IDS + 1}_2_3"})}
    stand_in, box = demo.Share(stand_in=True), demo.Share(stand_in=False)
    assert not stand_in.takes(real) and box.takes(real)
    assert stand_in.takes(ours) and not box.takes(ours)


def test_chat_commands_go_to_the_listener_of_their_channel():
    here, there = ({"text": "status INC-1", "conversation": {"id": f"19:{c}@thread.tacv2;messageid=1"}} for c in "ab")
    box, stand_in = demo.Share(False, only={"19:a@thread.tacv2"}), demo.Share(True, leave={"19:a@thread.tacv2"})
    assert box.takes(here) and not stand_in.takes(here)
    assert stand_in.takes(there) and not box.takes(there)


def test_only_the_open_cards_of_an_earlier_stand_in_are_closed():
    def post(i, run):
        data = {"action_id": f"{run}_1_2"} if run else {}
        card = {"type": "AdaptiveCard", "body": [{"type": "TextBlock", "text": "Q"}], "actions": [{"data": data}] if run else []}
        return {"id": i, "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": json.dumps(card)}]}

    posts = [post("ours", demo.STAND_IN_IDS + 5), post("box", 720598), post("answered", None), {"id": "text", "attachments": []}]
    updated = []
    teams = SimpleNamespace(base="http://mock", posts=lambda channel: iter(posts))
    replies = SimpleNamespace(update_card=lambda url, channel, i, card: updated.append((i, card)))
    assert demo.expire_old_cards(teams, replies, "19:a") == 1
    assert updated[0][0] == "ours" and "actions" not in updated[0][1]
