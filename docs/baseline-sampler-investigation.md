# Pith cd06f3be: independent baseline observer

Branch-only continuation from verified
`3b26194d193b87a5c4216058ed5849b6ef37892a`, on
`work/cd06f3be-baseline-sampler`. Operator publishes after verification; no push,
workflow, required CI, release, main, #94 or #98 changes. The existing push
workflow does not trigger on this new branch. No hosted rerun is claimed.

## Evidence boundary

Reported attempt `48183651249` reached 480 seconds during baseline recheck,
after all 1711 initial tests reached 100%, before candidate mutants. Reported
artifact `16228219589` has an empty `planner.stacks.log` despite a separate FD.
Pytest 9.0.3's `pytest_exception_interact` and `pytest_enter_pdb` cancel the
process-global faulthandler timer: a plausible mechanism, **not attribution for
that hosted run**. The controller's isolation investigation remains separate.
Historic selector plans/target replay remain in `targeted-host-preflight.md`;
this change makes no hosted parity, historical identity or mutant-verdict claim.

## Implementation and limitations

`scripts/baseline_observer.py` replaces the probe's timer-based launcher with a
Python daemon using `sys._current_frames()` for the main thread only. The
exclusive `*.stacks.log` is now JSON Lines, not faulthandler text. Its independent
file is unaffected by pytest capture. Every record is flushed to the OS (not an
fsync/power-loss guarantee). Frames contain filename, line and function only:
no source lines, locals, exception values or environment. Existing receipts
still hash the file.

Default cadence is 45 seconds plus an immediate startup sample. Cadence and
duration must be positive and finite. Sampling stops at the monotonic outer
lane deadline, or is joined/closed on normal exit. The existing parent timeout
kills/reaps a stuck lane and writes its timeout receipt.

The explicitly loaded probe installs initial node progress and wraps the real
`engine.run_baseline` seam. It flushes baseline-start/end, node-start/end and
setup/call/teardown outcomes. During baseline it adds an observer plugin to
nested pytest sessions, restoring `pytest.main` in `finally` and the baseline
binding at outer cleanup. It does not filter/reorder items, edit reports, change
baseline arguments/results or dispatch mutants. Latest unmatched node-start
identifies the active test; latest report gives its last completed phase.
Collection/setup stalls are visible in stacks before reports exist.

**GIL limitation:** a C extension holding the GIL can prevent sampling/progress
and delay the sampler deadline. Parent timeout remains independent. No extra
signal handler is installed: blindly choosing SIGUSR1/SIGUSR2 can conflict with
the application/runner. A separately reserved signal, registered explicitly via
`faulthandler.register(signal, file=dedicated_fd)` and parent-triggered before
kill, could supply a GIL-independent fallback. Such registration is independent
of timer cancellation but requires choosing an unowned signal. Current silence
cannot distinguish GIL starvation, process death or I/O failure. No new runtime
dependency or permissions are required.

## Focused proof

Local Python **3.13.13**, pytest **9.0.3**, pytest-describe **3.1.0**, locked dev
and Django dependencies; not hosted Python 3.13.18. Commands:

```sh
python -m pytest --collect-only -q tests/test_baseline_observer.py tests/test_targeted_host_probe.py
python -m pytest -q tests/test_baseline_observer.py tests/test_targeted_host_probe.py --basetemp=/tmp/observer-fixtures
```

**8 collected; 8 passed in 7.74s.** All generated tests use `describe_*` / `it_*`,
including the intentionally failing nested fixture. The four-lane tiny fixture
asserts exact two node IDs, identical initial/baseline order and passing call
outcomes, unchanged live/sealed timing routing, no dispatch, and reversed
selectors rejected. The timeout fixture finishes its initial run, enters the
real baseline, runs a nested pytest failure, and confirms that the actual caller
of cancellation was `pytest_exception_interact`. Nested exit code 1 is expected;
the outer fixture then blocks and is killed at 5 seconds.

The retained timeout file has **47** main-thread samples inside
`it_waits_under_capture` from approximately **0.307s to 4.929s**, plus baseline
start/current-node progress, without the captured-output marker. Receipt hashes,
absence of plan/snapshot on timeout, bounded sampler stop and metadata-only
frames are asserted. No broad suite or target replay was run.

Checkout-local proof (raw logs not committed): `.git/observer-tools/proof.json`
and `.git/observer-tools/verified-fixtures/`. These are not published artifacts.
SHA-256:

- collection: `b13462dbc4046e1935470526b68c304d247d08cacdf06f1ad97be43aa5b1bb0a`
- results: `21c18b3c4810a08d4b608bfaff8176b352793d49dccc92df33cd17a602d24282`
- timeout stacks: `8be0f8b9d42a6aaffe0785bc6157efe2da16a36d133981a13d85b72a8dadacc8`
- proof manifest: `8a618237fd75f435ff5ad801795cb223c31db5e454083d9cc8e2abb8e77a436f`

A proof-retention attempt with basetemp inside `.git` failed the tiny serial lane
because nested pytest resolved rootdir to `/work`; it is not passing proof. The
successful run used external `/tmp` fixtures, copied afterward for retention.
Use an external basetemp when reproducing.
