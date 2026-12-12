# Local Claude Code wake adapter

This is an optional one-way channel beside pytest-leela PR #114, not a replacement for its standard MCP resource. Use the Python environment containing the exact reviewed #114 build and its MCP extra. Run PR #57's separately configured watcher in the project environment. Register this experimental local server in the synthetic project MCP configuration:

```json
{"mcpServers":{"leela-alerts":{"command":"/path/to/python","args":["/path/to/channel.py","--checkout","/path/to/project","--status","/path/to/.git/leela-watch/status.jsonl","--events-dir","/path/to/.git/leela-watch"]}}}
```

Start interactive Claude Code in that project with `claude --dangerously-load-development-channels server:leela-alerts`. Accept the actual Claude Code trust/experimental prompts only for a reviewed local installation; existing organization policy still applies. This flag is not supported by print/SDK mode. There is no listener, tool, permission relay, credentials provisioned, or effect on other sessions.

The bridge subscribes to the standard #114 status resource. It baselines existing rows when the connection starts (no historical replays), sends one notice per new survivor or timeout in the current generation, and does not upload code, paths, or test stdout in notifications. `--wake-slow-kills` separately enables slow-kill notices; without it they remain visible via #114's normal MCP resource. New findings in one generation are coalesced for one second from the first finding by default (`--batch-window-seconds`). New findings do not keep postponing the wake. The adapter rereads live status before sending and discards a superseded batch. A two-second refresh is a recovery check for missed subscription updates, not a model poll. Start the watcher after the bridge is subscribed for the cleanest first-run demonstration. The bridge cannot deliver events while Claude Code is closed. Each Claude turn can receive multiple events if Claude is busy.

See https://code.claude.com/docs/en/channels-reference for interactive opt-in requirements. Run the stdio tests and the real synthetic fixture from this PR's checkout:

```sh
uv run --extra dev pytest -q tests/leela/describe_claude_channel.py
uv run --extra dev python examples/leela_claude_channel/verify_real_mutants.py
```

A verified wire receipt is not an observed Claude model turn.
