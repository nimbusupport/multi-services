import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import app
from services import nimbus_storage as storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.book = Mock()
        self.sheets = {}
        self.rows = {}
        for service, title in storage.SHEETS.items():
            headers = [""] * 18
            headers[4] = "מס הזמנה נימבוס"
            headers[7:9] = ["סטטוס ", "תאריך ביצוע"]
            headers[9] = "מס שלוחות" if service == "call_recording" else "נפח איחסון הקלטות"
            headers[11 if service == "call_recording" else 12] = "מייל מתל"
            headers[17] = "מספר אתר"
            rows = self.rows[service] = [headers]
            sheet = self.sheets[title] = Mock(row_count=100)
            sheet.get.side_effect = lambda r, rows=rows, **kw: rows if r == "A:R" else [[]]
            sheet.update.side_effect = lambda values, rows=rows, **kw: rows.extend(values)
            sheet.get_all_values.return_value = rows
        self.ledger = [["מס פרויקט הוט", "מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]]
        self.sheets["ביטולים"] = Mock()
        self.sheets["ביטולים"].get.return_value = self.ledger
        self.book.worksheet.side_effect = self.sheets.__getitem__
        self.snapshot = dict(order_id="a", card=dict(
            business_name="עסק", business_id="123", order_number="ORD-2026-00123", project_number="456",
            site_number="77", created_at="2026-12-12", sales_agent={"email": "test@example.com"},
            features=[dict(sku="HOT-000050", quantity=4)] + [dict(sku=sku) for sku in storage.SIZES]))

    @patch("app.get_gspread_client")
    def test_queue_uses_order_date_in_g_and_preserves_sheet_rows(self, client):
        client.return_value.open_by_key.return_value = self.book
        for sheet in storage.SHEETS.values():
            rows = [["header"]]
            for day in ("30/11/2026 23:59", "", "01/12/2026 00:00", "invalid", "2027-01-01"):
                rows.append(["Customer", "", "", "123", "456", "", day, "", "02/12/2026"])
            self.sheets[sheet].get.side_effect = None
            self.sheets[sheet].get.return_value = rows
        entries = app.get_recording_storage_customers()
        self.assertEqual([(e["service"], e["row"]) for e in entries],
                         [(key, row) for key in storage.SHEETS for row in (6, 4)])

    def test_export_repeat_and_reconcile(self):
        expected = {"storage": 3, "call_recording": 1}
        self.assertEqual(storage.sync(self.book, [self.snapshot], dry_run=True), expected)
        self.assertEqual(storage.sync(self.book, [self.snapshot]), expected)
        lines = self.rows["call_recording"][1]
        self.assertEqual(lines[9], "4")
        self.assertEqual(lines[11], "test@example.com")
        self.assertEqual(lines[17], "77")
        self.assertEqual([r[9] for r in self.rows["storage"][1:]], ["50 גיגה", "100 גיגה", "200 גיגה"])
        self.assertEqual(self.rows["storage"][1][12], "test@example.com")
        self.rows["storage"][2][7] = "בוצע"
        req = Mock()
        self.assertEqual(sum(storage.sync(self.book, [self.snapshot], request=req).values()), 0)
        self.assertEqual(req.call_args.kwargs["json_body"], [{"order_id": "a", "feature_key": "HOT-000052:1"}])
        self.assertEqual(len(list(storage.queue(self.rows["storage"], "storage"))), 2)

    def test_cancellation_scoped_by_project_and_service(self):
        self.ledger.extend([["456","123","בוטל","שלוחות מוקלטות"],["999","123","בוטל","איחסון הקלטות"]])
        self.assertEqual(storage.sync(self.book, [self.snapshot]), {"storage": 3, "call_recording": 0})
        for status in ["בוטל", "לא מעוניין"]:
            self.rows["storage"][1][7] = status
            self.assertEqual(len(list(storage.queue(self.rows["storage"], "storage"))), 2)

    def test_completed_report_and_status(self):
        storage.sync(self.book, [self.snapshot])
        for key in storage.SHEETS:
            row = self.rows[key][1]
            row[7] = "בוצע"
            row[15] = "private"
            row[16] = "12/23/2026"
            details = []
            month = datetime(2026, 12, 1)
            totals = app.count_sheet_feature_by_month(app.FEATURE_REPORT_SERVICES[key], month, month,
                                                      self.book, details=details)
            self.assertEqual(totals, {"2026-12": 1})
            self.assertNotIn("private", details[0])
            config = next(c for c in app.FEATURE_STATUS_SERVICES if c["sheet"] == storage.SHEETS[key])
            row[7] = "בתהליך"
            self.assertEqual(next(app.feature_status_sheet_rows(self.rows[key], config))["status"], "בתהליך")

    @patch("app.get_gspread_client")
    @patch("app.nimbus_features.mark_service")
    @patch("app.nimbus_features.service_items")
    @patch("app.supabase_ticketing_enabled", return_value=True)
    def test_done_routes_to_correct_sheet_and_rejects_stale_row(self, enabled, lookup, mark, client):
        storage.sync(self.book, [self.snapshot])
        client.return_value.open_by_key.return_value = self.book
        lookup.return_value = [{"feature_key": sku + ":1"} for sku in storage.SIZES]
        http = app.app.test_client()
        with http.session_transaction() as session:
            session.update(logged_in=True, allowed_pages=["recording_storage"], role="user", access_level="read_write")
        for key, title in storage.SHEETS.items():
            sheet = self.sheets[title]
            payload = next(storage.queue(self.rows[key], key))
            sheet.get.side_effect = None
            sheet.get.return_value = [self.rows[key][1][:10]]
            path = "/recording-storage-done"
            self.assertEqual(http.post(path, json=dict(payload, order_id="00000")).status_code, 409)
            sheet.batch_update.assert_not_called()
            self.assertEqual(http.post(path, json=payload).status_code, 200)
            self.assertEqual(lookup.call_args.args[-1], key)
            if key == "storage":
                self.assertEqual(mark.call_args.args[1], [{"feature_key": "HOT-000053:1"}])
            self.assertEqual(sheet.batch_update.call_args.args[0][0]["values"][0][0], "בוצע")
