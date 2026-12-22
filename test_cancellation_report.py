import unittest
from unittest.mock import patch
from datetime import datetime

import app
from services.cancellation_report import build_report, AGENT_HEADERS


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.login(["feature_cancellations"])

    def login(self, pages, role="user", access="read_write"):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="manager@example.com", role=role,
                           allowed_pages=pages, access_level=access)

    def test_sheet_rows_and_agent_resolution(self):
        headers = [""] * 14
        headers[3], headers[5], headers[7], headers[13] = "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול", 'מת"ל'
        row = ["customer", "", "9", "00123", "", "- אולפן", "", "1/2/2026"]
        serial = (datetime(2026, 1, 2) - datetime(1899, 12, 30)).days
        data = build_report([headers, row, [], row + [""]*5 + ["assigned"], [*row[:2],"12",*row[3:]]],
                            [[serial], [], [serial+32], [serial-1]],
                            [AGENT_HEADERS, ["ORD-2026-00123","9","אדם"]])
        rows = data["rows"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["feature"], "הקלטת פתיח - אולפן")
        self.assertEqual(rows[1]["date"][:10], "2026-01-02")
        self.assertEqual([r["cells"][13] for r in rows], ["assigned", "אדם", ""])

    @patch("app.register_service_activity")
    def test_visibility(self, _):
        with patch("services.cancellation_report.load_report", return_value={"rows":[]}), patch("app.get_gspread_client"):
            self.assertIn(b"/feature-cancellations", self.client.get("/dashboard-reports").data)
            self.assertEqual(self.client.get("/feature-cancellations").status_code, 200)
            self.assertTrue(self.client.get("/feature-cancellations-data").json["ok"])
            self.login(["features_report"])
            self.assertNotIn(b"/feature-cancellations", self.client.get("/dashboard-reports").data)
            self.assertEqual(self.client.get("/feature-cancellations").status_code, 302)
            self.assertEqual(self.client.get("/feature-cancellations-data").status_code, 403)

    @patch("app._supabase_request")
    @patch("app.get_user_profile_by_id")
    def test_quick_actions(self, get, db):
        self.login(["user_management"], "admin")
        original = dict(id="123", email="test@example.com", role="user", allowed_pages=["sms","access:read_only"],
                        landing_page="/sms", updated_at="2026-12-23T00:00:00Z")
        get.return_value = app.normalize_user_profile_row(original)
        def update(method, table, params, json_body, prefer):
            self.assertEqual(method, "PATCH")
            self.assertIn("updated_at", params)
            self.assertNotIn("role", json_body)
            original.update(json_body)
            from unittest.mock import Mock
            return Mock(json=lambda: [original])
        db.side_effect = update
        def change(action, key, expected):
            return self.client.post("/user-management/123/permission",json=dict(action=action,page=key,expected=expected))
        self.assertEqual(change("remove","sms",["sms"]).status_code,400)
        self.assertEqual(change("add","fake",["sms"]).status_code,400)
        self.assertEqual(change("add","bot",["record"]).status_code,409)
        db.assert_not_called()
        added = change("add","feature_cancellations",["sms"]).json["user"]
        self.assertEqual(added["access_level"],"read_only")
        self.assertEqual(added["allowed_pages"],["feature_cancellations","sms"])
        get.return_value = added
        result = change("remove","sms",added["allowed_pages"]).json["user"]
        self.assertEqual(result["landing_page"],"/dashboard-reports")
        self.login(["user_management"],"admin","read_only")
        self.assertEqual(change("add","bot",[]).status_code,403)
        self.login(["user_management"],"user")
        self.assertEqual(change("add","bot",[]).status_code,403)
        self.assertEqual(db.call_count,2)
