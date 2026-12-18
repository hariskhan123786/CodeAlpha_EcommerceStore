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

- 12 seeded products with search, category filters and sorting
- Product details page with quantity picker, stock, rating and related products
- Shopping cart drawer (quantity +/-, remove, saved in browser)
- User registration / login
- Forgot password: "Forgot password?" on the login screen emails a single-use reset link (token stored only as a SHA-256 hash, 30-minute expiry) to `/reset-password`; the response is generic so it never reveals whether an email is registered
- Checkout with order processing (stock check + stock reduction, server-side price calculation)
- My Orders history
- Owner admin dashboard at `/admin` (admin login): stats, all orders with items/address, order status change (Placed/Shipped/Delivered/Cancelled), product price/stock edit, users list — normal users get 403
- Delivery: FREE on Rs 5,000+, otherwise Rs 250
- Mobile responsive premium UI with 3D scroll animations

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

Tables (both Postgres and SQLite): `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`, `velora_password_resets`.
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

## Password Reset Email Setup

Reset emails are sent through [Resend](https://resend.com). To enable real email delivery, set these environment variables (locally or in Vercel → Project → Settings → Environment Variables) and redeploy:

- `RESEND_API_KEY` — API key from your Resend account
- `EMAIL_FROM` — verified sender, e.g. `VELORA <noreply@yourdomain.com>` (the domain must be verified in Resend; for testing, Resend's `onboarding@resend.dev` sender only delivers to your own account email)
- `APP_BASE_URL` (optional, recommended) — e.g. `https://velora-store-beta.vercel.app`, pins the reset-link origin

Without `RESEND_API_KEY` + `EMAIL_FROM` no email is sent. In local development only (never on Vercel, and only with `ALLOW_DEV_RESET_LINK=1`), the forgot-password response then includes a `dev_reset_link` so the flow can still be tested end to end. `GET /api/health` returns only `{"ok": true}` (no config details are exposed).

## Limitations

- The payment gateway does not process real charges; the payment method (COD/Card/Bank) is recorded with the order
- Product visuals use muted tonal panels and line icons so the store also works perfectly offline (fonts load from Google Fonts, with serif/sans fallbacks offline)
