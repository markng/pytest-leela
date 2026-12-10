"""Independent ownership boundary for destructive package namespace changes.

Candidate discovery is deliberately separate from this invariant: restoring
sys.modules cannot repair attributes deleted from retained runtime packages.
"""

from __future__ import annotations

import os
import site
import sys
import sysconfig
import types


# Capture the interpreter boundary once, outside the mutable selection code.
# Resolve filesystem aliases on both sides: e.g. Homebrew sysconfig roots
# can use a symlink while module files live in the Cellar Framework tree.
# Trailing separators keep sibling names from matching as path prefixes.
# An environment containing the checkout cannot exclude the checkout itself;
# installed-package path segments still protect its third-party modules.
_cwd = os.path.join(os.path.realpath(os.getcwd()), "")
_ENVIRONMENT_ROOTS = tuple(
    root
    for root in {
        os.path.join(os.path.realpath(path), "")
        for path in (
            sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
            *site.getsitepackages(), site.getusersitepackages(),
            sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib"),
        )
    }
    if not _cwd.startswith(root)
)
_RUNTIME_PREFIXES = ("pytest_leela", "_pytest", "pytest", "pluggy", "py", "_py")


def detach_owned_child(
    name: str, module: types.ModuleType, parent: types.ModuleType
) -> None:
    """Detach only an exact application package child, never runtime bindings.

    Inspect dictionaries, not dynamic attributes: package __getattr__ can
    import children and is not evidence that a package owns a binding.
    Modules without a file (including synthetic application packages) remain
    eligible; built-in/frozen modules and interpreter infrastructure do not.
    """
    namespace = vars(module)
    filename = namespace.get("__file__")
    spec = namespace.get("__spec__")
    if getattr(spec, "origin", None) in ("built-in", "frozen"):
        return
    if name.split(".", 1)[0] in _RUNTIME_PREFIXES:
        return
    if isinstance(filename, str):
        path = os.path.realpath(filename)
        if path.startswith(_ENVIRONMENT_ROOTS):
            return
        # Match ProjectModuleScope's segment rule: a checkout may itself
        # live below a directory called site-packages or dist-packages.
        # Only segments *inside* that checkout identify installed packages.
        # Resolve cwd here because pytest can change it after plugin import.
        cwd = os.path.join(os.path.realpath(os.getcwd()), "")
        package_path = path[len(cwd):] if path.startswith(cwd) else path
        if {"site-packages", "dist-packages"}.intersection(package_path.split(os.sep)):
            return
    _, _, child_name = name.rpartition(".")
    namespace = vars(parent)
    if "__path__" in namespace and namespace.get(child_name) is module:
        del namespace[child_name]
