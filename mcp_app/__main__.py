import fastmcp

from mcp_app import config
from mcp_app.server import build

if __name__ == "__main__":
    # fastmcp 4.1 부터 기본 30분 idle 만료 — 기존처럼 만료 없이 유지.
    fastmcp.settings.http_session_idle_timeout = None
    build().run(
        transport="http",
        host=config.HOST,
        port=config.PORT,
        path=config.PATH,
        host_origin_protection=False,
    )
