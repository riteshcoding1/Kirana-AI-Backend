# Kirana AI Backend

Voice-first Django & Django REST Framework backend (plus responsive web interface) for Indian kirana shops.

- Prices are stored as positive integer **paise** (no floating-point rounding bugs).
- Stock is stored as integers in **pieces (`pc`), grams (`kg`), or millilitres (`L`)**.
- Every resource is strictly isolated to the authenticated shopkeeper (`shop__owner=request.user`).

---

## Features

| Module | Capabilities |
| --- | --- |
| **Auth (`accounts`)** | JWT access (15 min) & refresh (7 days) with rotation + blacklisting, registration (optional shop creation), profile, logout ownership check, login rate limiting (`10/min`), and session auth for web UI. |
| **Inventory (`inventory`)** | Shop & Product models, search by name/SKU, unit & low-stock filtering, pagination (`PAGE_SIZE=20`), low-stock thresholds, atomic stock receipts with idempotency keys. |
| **Billing & Khata (`billing`)** | Customers, cash/credit/partial bills with atomic stock deduction, credit-limit checks, sequential invoice/receipt numbers (`INV-0001`, `PAY-0001`), **Paisa Mila** repayment workflow (preview before confirm, duplicate & overpayment prevention), immutable `KhataEntry` ledger, overdue tracking, printable HTML & JSON receipts, payment-intent HMAC webhook reconciliation, and dashboard summary. |
| **Reminders (`reminders`)** | Personalized Hindi/Hinglish reminder drafts, bulk overdue drafts, `wa.me` WhatsApp deep links (external provider ready via env vars), and email dispatch via Django's email backend. |
| **AI Assistant (`assistant`)** | Hindi/Hinglish/English command parser (price lookup, udhari balance, sales summary, overdue, low stock, bill draft, Paisa Mila draft, stock update draft, reminder draft), conversation history, **confirm/cancel** `PendingAction` safety cards, invoice text scanning, and optional `GEMINI_API_KEY` mode indicator. |
| **Web UI (`web`)** | Personalized Hindi greeting, summary cards, animated microphone (Web Speech API `hi-IN` with text fallback), suggestion chips, floating mic drawer across Billing / Inventory / Khata / More, and printable receipts. |

---

## Architecture Diagram

```mermaid
flowchart TB
    Browser["Web UI (Django Templates + Web Speech API)"]
    Mobile["Mobile / API Client (Bearer JWT)"]

    subgraph Django["Kirana AI Django Backend"]
        Auth["accounts (DRF + Simple JWT + Blacklist)"]
        Inv["inventory (Products + Stock Receipts)"]
        Bill["billing (Bills + Khata + Paisa Mila + Reconciliation)"]
        Rem["reminders (WhatsApp Drafts + Email)"]
        AI["assistant (Hinglish Parser + PendingAction Cards)"]
    end

    DB["SQLite (dev) / PostgreSQL (prod)"]
    Cache["LocMemCache (dev) / Redis (prod)"]
    Ext["Optional: Gemini API · WhatsApp API · SMTP · Payment Webhook"]

    Browser -->|Session + CSRF| Django
    Mobile -->|JWT Bearer| Django
    Auth --> DB
    Auth --> Cache
    Inv --> DB
    Bill --> DB
    Rem --> DB
    AI --> Inv
    AI --> Bill
    AI --> Rem
    Rem -.-> Ext
    AI -.-> Ext
    Ext -.->|HMAC Webhook| Bill
```

## Database ER Diagram

```mermaid
erDiagram
    User ||--o| Shop : owns
    Shop ||--o{ Product : stocks
    Shop ||--o{ StockReceipt : records
    StockReceipt ||--|{ StockReceiptItem : contains
    Product ||--o{ StockReceiptItem : restocks
    Shop ||--o{ Customer : serves
    Shop ||--o{ Bill : issues
    Customer ||--o{ Bill : billed_to
    Bill ||--|{ BillItem : contains
    Product ||--o{ BillItem : sold_as
    Shop ||--o{ Payment : receives
    Customer ||--o{ Payment : pays
    Customer ||--o{ KhataEntry : ledger
    Bill ||--o{ KhataEntry : debits
    Payment ||--o{ KhataEntry : credits
    Customer ||--o{ PaymentIntent : initiates
    Payment ||--o| PaymentIntent : reconciles
    Customer ||--o{ PaymentReminder : receives
    Shop ||--o{ ConversationMessage : logs
    Shop ||--o{ PendingAction : stages
```

---

## Local Setup

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/` to register a shopkeeper account and launch the AI Home screen.

### Running Tests

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

---

## REST API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/api/auth/register/` | Register shopkeeper (and optional `shop_name`) |
| `POST` | `/api/auth/login/` | Obtain JWT access (15m) & refresh (7d) tokens (throttled `10/min`) |
| `POST` | `/api/auth/refresh/` | Rotate & blacklist previous refresh token |
| `POST` | `/api/auth/logout/` | Blacklist authenticated user's refresh token |
| `GET` | `/api/auth/profile/` | Current user & shop profile |
| `GET/POST` | `/api/products/` | Paginated list (`?search=`, `?unit=`, `?low_stock=true`) / create |
| `GET/PATCH/DELETE` | `/api/products/<id>/` | Retrieve, update, or delete own shop's product |
| `GET/POST` | `/api/stock-receipts/` | List or atomically record stock receipts |
| `GET/POST` | `/api/customers/` | Paginated customer list (`?search=`, `?has_due=true`) / create |
| `GET` | `/api/customers/<id>/khata/` | Customer Khata transaction history |
| `GET` | `/api/customers/overdue/` | Overdue customers list |
| `GET/POST` | `/api/bills/` | List or create cash/credit/partial bills |
| `GET` | `/api/bills/<id>/receipt/` | Structured bill receipt JSON |
| `POST` | `/api/payments/preview/` | Preview Paisa Mila repayment before confirmation |
| `GET/POST` | `/api/payments/` | List or confirm repayments (idempotent, overpayment-safe) |
| `GET` | `/api/payments/<id>/receipt/` | Structured payment receipt JSON |
| `GET/POST` | `/api/payment-intents/` | Track external payment intents |
| `POST` | `/api/payments/webhook/` | HMAC-signed webhook (`X-Kirana-Signature`) reconciliation |
| `GET` | `/api/dashboard/summary/` | Sales, collections, udhari, overdue, and low-stock summary |
| `GET/POST` | `/api/reminders/` | List or draft payment reminders |
| `POST` | `/api/reminders/<id>/send/` | Dispatch email reminder or prepare WhatsApp `wa.me` link |
| `POST` | `/api/reminders/draft-overdue/` | Bulk draft reminders for overdue customers |
| `POST` | `/api/assistant/message/` | Process Hindi/Hinglish/English voice or text command |
| `GET` | `/api/assistant/history/` | Conversation history |
| `POST` | `/api/assistant/actions/<id>/confirm/` | Execute staged confirmation card |
| `POST` | `/api/assistant/actions/<id>/cancel/` | Cancel staged confirmation card |
| `POST` | `/api/assistant/invoice-scan/` | Parse extracted invoice text into a stock-receipt confirmation card |

---

## PostgreSQL, Redis & AWS Deployment

1. Copy `.env.example` to `.env` and fill in production secrets (`DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `PAYMENT_WEBHOOK_SECRET`, optional SMTP / `GEMINI_API_KEY` / `WHATSAPP_API_URL`).
2. Start with Docker Compose:
   ```bash
   docker compose up --build
   ```
3. For AWS (EC2 / Elastic Beanstalk / ECS), terminate HTTPS at an ALB or reverse proxy, keep `DJANGO_DEBUG=False`, configure RDS PostgreSQL + ElastiCache Redis via env vars, and restrict security groups to required ports only.

### Optional integrations — what to do if you want to use them

Everything works locally out of the box (SQLite, `LocMemCache`, offline Hindi/Hinglish assistant parser, `wa.me` links, console email, and HMAC-verified local webhooks) with **no paid APIs or cloud accounts required**.

If you want to enable any optional external service, follow the steps below:

1. **Gemini Live / Image OCR (`GEMINI_API_KEY`)**
   - Create an API key in Google AI Studio and set `GEMINI_API_KEY` in `.env`.
   - Note: This repo exposes the mode flag (`gemini_configured` vs `local_parser`) and text-based `/api/assistant/invoice-scan/` parsing. For live audio streaming or photo OCR, add a Gemini SDK client worker (e.g. `google-genai`) calling Gemini from the backend and feeding the structured output into `draft_invoice_scan()` / `process_message()`.

2. **WhatsApp Business API (`WHATSAPP_API_URL`, `WHATSAPP_API_TOKEN`)**
   - Register with Meta WhatsApp Cloud API or Twilio WhatsApp and set `WHATSAPP_API_URL` and `WHATSAPP_API_TOKEN` in `.env`.
   - Without them, reminders remain in `draft` status and generate a ready-to-open `wa.me` deep link for manual sending.
   - To automate delivery, wire an HTTP client (or Celery/background worker) inside `reminders/services.py:dispatch_reminder()` and update `status` to `sent` only on a confirmed provider response.

3. **Production Email / SMTP (`EMAIL_*`)**
   - Set `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` along with `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS=True`, and `DEFAULT_FROM_EMAIL` in `.env`.
   - Add customer email addresses before calling `POST /api/reminders/<id>/send/` with `channel: "email"`.

4. **Payment Gateway Checkout & Reconciliation (`PAYMENT_WEBHOOK_SECRET`)**
   - Generate a random signing secret and set `PAYMENT_WEBHOOK_SECRET` in `.env`.
   - Configure your gateway (e.g. Razorpay/Stripe) or integration layer to sign webhook bodies with HMAC-SHA256 in the `X-Kirana-Signature` header and POST `external_order_id`, `external_payment_id`, and `status` (`captured` or `failed`) to `POST /api/payments/webhook/`.
   - For online checkout links, add a server-side order creation call using your gateway SDK when creating a `PaymentIntent`.

5. **PostgreSQL & Redis**
   - Install production dependencies (`pip install -r requirements-prod.txt`) or run `docker compose up --build`.
   - Set `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, and `REDIS_URL` in `.env`.
   - Run `python manage.py migrate` against PostgreSQL before starting Gunicorn.

6. **AWS / Production Deployment**
   - Set `DJANGO_DEBUG=False`, strong random `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY`, exact `DJANGO_ALLOWED_HOSTS`, and HTTPS `DJANGO_CSRF_TRUSTED_ORIGINS`.
   - Terminate TLS/HTTPS at an ALB or reverse proxy (Nginx/Caddy) and keep `DJANGO_SECURE_SSL_REDIRECT=True`.
   - Use managed RDS PostgreSQL and ElastiCache Redis (optional), attach least-privilege IAM roles, restrict security groups, and never commit `.env` or `db.sqlite3`.
