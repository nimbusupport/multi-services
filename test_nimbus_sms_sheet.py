import unittest
from datetime import datetime
from unittest.mock import Mock

from services import nimbus_sms_sheet as sms, nimbus_forms as forms, nimbus_bot_sync as bot


class SmsMirrorTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 22, tzinfo=sms.studio.ISRAEL)
        self.book, self.sheet, cancelled = Mock(), Mock(id=7), Mock()
        self.book.worksheet.side_effect = {"SMS": self.sheet, "ביטולים": cancelled}.get
        self.book.list_named_ranges.return_value = [{"name":"NimbusSmsReady","range":{"sheetId":7}}]
        self.headers = [""] * 18
        for i, label in [(4, "מס הזמנה נימבוס"), (7, "סטטוס"), (9, "טקסט לSMS"),
                         (14, "מספר אתר"), (16, "תאריך שינוי סטטוס"), (17, "דומיין")]:
            self.headers[i] = label
        self.sheet.get.return_value = [self.headers]
        self.cancel = [["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]]
        cancelled.get.return_value = self.cancel
        self.row = {"order_id": "sample", "customer_domain": "6762", "card": {
            "order_number": "ORD-2026-00123", "business_id": "0123", "business_name": "בדיקה",
            "project_number": "1234", "site_number": "00112", "phone": "0501234567",
            "created_at": "2026-11-30T22:00:00Z", "sales_agent": {"email": "test@example.com"},
            "features": [{"sku": "HOT-000049", "is_sms": True, "sms_texts": []}],
        }}

    def sync(self, **opts):
        return sms.sync(self.book, [self.row], now=self.now, **opts)

    def test_agents_by_order(self):
        book = Mock()
        sheet = book.worksheet.return_value
        sheet.row_count = 100
        sheet.get.return_value = [[]]
        self.row["card"]["sales_agent"]["name"] = "שם בדיקה"
        self.assertEqual(sms.sync_agents(book, [self.row]), 1)
        values = sheet.update.call_args.kwargs["values"]
        self.assertEqual(values[1], ["ORD-2026-00123", "1234", "שם בדיקה"])
        sheet.get.return_value = values
        sms.sync_agents(book, [self.row])
        sheet.update.assert_called_once()
        self.row["card"]["sales_agent"]["name"] = " "
        sms.sync_agents(book, [self.row])
        self.assertEqual(sheet.update.call_args.kwargs["values"][1][2], "test@example.com")

    def test_old_order_keeps_blank_agent(self):
        book = Mock()
        book.worksheet.return_value.get.return_value = [[]]
        book.worksheet.return_value.row_count = 100
        self.row["card"]["created_at"] = "2026-11-29T22:00:00Z"
        from unittest.mock import patch
        with patch.object(sms, "fill_agents") as fill:
            sms.sync_agents(book, [self.row], now=self.now)
            self.assertEqual(fill.call_count, 3)
            self.assertTrue(all(call.args[1] == [] for call in fill.call_args_list))

    def test_fill_agents_preserves_existing_values_and_checks_project(self):
        for pos in (10, 11, 12):
            header = self.headers.copy()
            header[pos] = 'מת"ל' if pos != 12 else "מייל מתל"
            self.sheet.title = "שירות מענה - בוט" if pos == 12 else "SMS"
            row = [""]*3 + ["1234", "123"] + [""]*(pos-5)
            self.sheet.get.return_value = [header, row, row + ["old"], [""]*3 + ["5678","123"]]
            self.assertEqual(sms.fill_agents(self.sheet, [["ORD-2026-00123","1234","שם"]]), 1)
            self.assertEqual(self.sheet.batch_update.call_args.args[0][0]["range"],chr(65+pos)+"2")

    def test_default_sheet_id_omitted(self):
        self.book.list_named_ranges.return_value = [{"name":"NimbusSmsReady","range":{"endRowIndex":1}}]
        self.assertIn("waiting_for_installNimbusAutomation", self.sync())
        self.sheet.id = 0
        self.assertEqual(self.sync()["orders"], 1)

    def test_wait_for_new_script(self):
        self.book.list_named_ranges.return_value = []
        self.assertEqual(self.sync()["waiting_for_installNimbusAutomation"], 1)
        self.book.batch_update.assert_not_called()

    def test_inherit_project_and_site_only_for_new_rows(self):
        self.row["card"].update(business_id="012345678", project_number=None, site_number=None)
        source = {"card": dict(business_id="012345678", project_number="1234", site_number="00112",
                               order_number="ORD-2026-00999", project_manager={"name": "מנהל בדיקה"})}
        snapshots = [source, self.row]
        self.assertEqual(sms.sync(self.book, snapshots, now=self.now)["orders"], 1)
        cells = self.book.batch_update.call_args.args[0]["requests"][0]["appendCells"]["rows"][0]["values"]
        values = [c["userEnteredValue"].get("stringValue", "") for c in cells]
        self.assertEqual([values[i] for i in (3, 4, 5, 14)], ["1234", "00123", "מנהל בדיקה", "00112"])
        values[3] = values[5] = values[14] = ""
        self.sheet.get.return_value = [self.headers, values]
        self.assertEqual(sms.sync(self.book, snapshots, now=self.now), {"orders": 0, "updated_cells": 0})
        self.sheet.batch_update.assert_not_called()

    def test_sms_export_missing_text_and_dedupe(self):
        self.assertEqual(self.sync(dry_run=True)["orders"], 1)
        self.book.batch_update.assert_not_called()
        self.assertEqual(self.sync()["orders"], 1)
        cells = self.book.batch_update.call_args.args[0]["requests"][0]["appendCells"]["rows"][0]["values"]
        values = [c["userEnteredValue"].get("stringValue", "") for c in cells]
        self.assertEqual(values[1:5], ["0123", "0501234567", "1234", "00123"])
        self.assertEqual(values[6:11], ["01/12/2026", "לא הועבר נוסח", "", "", ""])
        self.assertEqual((values[12], values[14], values[17]), ("test@example.com", "00112", "6762"))
        values[4] = "123"
        self.sheet.get.return_value.append(values)
        self.assertEqual(self.sync()["orders"], 0)
        self.sheet.get.return_value.pop()
        self.cancel.append(["123", "לא הועבר נוסח", "SMS"])
        self.assertEqual(self.sync()["orders"], 0)
        self.book.batch_update.assert_called_once()

    def test_no_text_status_tracks_column_j_without_overriding_manual_status(self):
        old = sms.order_row(self.row, self.now)
        old[7], old[9] = "ממתין", " \u200b"
        self.sheet.get.return_value.append(old)
        self.sync()
        self.assertEqual(self.sheet.batch_update.call_args.args[0][0]["values"], [["לא הועבר נוסח"]])
        old[7], old[9] = "לא הועבר נוסח", "שלום"
        self.sync()
        self.assertEqual(self.sheet.batch_update.call_args.args[0][0]["values"], [["ממתין"]])
        old[9] = ""
        self.row["card"]["features"][0]["sms_texts"] = ["שלום"]
        self.sync()
        self.assertEqual([x["range"] for x in self.sheet.batch_update.call_args.args[0]], ["J2", "H2", "Q2"])
        self.row["card"]["features"][0]["sms_texts"] = []
        for old[7] in ("בוצע", "נשלחה הודעה", "כפילות"):
            self.assertEqual(self.sync()["updated_cells"], 0)

    def test_completion_before_nightly_export(self):
        self.row["card"]["features"][0]["sms_texts"] = ["one"]
        self.row["card"]["created_at"] = "2026-11-20T10:00:00Z"
        request = Mock()
        request.return_value.json.return_value = [self.row]
        self.assertEqual(sms.mark_completed(request, self.book, ["sample"])["orders"], 0)
        self.row["receipts"] = [dict(feature_key="HOT-000049:1:0", confirmed_at="2026-12-23T19:08:37Z")]
        self.assertEqual(self.sync(dry_run=True)["orders"], 1)
        self.assertEqual(sms.mark_completed(request, self.book, ["sample"])["orders"], 1)
        cells = self.book.batch_update.call_args.args[0]["requests"][0]["appendCells"]["rows"][0]["values"]
        values = [c["userEnteredValue"].get("stringValue", "") for c in cells]
        self.assertEqual(values[7:10], ["בוצע", "23/12/2026", "one"])
        self.assertEqual(values[16], "23/12/2026 21:08")
        self.sheet.get.return_value.append(values)
        self.assertEqual(self.sync(status_only=True), {"orders": 0, "updated_cells": 0})
        self.sheet.get.return_value.pop()
        self.cancel.append(["123", "לא מעוניין", "SMS"])
        self.assertEqual(self.sync(status_only=True)["orders"], 0)
        self.book.batch_update.assert_called_once()

    def test_order_completed_only_when_all_sms_are_complete(self):
        item = self.row["card"]["features"][0]
        item["sms_texts"] = ["one", "two"]
        old = sms.order_row(self.row, self.now)
        old[9] = "manual"
        self.sheet.get.return_value.append(old)
        receipts = self.row["receipts"] = []
        for index in range(2):
            receipts.append(dict(feature_key=f"HOT-000049:1:{index}", confirmed_at="2026-12-10T01:00:00Z"))
            self.sync(status_only=True)
            if not index:
                self.sheet.batch_update.assert_not_called()
        updates = self.sheet.batch_update.call_args.args[0]
        self.assertEqual([u["range"] for u in updates], ["H2", "I2", "Q2"])
        self.assertEqual(updates[0]["values"], [["בוצע"]])
        self.assertEqual(updates[1]["values"], [["10/12/2026"]])

    def test_backfill_keeps_legacy_customer_with_same_order_number(self):
        self.row["card"]["created_at"] = "2026-11-20T10:00:00Z"
        values = sms.order_row(self.row, self.now)
        legacy = values.copy()
        legacy[1], legacy[3], legacy[7] = "99888", "456", "בוצע"
        self.sheet.get.return_value.append(legacy)
        self.assertEqual(self.sync()["orders"], 0)
        self.assertEqual(self.sync(all_months=True)["orders"], 1)
        self.sheet.get.return_value.append(values)
        self.assertEqual(self.sync(all_months=True)["orders"], 0)
        self.row["card"]["features"][0]["sms_completed"] = True
        self.sync(status_only=True)
        self.assertEqual(self.sheet.batch_update.call_args.args[0][0]["range"], "H3")
        self.book.batch_update.assert_called_once()

    def test_missing_project_wrong_month_and_other_sku(self):
        for key, value in [("project_number", "000"), ("project_number", "bad"),
                           ("created_at", "2026-11-30T21:00:00Z"), ("features", [{"sku":"HOT-000515"}])]:
            card = self.row["card"]
            previous, card[key] = card[key], value
            self.assertEqual(self.sync()["orders"], 0)
            card[key] = previous

    def test_site_number(self):
        payload = {"order":{"order_number":"ORD-2026-00123", "site_number":"00112"}}
        self.assertEqual(forms.customer_card_from_record({"payload":payload})["site_number"], "00112")
        card = {**self.row["card"], "items":[{"sku":"HOT-000515"}]}
        self.assertEqual(sms.studio.build_row(card,"HOT-000568")[13], "00112")
        self.headers[17] = "מספר אתר"
        self.sheet.row_count = 20
        self.cancel[0].insert(0,"מס פרויקט הוט")
        bot.append_missing(self.book,self.sheet,bot.bot_orders([card]))
        requests = self.book.batch_update.call_args.args[0]["requests"]
        self.assertEqual([r["updateCells"]["start"]["columnIndex"] for r in requests], [0,9,17])
