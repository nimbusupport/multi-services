import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jinja2 import Environment, FileSystemLoader

from scripts import sync_nimbus_orders
from services import nimbus_forms, nimbus_order_inbox


class NimbusOrderTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "order": {"order_number": "ORD-2026-00001", "signature_status": "completed"},
            "customer": {"business_id": "001234567", "contact_phone": "542345678"},
            "lifecycle": {"order": {"status": "scheduled"}},
            "sales_agent": {"name": "Agent", "email": "agent@example.com", "phone": "0501234567", "user_id": "private"},
            "project_manager": {"name": "Manager", "email": "pm@example.com", "phone": "053-1234567"},
        }
        self.record = {
            "order_id": "00000000-0000-4000-8000-000000000001",
            "revision": 1,
            "payload": self.payload,
        }

    def test_snapshot_summary_and_card(self):
        snapshot, = nimbus_order_inbox.prepare_batch(self.record)
        card = snapshot["card"]
        summary = nimbus_order_inbox.summary(snapshot, card)
        self.assertEqual(summary["business_id"], "001234567")
        self.assertEqual(summary["status"], "scheduled")
        self.assertNotIn("user_id", card["sales_agent"])
        template = Environment(loader=FileSystemLoader("template")).get_template("nimbus_360_customer.html")
        html = template.render(card=card, url_for=lambda *args, **kwargs: "/", whatsapp_number=nimbus_forms.whatsapp_number)
        for number in ("972542345678", "972501234567", "972531234567"):
            self.assertIn(f'href="https://wa.me/{number}"', html)
        self.assertIn("001234567", html)
        for label in ('מייל מת"ל', 'טלפון מת"ל', 'מייל מנהל פרויקט', 'טלפון מנהל פרויקט'):
            self.assertIn(f"<dt>{label}</dt>", html)
        for role in ("sales_agent", "project_manager"):
            self.assertNotIn(role, summary)
            self.assertIn("mailto:" + self.payload[role]["email"], html)
            self.assertIn("tel:" + self.payload[role]["phone"], html)

    def test_replay_uses_latest_schedule_and_discrete_numbers(self):
        self.payload["order"]["signature_completed_at"] = "2026-12-13T14:10:00Z"
        self.payload["telephony"] = {"discrete_phone_numbers": ["031234567", "031234568"]}
        self.payload["installations"] = [{
            "scheduled_date": "2026-12-21T07:00:00Z",
            "assignments": [
                {"status": "rescheduled", "technician_name": "Previous"},
                {"status": "assigned", "technician_name": "Current"},
            ],
        }]
        key = self.record["order_id"]
        newer = {**self.record, "revision": 2}
        unnumbered = {"order_id": "other", "payload": {"order": {"order_number": None}}}
        pages = [([unnumbered, newer], "10", True), ([self.record], "11", False)]
        with patch.object(sync_nimbus_orders, "read_page", side_effect=pages), \
             patch.object(sync_nimbus_orders, "revisions", side_effect=[{key: 1}, {key: 2}]), \
             patch.object(nimbus_order_inbox, "save", return_value=1) as save:
            result = sync_nimbus_orders.sync(None)
        self.assertEqual(result["unnumbered"], 1)
        snapshot, = save.call_args.args[1]
        self.assertEqual(snapshot["revision"], 2)
        card = snapshot["card"]
        self.assertEqual(card["technician_name"], "Current")
        summary = nimbus_order_inbox.summary(snapshot, card)
        self.assertEqual(summary["scheduled_date"], "2026-12-21T07:00:00Z")
        template = Environment(loader=FileSystemLoader("template")).get_template("nimbus_360_customer.html")
        html = template.render(card=card, url_for=lambda *args, **kwargs: "/", whatsapp_number=nimbus_forms.whatsapp_number)
        self.assertIn("031234567, 031234568", html)
        self.assertIn(summary["scheduled_date"], html)
        self.assertNotIn(card["signature_completed_at"], html)

    def test_replay_keeps_newer_database_revision(self):
        key = self.record["order_id"]
        with patch.object(sync_nimbus_orders, "read_page", return_value=([self.record], "1", False)), \
             patch.object(sync_nimbus_orders, "revisions", return_value={key: 2}), \
             patch.object(nimbus_order_inbox, "save") as save:
            sync_nimbus_orders.sync(None)
        save.assert_not_called()

    def test_scheduled_cursor_only_advances_after_verified_sync(self):
        with TemporaryDirectory() as temp, patch.object(sync_nimbus_orders, "sync") as run:
            directory = Path(temp)
            checkpoint = directory / "nimbus_cursor.txt"
            run.return_value = {"cursor": "25"}
            sync_nimbus_orders.scheduled(None, directory, dry_run=True)
            self.assertFalse(checkpoint.exists())
            sync_nimbus_orders.scheduled(None, directory)
            self.assertEqual(checkpoint.read_text(), "25")
            run.side_effect = RuntimeError("failed")
            with self.assertRaises(RuntimeError):
                sync_nimbus_orders.scheduled(None, directory)
            run.assert_called_with(None, "25", dry_run=False, with_sheets=False)
            self.assertEqual(checkpoint.read_text(), "25")
            self.assertIn("ERROR RuntimeError", (directory / "nimbus_sync.log").read_text())

    def test_sheets_dry_run_and_repeat(self):
        import app
        header = [""] * 4 + ["מס הזמנה נימבוס"] + [""] * 6 + ["מייל מתל"]
        studio = Mock(id=1)
        studio.get.return_value = []
        bot, human = Mock(id=2, row_count=200), Mock(id=3, row_count=200)
        bot.get.return_value = human.get.return_value = [header]
        book = Mock()
        book.fetch_sheet_metadata.return_value = {}
        cancellations = Mock()
        cancellations.get.return_value = [["מס פרויקט הוט","מס הזמנה נימבוס","סטטוס","מקור גיליון"]]
        book.worksheet.side_effect = {"ביטולים": cancellations, app.RECORDING_OPENING_SHEET_NAME: studio,
                                      app.BOT_SHEET_NAME: bot, app.HUMAN_SERVICE_SHEET_NAME: human}.get
        card = dict(order_number="ORD-2026-00120", branch_name="Test", phone="0501234567",
                    features=[{"sku": "HOT-000568"}], items=[{"sku": "HOT-000515"}, {"sku": "HOT-000054"}])
        snapshot = {"card": card, "order_id": "1"}
        preview = [{"order_id": "1", "card": dict(card, project_number="123")}]
        expected = dict(studio=1, bot=1, human=1, f2m=0, storage=0, call_recording=0, sms={"orders": 0, "updated_cells": 0})
        sms = patch("services.nimbus_sms_sheet.sync", return_value=expected["sms"])
        sms.start()
        self.addCleanup(sms.stop)
        with patch.object(app, "get_gspread_client") as client, patch.object(nimbus_order_inbox, "page") as page:
            client.return_value.open_by_key.return_value = book
            page.return_value = ([snapshot], None)
            self.assertEqual(sync_nimbus_orders.sync_feature_sheets(None, dry_run=True, preview=preview), expected)
            card["project_number"] = "invalid"
            self.assertEqual(sync_nimbus_orders.sync_feature_sheets(None), dict(expected, studio=0, bot=0, human=0))
            book.batch_update.assert_not_called()
            page.return_value = (preview, None)
            self.assertEqual(sync_nimbus_orders.sync_feature_sheets(None), expected)
            row = [""] * 4 + [120]
            studio.get.return_value = [row]
            bot.get.return_value = human.get.return_value = [header, row]
            self.assertEqual(sync_nimbus_orders.sync_feature_sheets(None), dict(expected, studio=0, bot=0, human=0))
            self.assertEqual(book.batch_update.call_count, 3)

    def test_sheet_failure_keeps_cursor_for_retry(self):
        with TemporaryDirectory() as temp, patch.object(sync_nimbus_orders, "read_page", return_value=([], "9", False)),              patch.object(sync_nimbus_orders, "revisions", return_value={}),              patch.object(sync_nimbus_orders, "sync_feature_sheets", side_effect=RuntimeError("sheet failed")):
            directory = Path(temp)
            checkpoint = directory / "nimbus_cursor.txt"
            checkpoint.write_text("8")
            with self.assertRaises(RuntimeError):
                sync_nimbus_orders.scheduled(None, directory, with_sheets=True)
            self.assertEqual(checkpoint.read_text(), "8")

    def test_replay_skips_removed_orders_without_deleting(self):
        key = self.record["order_id"]
        payload = {"records": [dict(self.record, event="snapshot"), {"event": "removed", "order_id": key}],
                   "has_more": False, "next_after": "12"}
        with patch.object(nimbus_forms, "fetch_orders", return_value=payload), \
             patch.object(sync_nimbus_orders, "revisions", return_value={}), \
             patch.object(nimbus_order_inbox, "save") as save:
            result = sync_nimbus_orders.sync(None)
            self.assertEqual(result["cursor"], "12")
            save.assert_not_called()

    def test_installation_date_uses_only_lifecycle_completion(self):
        assigned = "2026-12-20T20:03:42Z"
        scheduled = "2026-12-21T07:00:00Z"
        completed = "2026-12-21T08:35:00Z"
        self.payload["installations"] = [{
            "scheduled_date": scheduled,
            "assignments": [{"assigned_at": assigned, "technician_name": "Installer"}],
        }]
        template = Environment(loader=FileSystemLoader("template")).get_template("nimbus_360_customer.html")
        for installation in (None, {"status": "pending", "completed_at": None},
                             {"status": "completed", "completed_at": completed}):
            with self.subTest(installation=installation):
                self.payload["lifecycle"]["installation"] = installation
                snapshot, = nimbus_order_inbox.prepare_batch(self.record)
                card = snapshot["card"]
                self.assertEqual(card["assigned_at"], assigned)
                expected = (installation or {}).get("completed_at")
                self.assertEqual(card["installation_completed_at"], expected)
                html = template.render(card=card, url_for=lambda *args, **kwargs: "/",
                                       whatsapp_number=nimbus_forms.whatsapp_number)
                self.assertIn(scheduled, html)
                field = html.split("<dt>תאריך ביצוע התקנה</dt>")[1].split("</dd>")[0]
                self.assertNotIn(assigned, field)
                self.assertIn(expected or 'class="card-empty"', field)

    def test_whatsapp_number(self):
        for phone in ("+972 (0)54-2345678", "00972542345678", "972542345678"):
            self.assertEqual(nimbus_forms.whatsapp_number(phone), "972542345678")
        for phone in (None, "", "123", "0501234567/0521234567"):
            self.assertIsNone(nimbus_forms.whatsapp_number(phone))

    def test_lifecycle_status_and_legacy_fallback(self):
        self.payload["project_manager"] = None
        self.payload["lifecycle"]["order"]["status"] = ""
        self.assertEqual(nimbus_forms.normalize_order(self.record)["status"], "")
        card = nimbus_forms.customer_card_from_record(self.record)
        self.assertEqual(card["status"], "")
        self.assertIsNone(card["project_manager"]["name"])
        del self.payload["lifecycle"]
        self.assertEqual(nimbus_forms.normalize_order(self.record)["status"], "signature_completed")
