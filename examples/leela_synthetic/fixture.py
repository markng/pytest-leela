"""Fixed pytest-describe fixture; never execute a client-supplied command."""
from pathlib import Path
import subprocess

SOURCE = '''def first():
    value = 1
    return value


def second():
    value = 2
    return value


def third():
    value = 3
    return value
'''
TESTS = '''from pathlib import Path
import time
import subject


def describe_subject():
    def it_exercises_an_unasserted_value():
        subject.first()

    def it_really_fails_after_a_delay():
        value = subject.second()
        if value is None:
            time.sleep(0.3)
        try:
            assert value == 2
        except AssertionError:
            Path("slow-behavior-failed").touch()
            raise

    def it_holds_the_final_mutant_open():
        value = subject.third()
        if value is None:
            Path("blocked").touch()
            deadline = time.monotonic() + 30
            while not Path("release").exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError("synthetic barrier expired")
                time.sleep(0.01)
        assert value == 3
'''
FILES = {"subject.py": SOURCE, "describe_subject.py": TESTS,
         "pyproject.toml": '[tool.pytest-leela]\noperators = ["assignment"]\n'
         '[tool.pytest.ini_options]\npython_files = ["describe_*.py"]\n'}


def prepare(checkout: Path) -> None:
    """Create, never reuse or overwrite, a tiny local git checkout."""
    checkout.mkdir()
    for name, text in FILES.items():
        (checkout / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "add", *FILES], check=True)
    subprocess.run(["git", "-C", str(checkout), "-c", "user.name=Synthetic probe",
                    "-c", "user.email=synthetic@invalid", "commit", "-qm",
                    "Synthetic fixture"], check=True)
