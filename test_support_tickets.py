import importlib
import copy
import csv
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
from datetime import datetime
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo


class SupportTicketsTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install_import_stubs()
        os.environ["SECRET_KEY"] = "test-secret-key"
        os.environ["APP_ENV"] = "testing"
        os.environ["FIREBERRY_TOKENID"] = "token"
        os.environ["CRM_URL"] = "https://crm.example"
        os.environ["SMS_URL"] = "https://sms.example"
        os.environ["SMS_TOKEN"] = "sms-token"
        os.environ["APP_PASSWORD"] = "secret123"
        import app as app_module

        cls.app_module = importlib.reload(app_module)

    @staticmethod
    def install_import_stubs():
        if "gspread" not in sys.modules:
            gspread = types.ModuleType("gspread")
            gspread.exceptions = types.ModuleType("gspread.exceptions")
            gspread.exceptions.APIError = type("APIError", (Exception,), {})
            gspread.exceptions.WorksheetNotFound = type("WorksheetNotFound", (Exception,), {})
            sys.modules["gspread.exceptions"] = gspread.exceptions
            gspread.authorize = lambda creds: object()
            sys.modules["gspread"] = gspread

        if "pandas" not in sys.modules:
            pandas = types.ModuleType("pandas")
            pandas.DataFrame = object
            sys.modules["pandas"] = pandas

        if "google" not in sys.modules:
            sys.modules["google"] = types.ModuleType("google")

        if "google.auth" not in sys.modules:
            sys.modules["google.auth"] = types.ModuleType("google.auth")

        if "google.auth.exceptions" not in sys.modules:
            exceptions = types.ModuleType("google.auth.exceptions")
            exceptions.RefreshError = RuntimeError
            sys.modules["google.auth.exceptions"] = exceptions

        if "google.auth.transport" not in sys.modules:
            sys.modules["google.auth.transport"] = types.ModuleType("google.auth.transport")

        if "google.auth.transport.requests" not in sys.modules:
            requests_module = types.ModuleType("google.auth.transport.requests")
            requests_module.Request = object
            sys.modules["google.auth.transport.requests"] = requests_module

        if "google.oauth2" not in sys.modules:
            sys.modules["google.oauth2"] = types.ModuleType("google.oauth2")

        if "google.oauth2.service_account" not in sys.modules:
            service_account = types.ModuleType("google.oauth2.service_account")

            class FakeCredentials:
                @classmethod
                def from_service_account_info(cls, info, scopes=None):
                    return cls()

                def refresh(self, request):
                    return None

            service_account.Credentials = FakeCredentials
            sys.modules["google.oauth2.service_account"] = service_account

        if "googleapiclient" not in sys.modules:
            sys.modules["googleapiclient"] = types.ModuleType("googleapiclient")

        if "googleapiclient.discovery" not in sys.modules:
            discovery = types.ModuleType("googleapiclient.discovery")
            discovery.build = lambda *args, **kwargs: object()
            sys.modules["googleapiclient.discovery"] = discovery

        if "googleapiclient.http" not in sys.modules:
            http = types.ModuleType("googleapiclient.http")
            http.MediaIoBaseDownload = object
            sys.modules["googleapiclient.http"] = http

        if "bidi" not in sys.modules:
            sys.modules["bidi"] = types.ModuleType("bidi")

        if "bidi.algorithm" not in sys.modules:
            bidi_algorithm = types.ModuleType("bidi.algorithm")
            bidi_algorithm.get_display = lambda value: value
            sys.modules["bidi.algorithm"] = bidi_algorithm

        if "reportlab" not in sys.modules:
            sys.modules["reportlab"] = types.ModuleType("reportlab")

        if "reportlab.lib" not in sys.modules:
            sys.modules["reportlab.lib"] = types.ModuleType("reportlab.lib")

        if "reportlab.lib.colors" not in sys.modules:
            colors = types.ModuleType("reportlab.lib.colors")
            colors.HexColor = lambda value: value
            colors.whitesmoke = "whitesmoke"
            colors.black = "black"
            colors.white = "white"
            sys.modules["reportlab.lib.colors"] = colors

        if "reportlab.lib.enums" not in sys.modules:
            enums = types.ModuleType("reportlab.lib.enums")
            enums.TA_CENTER = 1
            enums.TA_LEFT = 0
            enums.TA_RIGHT = 2
            sys.modules["reportlab.lib.enums"] = enums

        if "reportlab.lib.pagesizes" not in sys.modules:
            pagesizes = types.ModuleType("reportlab.lib.pagesizes")
            pagesizes.A4 = (595, 842)
            sys.modules["reportlab.lib.pagesizes"] = pagesizes

        if "reportlab.lib.styles" not in sys.modules:
            styles = types.ModuleType("reportlab.lib.styles")

            class FakeParagraphStyle:
                def __init__(self, name, parent=None, **kwargs):
                    self.name = name
                    self.parent = parent
                    for key, value in kwargs.items():
                        setattr(self, key, value)

            styles.ParagraphStyle = FakeParagraphStyle
            styles.getSampleStyleSheet = lambda: {
                "Normal": FakeParagraphStyle("Normal"),
                "Heading1": FakeParagraphStyle("Heading1"),
                "BodyText": FakeParagraphStyle("BodyText"),
            }
            sys.modules["reportlab.lib.styles"] = styles

        if "reportlab.lib.units" not in sys.modules:
            units = types.ModuleType("reportlab.lib.units")
            units.mm = 1
            sys.modules["reportlab.lib.units"] = units

        if "reportlab.pdfbase" not in sys.modules:
            sys.modules["reportlab.pdfbase"] = types.ModuleType("reportlab.pdfbase")

        if "reportlab.pdfbase.pdfmetrics" not in sys.modules:
            pdfmetrics = types.ModuleType("reportlab.pdfbase.pdfmetrics")
            pdfmetrics.registerFont = lambda *args, **kwargs: None
            sys.modules["reportlab.pdfbase.pdfmetrics"] = pdfmetrics

        if "reportlab.pdfbase.ttfonts" not in sys.modules:
            ttfonts = types.ModuleType("reportlab.pdfbase.ttfonts")

            class FakeTTFont:
                def __init__(self, *args, **kwargs):
                    self.args = args
                    self.kwargs = kwargs

            ttfonts.TTFont = FakeTTFont
            sys.modules["reportlab.pdfbase.ttfonts"] = ttfonts

        if "reportlab.platypus" not in sys.modules:
            platypus = types.ModuleType("reportlab.platypus")
            platypus.Paragraph = lambda *args, **kwargs: ("Paragraph", args, kwargs)

            class FakeSimpleDocTemplate:
                def __init__(self, buffer, *args, **kwargs):
                    self.buffer = buffer
                    self.args = args
                    self.kwargs = kwargs

                def build(self, story, *args, **kwargs):
                    self.buffer.write(b"%PDF-FAKE")

            class FakeTable:
                def __init__(self, *args, **kwargs):
                    self.args = args
                    self.kwargs = kwargs
                    self.styles = []

                def setStyle(self, style):
                    self.styles.append(style)

            platypus.SimpleDocTemplate = FakeSimpleDocTemplate
            platypus.Spacer = lambda *args, **kwargs: ("Spacer", args, kwargs)
            platypus.Table = FakeTable
            platypus.TableStyle = lambda *args, **kwargs: ("TableStyle", args, kwargs)
            platypus.Image = lambda *args, **kwargs: ("Image", args, kwargs)
            sys.modules["reportlab.platypus"] = platypus

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.app = self.app_module.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.original_email_env = {
            name: os.environ.get(name)
            for name in [
                "RESEND_API_KEY",
                "RESEND_API_URL",
                "RESEND_FROM",
                "RESEND_KEY",
                "RESEND_TOKEN",
                "EMAIL_PROVIDER",
                "SMTP_HOST",
                "SMTP_PORT",
                "SMTP_USERNAME",
                "SMTP_PASSWORD",
                "SMTP_FROM",
                "SMTP_USE_TLS",
                "SMTP_USE_SSL",
                "PAIS_NOTIFICATION_FROM",
                "NASTIA_NOTIFICATION_FROM",
                "SUPPORT_APP_BASE_URL",
                "APP_BASE_URL",
                "TECHNICIAN_REMINDER_CRON_TOKEN",
                "CRON_SECRET",
            ]
        }
        for name in self.original_email_env:
            os.environ.pop(name, None)
        self.support_log_file = os.path.join(self.tempdir.name, "support.log")
        self.screens_dir = os.path.join(self.tempdir.name, "Screens")
        self.original_log = self.app_module.SUPPORT_LOG_FILE
        self.original_screens = self.app_module.SUPPORT_SCREEN_DIR
        self.original_supabase_url = self.app_module.SUPABASE_URL
        self.original_supabase_key = self.app_module.SUPABASE_KEY
        self.original_israel_now = self.app_module.israel_now
        self.original_get_gspread_client = self.app_module.get_gspread_client
        self.original_get_feature_report_counts = self.app_module.get_feature_report_counts
        self.original_get_feature_report_monthly_totals = self.app_module.get_feature_report_monthly_totals
        self.original_feature_report_services = copy.deepcopy(self.app_module.FEATURE_REPORT_SERVICES)
        self.original_send_nastia_ticket_email = self.app_module.send_nastia_ticket_email
        self.original_send_nastia_waiting_alert_email = self.app_module.send_nastia_waiting_alert_email
        self.original_send_nastia_cancellation_alert_email = self.app_module.send_nastia_cancellation_alert_email
        self.original_send_plain_email = self.app_module.send_plain_email
        self.original_build_hot_field_report_pdf = self.app_module.build_hot_field_report_pdf
        self.original_resend_api_key = self.app_module.RESEND_API_KEY
        self.original_resend_api_url = self.app_module.RESEND_API_URL
        self.original_resend_from = self.app_module.RESEND_FROM
        self.original_smtp_from = self.app_module.SMTP_FROM
        self.original_smtp_username = self.app_module.SMTP_USERNAME
        self.original_token_inforu = self.app_module.TOKEN_INFORU
        self.original_support_app_base_url = self.app_module.SUPPORT_APP_BASE_URL
        self.original_technician_reminder_cron_token = self.app_module.TECHNICIAN_REMINDER_CRON_TOKEN
        self.original_requests_post = self.app_module.requests.post
        self.original_inforu_log_dir = self.app_module.inforu_log_dir
        self.original_inforu_log_path = self.app_module.inforu_log_path
        self.original_pais_notification_from = self.app_module.PAIS_NOTIFICATION_FROM
        self.original_vercel = os.environ.get("VERCEL")
        self.app_module.SUPPORT_LOG_FILE = self.support_log_file
        self.app_module.SUPPORT_SCREEN_DIR = self.screens_dir
        self.app_module.SUPABASE_URL = ""
        self.app_module.SUPABASE_KEY = ""
        self.app_module.invalidate_feature_report_cache()
        self.seed_tickets()

    def tearDown(self):
        self.app_module.SUPPORT_LOG_FILE = self.original_log
        self.app_module.SUPPORT_SCREEN_DIR = self.original_screens
        self.app_module.SUPABASE_URL = self.original_supabase_url
        self.app_module.SUPABASE_KEY = self.original_supabase_key
        self.app_module.israel_now = self.original_israel_now
        self.app_module.get_gspread_client = self.original_get_gspread_client
        self.app_module.get_feature_report_counts = self.original_get_feature_report_counts
        self.app_module.get_feature_report_monthly_totals = self.original_get_feature_report_monthly_totals
        self.app_module.FEATURE_REPORT_SERVICES = copy.deepcopy(self.original_feature_report_services)
        self.app_module.invalidate_feature_report_cache()
        self.app_module.send_nastia_ticket_email = self.original_send_nastia_ticket_email
        self.app_module.send_nastia_waiting_alert_email = self.original_send_nastia_waiting_alert_email
        self.app_module.send_nastia_cancellation_alert_email = self.original_send_nastia_cancellation_alert_email
        self.app_module.send_plain_email = self.original_send_plain_email
        self.app_module.build_hot_field_report_pdf = self.original_build_hot_field_report_pdf
        self.app_module.RESEND_API_KEY = self.original_resend_api_key
        self.app_module.RESEND_API_URL = self.original_resend_api_url
        self.app_module.RESEND_FROM = self.original_resend_from
        self.app_module.SMTP_FROM = self.original_smtp_from
        self.app_module.SMTP_USERNAME = self.original_smtp_username
        self.app_module.TOKEN_INFORU = self.original_token_inforu
        self.app_module.SUPPORT_APP_BASE_URL = self.original_support_app_base_url
        self.app_module.TECHNICIAN_REMINDER_CRON_TOKEN = self.original_technician_reminder_cron_token
        self.app_module.requests.post = self.original_requests_post
        self.app_module.inforu_log_dir = self.original_inforu_log_dir
        self.app_module.inforu_log_path = self.original_inforu_log_path
        self.app_module.PAIS_NOTIFICATION_FROM = self.original_pais_notification_from
        for name, value in self.original_email_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        if self.original_vercel is None:
            os.environ.pop("VERCEL", None)
        else:
            os.environ["VERCEL"] = self.original_vercel
        self.tempdir.cleanup()

    def seed_tickets(self):
        os.makedirs(self.screens_dir, exist_ok=True)
        ticket_folder = os.path.join(self.screens_dir, "TicketID0001")
        os.makedirs(ticket_folder, exist_ok=True)
        attachment_path = os.path.join(ticket_folder, "example.jpg")
        with open(attachment_path, "wb") as handle:
            handle.write(b"jpg")

        tickets = [{
            "id": 1,
            "created_at": "2026-06-29T10:00:00+03:00",
            "created_at_display": "29/06/2026 10:00",
            "creator": "Admin",
            "ticket_type": "שאלה",
            "service_type": "מרכזייה",
            "domain": "example.com",
            "priority": "Medium",
            "description": "Test ticket",
            "solution": "",
            "status": "Waiting",
            "assigned_to": "",
            "attachments": [{
                "original_name": "example.jpg",
                "saved_name": "example.jpg",
                "folder": "TicketID0001",
                "url": "/support-ticket-attachment/TicketID0001/example.jpg",
            }],
            "updates": [],
        }]
        self.app_module.save_support_tickets(tickets)

    def login(self, username, password="secret123"):
        return self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=False,
        )

    def test_recordings_load_before_domain_requests(self):
        module = self.app_module
        with self.app.test_request_context("/recordings-data"), \
                patch.object(module, "register_service_activity"), \
                patch.object(module, "get_drive_service") as drive, \
                patch.object(module, "get_domain_from_crm") as crm, \
                patch.object(module, "_supabase_request") as lookup:
            module.session["logged_in"] = True
            drive.return_value.files.return_value.list.return_value.execute.return_value = {
                "files": [{"name": name} for name in ("09905.wav", "09905 second.wav", "09906.wav", "unknown.wav")]
            }
            rows = module.recordings_data().get_json()
            self.assertEqual([r["order_id"] for r in rows], ["09905", "09905", "09906", ""])
            self.assertEqual(rows[0]["lookup"], rows[1]["lookup"])
            self.assertFalse(rows[-1]["lookup"])
            crm.assert_not_called()
            lookup.assert_not_called()

        with self.client.session_transaction() as session:
            session.update(logged_in=True, role="admin", allowed_pages=["record"])
        path = "/recordings-domains"
        payload = dict(lookups=[r["lookup"] for r in rows[:3]], source="nimbus")
        with patch.object(module, "_supabase_request") as lookup, patch.object(module, "get_domain_from_crm") as crm:
            lookup.return_value.json.return_value = [
                {"order_suffix": "09905", "customer_domain": "6658", "domain_number": "1000"}]
            response = self.client.post(path, json=payload)
            self.assertEqual(response.get_json().get("09905"), "6658")
            crm.assert_not_called()
            self.assertEqual(lookup.call_count, 1)
            lookup.side_effect = RuntimeError("unavailable")
            self.assertEqual(self.client.post(path, json=payload).status_code, 502)
            payload.update(source="crm", lookups=[rows[2]["lookup"]])
            crm.return_value = "1234"
            self.assertEqual(self.client.post(path, json=payload).get_json(), {"09906": "1234"})
            self.assertEqual(crm.call_args.args, ("09906",))
            payload.update(lookups=["09905"])
            self.assertEqual(self.client.post(path, json=payload).status_code, 400)
            crm.assert_called_once()


    def test_admin_can_delete_ticket(self):
        self.login("admin@nimbusip.com")
        response = self.client.post("/support-tickets-delete", json={"ticket_id": 1})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        self.assertEqual(self.app_module.load_support_tickets(), [])
        self.assertFalse(os.path.exists(os.path.join(self.screens_dir, "TicketID0001")))

    def test_non_admin_cannot_delete_ticket(self):
        self.login("eugeni@nimbusip.com")
        response = self.client.post("/support-tickets-delete", json={"ticket_id": 1})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.get_json()["ok"])
        self.assertEqual(len(self.app_module.load_support_tickets()), 1)

    def test_admin_can_send_ticket_email_to_custom_address(self):
        captured = {}

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["from_address"] = from_address
            captured["html_body"] = html_body or ""

        self.app_module.send_plain_email = fake_send_plain_email
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-send-email",
            json={"ticket_id": 1, "email": "external@example.com"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["message"], "מייל נשלח בהצלחה")
        self.assertEqual(captured["to_address"], "external@example.com")
        self.assertIn("#0001", captured["subject"])
        self.assertIn("מספר קריאה: #0001", captured["body"])
        self.assertIn("<html", captured["html_body"])

    def test_dashboard_group_pages_are_available_after_login(self):
        self.login("admin@nimbusip.com")

        services_response = self.client.get("/dashboard-services")
        tickets_response = self.client.get("/dashboard-service-tickets")
        reports_response = self.client.get("/dashboard-reports")

        self.assertEqual(services_response.status_code, 200)
        self.assertEqual(tickets_response.status_code, 200)
        self.assertEqual(reports_response.status_code, 200)
        self.assertIn("שירותים".encode("utf-8"), services_response.data)
        self.assertIn("קריאות שירות".encode("utf-8"), tickets_response.data)
        self.assertIn("דוחות".encode("utf-8"), reports_response.data)

    def test_non_admin_cannot_send_ticket_email(self):
        self.login("eugeni@nimbusip.com")
        response = self.client.post(
            "/support-tickets-send-email",
            json={"ticket_id": 1, "email": "external@example.com"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.get_json()["ok"])

    def test_send_ticket_email_requires_valid_email(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-send-email",
            json={"ticket_id": 1, "email": "not-an-email"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["ok"])
        self.assertIn("כתובת מייל תקינה", response.get_json()["message"])

    def test_support_data_returns_only_requested_board(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-06-29T11:00:00+03:00",
            "created_at_display": "29/06/2026 11:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "Waiting",
            "assigned_to": "",
            "details": {
                "terminal_number": "1234",
                "address": "Test address",
                "customer_request": "Needs check",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=support")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["board_slug"], "support")

    def test_ticket_list_uses_last_edit_timestamp_after_update(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 10, 14, 35, tzinfo=ZoneInfo("Asia/Jerusalem"))

        self.login("admin@nimbusip.com")
        update_response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 1,
                "assigned_to": "ניר",
            },
        )

        self.assertEqual(update_response.status_code, 200)
        update_payload = update_response.get_json()
        self.assertEqual(update_payload["ticket"]["created_at_display"], "29/06/2026 10:00")
        self.assertEqual(update_payload["ticket"]["last_edited_at_display"], "10/07/2026 14:35")
        self.assertEqual(update_payload["ticket"]["list_timestamp_display"], "10/07/2026 14:35")

        data_response = self.client.get("/support-tickets-data?board=support")

        self.assertEqual(data_response.status_code, 200)
        ticket = data_response.get_json()["tickets"][0]
        self.assertEqual(ticket["created_at_display"], "29/06/2026 10:00")
        self.assertEqual(ticket["last_edited_at_display"], "10/07/2026 14:35")
        self.assertEqual(ticket["list_timestamp_display"], "10/07/2026 14:35")

    def test_ticket_list_uses_last_edit_timestamp_for_pais_detail_changes(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "5555",
                "address": "Test address",
                "customer_request": "Original request",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.app_module.israel_now = lambda: datetime(2026, 7, 11, 9, 20, tzinfo=ZoneInfo("Asia/Jerusalem"))

        self.login("admin@nimbusip.com")
        update_response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "details": {
                    "actions_taken": "Updated note",
                },
            },
        )

        self.assertEqual(update_response.status_code, 200)
        update_payload = update_response.get_json()
        self.assertEqual(update_payload["ticket"]["details"]["actions_taken"], "Updated note")
        self.assertEqual(update_payload["ticket"]["last_edited_at_display"], "11/07/2026 09:20")

        data_response = self.client.get("/support-tickets-data?board=pais")

        self.assertEqual(data_response.status_code, 200)
        ticket = next(item for item in data_response.get_json()["tickets"] if item["id"] == 2)
        self.assertEqual(ticket["created_at_display"], "08/07/2026 09:00")
        self.assertEqual(ticket["last_edited_at_display"], "11/07/2026 09:20")
        self.assertEqual(ticket["list_timestamp_display"], "11/07/2026 09:20")

    def _mock_feature_status_sheets(self, records, allocations=None):
        worksheets = {self.app_module.CGR_SHEET_NAME: [["number", "", "domain", "date", "used"]] + (allocations or [])}
        for config in self.app_module.FEATURE_STATUS_SERVICES:
            rows = [["header"] * 17]
            for business, customer, order, status, date_value in records.get(config["key"], []):
                row = [""] * 17
                for field, value in (("business_col", business), ("customer_col", customer),
                                     ("order_col", order), ("status_col", status), ("date_col", date_value)):
                    row[config[field] - 1] = value
                rows.append(row)
            worksheets[config["sheet"]] = rows
        spreadsheet = types.SimpleNamespace(worksheet=lambda name: types.SimpleNamespace(get_all_values=lambda: worksheets[name]))
        self.app_module.get_gspread_client = lambda: types.SimpleNamespace(open_by_key=lambda key: spreadsheet)
        return spreadsheet

    def test_features_status_sms_monthly_completions_match_category_report(self):
        allocations = [[f"050000{index:04}", "", f"domain-{index}", "11/05/2026", "TRUE"] for index in range(21)]
        allocations += [
            ["1", "", "unused", "11/05/2026", "FALSE"],
            ["2", "", "previous", "10/05/2026", "TRUE"],
            ["3", "", "undated", "", "TRUE"],
        ]
        spreadsheet = self._mock_feature_status_sheets({"sms": [
            ("Done one", "1", "101", "בוצע", "01/11/2026"),
            ("Done two", "2", "102", "בוצע", "02/11/2026"),
            ("Pending", "3", "103", "ממתין", "03/11/2026"),
        ]}, allocations)
        response = self.client.get("/features-status-data?month=2026-11")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        sms = next(service for service in payload["services"] if service["key"] == "sms")
        category_count = self.app_module.count_sheet_feature_by_month(
            self.app_module.FEATURE_REPORT_SERVICES["sms"], datetime(2026, 11, 1), datetime(2026, 11, 1), spreadsheet)
        self.assertEqual(sms["done_count"], category_count["2026-11"])
        self.assertEqual(sms["done_count"], 21)
        self.assertEqual(sms["waiting_count"], 1)
        self.assertEqual(sms["entry_count"], 22)
        self.assertEqual([entry["business_name"] for entry in sms["entries"]], ["Pending"])
        self.assertEqual(payload["visible_entry_count"], 1)
        self.assertEqual(len(payload["entries"]), 1)
        self.assertFalse(any(entry["sheet"] == self.app_module.CGR_SHEET_NAME for entry in payload["entries"]))
        done_counter = next(item for item in payload["status_counts"] if item["label"] == "בוצע")
        self.assertEqual(done_counter["count"], 21)
        completed_payload = self.client.get("/features-status-data?month=2026-11&status=בוצע").get_json()
        completed_sms = next(service for service in completed_payload["services"] if service["key"] == "sms")
        self.assertEqual(completed_sms["done_count"], 21)
        self.assertEqual(completed_sms["entries"], [])
        self.assertEqual(completed_payload["visible_entry_count"], 0)
        self.assertFalse(payload["all_months"])

    def test_features_status_identity_search_covers_all_months_and_services(self):
        records = {}
        for config in self.app_module.FEATURE_STATUS_SERVICES:
            records[config["key"]] = [
                ("Historical Business", "514684125", "12345", "בוצע", "2025-01-20"),
                ("Historical Business", "514684125", "12345", "ממתין", ""),
                ("Unrelated", "", "", "ממתין", "2026-11-01"),
            ]
        self._mock_feature_status_sheets(records)
        for query_type, query in (("customer_id", "051-4684125"), ("order_id", "0012345"),
                                  ("all", "Historical Business"), ("all", "514684125"), ("all", "12345")):
            with self.subTest(query_type=query_type, query=query):
                response = self.client.get("/features-status-data", query_string={
                    "month": "2026-11", "query_type": query_type, "query": query})
                self.assertEqual(response.status_code, 200)
                payload = response.get_json()
                self.assertTrue(payload["all_months"])
                self.assertEqual(payload["summary"]["total_entries"], 12)
                self.assertEqual(payload["summary"]["services_count"], 6)
                self.assertTrue(all(entry["business_name"] == "Historical Business" for entry in payload["entries"]))
        filtered = self.client.get("/features-status-data", query_string={
            "month": "2026-11", "query": "Historical Business", "status": "בוצע"}).get_json()
        self.assertEqual(filtered["summary"]["total_entries"], 6)
        monthly = self.client.get("/features-status-data?month=2026-11").get_json()
        self.assertFalse(monthly["all_months"])
        self.assertEqual(monthly["summary"]["total_entries"], 6)

    def test_features_status_lookup_aggregates_services_without_login(self):
        class FakeWorksheet:
            def __init__(self, rows):
                self.rows = rows

            def get_all_values(self):
                return self.rows

        class FakeSpreadsheet:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def worksheet(self, name):
                return FakeWorksheet(self.worksheets[name])

        class FakeGspreadClient:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def open_by_key(self, key):
                return FakeSpreadsheet(self.worksheets)

        worksheets = {
            self.app_module.SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", "כפילות"],
                ["Business One", "514684125", "", "", "", "", "", "בוצע"],
                ["Business One", "514684125", "", "", "", "", "", "בוצע"],
            ],
            self.app_module.RECORDING_OPENING_SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", "", "ממתין"],
            ],
            self.app_module.BOT_SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", "בוצע"],
            ],
            self.app_module.HUMAN_SERVICE_SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", "ממתין"],
            ],
            self.app_module.F2M_SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", ""],
                ["Business One", "514684125", "", "", "", "", "", "בוצע"],
            ],
            self.app_module.RECORDING_STORAGE_SHEET_NAME: [
                ["name", "id", "", "", "", "", "", "status"],
                ["Business One", "514684125", "", "", "", "", "", ""],
            ],
        }
        self.app_module.get_gspread_client = lambda: FakeGspreadClient(worksheets)

        response = self.client.get("/features-status-data?customer_id=051-4684125")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["customer_id"], "514684125")
        self.assertEqual(payload["found_count"], 6)
        self.assertEqual(payload["missing_count"], 0)
        self.assertEqual(payload["business_names"], ["Business One"])
        self.assertEqual(len(payload["services"]), 6)
        self.assertEqual(len(payload["services"][0]["entries"]), 1)
        self.assertEqual(payload["services"][0]["entries"][0]["status"], "בוצע")
        self.assertEqual(payload["services"][1]["entries"][0]["status"], "ממתין")
        self.assertEqual(len(payload["services"][4]["entries"]), 1)
        self.assertEqual(payload["services"][4]["entries"][0]["status"], "בוצע")
        self.assertEqual(payload["services"][5]["entries"][0]["status"], "לא הוגדר")

    def test_features_status_csv_export_respects_project_manager_filter(self):
        class FakeWorksheet:
            def __init__(self, rows):
                self.rows = rows

            def get_all_values(self):
                return self.rows

        class FakeSpreadsheet:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def worksheet(self, name):
                return FakeWorksheet(self.worksheets[name])

        class FakeGspreadClient:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def open_by_key(self, key):
                return FakeSpreadsheet(self.worksheets)

        def make_row(config, business_name, customer_id, order_id, project_manager, status, date_value):
            width = max(
                config.get("business_col", 1),
                config.get("customer_col", 1),
                config.get("order_col", 1),
                config.get("project_manager_col", 1),
                config.get("status_col", 1),
                config.get("date_col", 1),
                config.get("completed_date_col", 0),
            )
            row = [""] * width
            row[config["business_col"] - 1] = business_name
            row[config["customer_col"] - 1] = customer_id
            row[config["order_col"] - 1] = order_id
            row[config["project_manager_col"] - 1] = project_manager
            row[config["status_col"] - 1] = status
            row[config["date_col"] - 1] = date_value
            return row

        worksheets = {}
        for config in self.app_module.FEATURE_STATUS_SERVICES:
            width = max(
                config.get("business_col", 1),
                config.get("customer_col", 1),
                config.get("order_col", 1),
                config.get("project_manager_col", 1),
                config.get("status_col", 1),
                config.get("date_col", 1),
                config.get("completed_date_col", 0),
            )
            header = [f"col{i}" for i in range(1, width + 1)]
            date_value = "05/07/2026" if config.get("date_order") == "dmy" else "07/05/2026"
            rows = [header]
            if config["key"] in {"sms", "bot"}:
                rows.append(make_row(config, f"Match {config['key']}", "514684125", f"ORD-{config['key']}", "מעין כהן", "בוצע", date_value))
            rows.append(make_row(config, f"Other {config['key']}", "999999999", f"OTHER-{config['key']}", "נויה נריה", "ממתין", date_value))
            worksheets[config["sheet"]] = rows

        self.app_module.get_gspread_client = lambda: FakeGspreadClient(worksheets)

        response = self.client.get("/features-status-export?month=2026-07&query_type=project_manager&query=מעין כהן&format=csv")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertIn("features-status-2026-07.csv", response.headers["Content-Disposition"])
        payload = response.data.decode("utf-8-sig")
        self.assertIn("Match sms", payload)
        self.assertIn("Match bot", payload)
        self.assertIn("מעין כהן", payload)
        self.assertNotIn("Other sms", payload)
        self.assertNotIn("Other bot", payload)

    def test_features_status_pdf_export_downloads_attachment(self):
        class FakeWorksheet:
            def __init__(self, rows):
                self.rows = rows

            def get_all_values(self):
                return self.rows

        class FakeSpreadsheet:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def worksheet(self, name):
                return FakeWorksheet(self.worksheets[name])

        class FakeGspreadClient:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def open_by_key(self, key):
                return FakeSpreadsheet(self.worksheets)

        def make_row(config, business_name, customer_id, order_id, project_manager, status, date_value):
            width = max(
                config.get("business_col", 1),
                config.get("customer_col", 1),
                config.get("order_col", 1),
                config.get("project_manager_col", 1),
                config.get("status_col", 1),
                config.get("date_col", 1),
                config.get("completed_date_col", 0),
            )
            row = [""] * width
            row[config["business_col"] - 1] = business_name
            row[config["customer_col"] - 1] = customer_id
            row[config["order_col"] - 1] = order_id
            row[config["project_manager_col"] - 1] = project_manager
            row[config["status_col"] - 1] = status
            row[config["date_col"] - 1] = date_value
            return row

        worksheets = {}
        for config in self.app_module.FEATURE_STATUS_SERVICES:
            width = max(
                config.get("business_col", 1),
                config.get("customer_col", 1),
                config.get("order_col", 1),
                config.get("project_manager_col", 1),
                config.get("status_col", 1),
                config.get("date_col", 1),
                config.get("completed_date_col", 0),
            )
            header = [f"col{i}" for i in range(1, width + 1)]
            date_value = "05/07/2026" if config.get("date_order") == "dmy" else "07/05/2026"
            worksheets[config["sheet"]] = [
                header,
                make_row(config, f"PDF {config['key']}", "514684125", f"PDF-{config['key']}", "מעין כהן", "בוצע", date_value),
            ]

        self.app_module.get_gspread_client = lambda: FakeGspreadClient(worksheets)

        response = self.client.get("/features-status-export?month=2026-07&query_type=project_manager&query=מעין כהן&format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
        self.assertIn("features-status-2026-07.pdf", response.headers["Content-Disposition"])
        self.assertTrue(response.data.startswith(b"%PDF"))

    def test_recording_storage_data_excludes_not_interested_customers(self):
        class FakeWorksheet:
            def __init__(self, rows):
                self.rows = rows

            def get(self, cell_range):
                return self.rows

        class FakeSpreadsheet:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def worksheet(self, name):
                return FakeWorksheet(self.worksheets[name])

        class FakeGspreadClient:
            def __init__(self, worksheets):
                self.worksheets = worksheets

            def open_by_key(self, key):
                return FakeSpreadsheet(self.worksheets)

        worksheets = {
            "שלוחות מוקלטות": [],
            self.app_module.RECORDING_STORAGE_SHEET_NAME: [
                ["name", "id", "", "", "order_id", "", "", "status", "", "storage_size"],
                ["Active Customer", "123", "", "", "1001", "", "01/12/2026", "ממתין", "", "50GB"],
                ["Ignore Customer", "456", "", "", "1002", "", "01/12/2026", "לא מעוניין", "", "100GB"],
                ["Done Customer", "789", "", "", "1003", "", "01/12/2026", "בוצע", "", "200GB"],
            ],
        }
        self.app_module.get_gspread_client = lambda: FakeGspreadClient(worksheets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/recording-storage-data")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(len(payload["customers"]), 1)
        self.assertEqual(payload["customers"][0]["name"], "Active Customer")
        self.assertEqual(payload["customers"][0]["status"], "ממתין")

    def test_can_create_pais_ticket_without_description_solution(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "pais",
                "terminal_number": "7788",
                "address": "רחוב הבדיקה 5",
                "static_ip": "10.0.0.8",
                "altura": "כן",
                "look_back": "24h",
                "contact_name": "דני",
                "contact_phone": "0501234567",
                "customer_request": "מסוף לא מגיב",
                "actions_taken": "בוצע איפוס",
                "assigned_to": "זורה",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["board_slug"], "pais")
        self.assertEqual(payload["ticket"]["assigned_to"], "זורה")
        self.assertEqual(payload["ticket"]["details"]["terminal_number"], "7788")
        self.assertEqual(payload["ticket"]["status"], "ממתין")
        self.assertEqual(payload["ticket"]["description"], "")
        self.assertEqual(payload["ticket"]["solution"], "")

    def test_can_create_hot_kiryot_ticket_from_mail_fields(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "hot-kiryot",
                "opened_at": "14:12 08.09",
                "call_number": "275749117",
                "opened_by": "רוני",
                "customer_id": "510571870",
                "customer_name": "חיים",
                "line_code": "887585-25018021",
                "address": "האופה 1, נתניה",
                "on_site_contact": "חיים 0524443593",
                "technical_contact": "",
                "availability_hours": "8:00-17:00",
                "remote_checks": "בדיקות של מוקד נימבוס מול הלקוח",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות של מוקד נימבוס מול הלקוח",
                "equipment_type": "-אינטרקום?",
                "service_agreement": "",
                "technical_notes": "",
                "assigned_to": "גולן",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["board_slug"], "hot-kiryot")
        self.assertEqual(payload["ticket"]["service_type"], "הוט קריאות")
        self.assertEqual(payload["ticket"]["status"], "ממתין")
        self.assertEqual(payload["ticket"]["assigned_to"], "גולן")
        self.assertEqual(payload["ticket"]["details"]["call_number"], "275749117")
        self.assertEqual(payload["ticket"]["details"]["customer_name"], "חיים")
        self.assertEqual(payload["ticket"]["details"]["issue_summary"], "PANCODE לא עובד")

    def test_supabase_hot_ticket_creation_upserts_board_before_ticket_insert(self):
        calls = []
        original_request = self.app_module._supabase_request
        self.app_module.SUPABASE_URL = "https://supabase.example"
        self.app_module.SUPABASE_KEY = "service-key"

        def fake_supabase_request(method, path, *, params=None, json_body=None, prefer=None):
            calls.append({
                "method": method,
                "path": path,
                "params": params,
                "json_body": json_body,
                "prefer": prefer,
            })

            class FakeResponse:
                def __init__(self, payload):
                    self._payload = payload

                def json(self):
                    return self._payload

            if path == "ticket_boards":
                return FakeResponse([])
            if path == "support_tickets":
                return FakeResponse([{
                    "id": 22,
                    "board_slug": "hot-kiryot",
                    "created_at": "2026-07-08T09:00:00+03:00",
                    "created_at_display": "08/07/2026 09:00",
                    "creator": "Admin",
                    "ticket_type": "שירות",
                    "service_type": "הוט קריאות",
                    "domain": "",
                    "priority": "Medium",
                    "description": "",
                    "solution": "",
                    "status": "ממתין",
                    "assigned_to": "גולן",
                    "details": {
                        "call_number": "275749117",
                        "customer_name": "חיים",
                        "address": "האופה 1, נתניה",
                        "issue_summary": "PANCODE לא עובד",
                    },
                }])
            raise AssertionError(f"Unexpected Supabase path: {path}")

        self.app_module._supabase_request = fake_supabase_request
        try:
            ticket = self.app_module.create_support_ticket_record({
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "board_slug": "hot-kiryot",
                "ticket_type": "שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין",
                "assigned_to": "גולן",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "האופה 1, נתניה",
                    "issue_summary": "PANCODE לא עובד",
                },
            })
        finally:
            self.app_module._supabase_request = original_request

        self.assertEqual(ticket["board_slug"], "hot-kiryot")
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(calls[0]["path"], "ticket_boards")
        self.assertEqual(calls[0]["json_body"][0]["slug"], "hot-kiryot")
        self.assertEqual(calls[1]["path"], "support_tickets")

    def test_read_only_ticket_user_can_view_attachment_for_allowed_ticket_page(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "viewer@example.com"
            session["role"] = "user"
            session["allowed_pages"] = ["pais_tickets"]
            session["access_level"] = self.app_module.ACCESS_LEVEL_READ_ONLY

        tickets = self.app_module.load_support_tickets()
        tickets[0]["board_slug"] = "pais"
        self.app_module.save_support_tickets(tickets)

        response = self.client.get("/support-ticket-attachment/TicketID0001/example.jpg", follow_redirects=False)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"jpg")

    def test_read_only_ticket_user_cannot_view_attachment_for_disallowed_ticket_page(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "viewer@example.com"
            session["role"] = "user"
            session["allowed_pages"] = ["pais_tickets"]
            session["access_level"] = self.app_module.ACCESS_LEVEL_READ_ONLY

        response = self.client.get("/support-ticket-attachment/TicketID0001/example.jpg", follow_redirects=False)

        self.assertEqual(response.status_code, 403)
        payload = response.get_json()
        self.assertEqual(payload["code"], "access_denied")

    def test_support_tickets_data_still_loads_when_supabase_attachment_queries_fail(self):
        original_request = self.app_module._supabase_request
        self.app_module.SUPABASE_URL = "https://supabase.example"
        self.app_module.SUPABASE_KEY = "service-key"

        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def json(self):
                return self._payload

        def fake_supabase_request(method, path, *, params=None, json_body=None, prefer=None):
            if path == "support_tickets":
                return FakeResponse([{
                    "id": 22,
                    "board_slug": "pais",
                    "created_at": "2026-07-08T09:00:00+03:00",
                    "created_at_display": "08/07/2026 09:00",
                    "creator": "Admin",
                    "ticket_type": "שירות",
                    "service_type": "מפעל הפיס",
                    "domain": "",
                    "priority": "Medium",
                    "description": "",
                    "solution": "",
                    "status": "ממתין",
                    "assigned_to": "",
                    "details": {
                        "terminal_number": "603884",
                        "address": "בדיקה 6",
                    },
                }])
            if path in {"ticket_attachments", "ticket_updates"}:
                raise RuntimeError(f"{path} unavailable")
            raise AssertionError(f"Unexpected Supabase path: {path}")

        self.app_module._supabase_request = fake_supabase_request
        self.login("admin@nimbusip.com")
        try:
            response = self.client.get("/support-tickets-data?board=pais")
        finally:
            self.app_module._supabase_request = original_request

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["id"], 22)
        self.assertEqual(payload["tickets"][0]["attachments"], [])
        self.assertEqual(payload["tickets"][0]["updates"], [])

    def test_can_create_ticket_with_image_and_pdf_attachments(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "support",
                "ticket_type": "תקלה",
                "service_type": "מצלמות",
                "priority": "Medium",
                "assigned_to": "ניר",
                "description": "Need image evidence",
                "solution": "",
                "attachments": [
                    (io.BytesIO(b"image-one"), "first.jpg"),
                    (io.BytesIO(b"image-two"), "second.png"),
                    (io.BytesIO(b"%PDF-1.4\n%%EOF"), "report.PDF"),
                ],
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["ticket"]["attachments"]), 3)

        ticket_folder = os.path.join(self.screens_dir, "TicketID0002")
        self.assertTrue(os.path.isdir(ticket_folder))
        self.assertEqual(len(os.listdir(ticket_folder)), 3)

    def test_can_add_image_and_pdf_attachments_to_existing_ticket(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-attachments",
            data={
                "ticket_id": "1",
                "attachments": [
                    (io.BytesIO(b"image-three"), "third.jpg"),
                    (io.BytesIO(b"image-four"), "fourth.png"),
                    (io.BytesIO(b"%PDF-1.4\n%%EOF"), "report.pdf"),
                ],
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["ticket"]["attachments"]), 4)

        ticket_folder = os.path.join(self.screens_dir, "TicketID0001")
        self.assertTrue(os.path.isdir(ticket_folder))
        self.assertEqual(len(os.listdir(ticket_folder)), 4)

        attachment = payload["ticket"]["attachments"][-1]
        download = self.client.get(attachment["url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.mimetype, "application/pdf")
        self.assertEqual(download.data, b"%PDF-1.4\n%%EOF")
        download.close()

    def test_ticket_attachment_rejects_unsupported_file_type(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-attachments",
            data={
                "ticket_id": "1",
                "attachments": (io.BytesIO(b"unsupported"), "script.exe"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("PDF", response.get_json()["message"])

    def test_can_delete_image_attachment_from_existing_ticket(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-attachment-delete",
            json={
                "ticket_id": "1",
                "folder": "TicketID0001",
                "saved_name": "example.jpg",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["ticket"]["attachments"]), 0)

        ticket_folder = os.path.join(self.screens_dir, "TicketID0001")
        self.assertFalse(os.path.exists(os.path.join(ticket_folder, "example.jpg")))

    def test_pais_coordination_status_change_sends_waiting_alert_to_nastya(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "customer_request": "לקוח מבקש תיאום",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_waiting_alert_email = lambda ticket: sent_tickets.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "ממתין לתאום",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "ממתין לתאום")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)

    def test_extended_assignee_list_is_available(self):
        self.assertIn("איציק", self.app_module.SUPPORT_USERS)
        self.assertIn("זורה", self.app_module.SUPPORT_USERS)
        self.assertIn("מוסטפה.א", self.app_module.SUPPORT_USERS)
        self.assertIn("מוסטפה.ח", self.app_module.SUPPORT_USERS)
        self.assertIn("נסטיה", self.app_module.SUPPORT_USERS)
        self.assertIn("ממתין לתאום", self.app_module.PAIS_STATUSES)
        self.assertIn("אין מענה", self.app_module.PAIS_STATUSES)

    def test_assignment_lists_exclude_nastia(self):
        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertNotIn("נסטיה", payload["users"])

    def test_nastia_queue_returns_coordination_tickets(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "6001",
                    "address": "Coordination address",
                    "customer_request": "R4",
                    "actions_taken": "",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "גולן",
                "details": {
                    "terminal_number": "6002",
                    "address": "Regular address",
                    "customer_request": "R5",
                    "actions_taken": "",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&queue=nastia")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["terminal_number"], "6001")

    def test_nastia_queue_includes_hot_coordination_tickets(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "hot-kiryot",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "הוט קריות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "ניר",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "Hot coordination address",
                    "issue_summary": "PANCODE לא עובד",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&queue=nastia")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["board_slug"], "hot-kiryot")
        self.assertEqual(payload["tickets"][0]["details"]["call_number"], "275749117")

    def test_nastia_queue_prioritizes_waiting_tickets_at_top(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "6001",
                    "address": "Waiting address",
                    "customer_request": "R4",
                    "actions_taken": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "גולן",
                "details": {
                    "terminal_number": "6002",
                    "address": "Scheduled address",
                    "customer_request": "R5",
                    "actions_taken": "",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&queue=nastia")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [2, 3])

    def test_nastia_queue_stats_include_waiting_counts_by_board(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "׳שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "6001",
                    "address": "Pais waiting",
                    "customer_request": "R4",
                    "actions_taken": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "hot-kiryot",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "׳שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "ניר",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "Hot waiting",
                    "issue_summary": "PANCODE לא עובד",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 4,
                "board_slug": "hot-kiryot",
                "created_at": "2026-07-08T11:00:00+03:00",
                "created_at_display": "08/07/2026 11:00",
                "creator": "Admin",
                "ticket_type": "׳שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "גולן",
                "details": {
                    "call_number": "275749118",
                    "customer_name": "לקוח",
                    "address": "Hot scheduled",
                    "issue_summary": "Issue",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&queue=nastia")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["stats"]["board_waiting"]["pais"], 1)
        self.assertEqual(payload["stats"]["board_waiting"]["hot-kiryot"], 1)

    def test_pais_report_includes_mustafa_workers_in_leaderboard(self):
        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-data?period=all")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        users = [item["user"] for item in payload["leaderboard"]]
        self.assertIn("מוסטפה.א", users)
        self.assertIn("מוסטפה.ח", users)

    def test_pais_report_can_filter_by_worker(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "2001",
                    "address": "A",
                    "customer_request": "R1",
                    "actions_taken": "A1",
                    "coordinated_worker": "מוסטפה.א",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "זורה",
                "details": {
                    "terminal_number": "2002",
                    "address": "B",
                    "customer_request": "R2",
                    "actions_taken": "A2",
                    "coordinated_worker": "מוסטפה.ח",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-data?period=all&worker=מוסטפה.א")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["worker"], "מוסטפה.א")
        self.assertEqual(payload["summary"]["total"], 1)
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["coordinated_worker"], "מוסטפה.א")
        active_users = [item["user"] for item in payload["leaderboard"] if item.get("active")]
        self.assertEqual(active_users, ["מוסטפה.א"])

    def test_support_tickets_stats_include_my_ticket_counter(self):
        tickets = [
            {
                "id": 2,
                "board_slug": "support",
                "created_at": "2026-10-12T18:04:00+03:00",
                "created_at_display": "12/10/2026 18:04",
                "creator": "Admin",
                "ticket_type": "תקלה",
                "service_type": "נימבוס",
                "domain": "callcenter",
                "priority": "High",
                "description": "בדיקה",
                "solution": "",
                "status": "ממתין",
                "assigned_to": "זורה תמיכה",
                "details": {},
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "support",
                "created_at": "2026-10-11T10:00:00+03:00",
                "created_at_display": "11/10/2026 10:00",
                "creator": "Admin",
                "ticket_type": "תקלה",
                "service_type": "נימבוס",
                "domain": "callcenter",
                "priority": "Medium",
                "description": "בדיקה נוספת",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {},
                "attachments": [],
                "updates": [],
            },
        ]
        normalized = [self.app_module.normalize_support_ticket(ticket) for ticket in tickets]

        stats = self.app_module.support_ticket_stats(normalized, "זורה תמיכה")

        self.assertEqual(stats["all"], 2)
        self.assertEqual(stats["my"], 1)
        self.assertEqual(stats["my_open"], 1)
        self.assertEqual(stats["my_open_ticket_ids"], [2])

    def test_support_tickets_data_can_filter_by_worker_owner(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {"terminal_number": "2001", "address": "A", "coordinated_worker": "מוסטפה.א"},
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "זורה",
                "details": {"terminal_number": "2002", "address": "B", "coordinated_worker": "מוסטפה.ח"},
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&worker=מוסטפה.א")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["coordinated_worker"], "מוסטפה.א")

    def test_pais_report_filters_by_status_and_date(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "2001",
                    "address": "A",
                    "customer_request": "R1",
                    "actions_taken": "A1",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-01T09:00:00+03:00",
                "created_at_display": "01/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין",
                "assigned_to": "גולן",
                "details": {
                    "terminal_number": "2002",
                    "address": "B",
                    "customer_request": "R2",
                    "actions_taken": "A2",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get(
            "/pais-tickets-report-data?period=daily&status=בוצע&date_from=2026-07-08&date_to=2026-07-08"
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["done"], 1)
        self.assertEqual(payload["summary"]["total"], 1)
        self.assertEqual(payload["leaderboard"][0]["user"], "ניר")
        self.assertEqual(payload["leaderboard"][0]["done"], 1)

    def test_pais_report_data_all_period_includes_previous_month_open_tickets(self):
        self.app_module.israel_now = lambda: datetime(2026, 10, 6, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-09-28T09:00:00+03:00",
                "created_at_display": "28/09/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתיאום",
                "assigned_to": "נסטיה",
                "details": {
                    "terminal_number": "3001",
                    "address": "C",
                    "customer_request": "R3",
                    "actions_taken": "A3",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-10-03T09:00:00+03:00",
                "created_at_display": "03/10/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "3002",
                    "address": "D",
                    "customer_request": "R4",
                    "actions_taken": "A4",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-data?period=all&status=%D7%9E%D7%9E%D7%AA%D7%99%D7%9F%20%D7%9C%D7%AA%D7%99%D7%90%D7%95%D7%9D")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["period"], "all")
        self.assertEqual(payload["summary"]["total"], 1)
        self.assertEqual(payload["summary"]["coordination"], 1)
        self.assertEqual(payload["tickets"][0]["details"]["terminal_number"], "3001")

    def test_pais_report_period_defaults_to_all_in_ticket_page(self):
        self.login("admin@nimbusip.com")

        response = self.client.get("/pais-tickets", follow_redirects=False)

        self.assertEqual(response.status_code, 200)
        self.assertIn('<option value="all" selected>כל התקופות</option>'.encode("utf-8"), response.data)

    def test_support_tickets_data_date_from_without_date_to_filters_until_today(self):
        self.app_module.israel_now = lambda: datetime(2026, 10, 15, 12, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "created_at": "2026-10-10T11:00:00+03:00",
                "created_at_display": "10/10/2026 11:00",
                "creator": "Admin",
                "ticket_type": "שאלה",
                "service_type": "מרכזייה",
                "domain": "inside.example",
                "priority": "Medium",
                "description": "Inside range",
                "solution": "",
                "status": "Waiting",
                "assigned_to": "",
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "created_at": "2026-10-20T11:00:00+03:00",
                "created_at_display": "20/10/2026 11:00",
                "creator": "Admin",
                "ticket_type": "שאלה",
                "service_type": "מרכזייה",
                "domain": "future.example",
                "priority": "Medium",
                "description": "Future ticket",
                "solution": "",
                "status": "Waiting",
                "assigned_to": "",
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=support&date_from=2026-10-01")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [2])

    def test_pais_report_date_from_without_date_to_filters_until_today(self):
        self.app_module.israel_now = lambda: datetime(2026, 10, 15, 12, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-10-10T11:00:00+03:00",
                "created_at_display": "10/10/2026 11:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {"terminal_number": "2001", "address": "A"},
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-10-20T11:00:00+03:00",
                "created_at_display": "20/10/2026 11:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {"terminal_number": "2002", "address": "B"},
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-data?date_from=2026-10-01")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [2])

    def test_pais_csv_export_contains_counter_and_total(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתאום",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "3001",
                "address": "C",
                "customer_request": "R3",
                "actions_taken": "A3",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-export?period=monthly&format=csv")

        self.assertEqual(response.status_code, 200)
        body = response.data.decode("utf-8-sig")
        self.assertIn("counter,terminal_number,address", body)
        self.assertIn("1,3001,C", body)
        self.assertIn("TOTAL,1,", body)

    def test_pais_pdf_export_downloads_attachment(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "׳©׳™׳¨׳•׳×",
            "service_type": self.app_module.TICKET_BOARD_DEFAULTS["pais"]["name"],
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "׳׳׳×׳™׳ ׳׳×׳׳•׳",
            "assigned_to": "׳ ׳¡׳˜׳™׳”",
            "details": {
                "terminal_number": "3001",
                "address": "C",
                "customer_request": "R3",
                "actions_taken": "A3",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-export?period=monthly&format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
        self.assertIn(".pdf", response.headers["Content-Disposition"])
        self.assertTrue(response.data.startswith(b"%PDF"))

    def test_pais_report_export_defaults_to_monthly_period(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "׳©׳™׳¨׳•׳×",
            "service_type": "׳׳₪׳¢׳ ׳”׳₪׳™׳¡",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "׳׳׳×׳™׳ ׳׳×׳׳•׳",
            "assigned_to": "׳ ׳¡׳˜׳™׳”",
            "details": {
                "terminal_number": "3001",
                "address": "C",
                "customer_request": "R3",
                "actions_taken": "A3",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-export?format=csv")

        self.assertEqual(response.status_code, 200)
        self.assertIn("pais_tickets_monthly_", response.headers["Content-Disposition"])
        body = response.data.decode("utf-8-sig")
        self.assertIn("1,3001,C", body)

    def test_hot_csv_export_contains_call_number_and_customer_name(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": self.app_module.TICKET_BOARD_DEFAULTS["hot-kiryot"]["name"],
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "נסטיה",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "נתניה",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-export?board=hot-kiryot&period=monthly&format=csv")

        self.assertEqual(response.status_code, 200)
        body = response.data.decode("utf-8-sig")
        self.assertIn("counter,call_number,customer_name", body)
        self.assertIn("1,275749117,חיים", body)
        self.assertIn("TOTAL,1,", body)

    def test_hot_pdf_export_downloads_attachment(self):
        self.app_module.israel_now = lambda: datetime(2026, 7, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": self.app_module.TICKET_BOARD_DEFAULTS["hot-kiryot"]["name"],
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "נסטיה",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "נתניה",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-export?board=hot-kiryot&period=monthly&format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
        self.assertIn(".pdf", response.headers["Content-Disposition"])
        self.assertTrue(response.data.startswith(b"%PDF"))

    def test_features_pdf_export_downloads_attachment(self):
        self.app_module.get_feature_report_counts = lambda month: {
            "month": month,
            "month_display": "07/2026",
            "services": [
                {"label": "SMS", "count": 3, "children": []},
                {"label": "מוקד", "count": 2, "children": [{"label": "משנה", "count": 1}]},
            ],
            "total": 5,
        }

        self.login("admin@nimbusip.com")
        response = self.client.get("/features-report-export?month=2026-07&format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
        self.assertIn("features-report-2026-07.pdf", response.headers["Content-Disposition"])
        self.assertTrue(response.data.startswith(b"%PDF"))

    def test_features_report_data_uses_stale_cache_when_google_sheets_quota_is_exceeded(self):
        class FakeWorksheet:
            def get_all_values(self):
                return [
                    ["status", "date"],
                    ["Done", "07/15/2026"],
                ]

        class FakeSpreadsheet:
            def worksheet(self, name):
                self.last_sheet = name
                return FakeWorksheet()

        class WorkingClient:
            def open_by_key(self, key):
                self.last_key = key
                return FakeSpreadsheet()

        self.app_module.FEATURE_REPORT_SERVICES = {
            "test_feature": {
                "label": "Test Feature",
                "sheet": "TestFeatureSheet",
                "status_col": 1,
                "date_col": 2,
                "date_order": "mdy",
                "status_value": "Done",
            }
        }
        self.app_module.get_gspread_client = lambda: WorkingClient()

        self.login("admin@nimbusip.com")
        first_response = self.client.get("/features-report-data?month=2026-07")

        self.assertEqual(first_response.status_code, 200)
        first_payload = first_response.get_json()
        self.assertTrue(first_payload["ok"])
        self.assertEqual(first_payload["report"]["total"], 1)

        self.app_module.FEATURE_REPORT_COUNTS_CACHE["2026-07"]["expires_at"] = 0.0
        self.app_module.get_gspread_client = lambda: (_ for _ in ()).throw(
            RuntimeError(
                "APIError: [429]: Quota exceeded for quota metric 'Read requests' "
                "and limit 'Read requests per minute per user' of service "
                "'sheets.googleapis.com' for consumer"
            )
        )

        second_response = self.client.get("/features-report-data?month=2026-07")

        self.assertEqual(second_response.status_code, 200)
        second_payload = second_response.get_json()
        self.assertTrue(second_payload["ok"])
        self.assertEqual(second_payload["report"]["total"], 1)
        self.assertEqual(second_payload["report"]["services"][0]["label"], "Test Feature")

    def test_features_report_cached_response_uses_cached_waiting_total(self):
        self.app_module.FEATURE_REPORT_COUNTS_CACHE["2026-07"] = {
            "expires_at": time.time() + 60,
            "value": {
                "month": "2026-07",
                "month_display": "07/2026",
                "services": [{"key": "test_feature", "label": "Test Feature", "count": 1}],
                "total": 1,
                "waiting_total": 1,
            },
        }
        self.app_module.DASHBOARD_WAITING_TOTAL_CACHE["expires_at"] = time.time() + 60
        self.app_module.DASHBOARD_WAITING_TOTAL_CACHE["value"] = 7
        self.app_module.get_gspread_client = lambda: (_ for _ in ()).throw(
            AssertionError("expected cached report response without extra Google Sheets reads")
        )

        self.login("admin@nimbusip.com")
        response = self.client.get("/features-report-data?month=2026-07")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["report"]["total"], 1)
        self.assertEqual(payload["report"]["waiting_total"], 7)

    def test_features_report_monthly_totals_uses_stale_cache_when_google_sheets_quota_is_exceeded(self):
        class FakeWorksheet:
            def get_all_values(self):
                return [
                    ["status", "date"],
                    ["Done", "07/15/2026"],
                    ["Done", "08/02/2026"],
                ]

        class FakeSpreadsheet:
            def worksheet(self, name):
                self.last_sheet = name
                return FakeWorksheet()

        class WorkingClient:
            def open_by_key(self, key):
                self.last_key = key
                return FakeSpreadsheet()

        self.app_module.FEATURE_REPORT_SERVICES = {
            "test_feature": {
                "label": "Test Feature",
                "sheet": "TestFeatureSheet",
                "status_col": 1,
                "date_col": 2,
                "date_order": "mdy",
                "status_value": "Done",
            }
        }
        self.app_module.get_gspread_client = lambda: WorkingClient()

        self.login("admin@nimbusip.com")
        first_response = self.client.get("/features-report-monthly-totals?start_month=2026-07&end_month=2026-08")

        self.assertEqual(first_response.status_code, 200)
        first_payload = first_response.get_json()
        self.assertTrue(first_payload["ok"])
        self.assertEqual([item["total"] for item in first_payload["months"]], [1, 1])

        cache_key = "2026-07:2026-08"
        self.app_module.FEATURE_REPORT_MONTHLY_TOTALS_CACHE[cache_key]["expires_at"] = 0.0
        self.app_module.get_gspread_client = lambda: (_ for _ in ()).throw(
            RuntimeError(
                "APIError: [429]: Quota exceeded for quota metric 'Read requests' "
                "and limit 'Read requests per minute per user' of service "
                "'sheets.googleapis.com' for consumer"
            )
        )

        second_response = self.client.get("/features-report-monthly-totals?start_month=2026-07&end_month=2026-08")

        self.assertEqual(second_response.status_code, 200)
        second_payload = second_response.get_json()
        self.assertTrue(second_payload["ok"])
        self.assertEqual([item["total"] for item in second_payload["months"]], [1, 1])

    def test_pdf_rtl_format_keeps_non_hebrew_text_order(self):
        formatted = self.app_module.format_rtl_pdf_text("2026-08-01 - 2026-08-31")
        self.assertEqual(formatted, "2026-08-01 - 2026-08-31")

    def test_pdf_font_prefers_bundled_hebrew_font(self):
        regular_font = self.app_module.get_pdf_font_name("regular", "hebrew")
        bold_font = self.app_module.get_pdf_font_name("bold", "hebrew")
        extra_bold_font = self.app_module.get_pdf_font_name("extra_bold", "hebrew")
        latin_bold_font = self.app_module.get_pdf_font_name("bold", "latin")
        self.assertEqual(regular_font, "AppPdfFontHebrewRegular")
        self.assertEqual(bold_font, "AppPdfFontHebrewBold")
        self.assertEqual(extra_bold_font, "AppPdfFontHebrewExtraBold")
        self.assertEqual(latin_bold_font, "Helvetica-Bold")

    def test_send_inforu_mail_returns_error_when_webhook_missing(self):
        self.app_module.TOKEN_INFORU = ""
        self.app_module.inforu_log_dir = lambda: self.tempdir.name
        self.app_module.inforu_log_path = lambda: os.path.join(self.tempdir.name, self.app_module.INFORU_LOG_FILENAME)
        self.login("admin@nimbusip.com")

        response = self.client.post("/send-inforu-mail", json={"dids": ["031234568"]})

        self.assertEqual(response.status_code, 500)
        payload = response.get_json()
        self.assertFalse(payload["ok"])
        self.assertIn("TOKEN_INFORU", payload["message"])

    def test_send_inforu_mail_returns_error_when_webhook_fails(self):
        self.app_module.TOKEN_INFORU = "https://hook.example"
        self.app_module.inforu_log_dir = lambda: self.tempdir.name
        self.app_module.inforu_log_path = lambda: os.path.join(self.tempdir.name, self.app_module.INFORU_LOG_FILENAME)
        self.login("admin@nimbusip.com")

        def failing_post(*args, **kwargs):
            raise RuntimeError("boom")

        self.app_module.requests.post = failing_post
        response = self.client.post("/send-inforu-mail", json={"dids": ["031234569"]})

        self.assertEqual(response.status_code, 502)
        payload = response.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["message"], "boom")

    def test_inforu_log_path_uses_temp_directory_on_vercel(self):
        os.environ["VERCEL"] = "1"

        path = self.app_module.inforu_log_path()

        self.assertIn(tempfile.gettempdir(), path)
        self.assertTrue(path.endswith(self.app_module.INFORU_LOG_FILENAME))

    def test_pais_search_uses_terminal_number(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "5555",
                "address": "Search address",
                "customer_request": "R3",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&search=5555")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["terminal_number"], "5555")

    def test_pais_search_uses_address(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "9999",
                "address": "נתניה שדרות אגם כנרת 6",
                "customer_request": "R10",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&search=אגם כנרת")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["address"], "נתניה שדרות אגם כנרת 6")


    def test_asaf_is_in_worker_lists(self):
        self.assertIn("אסף", self.app_module.SUPPORT_USERS)
        self.assertIn("אסף", self.app_module.TECHNICIAN_SUPPORT_USERS)
        self.assertIn("מוסטפה.א", self.app_module.TECHNICIAN_SUPPORT_USERS)
        self.assertIn("מוסטפה.ח", self.app_module.TECHNICIAN_SUPPORT_USERS)

    def test_hot_search_uses_call_number_and_customer_name(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריאות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "issue_summary": "PANCODE לא עובד",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=hot-kiryot&search=275749117")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["customer_name"], "חיים")

        response = self.client.get("/support-tickets-data?board=hot-kiryot&search=חיים")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)

    def test_normalize_allowed_pages_backfills_hot_ticket_access_for_existing_ticket_users(self):
        normalized = self.app_module.normalize_allowed_pages(["support_tickets", "pais_tickets", "nastia_tickets"])
        self.assertIn("hot_tickets", normalized)

    def test_normalize_allowed_pages_backfills_monthly_report_for_legacy_report_users(self):
        normalized = self.app_module.normalize_stored_allowed_pages(["features_report", "features_status"])
        self.assertIn("tickets_monthly_report", normalized)

    def test_user_management_saves_selected_permissions_and_reads_them_back(self):
        profile = {
            "id": "profile-id",
            "email": "edited@example.com",
            "full_name": "Edited User",
            "role": "admin",
            "allowed_pages": self.app_module.allowed_pages_for_role("admin_no_user_management"),
        }

        def request_profiles(method, table, *, params, json_body=None, prefer=None):
            self.assertEqual(table, self.app_module.supabase_users_table_name())
            if method == "PATCH":
                self.assertEqual(params["id"], "eq.profile-id")
                self.assertEqual(prefer, "return=representation")
                profile.update(json_body)
            return types.SimpleNamespace(json=lambda: [dict(profile)])

        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="admin@nimbusip.com", role="admin")

        with (
            patch.object(self.app_module, "supabase_users_enabled", return_value=True),
            patch.object(self.app_module, "_supabase_request", side_effect=request_profiles),
            patch.object(self.app_module, "update_supabase_auth_user") as update_auth_user,
            patch.object(self.app_module, "list_user_groups", return_value=[]),
        ):
            payload = {
                "email": profile["email"],
                "full_name": profile["full_name"],
                "role": "admin_no_user_management",
                "allowed_pages": ["features_report", "features_status"],
                "landing_page": "/dashboard-reports",
                "access_level": "read_only",
            }
            for pages in (
                ["features_report", "features_status"],
                ["features_report", "features_status", "portals", "support_tickets"],
            ):
                with self.subTest(pages=pages):
                    payload["allowed_pages"] = pages
                    saved = self.client.post("/user-management/profile-id/update", json=payload)
                    self.assertEqual(saved.status_code, 200, saved.get_json())
                    reloaded = self.client.get("/user-management-data")
                    self.assertEqual(reloaded.status_code, 200)
                    user = reloaded.get_json()["users"][0]
                    self.assertEqual(saved.get_json()["user"], user)
                    self.assertEqual(user["allowed_pages"], pages)
                    self.assertEqual(user["role"], "admin_no_user_management")
                    self.assertEqual(user["landing_page"], "/dashboard-reports")
                    self.assertEqual(user["access_level"], "read_only")
            self.assertEqual(update_auth_user.call_args.args[0], profile["id"])

            payload["allowed_pages"] = []
            rejected = self.client.post("/user-management/profile-id/update", json=payload)
            self.assertEqual(rejected.status_code, 400)

    def test_portal_access_and_landing_work_without_home_dashboard(self):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="portal-user@example.com", role="user",
                           allowed_pages=["portals"], landing_page="/portals")

        home_response = self.client.get("/home")
        self.assertEqual(home_response.status_code, 302)
        self.assertEqual(home_response.headers["Location"], "/portals")
        self.assertEqual(self.client.get("/portals").status_code, 200)
        self.assertEqual(self.app_module.landing_page_options_for_allowed_pages(["portals"]), ["/portals"])

    def test_portal_permission_preserves_legacy_home_access_until_explicitly_removed(self):
        legacy_pages = ["home", "sms", "support_tickets", self.app_module.EXPLICIT_PAGES_TOKEN]
        stored_pages = self.app_module.build_allowed_pages_payload(
            ["home", "sms", "support_tickets"], "read_write", "user",
        )
        for pages, expected_status in ((legacy_pages, 200), (stored_pages, 302)):
            with self.subTest(pages=pages):
                with self.client.session_transaction() as session:
                    session.update(logged_in=True, username="portal-user@example.com", role="user",
                                   allowed_pages=pages, landing_page="/home")

                self.assertEqual(self.client.get("/portals").status_code, expected_status)
                self.assertEqual("portals" in self.app_module.normalize_stored_allowed_pages(pages),
                                 expected_status == 200)
                home = self.client.get("/home")
                self.assertEqual(home.status_code, 200)
                self.assertEqual(b'href="/portals"' in home.data, expected_status == 200)

    def test_admin_without_user_management_role_keeps_admin_access_but_hides_user_management_page(self):
        pages = self.app_module.allowed_pages_for_role("admin_no_user_management")

        self.assertIn("home", pages)
        self.assertIn("configuration", pages)
        self.assertNotIn("user_management", pages)

        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "limited-admin@example.com"
            session["role"] = "admin_no_user_management"
            session["allowed_pages"] = pages

        home_response = self.client.get("/home", follow_redirects=False)
        self.assertEqual(home_response.status_code, 200)
        self.assertNotIn("/user-management".encode("utf-8"), home_response.data)

        blocked_response = self.client.get("/user-management", follow_redirects=False)
        self.assertEqual(blocked_response.status_code, 302)

    def test_effective_user_role_maps_legacy_admin_permissions_to_limited_admin(self):
        pages = self.app_module.allowed_pages_for_role("admin_no_user_management")

        role = self.app_module.effective_user_role("admin", pages)

        self.assertEqual(role, "admin_no_user_management")

    def test_persisted_user_role_maps_limited_admin_to_admin_for_legacy_constraint(self):
        persisted_role = self.app_module.persisted_user_role("admin_no_user_management")

        self.assertEqual(persisted_role, "admin")

    def test_home_landing_option_is_available_without_dashboard_card_mix(self):
        options = self.app_module.landing_page_options_for_allowed_pages(["home", "support_tickets"])

        self.assertIn("/home", options)
        self.assertNotIn("/dashboard-services", options)
        self.assertNotIn("/dashboard-service-tickets", options)

    def test_home_landing_falls_back_to_first_allowed_page_when_dashboard_is_unavailable(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "ticket-user@example.com"
            session["role"] = "user"
            session["allowed_pages"] = ["home", "support_tickets"]
            session["landing_page"] = "/home"

        response = self.client.get("/home", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/support-tickets"))

    def test_nastia_route_renders_for_user_with_nastia_permission(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "support@example.com"
            session["role"] = "tickets_only"
            session["allowed_pages"] = ["nastia_tickets"]

        response = self.client.get("/nastia-tickets", follow_redirects=False)

        self.assertEqual(response.status_code, 200)
        self.assertIn("נסטיה".encode("utf-8"), response.data)
        self.assertIn("תאום ביקורי טכנאי".encode("utf-8"), response.data)

        page_html = response.get_data(as_text=True)
        self.assertIn('<option value="ממתין לתיאום">ממתין לתיאום</option>', page_html)
        self.assertNotIn('<option value="ממתין">ממתין</option>', page_html)
        self.assertIn(b"canDeleteTickets: false", response.data)

    def test_selected_email_provider_honors_explicit_smtp_override(self):
        original_email_provider = os.environ.get("EMAIL_PROVIDER")
        original_resend_api_key = os.environ.get("RESEND_API_KEY")
        try:
            os.environ["EMAIL_PROVIDER"] = "smtp"
            os.environ["RESEND_API_KEY"] = "re_test_123"
            self.assertEqual(self.app_module.selected_email_provider(), "smtp")
        finally:
            if original_email_provider is None:
                os.environ.pop("EMAIL_PROVIDER", None)
            else:
                os.environ["EMAIL_PROVIDER"] = original_email_provider
            if original_resend_api_key is None:
                os.environ.pop("RESEND_API_KEY", None)
            else:
                os.environ["RESEND_API_KEY"] = original_resend_api_key

    def test_build_user_invite_link_uses_login_host_when_base_url_missing(self):
        original_support_app_base_url = self.app_module.SUPPORT_APP_BASE_URL
        original_nastia_app_login_url = self.app_module.NASTIA_APP_LOGIN_URL
        original_env_support_app_base_url = os.environ.get("SUPPORT_APP_BASE_URL")
        original_env_app_base_url = os.environ.get("APP_BASE_URL")
        original_env_nastia_app_login_url = os.environ.get("NASTIA_APP_LOGIN_URL")
        try:
            self.app_module.SUPPORT_APP_BASE_URL = ""
            self.app_module.NASTIA_APP_LOGIN_URL = "https://portal.example.com/login"
            os.environ.pop("SUPPORT_APP_BASE_URL", None)
            os.environ.pop("APP_BASE_URL", None)
            os.environ.pop("NASTIA_APP_LOGIN_URL", None)
            with self.app_module.app.test_request_context("/"):
                invite_link = self.app_module.build_user_invite_link("abc 123")
            self.assertEqual(invite_link, "https://portal.example.com/welcome?token=abc%20123")
        finally:
            self.app_module.SUPPORT_APP_BASE_URL = original_support_app_base_url
            self.app_module.NASTIA_APP_LOGIN_URL = original_nastia_app_login_url
            if original_env_support_app_base_url is None:
                os.environ.pop("SUPPORT_APP_BASE_URL", None)
            else:
                os.environ["SUPPORT_APP_BASE_URL"] = original_env_support_app_base_url
            if original_env_app_base_url is None:
                os.environ.pop("APP_BASE_URL", None)
            else:
                os.environ["APP_BASE_URL"] = original_env_app_base_url
            if original_env_nastia_app_login_url is None:
                os.environ.pop("NASTIA_APP_LOGIN_URL", None)
            else:
                os.environ["NASTIA_APP_LOGIN_URL"] = original_env_nastia_app_login_url

    def test_welcome_page_route_exists(self):
        response = self.client.get("/welcome?token=test-token", follow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Set your password", response.data)

    def test_login_request_registration_accepts_contractor_organization(self):
        original_sender = self.app_module.send_registration_request_email
        sent = []
        try:
            self.app_module.send_registration_request_email = lambda email, full_name="", organization="": sent.append({"email": email, "full_name": full_name, "organization": organization})
            response = self.client.post(
                "/login/request-registration",
                json={"email": "new.contractor@nimbusip.com", "full_name": "Contractor User", "organization": "Contractor"},
            )
        finally:
            self.app_module.send_registration_request_email = original_sender

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(sent[0]["organization"], "Contractor")

    def test_login_request_registration_requires_full_name(self):
        response = self.client.post(
            "/login/request-registration",
            json={"email": "new.user@nimbusip.com", "full_name": "", "organization": "Nimbus"},
        )

        self.assertEqual(response.status_code, 400)
        payload = response.get_json()
        self.assertEqual(payload["message"], "Full name is required")

    def test_root_admin_support_page_shows_delete_ticket_option(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "admin@nimbusip.com"
            session["role"] = "admin"
            session["allowed_pages"] = ["support_tickets"]
            session["access_level"] = self.app_module.ACCESS_LEVEL_READ_WRITE

        response = self.client.get("/support-tickets", follow_redirects=False)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"canDeleteTickets: true", response.data)

    def test_zura_root_admin_gets_full_access_and_write_permissions(self):
        with self.app.test_request_context("/"):
            from flask import session

            session["logged_in"] = True
            session["username"] = "zura@nimbusip.com"
            session["role"] = "user"
            session["allowed_pages"] = ["pais_tickets"]
            session["access_level"] = self.app_module.ACCESS_LEVEL_READ_ONLY

            self.assertTrue(self.app_module.support_user_is_admin())
            self.assertTrue(self.app_module.support_user_can_manage_users())
            self.assertIn("user_management", self.app_module.allowed_pages_for_current_user())
            self.assertTrue(self.app_module.current_user_can_write())

    def test_support_ticket_assignee_choices_include_active_user_names_without_duplicates(self):
        original_list_user_profiles = self.app_module.list_user_profiles
        try:
            self.app_module.list_user_profiles = lambda: [
                {"full_name": "Zura Shalikashvili", "active": True},
                {"full_name": "Zura Shapira", "active": True},
                {"full_name": "Dana Cohen", "active": True},
                {"full_name": "Inactive User", "active": False},
            ]
            users = self.app_module.support_ticket_assignee_choices([])
        finally:
            self.app_module.list_user_profiles = original_list_user_profiles

        self.assertEqual(users.count("Zura.S"), 1)
        self.assertIn("Dana.C", users)
        self.assertNotIn("Inactive.U", users)

    def test_support_ticket_create_avoids_duplicate_retry_submission(self):
        self.login("admin@nimbusip.com")
        payload = {
            "board_slug": "support",
            "service_type": "מצלמות",
            "ticket_type": "תקלה",
            "priority": "Medium",
            "description": "Duplicate protection check",
            "solution": "",
            "assigned_to": "",
        }

        first_response = self.client.post("/support-tickets-create", data=payload)
        second_response = self.client.post("/support-tickets-create", data=payload)

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        first_payload = first_response.get_json()
        second_payload = second_response.get_json()
        self.assertTrue(first_payload["ok"])
        self.assertTrue(second_payload["ok"])
        self.assertEqual(first_payload["ticket"]["id"], second_payload["ticket"]["id"])
        self.assertTrue(second_payload.get("duplicate"))
        tickets = [ticket for ticket in self.app_module.load_support_tickets("support") if ticket.get("description") == "Duplicate protection check"]
        self.assertEqual(len(tickets), 1)

    def test_support_ticket_create_accepts_active_user_assignee_name(self):
        original_list_user_profiles = self.app_module.list_user_profiles
        try:
            self.app_module.list_user_profiles = lambda: [
                {"full_name": "Dana Cohen", "active": True},
            ]
            self.login("admin@nimbusip.com")
            response = self.client.post(
                "/support-tickets-create",
                data={
                    "board_slug": "support",
                    "service_type": "\u05de\u05e6\u05dc\u05de\u05d5\u05ea",
                    "ticket_type": "\u05ea\u05e7\u05dc\u05d4",
                    "priority": "Medium",
                    "description": "Check",
                    "solution": "",
                    "assigned_to": "Dana Cohen",
                },
            )
        finally:
            self.app_module.list_user_profiles = original_list_user_profiles

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["assigned_to"], "Dana.C")

    def test_vercel_config_keeps_app_py_function_entry(self):
        with open("vercel.json", "r", encoding="utf-8") as handle:
            config = json.load(handle)

        self.assertIn("functions", config)
        self.assertIn("app.py", config["functions"])

    def test_user_without_monthly_report_permission_is_redirected_from_monthly_report(self):
        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "reports@example.com"
            session["allowed_pages"] = ["features_report"]
            session["role"] = "user"

        response = self.client.get("/tickets-monthly-report", follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/features-report"))

    def test_monthly_report_exports_filtered_rows_with_hebrew_headings(self):
        tickets = [
            {
                "id": index,
                "board_slug": board,
                "status": status,
                "created_at": f"2026-{month}-05T09:00:00+02:00",
                "created_at_display": f"05/{month}/2026 09:00",
                "details": {
                    "terminal_number": f"200{index}",
                    "business_name": name,
                    "address": "רחוב הרצל 7, תל אביב",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-11-08",
                    "visit_hour_from": "10:00",
                },
            }
            for index, (board, month, status, name) in enumerate([
                ("pais", "11", "בוצע", "קפה & מאפה ABC"),
                ("pais", "11", "ממתין לתיאום", "ממתינים"),
                ("support", "11", "תואם", "לוח אחר"),
                ("pais", "10", "תואם", "חודש אחר"),
            ], start=1)
        ]
        params = "month=2026-11&board=pais&metric=coordinated"
        url = f"/tickets-monthly-report-export?{params}"

        self.login("admin@nimbusip.com")
        with patch.object(self.app_module, "load_support_tickets", return_value=tickets):
            response = self.client.get(f"{url}&format=csv")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "text/csv")
            self.assertIn("service-tickets-2026-11-pais-coordinated.csv", response.headers["Content-Disposition"])
            self.assertTrue(response.data.startswith(b"\xef\xbb\xbf"))
            header, row = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
            self.assertEqual(header, ["מקור", "מספר קריאה", "בית עסק / לקוח", "כתובת העסק", "טכנאי מתואם", "מועד ביקור", "נוצר"])
            self.assertEqual(row[1:], ["2001", "קפה & מאפה ABC", "רחוב הרצל 7, תל אביב", "אסף", "2026-11-08 | 10:00", "05/11/2026 09:00"])

            with patch.object(self.app_module, "build_pdf_buffer", wraps=self.app_module.build_pdf_buffer) as build_pdf:
                response = self.client.get(f"{url}&format=pdf")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, "application/pdf")
                self.assertIn("service-tickets-2026-11-pais-coordinated.pdf", response.headers["Content-Disposition"])
                self.assertTrue(response.data.startswith(b"%PDF"))
                self.assertEqual(build_pdf.call_args.kwargs["headers"], header[::-1])
                self.assertEqual(build_pdf.call_args.kwargs["rows"], [row[::-1]])

        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="reports@example.com", allowed_pages=["features_report"], role="user")
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_limited_ticket_user_can_only_access_ticket_pages(self):
        response = self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/support-tickets"))

        home_response = self.client.get("/home", follow_redirects=False)
        self.assertEqual(home_response.status_code, 302)
        self.assertTrue(home_response.headers["Location"].endswith("/support-tickets"))

        tickets_response = self.client.get("/support-tickets", follow_redirects=False)
        self.assertEqual(tickets_response.status_code, 200)

    def test_hot_submitter_is_redirected_to_hot_board_only(self):
        response = self.login("business.support@hot.net.il", "bizQazwsx3#ticket")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/hot-kiryot-tickets"))

        home_response = self.client.get("/home", follow_redirects=False)
        self.assertEqual(home_response.status_code, 302)
        self.assertTrue(home_response.headers["Location"].endswith("/hot-kiryot-tickets"))

        hot_response = self.client.get("/hot-kiryot-tickets", follow_redirects=False)
        self.assertEqual(hot_response.status_code, 200)
        self.assertIn(b'canViewBoardReport: false', hot_response.data)

        blocked_response = self.client.get("/support-tickets-data?board=support", follow_redirects=False)
        self.assertEqual(blocked_response.status_code, 403)
        self.assertFalse(blocked_response.get_json()["ok"])

    def test_hot_submitter_creates_unassigned_waiting_hot_ticket(self):
        self.login("business.support@hot.net.il", "bizQazwsx3#ticket")

        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "hot-kiryot",
                "call_number": "275749117",
                "address": "הנביאים 1, חיפה",
                "customer_name": "חיים",
                "issue_summary": "PANCODE לא עובד",
                "assigned_to": "גולן",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["board_slug"], "hot-kiryot")
        self.assertEqual(payload["ticket"]["assigned_to"], "")
        self.assertEqual(payload["ticket"]["status"], "ממתין")
        self.assertEqual(payload["ticket"]["creator"], "HOT")

    def test_hot_submitter_cannot_update_existing_ticket(self):
        self.login("business.support@hot.net.il", "bizQazwsx3#ticket")

        response = self.client.post(
            "/support-tickets-update",
            json={"ticket_id": 1, "status": "בוצע"},
        )

        self.assertEqual(response.status_code, 403)
        payload = response.get_json()
        self.assertFalse(payload["ok"])

    def test_hot_submitter_cannot_create_non_hot_ticket(self):
        self.login("business.support@hot.net.il", "bizQazwsx3#ticket")

        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "support",
                "ticket_type": "שאלה",
                "service_type": "מרכזייה",
                "domain": "example.com",
                "priority": "Medium",
                "description": "No access expected",
            },
        )

        self.assertEqual(response.status_code, 403)
        payload = response.get_json()
        self.assertFalse(payload["ok"])

    def test_assigned_technician_login_redirects_to_tickets_menu_page(self):
        response = self.login("golan@nimbusip.com", "0503009456!")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/pais-tickets"))

        page_response = self.client.get("/pais-tickets", follow_redirects=False)
        self.assertEqual(page_response.status_code, 200)
        self.assertIn(b"tickets-menu", page_response.data)

    def test_assigned_technician_support_user_name_matches_worker(self):
        with self.app.test_request_context("/pais-tickets"):
            from flask import session

            session["logged_in"] = True
            session["username"] = "assafh@nimbusip.com"
            session["role"] = "assigned_technician"

            self.assertEqual(self.app_module.support_user_name(), "אסף")

    def test_assigned_technician_support_user_name_normalizes_english_profile_name(self):
        with self.app.test_request_context("/pais-tickets"):
            from flask import session

            session["logged_in"] = True
            session["username"] = "golan@nimbusip.com"
            session["role"] = "assigned_technician"
            session["full_name"] = "Golan"

            self.assertEqual(self.app_module.support_user_name(), "גולן")

    def test_assigned_technician_support_user_name_normalizes_email_with_numeric_suffix(self):
        with self.app.test_request_context("/pais-tickets"):
            from flask import session

            session["logged_in"] = True
            session["username"] = "zura332@gmail.com"
            session["role"] = "assigned_technician"

            self.assertEqual(self.app_module.support_user_name(), "זורה")

    def test_canonical_support_user_name_normalizes_hebrew_label_prefix(self):
        self.assertEqual(self.app_module.canonical_support_user_name("זורה תמיכה"), "זורה")

    def test_canonical_support_user_name_normalizes_multiple_worker_alias_patterns(self):
        cases = {
            "zura332@gmail.com": "זורה",
            "zura support": "זורה",
            "golan77@gmail.com": "גולן",
            "golan support": "גולן",
            "assafh22@gmail.com": "אסף",
            "isaac77@nimbusip.com": "יצחק.ק",
            "yossigorbov88@hotmail.com": "יוסף",
            "mustafa.h999@gmail.com": "מוסטפה.ח",
            "mostpc55123@gmail.com": "מוסטפה.א",
        }

        for raw_value, expected in cases.items():
            with self.subTest(raw_value=raw_value):
                self.assertEqual(self.app_module.canonical_support_user_name(raw_value), expected)

    def test_assigned_technician_only_sees_own_coordination_tickets(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "support",
                "created_at": "2026-07-08T08:50:00+03:00",
                "created_at_display": "08/07/2026 08:50",
                "creator": "Admin",
                "ticket_type": "שאלה",
                "service_type": "מרכזייה",
                "domain": "golan.example",
                "priority": "Medium",
                "description": "Assigned support ticket",
                "solution": "",
                "status": "Waiting",
                "assigned_to": "ניר",
                "details": {
                    "service_mode": "ביקור טכנאי בתשלום",
                    "business_name": "Nimbus Biz",
                    "service_contact": "גולן 0503009456",
                    "service_address": "Support road 1",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-10",
                    "visit_hour_from": "10:00",
                    "visit_hour_to": "11:00",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "זוהרה",
                "details": {
                    "terminal_number": "9001",
                    "address": "Golan street 1",
                    "customer_request": "Need visit",
                    "actions_taken": "",
                    "coordinated_worker": "גולן",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 4,
                "board_slug": "hot-kiryot",
                "created_at": "2026-07-08T09:10:00+03:00",
                "created_at_display": "08/07/2026 09:10",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "זוהרה",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "האופה 1, נתניה",
                    "issue_summary": "PANCODE לא עובד",
                    "technician_actions": "בדיקות",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 5,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:15:00+03:00",
                "created_at_display": "08/07/2026 09:15",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "9002",
                    "address": "Assaf street 2",
                    "customer_request": "Other visit",
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("golan@nimbusip.com", "0503009456!")

        support_response = self.client.get("/support-tickets-data?board=support")
        self.assertEqual(support_response.status_code, 200)
        support_payload = support_response.get_json()
        self.assertEqual(len(support_payload["tickets"]), 1)
        self.assertEqual(support_payload["tickets"][0]["details"]["coordinated_worker"], "גולן")

        pais_response = self.client.get("/support-tickets-data?board=pais")
        self.assertEqual(pais_response.status_code, 200)
        pais_payload = pais_response.get_json()
        self.assertEqual(len(pais_payload["tickets"]), 1)
        self.assertEqual(pais_payload["tickets"][0]["details"]["coordinated_worker"], "גולן")
        self.assertEqual(pais_payload["stats"]["all"], 1)

        hot_response = self.client.get("/support-tickets-data?board=hot-kiryot")
        self.assertEqual(hot_response.status_code, 200)
        hot_payload = hot_response.get_json()
        self.assertEqual(len(hot_payload["tickets"]), 1)
        self.assertEqual(hot_payload["tickets"][0]["details"]["coordinated_worker"], "גולן")
        self.assertEqual(hot_payload["stats"]["all"], 1)

    def test_assigned_technician_can_only_set_final_status_on_own_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "hot-kiryot",
                "created_at": "2026-07-08T09:10:00+03:00",
                "created_at_display": "08/07/2026 09:10",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "זוהרה",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "האופה 1, נתניה",
                    "issue_summary": "PANCODE לא עובד",
                    "technician_actions": "בדיקות",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:15:00+03:00",
                "created_at_display": "08/07/2026 09:15",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "9002",
                    "address": "Assaf street 2",
                    "customer_request": "Other visit",
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                    "failure_notes": "",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("golan@nimbusip.com", "0503009456!")

        success_response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "failure_notes": "",
                },
            },
        )
        self.assertEqual(success_response.status_code, 200)
        self.assertEqual(success_response.get_json()["ticket"]["status"], "בוצע")

        invalid_status_response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "תואם",
                "details": {
                    "failure_notes": "",
                },
            },
        )
        self.assertEqual(invalid_status_response.status_code, 403)

        foreign_ticket_response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 3,
                "status": "נכשל",
                "details": {
                    "failure_notes": "No access",
                },
            },
        )
        self.assertEqual(foreign_ticket_response.status_code, 403)

    def test_assigned_technician_can_update_pais_actions_taken(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:15:00+03:00",
            "created_at_display": "08/07/2026 09:15",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "גולן",
            "details": {
                "terminal_number": "9002",
                "address": "Assaf street 2",
                "customer_request": "Other visit",
                "actions_taken": "",
                "coordinated_worker": "גולן",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("golan@nimbusip.com", "0503009456!")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "actions_taken": "בוצע ביקור, הוסבר ללקוח",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["details"]["actions_taken"], "בוצע ביקור, הוסבר ללקוח")

    def test_assigned_technician_status_change_on_pais_sends_nastia_email_with_status(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:15:00+03:00",
            "created_at_display": "08/07/2026 09:15",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {
                "terminal_number": "9002",
                "address": "Assaf street 2",
                "customer_request": "Other visit",
                "actions_taken": "",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        captured = {}

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["html_body"] = html_body or ""

        self.app_module.send_plain_email = fake_send_plain_email
        self.login("golan@nimbusip.com", "0503009456!")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "בוצע")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(captured["to_address"], self.app_module.NASTIA_NOTIFICATION_EMAIL)
        self.assertIn("סטטוס: בוצע", captured["body"])
        self.assertIn("בוצע", captured["html_body"])

    def test_assigned_technician_cannot_create_but_can_upload_attachments(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריאות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("golan@nimbusip.com", "0503009456!")

        create_response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "hot-kiryot",
                "call_number": "999999",
                "address": "Blocked 1",
                "customer_name": "Blocked",
                "issue_summary": "Blocked",
            },
        )
        self.assertEqual(create_response.status_code, 403)

        upload_response = self.client.post(
            "/support-tickets-attachments",
            data={
                "ticket_id": "2",
                "attachments": [(io.BytesIO(b"jpg"), "field.jpg")],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(upload_response.status_code, 200)
        upload_payload = upload_response.get_json()
        self.assertTrue(upload_payload["ok"])
        self.assertEqual(len(upload_payload["ticket"]["attachments"]), 1)

    def test_assigned_technician_can_save_hot_field_report_pdf(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריאות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "on_site_contact": "חיים 0524443593",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.app_module.build_hot_field_report_pdf = lambda ticket, report, technician_signature, customer_signature: b"%PDF-1.4 fake"
        captured = {}

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["attachments"] = attachments or []

        self.app_module.send_plain_email = fake_send_plain_email
        self.login("golan@nimbusip.com", "0503009456!")

        response = self.client.post(
            "/support-tickets-field-report",
            data={
                "payload": json.dumps({
                    "ticket_id": 2,
                    "nimbus_customer_name": "חיים",
                    "contact_first_name": "חיים",
                    "contact_last_name": "כהן",
                    "role": "מנהל",
                    "installation_address": "האופה 1, נתניה",
                    "phone": "0524443593",
                    "customer_notes": "בדיקה מול לקוח",
                    "additional_notes": "הותקן בהצלחה",
                    "installation_date": "10/09/2026",
                    "technician_name": "גולן",
                    "line_items": [
                        {"item_name": "פאנל אינטרקום", "quantity": "1", "notes": "הותקן"},
                    ],
                    "technician_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
                    "customer_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
                }, ensure_ascii=False),
                "area_photos": [(io.BytesIO(b"jpg"), "field.jpg")],
            },
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["ticket"]["field_report_sent"])
        self.assertEqual(payload["ticket"]["details"]["field_report"]["contact_first_name"], "חיים")
        self.assertEqual(payload["ticket"]["details"]["field_report"]["technician_name"], "גולן")
        self.assertEqual(len(payload["ticket"]["details"]["field_report"]["area_photo_attachments"]), 1)
        self.assertEqual(len(payload["ticket"]["attachments"]), 2)
        self.assertTrue(any(str(item["original_name"]).endswith(".pdf") for item in payload["ticket"]["attachments"]))
        self.assertEqual(captured["to_address"], self.app_module.HOT_FIELD_REPORT_CUSTOMER_EMAIL)
        self.assertEqual(captured["attachments"][0]["subtype"], "pdf")

    def test_assigned_technician_can_save_hot_field_report_without_customer_signature(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "on_site_contact": "חיים 0524443593",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.app_module.build_hot_field_report_pdf = lambda ticket, report, technician_signature, customer_signature: b"%PDF-1.4 fake"
        sent_messages = []
        self.app_module.send_plain_email = lambda *args, **kwargs: sent_messages.append((args, kwargs))
        self.login("golan@nimbusip.com", "0503009456!")

        response = self.client.post(
            "/support-tickets-field-report",
            json={
                "ticket_id": 2,
                "nimbus_customer_name": "חיים",
                "contact_first_name": "חיים",
                "installation_address": "האופה 1, נתניה",
                "phone": "0524443593",
                "technician_name": "גולן",
                "technician_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["details"]["field_report"]["customer_signature_data_url"], "")
        self.assertEqual(len(sent_messages), 1)

    def test_assigned_technician_can_save_pais_field_report_without_customer_signature(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {
                "call_number": "PAIS-22",
                "customer_name": "לקוח פיס",
                "address": "רחוב 1",
                "on_site_contact": "לקוח פיס 0501234567",
                "customer_request": "נדרש ביקור",
                "actions_taken": "",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.app_module.build_hot_field_report_pdf = lambda ticket, report, technician_signature, customer_signature: b"%PDF-1.4 fake"
        self.login("golan@nimbusip.com", "0503009456!")

        response = self.client.post(
            "/support-tickets-field-report",
            json={
                "ticket_id": 2,
                "nimbus_customer_name": "לקוח פיס",
                "contact_first_name": "לקוח",
                "installation_address": "רחוב 1",
                "phone": "0501234567",
                "technician_name": "גולן",
                "technician_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["details"]["field_report"]["contact_first_name"], "לקוח")
        self.assertEqual(payload["ticket"]["details"]["field_report"]["customer_signature_data_url"], "")
        self.assertTrue(any(str(item["original_name"]).endswith(".pdf") for item in payload["ticket"]["attachments"]))

    def test_assigned_technician_field_report_requires_hot_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "תקלה",
            "service_type": "מצלמות",
            "domain": "",
            "priority": "Medium",
            "description": "Need visit",
            "solution": "",
            "status": "תואם",
            "assigned_to": "ניר",
            "details": {
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.login("golan@nimbusip.com", "0503009456!")

        response = self.client.post(
            "/support-tickets-field-report",
            json={
                "ticket_id": 2,
                "nimbus_customer_name": "לקוח",
                "contact_first_name": "לקוח",
                "installation_address": "רחוב 1",
                "phone": "0501234567",
                "technician_name": "גולן",
                "technician_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
                "customer_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("הוט קריאות", response.get_json()["message"])

    def test_assigned_technician_failed_status_requires_reason(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריאות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "זוהרה",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("golan@nimbusip.com", "0503009456!")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "נכשל",
                "details": {
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("סיבת כשל", response.get_json()["message"])

    def test_can_create_support_ticket_with_service_mode_details(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "support",
                "ticket_type": "תקלה",
                "service_type": "מרכזייה",
                "domain": "biz.example",
                "priority": "Medium",
                "assigned_to": "ניר",
                "description": "Need Nimbus technician",
                "solution": "",
                "service_mode": "ביקור טכנאי בתשלום",
                "business_name": "עסק בדיקה",
                "service_contact": "דני 0501234567",
                "service_address": "רחוב השלום 7",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ticket"]["board_slug"], "support")
        self.assertEqual(payload["ticket"]["status"], "ממתין")
        self.assertEqual(payload["ticket"]["details"]["service_mode"], "ביקור טכנאי בתשלום")
        self.assertEqual(payload["ticket"]["details"]["business_name"], "עסק בדיקה")

    def test_contact_and_address_edits_are_saved_for_all_ticket_boards(self):
        self.login("admin@nimbusip.com")
        for board, fields in (
            ("support", {"service_contact": "דני 0501234567", "service_address": "רחוב השלום 7"}),
            ("pais", {"contact_name": "דני כהן", "contact_phone": "0501234567", "address": "רחוב השלום 7"}),
            ("hot-kiryot", {"on_site_contact": "דני 0501234567", "technical_contact": "משה 0507654321", "address": "רחוב השלום 7"}),
        ):
            with self.subTest(board=board):
                tickets = self.app_module.load_support_tickets()
                ticket_id = max(ticket["id"] for ticket in tickets) + 1
                ticket = copy.deepcopy(tickets[0])
                ticket.update({"id": ticket_id, "board_slug": board, "status": "ממתין",
                               "details": {"untouched": "נתון קיים", **{name: "ערך קודם" for name in fields}},
                               "updates": [], "attachments": []})
                tickets.append(ticket)
                self.app_module.save_support_tickets(tickets)
                response = self.client.post("/support-tickets-update", json={"ticket_id": ticket_id, "details": fields})
                self.assertEqual(response.status_code, 200, response.get_json())
                saved = self.app_module.find_support_ticket(self.app_module.load_support_tickets(), ticket_id)
                for name, value in fields.items():
                    self.assertEqual(saved["details"][name], value)
                    self.assertTrue(any(update["field"] == f"details.{name}" for update in saved["updates"]))
                self.assertEqual(saved["details"]["untouched"], "נתון קיים")

    def test_support_ticket_edit_waiting_alert_and_nastya_coordination(self):
        sent = []
        self.app_module.send_plain_email = lambda to_address, subject, body, **kwargs: sent.append(
            {"to": to_address, "subject": subject, "body": body, **kwargs}
        )
        self.login("admin@nimbusip.com")
        created = self.client.post("/support-tickets-create", data={
            "board_slug": "support", "ticket_type": "תקלה", "service_type": "מרכזייה",
            "domain": "nimbus.example", "priority": "Medium", "assigned_to": "ניר",
            "description": "תיאור מקורי", "solution": "",
        })
        self.assertEqual(created.status_code, 200)
        ticket_id = created.get_json()["ticket"]["id"]
        self.assertEqual(created.get_json()["ticket"]["status"], "ממתין")

        edited = self.client.post("/support-tickets-update", json={
            "ticket_id": ticket_id, "status": "ממתין לתיאום",
            "description": "תיאור מעודכן", "solution": "נדרש ביקור",
            "details": {"service_mode": "ביקור ללא תשלום", "business_name": "עסק בדיקה",
                        "service_contact": "דני 0501234567", "service_address": "רחוב השלום 7"},
        })
        self.assertEqual(edited.status_code, 200, edited.get_json())
        self.assertTrue(edited.get_json()["ticket"]["notification_sent"])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["to"], "nastya@nimbusip.com")
        self.assertIn("עסק בדיקה", sent[0]["body"])
        self.assertIn("רחוב השלום 7", sent[0]["body"])
        self.assertNotIn("מספר מסוף", sent[0]["body"])
        saved = self.app_module.load_support_tickets("support")
        saved = next(ticket for ticket in saved if ticket["id"] == ticket_id)
        self.assertEqual(saved["description"], "תיאור מעודכן")
        self.assertEqual(saved["solution"], "נדרש ביקור")

        self.client.post("/support-tickets-update", json={"ticket_id": ticket_id, "status": "ממתין לתיאום"})
        self.assertEqual(len(sent), 1)
        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        queue = self.client.get("/support-tickets-data?board=support&queue=nastia").get_json()
        self.assertIn(ticket_id, [ticket["id"] for ticket in queue["tickets"]])
        coordinated = self.client.post("/support-tickets-update", json={
            "ticket_id": ticket_id, "source_page_mode": "nastia", "source_ticket_queue": "nastia",
            "details": {"coordinated_worker": "אסף", "visit_date": "2026-11-12",
                        "visit_hour_from": "09:00", "visit_hour_to": "11:00"},
        })
        self.assertEqual(coordinated.status_code, 200, coordinated.get_json())
        ticket = coordinated.get_json()["ticket"]
        self.assertEqual(ticket["status"], "תואם")
        self.assertEqual(ticket["details"]["coordinated_worker"], "אסף")
        self.assertTrue(ticket["notification_sent"])
        self.assertEqual({email["to"] for email in sent[1:]}, {"nastya@nimbusip.com", "assafh@nimbusip.com"})

    def test_support_ticket_pending_coordination_appears_in_nastya_queue(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מרכזייה",
            "domain": "support.example",
            "priority": "Medium",
            "description": "Nimbus coordination",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "ניר",
            "details": {
                "service_mode": "ביקור ללא תשלום",
                "business_name": "Nimbus Queue",
                "service_contact": "Dana",
                "service_address": "Queue road 3",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.get("/support-tickets-data?board=support&queue=nastia")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["board_slug"], "support")

    def test_nastya_marking_support_ticket_as_shipping_sends_racheli_email(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מרכזייה",
            "domain": "support.example",
            "priority": "Medium",
            "description": "Nimbus shipping",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "ניר",
            "details": {
                "service_mode": "ביקור ללא תשלום",
                "business_name": "Ship Biz",
                "service_contact": "Dana 0501111111",
                "service_address": "Ship road 4",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        captured = {}

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["html_body"] = html_body or ""

        self.app_module.send_plain_email = fake_send_plain_email
        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "details": {
                    "service_mode": "משלוח",
                    "business_name": "Ship Biz",
                    "service_contact": "Dana 0501111111",
                    "service_address": "Ship road 4",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ticket"]["racheli_notification_attempted"])
        self.assertTrue(payload["ticket"]["racheli_notification_sent"])
        self.assertEqual(captured["to_address"], self.app_module.RACHELI_NOTIFICATION_EMAIL)
        self.assertIn("#0002", captured["subject"])
        self.assertIn("משלוח", captured["subject"])
        self.assertIn("Ship Biz", captured["html_body"])

    def test_coordinated_completed_filter_and_report_keep_completed_visits(self):
        all_tickets = []
        for board in ("support", "pais", "hot-kiryot"):
            tickets = [
                {"id": index, "board_slug": board, "status": status,
                 "created_at": "2026-11-05T09:00:00+02:00",
                 "details": {"coordinated_worker": worker}}
                for index, (status, worker) in enumerate([
                    ("תואם", ""), ("בוצע", "אסף"), ("בוצע", ""),
                    ("בוצע", "  "), ("נכשל", "אסף"), ("בוטל", "אסף"),
                    ("ממתין לתיאום", "אסף"),
                ], start=1)
            ]
            with self.subTest(board=board):
                filtered = self.app_module._support_tickets_apply_filters(
                    tickets, board_slug=board, queue_slug="", scope="all",
                    status_filter="תואם ובוצע", assignee_filter="", worker_filter="",
                    priority_filter="", date_from="", date_to="", search="",
                    current_support_user="Admin", assigned_technician_mode=False,
                )
                self.assertEqual([ticket["id"] for ticket in filtered], [2])
                report = self.app_module.build_ticket_board_report(tickets, period="all")
                self.assertEqual(report["summary"]["coordinated"], 2)
                completed_report = self.app_module.build_ticket_board_report(
                    tickets, period="all", status_filter="תואם ובוצע")
                self.assertEqual([ticket["id"] for ticket in completed_report["tickets"]], [2])
                scheduled_report = self.app_module.build_ticket_board_report(
                    tickets, period="all", status_filter="תואם")
                self.assertEqual([ticket["id"] for ticket in scheduled_report["tickets"]], [1])
            all_tickets.extend(tickets)

        # The monthly KPI, drill-down, board breakdown and trend share the rule.
        with patch.object(self.app_module, "load_support_tickets", return_value=all_tickets):
            monthly = self.app_module.build_ticket_monthly_report("2026-11")
        self.assertEqual(monthly["summary"]["coordinated"], 6)
        self.assertEqual(len(monthly["coordinated_tickets"]), 6)
        self.assertEqual(sum(row["was_coordinated"] for row in monthly["all_tickets"]), 6)
        self.assertTrue(all(board["coordinated"] == 2 for board in monthly["boards"]))
        november = next(month for month in monthly["trend_months"] if month["month"] == "2026-11")
        self.assertEqual(november["coordinated"], 6)
        self.assertTrue(self.app_module.ticket_is_coordinated_and_done({
            "board_slug": "support", "status": "Done", "details": {"coordinated_worker": "אסף"},
        }))

    def test_support_board_report_data_uses_board_parameter(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מרכזייה",
            "domain": "support.example",
            "priority": "Medium",
            "description": "Nimbus report",
            "solution": "",
            "status": "בוצע",
            "assigned_to": "ניר",
            "details": {
                "service_mode": "ביקור טכנאי בתשלום",
                "business_name": "Report Biz",
                "service_contact": "Dana",
                "service_address": "Report road 6",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-08",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get("/pais-tickets-report-data?board=support&period=monthly&date_from=2026-07-01&date_to=2026-07-31")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["board"]["slug"], "support")
        self.assertEqual(payload["summary"]["total"], 1)

    def test_visit_slots_require_two_hours_within_working_hours(self):
        for start, end in (("09:00", "11:00"), ("16:00", "18:00")):
            self.assertTrue(self.app_module.visit_slot_is_valid(start, end))
        for start, end in (("09:00", "10:00"), ("09:00", "12:00"), ("17:00", "19:00"),
                           ("08:00", "10:00"), ("09:30", "11:30"), ("", "")):
            self.assertFalse(self.app_module.visit_slot_is_valid(start, end))

    def test_two_hour_visit_conflicts_include_partial_overlap_but_allow_adjacent_slots(self):
        ticket = {"id": 2, "board_slug": "pais", "details": {
            "coordinated_worker": "worker", "visit_date": "2026-11-09",
            "visit_hour_from": "10:00", "visit_hour_to": "12:00",
        }}
        with patch.object(self.app_module, "load_support_tickets", return_value=[ticket]):
            check = self.app_module.coordination_slot_conflicts
            self.assertEqual(check(3, "worker", "2026-11-09", "09:00", "11:00"), ticket)
            self.assertEqual(check(3, "worker", "2026-11-09", "11:00", "13:00"), ticket)
            self.assertIsNone(check(3, "worker", "2026-11-09", "12:00", "14:00"))
            self.assertIsNone(check(3, "another", "2026-11-09", "10:00", "12:00"))
            self.assertIsNone(check(2, "worker", "2026-11-09", "10:00", "12:00"))

    def test_slot_conflict_is_rejected(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "7001",
                    "address": "Coord 1",
                    "customer_request": "R6",
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-08",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "11:00",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:30:00+03:00",
                "created_at_display": "08/07/2026 09:30",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין לתאום",
                "assigned_to": "גולן",
                "details": {
                    "terminal_number": "7002",
                    "address": "Coord 2",
                    "customer_request": "R7",
                    "actions_taken": "",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 3,
                "status": "ממתין לתאום",
                "details": {
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-08",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "11:00",
                },
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("אסף", response.get_json()["message"])

    def test_nastya_can_coordinate_and_ticket_becomes_coordinated(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתאום",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8001",
                "address": "Coordinate me",
                "customer_request": "R8",
                "actions_taken": "",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "details": {
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "11:00",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "אסף")
        self.assertEqual(payload["ticket"]["details"]["visit_date"], "2026-07-09")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_from"], "09:00")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_to"], "11:00")

    def test_nastya_can_complete_a_coordinated_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8002",
                "address": "Complete me",
                "customer_request": "R9",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "בוצע")
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "אסף")

    def test_nastya_can_cancel_coordinated_visit_and_send_cancellation_alert(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8003",
                "address": "Cancel me",
                "customer_request": "R10",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        cancellation_alerts = []
        sent_tickets = []
        self.app_module.send_nastia_cancellation_alert_email = lambda previous_ticket, updated_ticket: cancellation_alerts.append((previous_ticket, updated_ticket))
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "send_nastia_cancellation_notification": True,
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], self.app_module.COORDINATION_PENDING_STATUS)
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_date"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_from"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_to"], "")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(cancellation_alerts), 1)
        self.assertEqual(len(sent_tickets), 0)
        self.assertEqual(cancellation_alerts[0][0]["details"]["coordinated_worker"], "אסף")
        self.assertEqual(cancellation_alerts[0][1]["status"], self.app_module.COORDINATION_PENDING_STATUS)

    def test_nastya_can_replace_golan_with_asaf_without_cancelling_and_email_new_calendar_guest(self):
        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        for old_status, old_end in (("תואם", "10:00"), ("תואם", "11:00"), ("נכשל", "11:00"), ("ממתין לתיאום", "")):
            with self.subTest(status=old_status, old_end=old_end):
                ticket = {
                    "id": 2, "board_slug": "pais", "created_at": "2026-11-01T09:00:00+02:00",
                    "creator": "Admin", "status": old_status, "assigned_to": "",
                    "details": {"terminal_number": "601227", "address": "Test address",
                                "coordinated_worker": "גולן" if old_end else "", "visit_date": "2026-11-08" if old_end else "",
                                "visit_hour_from": "09:00" if old_end else "", "visit_hour_to": old_end},
                    "attachments": [], "updates": [],
                }
                self.app_module.save_support_tickets([ticket])
                with patch.object(self.app_module, "send_plain_email") as send_email:
                    response = self.client.post("/support-tickets-update", json={
                        "ticket_id": 2, "source_page_mode": "nastia", "source_ticket_queue": "nastia",
                        "status": old_status,
                        "details": {"coordinated_worker": "אסף", "visit_date": "2026-11-09",
                                    **({"visit_hour_from": "09:00", "visit_hour_to": "11:00"} if not old_end else {})},
                    })
                self.assertEqual(response.status_code, 200, response.get_json())
                updated = response.get_json()["ticket"]
                self.assertEqual(updated["status"], "תואם")
                self.assertEqual(updated["details"]["coordinated_worker"], "אסף")
                self.assertEqual(updated["details"]["visit_date"], "2026-11-09")
                self.assertEqual(updated["details"]["visit_hour_to"], "11:00")
                self.assertTrue(updated["notification_attempted"])
                self.assertTrue(updated["notification_sent"])
                recipients = [call.args[0] for call in send_email.call_args_list]
                self.assertIn(self.app_module.configured_nastia_notification_email(), recipients)
                self.assertIn("assafh@nimbusip.com", recipients)
                for call in send_email.call_args_list:
                    body = call.args[2]
                    calendar_url = next(line.split(": ", 1)[1] for line in body.splitlines() if "https://calendar.google.com/" in line)
                    params = parse_qs(urlparse(calendar_url).query)
                    self.assertEqual(params["add"], ["assafh@nimbusip.com"])
                    self.assertEqual(params["dates"], ["20261109T070000Z/20261109T090000Z"])
                    self.assertIn("601227", body)
                history = self.app_module.load_support_tickets()[0]["updates"]
                self.assertFalse(any(update["field"] == "details.coordinated_worker" and not update["to"] for update in history))

    def test_nastya_can_change_existing_coordination_and_resend_email(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8005",
                "address": "Resend me",
                "customer_request": "R12",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_plain_email = lambda *args, **kwargs: None
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "status": "תואם",
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-07-10",
                    "visit_hour_from": "11:00",
                    "visit_hour_to": "13:00",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "גולן")
        self.assertEqual(payload["ticket"]["details"]["visit_date"], "2026-07-10")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_from"], "11:00")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_to"], "13:00")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)
        self.assertEqual(sent_tickets[0]["details"]["coordinated_worker"], "גולן")
        self.assertEqual(sent_tickets[0]["details"]["visit_date"], "2026-07-10")
        self.assertEqual(sent_tickets[0]["details"]["visit_hour_from"], "11:00")
        self.assertEqual(sent_tickets[0]["details"]["visit_hour_to"], "13:00")

    def test_nastya_cancellation_alert_is_sent_even_if_previous_status_is_final(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "בוצע",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8004",
                "address": "Final status cancel",
                "customer_request": "R11",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        cancellation_alerts = []
        self.app_module.send_nastia_cancellation_alert_email = lambda previous_ticket, updated_ticket: cancellation_alerts.append((previous_ticket, updated_ticket))

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "send_nastia_cancellation_notification": True,
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(cancellation_alerts), 1)

    def test_nastya_can_fail_a_waiting_coordination_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתאום",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "8003",
                "address": "Fail me",
                "customer_request": "R11",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "נכשל",
                "details": {
                    "failure_notes": "לא הצליח",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "נכשל")
        self.assertEqual(payload["ticket"]["details"]["failure_notes"], "לא הצליח")

    def test_nastya_coordination_save_sends_waiting_alert_then_full_email_after_worker_and_visit_are_set(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "׳©׳™׳¨׳•׳×",
            "service_type": "׳׳₪׳¢׳ ׳”׳₪׳™׳¡",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": self.app_module.PAIS_STATUSES[0],
            "assigned_to": "׳ ׳™׳¨",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "customer_request": "׳׳§׳•׳— ׳׳‘׳§׳© ׳×׳™׳׳•׳",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        waiting_alerts = []
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)
        self.app_module.send_nastia_waiting_alert_email = lambda ticket: waiting_alerts.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.PAIS_STATUSES[1],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(waiting_alerts), 1)
        self.assertEqual(len(sent_tickets), 0)

        self.client.get("/logout")
        self.login("nastya@nimbusip.com", "tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertEqual(len(sent_tickets), 1)
        self.assertEqual(sent_tickets[0]["details"]["coordinated_worker"], "אסף")
        self.assertEqual(sent_tickets[0]["details"]["visit_date"], "2026-07-09")

    def test_admin_coordination_save_without_flag_does_not_send_email(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": self.app_module.PAIS_STATUSES[1],
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "customer_request": "לקוח מבקש תיאום",
                "actions_taken": "",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertEqual(len(sent_tickets), 0)

    def test_admin_coordination_save_from_nastya_queue_sends_email_without_flag(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": self.app_module.PAIS_STATUSES[1],
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "customer_request": "לקוח מבקש תיאום",
                "actions_taken": "",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "details": {
                    "actions_taken": "",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)

    def test_send_nastia_ticket_email_uses_configured_sender_full_details_and_subject_for_ticket_0043(self):
        captured = {}
        self.app_module.PAIS_NOTIFICATION_FROM = ""
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["from_address"] = from_address
            captured["html_body"] = html_body or ""
            captured["attachments"] = attachments or []

        self.app_module.send_plain_email = fake_send_plain_email

        self.app_module.send_nastia_ticket_email({
            "id": 43,
            "service_type": "מפעל הפיס",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "status": "ממתין לתאום",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "static_ip": "1.2.3.4",
                "altura": "ALT-9",
                "look_back": "Enabled",
                "contact_name": "Dana",
                "contact_phone": "0501234567",
                "customer_request": "לקוח מבקש תיאום",
                "actions_taken": "בוצע איפוס",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
        })

        self.assertEqual(captured["to_address"], self.app_module.NASTIA_NOTIFICATION_EMAIL)
        self.assertEqual(captured["from_address"], "nimbuskonan@gmail.com")
        self.assertEqual(captured["subject"], "קריאת שירות מפעל הפיס מס' קריאה : #0043")
        self.assertIn("מספר קריאה: #0043", captured["body"])
        self.assertIn("סטטוס: ממתין לתאום", captured["body"])
        self.assertIn("מספר מסוף: 9988", captured["body"])
        self.assertIn("כתובת: Email street 4", captured["body"])
        self.assertIn("כתובת IP סטטית: 1.2.3.4", captured["body"])
        self.assertIn("פניית לקוח: לקוח מבקש תיאום", captured["body"])
        self.assertIn("טכנאי מתואם: אסף", captured["body"])
        self.assertIn("שעת ביקור עד: 10:00", captured["body"])
        self.assertIn("הוספה ליומן Google: https://calendar.google.com/calendar/render?", captured["body"])
        self.assertIn("<html", captured["html_body"])
        self.assertIn("הוסף ליומן Google", captured["html_body"])
        self.assertIn("https://calendar.google.com/calendar/render?", captured["html_body"])
        self.assertIn("Email street 4", captured["html_body"])
        self.assertIn("add=assafh%40nimbusip.com", captured["body"])
        self.assertIn("add=assafh%40nimbusip.com", captured["html_body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["html_body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["html_body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["body"])
        self.assertIn(self.app_module.NASTIA_APP_LOGIN_URL, captured["html_body"])
        self.assertEqual(captured["attachments"], [])

    def test_send_nastia_waiting_alert_email_includes_terminal_and_address(self):
        captured = {}
        self.app_module.PAIS_NOTIFICATION_FROM = ""
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["from_address"] = from_address
            captured["html_body"] = html_body or ""
            captured["attachments"] = attachments or []

        self.app_module.send_plain_email = fake_send_plain_email

        self.app_module.send_nastia_waiting_alert_email({
            "id": 44,
            "board_slug": "pais",
            "service_type": "מפעל הפיס",
            "status": "ממתין לתיאום",
            "details": {
                "terminal_number": "7788",
                "address": "Alert street 7",
            },
        })

        self.assertEqual(captured["to_address"], self.app_module.NASTIA_NOTIFICATION_EMAIL)
        self.assertEqual(captured["from_address"], "nimbuskonan@gmail.com")
        self.assertIn("#0044", captured["subject"])
        self.assertIn("ממתין לתיאום", captured["subject"])
        self.assertIn("סטטוס: ממתין לתיאום", captured["body"])
        self.assertIn("מספר מסוף: 7788", captured["body"])
        self.assertIn("כתובת: Alert street 7", captured["body"])
        self.assertIn("Alert street 7", captured["html_body"])
        self.assertIn("7788", captured["html_body"])
        self.assertEqual(captured["attachments"], [])

    def test_send_nastia_waiting_alert_email_for_hot_includes_call_number_customer_and_address(self):
        captured = {}
        self.app_module.PAIS_NOTIFICATION_FROM = ""
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["from_address"] = from_address
            captured["html_body"] = html_body or ""
            captured["attachments"] = attachments or []

        self.app_module.send_plain_email = fake_send_plain_email

        self.app_module.send_nastia_waiting_alert_email({
            "id": 45,
            "board_slug": "hot-kiryot",
            "service_type": "הוט קריות",
            "status": "ממתין לתיאום",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "Hot street 9",
            },
        })

        self.assertEqual(captured["to_address"], self.app_module.NASTIA_NOTIFICATION_EMAIL)
        self.assertEqual(captured["from_address"], "nimbuskonan@gmail.com")
        self.assertIn("#0045", captured["subject"])
        self.assertIn("ממתין לתיאום", captured["subject"])
        self.assertIn("סטטוס: ממתין לתיאום", captured["body"])
        self.assertIn("מספר קריאה: 275749117", captured["body"])
        self.assertIn("שם לקוח: חיים", captured["body"])
        self.assertIn("כתובת: Hot street 9", captured["body"])
        self.assertIn("275749117", captured["html_body"])
        self.assertIn("חיים", captured["html_body"])
        self.assertIn("Hot street 9", captured["html_body"])
        self.assertEqual(captured["attachments"], [])

    def test_send_nastia_cancellation_alert_email_includes_cancelled_visit_details(self):
        captured = {}
        self.app_module.PAIS_NOTIFICATION_FROM = ""
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address
            captured["subject"] = subject
            captured["body"] = body
            captured["from_address"] = from_address
            captured["html_body"] = html_body or ""
            captured["attachments"] = attachments or []

        self.app_module.send_plain_email = fake_send_plain_email

        self.app_module.send_nastia_cancellation_alert_email(
            {
                "id": 46,
                "board_slug": "pais",
                "service_type": "מפעל הפיס",
                "status": "תואם",
                "details": {
                    "terminal_number": "8899",
                    "address": "Cancel street 5",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-10",
                    "visit_hour_from": "11:00",
                    "visit_hour_to": "12:00",
                },
            },
            {
                "id": 46,
                "board_slug": "pais",
                "service_type": "מפעל הפיס",
                "status": self.app_module.COORDINATION_PENDING_STATUS,
                "details": {
                    "terminal_number": "8899",
                    "address": "Cancel street 5",
                    "coordinated_worker": "",
                    "visit_date": "",
                    "visit_hour_from": "",
                    "visit_hour_to": "",
                },
            },
        )

        self.assertEqual(captured["to_address"], self.app_module.NASTIA_NOTIFICATION_EMAIL)
        self.assertEqual(captured["from_address"], "nimbuskonan@gmail.com")
        self.assertIn("ביטול ביקור", captured["subject"])
        self.assertIn("טכנאי שבוטל: אסף", captured["body"])
        self.assertIn("תאריך ביקור שבוטל: 2026-07-10", captured["body"])
        self.assertIn("שעת ביקור עד: 12:00", captured["body"])
        self.assertIn("מספר מסוף: 8899", captured["body"])
        self.assertIn("Cancel street 5", captured["html_body"])
        self.assertIn("אסף", captured["html_body"])
        self.assertEqual(captured["attachments"], [])

    def test_send_nastia_ticket_email_uses_runtime_notification_recipient(self):
        captured = {}
        original_nastia_notification_email = os.environ.get("NASTIA_NOTIFICATION_EMAIL")

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            captured["to_address"] = to_address

        self.app_module.send_plain_email = fake_send_plain_email

        try:
            os.environ["NASTIA_NOTIFICATION_EMAIL"] = "zura@nimbusip.com"
            self.app_module.send_nastia_ticket_email({
                "id": 47,
                "service_type": "Test",
                "status": "תואם",
                "details": {
                    "terminal_number": "1234",
                    "address": "Runtime street 1",
                    "coordinated_worker": "זורה",
                    "visit_date": "2026-09-25",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                },
            })
        finally:
            if original_nastia_notification_email is None:
                os.environ.pop("NASTIA_NOTIFICATION_EMAIL", None)
            else:
                os.environ["NASTIA_NOTIFICATION_EMAIL"] = original_nastia_notification_email

        self.assertEqual(captured["to_address"], "zura@nimbusip.com")

    def test_process_nastia_ticket_notification_returns_friendly_error_message(self):
        self.app_module.send_nastia_ticket_email = lambda ticket: (_ for _ in ()).throw(
            RuntimeError("You can only send testing emails to your own email address (zura@nimbusip.com).")
        )

        result = self.app_module.process_nastia_ticket_notification(
            {
                "id": 67,
                "board_slug": "support",
                "status": "ממתין לתיאום",
                "details": {},
            },
            {
                "id": 67,
                "board_slug": "support",
                "status": "תואם",
                "details": {
                    "coordinated_worker": "זורה",
                    "visit_date": "2026-09-25",
                    "visit_hour_from": "13:00",
                    "visit_hour_to": "14:00",
                },
            },
            actor="nastya@nimbusip.com",
            enabled=True,
        )

        self.assertTrue(result["notification_attempted"])
        self.assertFalse(result["notification_sent"])
        self.assertEqual(result["notification_error"], "יש להגדיר כתובת שולח מדומיין מאומת ב-Resend.")
        self.assertIn("You can only send testing emails", result["notification_error_detail"])

    def test_send_plain_email_retries_once_after_disconnect(self):
        original_smtp_ssl = self.app_module.smtplib.SMTP_SSL
        app_module = self.app_module
        self.app_module.RESEND_API_KEY = ""
        self.app_module.RESEND_FROM = ""
        self.app_module.SMTP_HOST = "smtp.gmail.com"
        self.app_module.SMTP_PORT = 465
        self.app_module.SMTP_USE_SSL = True
        self.app_module.SMTP_USE_TLS = False
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"
        self.app_module.SMTP_PASSWORD = "secret"
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"

        attempts = {"count": 0}
        sent_messages = []

        class FakeSMTPSSL:
            def __init__(self, host, port, timeout=20):
                self.host = host
                self.port = port
                self.timeout = timeout

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def login(self, username, password):
                attempts["login"] = (username, password)

            def send_message(self, message):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise app_module.smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
                sent_messages.append(message)

        try:
            self.app_module.smtplib.SMTP_SSL = FakeSMTPSSL
            self.app_module.send_plain_email(
                "nastya@nimbusip.com",
                "Retry test",
                "Body",
            )
        finally:
            self.app_module.smtplib.SMTP_SSL = original_smtp_ssl

        self.assertEqual(attempts["count"], 2)
        self.assertEqual(attempts["login"], ("nimbuskonan@gmail.com", "secret"))
        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0]["To"], "nastya@nimbusip.com")

    def test_send_plain_email_uses_resend_api_when_configured(self):
        captured = {}

        class FakeResponse:
            def __init__(self, ok=True, status_code=200, payload=None, text=""):
                self.ok = ok
                self.status_code = status_code
                self._payload = payload or {}
                self.text = text

            def json(self):
                return self._payload

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers or {}
            captured["json"] = json or {}
            captured["timeout"] = timeout
            return FakeResponse(ok=True, payload={"id": "email_123"})

        original_resend_api_key = os.environ.get("RESEND_API_KEY")
        original_resend_api_url = os.environ.get("RESEND_API_URL")
        original_resend_from = os.environ.get("RESEND_FROM")
        original_smtp_host = os.environ.get("SMTP_HOST")
        try:
            os.environ["RESEND_API_KEY"] = "re_test_123"
            os.environ["RESEND_API_URL"] = "https://api.resend.com/emails"
            os.environ["RESEND_FROM"] = "Nimbus <noreply@nimbusip.com>"
            os.environ["SMTP_HOST"] = ""
            self.app_module.requests.post = fake_post

            self.app_module.send_plain_email(
                "nastya@nimbusip.com",
                "Resend test",
                "Plain body",
                html_body="<strong>HTML</strong>",
                attachments=[{
                    "filename": "report.txt",
                    "content": b"hello",
                    "content_type": "text/plain",
                }],
            )
        finally:
            if original_resend_api_key is None:
                os.environ.pop("RESEND_API_KEY", None)
            else:
                os.environ["RESEND_API_KEY"] = original_resend_api_key
            if original_resend_api_url is None:
                os.environ.pop("RESEND_API_URL", None)
            else:
                os.environ["RESEND_API_URL"] = original_resend_api_url
            if original_resend_from is None:
                os.environ.pop("RESEND_FROM", None)
            else:
                os.environ["RESEND_FROM"] = original_resend_from
            if original_smtp_host is None:
                os.environ.pop("SMTP_HOST", None)
            else:
                os.environ["SMTP_HOST"] = original_smtp_host

        self.assertEqual(captured["url"], "https://api.resend.com/emails")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer re_test_123")
        self.assertEqual(captured["json"]["from"], "Nimbus <noreply@nimbusip.com>")
        self.assertEqual(captured["json"]["to"], ["nastya@nimbusip.com"])
        self.assertEqual(captured["json"]["subject"], "Resend test")
        self.assertEqual(captured["json"]["text"], "Plain body")
        self.assertEqual(captured["json"]["html"], "<strong>HTML</strong>")
        self.assertEqual(captured["json"]["attachments"][0]["filename"], "report.txt")
        self.assertEqual(captured["json"]["attachments"][0]["content"], "aGVsbG8=")
        self.assertEqual(captured["json"]["attachments"][0]["content_type"], "text/plain")
        self.assertEqual(captured["timeout"], 30)

    def test_send_plain_email_uses_resend_from_even_when_legacy_sender_is_passed(self):
        captured = {}

        class FakeResponse:
            def __init__(self):
                self.ok = True
                self.status_code = 200
                self.text = ""

            def json(self):
                return {"id": "email_legacy_sender_override"}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["json"] = json or {}
            return FakeResponse()

        original_resend_api_key = os.environ.get("RESEND_API_KEY")
        original_resend_api_url = os.environ.get("RESEND_API_URL")
        original_resend_from = os.environ.get("RESEND_FROM")
        try:
            os.environ["RESEND_API_KEY"] = "re_test_123"
            os.environ["RESEND_API_URL"] = "https://api.resend.com/emails"
            os.environ["RESEND_FROM"] = "Support <onboarding@resend.dev>"
            self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
            self.app_module.requests.post = fake_post

            self.app_module.send_plain_email(
                "nastya@nimbusip.com",
                "Resend sender priority",
                "Plain body",
                from_address="nimbuskonan@gmail.com",
            )
        finally:
            if original_resend_api_key is None:
                os.environ.pop("RESEND_API_KEY", None)
            else:
                os.environ["RESEND_API_KEY"] = original_resend_api_key
            if original_resend_api_url is None:
                os.environ.pop("RESEND_API_URL", None)
            else:
                os.environ["RESEND_API_URL"] = original_resend_api_url
            if original_resend_from is None:
                os.environ.pop("RESEND_FROM", None)
            else:
                os.environ["RESEND_FROM"] = original_resend_from

        self.assertEqual(captured["url"], "https://api.resend.com/emails")
        self.assertEqual(captured["json"]["from"], "Support <onboarding@resend.dev>")

    def test_user_friendly_email_error_returns_readable_message(self):
        message = self.app_module.user_friendly_email_error("domain is not verified")
        self.assertEqual(message, "The sender domain is not verified in Resend.")

    def test_send_plain_email_does_not_fallback_to_smtp_when_resend_sender_is_configured(self):
        original_smtp_ssl = self.app_module.smtplib.SMTP_SSL
        original_send_resend = self.app_module.send_plain_email_via_resend
        smtp_attempted = {"value": False}
        resend_attempted = {"value": False}

        class UnexpectedSMTPSSL:
            def __init__(self, *args, **kwargs):
                smtp_attempted["value"] = True
                raise AssertionError("SMTP should not be used when Resend is requested")

        def fake_send_resend(*args, **kwargs):
            resend_attempted["value"] = True
            raise RuntimeError("Resend is not configured")

        self.app_module.RESEND_API_KEY = ""
        self.app_module.RESEND_FROM = ""
        self.app_module.SMTP_HOST = "smtp.gmail.com"
        self.app_module.SMTP_PORT = 465
        self.app_module.SMTP_USE_SSL = True
        self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"
        self.app_module.SMTP_PASSWORD = "secret"
        self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
        os.environ["RESEND_FROM"] = "Support <onboarding@resend.dev>"
        os.environ.pop("RESEND_API_KEY", None)

        try:
            self.app_module.smtplib.SMTP_SSL = UnexpectedSMTPSSL
            self.app_module.send_plain_email_via_resend = fake_send_resend
            with self.assertRaisesRegex(RuntimeError, "Resend is not configured"):
                self.app_module.send_plain_email(
                    "nastya@nimbusip.com",
                    "Provider selection",
                    "Body",
                )
        finally:
            self.app_module.smtplib.SMTP_SSL = original_smtp_ssl
            self.app_module.send_plain_email_via_resend = original_send_resend
            os.environ.pop("RESEND_FROM", None)

        self.assertTrue(resend_attempted["value"])
        self.assertFalse(smtp_attempted["value"])

    def test_send_plain_email_does_not_borrow_smtp_sender_for_resend(self):
        original_resend_api_key = os.environ.get("RESEND_API_KEY")
        original_resend_from = os.environ.get("RESEND_FROM")
        original_email_from = os.environ.get("EMAIL_FROM")
        captured = {}

        class FakeResponse:
            def __init__(self):
                self.ok = True
                self.status_code = 200
                self.text = ""

            def json(self):
                return {"id": "email_resend_sender_only"}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["json"] = json or {}
            return FakeResponse()

        try:
            os.environ["RESEND_API_KEY"] = "re_test_123"
            os.environ["RESEND_FROM"] = "onboarding@resend.dev"
            os.environ.pop("EMAIL_FROM", None)
            self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
            self.app_module.requests.post = fake_post

            self.app_module.send_plain_email(
                "nastya@nimbusip.com",
                "Strict resend sender",
                "Body",
            )
        finally:
            if original_resend_api_key is None:
                os.environ.pop("RESEND_API_KEY", None)
            else:
                os.environ["RESEND_API_KEY"] = original_resend_api_key
            if original_resend_from is None:
                os.environ.pop("RESEND_FROM", None)
            else:
                os.environ["RESEND_FROM"] = original_resend_from
            if original_email_from is None:
                os.environ.pop("EMAIL_FROM", None)
            else:
                os.environ["EMAIL_FROM"] = original_email_from

        self.assertEqual(captured["json"]["from"], "onboarding@resend.dev")

    def test_send_plain_email_with_resend_key_but_without_resend_sender_does_not_fallback_to_smtp(self):
        original_smtp_ssl = self.app_module.smtplib.SMTP_SSL
        smtp_attempted = {"value": False}

        class UnexpectedSMTPSSL:
            def __init__(self, *args, **kwargs):
                smtp_attempted["value"] = True
                raise AssertionError("SMTP should not be used when Resend is selected")

        original_resend_api_key = os.environ.get("RESEND_API_KEY")
        original_resend_from = os.environ.get("RESEND_FROM")
        original_email_provider = os.environ.get("EMAIL_PROVIDER")
        try:
            os.environ["RESEND_API_KEY"] = "re_test_123"
            os.environ.pop("RESEND_FROM", None)
            os.environ.pop("EMAIL_PROVIDER", None)
            self.app_module.SMTP_HOST = "smtp.gmail.com"
            self.app_module.SMTP_PORT = 465
            self.app_module.SMTP_USE_SSL = True
            self.app_module.SMTP_USERNAME = "nimbuskonan@gmail.com"
            self.app_module.SMTP_PASSWORD = "secret"
            self.app_module.SMTP_FROM = "nimbuskonan@gmail.com"
            self.app_module.smtplib.SMTP_SSL = UnexpectedSMTPSSL

            with self.assertRaisesRegex(RuntimeError, "Resend is not configured"):
                self.app_module.send_plain_email(
                    "nastya@nimbusip.com",
                    "Missing resend sender",
                    "Body",
                )
        finally:
            self.app_module.smtplib.SMTP_SSL = original_smtp_ssl
            if original_resend_api_key is None:
                os.environ.pop("RESEND_API_KEY", None)
            else:
                os.environ["RESEND_API_KEY"] = original_resend_api_key
            if original_resend_from is None:
                os.environ.pop("RESEND_FROM", None)
            else:
                os.environ["RESEND_FROM"] = original_resend_from
            if original_email_provider is None:
                os.environ.pop("EMAIL_PROVIDER", None)
            else:
                os.environ["EMAIL_PROVIDER"] = original_email_provider

        self.assertFalse(smtp_attempted["value"])

    def test_golan_coordination_calendar_link_includes_worker_guest_email(self):
        calendar_link = self.app_module.build_pais_google_calendar_link({
            "id": 44,
            "details": {
                "terminal_number": "1234",
                "address": "Calendar road 8",
                "customer_request": "Need visit",
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-10",
                "visit_hour_from": "11:00",
                "visit_hour_to": "12:00",
            },
        })

        self.assertIsNotNone(calendar_link)
        self.assertIn("add=golan%40nimbusip.com", calendar_link)

    def test_new_worker_coordination_calendar_link_includes_worker_guest_email(self):
        calendar_link = self.app_module.build_pais_google_calendar_link({
            "id": 45,
            "details": {
                "terminal_number": "5678",
                "address": "Worker road 5",
                "customer_request": "Need installer",
                "coordinated_worker": "איציק",
                "visit_date": "2026-07-10",
                "visit_hour_from": "11:00",
                "visit_hour_to": "12:00",
            },
        })

        self.assertIsNotNone(calendar_link)
        self.assertIn("add=isaace%40nimbusip.com", calendar_link)

    def test_calendar_link_includes_address_and_contact_details(self):
        calendar_link = self.app_module.build_pais_google_calendar_link({
            "id": 46,
            "board_slug": "pais",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "contact_name": "Dana",
                "contact_phone": "0501234567",
                "customer_request": "Need visit",
                "coordinated_worker": "אסף",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
            },
        })

        self.assertIsNotNone(calendar_link)
        query = parse_qs(urlparse(calendar_link).query)
        details_value = unquote(query["details"][0])
        self.assertIn("כתובת: Email street 4", details_value)
        self.assertIn("איש קשר: Dana 0501234567", details_value)
        self.assertEqual(query["location"][0], "Email street 4")

    def test_send_daily_technician_reminders_groups_tickets_marks_delivery_and_avoids_duplicates(self):
        self.app_module.israel_now = lambda: datetime(2026, 9, 28, 8, 30, tzinfo=ZoneInfo("Asia/Jerusalem"))
        self.app_module.SUPPORT_APP_BASE_URL = "https://multi-services-gilt.vercel.app"
        sent_messages = []

        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            sent_messages.append({
                "to_address": to_address,
                "subject": subject,
                "body": body,
                "from_address": from_address,
                "html_body": html_body or "",
            })

        self.app_module.send_plain_email = fake_send_plain_email

        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 66,
                "board_slug": "pais",
                "created_at": "2026-09-27T11:00:00+03:00",
                "created_at_display": "27/09/2026 11:00",
                "creator": "נסטיה",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "נסטיה",
                "details": {
                    "terminal_number": "9988",
                    "address": "רחוב הבדיקה 1",
                    "contact_name": "דנה",
                    "contact_phone": "0501234567",
                    "customer_request": "בדיקת מסוף",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-09-28",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 49,
                "board_slug": "pais",
                "created_at": "2026-09-27T12:00:00+03:00",
                "created_at_display": "27/09/2026 12:00",
                "creator": "נסטיה",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "נסטיה",
                "details": {
                    "terminal_number": "5544",
                    "address": "רחוב הבדיקה 2",
                    "contact_name": "אורן",
                    "contact_phone": "0529876543",
                    "customer_request": "בדיקת תקשורת",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-09-28",
                    "visit_hour_from": "10:00",
                    "visit_hour_to": "11:00",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 77,
                "board_slug": "hot-kiryot",
                "created_at": "2026-09-27T13:00:00+03:00",
                "created_at_display": "27/09/2026 13:00",
                "creator": "נסטיה",
                "ticket_type": "שירות",
                "service_type": "הוט קריאות",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "תואם",
                "assigned_to": "נסטיה",
                "details": {
                    "call_number": "275749117",
                    "customer_name": "חיים",
                    "address": "רחוב הוט 9",
                    "on_site_contact": "חיים 0500000000",
                    "issue_summary": "אין חיוג",
                    "coordinated_worker": "גולן",
                    "visit_date": "2026-09-28",
                    "visit_hour_from": "12:00",
                    "visit_hour_to": "13:00",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        result = self.app_module.send_daily_technician_reminders()

        self.assertTrue(result["ok"])
        self.assertEqual(len(result["sent"]), 2)
        self.assertEqual(len(sent_messages), 2)

        assaf_message = next(message for message in sent_messages if message["to_address"] == "assafh@nimbusip.com")
        golan_message = next(message for message in sent_messages if message["to_address"] == "golan@nimbusip.com")

        self.assertIn("0066", assaf_message["subject"])
        self.assertIn("0049", assaf_message["subject"])
        self.assertIn("מפעל הפיס", assaf_message["body"])
        self.assertIn("רחוב הבדיקה 1", assaf_message["body"])
        self.assertIn("0501234567", assaf_message["body"])
        self.assertIn("https://multi-services-gilt.vercel.app", assaf_message["body"])
        self.assertIn("מעבר לקריאה באפליקציה", assaf_message["html_body"])
        self.assertIn("הוט קריאות", golan_message["body"])
        self.assertIn("275749117", golan_message["subject"])
        self.assertIn("רחוב הוט 9", golan_message["html_body"])

        persisted = self.app_module.load_support_tickets()
        assaf_ticket = next(ticket for ticket in persisted if ticket["id"] == 66)
        self.assertTrue(any(update.get("field") == self.app_module.TECHNICIAN_REMINDER_UPDATE_FIELD for update in assaf_ticket["updates"]))

        second_result = self.app_module.send_daily_technician_reminders()
        self.assertTrue(second_result["ok"])
        self.assertEqual(second_result["sent"], [])
        self.assertEqual(len(sent_messages), 2)

    def test_technician_reminders_cron_route_requires_token_and_supports_force_run(self):
        self.app_module.israel_now = lambda: datetime(2026, 9, 28, 7, 30, tzinfo=ZoneInfo("Asia/Jerusalem"))
        self.app_module.TECHNICIAN_REMINDER_CRON_TOKEN = "cron-secret"
        self.app_module.SUPPORT_APP_BASE_URL = "https://multi-services-gilt.vercel.app"
        sent_messages = []
        self.app_module.send_plain_email = lambda *args, **kwargs: sent_messages.append((args, kwargs))

        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 88,
            "board_slug": "pais",
            "created_at": "2026-09-27T11:00:00+03:00",
            "created_at_display": "27/09/2026 11:00",
            "creator": "נסטיה",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "1234",
                "address": "רחוב כרון 3",
                "contact_name": "יוסי",
                "contact_phone": "0508888888",
                "customer_request": "בדיקה",
                "coordinated_worker": "אסף",
                "visit_date": "2026-09-28",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        unauthorized = self.client.get("/api/cron/technician-reminders?date=2026-09-28&force=1")
        self.assertEqual(unauthorized.status_code, 401)

        response = self.client.get(
            "/api/cron/technician-reminders?date=2026-09-28&force=1",
            headers={"Authorization": "Bearer cron-secret"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["sent"]), 1)
        self.assertEqual(len(sent_messages), 1)

    def test_hot_coordination_changes_trigger_notification_email(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריאות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתאום",
            "assigned_to": "נסטיה",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "האופה 1, נתניה",
                "issue_summary": "PANCODE לא עובד",
                "technician_actions": "בדיקות",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_ticket_email = lambda ticket: sent_tickets.append(ticket)

        self.login("nastia@nimbusip.com", password="tygeydfuyw5t3g")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "source_page_mode": "nastia",
                "source_ticket_queue": "nastia",
                "status": "תואם",
                "details": {
                    "technician_actions": "בדיקות",
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-07-09",
                    "visit_hour_from": "09:00",
                    "visit_hour_to": "10:00",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)
        self.assertEqual(sent_tickets[0]["details"]["call_number"], "275749117")

    def test_assigned_technician_field_report_requires_hot_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-07-08T09:10:00+03:00",
            "created_at_display": "08/07/2026 09:10",
            "creator": "Admin",
            "ticket_type": "תקלה",
            "service_type": "מצלמות",
            "domain": "",
            "priority": "Medium",
            "description": "Need visit",
            "solution": "",
            "status": "תואם",
            "assigned_to": "ניר",
            "details": {
                "coordinated_worker": "גולן",
                "visit_date": "2026-07-09",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.login("golan@nimbusip.com", "0503009456!")

        response = self.client.post(
            "/support-tickets-field-report",
            json={
                "ticket_id": 2,
                "nimbus_customer_name": "לקוח",
                "contact_first_name": "לקוח",
                "installation_address": "רחוב 1",
                "phone": "0501234567",
                "technician_name": "גולן",
                "technician_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
                "customer_signature_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("הוט ופיס", response.get_json()["message"])

    def test_pais_coordination_status_change_sends_waiting_alert_to_nastya(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "ניר",
            "details": {
                "terminal_number": "9988",
                "address": "Email street 4",
                "customer_request": "לקוח מבקש תיאום",
                "actions_taken": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_waiting_alert_email = lambda ticket: sent_tickets.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.COORDINATION_PENDING_STATUS,
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], self.app_module.COORDINATION_PENDING_STATUS)
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)

    def test_hot_coordination_status_change_sends_waiting_alert_to_nastya(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "hot-kiryot",
            "created_at": "2026-07-08T09:00:00+03:00",
            "created_at_display": "08/07/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "הוט קריות",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "ניר",
            "details": {
                "call_number": "275749117",
                "customer_name": "חיים",
                "address": "Hot street 9",
                "issue_summary": "PANCODE לא עובד",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        sent_tickets = []
        self.app_module.send_nastia_waiting_alert_email = lambda ticket: sent_tickets.append(ticket)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.COORDINATION_PENDING_STATUS,
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], self.app_module.COORDINATION_PENDING_STATUS)
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertEqual(len(sent_tickets), 1)
        self.assertEqual(sent_tickets[0]["details"]["call_number"], "275749117")

    def test_extended_assignee_list_is_available(self):
        self.assertIn("יצחק.ק", self.app_module.SUPPORT_USERS)
        self.assertIn("זורה", self.app_module.SUPPORT_USERS)
        self.assertIn("מוסטפה.א", self.app_module.SUPPORT_USERS)
        self.assertIn("מוסטפה.ח", self.app_module.SUPPORT_USERS)
        self.assertIn("נסטיה", self.app_module.SUPPORT_USERS)
        self.assertIn(self.app_module.COORDINATION_PENDING_STATUS, self.app_module.PAIS_STATUSES)
        self.assertIn("אין מענה", self.app_module.PAIS_STATUSES)
        self.assertIn(self.app_module.CANCELLED_TICKET_STATUS, self.app_module.PAIS_STATUSES)

    def test_pais_report_filters_by_status_and_date(self):
        tickets = self.app_module.load_support_tickets()
        tickets.extend([
            {
                "id": 2,
                "board_slug": "pais",
                "created_at": "2026-07-08T09:00:00+03:00",
                "created_at_display": "08/07/2026 09:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "בוצע",
                "assigned_to": "ניר",
                "details": {
                    "terminal_number": "2001",
                    "address": "A",
                    "customer_request": "R1",
                    "actions_taken": "A1",
                },
                "attachments": [],
                "updates": [],
            },
            {
                "id": 3,
                "board_slug": "pais",
                "created_at": "2026-07-08T10:00:00+03:00",
                "created_at_display": "08/07/2026 10:00",
                "creator": "Admin",
                "ticket_type": "שירות",
                "service_type": "מפעל הפיס",
                "domain": "",
                "priority": "Medium",
                "description": "",
                "solution": "",
                "status": "ממתין",
                "assigned_to": "זורה",
                "details": {
                    "terminal_number": "2002",
                    "address": "B",
                    "customer_request": "R2",
                    "actions_taken": "A2",
                },
                "attachments": [],
                "updates": [],
            },
        ])
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.get(
            "/pais-tickets-report-data?period=daily&status=בוצע&date_from=2026-07-08&date_to=2026-07-08"
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["done"], 1)
        self.assertEqual(payload["summary"]["total"], 1)
        self.assertEqual(len(payload["tickets"]), 1)
        self.assertEqual(payload["tickets"][0]["details"]["terminal_number"], "2001")

    def test_technician_support_user_choices_canonicalize_legacy_names_without_duplicates(self):
        users = self.app_module.technician_support_user_choices([
            {
                "assigned_to": "איציק",
                "details": {"coordinated_worker": "זוהרה"},
            },
            {
                "assigned_to": "יצחק.ק",
                "details": {"coordinated_worker": "זורה"},
            },
        ])

        self.assertEqual(users.count("יצחק.ק"), 1)
        self.assertEqual(users.count("זורה"), 1)
        self.assertIn("גולן", users)

    def test_support_ticket_assignee_choices_include_workers_alongside_active_profiles(self):
        with patch.object(self.app_module, "list_user_profiles", return_value=[
            {"active": True, "full_name": "Admin"},
            {"active": True, "full_name": "נסטיה"},
        ]):
            users = self.app_module.support_ticket_assignee_choices([])

        self.assertIn("Admin", users)
        self.assertIn("נסטיה", users)
        self.assertIn("גולן", users)
        self.assertEqual(users.count("גולן"), 1)

    def test_only_admin_or_nastya_can_set_cancelled_status(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-10-04T09:00:00+03:00",
            "created_at_display": "04/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "6002",
                "address": "Scheduled address",
                "customer_request": "R5",
                "actions_taken": "",
                "coordinated_worker": "גולן",
                "visit_date": "2026-10-10",
                "visit_hour_from": "09:00",
                "visit_hour_to": "10:00",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("eugeni@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.CANCELLED_TICKET_STATUS,
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.get_json()["ok"])

    def test_cancelled_status_cannot_replace_done_status(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-10-04T09:00:00+03:00",
            "created_at_display": "04/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "בוצע",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "7002",
                "address": "Done street 1",
                "customer_request": "Need visit",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-10-10",
                "visit_hour_from": "11:00",
                "visit_hour_to": "12:00",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.CANCELLED_TICKET_STATUS,
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("סטטוס בוצע", response.get_json()["message"])

    def test_technician_can_save_visit_summary_on_support_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-10-12T09:00:00+03:00",
            "created_at_display": "12/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מרכזייה",
            "domain": "example.com",
            "priority": "Medium",
            "description": "בעיה בקו",
            "solution": "",
            "status": "Waiting",
            "assigned_to": "אסף",
            "details": {
                "customer_type": "לקוח נימבוס",
                "service_mode": "",
                "business_name": "",
                "service_contact": "",
                "service_address": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-10-12",
                "visit_hour_from": "10:00",
                "visit_hour_to": "11:00",
                "visit_summary": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        self.login("assafh@nimbusip.com", "0523111777!")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "visit_summary": "בוצע איפוס והקו חזר לעבוד",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["details"]["visit_summary"], "בוצע איפוס והקו חזר לעבוד")

    def test_hot_long_visit_summary_persists_after_reload(self):
        tickets = self.app_module.load_support_tickets()
        ticket = copy.deepcopy(tickets[0])
        ticket.update({
            "id": 2,
            "board_slug": "hot-kiryot",
            "status": "תואם",
            "assigned_to": "גולן",
            "details": {"visit_summary": ""},
        })
        tickets.append(ticket)
        self.app_module.save_support_tickets(tickets)
        summary = ("\u05e1\u05d9\u05db\u05d5\u05dd \u05d1\u05d9\u05e7\u05d5\u05e8: WIFI 100/100 MB; RJ45\n" * 100).strip()
        for email, password in [
            ("admin@nimbusip.com", "secret123"),
            ("golan@nimbusip.com", "0503009456!"),
        ]:
            with self.subTest(email=email):
                self.login(email, password)
                for value in [summary, ""]:
                    response = self.client.post(
                        "/support-tickets-update",
                        json={"ticket_id": 2, "status": "בוצע", "details": {"visit_summary": value}},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json()["ticket"]["details"]["visit_summary"], value)
                    saved = next(item for item in self.app_module.load_support_tickets() if item["id"] == 2)
                    self.assertEqual(saved["details"]["visit_summary"], value)

    def test_new_tickets_include_visit_summary_field(self):
        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-create",
            data={
                "board_slug": "pais",
                "terminal_number": "5551",
                "address": "רחוב הבדיקה 1",
                "customer_request": "נדרש ביקור",
                "actions_taken": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIn("visit_summary", payload["ticket"]["details"])
        self.assertEqual(payload["ticket"]["details"]["visit_summary"], "")

    def test_assigned_technician_done_status_emails_nastya_on_support_ticket(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "support",
            "created_at": "2026-10-12T09:00:00+03:00",
            "created_at_display": "12/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מרכזייה",
            "domain": "example.com",
            "priority": "Medium",
            "description": "בעיה בקו",
            "solution": "",
            "status": "ממתין",
            "assigned_to": "אסף",
            "details": {
                "customer_type": "לקוח נימבוס",
                "service_mode": "",
                "business_name": "",
                "service_contact": "",
                "service_address": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-10-12",
                "visit_hour_from": "10:00",
                "visit_hour_to": "11:00",
                "visit_summary": "",
                "failure_notes": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        sent_to = []
        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            sent_to.append(to_address)

        self.app_module.send_plain_email = fake_send_plain_email

        self.login("assafh@nimbusip.com", "0523111777!")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "בוצע",
                "details": {
                    "visit_summary": "טופל והקו חזר לעבוד",
                    "failure_notes": "",
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertIn("nastya@nimbusip.com", sent_to)
        self.assertIn("assafh@nimbusip.com", sent_to)
        self.assertIn("nastya@nimbusip.com", payload["ticket"]["notification_recipients"])
        self.assertIn("assafh@nimbusip.com", payload["ticket"]["notification_recipients"])

    def test_all_technician_workers_have_notification_emails(self):
        expected_workers = {self.app_module.canonical_support_user_name(name) for name in self.app_module.TECHNICIAN_SUPPORT_USERS}
        mapped_workers = {self.app_module.canonical_support_user_name(name) for name in self.app_module.TECHNICIAN_NOTIFICATION_EMAILS.keys()}

        self.assertTrue(expected_workers.issubset(mapped_workers))
        for worker_name in expected_workers:
            self.assertTrue(self.app_module.technician_notification_email(worker_name))

    def test_coordinated_status_emails_nastya_and_selected_worker(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-10-04T09:00:00+03:00",
            "created_at_display": "04/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "ממתין לתיאום",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "7788",
                "address": "Coordination street 8",
                "customer_request": "Need technician visit",
                "actions_taken": "",
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        sent_to = []
        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            sent_to.append(to_address)

        self.app_module.send_plain_email = fake_send_plain_email

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": "תואם",
                "details": {
                    "coordinated_worker": "אסף",
                    "visit_date": "2026-10-12",
                    "visit_hour_from": "16:00",
                    "visit_hour_to": "17:00",
                },
                "source_page_mode": "nastia",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], "תואם")
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "אסף")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertIn("nastya@nimbusip.com", sent_to)
        self.assertIn("assafh@nimbusip.com", sent_to)
        self.assertIn("nastya@nimbusip.com", payload["ticket"]["notification_recipients"])
        self.assertIn("assafh@nimbusip.com", payload["ticket"]["notification_recipients"])
        self.assertIn("nastya@nimbusip.com", payload["ticket"]["notification_message"])
        self.assertIn("assafh@nimbusip.com", payload["ticket"]["notification_message"])

    def test_cancelled_status_clears_coordination_and_emails_nastya_and_worker(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "board_slug": "pais",
            "created_at": "2026-10-04T09:00:00+03:00",
            "created_at_display": "04/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שירות",
            "service_type": "מפעל הפיס",
            "domain": "",
            "priority": "Medium",
            "description": "",
            "solution": "",
            "status": "תואם",
            "assigned_to": "נסטיה",
            "details": {
                "terminal_number": "8899",
                "address": "Cancel street 5",
                "customer_request": "Need visit",
                "actions_taken": "",
                "coordinated_worker": "אסף",
                "visit_date": "2026-10-10",
                "visit_hour_from": "11:00",
                "visit_hour_to": "12:00",
            },
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)

        sent_to = []
        def fake_send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
            sent_to.append(to_address)

        self.app_module.send_plain_email = fake_send_plain_email

        self.login("admin@nimbusip.com")
        response = self.client.post(
            "/support-tickets-update",
            json={
                "ticket_id": 2,
                "status": self.app_module.CANCELLED_TICKET_STATUS,
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["ticket"]["status"], self.app_module.CANCELLED_TICKET_STATUS)
        self.assertEqual(payload["ticket"]["details"]["coordinated_worker"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_date"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_from"], "")
        self.assertEqual(payload["ticket"]["details"]["visit_hour_to"], "")
        self.assertTrue(payload["ticket"]["notification_attempted"])
        self.assertTrue(payload["ticket"]["notification_sent"])
        self.assertIn("nastya@nimbusip.com", sent_to)
        self.assertIn("assafh@nimbusip.com", sent_to)
        self.assertIn("nastya@nimbusip.com", payload["ticket"]["notification_recipients"])
        self.assertIn("assafh@nimbusip.com", payload["ticket"]["notification_recipients"])
        self.assertIn("nastya@nimbusip.com", payload["ticket"]["notification_message"])
        self.assertIn("assafh@nimbusip.com", payload["ticket"]["notification_message"])

    def test_push_subscriptions_subscribe_allows_ticket_only_users(self):
        captured = {}

        def fake_upsert(subscription, user_email="", support_user="", full_name="", user_agent=""):
            captured["subscription"] = subscription
            captured["user_email"] = user_email
            captured["support_user"] = support_user
            captured["full_name"] = full_name
            return subscription

        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "golan@nimbusip.com"
            session["role"] = "assigned_technician"
            session["full_name"] = "Golan"
            session["allowed_pages"] = ["pais_tickets"]

        subscription = {
            "endpoint": "https://example.com/push/123",
            "keys": {
                "p256dh": "key-123",
                "auth": "auth-123",
            },
        }

        with patch.object(self.app_module, "web_push_enabled", return_value=True), patch.object(self.app_module, "upsert_push_subscription", side_effect=fake_upsert):
            response = self.client.post("/push-subscriptions/subscribe", json={"subscription": subscription})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(captured["user_email"], "golan@nimbusip.com")
        self.assertEqual(captured["support_user"], "גולן")
        self.assertEqual(captured["full_name"], "Golan")
        self.assertEqual(captured["subscription"]["endpoint"], subscription["endpoint"])

    def test_push_subscriptions_subscribe_normalizes_numeric_suffix_user(self):
        captured = {}

        def fake_upsert(subscription, user_email="", support_user="", full_name="", user_agent=""):
            captured["support_user"] = support_user
            captured["full_name"] = full_name
            return subscription

        with self.client.session_transaction() as session:
            session["logged_in"] = True
            session["username"] = "zura332@gmail.com"
            session["role"] = "assigned_technician"
            session["allowed_pages"] = ["pais_tickets"]

        subscription = {
            "endpoint": "https://example.com/push/zura332",
            "keys": {
                "p256dh": "key-zura332",
                "auth": "auth-zura332",
            },
        }

        with patch.object(self.app_module, "web_push_enabled", return_value=True), patch.object(self.app_module, "upsert_push_subscription", side_effect=fake_upsert):
            response = self.client.post("/push-subscriptions/subscribe", json={"subscription": subscription})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured["support_user"], "זורה")
        self.assertEqual(captured["full_name"], "זורה")

    def test_support_users_send_test_push_returns_delivery_details(self):
        self.login("admin@nimbusip.com")

        with patch.object(self.app_module, "web_push_enabled", return_value=True), patch.object(
            self.app_module,
            "send_support_user_push_notification",
            return_value={"ok": True, "sent": 1, "subscriptions": 2, "support_user": "זורה"},
        ) as mocked_send:
            response = self.client.post(
                "/support-users-send-test-push",
                json={"support_user": "זורה תמיכה", "title": "בדיקת Push", "body": "בדיקה ידנית"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["support_user"], "זורה")
        self.assertEqual(payload["sent"], 1)
        self.assertEqual(payload["subscriptions"], 2)
        mocked_send.assert_called_once()

    def test_support_users_send_test_push_returns_conflict_without_subscriptions(self):
        self.login("admin@nimbusip.com")

        with patch.object(self.app_module, "web_push_enabled", return_value=True), patch.object(
            self.app_module,
            "send_support_user_push_notification",
            return_value={"ok": False, "sent": 0, "subscriptions": 0, "support_user": "זורה", "reason": "no_subscriptions"},
        ):
            response = self.client.post("/support-users-send-test-push", json={"support_user": "זורה תמיכה"})

        self.assertEqual(response.status_code, 409)
        payload = response.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["reason"], "no_subscriptions")
        self.assertEqual(payload["support_user"], "זורה")

    def test_support_tickets_data_can_skip_meta_payload(self):
        self.login("admin@nimbusip.com")

        response = self.client.get("/support-tickets-data?board=support&include_meta=0")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIn("tickets", payload)
        self.assertIn("background", payload)
        self.assertNotIn("stats", payload)
        self.assertNotIn("next_id", payload)
        self.assertNotIn("users", payload)

    def test_support_tickets_meta_data_returns_meta_without_ticket_rows(self):
        self.login("admin@nimbusip.com")

        response = self.client.get("/support-tickets-meta-data?board=support")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIn("stats", payload)
        self.assertIn("next_id", payload)
        self.assertIn("users", payload)
        self.assertNotIn("tickets", payload)

    def test_nastia_initial_load_includes_pending_coordination_from_previous_months(self):
        self.app_module.israel_now = lambda: datetime(2026, 11, 8, 12, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        tickets = self.app_module.load_support_tickets()
        for ticket_id, board, created_at, status in (
            (2, "pais", "2026-10-31T09:00:00+03:00", "ממתין לתיאום"),
            (3, "hot-kiryot", "2026-01-01T09:00:00+02:00", "ממתין לתאום"),
            (4, "pais", "2026-11-02T09:00:00+02:00", "ממתין לתיאום"),
            (5, "pais", "2026-10-30T09:00:00+02:00", "בוצע"),
            (6, "pais", "2026-11-03T09:00:00+02:00", "בוצע"),
        ):
            tickets.append({
                "id": ticket_id,
                "board_slug": board,
                "created_at": created_at,
                "creator": "Admin",
                "status": status,
                "assigned_to": "",
                "details": {"visit_date": "2026-10-30"} if status == "בוצע" else {},
                "attachments": [],
                "updates": [],
            })
        self.app_module.save_support_tickets(tickets)
        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=pais&queue=nastia&window=current_month&summaries=1")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [4, 3, 2, 6])
        self.assertTrue(all(not ticket["has_full_details"] for ticket in payload["tickets"]))

        # Explicit date filters still apply when the user chooses a range.
        filtered = self.client.get("/support-tickets-data?board=pais&queue=nastia&window=current_month&summaries=1&date_from=2026-11-01").get_json()
        self.assertEqual([ticket["id"] for ticket in filtered["tickets"]], [4, 6])
        # Other boards retain their ordinary monthly loading behavior.
        pais = self.client.get("/support-tickets-data?board=pais&window=current_month&summaries=1").get_json()
        self.assertEqual({ticket["id"] for ticket in pais["tickets"]}, {4, 6})

    def test_ticket_search_finds_previous_months_using_each_boards_existing_fields(self):
        self.app_module.israel_now = lambda: datetime(2026, 11, 8, 12, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
        self.login("admin@nimbusip.com")
        for board, search_field in (("pais", "terminal_number"), ("pais", "address"),
                                    ("hot-kiryot", "call_number"), ("hot-kiryot", "customer_name"),
                                    ("support", "business_name")):
            with self.subTest(board=board, search_field=search_field):
                tickets = []
                for ticket_id, created_at, match in (
                    (2, "2026-10-01T09:00:00+03:00", "find-me"),
                    (3, "2026-11-02T09:00:00+02:00", "find-me"),
                    (4, "2026-10-03T09:00:00+03:00", "unrelated"),
                ):
                    tickets.append({
                        "id": ticket_id, "board_slug": board, "created_at": created_at,
                        "creator": "Admin", "status": "ממתין", "assigned_to": "",
                        "description": "find-me" if ticket_id == 4 and board != "support" else "",
                        "details": {search_field: match}, "attachments": [], "updates": [],
                    })
                self.app_module.save_support_tickets(tickets)
                params = {"board": board, "window": "current_month", "summaries": "1", "search": "find-me"}
                response = self.client.get("/support-tickets-data", query_string=params)
                self.assertEqual(response.status_code, 200)
                payload = response.get_json()
                self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [3, 2])
                self.assertEqual(payload["background"]["mode"], "all")
                dated = self.client.get("/support-tickets-data", query_string={**params, "date_from": "2026-11-01"}).get_json()
                self.assertEqual([ticket["id"] for ticket in dated["tickets"]], [3])
                monthly = self.client.get("/support-tickets-data", query_string={**params, "search": "  "}).get_json()
                self.assertEqual([ticket["id"] for ticket in monthly["tickets"]], [3])

    def test_support_tickets_data_can_stage_current_month_before_older_tickets(self):
        tickets = self.app_module.load_support_tickets()
        tickets.append({
            "id": 2,
            "created_at": "2026-10-03T09:00:00+03:00",
            "created_at_display": "03/10/2026 09:00",
            "creator": "Admin",
            "ticket_type": "שאלה",
            "service_type": "מרכזייה",
            "domain": "october.example",
            "priority": "Medium",
            "description": "Current month ticket",
            "solution": "",
            "status": "Waiting",
            "assigned_to": "",
            "attachments": [],
            "updates": [],
        })
        self.app_module.save_support_tickets(tickets)
        self.app_module.israel_now = lambda: datetime(2026, 10, 15, 12, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))

        self.login("admin@nimbusip.com")
        response = self.client.get("/support-tickets-data?board=support&window=current_month&summaries=1")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual([ticket["id"] for ticket in payload["tickets"]], [2])
        self.assertFalse(payload["tickets"][0]["has_full_details"])
        self.assertEqual(payload["tickets"][0]["updates"], [])
        self.assertTrue(payload["background"]["has_more"])
        self.assertEqual(payload["background"]["next_before_id"], 1)

    def test_support_ticket_detail_data_returns_full_ticket_payload(self):
        self.login("admin@nimbusip.com")
        response = self.client.get("/support-ticket-detail-data/1?board=support")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["ticket"]["has_full_details"])
        self.assertEqual(payload["ticket"]["id"], 1)
        self.assertEqual(len(payload["ticket"]["attachments"]), 1)

if __name__ == "__main__":
    unittest.main()
