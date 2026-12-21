import importlib
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime


def install_import_stubs():
    if "gspread" not in sys.modules:
        gspread = types.ModuleType("gspread")
        gspread.exceptions = types.ModuleType("gspread.exceptions")
        gspread.exceptions.APIError = type("APIError", (Exception,), {})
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
        colors.white = "#ffffff"
        colors.HexColor = lambda value: value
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
        styles.ParagraphStyle = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        styles.getSampleStyleSheet = lambda: {}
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
        pdfmetrics.getRegisteredFontNames = lambda: []
        sys.modules["reportlab.pdfbase.pdfmetrics"] = pdfmetrics

    if "reportlab.pdfbase.ttfonts" not in sys.modules:
        ttfonts = types.ModuleType("reportlab.pdfbase.ttfonts")

        class TTFont:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs

        ttfonts.TTFont = TTFont
        sys.modules["reportlab.pdfbase.ttfonts"] = ttfonts

    if "reportlab.platypus" not in sys.modules:
        platypus = types.ModuleType("reportlab.platypus")
        platypus.Image = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        platypus.Paragraph = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        platypus.SimpleDocTemplate = object
        platypus.Spacer = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        platypus.Table = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        platypus.TableStyle = lambda *args, **kwargs: {"args": args, "kwargs": kwargs}
        sys.modules["reportlab.platypus"] = platypus


class FakeJsonResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeWebhookResponse:
    def raise_for_status(self):
        return None


class FailingWebhookResponse:
    def __init__(self, status_code=400, text="Webhook rejected DID", payload=None):
        self.status_code = status_code
        self.text = text
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("No JSON payload")
        return self._payload

    def raise_for_status(self):
        raise self._build_error()

    def _build_error(self):
        error = self._requests_http_error(f"{self.status_code} Error")
        error.response = self
        return error

    @staticmethod
    def _requests_http_error(message):
        import requests

        return requests.HTTPError(message)


class SmsStatusDoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        install_import_stubs()
        os.environ["SECRET_KEY"] = "test-secret-key"
        os.environ["APP_PASSWORD"] = "secret123"
        import app as app_module

        cls.app_module = importlib.reload(app_module)

    def setUp(self):
        self.app_module.app.config["TESTING"] = True
        self.client = self.app_module.app.test_client()
        self.app_module.invalidate_sms_sheet_cache()
        self.original_vercel = os.environ.get("VERCEL")
        self.original_get_gspread_client = self.app_module.get_gspread_client
        self.original_append_log = self.app_module.append_log
        self.original_gspread_utils = getattr(self.app_module.gspread, "utils", None)
        self.original_supabase_request = self.app_module._supabase_request
        self.original_supabase_url = self.app_module.SUPABASE_URL
        self.original_supabase_key = self.app_module.SUPABASE_KEY
        self.app_module.SUPABASE_KEY = ""
        self.original_inforu_log_table = self.app_module.INFORU_LOG_TABLE
        self.original_inforu_did_column = self.app_module.INFORU_LOG_DID_COLUMN
        self.original_inforu_sent_at_column = self.app_module.INFORU_LOG_SENT_AT_COLUMN
        self.original_inforu_table_cache = self.app_module._INFORU_LOG_TABLE_CACHE
        self.original_parse_local_inforu_log_entries = self.app_module.parse_local_inforu_log_entries
        self.original_append_local_inforu_log_entries = self.app_module.append_local_inforu_log_entries
        self.original_inforu_sent_numbers = self.app_module.inforu_sent_numbers
        self.original_token_inforu = self.app_module.TOKEN_INFORU
        self.original_requests_post = self.app_module.requests.post

    def tearDown(self):
        self.app_module.invalidate_sms_sheet_cache()
        self.app_module.get_gspread_client = self.original_get_gspread_client
        self.app_module.append_log = self.original_append_log
        self.app_module._supabase_request = self.original_supabase_request
        self.app_module.SUPABASE_URL = self.original_supabase_url
        self.app_module.SUPABASE_KEY = self.original_supabase_key
        self.app_module.INFORU_LOG_TABLE = self.original_inforu_log_table
        self.app_module.INFORU_LOG_DID_COLUMN = self.original_inforu_did_column
        self.app_module.INFORU_LOG_SENT_AT_COLUMN = self.original_inforu_sent_at_column
        self.app_module._INFORU_LOG_TABLE_CACHE = self.original_inforu_table_cache
        self.app_module.parse_local_inforu_log_entries = self.original_parse_local_inforu_log_entries
        self.app_module.append_local_inforu_log_entries = self.original_append_local_inforu_log_entries
        self.app_module.inforu_sent_numbers = self.original_inforu_sent_numbers
        self.app_module.TOKEN_INFORU = self.original_token_inforu
        self.app_module.requests.post = self.original_requests_post
        if self.original_gspread_utils is None:
            if hasattr(self.app_module.gspread, "utils"):
                delattr(self.app_module.gspread, "utils")
        else:
            self.app_module.gspread.utils = self.original_gspread_utils
        if self.original_vercel is None:
            os.environ.pop("VERCEL", None)
        else:
            os.environ["VERCEL"] = self.original_vercel

    def login(self):
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="admin@nimbusip.com", allowed_pages=["sms"])

    def test_app_log_path_uses_temp_directory_on_vercel(self):
        os.environ["VERCEL"] = "1"

        path = self.app_module.app_log_path("created.log")

        self.assertIn(tempfile.gettempdir(), path)
        self.assertTrue(path.endswith("created.log"))

    def test_mark_done_updates_sheets_even_when_log_write_fails(self):
        class FakeWorksheet:
            def __init__(self):
                self.updates = []

            def batch_update(self, updates):
                self.updates.extend(updates)

        class FakeSpreadsheet:
            def __init__(self, app_module):
                self.app_module = app_module
                self.sms = FakeWorksheet()
                self.cgr = FakeWorksheet()

            def worksheet(self, name):
                if name == self.app_module.SHEET_NAME:
                    return self.sms
                if name == self.app_module.CGR_SHEET_NAME:
                    return self.cgr
                raise AssertionError(f"Unexpected worksheet request: {name}")

        class FakeClient:
            def __init__(self, spreadsheet):
                self.spreadsheet = spreadsheet

            def open_by_key(self, key):
                self.last_key = key
                return self.spreadsheet

        today = datetime.now().strftime("%Y-%m-%d")
        spreadsheet = FakeSpreadsheet(self.app_module)
        self.app_module.get_gspread_client = lambda: FakeClient(spreadsheet)
        self.app_module.append_log = lambda customers: (_ for _ in ()).throw(OSError("read only file system"))
        self.app_module.gspread.utils = types.SimpleNamespace(
            rowcol_to_a1=lambda row, col: f"{chr(64 + col)}{row}"
        )

        self.login()
        response = self.client.post(
            "/mark-done",
            json={
                "customers": [
                    {
                        "sheet_row": 5,
                        "name": "Client One",
                        "domain": "6404",
                        "did": "046116362",
                        "cgr_row": 7,
                    }
                ]
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["updated"], 1)
        self.assertEqual(
            spreadsheet.sms.updates,
            [{"range": "H5", "values": [[self.app_module.STATUS_DONE]]}],
        )
        self.assertEqual(
            spreadsheet.cgr.updates,
            [{"range": "C7:E7", "values": [["6404", today, True]]}],
        )

    def test_load_data_marks_empty_sms_text_as_not_transferred_and_hides_row(self):
        class FakeSmsWorksheet:
            def __init__(self, rows):
                self.rows = rows
                self.updates = []

            def get_all_values(self):
                return self.rows

            def batch_update(self, updates):
                self.updates.extend(updates)

        class FakeCgrWorksheet:
            def get(self, _range):
                return [["0772135377", "TRUE", ""]]

        class FakeSpreadsheet:
            def __init__(self, app_module):
                self.app_module = app_module
                self.sms = FakeSmsWorksheet(
                    [
                        ["name", "id", "", "", "", "", "", "status", "", "text", "k"],
                        ["Empty Text Customer", "123", "", "", "", "", "", app_module.STATUS_PENDING, "", "", app_module.K_REQUIRED_VALUE],
                        ["Ready Customer", "456", "", "", "", "", "", app_module.STATUS_PENDING, "", "Hello SMS", app_module.K_REQUIRED_VALUE],
                    ]
                )
                self.cgr = FakeCgrWorksheet()

            def worksheet(self, name):
                if name == self.app_module.SHEET_NAME:
                    return self.sms
                if name == self.app_module.CGR_SHEET_NAME:
                    return self.cgr
                raise AssertionError(f"Unexpected worksheet request: {name}")

        class FakeClient:
            def __init__(self, spreadsheet):
                self.spreadsheet = spreadsheet

            def open_by_key(self, key):
                self.last_key = key
                return self.spreadsheet

        spreadsheet = FakeSpreadsheet(self.app_module)
        self.app_module.get_gspread_client = lambda: FakeClient(spreadsheet)
        self.app_module.inforu_sent_numbers = lambda: set()
        self.app_module.gspread.utils = types.SimpleNamespace(
            rowcol_to_a1=lambda row, col: f"{chr(64 + col)}{row}"
        )

        self.login()
        response = self.client.get("/load-data")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["customers"]), 1)
        self.assertEqual(payload["customers"][0]["name"], "Ready Customer")
        self.assertEqual(payload["customers"][0]["text"], "Hello SMS")
        self.assertEqual(payload["customers"][0]["numbercgr"], "0772135377")
        self.assertEqual(
            spreadsheet.sms.updates,
            [{"range": "H2", "values": [[self.app_module.STATUS_NO_SMS_TEXT]]}],
        )

    def test_load_data_uses_stale_cache_when_google_sheets_quota_is_exceeded(self):
        class FakeSmsWorksheet:
            def __init__(self, rows):
                self.rows = rows

            def get_all_values(self):
                return self.rows

            def batch_update(self, updates):
                return updates

        class FakeCgrWorksheet:
            def get(self, _range):
                return [["0772135377", "TRUE", ""]]

        class FakeSpreadsheet:
            def __init__(self, app_module):
                self.app_module = app_module
                self.sms = FakeSmsWorksheet(
                    [
                        ["name", "id", "", "", "", "", "", "status", "", "text", "k"],
                        ["Ready Customer", "456", "", "", "", "", "", app_module.STATUS_PENDING, "", "Hello SMS", app_module.K_REQUIRED_VALUE],
                    ]
                )
                self.cgr = FakeCgrWorksheet()

            def worksheet(self, name):
                if name == self.app_module.SHEET_NAME:
                    return self.sms
                if name == self.app_module.CGR_SHEET_NAME:
                    return self.cgr
                raise AssertionError(f"Unexpected worksheet request: {name}")

        class WorkingClient:
            def __init__(self, spreadsheet):
                self.spreadsheet = spreadsheet

            def open_by_key(self, key):
                self.last_key = key
                return self.spreadsheet

        self.app_module.gspread.utils = types.SimpleNamespace(
            rowcol_to_a1=lambda row, col: f"{chr(64 + col)}{row}"
        )
        self.app_module.inforu_sent_numbers = lambda: set()
        self.app_module.get_gspread_client = lambda: WorkingClient(FakeSpreadsheet(self.app_module))

        self.login()
        first_response = self.client.get("/load-data")

        self.assertEqual(first_response.status_code, 200)
        first_payload = first_response.get_json()
        self.assertTrue(first_payload["ok"])
        self.assertEqual(len(first_payload["customers"]), 1)

        self.app_module.SMS_PENDING_CACHE["expires_at"] = 0.0
        self.app_module.SMS_CGR_CACHE["expires_at"] = 0.0
        self.app_module.get_gspread_client = lambda: (_ for _ in ()).throw(
            RuntimeError(
                "APIError: [429]: Quota exceeded for quota metric 'Read requests' "
                "and limit 'Read requests per minute per user' of service "
                "'sheets.googleapis.com' for consumer"
            )
        )

        second_response = self.client.get("/load-data")

        self.assertEqual(second_response.status_code, 200)
        second_payload = second_response.get_json()
        self.assertTrue(second_payload["ok"])
        self.assertEqual(len(second_payload["customers"]), 1)
        self.assertEqual(second_payload["customers"][0]["name"], "Ready Customer")
        self.assertEqual(second_payload["customers"][0]["numbercgr"], "0772135377")

    def test_export_marks_empty_sms_text_as_not_transferred(self):
        class FakeWorksheet:
            def __init__(self):
                self.updates = []

            def batch_update(self, updates):
                self.updates.extend(updates)

        class FakeSpreadsheet:
            def __init__(self, app_module):
                self.app_module = app_module
                self.sms = FakeWorksheet()
                self.cgr = FakeWorksheet()

            def worksheet(self, name):
                if name == self.app_module.SHEET_NAME:
                    return self.sms
                if name == self.app_module.CGR_SHEET_NAME:
                    return self.cgr
                raise AssertionError(f"Unexpected worksheet request: {name}")

        class FakeClient:
            def __init__(self, spreadsheet):
                self.spreadsheet = spreadsheet

            def open_by_key(self, key):
                self.last_key = key
                return self.spreadsheet

        today = datetime.now().strftime("%Y-%m-%d")
        spreadsheet = FakeSpreadsheet(self.app_module)
        self.app_module.get_gspread_client = lambda: FakeClient(spreadsheet)
        self.app_module.gspread.utils = types.SimpleNamespace(
            rowcol_to_a1=lambda row, col: f"{chr(64 + col)}{row}"
        )

        response = self.client.post(
            "/export",
            json=[
                {
                    "Domain": "6404",
                    "DID": "046116362",
                    "NumberCGR": "5467890",
                    "cgr_row": 7,
                    "Text": "",
                    "Name": "Client One",
                    "sheet_row": 5,
                },
                {
                    "Domain": "6405",
                    "DID": "046116363",
                    "NumberCGR": "05467891",
                    "cgr_row": 8,
                    "Text": "Hello",
                    "Name": "Client Two",
                    "sheet_row": 6,
                },
            ],
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            spreadsheet.sms.updates,
            [{"range": "H5", "values": [[self.app_module.STATUS_NO_SMS_TEXT]]}],
        )
        self.assertEqual(
            spreadsheet.cgr.updates,
            [
                {"range": "C7:E7", "values": [["6404", today, True]]},
                {"range": "C8:E8", "values": [["6405", today, True]]},
            ],
        )
        self.assertEqual(response.headers["X-SMS-Empty-Text-Status-Count"], "1")

        lines = response.data.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[0], "name,caller_id_number,number,template")
        self.assertEqual(lines[1], "6404,046116362,05467890,")
        self.assertEqual(lines[2], "6405,046116363,05467891,Hello")

    def test_inforu_log_data_returns_supabase_entries(self):
        self.app_module.SUPABASE_URL = "https://example.supabase.co"
        self.app_module.SUPABASE_KEY = "service-key"
        self.app_module.INFORU_LOG_TABLE = "inforu_logs"
        self.app_module.INFORU_LOG_DID_COLUMN = "did"
        self.app_module.INFORU_LOG_SENT_AT_COLUMN = "sent_at"
        self.app_module._INFORU_LOG_TABLE_CACHE = None
        self.app_module.parse_local_inforu_log_entries = lambda: []

        rows = [
            {"did": "031234567", "sent_at": "2026-08-31T10:15:00+03:00"},
            {"did": "046116362", "sent_at": "2026-08-30T11:00:00+03:00"},
        ]

        def fake_supabase_request(method, path, *, params=None, json_body=None, prefer=None):
            self.assertEqual(path, "inforu_logs")
            if method == "GET":
                return FakeJsonResponse(rows)
            raise AssertionError(f"Unexpected method: {method}")

        self.app_module._supabase_request = fake_supabase_request

        self.login()
        response = self.client.get("/inforu-log-data")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["sent_numbers"], ["031234567", "046116362"])
        self.assertEqual(payload["entries"][0]["did"], "031234567")
        self.assertEqual(payload["entries"][0]["source"], "supabase")

    def test_send_inforu_mail_saves_entries_to_supabase_after_webhook(self):
        self.app_module.SUPABASE_URL = "https://example.supabase.co"
        self.app_module.SUPABASE_KEY = "service-key"
        self.app_module.INFORU_LOG_TABLE = "inforu_logs"
        self.app_module.INFORU_LOG_DID_COLUMN = "did"
        self.app_module.INFORU_LOG_SENT_AT_COLUMN = "sent_at"
        self.app_module._INFORU_LOG_TABLE_CACHE = None
        self.app_module.parse_local_inforu_log_entries = lambda: []
        self.app_module.append_local_inforu_log_entries = lambda entries: None
        self.app_module.TOKEN_INFORU = "https://hook.example"

        inserted_rows = []

        def fake_supabase_request(method, path, *, params=None, json_body=None, prefer=None):
            if path in ("sms_allocations", "nimbus_360_feature_status"):
                self.assertEqual(method, "GET")
                self.assertEqual(params["numbercgr"], "not.is.null")
                return FakeJsonResponse([{"did": "03-5555555" if path == "sms_allocations" else "0771234567"}])
            self.assertEqual(path, "inforu_logs")
            if method == "GET":
                return FakeJsonResponse([])
            if method == "POST":
                inserted_rows.extend(json_body or [])
                return FakeJsonResponse([])
            raise AssertionError(f"Unexpected method: {method}")

        self.app_module._supabase_request = fake_supabase_request
        self.app_module.requests.post = lambda *args, **kwargs: FakeWebhookResponse()

        self.login()
        existing = ["+97235555555", "077-1234567"]
        self.assertEqual(self.app_module.inforu_sent_numbers(), {"035555555", "0771234567"})
        response = self.client.post("/send-inforu-mail", json={"dids": existing})
        self.assertTrue(response.get_json()["ok"])
        self.assertEqual(response.get_json()["added"], 0)
        self.assertEqual(inserted_rows, [])
        response = self.client.post("/send-inforu-mail", json={"dids": [*existing, "03-1234567", "name123"]})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["numbers"], ["031234567"])
        self.assertEqual(inserted_rows[0]["did"], "031234567")
        self.assertIn("T", inserted_rows[0]["sent_at"])

    def test_send_inforu_mail_returns_webhook_response_message_when_request_fails(self):
        self.app_module.TOKEN_INFORU = "https://hook.example"
        self.app_module.parse_local_inforu_log_entries = lambda: []
        self.app_module.requests.post = lambda *args, **kwargs: FailingWebhookResponse(text="Webhook rejected DID")

        self.login()
        response = self.client.post("/send-inforu-mail", json={"dids": ["03-1234568"]})

        self.assertEqual(response.status_code, 502)
        payload = response.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["message"], "Webhook rejected DID")


if __name__ == "__main__":
    unittest.main()
