"""Standalone public synthetic replay; invoked in a disposable project."""
from pathlib import Path
import sys

from celery import Celery, _state
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import ProjectModuleScope, run_baseline, run_tests_for_mutant

app = Celery("public-synthetic", broker="memory://", backend="cache+memory://")
app.conf.task_always_eager = True
app.finalize()
peer = Celery("public-peer", broker="memory://", backend="cache+memory://", set_as_current=False)
peer.finalize()
lazy = Celery("public-lazy", broker="memory://", backend="cache+memory://", set_as_current=False)
import probe_tasks  # noqa: E402,F401

original = app.tasks["public.synthetic.predicate"]
assert original.apply(args=(None,)).get() is True
@app.task(name="public.synthetic.unrelated", shared=False, lazy=False)
def unrelated():
    return 17

original.public_state = {"sentinel": object()}
task_state = original.public_state
registry = app._tasks
peer_prior = dict(peer._tasks)
lazy_prior = dict(lazy._tasks)
prior = dict(app._tasks)
callbacks = set(_state._on_app_finalizers)
current = _state._tls.current_app
default = _state.default_app
scope = ProjectModuleScope()
known = scope.module_names() if sys.argv[2] == "True" else None
path = Path("probe_tasks.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "probe_tasks") if p.original_op == "Is"]
mutant = Mutant(point, "IsNot", 0)


def check_state():
    assert app._tasks is registry
    assert original.public_state is task_state
    assert dict(peer._tasks) == peer_prior
    assert all(peer._tasks[name] is task for name, task in peer_prior.items())
    assert dict(lazy._tasks) == lazy_prior and not lazy.finalized
    assert dict(app._tasks) == prior
    assert all(app._tasks[name] is task for name, task in prior.items())
    assert _state._on_app_finalizers == callbacks
    assert _state._tls.current_app is current
    assert _state.default_app is default
    assert app.conf.broker_url == "memory://"
    assert app.conf.result_backend == "cache+memory://"
    assert app.conf.task_always_eager is True
    assert original.apply(args=(None,)).get() is True


def baseline():
    session = run_baseline(None, "describe_probe.py", known, scope)
    assert session.error() is None and not session.failures(), (session.error(), session.failures())
    check_state()


def mutation():
    result = run_tests_for_mutant(mutant, {"probe_tasks": source}, {"probe_tasks": str(path)},
        test_dir="describe_probe.py", scope=scope, known_user_modules=known)
    print("observed mutation:", result, flush=True)
    assert result.status == "killed" and result.error is None, result
    assert result.tests_run == 1 and result.killing_test.endswith("it_recognizes_none"), result
    check_state()


for action in ([mutation, baseline, mutation, baseline] if sys.argv[1] == "True"
               else [baseline, mutation, baseline, mutation]):
    action()
print("baseline passed; in-process IsNot killed twice; exact registry/callback state restored")
