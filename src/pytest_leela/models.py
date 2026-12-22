"""Data models for mutation testing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

MutantStatus = Literal["killed", "survived", "error"]


@dataclass
class EnrichmentStats:
    """Breakdown of how mutation points received their inferred type.

    ``from_annotations`` counts points whose type came from a parameter
    annotation, return-type annotation, or a literal constant in the operand.

    ``from_assignment_dataflow`` counts points whose type was resolved via the
    assignment environment — i.e. the type flowed from a local-variable
    assignment (``x = 5``, ``x: int = ...``) rather than from a declared
    parameter or return annotation.

    A single point is counted in exactly one bucket.  Points that received no
    type information are counted in neither.
    """

    from_annotations: int = 0
    from_assignment_dataflow: int = 0

    def __add__(self, other: EnrichmentStats) -> EnrichmentStats:
        return EnrichmentStats(
            from_annotations=self.from_annotations + other.from_annotations,
            from_assignment_dataflow=self.from_assignment_dataflow
            + other.from_assignment_dataflow,
        )


@dataclass(frozen=True)
class MutationPoint:
    """A location in source code where a mutation can be applied."""

    file_path: str
    module_name: str
    lineno: int
    col_offset: int
    node_type: str  # "BinOp", "Compare", "BoolOp", "UnaryOp", "Return"
    original_op: str  # "Add", "Lt", "And", "True", etc.
    inferred_type: str | None  # "int", "str", "bool", "Optional[int]", None
    # BinOps can share their start (a + b + c); the full span identifies one.
    # Defaults preserve manually constructed historical mutation points.
    end_lineno: int | None = None
    end_col_offset: int | None = None


@dataclass(frozen=True)
class Mutant:
    """A specific mutation to apply."""

    point: MutationPoint
    replacement_op: str
    mutant_id: int


@dataclass(frozen=True)
class MutationProgress:
    """A CLI progress snapshot; completed includes every recorded outcome."""

    phase: Literal["baseline", "mutation", "memory limit", "done"]
    completed: int
    runnable: int
    pruned: int
    active: Mutant | None = None


@dataclass(frozen=True)
class MutantTiming:
    """Wall time of one complete runner call, not its reported inner elapsed time."""

    mutant: Mutant
    status: MutantStatus
    wall_time_seconds: float
    # Diagnostic for immediate progress logging; excluded from JSONL.
    error: str | None = None
    # Status remains the legacy scoring status for existing observers.
    timed_out: bool = False


@dataclass
class MutantResult:
    """Result of testing a single mutant."""

    mutant: Mutant
    killed: bool
    tests_run: int
    killing_test: str | None  # Which test killed it
    time_seconds: float
    test_ids_run: list[str] = field(default_factory=list)  # all tests executed
    killing_tests: list[str] = field(default_factory=list)  # all failing tests
    # Why no trustworthy verdict was possible (crash, usage error, zero
    # tests, or inconclusive failure after zero or positive call counts).
    # Errors are excluded from the score; set only when ``killed`` is False.
    error: str | None = None
    # Set by Engine when it measures the full runner call. The inner attempt's
    # elapsed time remains in time_seconds, even for a confirmed failure.
    wall_time_seconds: float | None = None
    # Fresh call-phase failure only; never a timeout or confirmed setup error.
    verified_killing_test: str | None = None

    def __post_init__(self) -> None:
        if self.killed and self.error is not None:
            raise ValueError(
                f"a killed mutant cannot also carry an error: {self.error!r}"
            )

    @property
    def reporting_status(self) -> Literal["killed", "survived", "timeout", "error"]:
        """Display-only outcome; legacy status/scoring deliberately stay unchanged."""
        if self.killed and self.killing_test == "<timeout>":
            return "timeout"
        return self.status

    @property
    def status(self) -> MutantStatus:
        """``"killed"``, ``"survived"`` or ``"error"``."""
        if self.killed:
            return "killed"
        if self.error is not None:
            return "error"
        return "survived"


@dataclass
class CoverageMap:
    """Maps source lines to the tests that execute them."""

    line_to_tests: dict[tuple[str, int], set[str]] = field(default_factory=dict)
    test_times: dict[str, float] = field(default_factory=dict)

    def tests_for(self, file_path: str, lineno: int) -> set[str]:
        return self.line_to_tests.get((file_path, lineno), set())

    def add(self, file_path: str, lineno: int, test_id: str) -> None:
        key = (file_path, lineno)
        if key not in self.line_to_tests:
            self.line_to_tests[key] = set()
        self.line_to_tests[key].add(test_id)


@dataclass
class RunResult:
    """Complete result of a mutation testing run."""

    target_files: list[str]
    total_mutants: int
    mutants_tested: int
    mutants_pruned: int  # Removed by type analysis
    results: list[MutantResult]
    wall_time_seconds: float
    coverage_map: CoverageMap | None = None
    target_sources: dict[str, str] = field(default_factory=dict)  # file_path -> source
    enrichment_stats: EnrichmentStats = field(default_factory=EnrichmentStats)
    diff_base: str | None = None  # --diff ref that was active, or None for full run

    # Deliberately not MutantResults: no runner verdict exists for deferred work.
    deferred: list[Mutant] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.deferred and self.mutants_tested + self.mutants_pruned == self.total_mutants

    @property
    def killed(self) -> int:
        return sum(1 for r in self.results if r.killed)

    @property
    def survived(self) -> list[MutantResult]:
        return [r for r in self.results if r.status == "survived"]

    @property
    def errors(self) -> list[MutantResult]:
        """Mutants without a trustworthy verdict; never scored."""
        return [r for r in self.results if r.status == "error"]

    @property
    def mutants_scored(self) -> int:
        """Mutants with a real verdict (killed or survived)."""
        return self.mutants_tested - len(self.errors)

    @property
    def mutation_score(self) -> float:
        if self.mutants_scored == 0:
            return 0.0
        return self.killed / self.mutants_scored * 100.0
