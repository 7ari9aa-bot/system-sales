"""Revisions and structured diffs.

Every edit to a spec is a new revision chained to its parent by hash, with a
field-level structured diff (paths added / removed / changed) — never a
free-text "changed some stuff". Materiality decides whether an existing
approval survives: anything a customer would see or pay differently is
material; provenance-only bookkeeping is not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .canonical import hash_canonical
from .compiler import spec_hash
from .spec import ContentSpec, to_canonical

# Canonical paths whose change does NOT invalidate an approval.
_NON_MATERIAL_PREFIXES = ("provenance.",)


@dataclass(frozen=True)
class DiffEntry:
    path: str
    change: str  # added | removed | changed
    before: object | None
    after: object | None


@dataclass(frozen=True)
class SpecDiff:
    entries: tuple[DiffEntry, ...]

    @property
    def is_material(self) -> bool:
        return any(
            not entry.path.startswith(_NON_MATERIAL_PREFIXES)
            for entry in self.entries
        )

    def to_canonical(self) -> list[dict]:
        return [
            {
                "path": e.path,
                "change": e.change,
                "before": e.before,
                "after": e.after,
            }
            for e in self.entries
        ]


@dataclass(frozen=True)
class Revision:
    spec_id: str
    revision_number: int
    parent_revision_hash: str | None
    spec_hash: str
    author: str
    created_at: datetime  # supplied by caller; no clock reads in this module
    diff_from_parent: SpecDiff

    @property
    def revision_hash(self) -> str:
        return hash_canonical(
            {
                "spec_id": self.spec_id,
                "revision_number": self.revision_number,
                "parent_revision_hash": self.parent_revision_hash,
                "spec_hash": self.spec_hash,
                "author": self.author,
                "created_at": self.created_at.isoformat(),
                "diff": self.diff_from_parent.to_canonical(),
            }
        )


def diff_specs(before: ContentSpec, after: ContentSpec) -> SpecDiff:
    entries: list[DiffEntry] = []
    _diff_into("", to_canonical(before), to_canonical(after), entries)
    entries.sort(key=lambda e: e.path)
    return SpecDiff(entries=tuple(entries))


def _diff_into(path: str, before: object, after: object, out: list[DiffEntry]) -> None:
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            child = f"{path}{key}" if not path else f"{path}.{key}"
            if key not in before:
                out.append(DiffEntry(child, "added", None, after[key]))
            elif key not in after:
                out.append(DiffEntry(child, "removed", before[key], None))
            else:
                _diff_into(child, before[key], after[key], out)
    elif isinstance(before, list) and isinstance(after, list):
        # Layers/bindings/targets are order-stable in canonical form; index
        # paths keep the diff structured and reviewable.
        for i in range(max(len(before), len(after))):
            child = f"{path}[{i}]"
            if i >= len(before):
                out.append(DiffEntry(child, "added", None, after[i]))
            elif i >= len(after):
                out.append(DiffEntry(child, "removed", before[i], None))
            else:
                _diff_into(child, before[i], after[i], out)
    elif before != after:
        out.append(DiffEntry(path, "changed", before, after))


def make_revision(
    spec: ContentSpec,
    *,
    author: str,
    created_at: datetime,
    parent: Revision | None,
    parent_spec: ContentSpec | None,
) -> Revision:
    if parent is None:
        diff = SpecDiff(entries=())
        number = 1
        parent_hash = None
    else:
        if parent_spec is None:
            raise ValueError("parent_spec required to diff against parent revision")
        if parent.spec_id != spec.spec_id:
            raise ValueError("revision chain cannot switch spec_id")
        diff = diff_specs(parent_spec, spec)
        number = parent.revision_number + 1
        parent_hash = parent.revision_hash
    return Revision(
        spec_id=spec.spec_id,
        revision_number=number,
        parent_revision_hash=parent_hash,
        spec_hash=spec_hash(spec),
        author=author,
        created_at=created_at,
        diff_from_parent=diff,
    )
