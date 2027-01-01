"""Opt-in local read-only stdio MCP. Never starts tests or a watcher."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from pytest_leela.mcp_coverage import CoverageStatus, URI as COVERAGE_URI
from pytest_leela.mcp_status import Status

URI = "leela://mutation/status"


async def serve(status: Status, coverage: CoverageStatus | None = None) -> None:
    from mcp.server.lowlevel import Server
    from mcp.server.lowlevel.helper_types import ReadResourceContents
    from mcp.server.stdio import stdio_server
    import mcp.types as types
    from pydantic import AnyUrl

    server = Server("pytest-leela-readonly")
    tasks: dict[str, asyncio.Task[None]] = {}
    resources = {URI: "Mutation status"}
    if coverage is not None:
        resources[COVERAGE_URI] = "Clean line and branch coverage"

    def require_uri(uri: Any) -> str:
        key = str(uri)
        if key not in resources:
            raise ValueError("unknown resource")
        return key

    def snapshot(key: str) -> str:
        # Only bind coverage to the currently active watcher revision. It can
        # also be read before the mutation watcher is started.
        current = status.snapshot()
        if key == COVERAGE_URI:
            assert coverage is not None
            identity = current["identity"] if current["state"] in {"running", "process-exited"} else None
            current = coverage.snapshot(identity["revision"] if identity else None)
        return json.dumps(current, sort_keys=True, allow_nan=False)

    async def updates(key: str, session: Any) -> None:
        previous = snapshot(key)
        while True:
            await asyncio.sleep(.05 if key == URI else 1)
            current = snapshot(key)
            if current != previous:
                previous = current
                await session.send_resource_updated(AnyUrl(key))

    @server.list_resources()  # type: ignore[no-untyped-call, untyped-decorator]
    async def list_resources() -> list[types.Resource]:
        return [types.Resource(uri=AnyUrl(key), name=name,
                               mimeType="application/json") for key, name in resources.items()]

    @server.read_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def read_resource(uri: Any) -> list[ReadResourceContents]:
        key = require_uri(uri)
        return [ReadResourceContents(content=snapshot(key), mime_type="application/json")]

    @server.subscribe_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def subscribe(uri: Any) -> None:
        key = require_uri(uri)
        if key not in tasks:
            tasks[key] = asyncio.create_task(updates(key, server.request_context.session))

    @server.unsubscribe_resource()  # type: ignore[no-untyped-call, untyped-decorator]
    async def unsubscribe(uri: Any) -> None:
        key = require_uri(uri)
        task = tasks.pop(key, None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        async with stdio_server() as (reader, writer):
            options = server.create_initialization_options()
            assert options.capabilities.resources is not None
            options.capabilities.resources.subscribe = True
            await server.run(reader, writer, options)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    parser.add_argument("--events-dir", required=True, type=Path)
    parser.add_argument("--soft-time-threshold", type=float, default=1.0)
    parser.add_argument("--coverage-snapshot", type=Path, help="Expose an opt-in clean coverage resource")
    parser.add_argument("--once", action="store_true", help="Print JSON without MCP (CLI fallback)")
    args = parser.parse_args(argv)
    try:
        status = Status(args.checkout, args.status, args.events_dir, args.soft_time_threshold)
        if args.once:
            print(json.dumps(status.snapshot(), allow_nan=False))
        else:
            coverage = (CoverageStatus(status.checkout, args.coverage_snapshot)
                        if args.coverage_snapshot is not None else None)
            asyncio.run(serve(status, coverage))
    except ImportError:
        parser.error("install pytest-leela[mcp] for stdio MCP")
    except (OSError, ValueError):
        parser.error("status input unavailable or invalid")


if __name__ == "__main__":
    main()
