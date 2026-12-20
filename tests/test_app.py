"""VELORA automated tests (stdlib unittest, no extra dependencies).

Run:  python -m unittest discover -s tests -v
Uses a throwaway SQLite DB and a test-only admin bootstrap via env vars.
"""
import os
import sys
import tempfile
import time
import unittest

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.unlink(_tmp.name)
os.environ["DATABASE_PATH"] = _tmp.name
os.environ["SECRET_KEY"] = "test-only-secret"
os.environ["ADMIN_EMAIL"] = "admin@test.local"
os.environ["ADMIN_PASSWORD"] = "test-admin-pass-123"
os.environ.pop("DATABASE_URL", None)
os.environ.pop("JAZZCASH_NUMBER", None)
os.environ.pop("EASYPAISA_NUMBER", None)
os.environ.pop("WHATSAPP_NUMBER", None)
os.environ.pop("RESEND_API_KEY", None)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as velora  # noqa: E402

client = velora.app.test_client()
_counter = [0]


def uniq(prefix):
    _counter[0] += 1
    return f"{prefix}{_counter[0]}@test.local"


def register():
    email = uniq("user")
    r = client.post("/api/auth/register",
                    json={"name": "Test User", "email": email, "password": "password123"})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["token"], email


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def admin_token():
    r = client.post("/api/auth/login",
                    json={"email": "admin@test.local", "password": "test-admin-pass-123"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"]


def order_payload(**kw):
    _counter[0] += 1
    base = {"items": [{"product_id": 8, "quantity": 1}],  # bottle, Rs 1,899
            "customer_name": "Test Buyer", "address": "House 1, Street 2",
            "city": "Quetta", "phone": f"0300{_counter[0]:07d}"}
    base.update(kw)
    return base


def stock_of(pid):
    return client.get(f"/api/products/{pid}").get_json()["product"]["stock"]


class Base(unittest.TestCase):
    def setUp(self):
        velora._rate_hits.clear()


class TestCatalogue(Base):
    def test_health_and_config_cod_only(self):
        self.assertEqual(client.get("/api/health").get_json(), {"ok": True})
        cfg = client.get("/api/config").get_json()
        self.assertEqual([m["id"] for m in cfg["payment_methods"]], ["Cash on Delivery"])
        self.assertIsNone(cfg["whatsapp_number"])

    def test_no_fake_ratings(self):
        products = client.get("/api/products").get_json()["products"]
        self.assertGreaterEqual(len(products), 12)
        for p in products:
            if p["review_count"] == 0:
                self.assertIsNone(p["rating"])
                self.assertTrue(p["is_new"])

    def test_search_matches_category_and_description(self):
        names = [p["name"] for p in client.get("/api/products?search=Audio").get_json()["products"]]
        self.assertTrue(any("Headphones" in n for n in names))
        desc = client.get("/api/products?search=insulated").get_json()["products"]
        self.assertTrue(any("Bottle" in p["name"] for p in desc))

    def test_price_filter_and_sort(self):
        rows = client.get("/api/products?min_price=10000&sort=price-low").get_json()["products"]
        self.assertTrue(all(p["price"] >= 10000 for p in rows))
        self.assertEqual([p["price"] for p in rows], sorted(p["price"] for p in rows))

    def test_categories_cover_products(self):
        data = client.get("/api/products").get_json()
        self.assertEqual(set(data["categories"]),
                         {p["category"] for p in data["products"]})

    def test_product_page_og_schema_sitemap_robots(self):
        html = client.get("/product/1").get_data(as_text=True)
        self.assertIn('property="og:title"', html)
        self.assertIn('"@type": "Product"', html)
        self.assertIn("/product/1", client.get("/sitemap.xml").get_data(as_text=True))
        self.assertIn("Sitemap:", client.get("/robots.txt").get_data(as_text=True))
        self.assertEqual(client.get("/product/99999").status_code, 404)

    def test_trust_pages(self):
        for path in ("/returns", "/privacy", "/terms", "/wishlist"):
            self.assertEqual(client.get(path).status_code, 200, path)

    def test_static_cache_headers(self):
        r = client.get("/assets/hero.jpg")
        self.assertIn("max-age=604800", r.headers.get("Cache-Control", ""))
        r = client.get("/api/products")
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")
        self.assertIn("Strict-Transport-Security",
                      client.get("/", headers={"X-Forwarded-Proto": "https"}).headers)


class TestAuth(Base):
    def test_register_login_me(self):
        token, email = register()
        me = client.get("/api/auth/me", headers=auth(token)).get_json()["user"]
        self.assertEqual(me["email"], email)
        self.assertEqual(me["role"], "customer")

    def test_wrong_password_and_unknown_email_same_error(self):
        _, email = register()
        a = client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"})
        b = client.post("/api/auth/login", json={"email": uniq("ghost"), "password": "wrong-pass"})
        self.assertEqual(a.status_code, b.status_code)
        self.assertEqual(a.get_json()["error"], b.get_json()["error"])

    def test_forged_token_rejected(self):
        token, _ = register()
        forged = token[:-3] + "abc"
        self.assertEqual(client.get("/api/auth/me", headers=auth(forged)).status_code, 401)
        self.assertEqual(client.get("/api/orders").status_code, 401)

    def test_login_rate_limit(self):
        _, email = register()
        for _ in range(10):
            client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"})
        r = client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"})
        self.assertEqual(r.status_code, 429)

    def test_change_password(self):
        token, email = register()
        # Wrong current password is rejected.
        r = client.post("/api/me/password", headers=auth(token),
                        json={"currentPassword": "nope-nope", "newPassword": "brand-new-pass-1"})
        self.assertEqual(r.status_code, 401)
        # Unauthenticated change is rejected.
        r = client.post("/api/me/password",
                        json={"currentPassword": "password123", "newPassword": "brand-new-pass-1"})
        self.assertEqual(r.status_code, 401)
        # Correct change works and returns a fresh token.
        r = client.post("/api/me/password", headers=auth(token),
                        json={"currentPassword": "password123", "newPassword": "brand-new-pass-1"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()["ok"])
        # Old password no longer logs in; new one does.
        self.assertEqual(client.post("/api/auth/login",
                                     json={"email": email, "password": "password123"}).status_code, 401)
        self.assertEqual(client.post("/api/auth/login",
                                     json={"email": email, "password": "brand-new-pass-1"}).status_code, 200)

    def test_customer_cannot_use_admin(self):
        token, _ = register()
        self.assertEqual(client.get("/api/admin/orders", headers=auth(token)).status_code, 403)
        self.assertEqual(client.post("/api/admin/products", headers=auth(token),
                                     json={}).status_code, 403)


class TestOrders(Base):
    def test_guest_checkout_and_tracking(self):
        before = stock_of(8)
        payload = order_payload(email="guest@test.local")
        r = client.post("/api/orders", json=payload)
        self.assertEqual(r.status_code, 201, r.get_json())
        order = r.get_json()["order"]
        self.assertIsNone(order["user_id"])
        self.assertEqual(r.get_json()["total"], 1899 + 250)
        self.assertEqual(stock_of(8), before - 1)
        tracked = client.get(f"/api/orders/track?id={order['id']}&phone={payload['phone']}")
        self.assertEqual(tracked.status_code, 200)
        bad = client.get(f"/api/orders/track?id={order['id']}&phone=03000000000")
        self.assertEqual(bad.status_code, 404)

    def test_card_payment_rejected_without_gateway(self):
        r = client.post("/api/orders", json=order_payload(payment_method="Debit / Credit Card"))
        self.assertEqual(r.status_code, 400)
        r = client.post("/api/orders", json=order_payload(payment_method="JazzCash"))
        self.assertEqual(r.status_code, 400)  # not configured -> not offered

    def test_server_side_price_and_free_delivery(self):
        payload = order_payload(items=[{"product_id": 1, "quantity": 1, "price": 1}])
        r = client.post("/api/orders", json=payload)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["subtotal"], 12999)  # DB price, not client's Rs 1
        self.assertEqual(r.get_json()["delivery"], 0)

    def test_idempotency_no_double_stock_drain(self):
        before = stock_of(8)
        payload = order_payload(idempotency_key=f"key-{time.time()}")
        first = client.post("/api/orders", json=payload)
        second = client.post("/api/orders", json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.get_json()["order"]["id"], second.get_json()["order"]["id"])
        self.assertEqual(stock_of(8), before - 1)

    def test_customer_cancel_restores_stock(self):
        token, _ = register()
        before = stock_of(8)
        r = client.post("/api/orders", headers=auth(token), json=order_payload())
        oid = r.get_json()["order"]["id"]
        self.assertEqual(stock_of(8), before - 1)
        cancelled = client.post(f"/api/orders/{oid}/cancel", headers=auth(token))
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.get_json()["order"]["status"], "Cancelled")
        self.assertEqual(stock_of(8), before)
        # cannot cancel twice / cannot cancel someone else's order
        self.assertEqual(client.post(f"/api/orders/{oid}/cancel",
                                     headers=auth(token)).status_code, 400)
        other, _ = register()
        r2 = client.post("/api/orders", headers=auth(token), json=order_payload())
        self.assertEqual(client.post(f"/api/orders/{r2.get_json()['order']['id']}/cancel",
                                     headers=auth(other)).status_code, 404)

    def test_status_transitions_enforced(self):
        token, _ = register()
        admin = admin_token()
        oid = client.post("/api/orders", headers=auth(token),
                          json=order_payload()).get_json()["order"]["id"]
        # Placed -> Delivered is not allowed (must ship first)
        r = client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                         json={"status": "Delivered"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                                      json={"status": "Shipped"}).status_code, 200)
        # customer cannot cancel after shipping
        self.assertEqual(client.post(f"/api/orders/{oid}/cancel",
                                     headers=auth(token)).status_code, 400)
        self.assertEqual(client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                                      json={"status": "Delivered"}).status_code, 200)
        # Delivered is terminal
        self.assertEqual(client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                                      json={"status": "Cancelled"}).status_code, 400)
        order = client.get(f"/api/orders/{oid}", headers=auth(token)).get_json()["order"]
        self.assertEqual([h["status"] for h in order["status_history"]],
                         ["Placed", "Shipped", "Delivered"])

    def test_admin_cancel_restores_stock_once(self):
        admin = admin_token()
        before = stock_of(8)
        oid = client.post("/api/orders", json=order_payload()).get_json()["order"]["id"]
        self.assertEqual(stock_of(8), before - 1)
        client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                     json={"status": "Cancelled"})
        self.assertEqual(stock_of(8), before)
        client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                     json={"status": "Cancelled"})  # no-op, no double restore
        self.assertEqual(stock_of(8), before)

    def test_saved_address_roundtrip(self):
        token, _ = register()
        client.put("/api/me/address", headers=auth(token),
                   json={"phone": "03001234567", "address": "Satellite Town", "city": "Quetta"})
        saved = client.get("/api/me/address", headers=auth(token)).get_json()
        self.assertEqual(saved["city"], "Quetta")
        self.assertEqual(saved["address"], "Satellite Town")


class TestCoupons(Base):
    def make_coupon(self, **kw):
        admin = admin_token()
        code = kw.pop("code", f"TEST{int(time.time()*1000) % 100000}")
        body = {"code": code, "kind": "percent", "value": 10}
        body.update(kw)
        r = client.post("/api/admin/coupons", headers=auth(admin), json=body)
        assert r.status_code == 201, r.get_json()
        return code

    def test_percent_coupon_applies_server_side(self):
        code = self.make_coupon()
        r = client.post("/api/orders", json=order_payload(
            items=[{"product_id": 1, "quantity": 1}], coupon_code=code))
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertEqual(r.get_json()["discount"], 1299.9)
        self.assertEqual(r.get_json()["total"], 12999 - 1299.9)

    def test_invalid_expired_and_min_order_coupons(self):
        r = client.post("/api/orders", json=order_payload(coupon_code="NOPE123"))
        self.assertEqual(r.status_code, 400)
        expired = self.make_coupon(expires_at=int(time.time()) - 10)
        r = client.post("/api/coupons/validate", json={"code": expired, "subtotal": 9999})
        self.assertEqual(r.status_code, 400)
        big_min = self.make_coupon(min_order=50000)
        r = client.post("/api/coupons/validate", json={"code": big_min, "subtotal": 1000})
        self.assertEqual(r.status_code, 400)

    def test_coupon_max_uses(self):
        code = self.make_coupon(max_uses=1)
        self.assertEqual(client.post("/api/orders", json=order_payload(
            coupon_code=code)).status_code, 201)
        self.assertEqual(client.post("/api/orders", json=order_payload(
            coupon_code=code)).status_code, 400)


class TestReviewsWishlist(Base):
    def test_review_requires_delivered_purchase(self):
        token, _ = register()
        r = client.post("/api/products/8/reviews", headers=auth(token),
                        json={"rating": 5, "title": "Great", "body": "Loved it"})
        self.assertEqual(r.status_code, 403)

    def test_verified_review_updates_rating(self):
        token, _ = register()
        admin = admin_token()
        oid = client.post("/api/orders", headers=auth(token), json=order_payload(
            items=[{"product_id": 7, "quantity": 1}])).get_json()["order"]["id"]
        for status in ("Shipped", "Delivered"):
            client.patch(f"/api/admin/orders/{oid}/status", headers=auth(admin),
                         json={"status": status})
        r = client.post("/api/products/7/reviews", headers=auth(token),
                        json={"rating": 4, "title": "Good mouse", "body": "Light and fast"})
        self.assertEqual(r.status_code, 201, r.get_json())
        detail = client.get("/api/products/7").get_json()
        self.assertEqual(detail["product"]["rating"], 4.0)
        self.assertEqual(detail["product"]["review_count"], 1)
        self.assertEqual(len(detail["reviews"]), 1)
        # bad rating rejected
        self.assertEqual(client.post("/api/products/7/reviews", headers=auth(token),
                                     json={"rating": 9}).status_code, 400)

    def test_wishlist_toggle(self):
        token, _ = register()
        r = client.post("/api/wishlist/3", headers=auth(token))
        self.assertTrue(r.get_json()["wished"])
        self.assertEqual(client.get("/api/wishlist", headers=auth(token)).get_json()["ids"], [3])
        r = client.post("/api/wishlist/3", headers=auth(token))
        self.assertFalse(r.get_json()["wished"])


class TestAdminProducts(Base):
    def test_add_edit_delete_product(self):
        admin = admin_token()
        r = client.post("/api/admin/products", headers=auth(admin), json={
            "name": "Test Widget", "description": "A widget for tests",
            "category": "Gadgets", "price": 2500, "stock": 5,
            "image_url": "https://example.com/widget.jpg", "specs": "Size: small"})
        self.assertEqual(r.status_code, 201, r.get_json())
        pid = r.get_json()["product"]["id"]
        self.assertIsNone(r.get_json()["product"]["rating"])  # no fake rating
        found = client.get("/api/products?search=Widget").get_json()["products"]
        self.assertEqual([p["id"] for p in found], [pid])
        edited = client.patch(f"/api/admin/products/{pid}", headers=auth(admin),
                              json={"price": 1999, "stock": 3, "name": "Test Widget Pro"})
        self.assertEqual(edited.get_json()["product"]["price"], 1999)
        self.assertEqual(client.delete(f"/api/admin/products/{pid}",
                                       headers=auth(admin)).status_code, 200)
        self.assertEqual(client.get(f"/api/products/{pid}").status_code, 404)
        self.assertEqual(client.get("/api/products?search=Widget").get_json()["products"], [])

    def test_bad_image_url_rejected(self):
        admin = admin_token()
        r = client.post("/api/admin/products", headers=auth(admin), json={
            "name": "Bad", "description": "x", "category": "Gadgets", "price": 10,
            "stock": 1, "image_url": "javascript:alert(1)"})
        self.assertEqual(r.status_code, 400)

    def test_admin_stats_low_stock(self):
        admin = admin_token()
        stats = client.get("/api/admin/stats", headers=auth(admin)).get_json()
        self.assertIn("low_stock", stats)
        self.assertTrue(all(p["stock"] <= 10 for p in stats["low_stock"]))


class TestEmailGraceful(Base):
    def test_order_without_email_config_still_works(self):
        # RESEND_API_KEY is unset in tests: emails must fail gracefully.
        self.assertFalse(velora.send_email("a@test.local", "Hi", "Body"))
        r = client.post("/api/orders", json=order_payload(email="buyer@test.local"))
        self.assertEqual(r.status_code, 201)


if __name__ == "__main__":
    unittest.main()
