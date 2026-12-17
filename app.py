"""
CodeAlpha E-commerce Store — Python Backend
Framework: Flask + SQLite (Python)
Frontend: HTML/CSS/JavaScript in public/ (served by Flask, fully connected)
Developed by Haris Khan
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from functools import wraps

from flask import Flask, g, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DB_PATH = os.environ.get("DATABASE_PATH", "/tmp/velora-data.db" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "data.db"))
# Secret from environment; dev fallback only for local learning. Set SECRET_KEY in production.
SECRET = os.environ.get("SECRET_KEY", "codealpha-dev-secret-change-in-production")
PORT = int(os.environ.get("PORT", "3000"))

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB request limit


# ---------------- Security headers ----------------
@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'"
    )
    return resp


# ---------------- Database ----------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA journal_mode = WAL")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256, 260k iterations, random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260_000)
    return f"pbkdf2_sha256$260000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_hex, digest_hex = stored.split("$")
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except Exception:
        return False


SEED_PRODUCTS = [
    ("Aurora Wireless Headphones", "Noise-cancelling over-ear headphones with 40-hour battery, plush ear cushions and crystal-clear calls.", 12999, "Audio", 24, 4.8, 28, "headphones"),
    ("Pulse Smart Watch Series 5", "AMOLED display, heart-rate and sleep tracking, 100+ sport modes and 7-day battery life.", 8999, "Wearables", 38, 4.7, 16, "watch"),
    ("Nebula Mechanical Keyboard", "Hot-swappable switches, RGB backlight, aluminium frame and satisfying tactile typing.", 7499, "Accessories", 41, 4.9, 38, "keyboard"),
    ("Voyager Laptop Backpack", "Water-resistant 25L backpack with padded 15.6-inch laptop sleeve and anti-theft pocket.", 4299, "Bags", 57, 4.6, 96, "backpack"),
    ("Lumen Desk Lamp Pro", "Dimmable warm-to-cool light, USB-C charging port and auto-dimming ambient sensor.", 3299, "Home", 63, 4.5, 42, "lamp"),
    ("EchoPods True Wireless Earbuds", "Bluetooth 5.3, ENC clear calls, IPX5 splash proof and 30-hour total playtime.", 5499, "Audio", 72, 4.7, 200, "earbuds"),
    ("Titan Gaming Mouse", "26K DPI optical sensor, 58g ultralight shell and 90-hour wireless battery.", 4999, "Gaming", 35, 4.8, 10, "mouse"),
    ("Hydra Steel Bottle 1L", "Vacuum-insulated stainless steel keeps drinks cold 24h or hot 12h. Leak-proof lid.", 1899, "Home", 120, 4.6, 210, "bottle"),
    ("Orbit Bluetooth Speaker", "Room-filling 360 sound, deep bass radiator and 18-hour playtime for any room.", 6799, "Audio", 29, 4.7, 24, "speaker"),
    ("Vertex 4K Action Camera", "4K60 video, hyper-stabilisation, waterproof to 10m and dual screens for vlogging.", 15999, "Cameras", 17, 4.8, 36, "camera"),
    ("Comfort Ergo Chair", "Breathable mesh back, adjustable lumbar support and 4D armrests for long work days.", 18999, "Furniture", 12, 4.9, 104, "chair"),
    ("Swift USB-C Hub 7-in-1", "HDMI 4K, 100W power delivery, SD card reader and 3 USB ports in one slim hub.", 3999, "Accessories", 84, 4.6, 28, "hub"),
]


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          name TEXT NOT NULL,
          email TEXT UNIQUE NOT NULL,
          password_hash TEXT NOT NULL,
          role TEXT NOT NULL DEFAULT 'customer',
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS products (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          name TEXT NOT NULL,
          description TEXT NOT NULL,
          price REAL NOT NULL CHECK(price >= 0),
          category TEXT NOT NULL,
          stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
          rating REAL NOT NULL DEFAULT 4.5,
          hue INTEGER NOT NULL DEFAULT 24,
          icon TEXT NOT NULL DEFAULT 'box',
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS orders (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id INTEGER NOT NULL REFERENCES users(id),
          total REAL NOT NULL,
          status TEXT NOT NULL DEFAULT 'Placed',
          customer_name TEXT NOT NULL,
          address TEXT NOT NULL,
          city TEXT NOT NULL,
          phone TEXT NOT NULL,
          payment_method TEXT NOT NULL DEFAULT 'Cash on Delivery',
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS order_items (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
          product_id INTEGER NOT NULL REFERENCES products(id),
          product_name TEXT NOT NULL,
          price REAL NOT NULL,
          quantity INTEGER NOT NULL CHECK(quantity > 0)
        );
        """
    )
    count = db.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"]
    if count == 0:
        db.executemany(
            "INSERT INTO products (name, description, price, category, stock, rating, hue, icon) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            SEED_PRODUCTS,
        )
    if not db.execute("SELECT id FROM users WHERE email = ?", ("demo@velora.pk",)).fetchone():
        db.execute(
            "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            ("Demo Customer", "demo@velora.pk", hash_password("demo1234"), "customer"),
        )
    db.commit()
    db.close()


# ---------------- Auth token (signed, expiring) ----------------
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_token(user) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = {
        "id": user["id"], "name": user["name"], "email": user["email"],
        "role": user["role"], "exp": int(time.time()) + 7 * 24 * 3600,
    }
    body = _b64(json.dumps(payload).encode())
    sig = hmac.new(SECRET.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{_b64(sig)}"


def auth_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else None
        if not token:
            return jsonify(error="Please log in first."), 401
        try:
            head, body, sig = token.split(".")
            expected = _b64(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, expected):
                return jsonify(error="Invalid session. Please log in again."), 401
            padded = body + "=" * (-len(body) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded))
            if payload.get("exp", 0) < int(time.time()):
                return jsonify(error="Session expired. Please log in again."), 401
        except Exception:
            return jsonify(error="Invalid session."), 401
        g.user = payload
        return fn(*args, **kwargs)
    return wrapper


def public_user(u):
    return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"]}


def clean_text(value, max_len=200):
    return str(value or "").strip()[:max_len]


# ---------------- Frontend ----------------
@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/<path:filename>")
def static_files(filename):
    if filename.startswith("api/"):
        return jsonify(error="Not found."), 404
    return send_from_directory(PUBLIC_DIR, filename)


# ---------------- Auth API ----------------
@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    name = clean_text(data.get("name"), 80)
    email = clean_text(data.get("email"), 120).lower()
    password = str(data.get("password") or "")
    if not name or not email or not password:
        return jsonify(error="Name, email and password are required."), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(error="Please enter a valid email."), 400
    if len(password) < 6:
        return jsonify(error="Password must be at least 6 characters."), 400
    db = get_db()
    if db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
        return jsonify(error="An account with this email already exists."), 409
    cur = db.execute(
        "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
        (name, email, hash_password(password)),
    )
    db.commit()
    user = db.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(token=sign_token(user), user=public_user(user)), 201


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = clean_text(data.get("email"), 120).lower()
    password = str(data.get("password") or "")
    if not email or not password:
        return jsonify(error="Email and password are required."), 400
    user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    # Same error for unknown email / wrong password (no account enumeration)
    if not user or not verify_password(password, user["password_hash"]):
        return jsonify(error="Invalid email or password."), 401
    return jsonify(token=sign_token(user), user=public_user(user))


@app.get("/api/auth/me")
@auth_required
def me():
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
    if not user:
        return jsonify(error="User not found."), 404
    return jsonify(user=public_user(user))


# ---------------- Products API ----------------
@app.get("/api/products")
def products():
    search = clean_text(request.args.get("search", ""), 80)
    category = clean_text(request.args.get("category", "All"), 40)
    sort = request.args.get("sort", "featured")
    orders = {
        "price-low": "price ASC", "price-high": "price DESC",
        "rating": "rating DESC", "name": "name ASC",
    }
    sql = "SELECT * FROM products WHERE name LIKE ? ESCAPE '\\'"
    # Escape LIKE wildcards so % / _ in search cannot widen results
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    params = [f"%{escaped}%"]
    if category != "All":
        sql += " AND category = ?"
        params.append(category)
    sql += f" ORDER BY {orders.get(sort, 'rating DESC, id ASC')}"  # sort from allow-list only
    db = get_db()
    rows = [dict(r) for r in db.execute(sql, params).fetchall()]
    categories = [r["category"] for r in db.execute(
        "SELECT DISTINCT category FROM products ORDER BY category").fetchall()]
    return jsonify(products=rows, categories=categories)


@app.get("/api/products/<int:product_id>")
def product_detail(product_id):
    db = get_db()
    product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if not product:
        return jsonify(error="Product not found."), 404
    related = [dict(r) for r in db.execute(
        "SELECT * FROM products WHERE category = ? AND id != ? LIMIT 4",
        (product["category"], product_id)).fetchall()]
    return jsonify(product=dict(product), related=related)


# ---------------- Orders API ----------------
def get_order(db, order_id, user_id):
    order = db.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)
    ).fetchone()
    if not order:
        return None
    result = dict(order)
    result["items"] = [dict(r) for r in db.execute(
        "SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()]
    return result


@app.post("/api/orders")
@auth_required
def create_order():
    data = request.get_json(silent=True) or {}
    items = data.get("items")
    customer_name = clean_text(data.get("customer_name"), 80)
    address = clean_text(data.get("address"), 300)
    city = clean_text(data.get("city"), 80)
    phone = clean_text(data.get("phone"), 30)
    payment_method = clean_text(data.get("payment_method") or "Cash on Delivery", 40)
    if not isinstance(items, list) or not items:
        return jsonify(error="Your cart is empty."), 400
    if len(items) > 50:
        return jsonify(error="Too many items in cart."), 400
    if not customer_name or not address or not city or not phone:
        return jsonify(error="Please fill name, address, city and phone."), 400

    if not re.fullmatch(r"[0-9+\- ]{7,20}", phone):
        return jsonify(error="Please enter a valid phone number."), 400
    # Aggregate duplicate product lines so stock checks cannot be bypassed
    merged = {}
    for item in items:
        if isinstance(item, dict):
            try:
                merged[int(item.get("product_id"))] = merged.get(int(item.get("product_id")), 0) + int(item.get("quantity"))
            except (TypeError, ValueError):
                pass
    items = [{"product_id": k, "quantity": v} for k, v in merged.items()] or items
    db = get_db()
    lines, subtotal = [], 0.0
    for item in items:
        if not isinstance(item, dict):
            return jsonify(error="Invalid item in cart."), 400
        try:
            product_id = int(item.get("product_id"))
            qty = int(item.get("quantity"))
        except (TypeError, ValueError):
            return jsonify(error="Invalid item in cart."), 400
        if qty < 1 or qty > 100:
            return jsonify(error="Invalid quantity."), 400
        product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not product:
            return jsonify(error="Invalid item in cart."), 400
        if product["stock"] < qty:
            return jsonify(error=f"Only {product['stock']} left in stock for {product['name']}."), 400
        # Price ALWAYS from database — client-sent price is never trusted
        lines.append((product, qty))
        subtotal += product["price"] * qty

    delivery = 0 if subtotal >= 5000 else 250
    total = subtotal + delivery
    try:
        db.execute("BEGIN")
        cur = db.execute(
            """INSERT INTO orders (user_id, total, customer_name, address, city, phone, payment_method)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (g.user["id"], total, customer_name, address, city, phone, payment_method),
        )
        order_id = cur.lastrowid
        for product, qty in lines:
            db.execute(
                "INSERT INTO order_items (order_id, product_id, product_name, price, quantity) VALUES (?, ?, ?, ?, ?)",
                (order_id, product["id"], product["name"], product["price"], qty),
            )
            db.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (qty, product["id"]))
        db.commit()
    except Exception:
        db.rollback()
        return jsonify(error="Could not place order. Please try again."), 500
    return jsonify(order=get_order(db, order_id, g.user["id"]),
                   subtotal=subtotal, delivery=delivery, total=total), 201


@app.get("/api/orders")
@auth_required
def my_orders():
    db = get_db()
    orders = []
    for row in db.execute(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (g.user["id"],)
    ).fetchall():
        orders.append(get_order(db, row["id"], g.user["id"]))
    return jsonify(orders=orders)


@app.get("/api/orders/<int:order_id>")
@auth_required
def one_order(order_id):
    order = get_order(get_db(), order_id, g.user["id"])  # only own orders
    if not order:
        return jsonify(error="Order not found."), 404
    return jsonify(order=order)


@app.get("/api/health")
def health():
    return jsonify(ok=True, app="VELORA E-commerce Store (Python/Flask)")


@app.errorhandler(404)
def not_found(_e):
    return jsonify(error="Not found."), 404


@app.errorhandler(500)
def server_error(_e):
    return jsonify(error="Server error. Please try again."), 500


init_db()

if __name__ == "__main__":
    print(f"VELORA (Python/Flask) running at http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT)
