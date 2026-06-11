"""Shared fixtures: a fresh in-memory service and seeded wallets per test."""

import json

import pytest

from service.app import create_app

_SEED_WALLETS = [
    ("wallet_001", 10000, "AED"),
    ("wallet_002", 5000, "AED"),
    ("wallet_003", 0, "AED"),
]


@pytest.fixture
def app():
    application = create_app(":memory:")
    for wallet_id, balance, currency in _SEED_WALLETS:
        application.db.execute(
            "INSERT INTO wallets (id, balance, currency) VALUES (?, ?, ?)",
            (wallet_id, balance, currency),
        )
    application.db.commit()
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


# ============================================================================
# Helper Functions for API Interactions
# ============================================================================


def make_transfer(
    client,
    source_wallet_id,
    destination_wallet_id,
    amount,
    currency="AED",
    reference=None,
    idempotency_key=None,
):
    """
    Helper: POST /transfers with optional idempotency key and reference.
    Returns (response_object, status_code, parsed_json).
    """
    payload = {
        "source_wallet_id": source_wallet_id,
        "destination_wallet_id": destination_wallet_id,
        "amount": amount,
        "currency": currency,
    }
    if reference is not None:
        payload["reference"] = reference

    headers = {}
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key

    resp = client.post("/transfers", json=payload, headers=headers)
    return resp, resp.status_code, resp.get_json(silent=True) or {}


def get_wallet(client, wallet_id):
    """Helper: GET /wallets/{id}, return status code and wallet dict."""
    resp = client.get(f"/wallets/{wallet_id}")
    return resp.status_code, resp.get_json(silent=True) or {}


def get_transfer(client, transfer_id):
    """Helper: GET /transfers/{id}, return status code and transfer dict."""
    resp = client.get(f"/transfers/{transfer_id}")
    return resp.status_code, resp.get_json(silent=True) or {}


# ============================================================================
# Helper Functions for Database Assertions
# ============================================================================


def get_wallet_balance_from_db(app, wallet_id):
    """Query wallet balance directly from DB."""
    row = app.db.execute(
        "SELECT balance FROM wallets WHERE id = ?",
        (wallet_id,),
    ).fetchone()
    return row[0] if row else None


def get_wallet_from_db(app, wallet_id):
    """Query wallet from DB, return dict."""
    row = app.db.execute(
        "SELECT id, balance, currency FROM wallets WHERE id = ?",
        (wallet_id,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)


def get_transfer_from_db(app, transfer_id):
    """Query transfer from DB, return dict."""
    row = app.db.execute(
        "SELECT id, source_wallet_id, destination_wallet_id, amount, currency,"
        " reference, status, idempotency_key, created_at"
        " FROM transfers WHERE id = ?",
        (transfer_id,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)


def count_audit_events(app, transfer_id):
    """Count audit events for a transfer (check for duplicates)."""
    result = app.db.execute(
        "SELECT COUNT(*) FROM audit_events WHERE transfer_id = ?",
        (transfer_id,),
    ).fetchone()
    return result[0]


def get_audit_events_for_transfer(app, transfer_id):
    """Get all audit events for a transfer."""
    rows = app.db.execute(
        "SELECT id, transfer_id, event_type, payload, created_at"
        " FROM audit_events WHERE transfer_id = ? ORDER BY created_at",
        (transfer_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def count_transfers_by_idempotency_key(app, key):
    """Count transfers with a given idempotency key."""
    result = app.db.execute(
        "SELECT COUNT(*) FROM transfers WHERE idempotency_key = ?",
        (key,),
    ).fetchone()
    return result[0]


def get_transfer_by_idempotency_key(app, key):
    """Get transfer by idempotency key."""
    row = app.db.execute(
        "SELECT id, source_wallet_id, destination_wallet_id, amount, currency,"
        " reference, status, idempotency_key, created_at"
        " FROM transfers WHERE idempotency_key = ?",
        (key,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)


def get_all_transfers(app):
    """Get all transfers from DB."""
    rows = app.db.execute(
        "SELECT id, source_wallet_id, destination_wallet_id, amount, currency,"
        " reference, status, idempotency_key, created_at"
        " FROM transfers ORDER BY created_at"
    ).fetchall()
    return [dict(row) for row in rows]


def get_all_wallets(app):
    """Get all wallets from DB."""
    rows = app.db.execute(
        "SELECT id, balance, currency FROM wallets ORDER BY id"
    ).fetchall()
    return [dict(row) for row in rows]
