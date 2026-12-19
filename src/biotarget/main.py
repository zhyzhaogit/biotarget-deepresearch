"""ASGI entrypoint for `uvicorn biotarget.main:app`."""

from biotarget.api import create_app

app = create_app()
