import unittest
from unittest.mock import Mock

from services import nimbus_bot_sync as bot


class BotSyncTests(unittest.TestCase):
    def test_bot_checkbox_sync_only_completes_matching_pending_bot_features(self):
        sheet, book, request = Mock(), Mock(), Mock()
        header = ["", "מס הזמנה נימבוס"] + [""] * 10 + ["CheckBox"]
        def row(number, checked=True, project="", date=46373):
            return [project, number, "", "", "", date] + [""] * 6 + [checked]

        def snapshot(number):
            return {"order_id": number, "card": {
                "order_number": "ORD-2026-" + number, "project_number": "45",
                "created_at": "2026-12-06T12:00:00Z",
                "features": [{"sku": "HOT-000515"}, {"sku": "HOT-000049"}],
            }}

        orders = [snapshot(str(n)) for n in range(96493, 96499)]
        orders.append(snapshot("01313"))
        orders.append({**snapshot("96498"), "order_id": "other"})
        orders[2]["receipts"] = [{"feature_key": "HOT-000515:1"}]
        request.return_value.json.return_value = orders
        sheet.get.return_value = [
            header, row("96493"), row(96493), row(96494, False), row(96495),
            row(96496, project="12"), row(96497, date=46153), row(96498),
            row(1313, "TRUE"), row(""), row("99999"), ["", "96494"],
        ]
        result = bot.sync_inbox(book, sheet, request)
        self.assertEqual(result["completed"], 2)
        self.assertEqual(request.call_args.args, ("POST", "nimbus_360_feature_status"))
        self.assertEqual(request.call_args.kwargs["prefer"], "resolution=ignore-duplicates")
        self.assertEqual(request.call_args.kwargs["json_body"], [
            {"order_id": number, "feature_key": "HOT-000515:1", "confirmed_at": "2026-12-17T00:00:00+02:00"}
            for number in ("96493", "01313")
        ])
        book.batch_update.assert_not_called()
        for order in orders:
            order["receipts"] = [{"feature_key": "HOT-000515:1"}]
        request.reset_mock()
        self.assertEqual(bot.sync_bot_completions(sheet, orders, request), 0)
        request.assert_not_called()

    def test_human_service_sync(self):
        sheet = Mock(id=25, row_count=100)
        book = Mock()
        header = [""] * 4 + ["מס הזמנה נימבוס"] + [""] * 6 + ["מייל מתל"]
        empty = [""] * 13 + [False, 46000]
        existing = [""] * 4 + [9905]
        sheet.get.return_value = [header, header, empty, empty, existing]
        card = {"items": [{"sku": "HOT-000054"}], "order_number": "ORD-2026-09906",
                "project_number": "12345", "phone": "0501234567",
                "sales_agent": {"email": "agent@example.com"}}
        cards = [card, {**card, "order_number": "ORD-2026-09905"},
                 {**card, "order_number": "ORD-2026-09907", "project_number": ""},
                 {**card, "order_number": "ORD-2026-09908", "phone": "0"},
                 {**card, "order_number": "ORD-2026-09909", "items": [{"sku": "HOT-000515"}]}]
        request = Mock()
        request.return_value.json.return_value = [{"card": item} for item in cards]
        result = bot.sync_inbox(book, sheet, request, human=True)
        self.assertEqual(result, {"scanned": 5, "matched": 2, "added": 1})
        first, email = [r["updateCells"] for r in book.batch_update.call_args.args[0]["requests"]]
        self.assertEqual(first["start"], {"sheetId": 25, "rowIndex": 2, "columnIndex": 0})
        self.assertEqual(email["start"]["columnIndex"], 11)
        self.assertEqual(email["rows"][0]["values"][0]["userEnteredValue"]["stringValue"], "agent@example.com")
        self.assertEqual(bot.bot_orders([card]), {})

    def test_order_mapping_and_matching(self):
        card = {
            "business_name": "לקוח", "business_id": "001234567", "phone": "0501234567",
            "project_number": 456, "order_number": "ORD-2026-09905",
            "project_manager": {"name": "מנהל"}, "created_at": "2026-06-01T22:00:00Z",
            "sales_agent": {"email": "agent@example.com"},
        }
        for sku in ["HOT-000515", "HOT-000055"]:
            order = {**card, "items": [{"sku": sku}, {"sku": sku}]}
            self.assertEqual(bot.bot_orders([card, order, order]), {
                "9905": ["לקוח", "001234567", "0501234567", "456", "09905",
                         "מנהל", "02/06/2026", "agent@example.com"]
            })

    def test_requires_project_and_mobile(self):
        card = {"items": [{"sku": "HOT-000055"}], "order_number": "ORD-2026-09905",
                "project_number": "12345", "phone": "0501234567"}
        for project in (None, "", 0, "000", " - "):
            self.assertEqual(bot.bot_orders([{**card, "project_number": project}]), {})
        for phone in (None, "0", "03-1234567", "073-1234567", "05012345", "05012345678"):
            self.assertEqual(bot.bot_orders([{**card, "phone": phone}]), {})
        for phone in ("050-1234567", "+972 50 1234567", 501234567):
            self.assertEqual(bot.bot_orders([{**card, "phone": phone}])["9905"][2], "0501234567")

    def test_preserves_workflow_columns_and_skips_existing(self):
        sheet = Mock(id=12, row_count=100)
        book = Mock()
        book.worksheet.return_value.get.return_value = [
            ["מס פרויקט הוט","מס הזמנה נימבוס","סטטוס","מקור גיליון"],
            ["45","55244","לא עונה 3","שירות מענה - בוט"],
            ["","09906","לא מעוניין","SMS"],
        ]
        header = [""] * 4 + ["מס הזמנה נימבוס"] + [""] * 5
        existing = [""] * 4 + [9905]
        empty = [""] * 15 + [False, 46000]
        sheet.get.return_value = [header, existing, empty, empty]
        orders = {"9905": [""] * 8, "9906": ["A", "B", "C", "", "09906", None, "G", "J"]}
        orders["55244"] = ["A","B","C","45","55244",None,"G","J"]
        self.assertEqual(bot.append_missing(book, sheet, orders), 1)
        updates = [r["updateCells"] for r in book.batch_update.call_args.args[0]["requests"]]
        self.assertEqual([(r["start"]["rowIndex"], r["start"]["columnIndex"],
                           len(r["rows"][0]["values"])) for r in updates], [(2, 0, 7), (2, 9, 1)])
        self.assertEqual(updates[1]["rows"][0]["values"][0]["userEnteredValue"]["stringValue"], "J")
        for update in updates:
            for cell in update["rows"][0]["values"]:
                self.assertEqual(cell["userEnteredFormat"]["textFormat"]["fontSize"], 10)
                self.assertFalse(cell["userEnteredFormat"]["textFormat"]["bold"])
        sheet.get.return_value = [header, existing, [""] * 4 + ["ORD-2026-09906"]]
        self.assertEqual(bot.append_missing(book, sheet, orders), 0)
        book.batch_update.assert_called_once()
