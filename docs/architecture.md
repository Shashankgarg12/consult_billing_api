# Architecture & Design Notes

## Session State Machine

```mermaid
stateDiagram-v2
    [*] --> unassigned : User creates session
    unassigned --> assigned : User assigns provider
    assigned --> accepted_by_provider : Provider accepts
    accepted_by_provider --> in_progress : User starts (balance >= 5x cost, no active session)
    in_progress --> completed : User ends / Provider ends / System ends (Insufficient Balance)

    unassigned --> cancelled : User cancels
    assigned --> cancelled : User or Provider cancels
    accepted_by_provider --> cancelled : User or Provider cancels
```

## ER Diagram

```mermaid
erDiagram
    USER ||--|| WALLET : owns
    USER ||--o{ RECHARGE_TRANSACTION : initiates
    WALLET ||--o{ WALLET_TRANSACTION : records
    USER ||--o{ CONSULTATION_SESSION : "books (user)"
    USER ||--o{ CONSULTATION_SESSION : "serves (provider)"
    CONSULTATION_SESSION ||--o{ SESSION_BILLING_RECORD : bills

    USER {
        int id PK
        string username
        string role "USER | PROVIDER"
        decimal per_minute_rate "nullable"
    }
    WALLET {
        int id PK
        int user_id FK "unique"
        decimal balance "CHECK >= 0"
    }
    RECHARGE_TRANSACTION {
        int id PK
        int user_id FK
        decimal amount "CHECK > 0"
        string reference "unique"
        string status "pending | success | failed"
    }
    WALLET_TRANSACTION {
        int id PK
        int wallet_id FK
        string transaction_type "credit | debit"
        decimal amount
        decimal balance_after
        string idempotency_key "unique"
    }
    CONSULTATION_SESSION {
        int id PK
        int user_id FK
        int provider_id FK "nullable"
        string status
        decimal per_minute_cost
        bool cost_locked
        datetime started_at
        datetime ended_at
        int billed_minutes
        decimal total_billed_amount
        int actual_talk_seconds
        string ended_by "user | provider | system"
        string end_reason
    }
    SESSION_BILLING_RECORD {
        int id PK
        int session_id FK
        int minute_number "unique with session_id"
        decimal amount
    }
```

## Implementation Decisions

- **Transactional service layer (`wallet/services.py`, `consultations/services.py`)**: Kept views thin and moved state transitions, balance checks, and billing into `@transaction.atomic()` functions with `select_for_update()` row locks. Domain errors raise typed exceptions handled centrally in `config/exceptions.py`.
- **Database constraints as a second line of defense**: `Wallet.balance` has a `CheckConstraint` (`balance >= 0`), and `ConsultationSession` uses a partial `UniqueConstraint` on `user` where `status='in_progress'` so concurrent requests cannot open two active sessions for the same user.
- **Idempotent recharge callbacks**: `process_recharge_callback` locks the `RechargeTransaction` row. Repeated callbacks with the same terminal status return `200 OK` (`already_processed: true`) without crediting again, backed by a unique `idempotency_key` (`recharge:<reference>`) in `WalletTransaction`.
- **Idempotent per-minute billing**: Each charged minute writes a `SessionBillingRecord` with `UniqueConstraint(fields=['session', 'minute_number'])` and a `WalletTransaction` keyed by `session:<id>:minute:<minute_number>`. Calling `/bill/` multiple times for the same elapsed minute will not double-charge.
- **Insufficient balance auto-termination**: During billing, if `wallet.balance < session.per_minute_cost` for the next unbilled minute, billing stops before deducting, the wallet keeps its remaining balance, and the session is marked `completed` with `ended_by='system'` and `end_reason='Insufficient Balance'`.
- **Cost locking**: On `start_session`, `cost_locked` becomes `True` and `ConsultationSession.save()` prevents modifying `per_minute_cost`.
