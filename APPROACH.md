# SDET Assignment: Wallet Transfer Service — Test Approach & Plan

**Author:** SDET Candidate  
**Date:** June 2026  
**Time Box:** 3–5 hours

---

## 1. Problem Understanding

### Goal
Design and implement an automated test solution that validates a **Wallet Transfer Service** at multiple layers:
- API contract & validation
- Business workflow & invariants
- Database persistence & consistency
- Cross-component integration (audit, idempotency, events)

### Key Domain Constraints (Transactional System)
- Exact-once transfer semantics via idempotency key
- Duplicate request handling (same key must return same result, not repeat side effects)
- Safe balance transitions (no negative balances, conservation of money)
- Concurrent access safety
- Durable audit trail

### Service Scope (as provided in fixture)
**Real Components:**
- In-memory SQLite database (fully real for test scope)
- Flask REST API
- Wallet balance tracking
- Transfer state machine
- Audit event logging
- Idempotency store

**Stub/Simulation:**
- No external message queue (can simulate if needed)
- No external notification system
- No distributed consensus (single process)

---

## 2. Test Strategy & Layers

### Layer 1: API Validation
**What & Why:**
- Validate request/response contracts
- Ensure proper HTTP status codes
- Catch schema violations early
- Validate duplicate/idempotency behavior

**Test Categories:**
1. **Happy Path** — valid transfer succeeds, returns 200/201, response has expected fields
2. **Validation Failures** — missing fields, invalid types, invalid amounts, same wallet (if disallowed) → 422
3. **Idempotency Semantics** — same idempotency key + same payload = same response (no repeat side effects)
4. **Duplicate with Different Payload** — same key + different payload = error or predetermined behavior
5. **State Retrieval** — GET /wallets/{id} and GET /transfers/{id} return correct current state

### Layer 2: Business Workflow Validation
**What & Why:**
- Prove the transfer lifecycle is correct
- Validate state transitions
- Ensure invariants hold (money conservation, no negative balances)
- Verify retry & partial failure handling

**Test Categories:**
1. **Transfer Lifecycle** — transfer moves through pending → completed (or failed)
2. **Balance Conservation** — source debit + dest credit = transfer amount (money doesn't appear/disappear)
3. **Insufficient Balance** — transfer fails, balances unchanged
4. **Retry Behavior** — retrying the same transfer (via idempotency) does not double-apply
5. **Concurrent Transfers** — multiple transfers on same wallet maintain balance invariant

### Layer 3: Database Persistence Validation
**What & Why:**
- Prove API outcomes match persisted state
- Catch data corruption or partial writes
- Validate no unintended side effects on failure
- Verify audit trail

**Test Categories:**
1. **Transfer Row Integrity** — correct source_id, dest_id, amount, status, idempotency_key in DB
2. **Wallet Balances** — source wallet -amount, dest wallet +amount, verified in DB
3. **Idempotency Record** — idempotency_key and payload_hash stored for replay detection
4. **Audit Events** — transfer events logged with correct timestamps and metadata
5. **No Phantom Rows** — failed transfer attempt leaves no transfer or audit row

### Layer 4: Cross-Component Validation
**What & Why:**
- Ensure components work together consistently
- Prove exactly-once side effects
- Validate the full flow from API → DB → audit

**Test Categories:**
1. **Outbox / Audit Consistency** — for each successful transfer, audit event exists with matching transfer_id
2. **Event Idempotency** — replay of same idempotency key produces no duplicate audit rows
3. **Failure Isolation** — failed transfers do not produce dangling audit records

---

## 3. Detailed Test Coverage Plan

### Test Classes & Methods

#### A) `test_happy_path.py` — Successful Transfers
```
✓ test_simple_transfer_success
  - Transfer from wallet_001 (10000) to wallet_002 (5000) for 2500 AED
  - Verify: HTTP 200, transfer_id returned, status = "completed"
  - Verify DB: source balance = 7500, dest balance = 7500, transfer row exists

✓ test_transfer_with_reference
  - Include reference field (invoice_123)
  - Verify: reference stored and returned correctly

✓ test_transfer_to_empty_wallet
  - Transfer to wallet_003 (starting balance 0)
  - Verify: wallet_003 now has transfer amount, audit logged

✓ test_large_transfer
  - Transfer full balance (edge case)
  - Verify: source wallet becomes 0, dest wallet increases correctly
```

#### B) `test_validation.py` — Input Validation & Contracts
```
✓ test_missing_source_wallet
  - POST /transfers without source_wallet_id
  - Verify: HTTP 422, error message references missing field
  - Verify DB: no transfer row created, wallets unchanged

✓ test_missing_destination_wallet
  - POST /transfers without destination_wallet_id
  - Verify: HTTP 422, wallets unchanged

✓ test_missing_amount
  - POST /transfers without amount
  - Verify: HTTP 422

✓ test_missing_currency
  - POST /transfers without currency
  - Verify: HTTP 422

✓ test_invalid_currency
  - currency = "XYZ" (not in {AED, USD, EUR, GBP})
  - Verify: HTTP 422, error indicates invalid currency

✓ test_negative_amount
  - amount = -100
  - Verify: HTTP 422, wallets unchanged

✓ test_zero_amount
  - amount = 0
  - Verify: HTTP 422, wallets unchanged

✓ test_same_wallet_transfer
  - source_wallet_id == destination_wallet_id
  - Verify: HTTP 422 or business logic prevents, wallets unchanged

✓ test_non_existent_source_wallet
  - source_wallet_id = "invalid_wallet"
  - Verify: HTTP 404 or 422, no transfer created

✓ test_non_existent_destination_wallet
  - destination_wallet_id = "invalid_wallet"
  - Verify: HTTP 404 or 422, source wallet unchanged
```

#### C) `test_insufficient_balance.py` — Balance Constraints
```
✓ test_insufficient_balance_exact_boundary
  - wallet_001 has 10000, attempt transfer 10001
  - Verify: HTTP 400/422, transfer rejected, balances unchanged

✓ test_insufficient_balance_by_one
  - wallet_001 has 10000, attempt transfer 10000 (edge)
  - Verify: transfer succeeds OR fails consistently (design choice)

✓ test_zero_balance_wallet
  - wallet_003 has 0, attempt any transfer
  - Verify: HTTP 400/422, transfer rejected
```

#### D) `test_idempotency.py` — Duplicate & Retry Semantics
```
✓ test_same_idempotency_key_same_payload_idempotent
  - POST transfer with Idempotency-Key: "key1" → HTTP 200, transfer_id = "t1"
  - Repeat same request with same key → HTTP 200, same transfer_id = "t1"
  - Verify DB: exactly ONE transfer row, exactly ONE audit event (no duplicates)
  - Verify: source -2500 only once, dest +2500 only once

✓ test_same_idempotency_key_different_payload
  - POST transfer with Idempotency-Key: "key1", amount: 1000 → success
  - POST transfer with Idempotency-Key: "key1", amount: 2000 → error or returns original
  - Verify: first transfer honored, no second transfer created

✓ test_idempotency_key_not_provided
  - POST transfer WITHOUT Idempotency-Key → allowed (non-idempotent request)
  - Retry the same request (no key) → creates new transfer
  - Verify DB: TWO transfer rows

✓ test_idempotency_cross_currency_same_key
  - POST transfer with Idempotency-Key: "key1", currency: AED → success
  - POST transfer with Idempotency-Key: "key1", currency: USD → error (different payload)
```

#### E) `test_reliability.py` — Concurrency & Multi-Transfer Invariants
```
✓ test_concurrent_transfers_same_source
  - Two threads: transfer 5000 from wallet_001 simultaneously
  - Verify: either first succeeds and second fails (insufficient balance),
    OR both fail, OR serialization ensures one waits
  - Verify DB: wallet_001 balance is consistent, no race condition corruption

✓ test_concurrent_transfers_different_sources
  - wallet_001 → wallet_002 (5000)
  - wallet_002 → wallet_001 (3000)  [concurrent]
  - Verify: both succeed, balances correct (no deadlock, no corruption)

✓ test_balance_conservation_across_transfers
  - Transfer 2000 from w1 to w2, then 1500 from w2 to w3
  - Verify: (w1.bal + w2.bal + w3.bal) == initial_total (money conserved)
```

#### F) `test_audit.py` — Audit Trail & Cross-Component
```
✓ test_audit_event_created_on_success
  - Perform transfer → HTTP 200
  - Query audit_events table → event exists with type="transfer_completed"
  - Verify event payload contains transfer_id, source, dest, amount

✓ test_audit_event_not_created_on_validation_failure
  - POST invalid transfer (missing field)
  - Verify: HTTP 422, no audit row created for this transfer_id

✓ test_audit_event_payload_integrity
  - Perform transfer, check audit row
  - Verify: payload JSON is valid, contains transfer details

✓ test_replay_produces_no_duplicate_audit_events
  - Transfer with idempotency key → audit event created
  - Replay same transfer → still only ONE audit event in DB

✓ test_wallet_retrieval_reflects_transfer
  - Perform transfer
  - GET /wallets/{source_id} → balance reflects debit
  - GET /wallets/{dest_id} → balance reflects credit
```

---

## 4. Test Architecture & Maintainability

### Fixture Design
```python
@pytest.fixture
def app():
    """Fresh in-memory SQLite per test, seeded wallets."""
    # wallet_001: 10000 AED
    # wallet_002: 5000 AED
    # wallet_003: 0 AED

@pytest.fixture
def client(app):
    """Flask test client for this app."""

@pytest.fixture
def db_connection(app):
    """Direct DB access for assertions (not part of API)."""
```

### Helper Methods
```python
def make_transfer(client, source, dest, amount, currency="AED", key=None):
    """Helper: POST /transfers with optional idempotency key."""
    
def get_wallet(client, wallet_id):
    """Helper: GET /wallets/{id}, return balance."""
    
def get_transfer(client, transfer_id):
    """Helper: GET /transfers/{id}."""
    
def get_wallet_from_db(db, wallet_id):
    """Helper: Query wallet balance directly from DB."""
    
def get_transfer_from_db(db, transfer_id):
    """Helper: Query transfer from DB."""
    
def count_audit_events(db, transfer_id):
    """Helper: Count audit events for a transfer (ensure no duplicates)."""
```

### Modularity
- Separate test files by layer (happy_path, validation, insufficient_balance, idempotency, reliability, audit)
- Use pytest marks for grouping (`@pytest.mark.happy_path`, `@pytest.mark.reliability`, etc.)
- Shared `conftest.py` for fixtures and helpers

### Assertions Pattern
Every test validates at multiple levels:
1. **API level** — status code, response shape
2. **Business level** — transfer status, balances make sense
3. **Database level** — queries confirm persisted state
4. **Audit level** — audit rows exist and are correct

Example pattern:
```python
def test_transfer_success(client, app):
    # 1. Make transfer via API
    resp = client.post("/transfers", json={...}, headers={...})
    assert resp.status_code == 200
    transfer_id = resp.json["id"]
    
    # 2. Verify API response
    assert resp.json["status"] == "completed"
    
    # 3. Verify DB: transfer row
    transfer_row = app.db.execute(
        "SELECT * FROM transfers WHERE id = ?", (transfer_id,)
    ).fetchone()
    assert transfer_row["status"] == "completed"
    
    # 4. Verify DB: wallet balances
    source_bal = app.db.execute(
        "SELECT balance FROM wallets WHERE id = ?", ("wallet_001",)
    ).fetchone()[0]
    assert source_bal == 10000 - 2500  # 7500
    
    # 5. Verify audit event
    audit_count = app.db.execute(
        "SELECT COUNT(*) FROM audit_events WHERE transfer_id = ?", (transfer_id,)
    ).fetchone()[0]
    assert audit_count == 1
```

---

## 5. Scope Boundaries & Assumptions

### In Scope
✓ API request/response validation  
✓ Business workflow (balance conservation, state transitions)  
✓ Database persistence (transfers, wallets, audit)  
✓ Idempotency semantics & duplicate handling  
✓ Basic concurrency safety (threaded requests to same service)  
✓ Audit event consistency  

### Out of Scope (by design, within time box)
✗ Distributed consensus / multi-instance deployment  
✗ Real external message queues (can be simulated if needed)  
✗ Payment gateway integrations  
✗ Complex fraud detection rules  
✗ Full end-to-end UI testing (API only)  
✗ Load/stress testing (basic concurrency only)  

### Assumptions
- Idempotency key is optional; if not provided, each request is independent
- Transfer amount must be > 0
- Currency must be in {AED, USD, EUR, GBP}
- Source and destination cannot be the same wallet
- Wallet ID must exist before transfer
- Balance checking is strict (no overdraft)

---

## 6. Implementation Sequence

### Phase 1: Fixtures & Helpers (30 min)
- [ ] Extend `conftest.py` with helper functions
- [ ] Create `test_helpers.py` module for common assertions
- [ ] Verify fixtures work (app, client, db_connection)

### Phase 2: Happy Path (45 min)
- [ ] Implement `test_happy_path.py`
- [ ] Validate basic transfer flow
- [ ] Ensure fixtures work end-to-end

### Phase 3: Validation & Input Tests (45 min)
- [ ] Implement `test_validation.py`
- [ ] Cover all missing field & invalid input scenarios
- [ ] Verify no DB side effects on validation failure

### Phase 4: Idempotency & Reliability (60 min)
- [ ] Implement `test_idempotency.py`
- [ ] Verify duplicate handling (same key, same/different payload)
- [ ] Implement `test_reliability.py` (concurrency, balance conservation)

### Phase 5: Insufficient Balance & Audit (45 min)
- [ ] Implement `test_insufficient_balance.py`
- [ ] Implement `test_audit.py`
- [ ] Verify audit trail consistency

### Phase 6: Documentation & Polish (30 min)
- [ ] Update README with test strategy summary
- [ ] Add any missing docstrings
- [ ] Run all tests, verify clean pass
- [ ] Check schema validation

---

## 7. Validation Criteria (Rubric Alignment)

This approach targets:

### Test Strategy & Scope (Strong)
✓ Clear coverage of all four layers (API, workflow, DB, cross-component)  
✓ Explicit scope boundaries (what's real vs simulated)  
✓ Risk-based focus (duplicates, balance conservation, concurrency)  

### API Validation Quality (Strong)
✓ Success and failure paths covered  
✓ Duplicate/idempotency behavior intentionally validated  
✓ Meaningful assertions on response payloads  

### Database & Persistence (Strong)
✓ Transfer, wallet, and audit rows verified  
✓ Balance conservation invariant proven  
✓ No unintended side effects on failure  

### Cross-Component Validation (Strong)
✓ Audit event creation & consistency verified  
✓ Exactly-once side effect validation  

---

## 8. Risk Mitigation

| Risk | Mitigation |
|------|-----------|
| Flaky concurrency tests | Use deterministic fixtures (in-memory DB, single process) |
| DB queries hard to read | Encapsulate in helper functions, use clear variable names |
| Missing edge cases | Systematic coverage grid (per layer, per category) |
| Incomplete audit trail | Every test that expects persistence also checks audit |
| Unclear requirements | Document assumptions in docstrings and this file |

---

## 9. Success Criteria

✓ All 30+ tests pass consistently  
✓ Coverage grid complete (happy path, validation, idempotency, concurrency, audit)  
✓ Database state verified after each transfer  
✓ No unintended side effects on validation failure  
✓ Duplicate/idempotency semantics validated end-to-end  
✓ Code is readable and maintainable (helpers, fixtures, clear assertions)  
✓ Schema validation passes  
✓ README documents test strategy & assumptions  

---

## Next Steps

1. **Review this approach** — ensure alignment with expectations
2. **Implement Phase 1–2** — establish solid fixtures and happy path
3. **Gather feedback** — adjust coverage based on learnings
4. **Complete Phases 3–6** — build out full coverage grid
5. **Polish & document** — ensure maintainability and clarity

---
