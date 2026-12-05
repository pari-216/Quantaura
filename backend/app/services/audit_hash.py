from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

GENESIS_HASH = "GENESIS"


def compute_entry_hash(prev_hash: str, entry_dict: dict[str, Any]) -> str:
    """
    Compute the SHA-256 hex digest for a single audit log entry.

    We remove `entry_hash` (if present), serialize the remaining fields as
    canonical JSON with sorted keys so dict key order never affects the hash,
    prepend `prev_hash`, and return the SHA-256 hex digest.
    """
    payload = {key: value for key, value in entry_dict.items() if key != "entry_hash"}
    canonical_json = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    raw = f"{prev_hash}{canonical_json}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_chain(entries: Sequence[Any]) -> bool:
    """
    Verify that a list of audit entries forms an unbroken, untampered hash chain.

    Rules checked for every entry in order:
    1. The first entry's `prev_hash` must equal "GENESIS".
    2. Each subsequent entry's `prev_hash` must equal the previous entry's `entry_hash`.
    3. Recomputing `compute_entry_hash(prev_hash, entry)` must match `entry_hash`.
    """
    expected_prev_hash = GENESIS_HASH

    for item in entries:
        # Support both Pydantic AuditEntry instances and plain dicts.
        entry = item.model_dump() if hasattr(item, "model_dump") else dict(item)

        if entry.get("prev_hash") != expected_prev_hash:
            return False

        expected_hash = compute_entry_hash(expected_prev_hash, entry)
        if entry.get("entry_hash") != expected_hash:
            return False

        expected_prev_hash = entry["entry_hash"]

    return True
