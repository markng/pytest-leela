# 0.25.0 release record

Status: preparation only; publication is **blocked**, not authorized yet.
Mark approved ownership conditional on normal hosted checks. No tag or publication.

## Provenance and documentation

- Last release: `v0.24.2`, `34eaa462c5561ca0182a6901ef9202d8238cc622`.
- Canonical main used: `0b347e71cb63b805d765da180dd697d4b7bd3a21`.
- Independent branch: `release/0.25.0-preparation`.
- [CHANGELOG](../CHANGELOG.md): release notes;
  [README](../README.md): JSONL, shard verification and selection trace guidance.
- `pyproject.toml`, `src/pytest_leela/__init__.py` and `uv.lock` agree on
  0.25.0. Regenerated using hosted checker version uv 0.11.19; no dependency
  version changes. Lock check, sdist and wheel builds pass locally.

## Installed-wheel checks

Reuse existing regression suites, not new release-only tests. Python 3.13.13,
installed wheel (not editable), seven suites:

1. `tests/leela/describe_mutant_events.py`
2. `tests/leela/test_timeout_events.py`
3. `tests/leela/test_runner_deadline.py`
4. `tests/leela/test_package_initializers.py`
5. `tests/leela/test_selection_trace.py`
6. `tests/leela/test_shard_cli.py`
7. `tests/leela/test_reporting_outcomes.py`

121 passed in 28.97s. Verified site-packages import and module/distribution
versions 0.25.0. Copied tests outside the checkout with an explicit empty pytest
config to prevent source injection. Initial run inherited parent config and
failed (53 failed, 68 passed); that contaminated run is not release evidence.
The prior seven-check artifact mentioned in the request was unavailable here;
these are fresh runs of existing suites, not recovered historical evidence.
Local checks do not replace hosted gates.

## Mandatory gates and continued ownership

Coordinate with the existing release watch; do not start a competing publisher.
Record fresh hosted results and exact SHAs before proceeding.

- [ ] #86, head `453f4ea8d6811cc0a5644ec5e4a14b193df9b626`, must pass
  normal hosted checks including **both** mutation jobs. It tests survivor 914.
  Do not edit that branch. Both builds remain in progress in this snapshot:
  <https://github.com/markng/pytest-leela/actions/runs/47936534850>.
- [ ] Integrate #86 through the normal canonical PR path only after it passes.
- [ ] Integrate release prep normally, reconcile against then-current canonical
  main and validate final metadata, lock and contents again. Finalize changelog
  date before exact release-main checks, not after them.
- [ ] Require every normal hosted gate on the **exact integrated release-main
  SHA**: lockfile, pytest floor and both full mutation jobs. Earlier PR/main or
  local results are not substitutes.
- [ ] Only after those gates pass, mark publication authorized in the existing
  watch with exact SHA and run URLs.
- [ ] Use unchanged trusted release flow: release `v0.25.0` at that verified SHA,
  triggering `.github/workflows/publish.yml` (PyPI environment and OIDC).
  No manual credential upload or release workflow edits.
- [ ] Verify publish success and artifacts, then in a fresh external environment
  install `pytest-leela==0.25.0` **from PyPI**, not local wheel/editable source.
  Verify module/distribution versions and plugin help; run a tiny real mutation
  smoke test. Save evidence before calling release complete. Local wheel checks
  above are not the required post-publication install.

Cache speed benchmarking is **not a release gate**. No pending run is claimed green.
