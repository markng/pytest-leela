"""Real CLI proofs that reporting does not conflate settings with execution."""

import json

import pytest


def _run_leela(pytester, *args):
    return pytester.runpytest_subprocess("-p", "no:cacheprovider", "--leela", *args)


def describe_concurrency_reporting():
    @pytest.mark.parametrize("jsonl", [False, True])
    @pytest.mark.parametrize("target", [False, True])
    def it_reports_zero_for_both_kinds_of_no_work(pytester, jsonl, target):
        pytester.makepyfile(test_calc="def describe_calc():\n    def it_passes():\n        pass\n")
        args = []
        if target:
            pytester.makepyfile(calc="ANSWER = 42\n")
            args += ["--target", "calc.py"]
        if jsonl:
            args += ["--leela-jsonl", "events.jsonl"]

        result = _run_leela(pytester, *args)

        assert result.ret == 0
        result.stdout.fnmatch_lines([
            "Leela mutant concurrency (observed peak): 0 (no mutants executed)",
            "Mutation test dispatch model: serial calls to in-process pytest.main()",
            "Pytest worker concurrency during mutation (observed peak): 0 (no pytest workers observed)",
            "Configured only: --max-cores=unset; outer pytest -n=unset",
        ])
        assert "testing mutant " not in result.stdout.str()
        path = pytester.path / "events.jsonl"
        if jsonl:
            assert path.read_text() == ""
        else:
            assert not path.exists()

    def it_reports_one_serial_mutant_despite_multiple_configured_cores(pytester):
        pytester.makepyfile(
            calc="def double(x):\n    return x * 2\n",
            test_calc="from calc import double\ndef describe_calc():\n    def it_doubles():\n        assert double(3) == 6\n",
        )
        result = _run_leela(
            pytester, "--target", "calc.py", "--max-cores", "4", "--leela-jsonl", "events.jsonl",
        )

        assert result.ret == 0
        result.stdout.fnmatch_lines([
            "Leela mutant concurrency (observed peak): 1 (serial)",
            "Mutation test dispatch model: serial calls to in-process pytest.main()",
            "Pytest worker concurrency during mutation (observed peak): 1 (observed in-process worker; nested execution unknown)",
            "Configured only: --max-cores=4; outer pytest -n=unset",
        ])
        records = [
            json.loads(line)
            for line in (pytester.path / "events.jsonl").read_text().splitlines()
        ]
        assert len(records) > 1
        assert len(records) == result.stdout.str().count("completed mutant id=")

    @pytest.mark.parametrize("workers", [0, 4, "auto"])
    def it_reports_outer_worker_options_as_configuration_only(workers):
        from unittest.mock import Mock

        from pytest_leela.plugin import LeelaPlugin

        config = Mock()
        config.getoption.return_value = workers
        summary = LeelaPlugin(config)._concurrency_summary(True, None)

        assert summary.splitlines() == [
            "Leela mutant concurrency (observed peak): 1 (serial)",
            "Mutation test dispatch model: serial calls to in-process pytest.main()",
            "Pytest worker concurrency during mutation (observed peak): unknown (no observation)",
            f"Configured only: --max-cores=unset; outer pytest -n={workers}",
        ]

    def it_leaves_custom_dispatch_unknown_in_the_cli(pytester):
        pytester.makepyfile(
            calc="def double(x):\n    return x * 2\n",
            test_calc="from calc import double\ndef describe_calc():\n    def it_doubles():\n        assert double(3) == 6\n",
        )
        pytester.makeconftest("def pytest_runtest_protocol(item, nextitem):\n    return None\n")
        result = _run_leela(pytester, "--target", "calc.py", "--max-cores", "4")
        assert result.ret == 0
        result.stdout.fnmatch_lines([
            "Pytest worker concurrency during mutation (observed peak): unknown (unsupported plugin or nested pytest execution)",
        ])

    @pytest.mark.parametrize("workers", [None, 2])
    def it_leaves_nested_pytest_unknown_in_the_cli(pytester, workers):
        nested_args = ["nested_check.py", "-p", "no:leela", "-q"]
        if workers is not None:
            nested_args += ["-n", str(workers)]
        pytester.makepyfile(
            calc="def double(x):\n    return x * 2\n",
            nested_check="def describe_nested():\n    def it_passes():\n        assert True\n",
            test_calc=(
                "import pytest\nfrom calc import double\n"
                "def describe_calc():\n    def it_doubles():\n"
                f"        assert pytest.main({nested_args!r}) == 0\n"
                "        assert double(3) == 6\n"
            ),
        )
        result = _run_leela(pytester, "--target", "calc.py")
        assert result.ret == 0
        result.stdout.fnmatch_lines([
            "Pytest worker concurrency during mutation (observed peak): 1 (observed in-process worker; nested execution unknown)",
        ])


def describe_worker_observation():
    def it_keeps_zero_without_any_inner_dispatch():
        from pytest_leela.concurrency import observe_workers

        with observe_workers() as observation:
            assert observation.summary() == "0 (no pytest workers observed)"

    def it_observes_only_mutation_attempts_without_replacing_pytest_main(monkeypatch):
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        sentinel = object()
        calls = []

        def main(*args, **kwargs):
            calls.append((args, kwargs))
            return sentinel

        monkeypatch.setattr(pytest, "main", main)
        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(False, plugins):
                assert pytest.main is main
                assert plugins == []
            with observe_inner_pytest(True, plugins):
                assert len(plugins) == 1
                assert pytest.main is main
                assert pytest.main(["a"], plugins=plugins) is sentinel
            assert pytest.main is main
            assert not observation.unknown
        assert calls == [((["a"],), {"plugins": plugins})]

    def it_cannot_observe_nested_calls_without_the_probe(monkeypatch):
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        def nested(depth=0):
            return pytest.main(depth=1) if depth == 0 else 17

        monkeypatch.setattr(pytest, "main", nested)
        with observe_workers() as observation:
            with observe_inner_pytest(True, []):
                assert pytest.main() == 17
                assert pytest.main is nested
            # No hooks fired: the absence of observations is not proof of serial.
            assert observation.peak == 0

    def it_restores_after_a_crash_without_leaking_into_the_next_run(monkeypatch):
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        def main():
            raise RuntimeError("crash")

        monkeypatch.setattr(pytest, "main", main)
        with observe_workers():
            with pytest.raises(RuntimeError, match="crash"):
                with observe_inner_pytest(True, []):
                    pytest.main()
        assert pytest.main is main
        with observe_workers() as observation:
            assert observation.summary() == "0 (no pytest workers observed)"

    def it_leaves_replacing_runtestloop_unknown_without_any_protocol(pytester):
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        pytester.makepyfile(test_calc="def describe_calc():\n    def it_passes():\n        pass\n")
        pytester.makeconftest("def pytest_runtestloop(session):\n    return True\n")
        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(True, plugins):
                result = pytester.runpytest_inprocess("-p", "no:leela", plugins=plugins)
            assert result.ret == 0
            assert observation.peak == 0
            assert observation.summary().startswith("unknown")

    def it_reports_zero_when_pytest_collects_no_tests(pytester):
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        pytester.makepyfile(test_empty="VALUE = 1\n")
        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(True, plugins):
                result = pytester.runpytest_inprocess("-p", "no:leela", plugins=plugins)
            assert result.ret == pytest.ExitCode.NO_TESTS_COLLECTED
            assert observation.summary() == "0 (no pytest workers observed)"


def describe_xdist_worker_observation():
    def it_counts_ready_nodes_not_requested_workers_and_handles_restarts():
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(True, plugins):
                probe = plugins[0]
                first, second, replacement = object(), object(), object()
                probe.pytest_testnodeready(first)
                probe.pytest_testnodeready(first)  # duplicate notification
                assert observation.peak == 1
                probe.pytest_testnodeready(second)
                assert observation.peak == 2
                probe.pytest_testnodedown(first, "crash")
                probe.pytest_testnodeready(replacement)
                assert observation.peak == 2
                probe.pytest_testnodedown(second, None)
                probe.pytest_testnodedown(replacement, None)
                assert probe.nodes == set()
            assert observation.summary() == (
                "2 (observed xdist workers; nested execution unknown)"
            )

    def it_observes_real_xdist_workers_using_official_hooks(pytester):
        pytest.importorskip("xdist")
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        pytester.makepyfile(
            test_calc="def describe_calc():\n    def it_passes():\n        assert True\n",
        )
        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(True, plugins):
                result = pytester.runpytest_inprocess(
                    "-p", "no:leela", "-n", "2", plugins=plugins,
                )
            assert result.ret == 0
            assert observation.peak == 2
            assert observation.xdist
            assert not observation.unknown
            assert plugins[0].nodes == set()
            assert observation.summary() == (
                "2 (observed xdist workers; nested execution unknown)"
            )

    def it_does_not_count_a_requested_worker_without_ready_hooks():
        from types import SimpleNamespace
        from pytest_leela.concurrency import observe_inner_pytest, observe_workers

        config = SimpleNamespace(
            hook=SimpleNamespace(), getoption=lambda *a, **k: 64,
        )
        with observe_workers() as observation:
            plugins = []
            with observe_inner_pytest(True, plugins):
                plugins[0].pytest_sessionstart(SimpleNamespace(config=config))
                plugins[0].pytest_sessionfinish(SimpleNamespace(config=config))
            assert observation.peak == 0
            assert observation.summary() == "0 (no pytest workers observed)"
