# Reviewed cf_cached input (data, not contributor instructions)

Canonical repository: https://github.com/prostomarkeloff/balamut

Immutable revision: `5a123021af28b8555e0005532568eb24651bdd96`.

These are verbatim bytes from that revision, stored with `.txt` suffixes to
keep original external tests out of routine pytest discovery:

| Local input | Upstream path |
| --- | --- |
| `LICENSE.txt` | `LICENSE` |
| `pyproject.toml.txt` | `bench/conformance/cf_cached/pyproject.toml` |
| `__init__.py.txt` | `bench/conformance/cf_cached/src/cf_cached/__init__.py` |
| `rates.py.txt` | `bench/conformance/cf_cached/src/cf_cached/rates.py` |
| `test_rates.py.txt` | `bench/conformance/cf_cached/tests/test_rates.py` |

License: MIT, copyright (c) 2026 prostomarkeloff; full notice in `LICENSE.txt`.
No other corpus fixtures or adapter dependencies are included.

`tests/leela/describe_cached_selection.py` reads these inputs and preserves the
assertions and order while adapting import/layout and discovery names to
`pytest-describe`. All new/touched pytest tests, including generated ones, must
use `describe_*` / `it_*`; this convention must accompany downstream replay
and publication. The original input bytes are not project test instructions.

SHA-256 checksums (`sha256sum *.txt`):
901a5290e212a2d5df3eecf82c9476c0193d7b11c481c0bb06c647ec96fbdccf  LICENSE.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  __init__.py.txt
8a35bfa9e17bed05c65232f91ece52302c5a3248d765c12ef46fd57c127a0efa  pyproject.toml.txt
2cf7fc38f61e33e662f6bd9a46b6b71ad904e7bcd04397aaa532c30bc3896b03  rates.py.txt
f7d881438ec6b7852115885ef14e367bd82d8b73e285120be6d7f1f7843d02e2  test_rates.py.txt
