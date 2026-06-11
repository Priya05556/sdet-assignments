"""Audit Trail: verify audit events are created correctly and consistently.

Each test validates:
  1. Audit events are created for successful transfers
  2. Audit events contain correct metadata (transfer_id, event_type, payload)
  3. Audit events are NOT created for failed transfers
  4. Audit events are idempotent (no duplicate events on replay)
  5. Audit trail is consistent with transfer state
"""

import json

import pytest

from conftest import (
    make_transfer,
    get_transfer_from_db,
    get_audit_events_for_transfer,
    count_audit_events,
    get_all_transfers,
)


@pytest.mark.audit
def test_audit_event_created_on_successful_transfer(app):
    """Successful transfer must create exactly one audit event."""
    with app.test_client() as client:
        resp, status, payload = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED"
        )
        assert status == 201
        transfer_id = payload["id"]

    # Query audit events
    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1, "Expected exactly one audit event"

    event = events[0]
    assert event["transfer_id"] == transfer_id
    assert event["event_type"] == "transfer_completed"


@pytest.mark.audit
def test_audit_event_payload_contains_transfer_details(app):
    """Audit event payload must contain transfer details."""
    with app.test_client() as client:
        amount = 2500
        currency = "AED"
        resp, status, payload = make_transfer(
            client, "wallet_001", "wallet_002", amount, currency
        )
        assert status == 201
        transfer_id = payload["id"]

    # Check audit event payload
    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1

    event = events[0]
    assert event["payload"] is not None

    # Parse payload JSON
    event_payload = json.loads(event["payload"])
    assert event_payload["amount"] == amount
    assert event_payload["currency"] == currency


@pytest.mark.audit
def test_audit_event_has_timestamp(app):
    """Audit event must have created_at timestamp."""
    with app.test_client() as client:
        resp, status, payload = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED"
        )
        assert status == 201
        transfer_id = payload["id"]

    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1

    event = events[0]
    assert event["created_at"] is not None
    assert len(event["created_at"]) > 0  # Should be ISO format timestamp


@pytest.mark.audit
def test_audit_event_not_created_on_validation_failure(app):
    """Audit event must NOT be created for validation failures."""
    with app.test_client() as client:
        # Missing amount field
        resp = client.post(
            "/transfers",
            json={
                "source_wallet_id": "wallet_001",
                "destination_wallet_id": "wallet_002",
                "currency": "AED",
            },
        )
        assert resp.status_code == 422

    # Verify no audit events created
    total_events = app.db.execute(
        "SELECT COUNT(*) FROM audit_events"
    ).fetchone()[0]
    assert total_events == 0


@pytest.mark.audit
def test_audit_event_not_created_on_insufficient_balance(app):
    """Audit event must NOT be created when transfer fails due to insufficient balance."""
    with app.test_client() as client:
        resp, status, _ = make_transfer(
            client, "wallet_001", "wallet_002", 99999, "AED"
        )
        assert status == 422

    # Verify no audit events created
    total_events = app.db.execute(
        "SELECT COUNT(*) FROM audit_events"
    ).fetchone()[0]
    assert total_events == 0


@pytest.mark.audit
def test_audit_event_idempotent_no_duplicate_on_replay(app):
    """Replaying same transfer (via idempotency key) must not create duplicate audit events."""
    key = "audit-idem-test"

    with app.test_client() as client:
        # First submission
        resp1, status1, payload1 = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED", idempotency_key=key
        )
        assert status1 == 201
        transfer_id = payload1["id"]

        # Second submission (replay)
        resp2, status2, payload2 = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED", idempotency_key=key
        )
        assert status2 == 200
        assert payload2["id"] == transfer_id

    # Verify exactly one audit event (no duplicate)
    audit_count = count_audit_events(app, transfer_id)
    assert audit_count == 1, f"Expected 1 audit event, got {audit_count}"

    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1


@pytest.mark.audit
def test_multiple_transfers_multiple_audit_events(app):
    """Multiple transfers should each have their own audit event."""
    with app.test_client() as client:
        # Transfer 1
        resp1, status1, payload1 = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED"
        )
        assert status1 == 201
        transfer_id_1 = payload1["id"]

        # Transfer 2
        resp2, status2, payload2 = make_transfer(
            client, "wallet_002", "wallet_003", 500, "AED"
        )
        assert status2 == 201
        transfer_id_2 = payload2["id"]

    # Each transfer should have exactly one audit event
    events_1 = get_audit_events_for_transfer(app, transfer_id_1)
    events_2 = get_audit_events_for_transfer(app, transfer_id_2)

    assert len(events_1) == 1
    assert len(events_2) == 1

    # Events should be different
    assert events_1[0]["id"] != events_2[0]["id"]
    assert events_1[0]["transfer_id"] == transfer_id_1
    assert events_2[0]["transfer_id"] == transfer_id_2


@pytest.mark.audit
def test_audit_event_transfer_id_matches_transfer_record(app):
    """Audit event's transfer_id must match the transfer it refers to."""
    with app.test_client() as client:
        resp, status, payload = make_transfer(
            client, "wallet_001", "wallet_002", 1000, "AED"
        )
        assert status == 201
        transfer_id = payload["id"]

    # Verify transfer exists
    transfer = get_transfer_from_db(app, transfer_id)
    assert transfer is not None

    # Verify audit event refers to same transfer
    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1
    assert events[0]["transfer_id"] == transfer["id"]


@pytest.mark.audit
def test_audit_event_source_destination_in_transfer_not_event(app):
    """
    Audit event payload should contain relevant transfer info,
    but the specific structure (source_id, dest_id vs just amount, currency)
    depends on service design. Verify consistency.
    """
    with app.test_client() as client:
        source_id = "wallet_001"
        dest_id = "wallet_002"
        amount = 2000

        resp, status, payload = make_transfer(
            client, source_id, dest_id, amount, "AED"
        )
        assert status == 201
        transfer_id = payload["id"]

    # Verify transfer record
    transfer = get_transfer_from_db(app, transfer_id)
    assert transfer["source_wallet_id"] == source_id
    assert transfer["destination_wallet_id"] == dest_id
    assert transfer["amount"] == amount

    # Verify audit event
    events = get_audit_events_for_transfer(app, transfer_id)
    assert len(events) == 1
    assert events[0]["transfer_id"] == transfer_id
    
    # Payload should be parseable JSON and contain at least amount
    event_payload = json.loads(events[0]["payload"])
    assert event_payload["amount"] == amount


@pytest.mark.audit
def test_no_audit_events_for_same_wallet_transfer_attempt(app):
    """
    Audit events must NOT be created if transfer is rejected
    (e.g., trying to transfer from same wallet to itself).
    """
    with app.test_client() as client:
        resp, status, _ = make_transfer(
            client, "wallet_001", "wallet_001", 100, "AED"
        )
        assert status == 422

    # Verify no audit events
    total_events = app.db.execute(
        "SELECT COUNT(*) FROM audit_events"
    ).fetchone()[0]
    assert total_events == 0


@pytest.mark.audit
def test_audit_trail_summary_for_wallet(app):
    """Verify we can trace all transfers affecting a wallet via audit events."""
    with app.test_client() as client:
        # wallet_002 participates in two transfers:
        # 1. wallet_001 → wallet_002 (2000)
        resp1, status1, payload1 = make_transfer(
            client, "wallet_001", "wallet_002", 2000, "AED"
        )
        assert status1 == 201
        t1_id = payload1["id"]

        # 2. wallet_002 → wallet_003 (1000)
        resp2, status2, payload2 = make_transfer(
            client, "wallet_002", "wallet_003", 1000, "AED"
        )
        assert status2 == 201
        t2_id = payload2["id"]

    # Query all transfers and their audit events
    transfers = get_all_transfers(app)
    assert len(transfers) == 2

    # Each should have one audit event
    for transfer in transfers:
        events = get_audit_events_for_transfer(app, transfer["id"])
        assert len(events) == 1, f"Transfer {transfer['id']} should have one audit event"
        assert events[0]["event_type"] == "transfer_completed"


def get_all_transfers(app):
    """Helper: Get all transfers from DB."""
    rows = app.db.execute(
        "SELECT id, source_wallet_id, destination_wallet_id, amount, currency,"
        " reference, status, idempotency_key, created_at"
        " FROM transfers ORDER BY created_at"
    ).fetchall()
    return [dict(row) for row in rows]
