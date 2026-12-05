"""Read-only assistant: answers cite only real sources; invented citations are stripped; no LLM -> fallback."""

from __future__ import annotations

from typing import Any, Dict

from app.adapters.assistant import OpsAssistant


class _FakeLLM:
    def __init__(self, text: str, error: Any = None) -> None:
        self.text, self.error = text, error

    def chat_text(self, system: str, user: str) -> Dict[str, Any]:
        assert "untrusted" in system and "cannot take actions" in system
        return {"text": self.text, "tokens": 5, "duration_ms": 1.0, "error": self.error, "model": "fake"}


def _assistant(text: str, error: Any = None) -> OpsAssistant:
    a = OpsAssistant(None, _FakeLLM(text, error))
    a.build_context = lambda q: ("[INC-A1] incident line", {"INC-A1": "Incident A1", "mesh": "Live mesh"})  # type: ignore[method-assign]
    return a


def test_invented_citations_are_replaced_and_reported() -> None:
    r = _assistant("Cause is X [INC-A1, INC-FAKE] and the mesh [mesh] and [made:up].").ask("why?")
    assert r["mode"] == "llm"
    assert [s["id"] for s in r["sources"]] == ["INC-A1", "mesh"]
    assert set(r["rejected_citations"]) == {"INC-FAKE", "made:up"}
    assert "INC-FAKE" not in r["answer"] and "[unverified]" in r["answer"]


def test_model_failure_falls_back_to_data_summary() -> None:
    r = _assistant("", error="timeout").ask("status?")
    assert r["mode"] == "fallback"
    assert "INC-A1" in r["answer"]


def test_greeting_gets_builtin_reply_and_json_answers_become_prose() -> None:
    hi = _assistant("unused").ask("Hi")
    assert hi["mode"] == "builtin" and "cannot approve" in hi["answer"]
    r = _assistant('{"problem_type":"mesh_connection_pool_overflow","abstained":false,'
                   '"evidence_breakdown":[{"id":"INC-A1","finding":"burn 335x"}],'
                   '"recommended_action":{"ladder_level":"escalate","action":"ask_operator"}}').ask("why?")
    assert not r["answer"].lstrip().startswith("{")
    assert "mesh connection pool overflow" in r["answer"] and "[INC-A1]" in r["answer"]


def test_chat_history_is_saved_and_incident_threads_are_separate(tmp_path) -> None:
    from app.tests.test_part2_and_guardrails import SRE_HEADERS, _make_client

    client, _ = _make_client(tmp_path)
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]

    general = client.post("/assistant/chat", json={"question": "Hi"}, headers=SRE_HEADERS)
    assert general.status_code == 200, general.text
    research = client.post("/assistant/chat", json={"question": "Hello", "incident_id": inc["id"]}, headers=SRE_HEADERS)
    assert research.status_code == 200 and research.json()["thread_id"] == f"incident:{inc['id']}"

    mine = client.get("/assistant/history", headers=SRE_HEADERS).json()["messages"]
    assert [m["role"] for m in mine] == ["user", "assistant"] and mine[0]["text"] == "Hi"
    thread = client.get("/assistant/history", params={"incident_id": inc["id"]}, headers=SRE_HEADERS).json()["messages"]
    assert [m["text"] for m in thread if m["role"] == "user"] == ["Hello"]

    assert client.delete("/assistant/history", headers=SRE_HEADERS).json()["removed"] == 2
    assert client.get("/assistant/history", headers=SRE_HEADERS).json()["messages"] == []
    assert client.post("/assistant/chat", json={"question": "x", "incident_id": "INC-NOPE00"}, headers=SRE_HEADERS).status_code == 404
