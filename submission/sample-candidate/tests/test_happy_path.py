"""Happy Path: successful transfers with multi-layer validation.

Each test validates:
  1. API response (status, payload shape, transfer ID)
  2. Business logic (transfer status, amounts make sense)
  3. Database persistence (wallets, transfer row, audit events)
  4. Invariants (balance conservation, exactly-once audit)
"""

import pytest

from conftest import (
    make_transfer,
    get_wallet,
    get_wallet_balance_from_db,
    get_transfer_from_db,
    count_audit_events,
    get_audit_events_for_transfer,
)


@pytest.mark.happy_path
def test_simple_transfer_success(client, app):
    """
    Transfer 2500 AED from wallet_001 (10000) to wallet_002 (5000).
    
    Validates:
    - API returns 201 with transfer_id and completed status
    - Source wallet debited exactly once (10000 - 2500 = 7500)
    - Destination wallet credited exactly once (5000 + 2500 = 7500)
    - Transfer row stored correctly in DB
    - Exactly one audit event created
    """
    source_id = "wallet_001"
    dest_id = "wallet_002"
    amount = 2500
    currency = "AED"

    # 1. API: Make transfer
    resp, status, payload = make_transfer(client, source_id, dest_id, amount, currency)
    
    assert status == 201, f"Expected 201, got {status}: {payload}"
    assert "id" in payload, "Response missing transfer ID"
    transfer_id = payload["id"]
    assert payload["status"] == "completed"
    assert payload["source_wallet_id"] == source_id
    assert payload["destination_wallet_id"] == dest_id
    assert payload["amount"] == amount
    assert payload["currency"] == currency

    # 2. API: Verify wallet state via GET
    status_src, wallet_src = get_wallet(client, source_id)
    assert status_src == 200
    assert wallet_src["balance"] == 10000 - amount

    status_dst, wallet_dst = get_wallet(client, dest_id)
    assert status_dst == 200
    assert wallet_dst["balance"] == 5000 + amount

    # 3. DB: Verify transfer row
    transfer_row = get_transfer_from_db(app, transfer_id)
    assert transfer_row is not None
    assert transfer_row["source_wallet_id"] == source_id
    assert transfer_row["destination_wallet_id"] == dest_id
    assert transfer_row["amount"] == amount
    assert transfer_row["currency"] == currency
    assert transfer_row["status"] == "completed"

    # 4. DB: Verify wallet balances in database
    source_balance_db = get_wallet_balance_from_db(app, source_id)
    assert source_balance_db == 10000 - amount

    dest_balance_db = get_wallet_balance_from_db(app, dest_id)
    assert dest_balance_db == 5000 + amount

    # 5. DB: Verify audit event (exactly one)
    audit_count = count_audit_events(app, transfer_id)
    assert audit_count == 1, f"Expected 1 audit event, got {audit_count}"

    audit_events = get_audit_events_for_transfer(app, transfer_id)
    assert len(audit_events) == 1
    assert audit_events[0]["event_type"] == "transfer_completed"
    assert audit_events[0]["transfer_id"] == transfer_id


@pytest.mark.happy_path
def test_transfer_with_reference(client, app):
    """
    Transfer with optional reference field (e.g., invoice number).
    
    Validates:
    - Reference stored in transfer row
    - Reference returned in API response
    - Money transferred correctly despite extra field
    """
    source_id = "wallet_001"
    dest_id = "wallet_002"
    amount = 1000
    reference = "invoice_12345"

    resp, status, payload = make_transfer(
        client, source_id, dest_id, amount, "AED", reference=reference
    )

    assert status == 201
    transfer_id = payload["id"]
    assert payload["reference"] == reference

    # DB: Verify reference stored
    transfer_row = get_transfer_from_db(app, transfer_id)
    assert transfer_row["reference"] == reference

    # Balances still correct
    assert get_wallet_balance_from_db(app, source_id) == 10000 - amount
    assert get_wallet_balance_from_db(app, dest_id) == 5000 + amount


@pytest.mark.happy_path
def test_transfer_to_empty_wallet(client, app):
    """
    Transfer to a wallet that starts with zero balance.
    
    Validates:
    - Destination wallet (wallet_003) has balance 0 initially
    - After transfer, balance becomes transfer amount
    - Conservation of money holds
    """
    source_id = "wallet_001"
    dest_id = "wallet_003"  # Seeded with 0 balance
    amount = 3000

    # Verify initial state
    initial_source = get_wallet_balance_from_db(app, source_id)
    initial_dest = get_wallet_balance_from_db(app, dest_id)
    assert initial_source == 10000
    assert initial_dest == 0

    resp, status, payload = make_transfer(client, source_id, dest_id, amount, "AED")
    assert status == 201

    # After transfer
    assert get_wallet_balance_from_db(app, source_id) == 10000 - amount
    assert get_wallet_balance_from_db(app, dest_id) == amount

    # Money conservation: total before == total after
    total_initial = initial_source + initial_dest
    total_final = get_wallet_balance_from_db(app, source_id) + get_wallet_balance_from_db(
        app, dest_id
    )
    assert total_initial == total_final


@pytest.mark.happy_path
def test_transfer_full_balance(client, app):
    """
    Transfer entire balance from source (edge case).
    
    Validates:
    - Source wallet can reach exactly 0 balance
    - No constraint prevents full balance transfer
    - Destination receives entire amount
    """
    source_id = "wallet_001"
    dest_id = "wallet_002"
    full_amount = 10000  # wallet_001 has exactly this

    resp, status, payload = make_transfer(
        client, source_id, dest_id, full_amount, "AED"
    )

    assert status == 201
    transfer_id = payload["id"]

    # Source becomes 0
    assert get_wallet_balance_from_db(app, source_id) == 0

    # Destination increases by full amount
    assert get_wallet_balance_from_db(app, dest_id) == 5000 + full_amount

    # Audit event exists
    assert count_audit_events(app, transfer_id) == 1


@pytest.mark.happy_path
def test_multiple_sequential_transfers(client, app):
    """
    Multiple transfers in sequence, each valid and independent.
    
    Validates:
    - Each transfer happens independently
    - Balances accumulate correctly
    - Each audit event is separate (no cross-contamination)
    """
    # Transfer 1: wallet_001 → wallet_002 (2000)
    resp1, status1, payload1 = make_transfer(client, "wallet_001", "wallet_002", 2000)
    assert status1 == 201
    transfer_id_1 = payload1["id"]

    assert get_wallet_balance_from_db(app, "wallet_001") == 10000 - 2000  # 8000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000 + 2000  # 7000

    # Transfer 2: wallet_002 → wallet_003 (1000)
    resp2, status2, payload2 = make_transfer(client, "wallet_002", "wallet_003", 1000)
    assert status2 == 201
    transfer_id_2 = payload2["id"]

    assert get_wallet_balance_from_db(app, "wallet_001") == 8000  # unchanged
    assert get_wallet_balance_from_db(app, "wallet_002") == 7000 - 1000  # 6000
    assert get_wallet_balance_from_db(app, "wallet_003") == 1000

    # Transfer 3: wallet_003 → wallet_001 (500)
    resp3, status3, payload3 = make_transfer(client, "wallet_003", "wallet_001", 500)
    assert status3 == 201
    transfer_id_3 = payload3["id"]

    assert get_wallet_balance_from_db(app, "wallet_001") == 8000 + 500  # 8500
    assert get_wallet_balance_from_db(app, "wallet_002") == 6000  # unchanged
    assert get_wallet_balance_from_db(app, "wallet_003") == 1000 - 500  # 500

    # Money conservation across all transfers
    total = sum(
        get_wallet_balance_from_db(app, w)
        for w in ["wallet_001", "wallet_002", "wallet_003"]
    )
    assert total == 10000 + 5000 + 0  # Initial total

    # Each transfer has exactly one audit event
    assert count_audit_events(app, transfer_id_1) == 1
    assert count_audit_events(app, transfer_id_2) == 1
    assert count_audit_events(app, transfer_id_3) == 1


@pytest.mark.happy_path
def test_transfer_various_valid_amounts(client, app):
    """
    Test various valid amount values (edge cases within reasonable bounds).
    """
    source_id = "wallet_001"
    dest_id = "wallet_002"

    # Transfer 1: Very small amount
    resp1, status1, _ = make_transfer(client, source_id, dest_id, 1)
    assert status1 == 201
    assert get_wallet_balance_from_db(app, source_id) == 10000 - 1

    # Transfer 2: Moderate amount
    resp2, status2, _ = make_transfer(client, source_id, dest_id, 500)
    assert status2 == 201
    assert get_wallet_balance_from_db(app, source_id) == 10000 - 1 - 500

    # Transfer 3: Large amount (but not full balance)
    resp3, status3, _ = make_transfer(client, source_id, dest_id, 5000)
    assert status3 == 201
    assert get_wallet_balance_from_db(app, source_id) == 10000 - 1 - 500 - 5000


def test_audit_event_created(client, app):
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 500,
            "currency": "AED",
        },
    )
    transfer_id = resp.get_json()["id"]
    event = app.db.execute(
        "SELECT * FROM audit_events WHERE transfer_id = ?", (transfer_id,)
    ).fetchone()
    assert event is not None
    assert event["event_type"] == "transfer_completed"


def test_get_transfer_returns_correct_state(client):
    post_resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 300,
            "currency": "AED",
        },
    )
    transfer_id = post_resp.get_json()["id"]
    get_resp = client.get(f"/transfers/{transfer_id}")
    assert get_resp.status_code == 200
    assert get_resp.get_json()["status"] == "completed"


def test_get_wallet_reflects_updated_balance(client):
    client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 2000,
            "currency": "AED",
        },
    )
    resp = client.get("/wallets/wallet_001")
    assert resp.status_code == 200
    assert resp.get_json()["balance"] == 8000


def test_api_and_db_transfer_state_consistent(client, app):
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 750,
            "currency": "AED",
        },
    )
    api_body = resp.get_json()
    db_row = app.db.execute(
        "SELECT * FROM transfers WHERE id = ?", (api_body["id"],)
    ).fetchone()
    assert db_row["status"] == api_body["status"]
    assert db_row["amount"] == api_body["amount"]
