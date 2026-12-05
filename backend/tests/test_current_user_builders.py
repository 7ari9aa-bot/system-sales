"""Every builder of the signed-in account must answer the row, not the default.

``/auth/me`` was the one builder that left ``email_verified`` out, so the schema
default ``False`` answered for every account: a person who had just proven their
inbox still read as unverified on the screen that asks this endpoint. The same
omission would have hidden the phone and job title they filled in themselves.

The guard reads the source instead of a fixture because the bug is an omission
in a constructor, and a new builder added later is exactly the case that would
bring it back.
"""

from __future__ import annotations

import pathlib
import re

ROUTERS = pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "identity" / "routers"

# Fields that must come from the user row wherever the account is built.
REQUIRED = ("email_verified", "phone", "job_title")


def _builders() -> list[tuple[str, str]]:
    found = []
    for path in ROUTERS.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"schemas\.CurrentUser\(", source):
            depth, i = 0, match.end() - 1
            while i < len(source):
                if source[i] == "(":
                    depth += 1
                elif source[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            label = f"{path.name}:{source[:match.start()].count(chr(10)) + 1}"
            found.append((label, source[match.start():i]))
    return found


def test_every_current_user_builder_answers_the_row() -> None:
    builders = _builders()
    assert builders, "no CurrentUser builder found — the guard would pass on nothing"
    missing = {
        where: [field for field in REQUIRED if f"{field}=" not in body]
        for where, body in builders
    }
    missing = {where: fields for where, fields in missing.items() if fields}
    assert not missing, f"builders answering schema defaults instead of the row: {missing}"
