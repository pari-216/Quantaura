from __future__ import annotations

import copy

from app.services.audit_hash import GENESIS_HASH, compute_entry_hash, verify_chain


def _build_sample_chain() -> list[dict]:
    """Create a 3-entry valid audit chain using compute_entry_hash."""
    raw_entries = [
        {
            "id": "aud_1",
            "session_id": "sess_1",
            "timestamp": "2026-01-15T10:00:00+00:00",
            "actor": "user",
            "action": "session_uploaded",
            "details": {"filename": "test.csv", "rows": 10},
            "rationale": "Uploaded file.",
        },
        {
            "id": "aud_2",
            "session_id": "sess_1",
            "timestamp": "2026-01-15T10:01:00+00:00",
            "actor": "system",
            "action": "profile_completed",
            "details": {"columns": 6},
            "rationale": "Profiled dataset.",
        },
        {
            "id": "aud_3",
            "session_id": "sess_1",
            "timestamp": "2026-01-15T10:02:00+00:00",
            "actor": "user",
            "action": "operation_approved",
            "details": {"op_id": "op_1"},
            "rationale": "Approved fix.",
        },
    ]

    chain: list[dict] = []
    prev_hash = GENESIS_HASH
    for item in raw_entries:
        entry = {**item, "prev_hash": prev_hash}
        entry["entry_hash"] = compute_entry_hash(prev_hash, entry)
        chain.append(entry)
        prev_hash = entry["entry_hash"]
    return chain


def test_valid_chain_verifies() -> None:
    chain = _build_sample_chain()
    assert verify_chain(chain) is True


def test_first_prev_hash_must_be_genesis() -> None:
    chain = _build_sample_chain()
    chain[0]["prev_hash"] = "NOT_GENESIS"
    assert verify_chain(chain) is False


def test_tampering_any_field_invalidates_chain() -> None:
    base_chain = _build_sample_chain()

    tampered_fields = [
        ("id", "aud_999"),
        ("session_id", "sess_other"),
        ("timestamp", "2026-01-15T10:09:00+00:00"),
        ("actor", "attacker"),
        ("action", "deleted_logs"),
        ("details", {"columns": 99}),
        ("rationale", "Changed rationale"),
        ("prev_hash", "0" * 64),
        ("entry_hash", "f" * 64),
    ]

    for field_name, new_value in tampered_fields:
        tampered = copy.deepcopy(base_chain)
        tampered[1][field_name] = new_value
        assert verify_chain(tampered) is False, f"Tampering {field_name} should fail verification"
