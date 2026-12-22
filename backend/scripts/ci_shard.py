"""Split the backend test suite across CI shards/groups by measured duration.

Why this exists: the old split balanced test COUNT per shard (one
``pytest --collect-only`` pass in every shard, ~1.5-2.5 min each). Count is
not time: in run 51041847790 the six shards held 2,709-2,710 tests each and
still finished pytest in 17.5 / 29.2 / 35.9 / 50.1 / 52.8 / 53.6 minutes.
The wall clock is the slowest shard, so an even count split wasted most of
the parallelism.

Weights, in order of preference:

1. ``tests/ci_durations.json`` — per-file seconds measured by a previous CI
   run (see ``durations`` below). No collection pass at all.
2. A ``pytest --collect-only -q`` listing passed with ``--collect-file`` —
   the old count split, kept as the bootstrap/fallback so a missing or
   deleted durations file degrades to "correct but slower", never to a
   guessed split.
3. A static AST estimate (test functions, literal parametrize multipliers).
   Only for local use; it undercounts generated parametrize cases.

A file missing from the durations file (new test file) gets the median
known weight, so it lands somewhere sane instead of piling onto shard 1.
Entries for deleted files are ignored. The split is deterministic: same
inputs, same buckets, and every test file is assigned exactly once — the
script refuses to emit a split that drops or duplicates a file, because a
silently unassigned file is a test that never runs.

Regenerating the durations file: each CI shard uploads its junit XML and
prints a ``ci-durations-shard-<n>`` notice annotation with the same numbers
(job logs and artifacts are not readable through the API this repo's
automation uses; annotations are). Collect either source and run::

    python scripts/ci_shard.py durations junit-*.xml > tests/ci_durations.json

Refresh it when shard times drift apart again; it is a load-balancing
hint, not a gate, so staleness costs minutes, never correctness.
"""

from __future__ import annotations

import argparse
import ast
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = BACKEND_ROOT / "tests"
DURATIONS_FILE = TESTS_DIR / "ci_durations.json"


def test_files(tests_dir: Path = TESTS_DIR) -> list[str]:
    """Every test file, as backend-relative posix paths, sorted."""
    return sorted(p.relative_to(BACKEND_ROOT).as_posix() for p in tests_dir.rglob("test_*.py"))


def _parametrize_multiplier(decorators: list[ast.expr]) -> int:
    multiplier = 1
    for decorator in decorators:
        if not isinstance(decorator, ast.Call):
            continue
        func = decorator.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "parametrize" and len(decorator.args) >= 2:
            cases = decorator.args[1]
            if isinstance(cases, (ast.List, ast.Tuple)):
                multiplier *= max(len(cases.elts), 1)
    return multiplier


def ast_estimate(path: Path) -> int:
    """Static test-count estimate for one file (fallback weight source)."""
    tree = ast.parse(path.read_text(errors="ignore"))
    total = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test"
        ):
            total += _parametrize_multiplier(node.decorator_list)
        elif isinstance(node, ast.ClassDef):
            class_multiplier = _parametrize_multiplier(node.decorator_list)
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    sub.name.startswith("test")
                ):
                    total += class_multiplier * _parametrize_multiplier(sub.decorator_list)
    return total


def collect_counts(collect_file: Path) -> dict[str, int]:
    """Per-file test counts from a ``pytest --collect-only -q`` listing."""
    counts: dict[str, int] = {}
    for line in collect_file.read_text(errors="ignore").splitlines():
        if "::" in line:
            head = line.split("::", 1)[0].strip()
            if head.endswith(".py"):
                counts[head] = counts.get(head, 0) + 1
    return counts


def load_weights(
    files: list[str],
    durations_file: Path = DURATIONS_FILE,
    collect_file: Path | None = None,
) -> tuple[dict[str, float], str]:
    """Weight per file plus a label naming the source, for the CI log."""
    if durations_file.exists():
        measured = json.loads(durations_file.read_text())
        known = [float(measured[name]) for name in files if name in measured]
        if known:
            fallback = statistics.median(known)
            weights = {name: float(measured.get(name, fallback)) for name in files}
            covered = sum(1 for name in files if name in measured)
            return weights, f"durations ({covered}/{len(files)} files measured)"
    if collect_file is not None and collect_file.exists():
        counts = collect_counts(collect_file)
        if any(counts.values()):
            return (
                {name: float(counts.get(name, 1)) for name in files},
                "collect-only counts (no durations file)",
            )
    return (
        {name: float(ast_estimate(BACKEND_ROOT / name) or 1) for name in files},
        "AST estimate (no durations file, no collect listing)",
    )


def split(files: list[str], weights: dict[str, float], buckets: int) -> list[list[str]]:
    """Greedy longest-processing-time assignment: heaviest file first into
    the currently lightest bucket. Deterministic on ties (name order)."""
    if buckets < 1:
        raise ValueError("buckets must be >= 1")
    assigned: list[list[str]] = [[] for _ in range(buckets)]
    load = [0.0] * buckets
    for name in sorted(files, key=lambda n: (-weights[n], n)):
        target = load.index(min(load))
        assigned[target].append(name)
        load[target] += weights[name] or 1.0
    flat = [name for bucket in assigned for name in bucket]
    if sorted(flat) != sorted(files) or len(flat) != len(set(flat)):
        raise AssertionError("split dropped or duplicated a test file")
    if any(not bucket for bucket in assigned):
        raise AssertionError("split produced an empty bucket")
    return assigned


def _file_from_classname(classname: str, known: set[str]) -> str:
    """Map a junit classname to its test file.

    Reports here carry no ``file=`` attribute, and class-based tests append
    the class name (``tests.test_x.TestY``), so try progressively shorter
    dotted prefixes until one names a real test file.
    """
    parts = classname.split(".")
    for end in range(len(parts), 0, -1):
        candidate = "/".join(parts[:end]) + ".py"
        if candidate in known:
            return candidate
    return classname.replace(".", "/") + ".py"


def junit_durations(
    junit_files: list[Path], known_files: set[str] | None = None
) -> dict[str, float]:
    """Per-file seconds summed from pytest junit XML reports."""
    known = known_files if known_files is not None else set(test_files())
    totals: dict[str, float] = {}
    for junit_file in junit_files:
        root = ET.parse(junit_file).getroot()
        for case in root.iter("testcase"):
            file_name = case.get("file") or _file_from_classname(case.get("classname", ""), known)
            totals[file_name] = totals.get(file_name, 0.0) + float(case.get("time", 0))
    return {name: round(seconds, 2) for name, seconds in sorted(totals.items())}


def annotation_lines(title: str, payload: str, limit: int = 3000) -> list[str]:
    """Workflow-command notice lines carrying ``payload``, chunked.

    The payload is JSON; ``%``, CR and LF must be escaped or the runner
    truncates the command at the first newline. Chunk titles carry the
    part number so a reader can reassemble them in order. The chunk
    limit stays well under GitHub's annotation message cap: at 12000
    the first real harvest (PR #445) came back truncated mid-JSON.
    """
    chunks = [payload[i : i + limit] for i in range(0, len(payload), limit)] or [""]
    lines = []
    for index, chunk in enumerate(chunks, 1):
        escaped = chunk.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        lines.append(f"::notice title={title} part {index}/{len(chunks)}::{escaped}")
    return lines


def _cmd_split(args: argparse.Namespace) -> int:
    files = test_files()
    weights, source = load_weights(
        files,
        durations_file=Path(args.durations),
        collect_file=Path(args.collect_file) if args.collect_file else None,
    )
    buckets = split(files, weights, args.shards * args.groups)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for group in range(1, args.groups + 1):
        bucket = buckets[(args.shard - 1) * args.groups + (group - 1)]
        (out_dir / f"group{group}.txt").write_text("\n".join(sorted(bucket)) + "\n")
        load = sum(weights[name] for name in bucket)
        print(
            f"shard {args.shard}/{args.shards} group {group}/{args.groups}: "
            f"{len(bucket)} files, weight {load:.0f} ({source})",
            file=sys.stderr,
        )
    return 0


def _cmd_durations(args: argparse.Namespace) -> int:
    durations = junit_durations([Path(name) for name in args.junit])
    if args.annotate:
        payload = json.dumps(durations, separators=(",", ":"), sort_keys=True)
        for line in annotation_lines(args.annotate, payload):
            print(line)
    else:
        print(json.dumps(durations, indent=1, sort_keys=True))
    total = sum(durations.values())
    print(f"{len(durations)} files, {total:.0f}s total", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    split_parser = sub.add_parser("split", help="write this shard's group file lists")
    split_parser.add_argument("--shard", type=int, required=True)
    split_parser.add_argument("--shards", type=int, default=6)
    split_parser.add_argument("--groups", type=int, default=3)
    split_parser.add_argument("--out-dir", default="/tmp/ci-shard")
    split_parser.add_argument("--durations", default=str(DURATIONS_FILE))
    split_parser.add_argument("--collect-file", default=None)
    split_parser.set_defaults(func=_cmd_split)

    durations_parser = sub.add_parser("durations", help="per-file seconds from junit XML")
    durations_parser.add_argument("junit", nargs="+")
    durations_parser.add_argument(
        "--annotate",
        metavar="TITLE",
        help="emit notice annotations instead of JSON (readable via the API)",
    )
    durations_parser.set_defaults(func=_cmd_durations)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
