# VELORA — Curated Living & Tech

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

## How to Run (commands alag alag)

Pehle project folder mein jao:

```bash
cd CodeAlpha_EcommerceStore_Python
```

Virtual environment banao:

```bash
python3 -m venv venv
```

Venv activate karo (Mac/Linux):

```bash
source venv/bin/activate
```

Windows par activate:

```bash
venv\Scripts\activate
```

Flask install karo:

```bash
pip install -r requirements.txt
```

Server chalao:

```bash
python app.py
```

Phir browser mein kholo: `http://localhost:3000`

## Account

Website khol kar **Register** se apna account banao, phir login karke checkout aur My Orders use karo.

## Database

Tables (Postgres + SQLite dono): `velora_users`, `velora_products`, `velora_orders`, `velora_order_items`.
`data.db` pehli run par auto ban jati hai, 12 products ke sath.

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

- Passwords PBKDF2-HMAC-SHA256 (260,000 iterations, random salt) se hash hote hain
- Signed token with 7-day expiry, timing-safe signature check
- Saari SQL queries parameterized hain (SQL injection safe), sort allow-list se
- Order price/stock hamesha server database se calculate hota hai, client price trust nahi hoti
- User sirf apne orders dekh sakta hai
- Frontend mein user/product text HTML-escape hota hai (XSS safe)
- Security headers: CSP, X-Frame-Options, nosniff, Referrer-Policy
- Production mein `SECRET_KEY` environment variable set karein

## Limitations

- Payment gateway real charge nahi karta; payment method (COD/Card/Bank) order par record hota hai
- Product visuals muted tonal panels + line icons hain taake offline bhi perfect chalein (fonts Google Fonts se load hote hain, offline par serif/sans fallback)
