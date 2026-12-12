"""Synthetic subprocess driver, no downstream source or evidence."""
from pathlib import Path
import sys

import pytest
import observer

# Real pytest-django startup invokes AppConfig.ready().
assert pytest.main(["-q", "test_publications.py"]) == 0
from railway import receivers
original = receivers.publish_0  # Keep the outer receiver alive, as outer collection does.
from pytest_leela.runner import ProjectModuleScope, run_baseline
scope = ProjectModuleScope()
known = scope.module_names()
assert "railway.receivers" in known
assert "railway.models" not in known
removed = sys.argv[1]
if removed == "serial":
    assert pytest.main(["-p", "leela", "--leela", "--target", "railway/receivers.py",
                        "-q", "test_publications.py"]) == 0
    raise SystemExit(0)
if removed != "None":
    path = Path("railway/receivers.py")
    lines = path.read_text().splitlines(True)
    indices = [i for i, line in enumerate(lines) if line.startswith("@receiver")]
    del lines[indices[int(removed)]]
    path.write_text("".join(lines))
for attempt in range(2):
    observer.rows.clear()
    session = run_baseline(["test_publications.py"], None, known, scope)
    expected = [] if removed == "None" else [f"it_publishes_{removed}"]
    assert session.error() is None, session.error()
    assert len(session.failures()) == len(expected), (session.failures(), observer.rows)
    if expected:
        assert expected[0] in session.failures()[0]
    assert observer.rows == [(i, 0 if str(i) == removed else 1) for i in range(4)], observer.rows
    assert len(observer.identities) == attempt + 2  # Genuine reload, not pinning.
print("normal=one; inner=one twice; isolated removal=" + removed)

if removed == "None":
    from pytest_leela.ast_analysis import find_mutation_points
    from pytest_leela.models import Mutant
    from pytest_leela.runner import run_tests_for_mutant
    path = Path("railway/receivers.py").resolve()
    source = path.read_text()
    points = [p for p in find_mutation_points(source, str(path), "railway.receivers")
              if p.node_type == "Decorator"]
    assert len(points) == 4
    for index, point in enumerate(points):
        result = run_tests_for_mutant(
            Mutant(point, "remove_decorator", index),
            {"railway.receivers": source}, {"railway.receivers": str(path)},
            test_ids=["test_publications.py"], scope=scope, known_user_modules=known,
        )
        assert result.status == "killed" and result.error is None, result
        assert result.killing_test.endswith(f"::it_publishes_{index}"), result
    session = run_baseline(["test_publications.py"], None, known, scope)
    assert session.error() is None and not session.failures(), session.failures()
