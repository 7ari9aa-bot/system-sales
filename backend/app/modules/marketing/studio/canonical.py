"""Canonical JSON + hashing. Same spec + same facts = same hash, always.

Canonical form: UTF-8, keys sorted, no insignificant whitespace, NFC strings
(enforced by spec.to_canonical), Decimals pre-rendered as strings by callers.
No clock, no randomness, no dict-order dependence anywhere in this module.
"""

from __future__ import annotations

import hashlib
import json


def canonical_json(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_canonical(data: object) -> str:
    return sha256_hex(canonical_json(data))
