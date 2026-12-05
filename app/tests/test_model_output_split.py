"""Fine-tuned reasoning models write <think>...</think> before their JSON: only the JSON is validated."""

from __future__ import annotations

import json

from app.adapters.reasoning import split_model_output


def test_think_block_is_separated_from_json_answer() -> None:
    raw = '<think>\nUO at source, overflow counters up, commit 597c940 lowered the pool.\n</think>\n{"action": "open_revert_pr"}'
    thinking, answer = split_model_output(raw)
    assert "597c940" in thinking
    assert json.loads(answer) == {"action": "open_revert_pr"}


def test_fenced_json_and_unclosed_think_are_handled() -> None:
    thinking, answer = split_model_output('<think>still reasoning')
    assert thinking == "still reasoning" and answer == ""
    _, answer = split_model_output('```json\n{"a": 1}\n```')
    assert json.loads(answer) == {"a": 1}


def test_plain_json_passes_through_unchanged() -> None:
    thinking, answer = split_model_output('{"a": 1}')
    assert thinking == "" and answer == '{"a": 1}'
