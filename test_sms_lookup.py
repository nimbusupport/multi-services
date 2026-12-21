import unittest
from unittest.mock import Mock, patch

import app
from services import sms_lookup


class SmsLookupTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session.update(logged_in=True, access_level="read_write", allowed_pages=["sms"])
        self.sheet = Mock()
        self.sheet.get.return_value = [
            ["4500", "12/20/2026", "TRUE", "0771001001"],
            ["4500", "12/21/2026", "TRUE", "0771001002"],
            ["4500", "", "TRUE", "0771001003"],
            ["4500", "12/22/2026", "FALSE", "0771001004"],
            ["45001", "12/20/2026", "TRUE", "0771001005"],
        ]
        google = Mock()
        google.open_by_key.return_value.worksheet.return_value = self.sheet
        self.db = Mock()
        self.db.side_effect = self.read
        for mock in (patch.object(app, "get_gspread_client", return_value=google),
                     patch.object(app, "supabase_ticketing_enabled", return_value=True),
                     patch.object(app, "_supabase_request", self.db)):
            mock.start()
            self.addCleanup(mock.stop)

    def read(self, method, table, **kwargs):
        self.assertEqual(method, "GET")
        response = Mock()
        if table == sms_lookup.ALLOCATIONS:
            response.json.return_value = [dict(domain="4500", numbercgr="0771001006",
                confirmed_at="2026-12-20T23:05:00Z", source="manual")]
        else:
            response.json.return_value = [dict(domain="4500", numbercgr="0771001001",
                confirmed_at="2026-12-21T09:00:00Z", order={"business_name": "לקוח"})]
        return response

    def test_domain_and_history(self):
        result = self.client.post("/sms-domain-lookup", json={"domain": "4500"}).get_json()
        self.sheet.get.assert_called_once_with("C2:F")
        self.assertFalse(result["partial"])
        self.assertEqual([item["numbercgr"] for item in result["items"]],
                         ["0771001001", "0771001006", "0771001002", "0771001003"])
        self.assertEqual(result["name"], "לקוח")
        self.assertEqual(result["items"][1]["date"], "21/12/2026 01:05")
        self.assertFalse(result["items"][-1]["date"])
        self.assertEqual(len(self.client.post("/sms-domain-lookup", json={"all": True}).get_json()["items"]), 5)
        self.assertFalse(self.client.post("/sms-domain-lookup", json={"domain": "450"}).get_json()["found"])

    def test_partial_data_and_login(self):
        self.sheet.get.side_effect = RuntimeError()
        response = self.client.post("/sms-domain-lookup", json={"all": True}).get_json()
        self.assertTrue(response["partial"])
        self.assertEqual(len(response["items"]), 2)
        with self.client.session_transaction() as session:
            session.clear()
        self.assertEqual(self.client.post("/sms-domain-lookup", json={"all": True}).status_code, 302)

    @patch("app.requests.post")
    def test_save_sheet_only_after_confirmation(self, post):
        self.db.side_effect = None
        payload = {"customers": [dict(domain="4500", numbercgr="0771001001", did="031234567",
                                      sheet_row=5, name="לקוח", order_number="00031", text="שלום")]}
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"success": False}
        self.client.post("/create-sms", json=payload)
        self.db.assert_not_called()
        post.return_value.json.return_value = {"success": True}
        result = self.client.post("/create-sms", json=payload).get_json()
        self.assertTrue(result["results"][0]["success"])
        self.db.assert_called_once()
        self.assertEqual(self.db.call_args.args, ("POST", "sms_allocations"))
        saved = self.db.call_args.kwargs["json_body"]
        self.assertEqual((saved["source"], saved["order_number"], saved["customer_name"]), ("sheet", "00031", "לקוח"))
