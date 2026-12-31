"""Cheap source and selector features. No outcomes or measured mutant times."""

import ast
import hashlib
from functools import lru_cache
from pathlib import Path

FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
BRANCH = (
    ast.If,
    ast.IfExp,
    ast.BoolOp,
    ast.For,
    ast.While,
    ast.ExceptHandler,
    ast.comprehension,
)


@lru_cache(None)
def source(file):
    text = Path(file).read_text()
    return text.splitlines(), ast.parse(text)


def snippet(file, node):
    lines, _ = source(file)
    return "\n".join(lines[node.lineno - 1 : node.end_lineno])


@lru_cache(None)
def definitions(file):
    return [n for n in ast.walk(source(file)[1]) if isinstance(n, FUNCTION)]


@lru_cache(None)
def test_context(nodeid):
    file, *names = nodeid.split("[")[0].split("::")
    if not Path(file).is_file():
        return "", ""
    tests = [n for n in definitions(file) if names and n.name == names[-1]]
    deps = {a.arg for n in tests for a in n.args.args}
    fixtures = []
    path = Path(file)
    for f in [path, *(parent / "conftest.py" for parent in path.parents)]:
        if not f.is_file():
            continue
        for n in definitions(str(f)):
            if isinstance(n, FUNCTION) and (
                n.name in deps
                or n.name.startswith(("setUp", "setup_"))
                or any("autouse=True" in ast.unparse(d) for d in n.decorator_list)
            ):
                fixtures.append(snippet(str(f), n))
    return "\n".join(snippet(file, n) for n in tests), "\n".join(fixtures)


def context(r):
    lines, tree = source(r["file"])
    enclosing = [
        n
        for n in ast.walk(tree)
        if getattr(n, "lineno", 999999) <= r["line"] <= n.end_lineno
    ]
    scopes = [n for n in enclosing if isinstance(n, (*FUNCTION, ast.ClassDef))]
    function = scopes[-1] if scopes else tree
    code = snippet(r["file"], function) if scopes else "\n".join(lines)
    tests, fixtures = (
        zip(*(test_context(t.split("[", 1)[0]) for t in r["tests"]))
        if r["tests"]
        else ((), ())
    )
    return (
        code,
        "\n".join(dict.fromkeys(tests)),
        "\n".join(dict.fromkeys(fixtures)),
        scopes,
        function,
        enclosing,
    )


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def extract(rows):
    for r in rows:
        if "scope" in r:
            continue
        code, tests, fixtures, scopes, function, enclosing = context(r)
        r.update(
            scope=".".join(n.name for n in scopes),
            cls=".".join(n.name for n in scopes if isinstance(n, ast.ClassDef)),
            code=digest(code),
            suite=digest(tests + fixtures),
            complexity=sum(isinstance(n, BRANCH) for n in ast.walk(function)),
            guard=sum(isinstance(n, BRANCH) for n in enclosing),
            assertions=tests.count("assert") + tests.count("raises("),
            mocks=sum(
                (tests + fixtures).lower().count(w)
                for w in ("patch", "mock", "monkeypatch")
            ),
            boundary=r["op"].split(">")[0] in {"Lt", "LtE", "Gt", "GtE"},
            shape=digest(
                str(
                    [
                        r["node"],
                        r["op"],
                        [
                            type(n).__name__
                            for n in enclosing
                            if isinstance(n, ast.stmt)
                        ][-2:],
                    ]
                )
            ),
        )
