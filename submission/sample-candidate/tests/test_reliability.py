"""Reliability: concurrency and retry-safety invariants.

These tests verify that the system maintains invariants under:
  1. Concurrent transfers from same source
  2. Concurrent idempotent submissions
  3. Rapid retries
  4. Cross-wallet concurrent operations

Key invariants:
  - Balance never goes negative
  - Idempotent requests debit exactly once, regardless of concurrency
  - Total money is conserved
  - Transfer records are accurate
"""

import threading

import pytest

from conftest import (
    make_transfer,
    get_wallet_balance_from_db,
    get_all_transfers,
    get_all_wallets,
)


@pytest.mark.reliability
def test_concurrent_transfers_from_same_source_balance_never_negative(app):
    """
    Five concurrent transfers of 3000 each from wallet_001 (10000).
    Max 3 can succeed. Balance must never go negative.
    """
    statuses = []
    lock = threading.Lock()

    def do_transfer(_: int) -> None:
        with app.test_client() as c:
            resp = c.post(
                "/transfers",
                json={
                    "source_wallet_id": "wallet_001",
                    "destination_wallet_id": "wallet_002",
                    "amount": 3000,
                    "currency": "AED",
                },
            )
            with lock:
                statuses.append(resp.status_code)

    threads = [threading.Thread(target=do_transfer, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Count successes
    successes = statuses.count(201)
    assert successes <= 3, f"At most 3 transfers can succeed, but {successes} did"

    # Balance check
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance >= 0, "Balance must never go negative"
    assert balance == 10000 - successes * 3000, "Balance should reflect successful transfers only"

    # Verify transfer count
    transfers = get_all_transfers(app)
    assert len(transfers) == successes


@pytest.mark.reliability
def test_concurrent_same_idempotency_key_produces_exactly_one_transfer(app):
    """
    Ten concurrent requests with same idempotency key and payload.
    Must result in exactly one transfer and one debit.
    """
    payload = {
        "source_wallet_id": "wallet_001",
        "destination_wallet_id": "wallet_002",
        "amount": 1000,
        "currency": "AED",
    }
    headers = {"Idempotency-Key": "concurrent-idem-001"}
    statuses = []
    lock = threading.Lock()

    def do_transfer() -> None:
        with app.test_client() as c:
            resp = c.post("/transfers", json=payload, headers=headers)
            with lock:
                statuses.append(resp.status_code)

    threads = [threading.Thread(target=do_transfer) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All responses must be success codes (201 or 200)
    assert all(s in (200, 201) for s in statuses), f"Unexpected statuses: {statuses}"

    # Exactly one transfer
    transfers = get_all_transfers(app)
    assert len(transfers) == 1

    # Debited exactly once
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 9000, f"Expected 9000, got {balance}. Debit applied more than once."


@pytest.mark.reliability
def test_retry_storm_idempotent_request_settles_to_single_debit(app):
    """
    Rapid retries (5x) of same idempotent transfer request.
    Must result in single transfer record and single debit.
    """
    with app.test_client() as client:
        payload = {
            "source_wallet_id": "wallet_001",
            "destination_wallet_id": "wallet_002",
            "amount": 2500,
            "currency": "AED",
        }
        headers = {"Idempotency-Key": "retry-safe-001"}

        # Retry 5 times
        for i in range(5):
            resp = client.post("/transfers", json=payload, headers=headers)
            if i == 0:
                assert resp.status_code == 201, "First request should be 201"
            else:
                assert resp.status_code == 200, f"Retry {i} should be 200, got {resp.status_code}"

    # Verify single transfer record
    transfers = get_all_transfers(app)
    assert len(transfers) == 1

    # Verify single debit
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 10000 - 2500


@pytest.mark.reliability
def test_concurrent_different_source_wallets_independent(app):
    """
    Concurrent transfers from different source wallets should not interfere.
    - wallet_001 → wallet_002 (5000)
    - wallet_002 → wallet_003 (2000)
    Both should succeed.
    """
    statuses = []
    lock = threading.Lock()

    def transfer_1():
        with app.test_client() as c:
            resp = c.post(
                "/transfers",
                json={
                    "source_wallet_id": "wallet_001",
                    "destination_wallet_id": "wallet_002",
                    "amount": 5000,
                    "currency": "AED",
                },
            )
            with lock:
                statuses.append(("transfer_1", resp.status_code))

    def transfer_2():
        with app.test_client() as c:
            resp = c.post(
                "/transfers",
                json={
                    "source_wallet_id": "wallet_002",
                    "destination_wallet_id": "wallet_003",
                    "amount": 2000,
                    "currency": "AED",
                },
            )
            with lock:
                statuses.append(("transfer_2", resp.status_code))

    threads = [
        threading.Thread(target=transfer_1),
        threading.Thread(target=transfer_2),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Both should succeed
    assert len(statuses) == 2
    assert statuses[0][1] in (201, 200), f"Transfer 1 failed: {statuses[0]}"
    assert statuses[1][1] in (201, 200), f"Transfer 2 failed: {statuses[1]}"

    # Verify balances
    assert get_wallet_balance_from_db(app, "wallet_001") == 10000 - 5000  # 5000
    assert get_wallet_balance_from_db(app, "wallet_002") == 5000 + 5000 - 2000  # 8000
    assert get_wallet_balance_from_db(app, "wallet_003") == 0 + 2000  # 2000


@pytest.mark.reliability
def test_money_conservation_across_concurrent_transfers(app):
    """
    Multiple concurrent transfers must conserve total money in system.
    Initial: w1=10000, w2=5000, w3=0 (total=15000)
    """
    client = app.test_client()
    
    # Multiple concurrent transfers
    transfers_to_make = [
        ("wallet_001", "wallet_002", 2000),
        ("wallet_002", "wallet_003", 1000),
        ("wallet_003", "wallet_001", 500),
    ]

    threads = []
    for src, dst, amt in transfers_to_make:
        def make_it(s=src, d=dst, a=amt):
            client.post(
                "/transfers",
                json={
                    "source_wallet_id": s,
                    "destination_wallet_id": d,
                    "amount": a,
                    "currency": "AED",
                },
            )

        t = threading.Thread(target=make_it)
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    # Calculate total money
    wallets = get_all_wallets(app)
    total_after = sum(w["balance"] for w in wallets)

    # Should equal initial total (10000 + 5000 + 0)
    assert total_after == 15000, f"Money not conserved! Total after: {total_after}"


@pytest.mark.reliability
def test_retry_with_different_payload_eventually_settles(app):
    """
    Retry storm with payload variations should settle to predictable state:
    - First successful payload wins and gets recorded
    - Subsequent attempts with same key but different payload get 409
    """
    with app.test_client() as client:
        key = "retry-variation"

        # First attempt: amount 1000
        resp1 = client.post(
            "/transfers",
            json={
                "source_wallet_id": "wallet_001",
                "destination_wallet_id": "wallet_002",
                "amount": 1000,
                "currency": "AED",
            },
            headers={"Idempotency-Key": key},
        )
        assert resp1.status_code == 201

        # Retry with same amount (should be 200)
        resp2 = client.post(
            "/transfers",
            json={
                "source_wallet_id": "wallet_001",
                "destination_wallet_id": "wallet_002",
                "amount": 1000,
                "currency": "AED",
            },
            headers={"Idempotency-Key": key},
        )
        assert resp2.status_code == 200

        # Attempt with different amount (should be 409)
        resp3 = client.post(
            "/transfers",
            json={
                "source_wallet_id": "wallet_001",
                "destination_wallet_id": "wallet_002",
                "amount": 2000,
                "currency": "AED",
            },
            headers={"Idempotency-Key": key},
        )
        assert resp3.status_code == 409

    # Final state: only first transfer
    transfers = get_all_transfers(app)
    assert len(transfers) == 1
    assert transfers[0]["amount"] == 1000

    # Balance reflects only first transfer
    balance = get_wallet_balance_from_db(app, "wallet_001")
    assert balance == 9000
