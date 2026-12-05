"""Process-wide sink that lets adapters (reasoning, assistant, agent activity) write to the audit ledger.

The runtime container installs the store's `append_ledger` here at start-up. Adapters call `record()`;
it never raises, so a ledger outage cannot break incident handling (failures are logged instead).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

_logger = logging.getLogger("chabagan.audit")
_sink: Optional[Callable[..., Any]] = None


def install(sink: Optional[Callable[..., Any]]) -> None:
    global _sink
    _sink = sink


def record(**fields: Any) -> None:
    if _sink is None:
        return
    try:
        _sink(**fields)
    except Exception:  # noqa: BLE001
        _logger.exception("audit ledger write failed (%s/%s)", fields.get("category"), fields.get("action"))
