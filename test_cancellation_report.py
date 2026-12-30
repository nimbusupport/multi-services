import unittest
from unittest.mock import patch
from datetime import date, datetime

import app
from services.cancellation_report import build_report, AGENT_HEADERS


class CardCancellationTests(unittest.TestCase):
    header = ["מס פרויקט הוט", "מס הזמנה נימבוס", "סטטוס", "מקור גיליון", "סיבת ביטול", "תאריך ביטול"]
    card = {"order_number": "ORD-2026-91517", "project_number": "50123", "items": [], "features": [
        {"sku": "HOT-000515"}, {"sku": "HOT-000054"}, {"sku": "HOT-000055", "completed": True},
    ]}

    @patch.dict(app.CARD_CANCELLATIONS_CACHE, clear=True)
    @patch("app.get_gspread_client")
    def test_card_status_by_service(self, client):
        sheet = client.return_value.open_by_key.return_value.worksheet.return_value
        sheet.get.return_value = [
            self.header,
            ["50123", "91517", "לא מעוניין", app.BOT_SHEET_NAME, "ביטול מיידי לפי סטטוס", "29/12/2026 15:29"],
            ["50123", "091517", "ישן", app.BOT_SHEET_NAME, "", "28/12/2026"],
            ["50124", "91517", "שגוי", app.HUMAN_SERVICE_SHEET_NAME],
            ["50123", "ORD-2025-91517", "שגוי", app.HUMAN_SERVICE_SHEET_NAME],
            ["50123", "91518", "שגוי", app.HUMAN_SERVICE_SHEET_NAME],
        ]
        cancellations = app.customer_cancellations(self.card)
        self.assertEqual(app.customer_cancellations(self.card), cancellations)
        sheet.get.assert_called_once_with("C:H")
        with app.app.test_request_context("/"):
            html = app.render_template("nimbus_360_customer.html", card=self.card,
                                       cancellations=cancellations, recording_skus=set(),
                                       whatsapp_number=app.nimbus_forms.whatsapp_number)
        self.assertEqual(html.count('is-cancelled">בוטל'), 1)
        for value in ("לא מעוניין", "ביטול מיידי לפי סטטוס", "29/12/2026 15:29", ">ממתין</span>", ">בוצע</span>"):
            self.assertIn(value, html)
        self.assertNotIn("שגוי", html)

    @patch.dict(app.CARD_CANCELLATIONS_CACHE, clear=True)
    @patch("app.get_gspread_client", side_effect=RuntimeError)
    def test_sheet_failure_does_not_block_card(self, client):
        self.assertEqual(app.customer_cancellations(self.card), {})
        self.assertEqual(app.customer_cancellations({"features": [{"sku": "HOT-000515", "completed": True}]}), {})
        client.assert_called_once()


class ReportTests(unittest.TestCase):
    def setUp(self):
        clock = patch("services.cancellation_report.cancellation_today", return_value=date(2026, 2, 1))
        self.today = clock.start()
        self.addCleanup(clock.stop)
        self.client = app.app.test_client()
        self.login(["feature_cancellations"])

    def login(self, pages, role="user", access="read_write"):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="manager@example.com", role=role,
                           allowed_pages=pages, access_level=access)

    def test_agent_aliases_in_report_and_excel(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from services.cancellation_report import report_excel
        headers = [""] * 14
        headers[3], headers[5], headers[7], headers[13] = "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול", 'מת"ל'
        aliases = [" NIR.Cohen@hot.net.il ", "nir.cohen@hot.net.i", "כהן, ניר", "ניר כהן",
                   "Avi.Josef@hot.net.il", "other@example.com", ""]
        rows = [["לקוח", "", "9", "123", "", "SMS"] + ["", "01/02/2026"] + [""] * 5 + [name] for name in aliases]
        report = build_report([headers, *rows], [], [AGENT_HEADERS, ["123", "9", "Ariel.Vashdi@hot.net.il"]])
        expected = ["ניר כהן"] * 4 + ["אבי יוסף", "אריאל ושדי", "אריאל ושדי"]
        self.assertEqual([r["cells"][13] for r in report["rows"]], expected)
        sheet = load_workbook(BytesIO(report_excel(report, ""))).active
        self.assertEqual([c.value for c in sheet["N"][1:]], expected)

    def test_rolling_export_clips_month_and_preserves_history(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from services.cancellation_report import report_excel

        self.today.return_value = date(2028, 5, 31)
        headers = [""] * 14
        headers[3], headers[5], headers[7], headers[13] = "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול", 'מת"ל'
        dates = ["28/02/2028 23:59", "29/02/2028 2:11:47", "31/05/2028 23:59", "01/06/2028", "", "bad"]
        report = build_report([headers] + [["לקוח"] + [""] * 6 + [v] for v in dates], [], [])
        for month, expected in [("", [r"31\05\2028", r"29\02\2028"]), ("2028-02", [r"29\02\2028"])]:
            sheet = load_workbook(BytesIO(report_excel(report, month))).active
            self.assertEqual([c.value for c in sheet["H"][1:]], expected)
        self.assertEqual(len(report["rows"]), 6)
        self.assertEqual(report["rows"][2]["cells"][7], "29/02/2028 02:11")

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

    @patch("app.send_plain_email")
    @patch("app.get_gspread_client")
    @patch("services.cancellation_report.load_report")
    def test_send_report(self, load, client, send):
        from io import BytesIO
        from openpyxl import load_workbook
        headers = [""] * 14
        headers[3], headers[5], headers[7], headers[13] = "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול", 'מת"ל'
        row = ["לקוח", "", "9", "123", "", "SMS", "", "12/01/2026", "", "", "", "=note", "", "30/12/23"]
        other = row.copy()
        other[7], other[3] = "01/02/2026", "456"
        load.return_value = build_report([headers, row, other], [], [AGENT_HEADERS, ["123","9","sales@example.com"]])
        path = "/feature-cancellations-send"
        data = dict(email="user@example.com", month="2026-01")
        for bad in [dict(month="2026-13"), dict(email="x,y@example.com"), dict(email="bad")]:
            self.assertEqual(self.client.post(path, json={**data, **bad}).status_code, 400)
        self.login(["features_report"])
        self.assertEqual(self.client.post(path, json=data).status_code, 403)
        self.login(["feature_cancellations"], access="read_only")
        self.assertEqual(self.client.post(path, json=data).status_code, 403)
        send.assert_not_called()
        self.login(["feature_cancellations"])
        for old in ("2025-10", "2026-03"):
            response = self.client.post(path, json={**data, "month": old})
            self.assertEqual(response.status_code, 400)
            self.assertIn("שלושת החודשים", response.json["message"])
        send.assert_not_called()
        for month, count in [("2026-01", 1), ("", 2)]:
            response = self.client.post(path, json={**data, "month":month})
            self.assertTrue(response.json["ok"])
            self.assertEqual(send.call_args.args[0], data["email"])
            attachment = send.call_args.kwargs["attachments"][0]
            sheet = load_workbook(BytesIO(attachment["content"])).active
            self.assertEqual(sheet.max_row, count+1)
            self.assertEqual(sheet.cell(count+1, 8).value, r"12\01\2026")
            self.assertEqual(sheet["L1"].value, "הערות")
            self.assertEqual(sheet["L2"].data_type, "s")
            self.assertEqual(sheet["L2"].value, "=note")
            self.assertEqual(sheet.cell(count+1,14).value, "sales@example.com")
            if not month:
                self.assertIsNone(sheet["N2"].value)
        send.side_effect = RuntimeError()
        self.assertEqual(self.client.post(path, json=data).status_code, 502)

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
