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
from functools import wraps

from flask import Flask, g, jsonify, request, send_from_directory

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
        "default-src 'self'; img-src 'self' data: https://images.unsplash.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    )
    if IS_VERCEL or request.is_secure or request.headers.get("X-Forwarded-Proto") == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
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


# ---------------- Forgot / reset password ----------------
# Existing custom auth + Supabase Postgres (or SQLite) — this is NOT
# Supabase Auth. Tokens are random, stored only as SHA-256 hashes,
# expire after 30 minutes and are single-use.
def _reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def send_reset_email(to_email: str, reset_link: str) -> bool:
    """Send via Resend API when RESEND_API_KEY + EMAIL_FROM are set."""
    if not RESEND_API_KEY or not EMAIL_FROM:
        return False
    payload = json.dumps({
        "from": EMAIL_FROM,
        "to": [to_email],
        "subject": "Reset your VELORA password",
        "text": (
            "Hi,\n\nWe received a request to reset your VELORA password.\n"
            f"Open this link to choose a new password (valid for 30 minutes):\n{reset_link}\n\n"
            "If you did not request this, you can safely ignore this email — "
            "your password will not change.\n\nVELORA — Curated Living & Tech"
        ),
        "html": (
            "<p>Hi,</p><p>We received a request to reset your VELORA password.</p>"
            f'<p><a href="{reset_link}">Choose a new password</a> '
            "(this link is valid for 30 minutes and can be used once).</p>"
            "<p>If you did not request this, you can safely ignore this email — "
            "your password will not change.</p><p>VELORA — Curated Living &amp; Tech</p>"
        ),
    }).encode()
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "VELORA-Store/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:  # never leak the token/link into logs or response
        print(f"Password reset email failed: {type(exc).__name__}")
        return False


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
    if APP_BASE_URL:
        base = APP_BASE_URL
    elif IS_VERCEL:
        base = "https://velora-store-beta.vercel.app"
    else:
        base = request.url_root.rstrip("/")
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
@app.get("/api/products")
def products():
    search = clean_text(request.args.get("search", ""), 80)
    category = clean_text(request.args.get("category", "All"), 40)
    sort = request.args.get("sort", "featured")
    orders = {
        "price-low": "price ASC", "price-high": "price DESC",
        "rating": "rating DESC", "name": "name ASC",
    }
    sql = "SELECT * FROM velora_products WHERE name LIKE ? ESCAPE '\\'"
    # Escape LIKE wildcards so % / _ in search cannot widen results
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    params = [f"%{escaped}%"]
    if category != "All":
        sql += " AND category = ?"
        params.append(category)
    sql += f" ORDER BY {orders.get(sort, 'rating DESC, id ASC')}"  # sort from allow-list only
    db = get_db()
    rows = [row_dict(r) for r in db.execute(sql, params).fetchall()]
    categories = [r["category"] for r in db.execute(
        "SELECT DISTINCT category FROM velora_products ORDER BY category").fetchall()]
    return jsonify(products=rows, categories=categories)


@app.get("/api/products/<int:product_id>")
def product_detail(product_id):
    db = get_db()
    product = db.execute("SELECT * FROM velora_products WHERE id = ?", (product_id,)).fetchone()
    if not product:
        return jsonify(error="Product not found."), 404
    related = [row_dict(r) for r in db.execute(
        "SELECT * FROM velora_products WHERE category = ? AND id != ? LIMIT 4",
        (product["category"], product_id)).fetchall()]
    return jsonify(product=row_dict(product), related=related)


# ---------------- Orders API ----------------
def get_order(db, order_id, user_id):
    order = db.execute(
        "SELECT * FROM velora_orders WHERE id = ? AND user_id = ?", (order_id, user_id)
    ).fetchone()
    if not order:
        return None
    result = row_dict(order)
    result["items"] = [row_dict(r) for r in db.execute(
        "SELECT * FROM velora_order_items WHERE order_id = ?", (order_id,)).fetchall()]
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
    if payment_method not in ("Cash on Delivery", "Debit / Credit Card", "Bank Transfer"):
        return jsonify(error="Please choose a valid payment method."), 400
    if not isinstance(items, list) or not items:
        return jsonify(error="Your cart is empty."), 400
    if len(items) > 50:
        return jsonify(error="Too many items in cart."), 400
    if not customer_name or not address or not city or not phone:
        return jsonify(error="Please fill name, address, city and phone."), 400

    if not re.fullmatch(r"[0-9+\- ]{7,20}", phone):
        return jsonify(error="Please enter a valid phone number."), 400

    def strict_int(value):
        # Reject bools/floats (True, 1.9) instead of silently truncating.
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value)
        return None

    # Aggregate duplicate product lines so stock checks cannot be bypassed
    merged = {}
    for item in items:
        if not isinstance(item, dict):
            return jsonify(error="Invalid item in cart."), 400
        pid, qty = strict_int(item.get("product_id")), strict_int(item.get("quantity"))
        if pid is None or qty is None:
            return jsonify(error="Invalid item in cart."), 400
        merged[pid] = merged.get(pid, 0) + qty
    items = [{"product_id": k, "quantity": v} for k, v in merged.items()]
    db = get_db()
    lines, subtotal = [], 0.0
    for item in items:
        product_id, qty = item["product_id"], item["quantity"]
        if qty < 1 or qty > 100:
            return jsonify(error="Invalid quantity."), 400
        product = db.execute("SELECT * FROM velora_products WHERE id = ?", (product_id,)).fetchone()
        if not product:
            return jsonify(error="Invalid item in cart."), 400
        if product["stock"] < qty:
            return jsonify(error=f"Only {product['stock']} left in stock for {product['name']}."), 400
        # Price ALWAYS from database — client-sent price is never trusted
        lines.append((product, qty))
        subtotal += float(product["price"]) * qty

    subtotal = round(subtotal, 2)
    delivery = 0 if subtotal >= 5000 else 250
    total = round(subtotal + delivery, 2)
    try:
        db.execute("BEGIN")
        cur = db.execute(
            """INSERT INTO velora_orders (user_id, total, customer_name, address, city, phone, payment_method)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (g.user["id"], total, customer_name, address, city, phone, payment_method),
        )
        order_id = cur.lastrowid
        for product, qty in lines:
            db.execute(
                "INSERT INTO velora_order_items (order_id, product_id, product_name, price, quantity) VALUES (?, ?, ?, ?, ?)",
                (order_id, product["id"], product["name"], float(product["price"]), qty),
            )
            # Atomic decrement: the stock>=qty guard makes concurrent orders
            # unable to oversell or drive stock negative.
            updated = db.execute(
                "UPDATE velora_products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                (qty, product["id"], qty),
            )
            if updated.rowcount != 1:
                db.rollback()
                return jsonify(error=f"Only a few left in stock for {product['name']}. Please review your cart."), 400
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
        "SELECT * FROM velora_orders WHERE user_id = ? ORDER BY id DESC", (g.user["id"],)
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


# ---------------- Admin ----------------
ORDER_STATUSES = ("Placed", "Shipped", "Delivered", "Cancelled")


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
    return jsonify(
        total_orders=orders["c"],
        total_revenue=float(orders["rev"]),
        total_users=db.execute("SELECT COUNT(*) AS c FROM velora_users").fetchone()["c"],
        total_products=db.execute("SELECT COUNT(*) AS c FROM velora_products").fetchone()["c"],
        orders_by_status=by_status,
    )


def admin_order(db, row):
    result = row_dict(row)
    result["items"] = [row_dict(r) for r in db.execute(
        "SELECT * FROM velora_order_items WHERE order_id = ?", (row["id"],)).fetchall()]
    return result


@app.get("/api/admin/orders")
@admin_required
def admin_orders():
    db = get_db()
    rows = db.execute(
        """SELECT o.*, u.email AS user_email FROM velora_orders o
           JOIN velora_users u ON u.id = o.user_id ORDER BY o.id DESC"""
    ).fetchall()
    return jsonify(orders=[admin_order(db, r) for r in rows])


@app.get("/api/admin/orders/<int:order_id>")
@admin_required
def admin_order_detail(order_id):
    db = get_db()
    row = db.execute(
        """SELECT o.*, u.email AS user_email FROM velora_orders o
           JOIN velora_users u ON u.id = o.user_id WHERE o.id = ?""", (order_id,)
    ).fetchone()
    if not row:
        return jsonify(error="Order not found."), 404
    return jsonify(order=admin_order(db, row))


@app.route("/api/admin/orders/<int:order_id>/status", methods=["PATCH", "POST"])
@admin_required
def admin_order_status(order_id):
    data = request.get_json(silent=True) or {}
    status = clean_text(data.get("status"), 20)
    if status not in ORDER_STATUSES:
        return jsonify(error="Status must be Placed, Shipped, Delivered or Cancelled."), 400
    db = get_db()
    if not db.execute("SELECT id FROM velora_orders WHERE id = ?", (order_id,)).fetchone():
        return jsonify(error="Order not found."), 404
    db.execute("UPDATE velora_orders SET status = ? WHERE id = ?", (status, order_id))
    db.commit()
    row = db.execute(
        """SELECT o.*, u.email AS user_email FROM velora_orders o
           JOIN velora_users u ON u.id = o.user_id WHERE o.id = ?""", (order_id,)
    ).fetchone()
    return jsonify(order=admin_order(db, row))


@app.get("/api/admin/products")
@admin_required
def admin_products():
    rows = get_db().execute("SELECT * FROM velora_products ORDER BY id ASC").fetchall()
    return jsonify(products=[row_dict(r) for r in rows])


@app.route("/api/admin/products/<int:product_id>", methods=["PATCH", "POST"])
@admin_required
def admin_product_update(product_id):
    data = request.get_json(silent=True) or {}
    db = get_db()
    if not db.execute("SELECT id FROM velora_products WHERE id = ?", (product_id,)).fetchone():
        return jsonify(error="Product not found."), 404
    if "price" in data:
        if isinstance(data["price"], bool):
            return jsonify(error="Price must be a number."), 400
        try:
            price = float(data["price"])
        except (TypeError, ValueError):
            return jsonify(error="Price must be a number."), 400
        # NaN comparisons are always False, so check finiteness explicitly
        # (Postgres NUMERIC would otherwise happily store NaN).
        if not math.isfinite(price) or price < 0 or price > 10000000:
            return jsonify(error="Invalid price."), 400
        db.execute("UPDATE velora_products SET price = ? WHERE id = ?", (round(price, 2), product_id))
    if "stock" in data:
        raw_stock = data["stock"]
        if isinstance(raw_stock, bool) or (isinstance(raw_stock, float) and not raw_stock.is_integer()):
            return jsonify(error="Stock must be a whole number."), 400
        try:
            stock = int(raw_stock)
        except (TypeError, ValueError):
            return jsonify(error="Stock must be a whole number."), 400
        if stock < 0 or stock > 100000:
            return jsonify(error="Invalid stock."), 400
        db.execute("UPDATE velora_products SET stock = ? WHERE id = ?", (stock, product_id))
    db.commit()
    product = db.execute("SELECT * FROM velora_products WHERE id = ?", (product_id,)).fetchone()
    return jsonify(product=row_dict(product))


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
