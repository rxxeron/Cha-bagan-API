"""Pytest configuration ensuring the repository root is on sys.path."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Tests identify callers with X-Actor-Role / X-Actor-Id headers. The server only honours those
# when ALLOW_HEADER_AUTH is set; in production it requires a signed Bearer token.
import os  # noqa: E402

os.environ.setdefault("ALLOW_HEADER_AUTH", "1")
