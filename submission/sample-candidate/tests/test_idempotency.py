"""Idempotency: duplicate submissions must be handled correctly.

Core requirement: same idempotency key + same payload = idempotent (no repeat side effects).
Violations: same key + different payload = error (409).
Non-idempotent: no key = each request is independent.

Each test validates:
  1. API response codes (201 initial, 200 replay, 409 conflict)
  2. Transfer ID stability (same ID on replay)
  3. Side effect exactly-once (balances, transfers, audit events)
  4. Payload hash comparison for conflict detection
"""

import pytest

from conftest import (
    make_transfer,
    get_wallet_balance_from_db,
    get_all_transfers,
    count_audit_events,
    count_transfers_by_idempotency_key,
    get_transfer_by_idempotency_key,
    get_audit_events_for_transfer,
)


@pytest.mark.idempotency
def test_same_idempotency_key_same_payload_idempotent(client, app):
    """
    Submitting the same transfer twice with same idempotency key should be idempotent.
    - First request: 201 Created, transfer_id = t1
    - Second request: 200 OK, transfer_id = t1 (same)
    - Side effects applied only once
    """
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 1000,
        "currency": "AED",
    }
    key = "idem-001"

    # First submission
    resp1, status1, data1 = make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )
    assert status1 == 201, "First submission should return 201"
    transfer_id_1 = data1["id"]

    # Second submission (replay with same key and payload)
    resp2, status2, data2 = make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )
    assert status2 == 200, "Replay should return 200"
    transfer_id_2 = data2["id"]

    # Should return same transfer_id
    assert transfer_id_1 == transfer_id_2, "Replay should return same transfer ID"

    # Verify side effects applied exactly once
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000 - 1000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000 + 1000

    # Only one transfer record
    transfers = get_all_transfers(app)
    assert len(transfers) == 1
    assert transfers[0]["idempotency_key"] == key


@pytest.mark.idempotency
def test_same_idempotency_key_same_payload_no_double_debit(client, app):
    """Replaying same transfer must not debit source twice."""
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 1000,
        "currency": "AED",
    }
    key = "idem-debit"

    # Submit twice
    make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )
    make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )

    # Source should be debited exactly once (10000 - 1000 = 9000)
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 9000, f"Expected 9000, got {balance}. Debit applied more than once."


@pytest.mark.idempotency
def test_same_idempotency_key_single_transfer_row(client, app):
    """Only one transfer record should exist for replayed requests."""
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 1000,
        "currency": "AED",
    }
    key = "idem-transfer-row"

    # Submit twice with same key
    make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )
    make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )

    # Verify exactly one transfer row
    count = count_transfers_by_idempotency_key(app, key)
    assert count == 1, f"Expected 1 transfer with key {key}, got {count}"


@pytest.mark.idempotency
def test_same_idempotency_key_single_audit_event(client, app):
    """Only one audit event should exist for replayed requests."""
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 1000,
        "currency": "AED",
    }
    key = "idem-audit-event"

    # Submit twice
    resp1, status1, data1 = make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )
    transfer_id = data1["id"]
    
    make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"], idempotency_key=key
    )

    # Verify exactly one audit event
    audit_count = count_audit_events(app, transfer_id)
    assert audit_count == 1, f"Expected 1 audit event, got {audit_count}"


@pytest.mark.idempotency
def test_same_idempotency_key_different_payload_rejected(client):
    """
    Same idempotency key with different payload should be rejected with 409.
    This prevents accidental request mutations from being silently ignored.
    """
    key = "idem-conflict-key"

    # First request with amount 1000
    resp1, status1, data1 = make_transfer(
        client, "wallet_001", "wallet_002", 1000, "AED", idempotency_key=key
    )
    assert status1 == 201

    # Second request with SAME key but amount 2000
    resp2, status2, data2 = make_transfer(
        client, "wallet_001", "wallet_002", 2000, "AED", idempotency_key=key
    )
    assert status2 == 409, "Different payload with same key should return 409 Conflict"
    error = resp2.get_json()
    assert "idempotency" in error.get("error", "").lower() or "conflict" in error.get("error", "").lower()


@pytest.mark.idempotency
def test_same_idempotency_key_different_payload_no_second_transfer(client, app):
    """When same key + different payload is rejected, no second transfer should be created."""
    key = "idem-no-second"

    # First request: amount 1000
    resp1, status1, data1 = make_transfer(
        client, "wallet_001", "wallet_002", 1000, "AED", idempotency_key=key
    )
    assert status1 == 201

    # Second request with same key, different amount (2000)
    resp2, status2, data2 = make_transfer(
        client, "wallet_001", "wallet_002", 2000, "AED", idempotency_key=key
    )
    assert status2 == 409

    # Only first transfer should exist
    transfers = get_all_transfers(app)
    assert len(transfers) == 1
    assert transfers[0]["amount"] == 1000, "Only the first transfer should be persisted"

    # Source balance reflects only first transfer
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 9000, f"Expected 9000 (10000 - 1000), got {balance}"


@pytest.mark.idempotency
def test_same_idempotency_key_different_destination_rejected(client):
    """Different destination with same key = conflict (payload hash mismatch)."""
    key = "idem-dest-change"

    # First: wallet_001 → wallet_002
    resp1, status1, _ = make_transfer(
        client, "wallet_001", "wallet_002", 1000, "AED", idempotency_key=key
    )
    assert status1 == 201

    # Second: wallet_001 → wallet_003 with same key (payload change)
    resp2, status2, _ = make_transfer(
        client, "wallet_001", "wallet_003", 1000, "AED", idempotency_key=key
    )
    assert status2 == 409, "Changing destination should conflict"


@pytest.mark.idempotency
def test_no_idempotency_key_creates_independent_transfers(client, app):
    """Without idempotency key, each request is independent (not idempotent)."""
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 100,
        "currency": "AED",
    }

    # Two identical requests WITHOUT idempotency key
    resp1, status1, data1 = make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"]  # no key
    )
    assert status1 == 201
    transfer_id_1 = data1["id"]

    resp2, status2, data2 = make_transfer(
        client, payload["source_wallet_id"], payload["destination_wallet_id"],
        payload["amount"], payload["currency"]  # no key
    )
    assert status2 == 201
    transfer_id_2 = data2["id"]

    # Different transfer IDs (not idempotent)
    assert transfer_id_1 != transfer_id_2, "Without key, each request should create new transfer"

    # Two transfer records
    transfers = get_all_transfers(app)
    assert len(transfers) == 2, "Each non-keyed request should create independent transfer"

    # Source debited twice (100 + 100)
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 10000 - 100 - 100, "Both transfers should be applied"
