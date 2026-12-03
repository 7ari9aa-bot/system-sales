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
