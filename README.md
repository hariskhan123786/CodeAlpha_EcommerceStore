# VELORA — Curated Living & Tech

## 🌐 Live Website: https://velora-store-beta.vercel.app

**[Open the live VELORA store →](https://velora-store-beta.vercel.app)**

Professional full-stack e-commerce store for the CodeAlpha Full Stack Development internship (Task 1), built with a **Python backend**. Premium de-slop design: Fraunces + Manrope fonts, charcoal/brass palette, 3D scroll showcase (products swing in from the sides to centre stage), glass header and editorial footer.

**Developed by Haris Khan**

## Tech Stack

- **Backend:** Python + Flask
- **Database:** Postgres/Supabase when `DATABASE_URL` env is set (permanent, tables `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`, auto-seeded if empty); otherwise local SQLite (`data.db`, auto-created with seed data on first run)
- **Frontend:** HTML, CSS, JavaScript (in `public/`, served by Flask — fully connected)
- **Auth:** PBKDF2 password hashing + signed expiring token (custom auth on the Supabase Postgres database — not Supabase Auth)

## Features

- Curated catalogue with search (name + category + description), category tiles/filters for every real category, price-range filter and sorting (price, verified rating, newest)
- **Honest payments:** Cash on Delivery by default. JazzCash/Easypaisa manual payment (number + transaction ID, admin verifies) appears at checkout **only** when the owner configures `JAZZCASH_NUMBER` / `EASYPAISA_NUMBER`. No card option is shown without a real gateway
- **Guest checkout** (name/phone/address, email optional) plus saved address for logged-in customers; order rate limiting + idempotency keys stop duplicate/fake COD orders draining stock
- **Verified-purchase reviews only:** a review needs a delivered order containing the product; product rating is the real average with review count, otherwise a "New" badge (no hardcoded ratings)
- Shareable product URLs (`/product/<id>`) with Open Graph tags + Product schema, `sitemap.xml`, `robots.txt`, WhatsApp share / copy-link
- Product detail with gallery images, specifications, delivery estimate and returns note
- Order tracking timeline (Placed → Shipped → Delivered, dates in PKT), customer self-cancel before shipping (stock is restored), guest tracking by order number + phone, enforced status transitions
- Coupons (admin-created percent/fixed, minimum order, expiry, max uses — always validated server-side), wishlist (account + guest), low-stock badges and admin low-stock alerts
- Order emails via Resend: customer confirmation, shipped/delivered/cancelled updates, and a new-order alert to the admin (fails gracefully when email is not configured)
- Returns / Privacy / Terms pages; WhatsApp button appears only when `WHATSAPP_NUMBER` is configured
- Mobile bottom navigation (Home, Shop, Cart, Orders, Account)
- Owner admin dashboard at `/admin`: stats + low-stock alerts, all orders (incl. guest), status changes with valid transitions, **add/edit/delete products** (image URL + gallery + specs), coupon management, users list — normal users get 403
- User registration / login, forgot password (single-use hashed reset tokens, 30-minute expiry)
- Delivery: FREE on Rs 5,000+ (after discount), otherwise Rs 250
- Automated test suite (`tests/`, stdlib unittest) + GitHub Actions CI

## Architecture

```
Browser (public/: index.html + app.js + styles.css, admin.html)
   |  JSON API (/api/*), signed Bearer token for accounts
Flask app (app.py, single file)
   |-- Postgres/Supabase when DATABASE_URL is set (production, tables velora_*)
   |-- SQLite fallback locally (same schema, auto-seeded)
   |-- Resend API for transactional email (optional, env-configured)
```

Migrations are additive and idempotent (`CREATE TABLE IF NOT EXISTS`,
`ADD COLUMN IF NOT EXISTS`), so the live database upgrades safely on deploy.
Money is rounded with `Decimal`; prices, stock, coupons and totals are always
computed on the server. Order lists use a single items query (no N+1), and
static assets are served with cache headers.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

31 tests cover catalogue/search/filters, SEO endpoints, auth + forged tokens +
rate limiting, guest checkout + tracking, server-side pricing, idempotency,
cancel/stock restore, status transitions, coupons, verified-review gating,
wishlist, admin product CRUD and graceful email failure.

## How to Run

Open the project folder:

```bash
cd CodeAlpha_EcommerceStore_Python
```

Create a virtual environment:

```bash
python3 -m venv venv
```

Activate the virtual environment (macOS/Linux):

```bash
source venv/bin/activate
```

On Windows:

```bash
venv\Scripts\activate
```

Install the dependencies:

```bash
pip install -r requirements.txt
```

Start the server:

```bash
python app.py
```

Then open in your browser: `http://localhost:3000`

## Account

Open the website, create an account from **Register**, then sign in to use checkout and My Orders.

## Database

Tables (both Postgres and SQLite): `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`, `velora_password_resets`, `velora_reviews`, `velora_coupons`, `velora_wishlist`.
`data.db` is created automatically on first run, seeded with 12 products.

## API Routes

| Method | Route | Description |
|---|---|---|
| GET | `/api/health` | Health check |
| POST | `/api/auth/register` | Register |
| POST | `/api/auth/login` | Login |
| POST | `/api/auth/forgot-password` | Request password reset link (generic response) |
| POST | `/api/auth/reset-password` | Set a new password with the reset token |
| GET | `/reset-password?token=...` | Reset password page |
| GET | `/api/auth/me` | Current user (auth) |
| GET | `/api/products?search=&category=&sort=` | Products list |
| GET | `/api/products/<id>` | Product detail + related |
| POST | `/api/orders` | Place order (auth) |
| GET | `/api/orders` | My orders (auth) |
| GET | `/api/orders/<id>` | One own order (auth) |
| GET | `/api/admin/stats` | Admin stats (admin only) |
| GET | `/api/admin/orders` | All orders (admin only) |
| PATCH | `/api/admin/orders/<id>/status` | Change order status (admin only) |
| GET/PATCH | `/api/admin/products[/<id>]` | Products list / price-stock edit (admin only) |
| GET | `/api/admin/users` | Users list (admin only) |
| GET | `/api/config` | Public store config (available payment methods, WhatsApp if configured) |
| GET | `/product/<id>` | Shareable product page (OG tags + Product schema) |
| GET | `/sitemap.xml`, `/robots.txt` | SEO |
| POST | `/api/orders` | Place order (guest or logged-in, coupon + idempotency key supported) |
| POST | `/api/orders/<id>/cancel` | Cancel own unshipped order (stock restored) |
| GET | `/api/orders/track?id=&phone=` | Guest order tracking |
| POST | `/api/coupons/validate` | Validate a coupon server-side |
| POST | `/api/products/<id>/reviews` | Verified-purchase review (auth, delivered order required) |
| GET/POST | `/api/wishlist[/<id>]` | Wishlist list / toggle (auth) |
| GET/PUT | `/api/me/address` | Saved address (auth) |
| POST/DELETE | `/api/admin/products[/<id>]` | Add / remove product (admin only) |
| GET/POST/DELETE | `/api/admin/coupons[/<id>]` | Coupon management (admin only) |

## Security

- Passwords are hashed with PBKDF2-HMAC-SHA256 (600,000 iterations, random salt); minimum 8 characters
- Signed token with 7-day expiry, timing-safe signature check; every request re-checks the user/role in the database, and a password reset invalidates all earlier tokens
- `SECRET_KEY` **must** be set in production (Vercel → Settings → Environment Variables). There is no hardcoded fallback secret — without it a random per-process secret is used and sessions do not survive restarts
- No seeded/demo accounts and no hardcoded admin password. For a fresh database, set `ADMIN_EMAIL` + `ADMIN_PASSWORD` env vars once to bootstrap the first admin; existing admins are never reset on startup. Self-registration always creates a customer
- Rate limiting on login (failed attempts), register, forgot-password and reset-password (in-memory per instance)
- All SQL queries are parameterized (SQL-injection safe), with an allow-list for sorting and payment methods
- Order prices and stock are always calculated from the server database; client-sent prices are never trusted, and stock is decremented atomically
- Users can only view their own orders; admin routes require the database `admin` role
- User and product text is HTML-escaped in the frontend (XSS safe)
- Security headers: CSP, HSTS (HTTPS), X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy; API responses are `Cache-Control: no-store`
- Reset tokens are random, stored only as SHA-256 hashes, expire in 30 minutes, are single-use, requesting a new link invalidates older ones, and the link origin comes from `APP_BASE_URL` (never the request Host header in production). The local `dev_reset_link` is only returned with explicit `ALLOW_DEV_RESET_LINK=1` outside Vercel
- Known limitation: the auth token is kept in `localStorage` and CSP keeps `script-src 'unsafe-inline'` for the inline `onclick` handlers. Moving to an httpOnly cookie + CSRF token and `addEventListener` handlers is the recommended next hardening step

## Optional Owner Configuration (env vars)

All optional; features stay hidden until configured with real values:

- `WHATSAPP_NUMBER` — shows a WhatsApp chat button (international format, digits)
- `JAZZCASH_NUMBER` / `EASYPAISA_NUMBER` — enables that manual payment method at checkout
- `ADMIN_ALERT_EMAIL` — new-order alert recipient (defaults to `ADMIN_EMAIL`)

## Email Setup (password reset + order emails)

Reset emails are sent through [Resend](https://resend.com). To enable real email delivery, set these environment variables (locally or in Vercel → Project → Settings → Environment Variables) and redeploy:

- `RESEND_API_KEY` — API key from your Resend account
- `EMAIL_FROM` — verified sender, e.g. `VELORA <noreply@yourdomain.com>` (the domain must be verified in Resend; for testing, Resend's `onboarding@resend.dev` sender only delivers to your own account email)
- `APP_BASE_URL` (optional, recommended) — e.g. `https://velora-store-beta.vercel.app`, pins the reset-link origin

Without `RESEND_API_KEY` + `EMAIL_FROM` no email is sent. In local development only (never on Vercel, and only with `ALLOW_DEV_RESET_LINK=1`), the forgot-password response then includes a `dev_reset_link` so the flow can still be tested end to end. `GET /api/health` returns only `{"ok": true}` (no config details are exposed).

## Limitations

- There is no card payment gateway, so no card option is offered. Cash on Delivery is the default; JazzCash/Easypaisa manual payment can be enabled by the owner via env vars and is verified by the admin before dispatch
- Order/reset emails need a verified Resend domain (`RESEND_API_KEY` + `EMAIL_FROM`); with Resend's test sender they only reach the account owner's email
- Product visuals use muted tonal panels and line icons so the store also works perfectly offline (fonts load from Google Fonts, with serif/sans fallbacks offline)
