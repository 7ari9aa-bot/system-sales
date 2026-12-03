"""كل إعداد في المحل لازم يكون له قرار: إما الخادم بيقراه فعلًا في منطق، أو مسجّل بقرار مكتوب.

الفجوة اللي الملف ده بيمنعها: `settings/registry.py` بيعرّف مفتاح جديد، الشاشة بتعرضه،
صاحب المحل بيغيّره، ومفيش حاجة في النظام بتقراه — إعداد بيوهم بالتحكم ومفيش له أثر.
الجولة دي قاست كل مفتاح على الكود: مواقع القراءة في `app/` و`frontend/src`، والنتيجة
مدفوعة في `docs/cashier-settings-matrix.md`. الاختبار بيفشل لو مفتاح دخل الـregistry
من غير قراءة في الخادم، أو اختفى من المصفوفة، أو المصفوفة بقت أرقامها مش مطابقة للكود.
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REGISTRY = BACKEND / "app/modules/settings/registry.py"
MATRIX = BACKEND.parent / "docs/cashier-settings-matrix.md"

# الوحدات اللي بتقرا الإعدادات بحكم إنها هي اللي بتعرّفها/بتخدمها، مش منطق بيزنس.
NOT_BUSINESS = ("settings/registry.py", "settings/service.py")


def registry_keys() -> list[str]:
    src = REGISTRY.read_text(encoding="utf-8")
    return re.findall(r'key="([^"]+)"', src)


_BRANCH = re.compile(
    r"\b(if|elif|else|while|and|or|not|in|is)\b|==|!=|>=|<=|<|>|raise|assert|min\(|max\(|any\(|all\("
)

_INDEX: dict[tuple[Path, str], list[str]] = {}


def _index(root: Path) -> dict[str, list[str]]:
    """قراءة واحدة للشجرة كلها بدل ما كل مفتاح يلف على الملفات من جديد."""
    if root in _INDEX:
        return _INDEX[root]
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*")):
        if path.suffix not in {".py", ".js", ".jsx", ".ts", ".tsx"}:
            continue
        rel = str(path.relative_to(BACKEND.parent))
        if rel.endswith(NOT_BUSINESS):
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").split("\n")
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            for match in re.finditer(r'"([a-z_]+\.[a-z0-9_.]+)"|\'([a-z_]+\.[a-z0-9_.]+)\'', line):
                key = match.group(1) or match.group(2)
                sites = found.setdefault(key, [])
                if f"{rel}:{number}" not in sites:
                    sites.append(f"{rel}:{number}")
    _INDEX[root] = found
    return found


def read_sites(key: str, root: Path) -> list[str]:
    return _index(root).get(key, [])


def test_every_registered_setting_is_read_by_the_backend() -> None:
    dead = [key for key in registry_keys() if not read_sites(key, BACKEND / "app")]
    assert dead == [], (
        "إعدادات معرّفة ومحدش بيقراها في الخادم (إعداد بيوهم بالتحكم): " + ", ".join(dead)
    )


def test_matrix_covers_every_registered_setting() -> None:
    matrix = MATRIX.read_text(encoding="utf-8")
    missing = [key for key in registry_keys() if f"`{key}`" not in matrix]
    assert missing == [], "مفاتيح مش موجودة في مصفوفة القرارات: " + ", ".join(missing)


def test_matrix_counts_match_the_code() -> None:
    """لو الكود اتغيّر والمصفوفة ما اتحدّثتش، الصف بيكذب — الاختبار بيقيسه من جديد."""
    matrix = MATRIX.read_text(encoding="utf-8")
    stale: list[str] = []
    for key in registry_keys():
        row = re.search(rf"^\| `{re.escape(key)}` \| (\d+) \| (\d+) \|", matrix, re.MULTILINE)
        assert row is not None, f"صف {key} بصيغة غير مفهومة"
        backend_expected = len(read_sites(key, BACKEND / "app"))
        frontend_expected = len(read_sites(key, BACKEND.parent / "frontend/src"))
        if (int(row.group(1)), int(row.group(2))) != (backend_expected, frontend_expected):
            stale.append(
                f"{key}: المصفوفة {(row.group(1), row.group(2))} والكود "
                f"{(backend_expected, frontend_expected)}"
            )
    assert stale == [], "مصفوفة قديمة: " + "; ".join(stale)


def _branch_counts(root: Path) -> dict[str, int]:
    """لكل مفتاح: كام **موقع قراءة** القيمة فيه بتدخل شرط (يعني الإعداد بيغيّر مسار التنفيذ).

    العدّ بالمواقع مش بالأسطر: السطر الواحد ممكن يذكر المفتاح مرتين، والموقع الواحد
    بيتحسب مرة واحدة زي ما المصفوفة بتتحسب.
    """
    sites: dict[str, set[str]] = {}
    branches: dict[str, set[str]] = {}
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(BACKEND.parent))
        if rel.endswith(NOT_BUSINESS):
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").split("\n")
        for number, line in enumerate(lines):
            for match in re.finditer(r'"([a-z_]+\.[a-z0-9_.]+)"|\'([a-z_]+\.[a-z0-9_.]+)\'', line):
                key = match.group(1) or match.group(2)
                site = f"{rel}:{number + 1}"
                sites.setdefault(key, set()).add(site)
                window = "\n".join(lines[max(0, number - 3): number + 9])
                if _BRANCH.search(window):
                    branches.setdefault(key, set()).add(site)
    return {key: len(branches.get(key, ())) for key in sites}


def test_matrix_verdict_column_matches_the_code() -> None:
    """عمود الحكم في المصفوفة لازم يطابق القياس: منطق (فيه شرط) مقابل مخرج (بلا شرط)."""
    matrix = MATRIX.read_text(encoding="utf-8")
    branches = _branch_counts(BACKEND / "app")
    stale: list[str] = []
    for key in registry_keys():
        row = re.search(rf"^\| `{re.escape(key)}` \| \d+ \| \d+ \| (\d+) \|", matrix, re.MULTILINE)
        assert row is not None, f"صف {key} بصيغة غير مفهومة"
        expected = branches.get(key, 0)
        if int(row.group(1)) != expected:
            stale.append(f"{key}: المصفوفة {row.group(1)} والكود {expected}")
    assert stale == [], "عمود الشرط قديم: " + "; ".join(stale)


def test_every_output_only_setting_has_a_written_reason() -> None:
    """الإعداد اللي بيقراه الخادم بلا شرط لازم يبقى مسجّل بسبب مكتوب، مش سايب بلا حكم."""
    matrix = MATRIX.read_text(encoding="utf-8")
    branches = _branch_counts(BACKEND / "app")
    output_only = [key for key in registry_keys() if branches.get(key, 0) == 0]
    unexplained = [key for key in output_only if f"- `{key}` (" not in matrix]
    assert unexplained == [], "إعدادات بتدخل مخرج بلا سبب مكتوب: " + ", ".join(unexplained)
