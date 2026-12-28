"""Structured logs of the services (`rag serve`, `rag worker`), one JSON object a line (S22).

A line holds what a message of this program says and the counts it carries (`extra={"fields":
…}`). Content never goes to a log: no question, answer or code is passed to a logger, and of an
exception only its type and where it happened are written, not its message, which may quote what
it was working on. In the text format (the default outside containers) the fields follow the
message.
"""

import json
import logging
import sys
import time
import traceback
from datetime import UTC, datetime
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("coderag.request")

# Libraries that write a line for every request they send, at info level.
_CHATTY = ("httpx", "httpx2", "httpcore")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = dict(getattr(record, "fields", {}))
        data.update(
            time=datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            level=record.levelname.lower(),
            logger=record.name,
            message=record.getMessage(),
        )
        if record.exc_info and record.exc_info[0] is not None:
            data["error"] = record.exc_info[0].__name__
            data["traceback"] = [
                f"{frame.filename}:{frame.lineno} {frame.name}"
                for frame in traceback.extract_tb(record.exc_info[2])
            ]
        return json.dumps(data, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        fields = getattr(record, "fields", None)
        if not fields:
            return line
        return line + " " + " ".join(f"{name}={value}" for name, value in fields.items())


def configure(format: str, level: str) -> None:  # noqa: A002 (the setting's own name)
    """Send every log, the server's own included, through one handler to the error output."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter() if format == "json" else TextFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server = logging.getLogger(name)
        server.handlers = []
        server.propagate = True
    # The server's access log writes the path with its query; `RequestLog` replaces it.
    logging.getLogger("uvicorn.access").disabled = True
    for name in _CHATTY:
        logging.getLogger(name).setLevel(logging.WARNING)


class RequestLog:
    """One line per request: method, route, status and time. The route is the pattern
    (`/symbols/{name}`), never the path asked for. Health checks are logged at debug level."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status = 500

        async def keep_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, keep_status)
        finally:
            route = getattr(scope.get("route"), "path", None) or "(unmatched)"
            fields = {
                "method": scope["method"],
                "route": route,
                "status": status,
                "ms": round((time.monotonic() - started) * 1000),
            }
            level = logging.DEBUG if route == "/health" else logging.INFO
            logger.log(level, "request", extra={"fields": fields})
