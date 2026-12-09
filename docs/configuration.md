# Configuration and mutation operators

[Documentation index](README.md) · [Project overview](../README.md)

Configure pytest-leela in your `pyproject.toml` under `[tool.pytest-leela]`:

```toml
[tool.pytest-leela]
exclude = [
    "*/migrations/*",
    "manage.py",
    "*/conftest.py",
]
operators = [
    "arithmetic",
    "comparison",
    "boolean",
    "return",
]
fail_on_error = true
```

### `exclude`

A list of glob patterns. Files whose path (relative to the project root) matches any pattern
are excluded from mutation. Uses `fnmatch` matching — `*` matches within a single directory,
`*/migrations/*` matches any `migrations` directory at any depth.

Default: `[]` (nothing excluded).

### `operators`

A list of operator category names controlling which mutation types are applied.
Use `"all"` as a shorthand to enable every category.

Default: `["arithmetic", "comparison", "boolean", "unary", "return"]`

| Category | What it mutates | Default |
|---|---|---|
| `arithmetic` | `+` `-` `*` `/` `//` `%` `**` | on |
| `comparison` | `==` `!=` `<` `<=` `>` `>=` `is` `in` and negations | on |
| `boolean` | `and` / `or`, and negation of bare `if` / `elif` / `assert` / `while` predicates and comprehension filters (`flag`, `obj.flag`, `check()`) | on |
| `unary` | unary `-` `+` `not` | on |
| `return` | return values (`True`/`False`, `None`, literals, expressions) | on |
| `bitwise` | `&` `\|` `^` `<<` `>>` | off |
| `dict_value` | replace one direct nonempty string dictionary value with `""` (review proposal) | off |
| `assignment` | replace the right-hand side of a simple name assignment with `None` | off |
| `augmented_assign` | `+=` `-=` `*=` etc. | off |
| `ternary` | `x if cond else y` branch swaps | off |
| `control_flow` | `break` / `continue` swaps | off |
| `exception` | `except` handler broadening, body-to-raise | off |
| `decorator` | remove one decorator from a function, async function, or class | off |

The proposed opt-in `dict_value` category targets direct nonempty string
constants in literal dictionary entries, including nested literals. Keys and
other occurrences are unchanged. In `--diff` mode the value's starting line
selects the mutant, not the enclosing call line. Defaults are unchanged;
`operators = ["all"]` deliberately includes the category and can increase the
score denominator. See [the review proposal](reviews/cf007af0-inline-dict-proposal.md).

Bare `assert` negation changes `assert check(), message` to
`assert not check(), message`. It leaves the message in place and adds no
whole-predicate mutant for `assert a and b`, `assert not a`, or `assert a == b`;
those expressions retain their existing operator mutations. In `--diff` mode
bare assertion negation is selected by the line containing the `assert` keyword.

Bare `while` negation changes `while check():` to `while not check():`, leaving
its body and any `else` intact. It still checks the predicate once per condition
evaluation. A negated loop can fail to terminate; Leela's in-process timeout
checks between tests and cannot interrupt a stuck test. In `--diff` mode this
mutation is selected by the line containing the `while` keyword.

Bare filter negation applies to list, set, and dict comprehensions and generator
expressions. For example, `[x for x in items if ready(x) if x.active]` can become
`[x for x in items if not ready(x) if x.active]`. Each mutant changes one filter
and leaves the other filters and `for` clauses intact. Compound filters keep
their existing operator mutations. In `--diff` mode, the filter expression's
starting line must change, which can differ from the line containing `if`.

Add `"decorator"` to your operator list (or use `"all"`) to enable decorator removal.
For a stack like `@wrap` followed by `@suffix("!")`, Leela generates two separate
mutants. Each removes one decorator expression, leaving the other in place. In
`--diff` mode the decorator expression's starting line must be changed.

Add `"assignment"` to your operator list (or use `"all"`) to enable assignment
RHS replacement. It changes `name = expression`, `a = b = expression`, or
`name: Type = expression` to assign `None` without evaluating `expression`.
It creates one mutant per RHS, preserving all name targets and any annotation.
It skips literal `None`, annotation-only declarations, any assignment with an
unpacking, attribute, or subscript target (including mixed chains), augmented
assignments, and assignment expressions. In `--diff` mode the RHS expression's
starting line must be changed.

### `fail_on_error`

Whether errored mutants fail the session (non-zero exit). Default: `true`.

See [Results](results.md). Set it to `false` only when you accept that some
mutants go untested, for example while fixing a known collection problem.

## Pragma Skip

Add `# leela: skip` to suppress mutations on individual lines:

```python
result = x + y  # leela: skip
```

To skip an entire file, place the pragma on line 1:

```python
# leela: skip
"""This module is excluded from mutation testing."""

def legacy_code():
    ...
```

The pragma is detected via Python's `tokenize` module, so it only matches actual comments —
not string literals or docstrings that happen to contain the text.
