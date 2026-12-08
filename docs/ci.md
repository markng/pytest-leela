# CI and experimental ordering

[Documentation index](README.md) · [Project overview](../README.md)

## Ordering tests

`--leela-optimize-order` is an experimental ordering option, off by default—not a
guaranteed speedup. On a cold cache it runs the cheapest covering file blocks first
within adjacent sibling files, using the sum of the selected tests' measured durations. It also
sorts tests by duration within each contiguous collector group. File blocks never
cross directory/package transitions, split files, or files containing selected
parametrized tests. Parametrized items themselves stay put. Ties preserve
collection order and unmeasured tests or files sort last within their group. Leave
optimize-order off if your suite depends on an order set by another collection hook.

On warm runs, the last fresh call-phase killing test for that exact mutation runs
first **once**, only if it is still in the current coverage selection. It must
execute and fail again to kill the mutant; a hint never skips tests or reuses a
verdict. If it survives, the remaining tests run in the same timing order as a
cold run, without repeating the hinted test. A missing/unselected hint is cold.
This promotion can cross the cold ordering's fixture boundaries, so warm runs
also require order-independent tests. The baseline and ordinary tests are not
reordered. Existing first-failure short-circuiting is unchanged.

Hints identify the checkout-relative file, the enclosing function's lexical
name and location-independent AST, and the mutation's position within that
function. Adding a mutant in an unrelated function in the same file does not
discard existing hints. Changed functions use fresh hints; module-level or
ambiguous locations fall back to a conservative file identity. Integer mutant
IDs and absolute checkout paths are never keys. Only a fresh
call-phase failure can become a hint—not timeouts, runner errors, or inconclusive
setup/teardown/import/collection failures and their controls. No extra clean
control is added. Hints contain test node IDs, not verdicts.

The bounded cache is `.pytest_cache/d/leela/order-v2.json` under pytest's root
(or the equivalent under a configured `cache_dir`). `.pytest_cache/` is gitignored;
for a custom cache directory, gitignore that directory too. At most 2,048 hints
and 1 MiB are retained; oldest entries are discarded. Writes use same-directory
atomic replacement. Concurrent writers are last-writer-wins: lost hints only
lose optimization, and readers see complete snapshots. Missing, invalid,
unsupported-version, or unwritable caches behave cold. Disabling the option
never reads or writes hints; `-p no:cacheprovider` keeps timing-only ordering.
Delete the hint file to reset it. Older v1 hints are not used; the first
run with v2 starts cold and can seed a new cache. There is no old-flag alias.

Optimize-order does not run a clean check to verify a call-phase kill after
reordering. **Use it only if you have verified that the selected tests are
order-independent.** For example, if a fast test expects a slower test to
prepare shared state, optimize-order may run it first. That test can fail even
without the mutation, so Leela can report a false kill and inflate the score.
Rerun without `--leela-optimize-order` to compare with the original ordering.

The option does not change which tests are selected, the baseline order, or
the timeout calculation. Leela still uses clean controls for inconclusive
setup, teardown, collection, and import failures.


### Save and restore ordering hints in CI

For warm runs on **GitHub Actions**, restore and save the gitignored v2 hint
file around the test step. Run with the same Leela version and test environment
when you compare timings:

```yaml
- uses: actions/cache@v4
  with:
    path: .pytest_cache/d/leela/order-v2.json
    key: ${{ runner.os }}-leela-order-v2-${{ github.sha }}
    restore-keys: |
      ${{ runner.os }}-leela-order-v2-
- run: python -m pytest --leela --target src/your_package --leela-optimize-order
```

The cache action restores before the test step and saves after a successful job
on a miss. A cache first saved by a pull-request workflow can be reused by
reruns of that PR, but not by the base branch or other PRs. To share a warm
cache across PRs, seed it on the trusted default branch. Check that a fresh
runner actually restores the v2 file before counting on a warm-run speedup.
See [GitHub’s cache scope rules](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache).

For **Forgejo Actions**, use the same path/key/restore/save pattern
with `uses: https://github.com/actions/cache@v4` (or your runner's supported mirror)
on a runner with a configured Actions cache service; `github.sha` is the
compatibility context. Keep your existing checkout/setup/install steps on both
runners. Cache keys should be repository/trust scoped, not shared across untrusted
repositories. If your runner has no cache service, leave it out: runs remain cold
and correct. A restored hint is still only ordering advice, never a saved verdict.


To tune a mixed unit/integration suite, write a fresh `--leela-jsonl results.jsonl`
report. Choose a soft wall-time budget appropriate for your project and look for
killed mutants whose `wall_time_seconds` exceeds it. Use the file and line to
add a cheap covering test that kills the same mutation, then compare the reports
with all integration tests still selected. A budget overrun is a profiling
signal, not a verdict. Surviving mutants may still need every covering test.
