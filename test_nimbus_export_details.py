from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

import app
from services import nimbus_bot_sync as bot, nimbus_f2m as fax, nimbus_forms as forms
from services import nimbus_recording_sync as studio
from services.nimbus_export_details import ProjectIndex


class ExportDetailsTests(TestCase):
    def setUp(self):
        self.source = dict(order_number="ORD-2026-10001", business_id="012345678",
                           project_number="123", site_number="00042", features=[],
                           project_manager={"name": "מנהל בדיקה"})
        self.card = dict(order_number="ORD-2026-10002", business_id="12345678",
                         features=[{"sku": "HOT-000484"}], branch_name="branch",
                         items=[{"sku": "HOT-000054"}, {"sku": "HOT-000515"}],
                         created_at="2026-12-01T00:00:00Z", mail_to_fax_emails=[],
                         phone="0501234567")

    def test_only_unique_compatible_fields(self):
        other = dict(self.source, order_number="ORD-2026-10003", project_number="789", site_number="99")
        index = ProjectIndex([self.source, other])
        self.assertEqual(index.for_export(self.card), self.card)
        for change, expected in [({"site_number": "99"}, "789"), ({"project_number": "123"}, "123")]:
            self.assertEqual(index.for_export(dict(self.card, **change))["project_number"], expected)
        index = ProjectIndex([self.source])
        for change in ({"business_id": ""}, {"business_id": "999999999"}, {"status": "draft"},
                       {"project_number": "456"}, {"site_number": "43"}):
            card = dict(self.card, **change)
            self.assertEqual(index.for_export(card), card)
        self.assertNotIn("site_number", ProjectIndex([self.source, dict(other, project_number="123")])
                         .for_export(self.card))

    def test_new_rows_and_no_mutation(self):
        cards = [self.card, self.source]
        row = studio.recording_candidates(cards)[0][1]
        self.assertEqual((row[3], row[5], row[13]), ("123", "מנהל בדיקה", "00042"))
        for skus in (bot.BOT_SKUS, bot.HUMAN_SKUS):
            row = bot.service_orders(cards, skus)["10002"]
            self.assertEqual((row[3], row[5], row[8]), ("123", "מנהל בדיקה", "00042"))
        row = next(fax.export_rows({"card": self.card}, datetime.now(), ProjectIndex(cards)))
        self.assertEqual((row[3], row[5], row[17]), ("123", "מנהל בדיקה", "00042"))
        self.assertNotIn("project_number", self.card)
        self.assertNotIn("site_number", self.card)

    def test_studio_status_and_done_precedence(self):
        card = forms.customer_card_from_record({"payload": {
            "order": {"order_number": self.card["order_number"], "project_number": "123"},
            "customer": {"business_id": self.card["business_id"]},
            "order_items": [{"sku": sku} for sku in sorted(forms.RECORDING_OPENING_SKUS)],
        }})
        card["features"][0]["completed"] = True
        row = ["012345678", "", "123", "10002", "", "", "", "בוצע"]
        self.assertEqual(studio.studio_status(card, [row]), "ממתין להטמע")
        self.assertEqual(studio.studio_status(card, [row, row]), "")
        self.assertEqual(studio.studio_status(card, [row[:2] + ["456"] + row[3:]]), "")
        self.assertEqual(studio.studio_status(card, [row[:-1] + ["נשלחה הודעה"]]), "נשלחה הודעה")
        with patch.object(app, "get_nimbus_customer_card", return_value=card), \
                patch.object(app, "STUDIO_STATUS_CACHE", {}), patch.object(app, "get_gspread_client") as client:
            sheet = client.return_value.open_by_key.return_value.worksheet.return_value
            sheet.get.return_value = [["", "", "", "מס הזמנה נימבוס", "", "", "", "סטטוס"], row]
            with app.app.test_request_context("/nimbus-360-central/customer/" + card["order_number"]):
                app.session.update(logged_in=True, access_level="read_only")
                html = app.app.make_response(app.app.dispatch_request()).get_data(as_text=True)
            self.assertEqual(html.count(">ממתין להטמע</span>"), len(forms.RECORDING_OPENING_SKUS) - 1)
            self.assertIn(">בוצע</span>", html)

    def test_night_skips_deleted_and_cancelled_rows_without_blocking_new_orders(self):
        book, sheet = Mock(), Mock(id=1)
        sheet.get.return_value = []
        book.fetch_sheet_metadata.return_value = {"developerMetadata": [
            {"metadataId": studio.order_metadata_id("1")}]}
        book.worksheet.return_value.get.return_value = [
            ["", "מס הזמנה נימבוס", "סטטוס", "מקור גיליון"], ["", "2", "", "- אולפן"]]
        rows = [(key, ["", "", "", "123", key]) for key in ("1", "2", "3")]
        self.assertEqual(studio.append_missing(book, sheet, rows, {}), 1)
        request = book.batch_update.call_args.args[0]["requests"][-1]
        self.assertEqual(request["appendCells"]["rows"][0]["values"][4]["userEnteredValue"]["stringValue"], "3")
