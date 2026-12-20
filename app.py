"""
CodeAlpha E-commerce Store — Python Backend
Framework: Flask + Postgres/Supabase when DATABASE_URL is set, SQLite fallback locally
Frontend: HTML/CSS/JavaScript in public/ (served by Flask, fully connected)
Developed by Haris Khan
"""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps

from flask import Flask, Response, g, jsonify, request, send_from_directory

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DB_PATH = os.environ.get("DATABASE_PATH", "/tmp/velora-data.db" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "data.db"))
# Token-signing secret MUST come from the environment in production.
# There is deliberately NO known/hardcoded fallback: if SECRET_KEY is unset we
# generate a random per-process secret, so tokens can never be forged from
# public source code. (Without SECRET_KEY, sessions simply do not survive a
# restart / serverless cold start — set SECRET_KEY in Vercel env vars.)
SECRET = os.environ.get("SECRET_KEY", "").strip()
if not SECRET:
    SECRET = secrets.token_hex(32)
    print("WARNING: SECRET_KEY env var is not set; using a random per-process "
          "secret. Set SECRET_KEY in production so sessions stay valid.",
          file=sys.stderr)
# Optional first-admin bootstrap for a FRESH database only. If both are set
# and no user with ADMIN_EMAIL exists yet, that admin is created once. The
# password is never reset on startup and never hardcoded.
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
# Local-dev-only escape hatch for the forgot-password flow (never on Vercel).
ALLOW_DEV_RESET_LINK = os.environ.get("ALLOW_DEV_RESET_LINK", "") == "1"
PASSWORD_MIN_LEN = 8
PASSWORD_MAX_LEN = 128
PORT = int(os.environ.get("PORT", "3000"))
# Password-reset email (Resend). Both must be set for real email delivery:
#   RESEND_API_KEY  - API key from resend.com
#   EMAIL_FROM      - verified sender, e.g. "VELORA <noreply@yourdomain.com>"
# Optional APP_BASE_URL pins the reset-link origin (recommended in production
# so the link never depends on the request Host header).
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
EMAIL_FROM = os.environ.get("EMAIL_FROM", "").strip()
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
RESET_TOKEN_TTL = 30 * 60  # 30 minutes
IS_VERCEL = bool(os.environ.get("VERCEL"))
# Optional store contact / manual-payment config. These are only ever shown
# to customers when the owner actually configures them (no invented numbers).
WHATSAPP_NUMBER = re.sub(r"[^0-9]", "", os.environ.get("WHATSAPP_NUMBER", ""))
JAZZCASH_NUMBER = os.environ.get("JAZZCASH_NUMBER", "").strip()
EASYPAISA_NUMBER = os.environ.get("EASYPAISA_NUMBER", "").strip()
ADMIN_ALERT_EMAIL = os.environ.get("ADMIN_ALERT_EMAIL", "").strip().lower() or ADMIN_EMAIL
LOW_STOCK_THRESHOLD = 10

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB request limit


# ---------------- Security headers ----------------
@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    # NOTE: script-src keeps 'unsafe-inline' because the pages use inline
    # onclick handlers; all user/product text is HTML-escaped before it is
    # inserted. Removing it needs an addEventListener refactor (see README).
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    )
    if IS_VERCEL or request.is_secure or request.headers.get("X-Forwarded-Proto") == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif request.path.startswith("/assets/") or request.path.rsplit(".", 1)[-1].lower() in ("jpg", "jpeg", "png", "webp", "svg", "ico"):
        resp.headers["Cache-Control"] = "public, max-age=604800, stale-while-revalidate=86400"
    elif request.path.endswith((".css", ".js")):
        resp.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    return resp


# ---------------- Database ----------------
# DATABASE_URL set  -> Postgres (Supabase), tables velora_*
# DATABASE_URL empty -> local SQLite file (same velora_* table names)
# All SQL below is written once with "?" placeholders; the wrapper
# translates placeholders / LIKE / INSERT-id for Postgres.
class _Cursor:
    """Small cursor shim so route code works on both databases."""

    def __init__(self, cur, lastrowid=None):
        self._cur = cur
        self.lastrowid = lastrowid
        self.rowcount = getattr(cur, "rowcount", -1)

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class DB:
    def __init__(self):
        if USE_POSTGRES:
            import psycopg2
            import psycopg2.extras

            url = DATABASE_URL
            if url.startswith("postgres://"):
                url = "postgresql://" + url[len("postgres://"):]
            if "supabase.co" in url and "sslmode=" not in url:
                url += ("&" if "?" in url else "?") + "sslmode=require"
            self.conn = psycopg2.connect(url, connect_timeout=10)
            self._dict_cursor = psycopg2.extras.RealDictCursor
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA journal_mode = WAL")

    def execute(self, sql, params=()):
        if USE_POSTGRES:
            stripped = sql.strip()
            if stripped.upper() == "BEGIN":
                return _Cursor(self.conn.cursor())  # psycopg2 starts txn implicitly
            pg_sql = sql.replace("?", "%s").replace(" LIKE ", " ILIKE ")
            is_insert = stripped.upper().startswith("INSERT")
            if is_insert and "RETURNING" not in pg_sql.upper():
                pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
            cur = self.conn.cursor(cursor_factory=self._dict_cursor)
            cur.execute(pg_sql, params)
            lastrowid = None
            if is_insert:
                row = cur.fetchone()
                lastrowid = row["id"] if row else None
            return _Cursor(cur, lastrowid)
        cur = self.conn.execute(sql, params)
        return _Cursor(cur, cur.lastrowid)

    def executemany(self, sql, seq):
        if USE_POSTGRES:
            cur = self.conn.cursor()
            cur.executemany(sql.replace("?", "%s"), seq)
            return _Cursor(cur)
        cur = self.conn.executemany(sql, seq)
        return _Cursor(cur, cur.lastrowid)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def row_dict(row):
    """Row -> JSON-safe dict (Postgres may return Decimal/datetime)."""
    from datetime import date, datetime
    from decimal import Decimal

    out = {}
    for key, value in dict(row).items():
        if isinstance(value, Decimal):
            value = float(value)
        elif isinstance(value, (datetime, date)):
            value = value.isoformat()
        out[key] = value
    return out


def get_db():
    if "db" not in g:
        g.db = DB()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        try:
            db.rollback()  # no-op after commit; clears failed PG transactions
        except Exception:
            pass
        db.close()


PBKDF2_ITERATIONS = 600_000  # OWASP-recommended for PBKDF2-HMAC-SHA256


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256, 600k iterations, random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_hex, digest_hex = stored.split("$")
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except Exception:
        return False


# Verified against when the email does not exist, so login response time does
# not reveal whether an account is registered (timing enumeration).
_DUMMY_HASH = (
    f"pbkdf2_sha256${PBKDF2_ITERATIONS}$"
    "000102030405060708090a0b0c0d0e0f$"
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
)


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


def _add_column(db, table, column, pg_type, sqlite_type):
    if USE_POSTGRES:
        db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {pg_type}")
    else:
        cols = [r[1] for r in db.conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if column not in cols:
            db.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")


def _migrate(db):
    """Additive, idempotent migrations so the live DB upgrades on deploy."""
    num = "NUMERIC" if USE_POSTGRES else "REAL"
    big = "BIGINT" if USE_POSTGRES else "INTEGER"
    for col, typ, default in [
        ("image_url", "TEXT", "''"), ("images", "TEXT", "'[]'"),
        ("specs", "TEXT", "''"), ("compare_at_price", num, None),
        ("is_active", "INTEGER", "1"),
    ]:
        _add_column(db, "velora_products", col,
                    f"{typ} NOT NULL DEFAULT {default}" if default is not None else typ,
                    f"{typ} NOT NULL DEFAULT {default}" if default is not None else typ)
    for col, typ, default in [
        ("guest_email", "TEXT", "''"), ("coupon_code", "TEXT", "''"),
        ("discount", num, "0"), ("subtotal", num, "0"),
        ("delivery_fee", num, "0"), ("idempotency_key", "TEXT", None),
        ("status_history", "TEXT", "'[]'"), ("payment_reference", "TEXT", "''"),
    ]:
        _add_column(db, "velora_orders", col,
                    f"{typ} NOT NULL DEFAULT {default}" if default is not None else typ,
                    f"{typ} NOT NULL DEFAULT {default}" if default is not None else typ)
    for col in ("saved_phone", "saved_address", "saved_city"):
        _add_column(db, "velora_users", col, "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''")
    # Guest checkout: orders.user_id must be nullable.
    if USE_POSTGRES:
        db.execute("ALTER TABLE velora_orders ALTER COLUMN user_id DROP NOT NULL")
    else:
        info = db.conn.execute("PRAGMA table_info(velora_orders)").fetchall()
        if any(r[1] == "user_id" and r[3] for r in info):  # notnull flag set
            db.conn.executescript("""
            CREATE TABLE velora_orders_new (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER REFERENCES velora_users(id),
              total REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Placed',
              customer_name TEXT NOT NULL, address TEXT NOT NULL,
              city TEXT NOT NULL, phone TEXT NOT NULL,
              payment_method TEXT NOT NULL DEFAULT 'Cash on Delivery',
              created_at TEXT NOT NULL DEFAULT (datetime('now')),
              guest_email TEXT NOT NULL DEFAULT '', coupon_code TEXT NOT NULL DEFAULT '',
              discount REAL NOT NULL DEFAULT 0, subtotal REAL NOT NULL DEFAULT 0,
              delivery_fee REAL NOT NULL DEFAULT 0, idempotency_key TEXT,
              status_history TEXT NOT NULL DEFAULT '[]',
              payment_reference TEXT NOT NULL DEFAULT '');
            INSERT INTO velora_orders_new SELECT id,user_id,total,status,customer_name,
              address,city,phone,payment_method,created_at,guest_email,coupon_code,
              discount,subtotal,delivery_fee,idempotency_key,status_history,
              payment_reference FROM velora_orders;
            DROP TABLE velora_orders;
            ALTER TABLE velora_orders_new RENAME TO velora_orders;
            """)
    pk = "BIGSERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ref_u = "BIGINT" if USE_POSTGRES else "INTEGER"
    for stmt in (
        f"""CREATE TABLE IF NOT EXISTS velora_reviews (
          id {pk}, product_id {ref_u} NOT NULL REFERENCES velora_products(id),
          user_id {ref_u} NOT NULL REFERENCES velora_users(id),
          rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
          title TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
          created_at {'TIMESTAMPTZ NOT NULL DEFAULT now()' if USE_POSTGRES else "TEXT NOT NULL DEFAULT (datetime('now'))"},
          UNIQUE(user_id, product_id))""",
        f"""CREATE TABLE IF NOT EXISTS velora_coupons (
          id {pk}, code TEXT UNIQUE NOT NULL,
          kind TEXT NOT NULL DEFAULT 'percent', value {num} NOT NULL,
          min_order {num} NOT NULL DEFAULT 0, expires_at {big},
          max_uses INTEGER, used_count INTEGER NOT NULL DEFAULT 0,
          is_active INTEGER NOT NULL DEFAULT 1,
          created_at {'TIMESTAMPTZ NOT NULL DEFAULT now()' if USE_POSTGRES else "TEXT NOT NULL DEFAULT (datetime('now'))"})""",
        f"""CREATE TABLE IF NOT EXISTS velora_wishlist (
          id {pk}, user_id {ref_u} NOT NULL REFERENCES velora_users(id),
          product_id {ref_u} NOT NULL REFERENCES velora_products(id),
          created_at {'TIMESTAMPTZ NOT NULL DEFAULT now()' if USE_POSTGRES else "TEXT NOT NULL DEFAULT (datetime('now'))"},
          UNIQUE(user_id, product_id))""",
        "CREATE UNIQUE INDEX IF NOT EXISTS velora_orders_idem_idx "
        "ON velora_orders(idempotency_key) WHERE idempotency_key IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS velora_order_items_order_idx ON velora_order_items(order_id)",
        "CREATE INDEX IF NOT EXISTS velora_orders_user_idx ON velora_orders(user_id)",
        "CREATE INDEX IF NOT EXISTS velora_reviews_product_idx ON velora_reviews(product_id)",
    ):
        db.execute(stmt)


def money(value) -> float:
    """Round money to 2dp with Decimal (no float drift in totals)."""
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def init_db():
    db = DB()
    if USE_POSTGRES:
        for stmt in (
            """CREATE TABLE IF NOT EXISTS velora_users (
              id BIGSERIAL PRIMARY KEY,
              name TEXT NOT NULL,
              email TEXT UNIQUE NOT NULL,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL DEFAULT 'customer',
              created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""",
            """CREATE TABLE IF NOT EXISTS velora_products (
              id BIGSERIAL PRIMARY KEY,
              name TEXT NOT NULL,
              description TEXT NOT NULL,
              price NUMERIC NOT NULL CHECK(price >= 0),
              category TEXT NOT NULL,
              stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
              rating NUMERIC NOT NULL DEFAULT 4.5,
              hue INTEGER NOT NULL DEFAULT 24,
              icon TEXT NOT NULL DEFAULT 'box',
              created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""",
            """CREATE TABLE IF NOT EXISTS velora_orders (
              id BIGSERIAL PRIMARY KEY,
              user_id BIGINT NOT NULL REFERENCES velora_users(id),
              total NUMERIC NOT NULL,
              status TEXT NOT NULL DEFAULT 'Placed',
              customer_name TEXT NOT NULL,
              address TEXT NOT NULL,
              city TEXT NOT NULL,
              phone TEXT NOT NULL,
              payment_method TEXT NOT NULL DEFAULT 'Cash on Delivery',
              created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""",
            """CREATE TABLE IF NOT EXISTS velora_order_items (
              id BIGSERIAL PRIMARY KEY,
              order_id BIGINT NOT NULL REFERENCES velora_orders(id) ON DELETE CASCADE,
              product_id BIGINT NOT NULL REFERENCES velora_products(id),
              product_name TEXT NOT NULL,
              price NUMERIC NOT NULL,
              quantity INTEGER NOT NULL CHECK(quantity > 0)
            )""",
            # Only the SHA-256 hash of the reset token is stored (never the
            # token itself). expires_at / used_at are Unix epoch seconds.
            """CREATE TABLE IF NOT EXISTS velora_password_resets (
              id BIGSERIAL PRIMARY KEY,
              user_id BIGINT NOT NULL REFERENCES velora_users(id) ON DELETE CASCADE,
              token_hash TEXT UNIQUE NOT NULL,
              expires_at BIGINT NOT NULL,
              used_at BIGINT,
              created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""",
        ):
            db.execute(stmt)
    else:
        db.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS velora_users (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              email TEXT UNIQUE NOT NULL,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL DEFAULT 'customer',
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS velora_products (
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
            CREATE TABLE IF NOT EXISTS velora_orders (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES velora_users(id),
              total REAL NOT NULL,
              status TEXT NOT NULL DEFAULT 'Placed',
              customer_name TEXT NOT NULL,
              address TEXT NOT NULL,
              city TEXT NOT NULL,
              phone TEXT NOT NULL,
              payment_method TEXT NOT NULL DEFAULT 'Cash on Delivery',
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS velora_order_items (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              order_id INTEGER NOT NULL REFERENCES velora_orders(id) ON DELETE CASCADE,
              product_id INTEGER NOT NULL REFERENCES velora_products(id),
              product_name TEXT NOT NULL,
              price REAL NOT NULL,
              quantity INTEGER NOT NULL CHECK(quantity > 0)
            );
            CREATE TABLE IF NOT EXISTS velora_password_resets (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES velora_users(id) ON DELETE CASCADE,
              token_hash TEXT UNIQUE NOT NULL,
              expires_at INTEGER NOT NULL,
              used_at INTEGER,
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            """
        )
    # Migration: password_changed_at (epoch ms) lets a password reset
    # invalidate every token issued before it.
    if USE_POSTGRES:
        db.execute("ALTER TABLE velora_users ADD COLUMN IF NOT EXISTS "
                   "password_changed_at BIGINT NOT NULL DEFAULT 0")
    else:
        cols = [r[1] for r in db.conn.execute("PRAGMA table_info(velora_users)").fetchall()]
        if "password_changed_at" not in cols:
            db.conn.execute("ALTER TABLE velora_users ADD COLUMN "
                            "password_changed_at INTEGER NOT NULL DEFAULT 0")
    _migrate(db)
    count = db.execute("SELECT COUNT(*) AS c FROM velora_products").fetchone()["c"]
    if count == 0:
        db.executemany(
            "INSERT INTO velora_products (id, name, description, price, category, stock, rating, hue, icon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(i + 1, n, d, p, c, s, r, str(h), ic) for i, (n, d, p, c, s, r, h, ic) in enumerate(SEED_PRODUCTS)],
        )
    # No demo/seed accounts with known passwords. An old seeded demo account
    # (never had its password changed) gets a random password so the public
    # default credential stops working; the row/orders are kept.
    demo = db.execute("SELECT * FROM velora_users WHERE email = ?",
                      ("demo@velora.pk",)).fetchone()
    if demo and not demo["password_changed_at"]:
        db.execute("UPDATE velora_users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
                   (hash_password(secrets.token_urlsafe(32)), int(time.time() * 1000), demo["id"]))
    # First-admin bootstrap for a FRESH database only, from env vars. An
    # existing admin's password/role is never touched or reset on startup.
    if ADMIN_EMAIL and ADMIN_PASSWORD:
        if not db.execute("SELECT id FROM velora_users WHERE email = ?", (ADMIN_EMAIL,)).fetchone():
            db.execute(
                "INSERT INTO velora_users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                ("Store Admin", ADMIN_EMAIL, hash_password(ADMIN_PASSWORD), "admin"),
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
        "iat_ms": int(time.time() * 1000),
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
        # Verify against the DB on every request: deleted users lose access,
        # role changes apply immediately, and a password reset invalidates
        # every token issued before it.
        row = get_db().execute(
            "SELECT id, name, email, role, password_changed_at FROM velora_users WHERE id = ?",
            (payload.get("id"),),
        ).fetchone()
        if not row:
            return jsonify(error="Invalid session. Please log in again."), 401
        if int(payload.get("iat_ms") or 0) < int(row["password_changed_at"] or 0):
            return jsonify(error="Session expired. Please log in again."), 401
        g.user = {"id": row["id"], "name": row["name"],
                  "email": row["email"], "role": row["role"]}
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    """Only users whose DB role is 'admin' may pass; others get 403."""
    @wraps(fn)
    @auth_required
    def wrapper(*args, **kwargs):
        # g.user["role"] comes from the DB (see auth_required), never the token.
        if g.user["role"] != "admin":
            return jsonify(error="Admin access only."), 403
        return fn(*args, **kwargs)
    return wrapper


def optional_user():
    """Return the logged-in user dict or None (guest). A present-but-invalid
    token is treated as guest for public endpoints; order creation checks
    separately so a broken session never silently becomes a guest order."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header[7:]
    try:
        head, body, sig = token.split(".")
        expected = _b64(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload.get("exp", 0) < int(time.time()):
            return None
    except Exception:
        return None
    row = get_db().execute(
        "SELECT id, name, email, role, password_changed_at FROM velora_users WHERE id = ?",
        (payload.get("id"),)).fetchone()
    if not row or int(payload.get("iat_ms") or 0) < int(row["password_changed_at"] or 0):
        return None
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


def public_user(u):
    return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"]}


def clean_text(value, max_len=200):
    if not isinstance(value, str):
        return ""
    # Strip control characters (incl. CR/LF) so stored text cannot break
    # headers/logs or smuggle markup structure.
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return value.strip()[:max_len]


# ---------------- Rate limiting ----------------
# In-memory sliding window. On serverless each instance has its own counter,
# so this slows brute force / spam rather than being a hard global cap;
# a shared store (e.g. Upstash/Redis) is the upgrade path.
_rate_lock = threading.Lock()
_rate_hits = {}


def _client_ip():
    # Vercel sets X-Forwarded-For with the real client IP first.
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def rate_limited(key, limit, window_seconds):
    """True (and records nothing) if `key` already hit `limit` in window."""
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate_hits.get(key, []) if now - t < window_seconds]
        _rate_hits[key] = hits
        return len(hits) >= limit


def rate_record(key):
    with _rate_lock:
        _rate_hits.setdefault(key, []).append(time.time())
        if len(_rate_hits) > 10000:  # bound memory
            _rate_hits.clear()


def rate_clear(key):
    with _rate_lock:
        _rate_hits.pop(key, None)


def too_many_requests():
    resp = jsonify(error="Too many attempts. Please wait a few minutes and try again.")
    resp.status_code = 429
    resp.headers["Retry-After"] = "300"
    return resp


# ---------------- Frontend ----------------
def _index_html(extra_head=""):
    with open(os.path.join(PUBLIC_DIR, "index.html"), encoding="utf-8") as fh:
        html = fh.read()
    if extra_head:
        html = html.replace("</head>", extra_head + "</head>", 1)
    return Response(html, mimetype="text/html")


@app.get("/")
def index():
    og = ('<meta property="og:type" content="website">'
          '<meta property="og:title" content="VELORA - Curated Living &amp; Tech">'
          '<meta property="og:description" content="Considered audio, wearables, home and workspace pieces. Cash on Delivery across Pakistan.">'
          f'<meta property="og:url" content="{base_url()}/">'
          f'<meta property="og:image" content="{base_url()}/assets/hero.jpg">'
          '<meta name="twitter:card" content="summary_large_image">')
    return _index_html(og)


@app.get("/product/<int:product_id>")
def product_page(product_id):
    """Shareable product URL with OG tags + Product schema for WhatsApp etc."""
    row = get_db().execute(
        "SELECT * FROM velora_products WHERE id = ? AND is_active = 1", (product_id,)).fetchone()
    if not row:
        return _index_html(), 404
    prod = serialize_product(get_db(), row)
    img = prod["image_url"] or f"{base_url()}/{prod['image_path']}"
    if img.startswith("/"):
        img = base_url() + img
    title = _html_escape(prod["name"])
    desc = _html_escape(prod["description"][:180])
    schema = {"@context": "https://schema.org", "@type": "Product", "name": prod["name"],
              "description": prod["description"], "image": img, "category": prod["category"],
              "offers": {"@type": "Offer", "priceCurrency": "PKR", "price": prod["price"],
                         "availability": "https://schema.org/InStock" if prod["stock"] > 0
                         else "https://schema.org/OutOfStock",
                         "url": f"{base_url()}/product/{product_id}"}}
    if prod["review_count"]:
        schema["aggregateRating"] = {"@type": "AggregateRating",
                                     "ratingValue": prod["rating"],
                                     "reviewCount": prod["review_count"]}
    head = (f"<title>{title} - VELORA</title>"
            f'<meta property="og:type" content="product">'
            f'<meta property="og:title" content="{title} - Rs {prod["price"]:,.0f}">'
            f'<meta property="og:description" content="{desc}">'
            f'<meta property="og:url" content="{base_url()}/product/{product_id}">'
            f'<meta property="og:image" content="{_html_escape(img)}">'
            '<meta name="twitter:card" content="summary_large_image">'
            f'<script type="application/ld+json">{json.dumps(schema)}</script>')
    return _index_html(head)


@app.get("/returns")
@app.get("/privacy")
@app.get("/terms")
@app.get("/wishlist")
def spa_pages():
    return _index_html()


@app.get("/robots.txt")
def robots():
    return Response(f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\n"
                    f"Sitemap: {base_url()}/sitemap.xml\n", mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    rows = get_db().execute(
        "SELECT id FROM velora_products WHERE is_active = 1 ORDER BY id").fetchall()
    urls = [f"{base_url()}/", f"{base_url()}/returns", f"{base_url()}/privacy",
            f"{base_url()}/terms"] + [f"{base_url()}/product/{r['id']}" for r in rows]
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>")
    return Response(body, mimetype="application/xml")


@app.get("/api/config")
def store_config():
    """Public store config. Manual payment / WhatsApp only appear when the
    owner has configured real numbers via environment variables."""
    methods = [{"id": "Cash on Delivery", "label": "Cash on Delivery",
                "note": "Pay in cash when your order arrives."}]
    if JAZZCASH_NUMBER:
        methods.append({"id": "JazzCash", "label": "JazzCash (manual)",
                        "number": JAZZCASH_NUMBER,
                        "note": "Send payment to this JazzCash number, then enter the transaction ID below. We verify before dispatch."})
    if EASYPAISA_NUMBER:
        methods.append({"id": "Easypaisa", "label": "Easypaisa (manual)",
                        "number": EASYPAISA_NUMBER,
                        "note": "Send payment to this Easypaisa number, then enter the transaction ID below. We verify before dispatch."})
    return jsonify(payment_methods=methods,
                   whatsapp_number=WHATSAPP_NUMBER or None,
                   free_delivery_over=5000, delivery_fee=250)


@app.get("/<path:filename>")
def static_files(filename):
    if filename.startswith("api/"):
        return jsonify(error="Not found."), 404
    return send_from_directory(PUBLIC_DIR, filename)


# ---------------- Auth API ----------------
@app.post("/api/auth/register")
def register():
    if rate_limited(f"register:{_client_ip()}", 10, 3600):
        return too_many_requests()
    rate_record(f"register:{_client_ip()}")
    data = request.get_json(silent=True) or {}
    name = clean_text(data.get("name"), 80)
    email = clean_text(data.get("email"), 120).lower()
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    if not name or not email or not password:
        return jsonify(error="Name, email and password are required."), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(error="Please enter a valid email."), 400
    if len(password) < PASSWORD_MIN_LEN or len(password) > PASSWORD_MAX_LEN:
        return jsonify(error=f"Password must be {PASSWORD_MIN_LEN}-{PASSWORD_MAX_LEN} characters."), 400
    db = get_db()
    if db.execute("SELECT id FROM velora_users WHERE email = ?", (email,)).fetchone():
        return jsonify(error="An account with this email already exists."), 409
    # Self-registration is ALWAYS a customer — admin is only ever granted
    # via the ADMIN_EMAIL/ADMIN_PASSWORD bootstrap or directly in the DB.
    cur = db.execute(
        "INSERT INTO velora_users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
        (name, email, hash_password(password), "customer"),
    )
    db.commit()
    user = db.execute("SELECT * FROM velora_users WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(token=sign_token(user), user=public_user(user)), 201


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = clean_text(data.get("email"), 120).lower()
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    if not email or not password:
        return jsonify(error="Email and password are required."), 400
    fail_key = f"login-fail:{_client_ip()}:{email}"
    if rate_limited(fail_key, 10, 300) or rate_limited(f"login-ip:{_client_ip()}", 60, 300):
        return too_many_requests()
    user = get_db().execute("SELECT * FROM velora_users WHERE email = ?", (email,)).fetchone()
    # Same error + same hashing work for unknown email / wrong password
    # (no account enumeration by message or timing). Oversized passwords
    # are rejected generically so hashing cannot be abused for CPU DoS.
    stored = user["password_hash"] if user else _DUMMY_HASH
    ok = len(password) <= PASSWORD_MAX_LEN and verify_password(password, stored)
    if not user or not ok:
        rate_record(fail_key)
        rate_record(f"login-ip:{_client_ip()}")
        return jsonify(error="Invalid email or password."), 401
    rate_clear(fail_key)
    return jsonify(token=sign_token(user), user=public_user(user))


@app.get("/api/auth/me")
@auth_required
def me():
    user = get_db().execute("SELECT * FROM velora_users WHERE id = ?", (g.user["id"],)).fetchone()
    if not user:
        return jsonify(error="User not found."), 404
    return jsonify(user=public_user(user))


@app.post("/api/me/password")
@auth_required
def change_password():
    """Authenticated password change (current password required).

    Updates the hash, invalidates every token issued before the change
    (via password_changed_at) and any outstanding reset links, then
    returns a fresh token for the current session.
    """
    fail_key = f"change-pw-fail:{_client_ip()}:{g.user['id']}"
    if rate_limited(fail_key, 10, 900):
        return too_many_requests()
    data = request.get_json(silent=True) or {}
    current = data.get("currentPassword") or ""
    new = data.get("newPassword") or ""
    if not isinstance(current, str) or not isinstance(new, str):
        return jsonify(error="Current and new password are required."), 400
    if len(new) < PASSWORD_MIN_LEN or len(new) > PASSWORD_MAX_LEN:
        return jsonify(error=f"Password must be {PASSWORD_MIN_LEN}-{PASSWORD_MAX_LEN} characters."), 400
    db = get_db()
    user = db.execute("SELECT * FROM velora_users WHERE id = ?", (g.user["id"],)).fetchone()
    if not user:
        return jsonify(error="User not found."), 404
    if len(current) > PASSWORD_MAX_LEN or not verify_password(current, user["password_hash"]):
        rate_record(fail_key)
        return jsonify(error="Current password is incorrect."), 401
    rate_clear(fail_key)
    now_ms = int(time.time() * 1000)
    db.execute(
        "UPDATE velora_users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
        (hash_password(new), now_ms, user["id"]),
    )
    db.execute(
        "UPDATE velora_password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
        (int(time.time()), user["id"]),
    )
    db.commit()
    fresh = db.execute("SELECT * FROM velora_users WHERE id = ?", (user["id"],)).fetchone()
    return jsonify(ok=True, token=sign_token(fresh), user=public_user(fresh))


# ---------------- Forgot / reset password ----------------
# Existing custom auth + Supabase Postgres (or SQLite) — this is NOT
# Supabase Auth. Tokens are random, stored only as SHA-256 hashes,
# expire after 30 minutes and are single-use.
def _reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def send_email(to_email: str, subject: str, text: str) -> bool:
    """Send via Resend when configured; fail gracefully (False) otherwise.
    Order flows must never break because email is not configured."""
    if not RESEND_API_KEY or not EMAIL_FROM or not to_email:
        return False
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to_email):
        return False
    html = "".join(f"<p>{_html_escape(line)}</p>" for line in text.split("\n") if line.strip())
    payload = json.dumps({"from": EMAIL_FROM, "to": [to_email], "subject": subject,
                          "text": text, "html": html}).encode()
    req = urllib.request.Request(
        "https://api.resend.com/emails", data=payload,
        headers={"Authorization": f"Bearer {RESEND_API_KEY}",
                 "Content-Type": "application/json", "User-Agent": "VELORA-Store/1.0"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        print(f"Email send failed: {type(exc).__name__}")
        return False


def _html_escape(v):
    return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def send_reset_email(to_email: str, reset_link: str) -> bool:
    return send_email(
        to_email, "Reset your VELORA password",
        "Hi,\n\nWe received a request to reset your VELORA password.\n"
        f"Open this link to choose a new password (valid for 30 minutes):\n{reset_link}\n\n"
        "If you did not request this, you can safely ignore this email.\n\n"
        "VELORA - Curated Living & Tech")


def base_url():
    if APP_BASE_URL:
        return APP_BASE_URL
    if IS_VERCEL:
        return "https://velora-store-beta.vercel.app"
    return request.url_root.rstrip("/")


def order_email_text(order, heading):
    lines = [heading, "", f"Order #{order['id']} - {order['status']}", ""]
    for i in order.get("items", []):
        lines.append(f"- {i['product_name']} x {i['quantity']} = Rs {money(float(i['price']) * i['quantity']):,.0f}")
    if float(order.get("discount") or 0) > 0:
        lines.append(f"Discount ({order.get('coupon_code') or 'coupon'}): -Rs {float(order['discount']):,.0f}")
    lines += [f"Delivery: Rs {float(order.get('delivery_fee') or 0):,.0f}",
              f"Total: Rs {float(order['total']):,.0f}",
              f"Payment: {order['payment_method']}",
              f"Delivery to: {order['customer_name']}, {order['address']}, {order['city']}",
              f"Phone: {order['phone']}", "",
              "Track your order in My Orders on the VELORA store.",
              "VELORA - Curated Living & Tech"]
    return "\n".join(lines)


@app.get("/reset-password")
def reset_password_page():
    return send_from_directory(PUBLIC_DIR, "reset-password.html")


@app.post("/api/auth/forgot-password")
def forgot_password():
    data = request.get_json(silent=True) or {}
    email = clean_text(data.get("email"), 120).lower()
    if (rate_limited(f"forgot:{_client_ip()}:{email}", 5, 3600)
            or rate_limited(f"forgot-ip:{_client_ip()}", 20, 3600)):
        return too_many_requests()
    rate_record(f"forgot:{_client_ip()}:{email}")
    rate_record(f"forgot-ip:{_client_ip()}")
    # Generic response always — never reveals whether the email exists.
    response = {
        "ok": True,
        "message": "If an account exists for that email, a password reset link has been sent.",
    }
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(response)
    db = get_db()
    user = db.execute("SELECT * FROM velora_users WHERE email = ?", (email,)).fetchone()
    if not user:
        return jsonify(response)
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    # Any earlier unused links for this user stop working.
    db.execute(
        "UPDATE velora_password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
        (now, user["id"]),
    )
    db.execute(
        "INSERT INTO velora_password_resets (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
        (user["id"], _reset_token_hash(token), now + RESET_TOKEN_TTL),
    )
    db.commit()
    # Never build the reset link from the request Host header in production
    # (Host-header poisoning would send the victim a link to an attacker's
    # domain and leak the token). APP_BASE_URL wins; on Vercel fall back to
    # the known production origin.
    base = base_url()
    reset_link = f"{base}/reset-password?token={token}"
    email_sent = send_reset_email(email, reset_link)
    if not email_sent and ALLOW_DEV_RESET_LINK and not IS_VERCEL:
        # Explicit local-dev opt-in only (ALLOW_DEV_RESET_LINK=1, never on
        # Vercel): return the link so the flow can be tested before Resend
        # env vars are configured.
        response["dev_reset_link"] = reset_link
        response["dev_note"] = (
            "Email is not configured (set RESEND_API_KEY and EMAIL_FROM). "
            "This reset link is shown only in local development."
        )
    return jsonify(response)


@app.post("/api/auth/reset-password")
def reset_password():
    if rate_limited(f"reset:{_client_ip()}", 10, 900):
        return too_many_requests()
    rate_record(f"reset:{_client_ip()}")
    data = request.get_json(silent=True) or {}
    token = data.get("token").strip() if isinstance(data.get("token"), str) else ""
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    if len(password) < PASSWORD_MIN_LEN or len(password) > PASSWORD_MAX_LEN:
        return jsonify(error=f"Password must be {PASSWORD_MIN_LEN}-{PASSWORD_MAX_LEN} characters."), 400
    if not token:
        return jsonify(error="This reset link is invalid or has expired. Please request a new one."), 400
    db = get_db()
    row = db.execute(
        "SELECT * FROM velora_password_resets WHERE token_hash = ?",
        (_reset_token_hash(token),),
    ).fetchone()
    now = int(time.time())
    if not row or row["used_at"] is not None or int(row["expires_at"]) <= now:
        return jsonify(error="This reset link is invalid or has expired. Please request a new one."), 400
    # Claim the token first (single use, even under concurrent requests).
    claimed = db.execute(
        "UPDATE velora_password_resets SET used_at = ? WHERE id = ? AND used_at IS NULL",
        (now, row["id"]),
    )
    if claimed.rowcount != 1:
        db.rollback()
        return jsonify(error="This reset link is invalid or has expired. Please request a new one."), 400
    db.execute(
        "UPDATE velora_users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
        (hash_password(password), int(time.time() * 1000), row["user_id"]),
    )
    # Invalidate any other outstanding links for this user.
    db.execute(
        "UPDATE velora_password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
        (now, row["user_id"]),
    )
    db.commit()
    return jsonify(ok=True, message="Password updated. Please log in with your new password.")


# ---------------- Products API ----------------
ICON_IMAGES = {
    "headphones": "assets/headphones.jpg", "watch": "assets/watch.jpg",
    "keyboard": "assets/keyboard.jpg", "backpack": "assets/backpack.jpg",
    "lamp": "assets/lamp.jpg", "earbuds": "assets/earbuds.jpg",
    "mouse": "assets/mouse.jpg", "bottle": "assets/bottle.jpg",
    "speaker": "assets/speaker.jpg", "camera": "assets/camera.jpg",
    "chair": "assets/chair.jpg", "hub": "assets/hub.jpg",
}


def rating_map(db):
    """Real ratings from verified reviews only — never hardcoded."""
    out = {}
    for r in db.execute(
            "SELECT product_id, AVG(rating) AS avg_r, COUNT(*) AS c "
            "FROM velora_reviews GROUP BY product_id").fetchall():
        out[r["product_id"]] = (round(float(r["avg_r"]), 1), int(r["c"]))
    return out


def serialize_product(db, row, ratings=None):
    prod = row_dict(row)
    ratings = rating_map(db) if ratings is None else ratings
    avg, count = ratings.get(prod["id"], (None, 0))
    prod["rating"] = avg            # None until a verified review exists
    prod["review_count"] = count
    prod["is_new"] = count == 0
    prod["price"] = money(prod["price"])
    if prod.get("compare_at_price") is not None:
        prod["compare_at_price"] = money(prod["compare_at_price"])
    try:
        images = json.loads(prod.get("images") or "[]")
        if not isinstance(images, list):
            images = []
    except Exception:
        images = []
    prod["images"] = [u for u in images if isinstance(u, str) and u.startswith("https://")][:8]
    prod["image_path"] = ICON_IMAGES.get(prod.get("icon"), "assets/hero.jpg")
    prod["low_stock"] = 0 < int(prod["stock"]) <= LOW_STOCK_THRESHOLD
    return prod


@app.get("/api/products")
def products():
    search = clean_text(request.args.get("search", ""), 80)
    category = clean_text(request.args.get("category", "All"), 40)
    sort = request.args.get("sort", "featured")

    def price_arg(name):
        try:
            v = float(request.args.get(name, ""))
            return v if math.isfinite(v) and v >= 0 else None
        except (TypeError, ValueError):
            return None

    min_price, max_price = price_arg("min_price"), price_arg("max_price")
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{escaped}%"
    sql = ("SELECT * FROM velora_products WHERE is_active = 1 AND "
           "(name LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' "
           "OR description LIKE ? ESCAPE '\\')")
    params = [like, like, like]
    if category != "All":
        sql += " AND category = ?"
        params.append(category)
    if min_price is not None:
        sql += " AND price >= ?"
        params.append(min_price)
    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)
    db = get_db()
    ratings = rating_map(db)
    rows = [serialize_product(db, r, ratings) for r in db.execute(sql, params).fetchall()]
    if sort == "price-low":
        rows.sort(key=lambda x: x["price"])
    elif sort == "price-high":
        rows.sort(key=lambda x: -x["price"])
    elif sort == "rating":
        rows.sort(key=lambda x: (-(x["rating"] or 0), -x["review_count"], x["id"]))
    elif sort == "name":
        rows.sort(key=lambda x: x["name"].lower())
    elif sort == "newest":
        rows.sort(key=lambda x: -x["id"])
    else:  # featured: reviewed first, then catalogue order
        rows.sort(key=lambda x: (-x["review_count"], x["id"]))
    categories = [r["category"] for r in db.execute(
        "SELECT DISTINCT category FROM velora_products WHERE is_active = 1 "
        "ORDER BY category").fetchall()]
    return jsonify(products=rows, categories=categories)


@app.get("/api/products/<int:product_id>")
def product_detail(product_id):
    db = get_db()
    row = db.execute("SELECT * FROM velora_products WHERE id = ? AND is_active = 1",
                     (product_id,)).fetchone()
    if not row:
        return jsonify(error="Product not found."), 404
    ratings = rating_map(db)
    reviews = [row_dict(r) for r in db.execute(
        """SELECT r.id, r.rating, r.title, r.body, r.created_at, u.name AS reviewer
           FROM velora_reviews r JOIN velora_users u ON u.id = r.user_id
           WHERE r.product_id = ? ORDER BY r.id DESC LIMIT 50""", (product_id,)).fetchall()]
    related = [serialize_product(db, r, ratings) for r in db.execute(
        "SELECT * FROM velora_products WHERE category = ? AND id != ? AND is_active = 1 LIMIT 4",
        (row["category"], product_id)).fetchall()]
    user = optional_user()
    can_review = False
    if user:
        can_review = bool(db.execute(
            """SELECT oi.id FROM velora_order_items oi
               JOIN velora_orders o ON o.id = oi.order_id
               WHERE o.user_id = ? AND o.status = 'Delivered' AND oi.product_id = ? LIMIT 1""",
            (user["id"], product_id)).fetchone())
    return jsonify(product=serialize_product(db, row, ratings), related=related,
                   reviews=reviews, can_review=can_review)


@app.post("/api/products/<int:product_id>/reviews")
@auth_required
def create_review(product_id):
    if rate_limited(f"review:{g.user['id']}", 20, 3600):
        return too_many_requests()
    rate_record(f"review:{g.user['id']}")
    data = request.get_json(silent=True) or {}
    rating = data.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        return jsonify(error="Rating must be a whole number from 1 to 5."), 400
    title = clean_text(data.get("title"), 100)
    body = clean_text(data.get("body"), 1000)
    db = get_db()
    if not db.execute("SELECT id FROM velora_products WHERE id = ? AND is_active = 1",
                      (product_id,)).fetchone():
        return jsonify(error="Product not found."), 404
    # Verified purchase only: a delivered order of this user must contain it.
    bought = db.execute(
        """SELECT oi.id FROM velora_order_items oi
           JOIN velora_orders o ON o.id = oi.order_id
           WHERE o.user_id = ? AND o.status = 'Delivered' AND oi.product_id = ? LIMIT 1""",
        (g.user["id"], product_id)).fetchone()
    if not bought:
        return jsonify(error="Only customers with a delivered order for this product can review it."), 403
    existing = db.execute(
        "SELECT id FROM velora_reviews WHERE user_id = ? AND product_id = ?",
        (g.user["id"], product_id)).fetchone()
    if existing:
        db.execute("UPDATE velora_reviews SET rating = ?, title = ?, body = ? WHERE id = ?",
                   (rating, title, body, existing["id"]))
    else:
        db.execute(
            "INSERT INTO velora_reviews (product_id, user_id, rating, title, body) "
            "VALUES (?, ?, ?, ?, ?)", (product_id, g.user["id"], rating, title, body))
    db.commit()
    avg, count = rating_map(db).get(product_id, (None, 0))
    return jsonify(ok=True, rating=avg, review_count=count), 201


# ---------------- Wishlist + saved address ----------------
@app.get("/api/wishlist")
@auth_required
def wishlist_list():
    db = get_db()
    ratings = rating_map(db)
    rows = [serialize_product(db, r, ratings) for r in db.execute(
        """SELECT p.* FROM velora_wishlist w JOIN velora_products p ON p.id = w.product_id
           WHERE w.user_id = ? AND p.is_active = 1 ORDER BY w.id DESC""",
        (g.user["id"],)).fetchall()]
    return jsonify(products=rows, ids=[r["id"] for r in rows])


@app.post("/api/wishlist/<int:product_id>")
@auth_required
def wishlist_toggle(product_id):
    db = get_db()
    if not db.execute("SELECT id FROM velora_products WHERE id = ? AND is_active = 1",
                      (product_id,)).fetchone():
        return jsonify(error="Product not found."), 404
    existing = db.execute(
        "SELECT id FROM velora_wishlist WHERE user_id = ? AND product_id = ?",
        (g.user["id"], product_id)).fetchone()
    if existing:
        db.execute("DELETE FROM velora_wishlist WHERE id = ?", (existing["id"],))
        wished = False
    else:
        db.execute("INSERT INTO velora_wishlist (user_id, product_id) VALUES (?, ?)",
                   (g.user["id"], product_id))
        wished = True
    db.commit()
    return jsonify(ok=True, wished=wished)


@app.get("/api/me/address")
@auth_required
def get_saved_address():
    row = get_db().execute(
        "SELECT name, saved_phone, saved_address, saved_city FROM velora_users WHERE id = ?",
        (g.user["id"],)).fetchone()
    return jsonify(name=row["name"], phone=row["saved_phone"],
                   address=row["saved_address"], city=row["saved_city"])


@app.put("/api/me/address")
@auth_required
def save_address():
    data = request.get_json(silent=True) or {}
    db = get_db()
    db.execute(
        "UPDATE velora_users SET saved_phone = ?, saved_address = ?, saved_city = ? WHERE id = ?",
        (clean_text(data.get("phone"), 30), clean_text(data.get("address"), 300),
         clean_text(data.get("city"), 80), g.user["id"]))
    db.commit()
    return jsonify(ok=True)


# ---------------- Orders API ----------------
ORDER_STATUSES = ("Placed", "Shipped", "Delivered", "Cancelled")
# Valid transitions only. Delivered/Cancelled are terminal.
STATUS_TRANSITIONS = {
    "Placed": ("Shipped", "Cancelled"),
    "Shipped": ("Delivered", "Cancelled"),
    "Delivered": (),
    "Cancelled": (),
}


def attach_items(db, orders):
    """One items query for many orders (no N+1)."""
    if not orders:
        return orders
    ids = [o["id"] for o in orders]
    marks = ",".join("?" for _ in ids)
    by_order = {i: [] for i in ids}
    for r in db.execute(
            f"SELECT * FROM velora_order_items WHERE order_id IN ({marks}) ORDER BY id",
            ids).fetchall():
        by_order[r["order_id"]].append(row_dict(r))
    for o in orders:
        o["items"] = by_order.get(o["id"], [])
        try:
            o["status_history"] = json.loads(o.get("status_history") or "[]")
        except Exception:
            o["status_history"] = []
    return orders


def get_order(db, order_id, user_id=None):
    if user_id is None:
        row = db.execute("SELECT * FROM velora_orders WHERE id = ?", (order_id,)).fetchone()
    else:
        row = db.execute("SELECT * FROM velora_orders WHERE id = ? AND user_id = ?",
                         (order_id, user_id)).fetchone()
    if not row:
        return None
    return attach_items(db, [row_dict(row)])[0]


def _history_entry(status):
    return {"status": status,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def restore_stock(db, order_id):
    for item in db.execute(
            "SELECT product_id, quantity FROM velora_order_items WHERE order_id = ?",
            (order_id,)).fetchall():
        db.execute("UPDATE velora_products SET stock = stock + ? WHERE id = ?",
                   (item["quantity"], item["product_id"]))


def apply_status_change(db, order_row, new_status):
    """Validate transition, restore stock on cancel, record history.
    Returns (order_dict, error_response_or_None). Caller commits."""
    current = order_row["status"]
    if new_status == current:
        return get_order(db, order_row["id"]), None
    if new_status not in STATUS_TRANSITIONS.get(current, ()):
        return None, (jsonify(error=f"An order that is {current} cannot be moved to {new_status}."), 400)
    try:
        history = json.loads(order_row["status_history"] or "[]")
    except Exception:
        history = []
    history.append(_history_entry(new_status))
    # Claim the transition atomically so stock is restored exactly once.
    claimed = db.execute(
        "UPDATE velora_orders SET status = ?, status_history = ? WHERE id = ? AND status = ?",
        (new_status, json.dumps(history), order_row["id"], current))
    if claimed.rowcount != 1:
        db.rollback()
        return None, (jsonify(error="Order status just changed. Please refresh and try again."), 409)
    if new_status == "Cancelled":
        restore_stock(db, order_row["id"])
    db.commit()
    return get_order(db, order_row["id"]), None


def notify_status_email(order):
    to = order.get("user_email") or order.get("guest_email")
    if to:
        send_email(to, f"VELORA order #{order['id']} is {order['status']}",
                   order_email_text(order, f"Your VELORA order is now {order['status']}."))


def validate_coupon(db, code, subtotal):
    """Returns (discount, coupon_row, error_message). Server-side only."""
    code = clean_text(code, 40).upper()
    if not code:
        return 0.0, None, None
    row = db.execute("SELECT * FROM velora_coupons WHERE code = ? AND is_active = 1",
                     (code,)).fetchone()
    if not row:
        return 0.0, None, "This coupon code is not valid."
    if row["expires_at"] and int(row["expires_at"]) < int(time.time()):
        return 0.0, None, "This coupon has expired."
    if row["max_uses"] is not None and int(row["used_count"]) >= int(row["max_uses"]):
        return 0.0, None, "This coupon has reached its usage limit."
    if subtotal < float(row["min_order"] or 0):
        return 0.0, None, f"This coupon needs a minimum order of Rs {float(row['min_order']):,.0f}."
    if row["kind"] == "percent":
        discount = subtotal * float(row["value"]) / 100.0
    else:
        discount = float(row["value"])
    return money(min(discount, subtotal)), row, None


@app.post("/api/coupons/validate")
def coupon_validate():
    if rate_limited(f"coupon:{_client_ip()}", 30, 3600):
        return too_many_requests()
    rate_record(f"coupon:{_client_ip()}")
    data = request.get_json(silent=True) or {}
    try:
        subtotal = float(data.get("subtotal") or 0)
    except (TypeError, ValueError):
        subtotal = 0
    if not math.isfinite(subtotal) or subtotal < 0:
        return jsonify(error="Invalid subtotal."), 400
    discount, row, err = validate_coupon(get_db(), data.get("code"), subtotal)
    if err:
        return jsonify(error=err), 400
    return jsonify(ok=True, code=row["code"], discount=discount)


def allowed_payment_methods():
    methods = ["Cash on Delivery"]
    if JAZZCASH_NUMBER:
        methods.append("JazzCash")
    if EASYPAISA_NUMBER:
        methods.append("Easypaisa")
    return methods


@app.post("/api/orders")
def create_order():
    """Guest checkout supported; logged-in orders attach to the account.
    Prices/stock always verified server-side. Idempotency key + rate limits
    stop duplicate/fake COD orders draining stock."""
    user = optional_user()
    if request.headers.get("Authorization") and not user:
        return jsonify(error="Session expired. Please log in again, or check out as guest."), 401
    if rate_limited(f"order-ip:{_client_ip()}", 20, 3600):
        return too_many_requests()
    data = request.get_json(silent=True) or {}
    items = data.get("items")
    customer_name = clean_text(data.get("customer_name"), 80)
    address = clean_text(data.get("address"), 300)
    city = clean_text(data.get("city"), 80)
    phone = clean_text(data.get("phone"), 30)
    guest_email = clean_text(data.get("email"), 120).lower()
    payment_method = clean_text(data.get("payment_method") or "Cash on Delivery", 40)
    payment_reference = clean_text(data.get("payment_reference"), 60)
    idem = clean_text(data.get("idempotency_key") or request.headers.get("Idempotency-Key", ""), 80) or None
    if payment_method not in allowed_payment_methods():
        return jsonify(error="Please choose an available payment method."), 400
    if payment_method in ("JazzCash", "Easypaisa") and not payment_reference:
        return jsonify(error="Please enter the transaction ID for your manual payment."), 400
    if guest_email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", guest_email):
        return jsonify(error="Please enter a valid email, or leave it blank."), 400
    if not isinstance(items, list) or not items:
        return jsonify(error="Your cart is empty."), 400
    if len(items) > 50:
        return jsonify(error="Too many items in cart."), 400
    if not customer_name or not address or not city or not phone:
        return jsonify(error="Please fill name, address, city and phone."), 400
    if not re.fullmatch(r"[0-9+\- ]{7,20}", phone):
        return jsonify(error="Please enter a valid phone number."), 400
    if rate_limited(f"order-phone:{phone}", 10, 3600):
        return too_many_requests()

    db = get_db()
    if idem:
        existing = db.execute("SELECT * FROM velora_orders WHERE idempotency_key = ?",
                              (idem,)).fetchone()
        if existing:
            # Same key = same order; never create a duplicate / drain stock.
            order = get_order(db, existing["id"])
            return jsonify(order=order, subtotal=float(order.get("subtotal") or 0),
                           delivery=float(order.get("delivery_fee") or 0),
                           discount=float(order.get("discount") or 0),
                           total=float(order["total"]), duplicate=True), 200

    def strict_int(value):
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value)
        return None

    merged = {}
    for item in items:
        if not isinstance(item, dict):
            return jsonify(error="Invalid item in cart."), 400
        pid, qty = strict_int(item.get("product_id")), strict_int(item.get("quantity"))
        if pid is None or qty is None:
            return jsonify(error="Invalid item in cart."), 400
        merged[pid] = merged.get(pid, 0) + qty

    lines, subtotal = [], Decimal("0")
    for product_id, qty in merged.items():
        if qty < 1 or qty > 100:
            return jsonify(error="Invalid quantity."), 400
        product = db.execute(
            "SELECT * FROM velora_products WHERE id = ? AND is_active = 1",
            (product_id,)).fetchone()
        if not product:
            return jsonify(error="Invalid item in cart."), 400
        if product["stock"] < qty:
            return jsonify(error=f"Only {product['stock']} left in stock for {product['name']}."), 400
        lines.append((product, qty))
        subtotal += Decimal(str(product["price"])) * qty
    subtotal_f = money(subtotal)
    discount, coupon, err = validate_coupon(db, data.get("coupon_code"), subtotal_f)
    if err:
        return jsonify(error=err), 400
    discounted = money(subtotal_f - discount)
    delivery = 0 if discounted >= 5000 else 250
    total = money(discounted + delivery)
    try:
        db.execute("BEGIN")
        cur = db.execute(
            """INSERT INTO velora_orders
               (user_id, total, customer_name, address, city, phone, payment_method,
                guest_email, coupon_code, discount, subtotal, delivery_fee,
                idempotency_key, status_history, payment_reference)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user["id"] if user else None, total, customer_name, address, city, phone,
             payment_method, guest_email if not user else (guest_email or user["email"]),
             coupon["code"] if coupon else "", discount, subtotal_f, delivery,
             idem, json.dumps([_history_entry("Placed")]), payment_reference),
        )
        order_id = cur.lastrowid
        for product, qty in lines:
            db.execute(
                "INSERT INTO velora_order_items (order_id, product_id, product_name, price, quantity) VALUES (?, ?, ?, ?, ?)",
                (order_id, product["id"], product["name"], money(product["price"]), qty))
            updated = db.execute(
                "UPDATE velora_products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                (qty, product["id"], qty))
            if updated.rowcount != 1:
                db.rollback()
                return jsonify(error=f"Only a few left in stock for {product['name']}. Please review your cart."), 400
        if coupon:
            claimed = db.execute(
                "UPDATE velora_coupons SET used_count = used_count + 1 WHERE id = ? "
                "AND (max_uses IS NULL OR used_count < max_uses)", (coupon["id"],))
            if claimed.rowcount != 1:
                db.rollback()
                return jsonify(error="This coupon has reached its usage limit."), 400
        if user and data.get("save_address"):
            db.execute(
                "UPDATE velora_users SET saved_phone = ?, saved_address = ?, saved_city = ? WHERE id = ?",
                (phone, address, city, user["id"]))
        db.commit()
    except Exception:
        db.rollback()
        if idem:  # concurrent duplicate lost the unique-index race
            existing = db.execute("SELECT id FROM velora_orders WHERE idempotency_key = ?",
                                  (idem,)).fetchone()
            if existing:
                order = get_order(db, existing["id"])
                return jsonify(order=order, total=float(order["total"]), duplicate=True), 200
        return jsonify(error="Could not place order. Please try again."), 500
    rate_record(f"order-ip:{_client_ip()}")
    rate_record(f"order-phone:{phone}")
    order = get_order(db, order_id)
    customer_email = (user["email"] if user else guest_email) or guest_email
    if customer_email:
        send_email(customer_email, f"VELORA order #{order_id} confirmed",
                   order_email_text(order, "Thank you - your VELORA order is confirmed."))
    if ADMIN_ALERT_EMAIL:
        send_email(ADMIN_ALERT_EMAIL, f"New VELORA order #{order_id} - Rs {total:,.0f}",
                   order_email_text(order, "A new order was placed on VELORA."))
    return jsonify(order=order, subtotal=subtotal_f, delivery=delivery,
                   discount=discount, total=total), 201


@app.get("/api/orders")
@auth_required
def my_orders():
    db = get_db()
    rows = [row_dict(r) for r in db.execute(
        "SELECT * FROM velora_orders WHERE user_id = ? ORDER BY id DESC",
        (g.user["id"],)).fetchall()]
    return jsonify(orders=attach_items(db, rows))


@app.get("/api/orders/<int:order_id>")
@auth_required
def one_order(order_id):
    order = get_order(get_db(), order_id, g.user["id"])
    if not order:
        return jsonify(error="Order not found."), 404
    return jsonify(order=order)


@app.post("/api/orders/<int:order_id>/cancel")
@auth_required
def cancel_my_order(order_id):
    db = get_db()
    row = db.execute("SELECT * FROM velora_orders WHERE id = ? AND user_id = ?",
                     (order_id, g.user["id"])).fetchone()
    if not row:
        return jsonify(error="Order not found."), 404
    if row["status"] != "Placed":
        return jsonify(error="Only orders that have not shipped yet can be cancelled. "
                             "Please contact the store for help."), 400
    order, err = apply_status_change(db, row, "Cancelled")
    if err:
        return err
    order["user_email"] = g.user["email"]
    notify_status_email(order)
    return jsonify(order=order)


@app.get("/api/orders/track")
def track_order():
    """Guest tracking: order id + the phone used at checkout."""
    if rate_limited(f"track:{_client_ip()}", 30, 3600):
        return too_many_requests()
    rate_record(f"track:{_client_ip()}")
    try:
        order_id = int(request.args.get("id", ""))
    except ValueError:
        return jsonify(error="Please enter your order number."), 400
    phone = clean_text(request.args.get("phone", ""), 30)
    row = get_db().execute("SELECT * FROM velora_orders WHERE id = ? AND phone = ?",
                           (order_id, phone)).fetchone()
    if not row:
        return jsonify(error="No order found with that number and phone."), 404
    return jsonify(order=get_order(get_db(), order_id))


# ---------------- Admin ----------------
@app.get("/admin")
def admin_page():
    return send_from_directory(PUBLIC_DIR, "admin.html")


@app.get("/api/admin/stats")
@admin_required
def admin_stats():
    db = get_db()
    orders = db.execute(
        "SELECT COUNT(*) AS c, COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN total ELSE 0 END), 0) AS rev FROM velora_orders"
    ).fetchone()
    by_status = {r["status"]: r["c"] for r in db.execute(
        "SELECT status, COUNT(*) AS c FROM velora_orders GROUP BY status").fetchall()}
    ratings = rating_map(db)
    low_stock = [serialize_product(db, r, ratings) for r in db.execute(
        "SELECT * FROM velora_products WHERE is_active = 1 AND stock <= ? ORDER BY stock ASC",
        (LOW_STOCK_THRESHOLD,)).fetchall()]
    return jsonify(
        total_orders=orders["c"],
        total_revenue=money(orders["rev"]),
        total_users=db.execute("SELECT COUNT(*) AS c FROM velora_users").fetchone()["c"],
        total_products=db.execute(
            "SELECT COUNT(*) AS c FROM velora_products WHERE is_active = 1").fetchone()["c"],
        orders_by_status=by_status,
        low_stock=low_stock,
    )


def _admin_order_row(db, order_id):
    return db.execute(
        """SELECT o.*, COALESCE(u.email, o.guest_email) AS user_email
           FROM velora_orders o LEFT JOIN velora_users u ON u.id = o.user_id
           WHERE o.id = ?""", (order_id,)).fetchone()


@app.get("/api/admin/orders")
@admin_required
def admin_orders():
    db = get_db()
    rows = [row_dict(r) for r in db.execute(
        """SELECT o.*, COALESCE(u.email, o.guest_email) AS user_email
           FROM velora_orders o LEFT JOIN velora_users u ON u.id = o.user_id
           ORDER BY o.id DESC""").fetchall()]
    return jsonify(orders=attach_items(db, rows))


@app.get("/api/admin/orders/<int:order_id>")
@admin_required
def admin_order_detail(order_id):
    db = get_db()
    row = _admin_order_row(db, order_id)
    if not row:
        return jsonify(error="Order not found."), 404
    return jsonify(order=attach_items(db, [row_dict(row)])[0])


@app.route("/api/admin/orders/<int:order_id>/status", methods=["PATCH", "POST"])
@admin_required
def admin_order_status(order_id):
    data = request.get_json(silent=True) or {}
    status = clean_text(data.get("status"), 20)
    if status not in ORDER_STATUSES:
        return jsonify(error="Status must be Placed, Shipped, Delivered or Cancelled."), 400
    db = get_db()
    row = _admin_order_row(db, order_id)
    if not row:
        return jsonify(error="Order not found."), 404
    order, err = apply_status_change(db, row, status)
    if err:
        return err
    order["user_email"] = row["user_email"]
    if status != row["status"]:
        notify_status_email(order)
    return jsonify(order=order)


def _valid_image_url(url):
    return url == "" or (url.startswith("https://") and len(url) <= 500
                         and not any(c in url for c in '<>"\' \t'))


def _product_fields(data, partial=False):
    """Validate product fields; returns (fields_dict, error_or_None)."""
    fields = {}
    if not partial or "name" in data:
        name = clean_text(data.get("name"), 120)
        if not name:
            return None, "Product name is required."
        fields["name"] = name
    if not partial or "description" in data:
        desc = clean_text(data.get("description"), 1000)
        if not desc:
            return None, "Product description is required."
        fields["description"] = desc
    if not partial or "category" in data:
        cat = clean_text(data.get("category"), 60)
        if not cat:
            return None, "Category is required."
        fields["category"] = cat
    if not partial or "price" in data:
        if isinstance(data.get("price"), bool):
            return None, "Price must be a number."
        try:
            price = float(data.get("price"))
        except (TypeError, ValueError):
            return None, "Price must be a number."
        if not math.isfinite(price) or price < 0 or price > 10000000:
            return None, "Invalid price."
        fields["price"] = money(price)
    if "compare_at_price" in data:
        raw = data.get("compare_at_price")
        if raw in (None, ""):
            fields["compare_at_price"] = None
        else:
            try:
                cap = float(raw)
            except (TypeError, ValueError):
                return None, "Compare-at price must be a number."
            if not math.isfinite(cap) or cap < 0:
                return None, "Invalid compare-at price."
            fields["compare_at_price"] = money(cap)
    if not partial or "stock" in data:
        raw = data.get("stock", 0)
        if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
            return None, "Stock must be a whole number."
        try:
            stock = int(raw)
        except (TypeError, ValueError):
            return None, "Stock must be a whole number."
        if stock < 0 or stock > 100000:
            return None, "Invalid stock."
        fields["stock"] = stock
    if "image_url" in data:
        url = clean_text(data.get("image_url"), 500)
        if not _valid_image_url(url):
            return None, "Image URL must start with https://"
        fields["image_url"] = url
    if "images" in data:
        imgs = data.get("images")
        if isinstance(imgs, str):
            imgs = [u.strip() for u in imgs.splitlines() if u.strip()]
        if not isinstance(imgs, list) or len(imgs) > 8 or not all(
                isinstance(u, str) and _valid_image_url(u) and u for u in imgs):
            return None, "Gallery images must be https:// URLs (max 8, one per line)."
        fields["images"] = json.dumps(imgs)
    if "specs" in data:
        fields["specs"] = clean_text(data.get("specs"), 1000)
    if "icon" in data:
        fields["icon"] = clean_text(data.get("icon"), 30) or "box"
    return fields, None


@app.get("/api/admin/products")
@admin_required
def admin_products():
    db = get_db()
    ratings = rating_map(db)
    rows = [serialize_product(db, r, ratings) for r in db.execute(
        "SELECT * FROM velora_products ORDER BY is_active DESC, id ASC").fetchall()]
    return jsonify(products=rows)


@app.post("/api/admin/products")
@admin_required
def admin_product_create():
    data = request.get_json(silent=True) or {}
    fields, err = _product_fields(data)
    if err:
        return jsonify(error=err), 400
    fields.setdefault("image_url", "")
    fields.setdefault("images", "[]")
    fields.setdefault("specs", "")
    fields.setdefault("compare_at_price", None)
    fields.setdefault("icon", "box")
    db = get_db()
    cur = db.execute(
        """INSERT INTO velora_products
           (name, description, price, category, stock, rating, hue, icon,
            image_url, images, specs, compare_at_price, is_active)
           VALUES (?, ?, ?, ?, ?, 0, 24, ?, ?, ?, ?, ?, 1)""",
        (fields["name"], fields["description"], fields["price"], fields["category"],
         fields["stock"], fields["icon"], fields["image_url"], fields["images"],
         fields["specs"], fields["compare_at_price"]))
    db.commit()
    row = db.execute("SELECT * FROM velora_products WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(product=serialize_product(db, row)), 201


@app.route("/api/admin/products/<int:product_id>", methods=["PATCH", "POST"])
@admin_required
def admin_product_update(product_id):
    data = request.get_json(silent=True) or {}
    db = get_db()
    if not db.execute("SELECT id FROM velora_products WHERE id = ?", (product_id,)).fetchone():
        return jsonify(error="Product not found."), 404
    fields, err = _product_fields(data, partial=True)
    if err:
        return jsonify(error=err), 400
    if "is_active" in data:
        fields["is_active"] = 1 if data["is_active"] else 0
    if fields:
        assignments = ", ".join(f"{k} = ?" for k in fields)  # keys from allow-list above
        db.execute(f"UPDATE velora_products SET {assignments} WHERE id = ?",
                   [*fields.values(), product_id])
        db.commit()
    row = db.execute("SELECT * FROM velora_products WHERE id = ?", (product_id,)).fetchone()
    return jsonify(product=serialize_product(db, row))


@app.delete("/api/admin/products/<int:product_id>")
@admin_required
def admin_product_delete(product_id):
    """Remove from the store. Soft-delete keeps past orders/reviews intact."""
    db = get_db()
    row = db.execute("SELECT id FROM velora_products WHERE id = ?", (product_id,)).fetchone()
    if not row:
        return jsonify(error="Product not found."), 404
    db.execute("UPDATE velora_products SET is_active = 0 WHERE id = ?", (product_id,))
    db.commit()
    return jsonify(ok=True, message="Product removed from the store.")


@app.get("/api/admin/coupons")
@admin_required
def admin_coupons():
    rows = [row_dict(r) for r in get_db().execute(
        "SELECT * FROM velora_coupons ORDER BY id DESC").fetchall()]
    return jsonify(coupons=rows)


@app.post("/api/admin/coupons")
@admin_required
def admin_coupon_create():
    data = request.get_json(silent=True) or {}
    code = clean_text(data.get("code"), 40).upper()
    kind = clean_text(data.get("kind") or "percent", 10)
    if not re.fullmatch(r"[A-Z0-9_-]{3,40}", code):
        return jsonify(error="Coupon code must be 3-40 letters, numbers, - or _."), 400
    if kind not in ("percent", "fixed"):
        return jsonify(error="Coupon type must be percent or fixed."), 400
    try:
        value = float(data.get("value"))
        min_order = float(data.get("min_order") or 0)
    except (TypeError, ValueError):
        return jsonify(error="Coupon value must be a number."), 400
    if not math.isfinite(value) or value <= 0 or (kind == "percent" and value > 90):
        return jsonify(error="Invalid coupon value (percent coupons max 90%)."), 400
    if not math.isfinite(min_order) or min_order < 0:
        return jsonify(error="Invalid minimum order."), 400
    expires_at = None
    if data.get("expires_at"):
        try:
            expires_at = int(data["expires_at"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid expiry."), 400
    max_uses = None
    if data.get("max_uses") not in (None, ""):
        try:
            max_uses = int(data["max_uses"])
        except (TypeError, ValueError):
            return jsonify(error="Invalid max uses."), 400
        if max_uses < 1:
            return jsonify(error="Max uses must be at least 1."), 400
    db = get_db()
    if db.execute("SELECT id FROM velora_coupons WHERE code = ?", (code,)).fetchone():
        return jsonify(error="A coupon with this code already exists."), 409
    cur = db.execute(
        """INSERT INTO velora_coupons (code, kind, value, min_order, expires_at, max_uses)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (code, kind, money(value), money(min_order), expires_at, max_uses))
    db.commit()
    row = db.execute("SELECT * FROM velora_coupons WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(coupon=row_dict(row)), 201


@app.delete("/api/admin/coupons/<int:coupon_id>")
@admin_required
def admin_coupon_delete(coupon_id):
    db = get_db()
    if not db.execute("SELECT id FROM velora_coupons WHERE id = ?", (coupon_id,)).fetchone():
        return jsonify(error="Coupon not found."), 404
    db.execute("UPDATE velora_coupons SET is_active = 0 WHERE id = ?", (coupon_id,))
    db.commit()
    return jsonify(ok=True)


@app.get("/api/admin/users")
@admin_required
def admin_users():
    rows = get_db().execute(
        """SELECT u.id, u.name, u.email, u.role, u.created_at,
                  COUNT(o.id) AS order_count
           FROM velora_users u LEFT JOIN velora_orders o ON o.user_id = u.id
           GROUP BY u.id, u.name, u.email, u.role, u.created_at
           ORDER BY u.id ASC"""
    ).fetchall()
    return jsonify(users=[row_dict(r) for r in rows])


@app.get("/api/health")
def health():
    # Deliberately minimal: no stack/database/config details for scanners.
    return jsonify(ok=True)


@app.errorhandler(400)
def bad_request(_e):
    return jsonify(error="Bad request."), 400


@app.errorhandler(404)
def not_found(_e):
    return jsonify(error="Not found."), 404


@app.errorhandler(405)
def method_not_allowed(_e):
    return jsonify(error="Method not allowed."), 405


@app.errorhandler(413)
def payload_too_large(_e):
    return jsonify(error="Request too large."), 413


@app.errorhandler(500)
def server_error(_e):
    return jsonify(error="Server error. Please try again."), 500


init_db()

if __name__ == "__main__":
    print(f"VELORA (Python/Flask) running at http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT)
