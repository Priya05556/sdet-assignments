"""Insufficient balance: transfers must be rejected without mutating any state.

Each test verifies:
  1. API returns 422 (business validation failure)
  2. No transfer record created
  3. No audit event created
  4. All wallet balances unchanged
"""

import pytest

from conftest import (
    make_transfer,
    get_wallet_balance_from_db,
    get_all_transfers,
    count_audit_events,
)


@pytest.mark.insufficient_balance
def test_insufficient_balance_rejected(client, app):
    """Attempt transfer exceeding available balance."""
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 99999, "AED"
    )
    assert status == 422
    payload_dict = resp.get_json()
    assert "insufficient" in payload_dict.get("error", "").lower() or "balance" in payload_dict.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.insufficient_balance
def test_insufficient_balance_source_wallet_unchanged(client, app):
    """Source wallet balance must remain unchanged when transfer rejected."""
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 99999, "AED"
    )
    assert status == 422
    
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 10000, "Source wallet balance changed despite insufficient balance"


@pytest.mark.insufficient_balance
def test_insufficient_balance_destination_wallet_unchanged(client, app):
    """Destination wallet balance must remain unchanged when transfer rejected."""
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 99999, "AED"
    )
    assert status == 422
    
    balance = get_wallet_balance_from_db(app, "wallet_002")
    assert balance == 5000, "Destination wallet balance changed despite insufficient balance"


@pytest.mark.insufficient_balance
def test_insufficient_balance_no_transfer_record_created(client, app):
    """No transfer record should exist after insufficient balance rejection."""
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 99999, "AED"
    )
    assert status == 422
    
    transfers = get_all_transfers(app)
    assert len(transfers) == 0, "Transfer record should not be created"


@pytest.mark.insufficient_balance
def test_insufficient_balance_no_audit_event_created(client, app):
    """No audit event should exist after insufficient balance rejection."""
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 99999, "AED"
    )
    assert status == 422
    
    audit_count = app.db.execute(
        "SELECT COUNT(*) FROM audit_events"
    ).fetchone()[0]
    assert audit_count == 0, "Audit event should not be created on failed transfer"


@pytest.mark.insufficient_balance
def test_zero_balance_wallet_cannot_transfer(client, app):
    """Wallet with 0 balance (wallet_003) cannot initiate any transfer."""
    # wallet_003 starts with 0 balance
    assert get_wallet_balance_from_db(app, "wallet_003") == 0
    
    resp, status, payload = make_transfer(
        client, "wallet_003", "wallet_001", 1, "AED"
    )
    assert status == 422
    
    # No state changes
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_003") == 0


@pytest.mark.insufficient_balance
def test_exact_balance_transfer_succeeds(client, app):
    """Transfer of exact balance should succeed (edge case)."""
    # wallet_001 has exactly 10000, transfer all of it
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 10000, "AED"
    )
    assert status == 201, f"Exact balance transfer should succeed, got {status}"
    
    # Verify side effects (money was transferred)
    assert get_wallet_balance_from_db(app, "wallet_001") == 0
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000 + 10000
    assert len(get_all_transfers(app)) == 1


@pytest.mark.insufficient_balance
def test_insufficient_balance_by_one(client, app):
    """Transfer requesting one more than available should be rejected."""
    # wallet_001 has 10000, try to transfer 10001
    resp, status, payload = make_transfer(
        client, "wallet_001", "wallet_002", 10001, "AED"
    )
    assert status == 422
    
    # All balances unchanged
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000
    assert len(get_all_transfers(app)) == 0


@pytest.mark.insufficient_balance
def test_insufficient_balance_after_previous_transfer(client, app):
    """Balance check should account for previous successful transfers."""
    # First transfer: wallet_001 → wallet_002 for 9500
    resp1, status1, payload1 = make_transfer(
        client, "wallet_001", "wallet_002", 9500, "AED"
    )
    assert status1 == 201
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000 - 9500  # 500 remaining
    
    # Second transfer: wallet_001 → wallet_002 for 1000 (more than remaining 500)
    resp2, status2, payload2 = make_transfer(
        client, "wallet_001", "wallet_002", 1000, "AED"
    )
    assert status2 == 422, "Should reject transfer exceeding remaining balance"
    
    # Balance should remain as after first transfer
    assert get_wallet_balance_from_db(app, "wallet_001") == 500
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000 + 9500
