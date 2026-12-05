"""One local process: the kiara-arm MCP endpoint at /mcp and the web UI at /.

    uv run python -m kiara.app.main        # http://127.0.0.1:8030  (MCP: http://127.0.0.1:8030/mcp)
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings

from kiara.mcp_server.server import build_mcp
from kiara.ui.routes import router as ui_router

HOST = os.environ.get("KIARA_HOST", "127.0.0.1")
PORT = int(os.environ.get("KIARA_PORT", "8030"))
MCP_PATH = "/mcp"


def create_app() -> FastAPI:
    mcp = build_mcp()
    hosts = [f"127.0.0.1:{PORT}", f"localhost:{PORT}"]
    mcp_app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH, json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts,
            allowed_origins=[f"http://{h}" for h in hosts]),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with mcp.session_manager.run():
            yield

    # FastAPI's built-in OpenTelemetry hook breaks with the installed opentelemetry-api (get_logger signature); unused.
    app = FastAPI(title="kiara-arm", lifespan=lifespan,
                  telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False})
    app.add_route(MCP_PATH, mcp_app, include_in_schema=False)  # plain route: no 307 to /mcp/
    app.include_router(ui_router)
    return app


def main() -> None:
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
