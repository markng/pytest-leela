# cf007af0: inline dictionary value operator — review proposal

Ticket: cf007af0-83a4-458d-af28-c4375cb0b24b (same owning workstream).
Base: public main `caf3ddd2885d66ebc1754dd67fe69af7b6c8b9bd`, fetched once.
Archived characterization `5a53789` remains on its original branch and bundle;
it is not replayed here. Its absent-behavior tests are not part of this proposal.

## Proposed review decision, not agreed product policy

Offer `dict_value` as a separate, default-off category. A direct nonempty `str`
constant value in an `ast.Dict` entry produces one `empty_str` mutant. Shared
eligibility and value start/end coordinates identify the occurrence. Keep
existing API/configuration syntax and defaults. No textual replacement.

This syntax-local definition covers any literal dictionary, not just literals
passed to calls. Nested literals are visited normally. It excludes keys,
`**` expansions, empty strings, bytes, computed values, f-strings, dictionary
comprehensions and `dict(...)`. Python folds adjacent literal tokens into one
constant; that counts as one value. This does not claim business relevance or
type validity for every payload mutation.

**Deliberate denominator change:** existing `all` shorthand and unfiltered
operator lookup include the category. Defaults still produce zero candidates
for the synthetic fixture, while `dict_value` and `all` produce three (two on
the same line). Existing all-operators users can see a higher denominator and
a different score. Rejecting that tradeoff requires a separate policy for what
`all` means; this proposal does not silently redefine it.

Architectural review must approve the category name, literal-only scope,
empty-string replacement and `all` denominator expansion before adoption.
Current decision: preserve a verified branch for review only. No merge,
release, version update, held PR modification, user application edit or
private data access. No alternative provider used.

## Evidence and handoff

The describe-style tests in `tests/leela/describe_inline_dict_values.py`
compare full ASTs, preserving repeated keys and other value occurrences.
Real engine runs collect passing tests then kill three mutants. A fixture log
written only inside `except AssertionError` records each exact mutated payload
before re-raising; import/setup errors cannot satisfy this oracle. Source stays
intact. Explicit `dict_value` and `all` selection and unchanged defaults are
covered. Diff examples select two same-line values, one next-line value, and
no values for a changed enclosing call line (N/A reporting).

Validation: 184 focused/adjacent examples passed (new tests, operator registry,
configuration, Git diff and arithmetic site conformance). Mypy: no issues in
21 source files. Full suite not run. Logs accompany the local bundle.

Follow AGENTS.md downstream: new/touched pytest tests, including generated
fixtures, use describe_* groups and it_* examples. Check collection and rerun
focused tests before publication. No Pith update or authorized publisher tool
is exposed here; this local branch/bundle is not a PR or ticket status update.
