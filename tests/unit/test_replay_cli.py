"""The JSON replay CLI runs the same engine as the integration."""

from __future__ import annotations

import json

import pytest

from ventwise_core.__main__ import main, run

pytestmark = pytest.mark.unit

SCRIPT = {
    "config": {"settle_seconds": 0, "rooms": [{"room_id": "r1", "name": "Living", "contact_ids": ["c1"]}]},
    "steps": [
        {
            "at": "2026-12-06T12:00:00+00:00",
            "events": [
                {"type": "reading", "signal": "indoor.temperature", "room_id": "r1", "value": 26.0},
                {"type": "reading", "signal": "outdoor.temperature", "value": 18.0},
                {"type": "reading", "signal": "outdoor.weather", "value": "sunny"},
                {"type": "reading", "signal": "outdoor.wind", "value": 2.0},
                {"type": "forecast", "entries": [{"at": "2026-12-06T12:00:00+00:00", "condition": "sunny"}]},
                {"type": "contact", "room_id": "r1", "contact_id": "c1", "is_open": False},
            ],
        },
        {"at": "2026-12-06T12:01:00+00:00", "events": [{"type": "contact", "room_id": "r1", "contact_id": "c1", "is_open": True}]},
    ],
}


def test_replay_is_deterministic_and_follows_the_physical_state():
    first, second = run(SCRIPT), run(SCRIPT)
    assert first == second
    assert first[0]["rooms"]["r1"]["opening"] == "closed"
    assert first[0]["rooms"]["r1"]["active"] in {"open", "ventilate"}
    assert first[1]["rooms"]["r1"]["opening"] == "open"
    assert first[1]["rooms"]["r1"]["session"] == "advised"


def test_cli_prints_json_and_rejects_bad_input(tmp_path, capsys):
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(SCRIPT), encoding="utf-8")
    assert main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out)[0]["safety"] == "safe"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        main([str(path)])
