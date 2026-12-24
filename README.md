# Inventory SaaS

[![Backend CI](https://github.com/mohrezvelayati/inventory-SaaS/actions/workflows/ci.yml/badge.svg)](https://github.com/mohrezvelayati/inventory-SaaS/actions/workflows/ci.yml)
[![CodeQL](https://github.com/mohrezvelayati/inventory-SaaS/actions/workflows/codeql.yml/badge.svg)](https://github.com/mohrezvelayati/inventory-SaaS/actions/workflows/codeql.yml)

A multi-tenant inventory, sales, customer, and demand-management platform for
small retail businesses and online shops.

The backend is a Django REST API. The mobile-first Persian/RTL React client is
maintained separately in
[`mohrezvelayati/inventory-saas-frontend`](https://github.com/mohrezvelayati/inventory-saas-frontend).

> Current maturity: live portfolio MVP running on Liara with demo data only.
> Upgrade PostgreSQL and complete the restore drill before storing real customer
> data.

## Live Demo

- [Frontend demo](https://dastaket-app.liara.run/)
- [Swagger UI](https://dastaket-api.liara.run/api/v1/docs/)
- [OpenAPI schema](https://dastaket-api.liara.run/api/v1/schema/)
- [API readiness check](https://dastaket-api.liara.run/api/v1/health/ready/)

Use **ورود به نسخهٔ نمایشی** on the login page to enter the shared, writable
portfolio store without registering or entering credentials. The synthetic
tenant is rebuilt on backend deploy/startup, and no real customer data belongs
in this environment.

## What the MVP Does

- JWT registration, login, refresh, logout, and current-user context
- Password change, token revocation, and optional SMS OTP password recovery
- One-store-per-user tenant isolation
- Manager, seller, and admin roles with capability permissions
- Secure phone-bound employee invitations
- Store, profile, member, role, and capability management
- Catalog APIs for categories, optional product images, optional-size variants,
  individual pricing, bulk sale-price updates, search, filtering, and ordering
- Cached stock balances backed by an inventory movement audit trail
- Atomic batch purchase entry across sized and sizeless products
- Draft sales, atomic checkout, split payments, Digipay markup, customer credit
  and repayments, and cancellation
- Asynchronous sale-completion email notifications backed by a persistent
  outbox and bounded Celery retries
- Per-store delayed post-purchase SMS settings plus manual campaigns with
  customer filtering, personalization, audit history, and SMS.ir delivery
  through Celery
- Tenant-scoped customer management and search/filter by gender and age
- Wanted-product demand aggregation with customer and optional image auditing
- Dashboard metrics and financial/inventory reports
- Pagination and OpenAPI/Swagger documentation
- PostgreSQL-backed integration, tenant, permission, concurrency, schema, and
  end-to-end smoke tests

The core business workflow is:

```text
Register owner
-> create store
-> create catalog and variants
-> enter stock
-> create customer
-> build draft sale
-> checkout atomically
-> inspect inventory/dashboard/reports
-> record unavailable demand
-> invite employees
```

## Technology

- Python 3.12
- Django 5.2 LTS
- Django REST Framework 3.16.1
- PostgreSQL
- SimpleJWT
- drf-spectacular / OpenAPI / Swagger UI
- Docker / Docker Compose
- GitHub Actions and Liara, with optional Sentry integration
- Redis-backed dashboard caching
- Celery 5.6 with Redis as the message broker

Dependencies are pinned in [`requirements.txt`](requirements.txt).

## Backend Structure

```text
config/       Settings and root URL configuration
users/        Custom User, registration, profile/current-user context
stores/       Store, memberships, capabilities, invitations
catalog/      Categories, products, variants, pricing and filters
inventory/    Stock mutation, balances and movement history
sales/        Drafts, line items, checkout and cancellation
customers/    Tenant-scoped customer CRUD, search and gender/age filters
wanted/       Unavailable-product demand aggregation
dashboard/    Dashboard metrics and analytical reports
notifications/ Persistent outbox events and external notification delivery
tests/        Cross-app integration, concurrency and smoke tests
```

The preferred write path is:

```text
API View -> Serializer validation -> Service -> Model / PostgreSQL
```

- Views handle HTTP, permissions, and tenant-scoped lookup.
- Serializers validate input and describe response contracts.
- Services own business rules, transactions, locks, and state transitions.
- Models and migrations enforce persistence constraints.

## Non-Negotiable Domain Rules

### Tenant isolation

- One user has at most one `StoreMembership` in the MVP.
- Resolve the store with `get_current_membership(user)`; never use
  `.memberships.first()`.
- Every business queryset and relation input must be scoped to the current
  store.
- Cross-store objects normally return `404` to avoid leaking their existence.

### Inventory

- `ProductVariant.current_stock` is a cached balance.
- `InventoryMovement` is the audit trail.
- All stock changes go through `create_inventory_movement()`.
- Purchase quantities are positive.
- Adjustments are non-zero and may be positive or negative.
- Sale movements are negative and can only be created by checkout.
- Batch purchase entry creates missing variants when prices are supplied and
  records every quantity through the normal movement audit trail.
- A product may use sized variants or one sizeless variant, never both.
- Sizeless purchase items send `without_size: true`; their persisted and
  returned `size` is `null` rather than an empty or invented size label.
- A batch is atomic: if any item is invalid, no size, stock, or movement from
  that request is persisted.
- The resulting stock may never become negative.

### Sales

- A Sale begins as `draft`; only drafts and their items can be edited/deleted.
- SaleItem price and cost are snapshots taken when the item is added.
- Discounts cannot be negative or exceed the line subtotal.
- Checkout locks the Sale and Variants, aggregates duplicate Variant demand,
  validates stock, creates movements, and completes the Sale atomically.
- Checkout accepts an optional payment breakdown. Payment rows must be unique
  by method, and their sum plus any credit must equal the final invoice total.
- Digipay can be combined with cash, POS card, or card transfer. It requires a
  selected customer, and any Digipay markup is calculated on the discounted
  item total without changing the catalog or `SaleItem` price snapshots.
- Drafts have no public sale number. Successful checkout assigns a sequential
  `sale_number` within that store; the global `id` remains an internal API and
  URL identifier.
- Cancelling a completed Sale keeps the record and restores stock with positive
  adjustment movements.

### Membership and invitations

- Managers have implicit full access and exclusively manage members,
  capabilities, invitations, and store settings.
- Employees join through a phone-bound invitation as `seller` or `admin`.
- Invitation tokens are single-use, revocable, valid for seven days, and stored
  only as SHA-256 hashes.
- Automatic SMS/email delivery is outside the MVP; the manager manually shares
  the returned link.

## Roles and Capability Codes

```text
manage_catalog
view_inventory
manage_inventory
create_sale
view_sales
manage_customers
manage_wanted
view_dashboard
manage_members
manage_sms
```

Default assignments:

| Role | Defaults |
| --- | --- |
| `manager` | All capabilities; access is also implicit in backend checks |
| `seller` | Create/view sales, view inventory, view dashboard |
| `admin` | Seller defaults plus manage wanted demand |

Frontend permission gates improve UX; backend permission classes remain the
security boundary.

## API

All business routes are under `/api/v1/`.

Main route groups:

```text
/api/v1/users/
/api/v1/auth/
/api/v1/stores/
/api/v1/catalog/
/api/v1/inventory/
/api/v1/sales/
/api/v1/customers/
/api/v1/wanted/
/api/v1/dashboard/
/api/v1/notifications/
/api/v1/health/
```

Interactive documentation:

```text
Swagger UI: http://127.0.0.1:8000/api/v1/docs/
OpenAPI:    http://127.0.0.1:8000/api/v1/schema/
Admin:      http://127.0.0.1:8000/admin/
```

Use the generated OpenAPI schema and Swagger UI as the authoritative public API
reference.

Sale checkout remains backward-compatible with the previous empty request. A
new split Digipay checkout sends the payment breakdown and markup percentage:

```json
{
  "digipay_markup_percent": "5.00",
  "payments": [
    {"method": "digipay", "amount": "10000000"},
    {"method": "cash", "amount": "2600000"}
  ]
}
```

`POST /api/v1/sales/{sale_id}/complete/` recalculates the item total on the
backend, rounds the markup to one toman, and requires payments plus credit
to match the final total. Sale responses expose `items_amount`,
`digipay_markup_percent`, `digipay_markup_amount`, and read-only `payments`.
Completed and cancelled sales retain these payment snapshots for audit.

To sell on credit, select a customer on the draft and send a separate
`credit_amount` at checkout. For a 7,000,000 toman invoice, for example:

```json
{
  "payments": [{"method": "cash", "amount": "5000000"}],
  "credit_amount": "2000000"
}
```

An entirely unpaid sale sends `payments: []` and the full total as credit.
Credit can be combined with any of the existing checkout payment methods.
Stock is deducted once at normal checkout. The sale exposes `credit_amount`
(original credit), `repaid_amount`, `paid_amount` and `outstanding_amount`
as whole-toman strings. `payment_method` is `credit` for credit-only
checkout and `mixed` when combined with a checkout payment.

Use `GET /api/v1/sales/?outstanding=true&customer_id={id}` for open
invoices (the customer filter is optional). Use GET or POST
`/api/v1/sales/{sale_id}/credit-repayments/` to list or record later
receipts. POST accepts `method` (`cash`, `card`, `online`), a positive
whole-toman `amount`, and a UUID `request_id`. Reuse the same UUID only
when retrying the same receipt: a new receipt returns 201 and a matching
retry returns 200. Later receipts do not modify prices, inventory, or the
original payments. Cancelling a sale closes its debt but keeps receipt
history; any necessary refund is handled outside the app. Customers
linked to credit sales cannot be deleted, preserving invoice attribution.
Sales reports still count invoice value once, not subsequent receipts.

Use `GET /api/v1/sales/debtors/?page=1` for the paginated list of customers
with outstanding balances. Each result contains `customer_id`,
`customer_name`, `outstanding_amount` (a whole-toman string), and
`open_invoice_count`. The API totals each customer's open invoices after all
recorded repayments, excludes cancelled, draft, and settled invoices, and
sorts by highest balance first. Access requires `view_sales` and is limited
to the current store.

`GET /api/v1/sales/debtors/summary/` returns the current store's
`outstanding_amount` (whole-toman string), `debtor_count`, and
`open_invoice_count` across all open balances. It uses the same access rules
as the debtor list and is independent of report dates and pagination.

Managers, or employees explicitly assigned `manage_sms`, configure the store's
SMS workflow through:

```text
GET/PATCH /api/v1/notifications/sms-settings/
GET       /api/v1/notifications/sms-events/
GET       /api/v1/notifications/sms-audience/
GET/POST  /api/v1/notifications/sms-campaigns/
GET       /api/v1/notifications/sms-campaigns/{campaign_id}/recipients/
```

The setting supports a 5-minute to 30-day delay and a text template containing
only the documented variables returned by the settings endpoint. Sales without
a customer complete normally without scheduling SMS. Settings default to
disabled. Managers have implicit access; `manage_sms` is not assigned to seller
or admin by default and can be granted or revoked through the existing member
permission APIs. Customer API responses retain a read-only
`sms_consent: true` compatibility value; it is not a stored or editable
preference in this MVP.

Authorized SMS managers can also build one-time campaigns for explicitly
selected customers or every customer matching name/phone search, gender, age,
and completed-purchase date filters. Campaign templates support only
`{customer_name}` and `{store_name}`. The backend creates one personalized,
auditable recipient snapshot per customer and Celery delivers those rows in
the background. Deleting a customer before delivery cancels that recipient.
The default safety limit is 500 recipients per campaign
(`SMS_CAMPAIGN_MAX_RECIPIENTS`). Scheduled/recurring marketing campaigns and
provider delivery receipts are intentionally outside this MVP.

Wanted demand is aggregated by product name and size, while each registration
keeps its own customer audit row. Creating a wanted request requires a customer
from the current store. `manage_wanted` can read the tenant-scoped customer
list for this picker, but customer mutations still require
`manage_customers`. Customer contact history is available from:

```text
GET /api/v1/wanted/{wanted_id}/requests/
```

Each wanted registration may include one optional `image` sent as
`multipart/form-data`. The image belongs to that customer request rather than
the aggregated wanted product. Request history returns `image: URL | null` for
each row, so multiple customers can keep different reference images.
Wanted list, detail, and create responses also include the read-only
`cover_image`. It uses the newest non-empty customer-request image, falls back
to the linked product image, and otherwise returns `null`.

Product create and update requests accept one optional `image`. Send a file as
`multipart/form-data`; send `image: null` in a PATCH request to clear it. The
default upload limit is 5 MB. Existing products remain valid with `image: null`.

## Local Backend Setup

Prerequisites:

- Python 3.12
- PostgreSQL
- A PostgreSQL user allowed to create the test database

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py runserver
```

To create or rebuild the complete shared demo tenant locally:

```bash
DEMO_MODE_ENABLED=true python manage.py seed_demo --reset
```

The command uses the existing catalog, inventory, sales, membership,
invitation, and wanted services so cached stock and audit history remain
consistent. It refuses to run unless demo mode is explicitly enabled.

Alternatively, start PostgreSQL, Redis, Django, and the Celery worker together:

```bash
docker compose up -d --build db redis backend worker beat
```

Redis database `0` is the Celery broker and database `1` stores dashboard
cache entries. The worker consumes background jobs independently from the web
process. Completed sales enqueue an email task only after the database
transaction commits. Delayed SMS due times remain in PostgreSQL; Celery Beat
checks once per minute and queues only due events.

Confirm the worker is reachable with:

```bash
docker compose exec worker celery -A config inspect ping
```

If a broker outage leaves notification events pending, queue the oldest 100
again with:

```bash
python manage.py retry_notifications
```

Use `--include-failed` only after checking provider logs, because a failed
client response does not always prove that the provider rejected the email.
Use `--limit=N` to control the batch size.

Configuration is environment-based. Copy `.env.example` to `.env` for local
overrides and never commit real secrets.

Local product and wanted-request uploads use `MEDIA_ROOT`, and Docker Compose
keeps them in the `media_data` volume. Django serves `/media/` only in
development. Production must either mount a durable media path and serve it
through the reverse proxy,
or configure an external object-storage backend. A PostgreSQL backup contains
only image paths, not the image files themselves.

## Verification

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test
.venv/bin/python manage.py spectacular \
  --file /tmp/inventory-openapi.yaml --validate
```

Verified on 2026-12-24 with Python 3.12 and Django 5.2:

- 243 Django tests passed against PostgreSQL
- No pending model/migration changes
- Django system check passed
- OpenAPI validation reported zero errors

The test suite covers authentication and password recovery, profile/store
settings, invitations, roles/capabilities, tenant isolation, catalog filters
and bulk pricing, customer/Wanted flows, inventory invariants, concurrent batch
purchases and checkout, concurrent demand increments, sales lifecycle,
dashboard/report correctness, schema paths, and the complete
owner-registration-to-employee-invitation smoke workflow. Notification tests
also cover commit-safe enqueueing, broker failure isolation, delivery state,
deduplication, retry behavior, and bounded manual recovery.

## Deployment and Operations

- [`liara_pre_start.sh`](liara_pre_start.sh): migrations, static files, and demo
  setup before startup
- [`supervisor.conf`](supervisor.conf): Celery worker and Beat processes
  configuration
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md): monitoring, backup, restore,
  rollback, secret rotation, and incident response
- [`docs/DEMO_CHECKLIST.md`](docs/DEMO_CHECKLIST.md): repeatable manual
  portfolio demo
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md): legacy Render deployment reference

The live backend and Celery worker run on Liara. The Vite frontend is deployed
from its separate repository and uses `VITE_API_BASE_URL` to reach this API.
[`render.yaml`](render.yaml) remains available as an alternative Render
blueprint rather than the configuration for the current live demo.

Known non-blocking gaps include manual invitation delivery and inconsistent
legacy formatting/error language.

Post-purchase SMS uses the platform's SMS.ir account rather than storing a
provider credential per store. Production requires `CUSTOMER_SMS_BACKEND=sms_ir`,
`SMS_IR_API_KEY`, and `SMS_IR_LINE_NUMBER`. The API key is an environment secret
and must never be committed or returned to the frontend. Provider acceptance is
stored as `sent`; handset delivery receipts are not tracked in the MVP.

## Production Guardrail

The public deployment is a portfolio environment with synthetic demo data, not
a production data environment. Provision backed-up PostgreSQL, enable Sentry
and uptime monitoring, configure the SMS provider, and complete a restore drill
before storing real customer data.

## License

MIT — see [`LICENSE`](LICENSE).
