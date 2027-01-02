"""The monitoring port: /health and /metrics, apart from the tools so the network policy can admit other callers."""

import http.client
import logging
import threading

import uvicorn
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route

from anki_mcp.metrics import Metrics

SELF_CHECK_PATH = "/self-check"


def mcp_port_answers(port: int) -> bool:
    """Whether the MCP listener handles requests. Its 401 is proof enough, so this needs no token."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", SELF_CHECK_PATH)
        return connection.getresponse().status == 401
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def hide_routine_requests(record: logging.LogRecord) -> bool:
    """Log filter: probes, scrapes and self-checks arrive every few seconds and would bury the rest."""
    if not (isinstance(record.args, tuple) and len(record.args) == 5):
        return True
    _client, _method, path, _http_version, status = record.args
    return (path, status) not in {("/health", 200), ("/metrics", 200), (SELF_CHECK_PATH, 401)}


def build_monitoring_app(metrics: Metrics, mcp_port: int) -> Starlette:
    # Plain functions, which Starlette runs in worker threads, so a slow check doesn't block /metrics.
    def health(request: Request) -> PlainTextResponse:
        if mcp_port_answers(mcp_port):
            return PlainTextResponse("ok")
        return PlainTextResponse("The MCP port is not answering", status_code=503)

    def show_metrics(request: Request) -> Response:
        return Response(generate_latest(metrics.registry), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return Starlette(routes=[Route("/health", health), Route("/metrics", show_metrics)])


def start_monitoring(metrics: Metrics, port: int, mcp_port: int) -> None:
    """Serve in a thread with its own event loop, so /health still answers if the MCP one hangs."""
    app = build_monitoring_app(metrics, mcp_port)
    # Not access_log=False: uvicorn has one access logger, so that would silence the MCP port too.
    logging.getLogger("uvicorn.access").addFilter(hide_routine_requests)
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_config=None)
    # Claim the port in the caller's thread: a failure inside the daemon thread would leave the MCP port up alone.
    listener = config.bind_socket()
    listener.listen(config.backlog)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, args=([listener],), name="monitoring", daemon=True).start()
