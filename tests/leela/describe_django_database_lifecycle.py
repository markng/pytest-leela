"""Negative characterization of pytest-django reuse-db, outside Leela too.

SQLite isolates the shared lifecycle with base-backend name derivation.
LEELA_TEST_PG_SOCKET opts into real PG on a private disposable Unix socket.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def describe_repeated_django_database_lifecycle():
    @pytest.mark.parametrize("runner", ["direct", "leela", "mutant"])
    @pytest.mark.parametrize("reuse", [False, True], ids=["fresh", "reuse"])
    @pytest.mark.parametrize("naming", ["derived", "explicit", "restored"])
    @pytest.mark.parametrize("postgres", [False, True], ids=["sqlite-lifecycle", "postgres"])
    def it_characterizes_the_owner_and_remedies(tmp_path, runner, reuse, naming, postgres):
        pytest.importorskip("django")
        pytest.importorskip("pytest_django")
        if postgres:
            if not os.environ.get("LEELA_TEST_PG_SOCKET"):
                pytest.skip("requires a private disposable PostgreSQL Unix socket")
            pytest.importorskip("psycopg")
        _replay(tmp_path, runner, reuse, naming, postgres=postgres)


def _replay(tmp_path, runner, reuse, naming, *, postgres):
    # 50 ASCII bytes: two derived names fit (55, 60), the third does not (65).
    base = "synthetic_" + "d" * 40
    database = {"ENGINE": "django.db.backends.sqlite3", "NAME": base}
    if postgres:
        socket = Path(os.environ["LEELA_TEST_PG_SOCKET"])
        assert socket.is_absolute() and socket.is_dir()
        database.update(
            ENGINE="django.db.backends.postgresql", HOST=str(socket),
            PORT=os.environ.get("LEELA_TEST_PG_PORT", "55439"), USER="synthetic",
        )
    if naming == "explicit":
        database["TEST"] = {"NAME": "test_synthetic_stable"}
    files = {
        "settings.py": (
            "SECRET_KEY = 'synthetic-only'\nINSTALLED_APPS = []\n"
            f"DATABASES = {{'default': {database!r}}}\n"
        ),
        "pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = settings\n",
        "target.py": "def answer(): return 42\n",
        "conftest.py": (
            "from pathlib import Path\n"
            "def pytest_runtest_logreport(report):\n"
            "    if report.failed:\n"
            "        Path('failure.txt').write_text(str(report.longrepr))\n"
        ),
        "test_database.py": (
            "import pytest\nfrom django.db import connection\n"
            "from target import answer\n"
            "def describe_database():\n"
            "    @pytest.mark.django_db\n"
            "    def it_queries_the_database():\n"
            "        with connection.cursor() as cursor:\n"
            "            cursor.execute('SELECT 1')\n"
            "            assert cursor.fetchone() == (1,)\n"
            "        assert answer() == 42\n"
        ),
        "replay.py": (Path(__file__).parent / "fixtures/django_database_replay.py").read_text(),
    }
    for name, source in files.items():
        (tmp_path / name).write_text(source)
    env = dict(os.environ)
    env.update(
        PYTHONPATH=os.environ.get("LEELA_TEST_PACKAGE", str(Path(__file__).resolve().parents[2] / "src")),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="pytest_django.plugin,pytest_describe.plugin",
        PYTEST_ADDOPTS="--reuse-db" if reuse else "",
        DJANGO_SETTINGS_MODULE="settings",
    )
    result = subprocess.run(
        [sys.executable, "replay.py", runner, naming, str(int(postgres))],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    rows = json.loads((tmp_path / "observations.json").read_text())
    growing = reuse and naming == "derived"
    expected = ["test_" * (i + 1) + base for i in range(4)] if growing else [
        "test_synthetic_stable" if naming == "explicit" else "test_" + base
    ] * 4
    if postgres and growing and runner == "mutant":
        expected = ["test_" * n + base for n in (1, 2, 3, 5)]
    assert [r["candidate"] for r in rows] == expected
    assert [r["ok"] for r in rows] == (
        [True, True, False, False] if postgres and growing else [True] * 4
    )
    if not reuse or naming == "restored":
        assert all(r["after"] == base for r in rows)
    elif naming == "explicit":
        assert all(r["after"] == "test_synthetic_stable" for r in rows)
    else:
        after = ["test_" * n + base for n in (1, 2, 4, 6)] if postgres and runner == "mutant" else expected
        assert [r["after"] for r in rows] == after
    if runner == "mutant":
        assert [r["status"] for r in rows] == (
            ["killed", "killed", "error", "error"] if postgres and growing else ["killed"] * 4
        )
        if postgres and growing:
            assert "control" in rows[2]["error"], rows
    if postgres and growing:
        assert "63" in rows[2]["failure"], rows
        assert rows[3]["ok"] is False  # A subsequent clean control also fails.
    print(json.dumps({"runner": runner, "reuse": reuse, "naming": naming, "rows": rows}))
