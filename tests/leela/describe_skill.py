"""The skill is standalone output, not a pytest session."""

from types import SimpleNamespace

import pytest

from pytest_leela.skill import SKILL_MARKDOWN


def describe_skill_option():
    @pytest.mark.parametrize("has_test_file", [False, True])
    def it_prints_only_the_skill_without_collecting(pytester, has_test_file):
        if has_test_file:
            pytester.makepyfile(test_tripwire="raise RuntimeError('collection attempted')\n")

        result = pytester.runpytest_subprocess("--skill")

        assert result.ret == 0
        assert result.stdout.str() == SKILL_MARKDOWN.rstrip("\n")
        assert not result.stderr.str()
        frontmatter, body = SKILL_MARKDOWN.removeprefix("---\n").split("\n---\n", 1)
        assert frontmatter.startswith("name: pytest-leela\ndescription:")
        assert "survivor" in body and "--leela" in body

    def it_does_not_intercept_normal_pytest(pytester):
        pytester.makepyfile(test_plain="def describe_plain():\n    def it_passes():\n        pass\n")

        result = pytester.runpytest_subprocess("-q")

        assert result.ret == 0
        result.assert_outcomes(passed=1)
        assert "name: pytest-leela" not in result.stdout.str()

    @pytest.mark.parametrize("requested", [False, True])
    def it_only_handles_the_skill_mode_when_selected(capsys, requested):
        from pytest_leela.plugin import pytest_cmdline_main
        def getoption(name, default=None):
            if name == "leela_watch":
                return False
            assert name == "skill"
            return requested

        code = pytest_cmdline_main(SimpleNamespace(getoption=getoption))
        if requested:
            assert code is pytest.ExitCode.OK
            assert capsys.readouterr().out == SKILL_MARKDOWN
        else:
            assert code is None
            assert capsys.readouterr().out == ""


def describe_mcp_skill_contract():
    def it_emits_parseable_stdio_config_exact_commands_and_cli_fallback():
        import json

        raw = SKILL_MARKDOWN.split("```json\n", 1)[1].split("```", 1)[0]
        client = json.loads(raw)["mcpServers"]["leela"]
        assert client["command"] == "/absolute/project/.venv/bin/python"
        assert client["args"] == [
            "-m", "pytest_leela.mcp", "--checkout", "/absolute/project",
            "--status", "/absolute/project/.git/leela-watch/status.jsonl",
            "--events-dir", "/absolute/project/.git/leela-watch",
            "--soft-time-threshold", "1.0",
        ]
        for command in (
            "python -m pip install '.[mcp]'", "pytest --leela-watch --target src",
            'python -m pytest_leela.mcp --checkout "$ROOT"',
            '--soft-time-threshold 1.0 --once',
            'pytest --leela --target src --leela-jsonl /tmp/leela-events-unique.jsonl',
        ):
            assert command in SKILL_MARKDOWN
        assert "leela://mutation/status" in SKILL_MARKDOWN
        assert "assertion_backed: true" in SKILL_MARKDOWN
        assert "completion_verified" in SKILL_MARKDOWN
        assert "not the 0.26.1 release" in SKILL_MARKDOWN
