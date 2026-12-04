"""CHA-BAGAN OPS AI FastAPI & Outbox Worker package.

Note: Do not re-export `app` here so `app.api.app` always resolves to the
`app/api/app.py` submodule for `uvicorn app.api.app:app`.
"""

from app.api.app import create_app

__all__ = ["create_app"]
