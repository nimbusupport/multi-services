from unittest import TestCase
from unittest.mock import patch

import app
from services import nimbus_forms, nimbus_pbx


class LocalPbxTest(TestCase):
    def setUp(self):
        number = "ORD-2026-99901"
        self.path = "/nimbus-360-central/customer/" + number
        self.sample = dict(order=number, domain="1234", username="cdruser@1234.example",
                           password="test-cdr-secret", run_id="demo", created_by="Test User",
                           extensions={"200": "test-ext-secret", "201": None},
                           domain_created_at="2026-12-27T12:30:00+00:00")
        card = nimbus_forms.customer_card_from_record({"payload": {
            "order": {"order_number": number, "project_number": "123"},
            "customer": {"business_name": "לקוח בדיקה"}}})
        for mocked in (patch.object(app, "local_pbx_enabled", return_value=True),
                       patch.object(app, "get_user_profile_by_email", return_value=None),
                       patch.object(app, "get_nimbus_customer_card", return_value=card),
                       patch.object(nimbus_pbx, "load", return_value=self.sample),
                       patch.object(app, "register_service_activity")):
            mocked.start()
            self.addCleanup(mocked.stop)
        self.client = app.app.test_client()

    def login(self, access):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="employee@example.com", role="user",
                           allowed_pages=["home", "sms", "features_report", "nimbus_360"], access_level=access)

    def secret(self, target, run_id="demo", origin="http://localhost"):
        return self.client.post(self.path + "/pbx/password", headers={"Origin": origin},
                                json={"target": target, "run_id": run_id})

    def test_nimbus_permission_is_independent_of_home(self):
        self.login("read_only")
        with self.client.session_transaction() as session:
            session["allowed_pages"] = ["nimbus_360"]
        self.assertEqual(self.client.get("/nimbus-360-central").status_code, 200)
        self.assertEqual(self.client.get(self.path).status_code, 200)
        self.assertEqual(self.secret("200").json["password"], "test-ext-secret")
        self.assertEqual(self.secret("cdruser").status_code, 403)
        self.assertEqual(self.secret("installer").status_code, 403)
        self.assertEqual(self.client.get("/home").location, "/nimbus-360-central")
        with self.client.session_transaction() as session:
            session.update(allowed_pages=["home", "sms", "features_report"], access_level="read_write")
        self.assertNotIn(b"/nimbus-360-central", self.client.get("/home").data)
        self.assertEqual(self.client.get("/nimbus-360-central").location, "/home")
        self.assertEqual(self.client.get(self.path).location, "/home")
        self.assertEqual(self.client.get("/nimbus-360-central-data").status_code, 403)
        self.assertEqual(self.secret("200").status_code, 403)

    def test_card_never_contains_passwords(self):
        self.login("read_write")
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for value in ("פרטי מרכזייה", "cdruser@1234.example", "27/12/2026 14:30",
                      "Test User", "200", "201", "סיסמה חסרה", "data-pbx-target"):
            self.assertIn(value, html)
        self.assertIn('data-pbx-target="200" aria-label="הצגת סיסמה עבור שלוחה 200"', html)
        self.assertNotIn('data-pbx-target="201"', html)
        self.assertIn('class="pbx-eye-slash"', html)
        self.assertNotIn("test-cdr-secret", html)
        self.assertNotIn("test-ext-secret", html)
        self.assertNotIn("password", nimbus_pbx.overview(self.sample))

    def test_write_authorization_and_scope(self):
        self.assertEqual(self.secret("cdruser").status_code, 403)
        self.login("read_only")
        self.assertEqual(self.secret("invalid").status_code, 400)
        html = self.client.get(self.path).get_data(as_text=True)
        self.assertIn('data-pbx-target="200"', html)
        self.assertNotIn('data-pbx-target="cdruser"', html)
        self.assertNotIn("test-ext-secret", html)
        self.assertEqual(self.secret("cdruser").status_code, 403)
        self.assertEqual(self.secret("200", origin="https://example.com").status_code, 403)
        self.assertEqual(self.secret("200", run_id="old").status_code, 409)
        self.assertEqual(self.secret("201").status_code, 404)
        self.assertEqual(self.secret("200").json["password"], "test-ext-secret")
        self.login("read_write")
        self.assertEqual(self.secret("200", origin="https://example.com").status_code, 403)
        self.assertEqual(self.secret("200", run_id="old").status_code, 409)
        self.assertEqual(self.secret("201").status_code, 404)
        self.assertEqual(self.secret("cdruser").json["password"], "test-cdr-secret")
        response = self.secret("200")
        self.assertEqual(response.json["password"], "test-ext-secret")
        self.assertIn("no-store", response.headers["Cache-Control"])
        with patch.object(app, "local_pbx_enabled", return_value=False):
            self.assertEqual(self.secret("200").status_code, 404)

    def test_installer_copy(self):
        self.login("read_only")
        self.assertNotIn("data-pbx-copy", self.client.get(self.path).get_data(as_text=True))
        self.assertEqual(self.secret("installer").status_code, 403)
        self.login("read_write")
        self.assertEqual(self.secret("installer").status_code, 422)
        self.sample["extensions"]["201"] = "second-secret"
        self.assertIn("data-pbx-copy", self.client.get(self.path).get_data(as_text=True))
        self.assertEqual(self.secret("installer", run_id="old").status_code, 409)
        response = self.secret("installer")
        self.assertEqual(response.json, {"ok": True, "extensions": self.sample["extensions"]})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_empty_card(self):
        self.login("read_write")
        with patch.object(nimbus_pbx, "load", return_value=None):
            html = self.client.get(self.path).get_data(as_text=True)
            self.assertNotIn("עדיין לא התקבלו", html)
            self.assertIn("פרטי הקמה", html)
            self.assertNotIn("data-pbx-target", html)

    def test_shared_handoff(self):
        import os
        from cryptography.fernet import Fernet
        from unittest.mock import Mock
        saved = []

        def storage(method, path, **kwargs):
            result = Mock()
            if path == "nimbus_pbx_devices":
                result.json.return_value = [{"technician": "Test User"}]
            elif path == "rpc/nimbus_store_pbx":
                payload = kwargs["json_body"]
                self.assertNotIn("test-ext-secret", payload["p_data"])
                saved.append(dict(run_id=payload["p_run"], domain=payload["p_domain"],
                                  encrypted_data=payload["p_data"]))
                result.json.return_value = True
            else:
                self.assertEqual(path, "nimbus_pbx_setups")
                result.json.return_value = saved
            return result

        self.sample.update(run_id="a"*32, domain_created_at="2025-01-01T12:00:00+00:00")
        auth = {"Authorization": "Bearer " + "x"*43}
        url = "/api/nimbus-pbx/setup"
        with patch.dict(os.environ, NIMBUS_PBX_KEY=Fernet.generate_key().decode()), \
                patch.object(app, "local_pbx_enabled", return_value=False), \
                patch.object(app, "pbx_request", side_effect=storage):
            self.assertEqual(self.client.post(url, json=self.sample).status_code, 403)
            self.assertEqual(self.client.post(url, json=dict(self.sample, created_by="other"), headers=auth).status_code, 403)
            self.assertEqual(self.client.post(url, json=self.sample, headers=auth).status_code, 200)
            self.login("read_only")
            html = self.client.get(self.path).get_data(as_text=True)
            self.assertIn("פרטי מרכזייה", html)
            self.assertNotIn("test-ext-secret", html)
            self.assertEqual(self.secret("200", "a"*32).json["password"], "test-ext-secret")
            self.login("read_write")
            self.assertEqual(self.secret("200", "a"*32).json["password"], "test-ext-secret")
            saved[0]["encrypted_data"] = "invalid"
            self.assertEqual(self.secret("200", "a"*32).status_code, 503)
