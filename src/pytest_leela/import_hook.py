"""Import hook for in-memory AST mutation."""

from __future__ import annotations

import ast
import importlib
import importlib.abc
import importlib.machinery
import os
import sys
import types
from typing import Any

from pytest_leela.ast_analysis import eligible_assignment_rhs, inline_dict_string_values, is_bare_predicate
from pytest_leela.models import Mutant
from pytest_leela.module_bindings import detach_owned_child

# AST operator classes by name
_OP_CLASSES: dict[str, type] = {
    "Add": ast.Add,
    "Sub": ast.Sub,
    "Mult": ast.Mult,
    "Div": ast.Div,
    "FloorDiv": ast.FloorDiv,
    "Mod": ast.Mod,
    "Pow": ast.Pow,
    "Eq": ast.Eq,
    "NotEq": ast.NotEq,
    "Lt": ast.Lt,
    "LtE": ast.LtE,
    "Gt": ast.Gt,
    "GtE": ast.GtE,
    "Is": ast.Is,
    "IsNot": ast.IsNot,
    "In": ast.In,
    "NotIn": ast.NotIn,
    "And": ast.And,
    "Or": ast.Or,
    "UAdd": ast.UAdd,
    "USub": ast.USub,
    "Not": ast.Not,
    "BitAnd": ast.BitAnd,
    "BitOr": ast.BitOr,
    "BitXor": ast.BitXor,
    "LShift": ast.LShift,
    "RShift": ast.RShift,
}


class MutantApplier(ast.NodeTransformer):
    """Apply a single mutation to an AST."""

    def __init__(self, mutant: Mutant) -> None:
        self.mutant = mutant
        self.applied = False

    def visit(self, node: ast.AST) -> Any:
        # Intercept statement probes before the ordinary expression visitors.
        if isinstance(node, ast.stmt) and self._matches(node):
            if (self.mutant.point.node_type == "Statement"
                    and self.mutant.replacement_op == "remove_statement"):
                self.applied = True
                return ast.copy_location(ast.Pass(), node)
            if (self.mutant.point.node_type == "CoarseAssign"
                    and self.mutant.replacement_op == "rhs_to_none"
                    and isinstance(node, (ast.Assign, ast.AnnAssign))
                    and node.value is not None):
                node.value = ast.copy_location(ast.Constant(value=None), node.value)
                self.applied = True
                return node
        return super().visit(node)

    def _matches(self, node: ast.AST) -> bool:
        return (
            hasattr(node, "lineno")
            and node.lineno == self.mutant.point.lineno
            and hasattr(node, "col_offset")
            and node.col_offset == self.mutant.point.col_offset
            and (self.mutant.point.end_lineno is None
                 or getattr(node, "end_lineno", None) == self.mutant.point.end_lineno)
            and (self.mutant.point.end_col_offset is None
                 or getattr(node, "end_col_offset", None) == self.mutant.point.end_col_offset)
        )

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "BinOp":
            op_class = _OP_CLASSES.get(self.mutant.replacement_op)
            if op_class is not None:
                node.op = op_class()
                self.applied = True
        return self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "Compare":
            op_class = _OP_CLASSES.get(self.mutant.replacement_op)
            if op_class is not None:
                # Replace all comparison ops (single comparison case)
                node.ops = [op_class() for _ in node.ops]
                self.applied = True
        return self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "BoolOp":
            op_class = _OP_CLASSES.get(self.mutant.replacement_op)
            if op_class is not None:
                node.op = op_class()
                self.applied = True
        return self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> ast.AST:
        if (
            self.mutant.point.node_type == "DictValue"
            and self.mutant.point.original_op == "str_literal"
            and self.mutant.replacement_op == "empty_str"
        ):
            for value in inline_dict_string_values(node):
                if self._matches(value):
                    value.value = ""
                    self.applied = True
                    break
        return self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign | ast.AnnAssign) -> ast.AST:
        if (
            self.mutant.replacement_op == "rhs_to_none"
            and self.mutant.point.node_type == type(node).__name__
        ):
            rhs = eligible_assignment_rhs(node)
            if rhs is not None and self._matches(rhs):
                node.value = ast.copy_location(ast.Constant(value=None), rhs)
                self.applied = True
        return self.generic_visit(node)

    visit_AnnAssign = visit_Assign

    def visit_AugAssign(self, node: ast.AugAssign) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "AugAssign":
            op_class = _OP_CLASSES.get(self.mutant.replacement_op)
            if op_class is not None:
                node.op = op_class()
                self.applied = True
        return self.generic_visit(node)

    def visit_FunctionDef(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    ) -> ast.AST:
        if (
            self.mutant.point.node_type == "Decorator"
            and self.mutant.replacement_op == "remove_decorator"
        ):
            for index, decorator in enumerate(node.decorator_list):
                if self._matches(decorator):
                    del node.decorator_list[index]
                    self.applied = True
                    break
        return self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_If(self, node: ast.If) -> ast.AST:
        if (
            self._matches(node)
            and self.mutant.point.node_type == "If"
            and self.mutant.replacement_op == "negate_condition"
        ):
            negated = ast.UnaryOp(op=ast.Not(), operand=node.test)
            node.test = ast.copy_location(negated, node.test)
            self.applied = True
        return self.generic_visit(node)

    def _visit_bare_condition(self, node: ast.Assert | ast.While) -> ast.AST:
        if (
            self._matches(node)
            and self.mutant.point.node_type == type(node).__name__
            and self.mutant.replacement_op == "negate_condition"
            and is_bare_predicate(node.test)
        ):
            negated = ast.UnaryOp(op=ast.Not(), operand=node.test)
            node.test = ast.copy_location(negated, node.test)
            self.applied = True
        return self.generic_visit(node)

    visit_Assert = _visit_bare_condition
    visit_While = _visit_bare_condition

    def visit_comprehension(self, node: ast.comprehension) -> ast.AST:
        if (
            self.mutant.point.node_type == "ComprehensionFilter"
            and self.mutant.replacement_op == "negate_condition"
        ):
            for index, test in enumerate(node.ifs):
                if self._matches(test) and is_bare_predicate(test):
                    negated = ast.UnaryOp(op=ast.Not(), operand=test)
                    node.ifs[index] = ast.copy_location(negated, test)
                    self.applied = True
        return self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "IfExp":
            replacement = self.mutant.replacement_op
            if replacement == "swap_branches":
                node.body, node.orelse = node.orelse, node.body
                self.applied = True
            elif replacement == "always_true":
                self.applied = True
                return ast.copy_location(node.body, node)
            elif replacement == "always_false":
                self.applied = True
                return ast.copy_location(node.orelse, node)
        return self.generic_visit(node)

    def visit_Break(self, node: ast.Break) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "Break":
            if self.mutant.replacement_op == "continue":
                self.applied = True
                return ast.copy_location(ast.Continue(), node)
        return self.generic_visit(node)

    def visit_Continue(self, node: ast.Continue) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "Continue":
            if self.mutant.replacement_op == "break":
                self.applied = True
                return ast.copy_location(ast.Break(), node)
        return self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "ExceptHandler":
            replacement = self.mutant.replacement_op
            if replacement == "broaden" and node.type is not None:
                original_type = node.type
                node.type = ast.Name(id="Exception", ctx=ast.Load())
                ast.copy_location(node.type, original_type)
                self.applied = True
            elif replacement == "body_to_raise":
                raise_stmt = ast.Raise()
                ast.copy_location(raise_stmt, node)
                node.body = [raise_stmt]
                self.applied = True
        return self.generic_visit(node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "UnaryOp":
            if self.mutant.replacement_op == "_remove":
                self.applied = True
                return node.operand
            op_class = _OP_CLASSES.get(self.mutant.replacement_op)
            if op_class is not None:
                node.op = op_class()
                self.applied = True
        return self.generic_visit(node)

    def visit_Return(self, node: ast.Return) -> ast.AST:
        if self._matches(node) and self.mutant.point.node_type == "Return":
            node = self._mutate_return(node)
        return self.generic_visit(node)

    def _mutate_return(self, node: ast.Return) -> ast.Return:
        replacement = self.mutant.replacement_op

        if replacement == "False":
            node.value = ast.Constant(value=False)
            self.applied = True
        elif replacement == "True":
            node.value = ast.Constant(value=True)
            self.applied = True
        elif replacement == "None":
            node.value = ast.Constant(value=None)
            self.applied = True
        elif replacement == "negate" and node.value is not None:
            node.value = ast.UnaryOp(op=ast.USub(), operand=node.value)
            self.applied = True
        elif replacement == "negate_expr" and node.value is not None:
            node.value = ast.UnaryOp(op=ast.Not(), operand=node.value)
            self.applied = True
        elif replacement == "remove_negation" and isinstance(node.value, ast.UnaryOp):
            node.value = node.value.operand
            self.applied = True
        elif replacement == "empty_str":
            node.value = ast.Constant(value="")
            self.applied = True
        elif (
            replacement == "expr"
            and node.value is not None
            and isinstance(node.value, ast.Constant)
            and node.value.value is None
        ):
            node.value = ast.Constant(value=True)
            self.applied = True

        return node


def apply_mutation(source: str, mutant: Mutant) -> tuple[str, bool]:
    """Apply a mutation to source code, return (mutated_source_compiled, was_applied)."""
    tree = ast.parse(source)
    applier = MutantApplier(mutant)
    tree = applier.visit(tree)
    ast.fix_missing_locations(tree)
    return tree, applier.applied


def _exception_evidence(
    exc: BaseException, seen: frozenset[int] = frozenset()
) -> tuple[tuple[object, ...] | None, str]:
    """Snapshot identity/message/visible causes, never traceback locations.

    A cycle or unrenderable message leaves useful diagnostics but cannot
    establish recurrence. No live exception/traceback is retained.
    """
    name = type(exc).__qualname__
    identity = f"{type(exc).__module__}.{name}"
    display = name if type(exc).__module__ == "builtins" else identity
    if id(exc) in seen:
        return None, f"{display}: <exception chain cycle>"
    seen = seen | {id(exc)}
    reliable = True
    try:
        message = str(exc)
    except Exception as formatting_error:
        message = f"<message unavailable: {type(formatting_error).__qualname__}>"
        reliable = False
    diagnostic = f"{display}: {message}"
    cause = exc.__cause__
    chain_kind = "caused by"
    if cause is None and not exc.__suppress_context__:
        cause = exc.__context__
        chain_kind = "during handling"
    cause_key: tuple[object, ...] | None = None
    if cause is not None:
        nested_key, cause_text = _exception_evidence(cause, seen)
        reliable = reliable and nested_key is not None
        # Kind and cause contribute together, only when a visible cause exists.
        cause_key = (chain_kind, nested_key)
        diagnostic += f"; {chain_kind}: {cause_text}"
    children: list[tuple[object, ...] | None] = []
    if isinstance(exc, BaseExceptionGroup):
        for child in exc.exceptions:
            child_key, child_text = _exception_evidence(child, seen)
            children.append(child_key)
            reliable = reliable and child_key is not None
            diagnostic += f"; contained: {child_text}"
    key = (
        identity,
        message,
        cause_key,
        tuple(children),
    )
    return key if reliable else None, diagnostic


class MutatingLoader(importlib.abc.Loader):
    """Loader that applies a mutation to source before executing."""

    def __init__(
        self,
        source: str,
        mutant: Mutant | None,
        filename: str,
        import_errors: list[str] | None = None,
    ) -> None:
        self.source = source
        self.mutant = mutant
        self.filename = filename
        # Receives one entry per exception raised while executing the
        # mutated source, so the runner can tell an import broken by the
        # mutant from an unrelated collection error.
        self.import_errors: list[str] = [] if import_errors is None else import_errors
        self._import_failures: list[tuple[str, tuple[object, ...] | None, str]] = []

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> None:
        return None

    def exec_module(self, module: types.ModuleType) -> None:
        # Mirror the attribute population that
        # importlib._bootstrap_external.SourceFileLoader performs via
        # _init_module_attrs before exec.  Without these, code that
        # references __file__ at module scope raises NameError during
        # the mutated import and the mutant is mis-reported as SURVIVED.
        module.__file__ = self.filename
        module.__loader__ = self
        if getattr(module, "__spec__", None) is None:
            module.__spec__ = importlib.machinery.ModuleSpec(
                module.__name__, self, origin=self.filename
            )
        tree = ast.parse(self.source, filename=self.filename)
        if self.mutant is not None:
            tree = MutantApplier(self.mutant).visit(tree)
            ast.fix_missing_locations(tree)
        code = compile(tree, self.filename, "exec")
        try:
            exec(code, module.__dict__)
        except Exception as exc:
            fingerprint, diagnostic = _exception_evidence(exc)
            self._import_failures.append((module.__name__, fingerprint, diagnostic))
            self.import_errors.append(f"{module.__name__}: {diagnostic}")
            raise


class MutatingFinder(importlib.abc.MetaPathFinder):
    """Meta path finder that intercepts imports of target modules."""

    def __init__(
        self,
        target_modules: dict[str, str],
        mutant: Mutant,
    ) -> None:
        # target_modules: {module_name: source_code}
        self.target_modules = target_modules
        self.mutant = mutant
        # Exceptions raised while executing a mutated module (see
        # MutatingLoader.import_errors).
        self.import_errors: list[str] = []
        self._import_failures: list[tuple[str, tuple[object, ...] | None, str]] = []
        self._module_to_file: dict[str, str] = {}

    def set_file_paths(self, module_to_file: dict[str, str]) -> None:
        self._module_to_file.update(module_to_file)

    def find_spec(
        self,
        fullname: str,
        path: Any = None,
        target: Any = None,
    ) -> importlib.machinery.ModuleSpec | None:
        if fullname in self.target_modules:
            filename = self._module_to_file.get(fullname)
            point = self.mutant.point
            owns_mutant = fullname == point.module_name
            if filename is None:
                filename = f"<mutated:{fullname}>"
            elif owns_mutant and filename != point.file_path:
                # Two import roots can yield the same module name for different files.
                owns_mutant = os.path.realpath(filename) == os.path.realpath(point.file_path)
            loader = MutatingLoader(
                self.target_modules[fullname],
                self.mutant if owns_mutant else None,
                filename,
                self.import_errors,
            )
            loader._import_failures = self._import_failures
            # Match SourceFileLoader: importing pkg.__init__ (or __init__)
            # loads an ordinary module, even though its filename is __init__.py.
            is_package = (
                os.path.basename(filename) == "__init__.py"
                and fullname.rsplit(".", 1)[-1] != "__init__"
            )
            spec = importlib.machinery.ModuleSpec(
                fullname, loader, origin=filename, is_package=is_package
            )
            if is_package:
                # Preserve relative imports and child lookup for initializers.
                spec.submodule_search_locations = [os.path.dirname(filename)]
            return spec
        return None


def install_hook(
    target_modules: dict[str, str],
    mutant: Mutant,
    module_to_file: dict[str, str] | None = None,
) -> MutatingFinder:
    """Install a mutating import hook. Returns the finder for later removal."""
    finder = MutatingFinder(target_modules, mutant)
    if module_to_file:
        finder.set_file_paths(module_to_file)
    sys.meta_path.insert(0, finder)
    return finder


def remove_hook(finder: MutatingFinder) -> None:
    """Remove a previously installed import hook."""
    try:
        sys.meta_path.remove(finder)
    except ValueError:
        pass


def _evict_module(name: str) -> None:
    """Evict a module and detach its exact reference on a live package parent."""
    module = sys.modules.pop(name, None)
    if module is None:
        return
    parent_name, _, _ = name.rpartition(".")
    parent = sys.modules.get(parent_name)
    # Use the namespace directly: package __getattr__ may import the child.
    # Non-packages can expose compatibility aliases (e.g. os.path); evicting
    # their cache entries must not remove those attributes.
    if parent is not None:
        detach_owned_child(name, module, parent)


def clear_target_modules(module_names: list[str]) -> None:
    """Remove target modules from sys.modules to force re-import."""
    for name in module_names:
        target_parts = name.split(".")
        _evict_module(name)
        # Also clear submodules
        to_remove = [k for k in sys.modules if k.startswith(name + ".")]
        for k in to_remove:
            # Candidate discovery is not authority to detach a live package
            # binding. Check ownership independently, by module-name components,
            # so a broadened candidate filter cannot evict unrelated modules.
            if k.split(".")[:len(target_parts)] == target_parts:
                _evict_module(k)
