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
