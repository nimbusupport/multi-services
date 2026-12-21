import unittest
from unittest.mock import patch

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
