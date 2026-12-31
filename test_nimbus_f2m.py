import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import app
from services import nimbus_f2m as fax, nimbus_forms


class FaxTests(unittest.TestCase):
    def setUp(self):
        self.sheet = Mock(row_count=40)
        self.book = Mock()
        cancel = Mock()
        cancel.get.return_value = [["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"],
                                   ["120", "מבוטל", fax.SHEET]]
        self.book.worksheet.side_effect = {fax.SHEET: self.sheet, "ביטולים": cancel}.__getitem__
        self.header = [fax.HEADERS.get(i, "") for i in range(19)]
        self.rows = [self.header]
        self.sheet.get.side_effect = lambda region, **kw: self.rows if region == "A:S" else [[]]
        self.sheet.get_all_values.return_value = self.rows
        card = nimbus_forms.customer_card_from_record({"payload": {
            "order": {"order_number": "ORD-2026-00123", "project_number": "987",
                      "site_number": "78", "created_at": "2026-12-01T23:00:00Z"},
            "order_items": [{"sku": fax.SKU}],
            "customer": {"business_email": "business@example.com", "business_name": "בדיקה"},
            "service_requirements": {"configured_units": [{"mail_to_fax_email": "fax@example.com"}]},
        }})
        self.snapshot = {"order_id": "uid", "customer_domain": "1234", "card": card}
        self.row = next(fax.export_rows(self.snapshot, datetime(2026, 12, 24)))

    def test_export_dedup_and_cancellations(self):
        def order(number, project="987"):
            return dict(self.snapshot, card=dict(self.snapshot["card"], order_number=number, project_number=project))
        data = [self.snapshot, order("ORD-2026-00120"), order("ORD-2026-00121", "")]
        self.assertEqual(fax.sync(self.book, data), 1)
        row, = self.sheet.update.call_args.kwargs["values"]
        self.assertEqual(row[4:10], ["00123", "", "02/12/2026 01:00", "בתהליך", "", "fax@example.com"])
        self.assertEqual(row[17:], ["78", "1234"])
        self.rows.append(row)
        self.assertEqual(fax.sync(self.book, data), 0)
        self.sheet.update.assert_called_once()

    def test_completion_and_monthly_report(self):
        self.rows.append(self.row)
        req = Mock()
        req.return_value.json.return_value = [{
            "order_id": "uid", "features": [{"sku": fax.SKU}], "receipts": [],
        }]
        payload = {"row": 2, "order_id": "00123", "email": "fax@example.com"}
        with patch.object(app, "get_gspread_client") as client, patch.object(app, "_supabase_request", req), \
                patch.object(app, "supabase_ticketing_enabled", return_value=True), \
                app.app.test_request_context("/f2m-done", method="POST", json=payload):
            app.session["logged_in"] = True
            client.return_value.open_by_key.return_value = self.book
            self.assertTrue(app.f2m_done().get_json()["ok"])
        changes = self.sheet.batch_update.call_args.args[0]
        self.assertEqual(changes[0], {"range": "H2", "values": [["בוצע"]]})
        self.assertEqual(changes[1]["range"], "Q2")
        self.assertEqual(req.call_args.kwargs["json_body"], [{"order_id": "uid", "feature_key": fax.SKU + ":1"}])
        self.row[7] = "בוצע"
        self.row[6] = "7/11/2026 13:45"
        self.row[16] = "12/24/2026 10:10"
        month = datetime(2026, 12, 1)
        for date in ("", "24/12/2026 10:11"):
            self.row[8] = date
            details = []
            self.assertEqual(app.count_sheet_feature_by_month(
                app.FEATURE_REPORT_SERVICES["f2m"], month, month, self.book, details=details), {"2026-12": 1})
            self.assertEqual(details[0][7], "1234")
            self.assertEqual(details[0][10], "07/11/2026")

    def test_changed_recipient_is_not_marked_done(self):
        self.rows.append(self.row)
        payload = {"row": 2, "order_id": "00123", "email": "old@example.com"}
        with patch.object(app, "get_gspread_client") as client, \
                app.app.test_request_context("/f2m-done", method="POST", json=payload):
            app.session["logged_in"] = True
            client.return_value.open_by_key.return_value = self.book
            self.assertEqual(app.f2m_done()[1], 409)
        self.sheet.batch_update.assert_not_called()
