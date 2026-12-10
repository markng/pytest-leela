"""Opt-in local read-only stdio MCP. Never starts tests or a watcher."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from pytest_leela.mcp_status import Status

URI = "leela://mutation/status"


async def serve(status: Status) -> None:
    from mcp.server.lowlevel import Server
    from mcp.server.lowlevel.helper_types import ReadResourceContents
    from mcp.server.stdio import stdio_server
    import mcp.types as types
    from pydantic import AnyUrl

    server = Server("pytest-leela-readonly")
    subscribed = False
    task: asyncio.Task[None] | None = None

    def require_uri(uri: Any) -> None:
        if str(uri) != URI:
            raise ValueError("unknown resource")

    def snapshot() -> str:
        return json.dumps(status.snapshot(), sort_keys=True, allow_nan=False)

    async def updates(session: Any) -> None:
        previous = snapshot()
        while True:
            await asyncio.sleep(.05)
            current = snapshot()
            if current != previous:
                previous = current
                if subscribed:
                    await session.send_resource_updated(AnyUrl(URI))

    @server.list_resources()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_resources() -> list[types.Resource]:
        return [types.Resource(uri=AnyUrl(URI), name="Mutation status",
                               mimeType="application/json")]

    @server.read_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def read_resource(uri: Any) -> list[ReadResourceContents]:
        require_uri(uri)
        return [ReadResourceContents(content=snapshot(), mime_type="application/json")]

    @server.subscribe_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def subscribe(uri: Any) -> None:
        nonlocal subscribed, task
        require_uri(uri)
        subscribed = True
        if task is None:
            task = asyncio.create_task(updates(server.request_context.session))

    @server.unsubscribe_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def unsubscribe(uri: Any) -> None:
        nonlocal subscribed
        require_uri(uri)
        subscribed = False

    try:
        async with stdio_server() as (reader, writer):
            options = server.create_initialization_options()
            assert options.capabilities.resources is not None
            options.capabilities.resources.subscribe = True
            await server.run(reader, writer, options)
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    parser.add_argument("--events-dir", required=True, type=Path)
    parser.add_argument("--soft-time-threshold", type=float, default=1.0)
    parser.add_argument("--once", action="store_true", help="Print JSON without MCP (CLI fallback)")
    args = parser.parse_args(argv)
    try:
        status = Status(args.checkout, args.status, args.events_dir, args.soft_time_threshold)
        if args.once:
            print(json.dumps(status.snapshot(), allow_nan=False))
        else:
            asyncio.run(serve(status))
    except ImportError as error:
        parser.error(f"install pytest-leela[mcp] for stdio MCP: {error}")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
