# P8: public PyMutBench probes with released Leela 0.26.2

Ticket `57adb139-ef1d-44ce-ac87-257dfe2d388f`; base
`1626e6f20883b01bf36eeb93a5309c47a10259ee`.
This supersedes the external-source blocker in the earlier
[P8 release-boundary investigation](57adb139-p8-release-boundaries.md).
These are **focused public fixture and deadline measurements**, not a full
PyMutBench submission, corpus score, Docker reproduction, or performance comparison.

## Public source and release verification

Reference: [immutable bench tree](https://github.com/prostomarkeloff/balamut/tree/5a123021af28b8555e0005532568eb24651bdd96/bench),
revision **5a123021af28b8555e0005532568eb24651bdd96**.
The [benchmark discussion](https://github.com/prostomarkeloff/balamut/blob/5a123021af28b8555e0005532568eb24651bdd96/docs/benchmark.md)
identifies the old `partition_all` / `token_index` hangs and process/flakiness traps.
The [expectations](https://github.com/prostomarkeloff/balamut/blob/5a123021af28b8555e0005532568eb24651bdd96/bench/conformance/expectations.json)
are checked separately from observed Leela verdicts.
The [MIT license](https://github.com/prostomarkeloff/balamut/blob/5a123021af28b8555e0005532568eb24651bdd96/LICENSE)
and `bench/CITATION.cff` identify corpus 1.0, results 2026.11, harness 0.2.0.
Its published tool measurements used Leela 0.9.0, **not** 0.26.2.

The immutable tree URL, raw benchmark, license, expectations and
[PyPI version metadata](https://pypi.org/pypi/pytest-leela/0.26.2/json)
returned HTTP 200. Raw content was saved, hashed, and compared with the checkout.
All three source checkouts have verified HEADs and clean tracked content;
per-file SHA256 manifests are retained. The released wheel's PyPI-verified SHA256 is
`33f2545d29001f246d317e6493d9d1f58df15b820b417c725373df2c9cc3f0fd`.
Every installed `pytest_leela/*.py` file in both environments matches that wheel.
No editable Leela install was used.

The reference's `bench/env/subjects.json` pins the actual deadline subjects:

* [toolz](https://github.com/pytoolz/toolz/tree/451af60dec590a6010e2babdbf391ea8f815122f),
  `451af60dec590a6010e2babdbf391ea8f815122f` (BSD-3-Clause).
* [sqlparse](https://github.com/andialbrecht/sqlparse/tree/09dbe1eec31ed1b3cd05366748865f11ba427d32),
  `09dbe1eec31ed1b3cd05366748865f11ba427d32` (BSD license).

Environment: CPython 3.14.10, Linux x86_64/glibc 2.36; pytest 9.2.0,
pytest-describe 3.2.0. Each pass has a separate venv, fresh fixture/source copies,
new processes, no pre-existing bytecode/cache, and no seeded/random-test replacement.
Fixtures' Python >=3.14 requirement is respected.

## Expected versus actual

Native identities use the **default-category, typed, whole-target enumeration**,
with no selected-case renumbering. Fixture identities were independently generated
by the pinned public `ad_leela.py` adapter. Deadline identities follow Engine's
same point/enrichment/allowed-category ordering for the entire target module.
The earlier unrestricted installed-package probe IDs 194/176 are not these IDs.

| Public case / native identity | Expected (source rule or stated control) | Actual 0.26.2, first / independent cold replay |
|---|---|---|
| `toolz.itertoolz`, 105, line 751, `Add -> Sub` (`lo = mid - 1`) | Detect the loop without hanging the campaign | **timeout / timeout**, about 6.02s each; no verified assertion kill |
| `sqlparse.sql`, 109, line 313, `Add -> Sub` | Detect the loop without hanging the campaign | **timeout / timeout**, about 6.04s each; no verified assertion kill |
| `cf_subprocess.cli`, 0/1, line 5, `Gt -> GtE/LtE`; 2, line 6, empty string | All three match explicit **killed** rules | All **survived / survived**; disk-materialized controls fail assertions |
| `cf_hard_exit.guard`, 1, line 5, `Lt -> GtE` | Rule says **killed**, because worker dies | Worker exits **3 / 3**, no completed verdict for 1; **not an assertion kill** |
| `cf_flaky.core`, 1, line 2, `Mult -> Add` | Explicit **survived** rule (`double(2)` stays 4) | First campaign's baseline fails, **no verdict**; cold campaign reports **killed**, a random false kill |
| `cf_cached.rates`, 0, line 6, `int_literal -> negate` (`return -10`) | Intent: price assertion should detect changed rate; **strict expectation regex does not match negative numbers** | **survived / survived**; separate disk controls fail the price assertion |

Deadline controls use the **original public tests**: toolz's
`toolz/tests/test_itertoolz.py::test_partition_all`, and the 13 tests selected by
line-313 coverage from sqlparse's `tests/test_grouping.py` (100 tests measured for
coverage). Clean before/after selections pass; target source is unchanged.
Measured coverage durations, not fabricated timings, enable the normal deadline.
`killing_test` is `<timeout>` and `verified_killing_test` is null in both cases.
This differs from calling `token_index` once in a local reduction, where the wrong
offset can simply fail an assertion without looping.

The four fixture campaigns run the original complete suites through released
`pytest --leela --target src --leela-jsonl ...`. No fixture tests were rewritten.
Clean before/after controls pass for subprocess, hard exit and cached cases.
The first flaky baseline, campaign and post-control all fail randomly; all three
cold-pass commands return zero. **A zero campaign exit does not validate its kills**:
the cold campaign still falsely kills Add. Separate disk controls of that same Add
mutant pass once and fail once, also exposing the fixture's randomness.

Other native results, retained rather than dropped: subprocess 3/4 also survive;
hard-exit 0 survives and 2 is never reached; cold flaky 0/2 are reported killed;
cached 1/2/3 are reported killed. These do not all match explicit trap rules and
are not used to invent a conformance percentage. In particular, the cached fixture
has **zero strict rule matches** for this release, not a strict-rule pass.

## Isolation, checks, and limits

Every executed probe command runs serially with file-backed output in a fresh
POSIX process group. The outer fail-safe is 30s for baseline/generation, 90s for
campaigns/deadline workers, and 20s for individual disk controls. The group is
killed even when its leader exits, and the leader is reaped. No outer watchdog
expired. An expiry would be a harness failure, never an assertion kill or a
completed Leela timeout verdict. The disk controls use the pinned public adapter's
verified source materialization, but their pytest exit statuses remain observations,
not native Leela verdicts.

Existing release-wheel checks: **141 passed in 23.76s**, covering
`test_runner_deadline.py`, `test_timeout_events.py`, `test_cached_conformance.py`,
`test_process_boundary_conformance.py`, `test_arithmetic_site_conformance.py`,
`test_execution_conformance.py`, `describe_benchmark.py`, and `describe_p8_release.py`
(with the two installed-package probes enabled). This includes the real bounded
blocked-`Condition.wait` interrupt/continuation integration and process-group
watchdog tests. These are supplementary local reductions, not public corpus cases.
The copied test harness resolves its `src` to wheel site-packages; toolz 1.2.0 and
sqlparse 0.6.1 are installed only for those supplementary installed-package probes.
The independent public replay used neither of those installed dependencies.

No new localized production defect distinct from documented boundaries was
established. Subprocess propagation and hard exits are existing architectural
limitations; assertion flakiness is already documented; the cache selection gap
belongs to the held #110 work. Consequently **no production fix or duplicated
characterization** is introduced. No timing parallelism, production timeout,
CI default, #94/#98 instrumentation, #110 behavior, or unmerged #114 MCP is changed.

Not tested: full corpus/fault track, complete subject mutation campaigns, Docker
image/CPU/memory parity, full checkout suite, performance, other interpreters or
platforms, detached descendants, signal-resistant native calls, universal flaky
assertion detection, or held-PR implementations. No official `submit evaluate`
was run and no benchmark rank/score is claimed.

## Evidence and reproduction record

Exact commands/drivers, raw logs/events, native source artifacts, sorted observations,
source manifests, HTTP payloads, release wheel, and both cold-pass selections are
retained in `.private/delivery`. `results.sorted.jsonl` has 34 rows ordered by
case/native ID/pass, with expected and actual fields separate; the original JSONL
streams are unmodified. `reference-controls.json` retains strict rule matches,
materialized source and separate disk observations. `run_campaigns.py`,
`run_deadlines.py` plus `deadline_worker.py`, `run_reference_controls.py`,
`verify_provenance.py` and `run_regressions.py` record the exact execution.
The evidence is deliberately not vendored into the public package or default CI.

Setup failures are retained: the initial Python installation pointed into disposable
`/tmp` and could not launch; the initial sqlparse attempt inherited the checkout's
pytest root and produced invalid selectors. The final passes use a durable Python
installation and explicit `PYTEST_ADDOPTS=--rootdir=.`. Neither setup failure is
counted as a mutant verdict. The two successful public passes start from fresh
copies and separate installed-release environments.
