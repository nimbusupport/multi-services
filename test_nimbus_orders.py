import unittest

from jinja2 import Environment, FileSystemLoader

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
