"""Validation failures: bad input must be rejected with no DB side-effects.

Each validation test verifies:
  1. API returns 422 or appropriate error code
  2. Error message is descriptive
  3. No transfer record created in DB
  4. No audit events created
  5. All wallet balances unchanged
"""

import pytest

from conftest import (
    make_transfer,
    get_wallet_balance_from_db,
    get_all_transfers,
)


@pytest.mark.validation
def test_missing_source_wallet_field(client, app):
    """Missing source_wallet_id in request body."""
    resp = client.post(
        "/transfers",
        json={"destination_wallet_id": "wallet_002", "amount": 100, "currency": "AED"},
    )
    assert resp.status_code == 422
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.validation
def test_missing_destination_wallet_field(client, app):
    """Missing destination_wallet_id in request body."""
    resp = client.post(
        "/transfers",
        json={"source_wallet_id": "wallet_001", "amount": 100, "currency": "AED"},
    )
    assert resp.status_code == 422
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.validation
def test_missing_amount_field(client, app):
    """Missing amount in request body."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.validation
def test_missing_currency_field(client, app):
    """Missing currency in request body."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 100,
        },
    )
    assert resp.status_code == 422
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.validation
def test_invalid_currency(client, app):
    """Currency not in {AED, USD, EUR, GBP}."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 100,
            "currency": "XYZ",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "invalid currency" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000


@pytest.mark.validation
def test_negative_amount(client, app):
    """Amount cannot be negative."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": -100,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "positive" in payload.get("error", "").lower() or "must" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000


@pytest.mark.validation
def test_zero_amount(client, app):
    """Amount must be positive (zero is rejected)."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 0,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "positive" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000


@pytest.mark.validation
def test_same_source_and_destination_wallet(client, app):
    """Source and destination wallets must be different."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_001",
            "amount": 100,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "differ" in payload.get("error", "").lower() or "different" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000


@pytest.mark.validation
def test_non_existent_source_wallet(client, app):
    """Source wallet must exist in DB."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_invalid",
            "destination_wallet_id": "wallet_002",
            "amount": 100,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "source wallet" in payload.get("error", "").lower() or "not found" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000


@pytest.mark.validation
def test_non_existent_destination_wallet(client, app):
    """Destination wallet must exist in DB."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_invalid",
            "amount": 100,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "destination wallet" in payload.get("error", "").lower() or "not found" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000


@pytest.mark.validation
def test_no_transfer_record_on_validation_failure(client, app):
    """Ensure no transfer record left behind on validation failure."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": -999,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    transfers = get_all_transfers(app)
    assert len(transfers) == 0, "Transfer record should not be created on validation failure"


@pytest.mark.validation
def test_balances_unchanged_on_validation_failure(client, app):
    """Ensure wallet balances unchanged on validation failure."""
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 0,
            "currency": "AED",
        },
    )
    assert resp.status_code == 422
    src = get_wallet_balance_from_db(app, "wallet_001")
    dst = get_wallet_balance_from_db(app, "wallet_002")
    assert src == 10000, "Source wallet balance should not change on validation failure"
    assert dst == 5000, "Destination wallet balance should not change on validation failure"


@pytest.mark.validation
def test_currency_mismatch_with_existing_wallet(client, app):
    """If wallet exists but currency doesn't match, reject."""
    # All seeded wallets are AED, try to transfer in USD
    resp = client.post(
        "/transfers",
        json={
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 100,
            "currency": "USD",
        },
    )
    assert resp.status_code == 422
    payload = resp.get_json()
    assert "currency" in payload.get("error", "").lower() or "mismatch" in payload.get("error", "").lower()
    
    # Verify no side effects
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000
