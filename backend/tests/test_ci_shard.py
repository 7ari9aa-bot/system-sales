"""Guards for scripts/ci_shard.py, the CI test-suite splitter.

The failure mode these pin is silent test loss: a split that drops,
duplicates or mis-weights files makes CI green while running less than
the suite. DB-free, like the other ops-script contracts.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_ROOT / "scripts"


def _load_script():
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    spec = importlib.util.spec_from_file_location("ci_shard", SCRIPTS_DIR / "ci_shard.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci_shard = _load_script()


def test_split_assigns_every_file_exactly_once() -> None:
    files = [f"tests/test_{i}.py" for i in range(50)]
    weights = {name: float(i % 7 + 1) for i, name in enumerate(files)}
    buckets = ci_shard.split(files, weights, 18)
    flat = [name for bucket in buckets for name in bucket]
    assert sorted(flat) == sorted(files)
    assert all(buckets), "no bucket may be empty"


def test_split_is_deterministic_and_balanced_by_weight() -> None:
    files = [f"tests/test_{i}.py" for i in range(18)]
    weights = {name: 100.0 for name in files}
    weights[files[0]] = 1000.0
    first = ci_shard.split(files, weights, 3)
    assert first == ci_shard.split(files, weights, 3)
    loads = sorted(sum(weights[name] for name in bucket) for bucket in first)
    # The 1000s file sits alone; the seventeen 100s files split 8/9
    # across the other buckets instead of piling onto the first one.
    assert loads == [800.0, 900.0, 1000.0]


def test_real_tree_split_covers_every_test_file() -> None:
    files = ci_shard.test_files()
    assert len(files) > 1000
    weights, _source = ci_shard.load_weights(files, durations_file=Path("/nonexistent"))
    buckets = ci_shard.split(files, weights, 18)
    flat = [name for bucket in buckets for name in bucket]
    assert sorted(flat) == files


def test_durations_weights_fall_back_to_median_for_new_files(tmp_path: Path) -> None:
    durations = tmp_path / "ci_durations.json"
    durations.write_text(
        json.dumps({"tests/test_a.py": 10, "tests/test_b.py": 30, "tests/test_deleted.py": 999})
    )
    files = ["tests/test_a.py", "tests/test_b.py", "tests/test_new.py"]
    weights, source = ci_shard.load_weights(files, durations_file=durations)
    assert weights == {"tests/test_a.py": 10.0, "tests/test_b.py": 30.0, "tests/test_new.py": 20.0}
    assert "2/3" in source


def test_collect_counts_parse_listing(tmp_path: Path) -> None:
    listing = tmp_path / "collect.txt"
    listing.write_text(
        "tests/test_a.py::test_one\n"
        "tests/test_a.py::test_two[param with spaces]\n"
        "tests/voice/test_b.py::TestX::test_three\n"
        "16258 tests collected in 41.50s\n"
    )
    assert ci_shard.collect_counts(listing) == {"tests/test_a.py": 2, "tests/voice/test_b.py": 1}


def test_ast_estimate_counts_parametrize(tmp_path: Path) -> None:
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('x', [1, 2, 3])\n"
        "def test_a(x): pass\n\n"
        "class TestB:\n"
        "    def test_b(self): pass\n"
        "    async def test_c(self): pass\n"
    )
    assert ci_shard.ast_estimate(sample) == 5


def test_junit_durations_sum_per_file(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.test_a" file="tests/test_a.py" name="t1" time="1.5"/>'
        '<testcase classname="tests.test_a" file="tests/test_a.py" name="t2" time="2.25"/>'
        '<testcase classname="tests.voice.test_b" name="t3" time="0.5"/>'
        '<testcase classname="tests.test_c.TestThing" name="t4" time="1.0"/>'
        "</testsuite></testsuites>"
    )
    known = {"tests/test_a.py", "tests/voice/test_b.py", "tests/test_c.py"}
    assert ci_shard.junit_durations([report], known_files=known) == {
        "tests/test_a.py": 3.75,
        "tests/test_c.py": 1.0,
        "tests/voice/test_b.py": 0.5,
    }


def test_annotation_lines_escape_and_chunk() -> None:
    payload = '{"a":"100%\r\n"}' + "x" * 50
    lines = ci_shard.annotation_lines("ci-durations-shard-1", payload, limit=20)
    assert len(lines) > 1
    for line in lines:
        assert line.startswith("::notice title=ci-durations-shard-1 part ")
        assert "\n" not in line and "\r" not in line
    assert "%25" in lines[0] and "%0D%0A" in lines[0]
