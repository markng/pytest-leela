"""Synthetic subprocess driver; invoked in its own project by describe tests."""

import json
from pathlib import Path
import sys

import django
import pytest
from django.conf import settings
from django.db import connection
from django.db.backends.base.creation import BaseDatabaseCreation


django.setup()
runner, naming, postgres = sys.argv[1:]
base = connection.settings_dict["NAME"]
# SQLite normally uses an in-memory test DB. Only derivation is substituted;
# pytest-django setup/teardown and Django create/destroy remain real.
if postgres == "0":
    connection.creation._get_test_db_name = BaseDatabaseCreation._get_test_db_name.__get__(connection.creation)


class Reports:
    def __init__(self):
        self.failures = []

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failures.append(str(report.longrepr))


rows = []
if runner != "direct":
    from pytest_leela.runner import ProjectModuleScope, run_baseline
    scope = ProjectModuleScope()
if runner == "mutant":
    from pytest_leela.ast_analysis import find_mutation_points
    from pytest_leela.models import Mutant
    from pytest_leela.runner import run_tests_for_mutant
    target = str(Path("target.py").resolve())
    source = Path(target).read_text()
    point, = [p for p in find_mutation_points(source, target, "target") if p.node_type == "Return"]
    mutant = Mutant(point, "None", 0)
for attempt in range(4):
    row = {"before": connection.settings_dict["NAME"],
           "candidate": connection.creation._get_test_db_name()}
    if runner == "direct":
        # No Leela import, plugin or eviction: the negative control.
        reports = Reports()
        code = pytest.main(["-q", "test_database.py"], plugins=[reports])
        row.update(ok=code == 0, failure="\n".join(reports.failures))
        assert not any(n == "pytest_leela" or n.startswith("pytest_leela.") for n in sys.modules)
    elif runner == "mutant":
        result = run_tests_for_mutant(
            mutant, {"target": source}, {"target": target},
            test_ids=["test_database.py"], scope=scope,
            known_user_modules=scope.module_names(),
        )
        row.update(ok=result.status == "killed", status=result.status,
                   error=result.error, failure=str(result.error))
    else:
        session = run_baseline(["test_database.py"], None, scope.module_names(), scope)
        row.update(ok=session.error() is None and not session.failures(),
                   failure=str(session.error()) + str(session.failures()))
    if Path("failure.txt").exists():
        row["failure"] = Path("failure.txt").read_text()
        Path("failure.txt").unlink()
    if naming == "restored":
        # Close the test connection before restoring BOTH name views.
        connection.close()
        settings.DATABASES["default"]["NAME"] = base
        connection.settings_dict["NAME"] = base
    row["after"] = connection.settings_dict["NAME"]
    rows.append(row)
Path("observations.json").write_text(json.dumps(rows, indent=2))
print(json.dumps(rows))
