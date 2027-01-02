"""Benchmarks must import canonical constants, never re-hardcode them (#176).

PR #175 moved every benchmarks-local copy onto its RoboArm-owned source
(``scenario_names()``, ``intent.PROMPT_VERSION``, ``settings.CATALOG_URL``,
``verification.STRICT_PLACEMENT_TOLERANCE_CM``), but reintroducing a literal
under ``benchmarks/`` was caught only by review/grep. This guard is that grep
as an automated, AST-based test over ``benchmarks/**/*.py`` (the git-ignored
third-party ``benchmarks/upstream/`` checkout is excluded):

- no string literal may contain the prompt-version stem or the catalog host;
- no tuple/list/set/dict literal may enumerate three or more canonical
  scenario names (single-scenario defaults in the converted adapters are
  legitimate and stay allowed; a catalog enumeration must call
  ``scenario_names()``);
- in ``benchmarks/converted/`` adapters, no tolerance-named assignment,
  dict entry, or keyword may take a numeric literal, and no string may carry
  a hardcoded ``within N cm`` placement prose (the canonical value renders
  through an f-string instead). A bare ``3.0`` ban is deliberately *not*
  used: converted adapters legitimately carry many numeric literals
  (coordinates, seeds, variation), so tolerance semantics are matched by
  name/key/prose shape rather than by value.

Docstrings are exempt (prose mentions are not code constants), as are docs
and ``tests/`` -- this file holds the single ``CATALOG_URL`` pin below.

Prose scenario counts in docs/README are deliberately not guarded: a cheap
regex cannot tell a total ("all seven scenarios") from a subset instruction
("pass two scenarios", docs/MODEL_EVALUATION.md), and ``docs/audits/`` are
dated snapshots that must not churn. ``test_evaluation_suite`` pinning
``len(scenario_names()) == 7`` forces the conscious review update when the
catalog grows; that is the accepted disposition for that sub-item.
"""
import ast
import re
import unittest
from pathlib import Path

from roboarm import settings
from roboarm.scenarios import scenario_names

REPOSITORY = Path(__file__).resolve().parents[1]
BENCHMARKS = REPOSITORY / "benchmarks"
FORBIDDEN_SUBSTRINGS = ("bounded-rgbd-next-action", "opencode.ai")
TOLERANCE_NAMES = frozenset({"tolerance_cm", "max_goal_distance_cm"})
_TOLERANCE_PROSE = re.compile(r"\bwithin\s+\d+(?:\.\d+)?\s*cm\b")
_MIN_SCENARIO_ENUMERATION = 3


def _docstring_constant_ids(tree: ast.AST) -> frozenset[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return frozenset(ids)


def _numeric_constant(node: ast.expr | None) -> int | float | None:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    return None


def _is_tolerance_assignment(name: str) -> bool:
    # Exact API field/default names, plus renamed module constants such as
    # ``GOAL_TOLERANCE_CM = 3.0`` (dict keys/keywords stay exact: they are API
    # field names, not local bindings).
    return name in TOLERANCE_NAMES or name.lower().endswith("tolerance_cm")


def _assigned_names(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Attribute):
        return [target.attr]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in target.elts:
            names.extend(_assigned_names(element))
        return names
    return []


def violations_for_source(source: str, *, converted: bool) -> list[str]:
    """Return literal-reintroduction violations in one benchmarks source text."""
    tree = ast.parse(source)
    docstring_ids = _docstring_constant_ids(tree)
    scenario_set = frozenset(scenario_names())
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_ids:
            for forbidden in FORBIDDEN_SUBSTRINGS:
                if forbidden in node.value:
                    violations.append(f"line {node.lineno}: hardcoded {forbidden!r} literal")
            if converted and _TOLERANCE_PROSE.search(node.value):
                violations.append(f"line {node.lineno}: hardcoded tolerance prose {node.value!r}")
        elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            names = {
                element.value
                for element in node.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            } & scenario_set
            if len(names) >= _MIN_SCENARIO_ENUMERATION:
                violations.append(
                    f"line {node.lineno}: hardcoded scenario enumeration {sorted(names)}; "
                    "use scenario_names()"
                )
        elif isinstance(node, ast.Dict):
            keys = {
                key.value
                for key in node.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)
            }
            if len(keys & scenario_set) >= _MIN_SCENARIO_ENUMERATION:
                violations.append(
                    f"line {node.lineno}: hardcoded scenario enumeration {sorted(keys & scenario_set)}; "
                    "use scenario_names()"
                )
            if converted:
                for key, value in zip(node.keys, node.values):
                    if (
                        isinstance(key, ast.Constant)
                        and isinstance(key.value, str)
                        and key.value in TOLERANCE_NAMES
                        and _numeric_constant(value) is not None
                    ):
                        violations.append(
                            f"line {key.lineno}: {key.value} given numeric literal "
                            f"{_numeric_constant(value)!r}; use STRICT_PLACEMENT_TOLERANCE_CM"
                        )
        elif converted and isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if _numeric_constant(value) is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for name in _assigned_names(target):
                        if _is_tolerance_assignment(name):
                            violations.append(
                                f"line {node.lineno}: {name} assigned numeric literal "
                                f"{_numeric_constant(value)!r}; use STRICT_PLACEMENT_TOLERANCE_CM"
                            )
        elif converted and isinstance(node, ast.keyword):
            if node.arg in TOLERANCE_NAMES and _numeric_constant(node.value) is not None:
                violations.append(
                    f"line {node.lineno}: {node.arg} given numeric literal "
                    f"{_numeric_constant(node.value)!r}; use STRICT_PLACEMENT_TOLERANCE_CM"
                )
    return violations


def benchmark_python_files() -> list[Path]:
    return sorted(
        path
        for path in BENCHMARKS.rglob("*.py")
        if "upstream" not in path.relative_to(BENCHMARKS).parts and "__pycache__" not in path.parts
    )


class BenchmarksConstantsTests(unittest.TestCase):
    def test_benchmarks_do_not_rehardcode_canonical_constants(self):
        files = benchmark_python_files()
        relative = {path.relative_to(REPOSITORY).as_posix() for path in files}
        # Non-vacuous: the guard must actually scan the migrated modules.
        for expected in (
            "benchmarks/live_evaluation.py",
            "benchmarks/model_catalog.py",
            "benchmarks/converted/libero_agentic.py",
            "benchmarks/converted/calvin_agentic.py",
            "benchmarks/converted/simpler_agentic.py",
        ):
            self.assertIn(expected, relative)
        violations = []
        for path in files:
            converted = path.relative_to(BENCHMARKS).parts[0] == "converted"
            for violation in violations_for_source(path.read_text(encoding="utf-8"), converted=converted):
                violations.append(f"{path.relative_to(REPOSITORY)}: {violation}")
        self.assertEqual(violations, [])

    def test_guard_catches_reintroduced_literals(self):
        cases = {
            "prompt-version literal": ('PROMPT_VERSION = "bounded-rgbd-next-action-v9"\n', False),
            "catalog-url literal": ('URL = "https://opencode.ai/inference/go/v1/models"\n', False),
            "scenario enumeration": (f"CHOICES = {scenario_names()!r}\n", False),
            "tolerance annotation default": ("tolerance_cm: float = 2.5\n", True),
            "renamed tolerance constant": ("GOAL_TOLERANCE_CM = 3.0\n", True),
            "tolerance dict literal": ('RESULT = {"max_goal_distance_cm": 3.0}\n', True),
            "tolerance keyword literal": ("check(tolerance_cm=2.5)\n", True),
            "tolerance prose": ('RULE = "released within 3 cm of the goal"\n', True),
        }
        for label, (source, converted) in cases.items():
            with self.subTest(label=label):
                self.assertNotEqual(violations_for_source(source, converted=converted), [])

    def test_guard_allows_legitimate_uses(self):
        names = scenario_names()
        cases = {
            "docstring prose": (
                '"""Prose may mention bounded-rgbd-next-action and opencode.ai."""\nVALUE = 1\n',
                False,
            ),
            "single scenario default": (f"scenario: str = {names[0]!r}\n", False),
            "two-scenario subset": (f"PAIR = ({names[0]!r}, {names[1]!r})\n", False),
            "tolerance via canonical constant": (
                "tolerance_cm: float = STRICT_PLACEMENT_TOLERANCE_CM\n",
                True,
            ),
            "tolerance prose via f-string": (
                'RULE = f"released within {STRICT_PLACEMENT_TOLERANCE_CM:g} cm"\n',
                True,
            ),
        }
        for label, (source, converted) in cases.items():
            with self.subTest(label=label):
                self.assertEqual(violations_for_source(source, converted=converted), [])

    def test_catalog_url_is_pinned(self):
        # The single allowed CATALOG_URL literal pin: a typo in settings.py
        # must fail here even though the discovery tests mock urlopen.
        self.assertEqual(settings.CATALOG_URL, "https://opencode.ai/inference/go/v1/models")
        from benchmarks.model_catalog import CATALOG_URL as catalog_url

        self.assertEqual(catalog_url, settings.CATALOG_URL)


if __name__ == "__main__":
    unittest.main()
