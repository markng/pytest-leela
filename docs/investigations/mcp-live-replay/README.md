# Local MCP live replay

Verified against `856979b7da6929819ac0480a7966fca95a4bea57` with Python 3.13.18 and MCP SDK 1.30.0. The producer is the existing local stdio synthetic example; no product changes here.

From the repository root:

```sh
uv run --extra dev --extra django --with mcp==1.30.0 python -m pytest -q tests/leela/describe_synthetic_mcp.py
PYTHONPATH=. uv run --extra dev --extra django --with mcp==1.30.0 python docs/investigations/mcp-live-replay/replay.py
```

The focused suite passed all 28 tests. The replay recorded a real subscription and five resource updates. Before releasing the final fixture barrier, the client read a running snapshot containing one survivor and one real assertion kill above the 0.1-second soft threshold (0.368s). Unsubscribing and resubscribing returned the same two events without a duplicate notification. After release, the run exited with one survivor and two kills, no timeouts or errors. The final barrier contributes to the second kill's elapsed time; it is not independent evidence of slow application behavior. Pytest exit 1 is expected for a surviving mutant, and the final snapshot deliberately does not claim verified completion.

The script writes local synthetic snapshots alongside itself. This verifies local replay signals, not a filesystem watcher or an automatic agent wake.
