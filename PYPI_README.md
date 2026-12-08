# pytest-leela

**Type-aware mutation testing for Python, integrated with pytest.**

Leela makes small changes to your code and runs the tests that cover each change.
Surviving mutations reveal behavior your tests may not check. Type annotations
prune unsuitable mutations, and import hooks apply changes without editing source files.

Requires **Python 3.12+** and **pytest 7.0+**.

```bash
python -m pip install pytest-leela
python -m pytest --leela --target src/your_package
```

Replace `src/your_package` with your source file or directory and run from your
project root with its tests and dependencies installed. Start with passing tests.

Reports distinguish killed, survived, timeout and error verdicts. The displayed
score is killed / (killed + survived), excluding timeouts and errors. Surviving
mutants fail the session; errors do too by default. Check pytest's exit status.
Add `--leela-html report.html` for a self-contained interactive report.

- [Working quick start](https://github.com/markng/pytest-leela/blob/main/README.md#quick-start)
- [Documentation](https://github.com/markng/pytest-leela/blob/main/docs/README.md)
- [Results and verdicts](https://github.com/markng/pytest-leela/blob/main/docs/results.md)
- [Configuration](https://github.com/markng/pytest-leela/blob/main/docs/configuration.md)
- [Source and issues](https://github.com/markng/pytest-leela)
- [Changelog](https://github.com/markng/pytest-leela/blob/main/CHANGELOG.md)

[MIT licensed](https://github.com/markng/pytest-leela/blob/main/LICENSE).
