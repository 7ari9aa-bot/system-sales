"""كل جدول بتملكه وحدات apparel لازم يكون له schema معلن، والقرار مكتوب.

الترحيل `fe2026112801` نقل وحدات التجارة وسكت، وقال بصراحة إن جداول التحليلات والتسويق
والمحادثات والـAI قعدت في public "لحد ما ملكيتها تتحسم". اتحددت الملكية في `fe2026112802`
بالقاعدة اللي الكود بيتبعها أصلاً: كل حقيقة عن المحل ملك المحل، والهوية والاشتراكات والأمان
والنشر والمزودين الخارجيين مش ملكه.

التست ده بيقفل الباب اللي دخلت منه الفجوة: جدول جديد في أي وحدة apparel لازم يظهر إما في
قائمة نقل أو في قائمة "يفضل في public" ومعاه السبب. مفيش جدول بلا قرار.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "migrations" / "versions"
MODULES = BACKEND / "app" / "applications" / "apparel" / "modules"
FIRST_SPLIT = VERSIONS / "fe2026112801_apparel_schema_split.py"
SECOND_SPLIT = VERSIONS / "fe2026112802_apparel_schema_split_rest.py"


def _load(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _module_tables() -> set[str]:
    """Every table a module under ``applications/apparel`` declares in a model."""
    found: set[str] = set()
    for path in MODULES.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        found |= set(re.findall(r'__tablename__\s*=\s*"([^"]+)"', text))
    return found


class TestEveryTableHasAVerdict:
    def test_no_module_table_is_left_without_a_decision(self) -> None:
        first = _load(FIRST_SPLIT, "split_one")
        second = _load(SECOND_SPLIT, "split_two")
        decided = (
            set(first.APPAREL_TABLES)
            | set(second.COMMERCE_TABLES)
            | set(second.AGENT_TABLES)
            | set(second.CONVERSATION_TABLES)
            | set(second.STAYS_IN_PUBLIC)
        )
        undecided = _module_tables() - decided
        assert not undecided, (
            "these apparel tables have no schema decision: add each to a move list in "
            f"{SECOND_SPLIT.name} or to STAYS_IN_PUBLIC with its reason: {sorted(undecided)}"
        )

    def test_every_table_that_stays_has_a_written_reason(self) -> None:
        second = _load(SECOND_SPLIT, "split_two")
        for table, reason in second.STAYS_IN_PUBLIC.items():
            assert reason and len(reason) > 15, f"{table} stays in public with no reason"

    def test_a_table_cannot_be_both_moved_and_left(self) -> None:
        first = _load(FIRST_SPLIT, "split_one")
        second = _load(SECOND_SPLIT, "split_two")
        moved = (
            set(first.APPAREL_TABLES)
            | set(second.COMMERCE_TABLES)
            | set(second.AGENT_TABLES)
            | set(second.CONVERSATION_TABLES)
        )
        overlap = moved & set(second.STAYS_IN_PUBLIC)
        assert not overlap, f"moved and kept at the same time: {sorted(overlap)}"


class TestTheMoveItself:
    def test_the_second_split_follows_the_first(self) -> None:
        second = _load(SECOND_SPLIT, "split_two")
        first = _load(FIRST_SPLIT, "split_one")
        assert second.down_revision == first.revision

    def test_a_table_already_moved_is_skipped(self) -> None:
        source = SECOND_SPLIT.read_text(encoding="utf-8")
        # الحارس: to_regclass على الطرفين، والنقل جوه الشرط مش بره.
        assert "to_regclass('public." in source
        assert "to_regclass('apparel." in source
        guard = source.index("to_regclass('apparel.")
        move = source.index("SET SCHEMA apparel")
        assert guard < move

    def test_downgrade_puts_every_moved_table_back(self) -> None:
        second = _load(SECOND_SPLIT, "split_two")
        source = SECOND_SPLIT.read_text(encoding="utf-8")
        downgrade = source[source.index("def downgrade() -> None:") :]
        assert "CONVERSATION_TABLES + AGENT_TABLES + COMMERCE_TABLES" in downgrade
        for table in second.COMMERCE_TABLES:
            assert table in source
