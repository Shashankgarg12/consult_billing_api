# consult-billing-api

Django + DRF backend for paid 1:1 consultation sessions with prepaid wallets, idempotent mock recharges, state-machine session transitions, and synchronous per-minute billing.

## Stack

- Python 3.12+
- Django + Django REST Framework + `djangorestframework-simplejwt`
- SQLite for local development (PostgreSQL supported via env vars)

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

To point at PostgreSQL instead of SQLite, install `psycopg[binary]` and set:

```bash
export POSTGRES_DB=wallet_billing
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=secret
export POSTGRES_HOST=localhost
export POSTGRES_PORT=5432
```

## Running Tests

```bash
python manage.py test -v 2
```

## API Summary

### Auth (`/api/auth/`)
- `POST /api/auth/register/` — register a `USER` or `PROVIDER` account (auto-creates a `Wallet`)
- `POST /api/auth/login/` — get JWT `access` and `refresh` tokens
- `POST /api/auth/token/refresh/` — refresh access token
- `GET /api/auth/me/` — current user profile
- `GET /api/auth/providers/` — list provider accounts

### Wallet & Mock Recharge (`/api/wallet/`)
- `GET /api/wallet/` — view current balance
- `GET /api/wallet/transactions/` — credit/debit ledger
- `GET /api/wallet/recharges/` — recharge history (`USER` only)
- `POST /api/wallet/recharge/initiate/` — create a `pending` recharge (`USER` only)
- `POST /api/wallet/recharge/callback/` — mock payment callback (`{"reference": "...", "status": "success" | "failed"}`)

### Sessions & Billing (`/api/sessions/`)
- `GET /api/sessions/` — list sessions for the authenticated user or provider
- `POST /api/sessions/` — create session in `unassigned` state (or `assigned` if `provider_id` is passed)
- `GET /api/sessions/<id>/` — session details and per-minute billing records
- `POST /api/sessions/<id>/assign/` — `unassigned` -> `assigned` (`USER`)
- `POST /api/sessions/<id>/accept/` — `assigned` -> `accepted_by_provider` (assigned `PROVIDER`)
- `POST /api/sessions/<id>/start/` — `accepted_by_provider` -> `in_progress` (`USER`, requires `balance >= 5 * per_minute_cost` and no other active session)
- `POST /api/sessions/<id>/bill/` — bill unbilled whole minutes; auto-completes session if wallet cannot cover the next minute
- `POST /api/sessions/<id>/end/` — `in_progress` -> `completed` (`USER` or assigned `PROVIDER`)
- `POST /api/sessions/<id>/cancel/` — cancel before `in_progress` (`USER` or assigned `PROVIDER`)

## Quick Flow Example

1. Register a `USER` and a `PROVIDER`, then log in to get Bearer tokens.
2. User calls `POST /api/wallet/recharge/initiate/` with `{"amount": "300.00"}` -> gets `reference`.
3. Mock gateway calls `POST /api/wallet/recharge/callback/` with `{"reference": "<ref>", "status": "success"}`.
4. User creates session (`{"per_minute_cost": "50.00"}`), assigns provider, provider calls `/accept/`, user calls `/start/`.
5. Call `POST /api/sessions/<id>/bill/` periodically (or pass `{"elapsed_minutes": 2}` for manual testing without waiting in real time).
6. User or provider calls `/end/`, or billing auto-ends the session when wallet balance drops below `per_minute_cost`.

## Diagrams & Design Notes

See [docs/architecture.md](docs/architecture.md) for the session state diagram, ER diagram, and implementation notes.
