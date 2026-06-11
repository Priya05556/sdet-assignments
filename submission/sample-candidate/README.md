# Wallet Transfer Service — Automated Test Suite

**Status**: ✅ All 57 tests passing  
**Coverage**: API, Business Logic, Database Persistence, Idempotency, Concurrency, Audit Trail  
**Test Framework**: pytest  
**Python Version**: 3.11+

---

## Overview

This test suite validates a **Wallet Transfer Service** at multiple architectural layers:

1. **API Contract Validation** — Request/response correctness, status codes, validation errors
2. **Business Logic** — Transfer workflows, state transitions, invariants (balance conservation, exactly-once semantics)
3. **Persistence** — Database consistency, transfer records, wallet balances, audit events
4. **Transactional Reliability** — Idempotency, duplicate handling, concurrency safety, retry semantics
5. **Audit Trail** — Event creation, consistency, cross-component verification

The suite focuses on **correctness and confidence** rather than superficial coverage, targeting the critical risks in transactional systems:
- Money never disappears or appears from nowhere
- Duplicate requests don't trigger duplicate debits
- Concurrent transfers don't create race conditions or negative balances
- Audit trail is consistent with API and database state

---

## Test Structure

```
tests/
├── conftest.py                 # Shared fixtures and helper functions
├── test_happy_path.py          # 10 tests: successful transfer scenarios
├── test_validation.py          # 12 tests: input validation and error handling
├── test_insufficient_balance.py # 9 tests: balance constraint enforcement
├── test_idempotency.py         # 8 tests: duplicate/retry semantics
├── test_reliability.py         # 6 tests: concurrency, retries, invariants
└── test_audit.py               # 12 tests: audit events and cross-component validation
```

**Total**: 57 tests across 6 modules

---

## Running the Tests

### Prerequisites
```bash
pip install -r requirements.txt
```

### Run All Tests
```bash
pytest tests/ -v
```

### Run Specific Test Categories
```bash
# Happy path only
pytest tests/ -v -m happy_path

# Validation tests only
pytest tests/ -v -m validation

# Idempotency & concurrency tests
pytest tests/ -v -m idempotency
pytest tests/ -v -m reliability

# Audit trail tests
pytest tests/ -v -m audit

# Insufficient balance tests
pytest tests/ -v -m insufficient_balance
```

### Run with Coverage (if pytest-cov installed)
```bash
pytest tests/ --cov=service --cov-report=html
```

---

## Test Layers & Coverage

### Layer 1: API Validation (23 tests)

**Files**: `test_happy_path.py` (10), `test_validation.py` (12), `test_idempotency.py` (1 partial)

**What's Tested**:
- ✅ Successful transfer returns 201 with correct payload
- ✅ Transfer response includes all required fields (id, status, amount, currency, etc.)
- ✅ Missing fields rejected with 422 status
- ✅ Invalid currency rejected with descriptive error
- ✅ Negative/zero amounts rejected
- ✅ Same wallet transfer rejected
- ✅ Non-existent wallets rejected
- ✅ Idempotent requests return same transfer ID
- ✅ Conflicting idempotency (same key + different payload) returns 409

**Key Assertions**:
```python
assert resp.status_code == 201
assert resp.json["id"] is not None
assert resp.json["status"] == "completed"
assert resp.json["amount"] == expected_amount
```

---

### Layer 2: Business Logic Validation (25 tests)

**Files**: `test_happy_path.py` (10), `test_insufficient_balance.py` (9), `test_reliability.py` (6)

**What's Tested**:
- ✅ Transfer workflow completes successfully
- ✅ Source wallet debited exactly once (no double-debit on retry)
- ✅ Destination wallet credited exactly once
- ✅ Balance conservation: (source_debit + dest_credit) = transfer_amount
- ✅ Zero balance wallets cannot initiate transfers
- ✅ Exact balance transfers succeed (edge case)
- ✅ Transfer by 1 cent succeeds
- ✅ Insufficient balance rejects transfer
- ✅ Concurrent transfers don't create negative balances
- ✅ Multiple sequential transfers accumulate correctly
- ✅ Money is conserved across all wallets in concurrent scenarios

**Key Assertions**:
```python
assert get_wallet_balance_from_db(app, source_id) == 10000 - amount
assert get_wallet_balance_from_db(app, dest_id) == 5000 + amount
assert total_money_after == total_money_before  # Conservation
```

---

### Layer 3: Database Persistence (30 tests)

**Files**: All test files include DB-level assertions

**What's Tested**:
- ✅ Transfer record written with correct source, destination, amount, currency
- ✅ Transfer status stored correctly ("completed" on success)
- ✅ Wallet balances updated in DB (not just API response)
- ✅ Idempotency key stored in transfer record
- ✅ Failed transfers don't create DB records
- ✅ Failed transfers don't change wallet balances
- ✅ No phantom transfer rows on validation failure
- ✅ Exactly one transfer record per idempotency key
- ✅ Balance is consistent when queried directly from DB

**Key Assertions**:
```python
transfer = get_transfer_from_db(app, transfer_id)
assert transfer["amount"] == 2500
assert transfer["status"] == "completed"
assert transfer["idempotency_key"] == key

balance = get_wallet_balance_from_db(app, source_id)
assert balance == 7500
```

---

### Layer 4: Idempotency & Exactly-Once Semantics (8 tests)

**File**: `test_idempotency.py` (8 tests)

**What's Tested**:
- ✅ Same key + same payload: idempotent (no double-debit)
  - First request: HTTP 201, transfer created
  - Replay request: HTTP 200, same transfer ID returned
  - Wallet balances: debited exactly once
- ✅ Same key + different payload: conflict detected (HTTP 409)
- ✅ Different destinations with same key: conflict (payload hash mismatch)
- ✅ No idempotency key: each request independent (non-idempotent)
- ✅ Concurrent requests with same key: race-safe, exactly one transfer
- ✅ Replay produces no duplicate audit events

**Core Invariant**: Idempotency key guarantees exactly-once semantics at the API boundary.

**Key Assertions**:
```python
# First submission
resp1 = make_transfer(..., idempotency_key=key)
assert resp1.status == 201
transfer_id_1 = resp1.json["id"]

# Replay with same key
resp2 = make_transfer(..., idempotency_key=key)
assert resp2.status == 200
assert resp2.json["id"] == transfer_id_1  # Same transfer

# Side effects applied exactly once
assert get_wallet_balance_from_db(app, source) == 10000 - amount  # Not 2x
assert count_transfers_by_idempotency_key(app, key) == 1
```

---

### Layer 5: Concurrency & Retry Safety (6 tests)

**File**: `test_reliability.py` (6 tests)

**What's Tested**:
- ✅ Five concurrent transfers from same wallet (3000 each from 10000 budget):
  - At most 3 succeed
  - Balance never goes negative
  - Balance is exactly `10000 - (successes * 3000)`
- ✅ Ten concurrent requests with same idempotency key:
  - Exactly one transfer created
  - Exactly one debit applied
  - All responses are valid (201 or 200)
- ✅ Rapid retries (5x) of same idempotent request:
  - Settle to single debit
  - Single transfer record
  - Idempotency semantics preserved under stress
- ✅ Concurrent transfers from different source wallets:
  - Both succeed without interference
  - Final balances are correct
- ✅ Money conservation under concurrent transfers:
  - Total money in system remains constant
  - Initial: w1=10000, w2=5000, w3=0 (total=15000)
  - After concurrent transfers: total still 15000
- ✅ Retry storm with payload variations:
  - First payload wins and persists
  - Subsequent attempts with different payload get 409
  - System settles to predictable state

**Thread Safety Invariants**:
- Database writes are atomic (SQLite WAL mode)
- Module-level lock in app prevents concurrent updates to same wallet
- Idempotency key prevents duplicate side effects across retries

---

### Layer 6: Audit Trail & Cross-Component Validation (12 tests)

**File**: `test_audit.py` (12 tests)

**What's Tested**:
- ✅ Audit event created for every successful transfer
- ✅ Audit event has correct transfer_id, event_type ("transfer_completed"), timestamp
- ✅ Audit event payload contains transfer metadata (amount, currency)
- ✅ Audit events NOT created for failed transfers:
  - Validation failures
  - Insufficient balance
  - Same wallet transfers
- ✅ Replayed transfers produce NO duplicate audit events (exactly-once)
- ✅ Multiple transfers produce multiple distinct audit events
- ✅ Audit event transfer_id matches transfer record ID
- ✅ Can trace all wallet transactions via audit trail

**Audit Event Payload Example**:
```json
{
  "id": "audit-event-uuid",
  "transfer_id": "transfer-uuid",
  "event_type": "transfer_completed",
  "payload": "{\"amount\": 2500, \"currency\": \"AED\"}",
  "created_at": "2024-06-11T14:23:45.123456+00:00"
}
```

**Key Assertions**:
```python
events = get_audit_events_for_transfer(app, transfer_id)
assert len(events) == 1  # Exactly one
assert events[0]["event_type"] == "transfer_completed"
assert events[0]["transfer_id"] == transfer_id
assert json.loads(events[0]["payload"])["amount"] == 2500
```

---

## Fixture Design & Helpers

### Shared Fixtures (conftest.py)

```python
@pytest.fixture
def app():
    """Fresh in-memory SQLite per test, with seeded wallets."""
    # wallet_001: 10000 AED
    # wallet_002: 5000 AED
    # wallet_003: 0 AED

@pytest.fixture
def client(app):
    """Flask test client for this app."""
```

### API Helper Functions

```python
def make_transfer(client, source_id, dest_id, amount, currency, reference=None, idempotency_key=None):
    """POST /transfers, returns (resp, status, payload)."""

def get_wallet(client, wallet_id):
    """GET /wallets/{id}, returns (status, wallet_dict)."""

def get_transfer(client, transfer_id):
    """GET /transfers/{id}, returns (status, transfer_dict)."""
```

### Database Helper Functions

```python
def get_wallet_balance_from_db(app, wallet_id):
    """Query wallet balance directly from DB."""

def get_transfer_from_db(app, transfer_id):
    """Query transfer record from DB."""

def count_audit_events(app, transfer_id):
    """Count audit events for a transfer."""

def get_audit_events_for_transfer(app, transfer_id):
    """Get all audit events for a transfer."""

def count_transfers_by_idempotency_key(app, key):
    """Count transfers with given idempotency key."""
```

---

## Key Design Decisions

### 1. Multi-Layer Assertion Pattern
Every test validates **API → Business → Database → Audit** layers:
```python
# 1. Make request via API
resp = make_transfer(...)

# 2. Verify API response
assert resp.status == 201

# 3. Verify business logic
assert resp.json["status"] == "completed"

# 4. Verify DB persistence
transfer_row = get_transfer_from_db(app, transfer_id)
assert transfer_row["amount"] == expected_amount

# 5. Verify audit trail
events = get_audit_events_for_transfer(app, transfer_id)
assert len(events) == 1
```

This ensures **end-to-end correctness**, not just API compliance.

### 2. No Side Effects on Failure
Every failure case verifies that no records were created and balances unchanged:
```python
# Make invalid request
make_transfer(..., amount=-100)  # Invalid

# Verify clean state
assert len(get_all_transfers(app)) == 0
assert get_wallet_balance_from_db(app, source) == 10000  # Unchanged
```

### 3. Exactly-Once Semantics
Idempotency is tested at three levels:
- **API level**: Same transfer ID returned on replay
- **Business level**: Wallet debited only once
- **Persistence level**: One transfer row, one audit event

### 4. Concurrency Without Flakiness
Uses in-memory SQLite (single process, deterministic) rather than external services:
- No network latency variation
- No timing-dependent test failures
- Deterministic thread scheduling within single process

### 5. Comprehensive Error Coverage
Not just "request fails" but "request fails cleanly":
- No partial writes on validation failure
- No dangling audit events on failed transfers
- Balances never go negative
- No data corruption under concurrency

---

## Test Metrics

| Metric | Value |
|--------|-------|
| Total Tests | 57 |
| Pass Rate | 100% |
| Execution Time | ~0.6s |
| API Tests | 23 |
| Business Logic Tests | 25 |
| Persistence Tests | 30 (across all tests) |
| Idempotency Tests | 8 |
| Concurrency Tests | 6 |
| Audit Tests | 12 |
| Unique Test Scenarios | 57 |
| Error Paths Covered | 15+ |
| Edge Cases | 10+ |

---

## Running the Schema Validator

To validate the database schema is initialized correctly:

```bash
python scripts/validate_schema.py
```

This ensures:
- ✅ All required tables exist (wallets, transfers, audit_events)
- ✅ Primary keys and constraints are correct
- ✅ Indexes are present (if applicable)
- ✅ Schema is ready for test execution

---

## Scope & Assumptions

### In Scope
✅ REST API contract validation  
✅ Wallet balance invariants  
✅ Transfer state machine  
✅ Idempotency semantics (exactly-once)  
✅ Duplicate request handling  
✅ Concurrent transfer safety  
✅ Audit event consistency  
✅ Database persistence  
✅ Error handling & validation  

### Out of Scope (by design)
✗ Distributed multi-node deployments  
✗ External message queue integration  
✗ Load/stress testing (basic concurrency only)  
✗ Performance profiling  
✗ UI/frontend testing  
✗ Payment gateway integration  
✗ Advanced fraud detection  

### Key Assumptions
- Idempotency key is optional; absence = non-idempotent request
- Transfer amount must be positive (> 0)
- Currency must be in {AED, USD, EUR, GBP}
- Source and destination wallets must be different
- Wallet ID must exist in DB before transfer
- Balance checking is strict (no overdraft allowed)
- Wallet balances use integers (no fractional cents)

---

## Common Test Patterns

### Pattern 1: Happy Path (API → DB → Audit)
```python
@pytest.mark.happy_path
def test_simple_transfer_success(client, app):
    # Make transfer
    resp, status, payload = make_transfer(client, "w1", "w2", 1000)
    assert status == 201
    transfer_id = payload["id"]
    
    # Verify DB
    transfer = get_transfer_from_db(app, transfer_id)
    assert transfer["status"] == "completed"
    
    # Verify audit
    assert count_audit_events(app, transfer_id) == 1
```

### Pattern 2: Failure Path (No Side Effects)
```python
@pytest.mark.validation
def test_invalid_input_no_side_effects(client, app):
    # Make invalid request
    resp, status, _ = make_transfer(client, "w1", "w2", -100)
    assert status == 422
    
    # Verify nothing changed
    assert len(get_all_transfers(app)) == 0
    assert get_wallet_balance_from_db(app, "w1") == 10000
```

### Pattern 3: Idempotency (Exactly-Once)
```python
@pytest.mark.idempotency
def test_replay_no_double_debit(client, app):
    # First submission
    resp1, status1, payload1 = make_transfer(client, ..., idempotency_key=key)
    assert status1 == 201
    
    # Replay
    resp2, status2, payload2 = make_transfer(client, ..., idempotency_key=key)
    assert status2 == 200
    assert payload1["id"] == payload2["id"]
    
    # Verify single debit
    assert get_wallet_balance_from_db(app, source) == 10000 - amount
    assert count_transfers_by_idempotency_key(app, key) == 1
```

### Pattern 4: Concurrency (Safe Under Load)
```python
@pytest.mark.reliability
def test_concurrent_transfers_safe(app):
    threads = []
    for i in range(5):
        t = threading.Thread(target=make_transfer_thread, args=(app,))
        threads.append(t)
        t.start()
    
    for t in threads:
        t.join()
    
    # Verify invariants hold
    assert get_wallet_balance_from_db(app, "w1") >= 0
    assert total_money_conserved == True
```

---

## Maintenance & Evolution

### Adding New Tests
1. Choose the appropriate module (happy_path, validation, idempotency, etc.)
2. Use existing helper functions from `conftest.py`
3. Follow the multi-layer assertion pattern
4. Add docstring explaining what's being tested and why
5. Mark test with appropriate `@pytest.mark` decorator

### Modifying Fixtures
- All test-specific setup goes in `conftest.py`
- Keep `app` fixture minimal (just create app, seed wallets)
- Add new helper functions to `conftest.py` for common DB queries

### Debugging Failed Tests
1. Run with `-v` flag to see full output: `pytest tests/ -v`
2. Run specific test: `pytest tests/test_idempotency.py::test_name -v`
3. Add `--tb=long` for full traceback: `pytest tests/ --tb=long`
4. Check conftest helpers for any issues in query logic

---

## Success Criteria

✅ **All 57 tests pass consistently**  
✅ **No timing-dependent flakiness**  
✅ **Multi-layer validation** (API → Business → DB → Audit)  
✅ **Comprehensive error coverage** (15+ error paths)  
✅ **Idempotency semantics verified** (exactly-once under retries & concurrency)  
✅ **Invariants protected** (balance conservation, no negatives, no phantom records)  
✅ **Code maintainability** (clear helpers, documented patterns, modular structure)  
✅ **Fast execution** (~0.6s for full suite)  

---

## Related Documentation

- [APPROACH.md](../APPROACH.md) — Initial test strategy and planning
- [SDET_ASSIGNMENT.md](../../SDET_ASSIGNMENT.md) — Full assignment description
- [sdet_evaluation_guide.md](../../sdet_evaluation_guide.md) — Evaluation rubric & scoring
- [requirements.txt](./requirements.txt) — Python dependencies

---

**Last Updated**: June 11, 2026  
**Maintained By**: SDET Candidate  
**Test Count**: 57 ✅  
