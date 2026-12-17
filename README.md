# VELORA — Curated Living & Tech

## 🌐 Live Website: https://velora-store-beta.vercel.app

**[Open the live VELORA store →](https://velora-store-beta.vercel.app)**

Professional full-stack e-commerce store for the CodeAlpha Full Stack Development internship (Task 1), built with a **Python backend**. Premium de-slop design: Fraunces + Manrope fonts, charcoal/brass palette, 3D scroll showcase (products swing in from the sides to centre stage), glass header and editorial footer.

**Developed by Haris Khan**

## Tech Stack

- **Backend:** Python + Flask
- **Database:** Postgres/Supabase when `DATABASE_URL` env is set (permanent, tables `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`, auto-seeded if empty); otherwise local SQLite (`data.db`, auto-created with seed data on first run)
- **Frontend:** HTML, CSS, JavaScript (in `public/`, served by Flask — fully connected)
- **Auth:** PBKDF2 password hashing + signed expiring token

## Features

- 12 seeded products with search, category filters and sorting
- Product details page with quantity picker, stock, rating and related products
- Shopping cart drawer (quantity +/-, remove, saved in browser)
- User registration / login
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

Tables (both Postgres and SQLite): `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`.
`data.db` is created automatically on first run, seeded with 12 products.

## API Routes

| Method | Route | Description |
|---|---|---|
| GET | `/api/health` | Health check |
| POST | `/api/auth/register` | Register |
| POST | `/api/auth/login` | Login |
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

- Passwords are hashed with PBKDF2-HMAC-SHA256 (260,000 iterations, random salt)
- Signed token with 7-day expiry, timing-safe signature check
- All SQL queries are parameterized (SQL-injection safe), with an allow-list for sorting
- Order prices and stock are always calculated from the server database; client-sent prices are never trusted
- Users can only view their own orders
- User and product text is HTML-escaped in the frontend (XSS safe)
- Security headers: CSP, X-Frame-Options, nosniff, Referrer-Policy
- Set the `SECRET_KEY` environment variable in production

## Limitations

- The payment gateway does not process real charges; the payment method (COD/Card/Bank) is recorded with the order
- Product visuals use muted tonal panels and line icons so the store also works perfectly offline (fonts load from Google Fonts, with serif/sans fallbacks offline)
