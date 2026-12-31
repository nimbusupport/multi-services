import unittest
from unittest.mock import Mock, patch

import app


NAME = "איברהים אלקרנאוי"
NUMBER = "ORD-2026-12345"
BASE = "/nimbus-360-central"


class TechnicianAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.profile = dict(id="worker", email="employee@example.com", active=True,
                            allowed_pages=["nimbus_360"], nimbus_technician=NAME)
        self.login()
        self.accounts = self.enterContext(patch.object(app, "get_user_profile_by_id", return_value=self.profile))
        self.enterContext(patch.object(app.nimbus_order_inbox, "enabled", return_value=True))
        self.db = self.enterContext(patch.object(app, "_supabase_request"))

    def login(self, admin=False):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, role="admin" if admin else "user",
                           username="manager@example.com" if admin else self.profile["email"],
                           profile_id="worker", access_level="read_write",
                           allowed_pages=["user_management"] if admin else ["nimbus_360"])

    def test_scope_changes_apply_to_open_session_and_search(self):
        rows = [dict(id=i, order_id=str(i), technician_name=name, order_number=NUMBER)
                for i, name in enumerate([NAME, "אחר", None])]
        self.db.return_value.json.return_value = rows
        response = self.client.get(BASE + "-data?technician=other")
        self.assertEqual([r["order_id"] for r in response.json["customers"]], ["0"])
        self.assertEqual(self.db.call_args.kwargs["params"]["card->>technician_name"], "eq." + NAME)
        self.db.return_value.json.return_value = [dict(order_id=r["order_id"], card=r) for r in rows]
        for query in ("12345", NUMBER):
            self.assertEqual(len(self.client.get(BASE + "-data?order_number=" + query).json["customers"]), 1)
        self.profile["nimbus_technician"] = ""
        self.assertEqual(len(self.client.get(BASE + "-data?order_number=12345").json["customers"]), 3)
        self.profile["active"] = False
        self.assertEqual(self.client.get(BASE + "-data").status_code, 403)

    def test_direct_order_operations_require_assignment(self):
        for technician in ("אחר", None):
            self.db.return_value.json.return_value = [dict(order_id="id", card=dict(
                order_number=NUMBER, technician_name=technician, features=[]))]
            for method, path in (("GET", ""), ("GET", "/recordings"), ("GET", "/recordings/file"),
                                 ("POST", "/recordings"), ("POST", "/pbx/password"),
                                 ("POST", "/pbx/manual"), ("PATCH", "/business"),
                                 ("PATCH", "/project"), ("PATCH", "/domain"),
                                 ("POST", "/recording-export/HOT-000568")):
                with self.subTest(technician=technician, path=path):
                    response = self.client.open(BASE + "/customer/" + NUMBER + path, method=method, json={})
                    self.assertEqual(response.status_code, 404)
        self.assertTrue(all(call.args[0] == "GET" for call in self.db.call_args_list))

    def test_matching_order_and_mismatched_id(self):
        card = app.nimbus_forms.customer_card_from_record({"payload": {
            "order": {"order_number": NUMBER}, "customer": {"business_name": "לקוח בדיקה"}}})
        card["technician_name"] = NAME
        self.db.return_value.json.return_value = [dict(order_id="id", card=card)]
        path = BASE + "/customer/" + NUMBER
        self.assertEqual(self.client.get(path).status_code, 200)
        self.db.assert_called_once()
        self.assertEqual(self.client.patch(path + "/domain", json={"order_id": "different"}).status_code, 404)
        self.accounts.side_effect = RuntimeError("offline")
        self.assertEqual(self.client.get(BASE + "-data").status_code, 503)

    @patch("app.nimbus_forms.load_customer_page")
    def test_pull_source_and_previous_session(self, load):
        with self.client.session_transaction() as session:
            session.pop("profile_id")
        load.return_value = ([{"technician_name": NAME}, {"technician_name": None}], None)
        with patch.object(app, "get_user_profile_by_email", return_value=self.profile), \
                patch.object(app.nimbus_order_inbox, "enabled", return_value=False):
            self.assertEqual(self.client.get(BASE + "-data").json["customers"], [{"technician_name": NAME}])

    @patch.dict(app.NIMBUS_TECHNICIANS_CACHE, clear=True)
    @patch("app.nimbus_order_inbox.page")
    def test_names_are_admin_only_and_include_every_page(self, page):
        url = "/user-management/nimbus-technicians"
        self.assertEqual(self.client.get(url).status_code, 403)
        page.assert_not_called()
        self.login(admin=True)
        page.side_effect = [([{"technician_name": " " + NAME}, {"technician_name": ""}], "10"),
                            ([{"technician_name": NAME}, {"technician_name": "אחר"}], None)]
        self.assertCountEqual(self.client.get(url).json["technicians"], [NAME, "אחר"])
        self.assertEqual(page.call_count, 2)

    @patch("app.nimbus_technician_names", return_value=[NAME])
    def test_quick_permission_and_preservation(self, names):
        self.login(admin=True)
        row = dict(id="worker", email=self.profile["email"], role="user", allowed_pages=["sms", "access:read_only"])
        self.accounts.side_effect = lambda uid: app.normalize_user_profile_row(row)
        def update(*args, json_body, **kwargs):
            row.update(json_body)
            return Mock(json=lambda: [row])
        self.db.side_effect = update
        def change(page, action="add", **kwargs):
            pages = app.normalize_user_profile_row(row)["allowed_pages"]
            return self.client.post("/user-management/worker/permission", json=dict(
                action=action, page=page, expected=pages, **kwargs))
        self.assertEqual(change("nimbus_360", nimbus_technician="invalid").status_code, 400)
        added = change("nimbus_360", nimbus_technician=NAME).json["user"]
        self.assertEqual(added["nimbus_technician"], NAME)
        self.assertEqual(change("bot").json["user"]["nimbus_technician"], NAME)
        self.assertEqual(change("nimbus_360", "remove").json["user"]["nimbus_technician"], "")

    @patch("app.nimbus_technician_names", return_value=[NAME])
    @patch("app.update_supabase_auth_user")
    @patch("app.get_user_profile_by_email")
    def test_save_profile_and_switch_to_all(self, by_email, auth, names):
        self.login(admin=True)
        by_email.return_value = self.profile
        self.db.side_effect = lambda *args, json_body, **kwargs: Mock(json=lambda: [dict(json_body, id="worker")])
        payload = dict(email=self.profile["email"], full_name="Test", role="user", allowed_pages=["nimbus_360"],
                       scope_type="worker", scope_value="existing", access_level="read_only")
        for selected in (NAME, ""):
            response = self.client.post("/user-management/worker/update", json=dict(
                payload, nimbus_technician=selected))
            self.assertEqual(response.status_code, 200, response.json)
            saved = app.normalize_user_profile_row(self.db.call_args.kwargs["json_body"])
            self.assertEqual(saved["nimbus_technician"], selected)
            self.assertEqual(saved["scope_value"], "existing")
