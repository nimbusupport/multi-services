from flask import Flask, render_template, request, jsonify, send_file
import os
import shutil
import csv
import tempfile
import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor, wait as wait_for_futures
import secrets
import copy
from werkzeug.utils import secure_filename
from itsdangerous import BadData, URLSafeSerializer
from werkzeug.datastructures import FileStorage
from werkzeug.security import check_password_hash
import re
import io
import json
import mimetypes
import smtplib
import time
from threading import Lock
import pandas as pd
import gspread
import requests
from datetime import datetime, timedelta
from datetime import timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo
from uuid import UUID
from urllib.parse import quote, urlparse, urlunparse
from xml.sax.saxutils import escape as xml_escape
try:
    from bidi.algorithm import get_display
except ImportError:
    # Allow the app to boot even when optional PDF bidi shaping is unavailable.
    def get_display(text):
        return text
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from dotenv import load_dotenv
from flask import g, session, redirect, url_for
from services import nimbus_bot_sync, nimbus_features, nimbus_forms, nimbus_order_inbox, nimbus_recording_sync
from services import nimbus_recordings, nimbus_reports, nimbus_sms_sheet, nimbus_f2m, sms_lookup
from services import nimbus_storage
from services import nimbus_pbx
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
try:
    from pywebpush import WebPushException, webpush
except ImportError:
    WebPushException = Exception
    webpush = None

load_dotenv()

app = Flask(
    __name__,
    template_folder="template",
    static_folder="template",
    static_url_path=""
)
TOKEN_INFORU = (
    os.environ.get("TOKEN_INFORU")
    or os.environ.get("INFORU_MAKE_WEBHOOK_URL")
    or os.environ.get("MAKE_WEBHOOK_URL")
)
app.secret_key = os.environ.get("SECRET_KEY", "super-secret-key")
APP_USERNAME = os.environ.get("APP_USERNAME")
APP_PASSWORD = os.environ.get("APP_PASSWORD")
# Manual login users (same shared password)
DEFAULT_ALLOWED_USERS = {
    "admin@nimbusip.com",
    "eugeni@nimbusip.com",
    "nir@nimbusip.com",
    "nastia@nimbusip.com",
    "nastya@nimbusip.com",
    "zura@nimbusip.com",
}
ALLOWED_EMAIL_DOMAIN = os.environ.get("ALLOWED_EMAIL_DOMAIN", "nimbusip.com").strip().lower().lstrip("@")
ALLOWED_USERS = {user.strip().lower() for user in DEFAULT_ALLOWED_USERS}
if APP_USERNAME:
    ALLOWED_USERS.add(APP_USERNAME.strip().lower())
for configured_user in os.environ.get("ALLOWED_USERS", "").split(","):
    configured_user = configured_user.strip().lower()
    if configured_user:
        ALLOWED_USERS.add(configured_user)
SHARED_PASSWORD = APP_PASSWORD or "Aa@0778066666"


def env_flag(name, default=False):
    value = (os.environ.get(name) or "").strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


# ====== .ENV ======
SMS_URL = os.environ.get("SMS_URL")
SMS_TOKEN = os.environ.get("SMS_TOKEN")
SMS_CREATED_MESSAGE = "Created"
# ====== CONFIG ======
SPREADSHEET_ID = "1uwtREvtWENPabibI5FSlhdYokIbBs_kuZmYVeL-BgCQ"
SHEET_NAME = "SMS"
# Bot sheet
BOT_SHEET_NAME = "\u05e9\u05d9\u05e8\u05d5\u05ea \u05de\u05e2\u05e0\u05d4 - \u05d1\u05d5\u05d8"
F2M_SHEET_NAME = nimbus_f2m.SHEET
RECORDING_STORAGE_SHEET_NAME = "\u05d0\u05d9\u05d7\u05e1\u05d5\u05df \u05d4\u05e7\u05dc\u05d8\u05d5\u05ea"
HUMAN_SERVICE_SHEET_NAME = "\u05e9\u05d9\u05e8\u05d5\u05ea \u05de\u05e2\u05e0\u05d4 - \u05d0\u05e0\u05d5\u05e9\u05d9"
HUMAN_SERVICE_DONE_COL = 14  # N checkbox
RECORDING_OPENING_SHEET_NAME = "\u05d4\u05e7\u05dc\u05d8\u05ea \u05e4\u05ea\u05d9\u05d7 - \u05d0\u05d5\u05dc\u05e4\u05df"
RECORDING_WITH_MUSIC = "\u05e2\u05dd \u05de\u05d5\u05e1\u05d9\u05e7\u05ea \u05e8\u05e7\u05e2"
RECORDING_WITHOUT_MUSIC = "\u05d1\u05dc\u05d9 \u05de\u05d5\u05e1\u05d9\u05e7\u05ea \u05e8\u05e7\u05e2"

# NumberCGR pool sheet
CGR_SHEET_NAME = "\u05d7\u05d9\u05e4_\u05e1\u05de\u05e1"
CGR_START_ROW = 312
CGR_COL_NUMBER = 1  # A
CGR_COL_DOMAIN = 3  # C
CGR_COL_DATE = 4    # D
CGR_COL_USED = 5    # E (checkbox)

FEATURE_REPORT_SERVICES = {
    **{service: {"label": title, "sheet": title, "status_col": 8, "date_col": 9,
                 "date_order": "dmy", "status_value": "בוצע"}
       for service, title in nimbus_storage.SHEETS.items()},
    "f2m": {
        "label": "שליחת פקס למייל F2M",
        "sheet": F2M_SHEET_NAME,
        "status_col": 8,
        "date_col": 9,
        "date_order": "dmy",
        "status_value": nimbus_f2m.DONE,
    },
    "recordings": {
        "label": "\u05d4\u05e7\u05dc\u05d8\u05d5\u05ea",
        "source": "drive_done",
        "category_sheet": RECORDING_OPENING_SHEET_NAME,
        "order_col": 5,    # E
        "category_col": 8, # H
    },
    "bot": {
        "label": "BOT",
        "sheet": BOT_SHEET_NAME,
        "status_col": 8,   # H
        "date_col": 17,    # Q
        "date_order": "mdy",
        "status_value": "\u05d1\u05d5\u05e6\u05e2",
    },
    "human": {
        "label": "\u05de\u05d5\u05e7\u05d3",
        "sheet": HUMAN_SERVICE_SHEET_NAME,
        "status_col": 8,   # H
        "date_col": 15,    # O
        "date_order": "mdy",
        "status_value": "\u05d1\u05d5\u05e6\u05e2",
    },
    "sms": {
        "label": "SMS",
        "sheet": CGR_SHEET_NAME,
        "status_col": 5,   # E
        "date_col": 4,     # D
        "date_order": "mdy",
        "checkbox": True,
    },
}

FEATURE_STATUS_SERVICES = [
    {
        "key": "call_recording", "label": "שלוחות מוקלטות",
        "sheet": nimbus_storage.SHEETS["call_recording"],
        "business_col": 1, "customer_col": 2, "order_col": 5, "project_manager_col": 6,
        "status_col": 8, "notes_col": 11, "date_col": 7, "date_order": "dmy",
    },
    {
        "key": "sms",
        "label": "SMS",
        "sheet": SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 8,  # H
        "notes_col": 11,  # K
        "date_col": 7,  # G - תאריך הזמנה
        "date_order": "dmy",
    },
    {
        "key": "recording_opening",
        "label": "הקלטת פתיח",
        "sheet": RECORDING_OPENING_SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 9,  # I
        "notes_col": 10,  # J
        "date_col": 7,  # G - תאריך הזמנה
        "date_order": "dmy",
    },
    {
        "key": "bot",
        "label": "שירות מענה - בוט",
        "sheet": BOT_SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 8,  # H
        "notes_col": 11,  # K
        "date_col": 7,  # G - תאריך הזמנה
        "date_order": "dmy",
    },
    {
        "key": "human_service",
        "label": "שירות מענה - אנושי",
        "sheet": HUMAN_SERVICE_SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 8,  # H
        "notes_col": 11,  # K
        "date_col": 15,  # O - תאריך שינוי סטטוס
        "date_order": "mdy",
    },
    {
        "key": "f2m",
        "label": "m2f / f2m",
        "sheet": F2M_SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 8,  # H
        "notes_col": 11,  # K
        "date_col": 7,  # G - תאריך הזמנה
        "date_order": "dmy",
        "completed_date_col": 9,  # I - תאריך ביצוע
    },
    {
        "key": "recording_storage",
        "label": "איחסון הקלטות",
        "sheet": RECORDING_STORAGE_SHEET_NAME,
        "business_col": 1,
        "customer_col": 2,
        "order_col": 5,
        "project_manager_col": 6,
        "status_col": 8,  # H
        "notes_col": 11,  # K
        "date_col": 7,  # G - תאריך הזמנה
        "date_order": "dmy",
    },
]

FEATURE_STATUS_PROJECT_MANAGERS_ORDER = [
    "בת אל כחלון",
    "מעין כהן",
    "נויה נריה",
    "סיון זגורי",
    "יזדי,אליהו",
    "אלי בקשי",
    "אורן רוזנבלום",
]
FEATURE_STATUS_COUNTER_ORDER = [
    "בוצע",
    "טעות במספר",
    "כפילות",
    "לא הוגדר",
    "לא הועבר נוסח",
    "מבוטל",
    "ממתין",
    "נשלחה הודעה",
]
FEATURE_STATUS_PROJECT_MANAGER_ALIASES = {
    "בת אל כחלון": ["בת אל כחלון", "בתאל כחלון", "בת אל", "כחלון"],
    "מעין כהן": ["מעין כהן", "מעיין כהן", "מעין", "מעיין"],
    "נויה נריה": ["נויה נריה", "נויה", "נריה"],
    "סיון זגורי": ["סיון זגורי", "סיוון זגורי", "סיון", "סיוון", "זגורי"],
    "יזדי,אליהו": ["יזדי,אליהו", "יזדי אליהו", "אליהו יזדי", "יזדי", "אליהו"],
    "אלי בקשי": ["אלי בקשי", "אלי בכשי", "אלי", "בקשי"],
    "אורן רוזנבלום": ["אורן רוזנבלום", "אורן", "רוזנבלום"],
}

PDF_FONT_CANDIDATES = {
    "hebrew": {
        "regular": [
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-Regular.ttf"),
        ],
        "bold": [
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-Bold.ttf"),
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-Regular.ttf"),
        ],
        "extra_bold": [
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-ExtraBold.ttf"),
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-Bold.ttf"),
            os.path.join(os.path.dirname(__file__), "template", "fonts", "NotoSansHebrew-Regular.ttf"),
        ],
    },
    "latin": {
        "regular": [],
        "bold": [],
        "extra_bold": [],
    },
}
PDF_FONT_NAMES = {}
HEBREW_TEXT_RE = re.compile(r"[\u0590-\u05FF]+")
EMAIL_ADDRESS_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Column mapping (1-based for gspread)
COL_NAME = 1       # A
COL_IDNUMBER = 2   # B (׳—.׳₪) hidden in UI
COL_STATUS = 8     # H
COL_SMS_TEXT = 10  # J
COL_K = 11         # K

STATUS_PENDING = "\u05de\u05de\u05ea\u05d9\u05df"
STATUS_DONE = "\u05d1\u05d5\u05e6\u05e2"
STATUS_NO_SMS_TEXT = "\u05dc\u05d0 \u05d4\u05d5\u05e2\u05d1\u05e8 \u05e0\u05d5\u05e1\u05d7"
STATUS_NOT_INTERESTED = "\u05dc\u05d0 \u05de\u05e2\u05d5\u05e0\u05d9\u05d9\u05df"
K_REQUIRED_VALUE = "\u05dc\u05e7\u05d5\u05d7 \u05d4\u05d5\u05ea\u05e7\u05df"

# ENV
CREDENTIALS_FILE = (os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json") or "").strip()
FIREBERRY_TOKENID = (os.environ.get("FIREBERRY_TOKENID") or "").strip()
CRM_URL = (os.environ.get("CRM_URL") or "").strip()
FIREBERRY_URL = CRM_URL
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1MOdZ1gTYGizpKlc6CtErskM_KMRp-2Db")
DRIVE_DONE_FOLDER_NAME = os.environ.get("DRIVE_DONE_FOLDER_NAME", "Done")
DRIVE_DONE_FOLDER_ID = os.environ.get("DRIVE_DONE_FOLDER_ID", "1LAJ0Ayjpt1HmsRnwmvNJY_RkVcbEffP_")

if not FIREBERRY_TOKENID:
    raise RuntimeError("FIREBERRY_TOKENID not found in .env")
if not FIREBERRY_URL:
    raise RuntimeError("CRM_URL not found in .env")

# Logging
LOG_DIR = "log"
LOG_FILE = os.path.join(LOG_DIR, "created.log")
SUPPORT_LOG_FILE = os.path.join(LOG_DIR, "support.log")
SUPPORT_SCREEN_DIR = "Screens"
INFORU_LOG_FILENAME = "\u05de\u05e1\u05e4\u05e8\u05d9\u05dd \u05dc\u05d0\u05d9\u05de\u05d5\u05ea.txt"
INFORU_LOG_TABLE = (
    os.environ.get("SUPABASE_INFORU_LOG_TABLE")
    or os.environ.get("INFORU_LOG_TABLE")
    or "inforu_logs"
).strip()
INFORU_LOG_DID_COLUMN = (
    os.environ.get("SUPABASE_INFORU_LOG_DID_COLUMN")
    or os.environ.get("INFORU_LOG_DID_COLUMN")
    or "did"
).strip()
INFORU_LOG_SENT_AT_COLUMN = (
    os.environ.get("SUPABASE_INFORU_LOG_SENT_AT_COLUMN")
    or os.environ.get("INFORU_LOG_SENT_AT_COLUMN")
    or "sent_at"
).strip()
ACTIVE_WINDOW_MINUTES = 30
_RAW_SUPABASE_URL = (
    os.environ.get("SUPABASE_URL")
    or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    or os.environ.get("SUPABASE_PROJECT_URL")
    or ""
).strip()
SUPABASE_KEY = (
    os.environ.get("SUPABASE_KEY")
    or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    or os.environ.get("SUPABASE_ANON_KEY")
    or ""
).strip()
SUPPORT_USERS = ["\u05e0\u05d9\u05e8", "\u05d9\u05d1\u05d2\u05e0\u05d9", "\u05d2\u05d5\u05dc\u05df", "\u05d9\u05e6\u05d7\u05e7.\u05e7", "\u05d6\u05d5\u05e8\u05d4", "\u05d0\u05e1\u05e3", "\u05d9\u05d5\u05e1\u05e3", "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d7", "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d0", "\u05e0\u05e1\u05d8\u05d9\u05d4"]
COORDINATION_USERS = ["\u05e0\u05e1\u05d8\u05d9\u05d4"]
TECHNICIAN_SUPPORT_USERS = ["\u05d6\u05d5\u05e8\u05d4", "\u05d2\u05d5\u05dc\u05df", "\u05d0\u05e1\u05e3", "\u05d9\u05e6\u05d7\u05e7.\u05e7", "\u05d9\u05d5\u05e1\u05e3", "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d7", "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d0"]
COORDINATION_PENDING_STATUS = "ממתין לתיאום"
COORDINATION_PENDING_ALIASES = {COORDINATION_PENDING_STATUS, "ממתין לתאום"}
CANCELLED_TICKET_STATUS = "בוטל"
SUPPORT_STATUSES = ["Waiting", "Done"]
PAIS_STATUSES = ["ממתין", COORDINATION_PENDING_STATUS, "תואם", "אין מענה", CANCELLED_TICKET_STATUS, "בוצע", "נכשל"]
ALL_TICKET_STATUSES = SUPPORT_STATUSES + [status for status in PAIS_STATUSES if status not in SUPPORT_STATUSES]
SUPPORT_DELIVERY_OPTIONS = ["ביקור טכנאי בתשלום", "ביקור ללא תשלום", "משלוח"]
SUPPORT_CUSTOMER_TYPES = ["לקוח נימבוס", "לקוח הוט"]
VISIT_SLOT_START_HOUR = 9
VISIT_SLOT_END_HOUR = 18
REPORT_CARDS = [
    {
        "key": "tickets_monthly_report", "label": "דו\"ח קריאות שירות", "path": "/tickets-monthly-report",
        "theme": "ticket-report", "icon": "chart-line", "badge": "קריאות", "cta": "פתח דו\"ח",
        "pills": ["נימבוס", "מפעל הפיס", "הוט"], "description": "", "details": ["השוואת חודשים", "תיאומי טכנאים"],
    },
    {
        "key": "features_report", "label": "פיצ'רים סטטוס בוצע", "path": "/features-report",
        "theme": "report", "icon": "chart-simple", "badge": "דוחות", "cta": "פתח דוח",
        "pills": [], "description": "מונה חודשי ואפשרויות ייצוא", "details": ["CSV / PDF", "כל השירותים"],
    },
    {
        "key": "features_status", "label": "כלל סטטוס פיצ'רים", "path": "/features-status",
        "theme": "lookup", "icon": "magnifying-glass-chart", "badge": "חיפוש", "cta": "פתח חיפוש",
        "pills": [], "description": "חיפוש לקוח מהיר בכל הגיליונות", "details": ["עמוד ישיר", "כל הגיליונות"],
    },
    {
        "key": "feature_cancellations", "label": "ביטול פיצ'רים", "path": "/feature-cancellations",
        "theme": "report", "icon": "file-circle-xmark", "badge": "דוחות", "cta": "פתח דוח",
        "pills": [], "description": "ביטולים לפי פיצ'ר ומת״ל", "details": ["סינון לפי חודש", "כל השירותים"],
    },
]
PAGE_GROUPS = [
    {"key": "general", "title": "כללי", "pages": [
        {"key": "home", "label": "בית"},
        {"key": "configuration", "label": "הגדרות"},
        {"key": "user_management", "label": "ניהול משתמשים"},
    ]},
    {"key": "services", "title": "שירותים", "pages": [
        {"key": "nimbus_360", "label": "Nimbus 360 Central"},
        {"key": "bot", "label": "בוט"},
        {"key": "sms", "label": "SMS"},
        {"key": "f2m", "label": "F2M"},
        {"key": "recording_storage", "label": "אחסון הקלטות"},
        {"key": "human_service", "label": "מוקד אנושי"},
        {"key": "record", "label": "הקלטות פתיח"},
        {"key": "portals", "label": "פורטל שירותי ענן"},
    ]},
    {"key": "reports", "title": "דוחות", "pages": REPORT_CARDS},
    {"key": "tickets", "title": "קריאות שירות", "pages": [
        {"key": "support_tickets", "label": "נימבוס"},
        {"key": "pais_tickets", "label": "פיס"},
        {"key": "hot_tickets", "label": "קריאות שירות הוט"},
        {"key": "nastia_tickets", "label": "נסטיה"},
    ]},
]
FULL_ACCESS_PAGES = {page["key"] for group in PAGE_GROUPS for page in group["pages"]}
REPORT_ALLOWED_PAGES = {page["key"] for page in REPORT_CARDS}
LEGACY_ALLOWED_PAGE_ALIASES = {
    "storage": "recording_storage",
    "cloud": "human_service",
    "pais": "pais_tickets",
    "reports": "nastia_tickets",
    "hot": "hot_tickets",
}
TICKETS_ONLY_ALLOWED_PAGES = {"support_tickets", "pais_tickets", "hot_tickets", "nastia_tickets"}
ACCESS_LEVEL_READ_ONLY = "read_only"
ACCESS_LEVEL_READ_WRITE = "read_write"
ACCESS_LEVEL_TOKEN_PREFIX = "access:"
# Store permission metadata in the existing array for profiles using the legacy role constraint.
EXPLICIT_PAGES_TOKEN = "pages:explicit"
EXPLICIT_PORTAL_PERMISSION_TOKEN = "pages:portals_explicit"
LIMITED_ADMIN_TOKEN = "role:admin_no_user_management"
ROOT_ADMIN_LOCALS = {"admin", "isaac", "zura"}
LOGIN_USER_OVERRIDES = {
    "business.support@hot.net.il": {
        "password": "bizQazwsx3#ticket",
        "role": "hot_submitter",
        "allowed_pages": ["hot_tickets"],
    },
    "nastya@nimbusip.com": {
        "password": "tygeydfuyw5t3g",
        "role": "tickets_only",
        "allowed_pages": sorted(TICKETS_ONLY_ALLOWED_PAGES),
    },
    "nastia@nimbusip.com": {
        "password": "tygeydfuyw5t3g",
        "role": "tickets_only",
        "allowed_pages": sorted(TICKETS_ONLY_ALLOWED_PAGES),
    },
    "golan@nimbusip.com": {
        "password": "0503009456!",
        "role": "assigned_technician",
        "allowed_pages": ["support_tickets", "pais_tickets", "hot_tickets"],
    },
    "assafh@nimbusip.com": {
        "password": "0523111777!",
        "role": "assigned_technician",
        "allowed_pages": ["support_tickets", "pais_tickets", "hot_tickets"],
    },
}
SUPPORT_PRIORITIES = ["High", "Medium", "Low"]
SUPPORT_TICKET_TYPES = ["תקלה", "שאלה", "שירות", "נוסף"]
SUPPORT_SERVICE_TYPES = [
    "מרכזייה",
    "מצלמות",
    "שרתים",
    "מרכזייה אנלוגית",
    "GDMS",
    "Provision ymcs",
    "אפליקציית Cloud Softphone",
]
SUPPORT_ATTACHMENT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf"}
SUPABASE_STORAGE_BUCKET = (os.environ.get("SUPABASE_STORAGE_BUCKET") or "").strip()
SUPABASE_STORAGE_PREFIX = (
    os.environ.get("SUPABASE_STORAGE_PREFIX") or "ticket-attachments"
).strip().strip("/")
SUPABASE_USERS_TABLE = (os.environ.get("SUPABASE_USERS_TABLE") or "UserAuth").strip()
SUPABASE_USER_INVITES_TABLE = (os.environ.get("SUPABASE_USER_INVITES_TABLE") or "app_user_invites").strip()
SUPABASE_USER_GROUPS_TABLE = (os.environ.get("SUPABASE_USER_GROUPS_TABLE") or "app_user_groups").strip()
SUPABASE_AUTH_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    or os.environ.get("SUPABASE_KEY")
    or ""
).strip()
USER_INVITE_FROM = (os.environ.get("USER_INVITE_FROM") or "noreply@nimbusip.com").strip()
USER_REGISTRATION_REQUEST_TO = (os.environ.get("USER_REGISTRATION_REQUEST_TO") or "zura@nimbusip.com").strip()
LOGIN_REGISTRATION_ORGANIZATIONS = {
    "Nimbus",
    "HOT",
    "Technician Nimbus",
    "Technician",
    "Contractor",
}
USER_INVITE_LINK_TTL_HOURS = max(1, int((os.environ.get("USER_INVITE_LINK_TTL_HOURS") or "72").strip() or "72"))
USER_PASSWORD_MIN_LENGTH = 12

CP1255_REVERSE_MAP = {}
for _byte in range(256):
    _decoded = bytes([_byte]).decode("cp1255", errors="ignore")
    if _decoded and _decoded not in CP1255_REVERSE_MAP:
        CP1255_REVERSE_MAP[_decoded] = _byte


def _looks_like_broken_hebrew(value):
    text = str(value or "")
    return any(0x80 <= ord(ch) <= 0x9F for ch in text) or text.count("׳") >= 2


def _repair_broken_hebrew_text(value):
    text = str(value or "")
    if not text or not _looks_like_broken_hebrew(text):
        return text
    payload = bytearray()
    for ch in text:
        if ch in CP1255_REVERSE_MAP:
            payload.append(CP1255_REVERSE_MAP[ch])
        elif ord(ch) < 256:
            payload.append(ord(ch))
        else:
            return text
    try:
        repaired = payload.decode("utf-8")
    except UnicodeDecodeError:
        return text
    return repaired or text


LEGACY_HEBREW_TEXT_MAP = {
    "׳™׳‘׳’׳ ׳™": "יבגני",
    "׳ ׳™׳¨": "ניר",
    "׳’׳•׳׳": "גולן",
    "׳׳™׳¦׳™׳§": "איציק",
    "׳–׳•׳¨׳”": "זורה",
    "׳׳¡׳£": "אסף",
    "׳׳•׳¡׳˜׳₪׳”.׳": "מוסטפא.א",
    "׳׳•׳¡׳˜׳₪׳”.׳—": "מוסטפא.ח",
    "׳ ׳¡׳˜׳™׳”": "נסטיה",
    "׳׳׳×׳™׳": "ממתין",
    "׳׳׳×׳™׳ ׳׳×׳™׳׳•׳": "ממתין לתיאום",
    "׳׳׳×׳™׳ ׳׳×׳׳•׳": "ממתין לתאום",
    "׳×׳•׳׳": "תואם",
    "׳׳™׳ ׳׳¢׳ ׳”": "אין מענה",
    "׳‘׳•׳¦׳¢": "בוצע",
    "׳ ׳›׳©׳": "נכשל",
    "׳×׳§׳׳”": "תקלה",
    "׳©׳׳׳”": "שאלה",
    "׳©׳™׳¨׳•׳×": "שירות",
    "׳ ׳•׳¡׳£": "נוסף",
    "׳׳¨׳›׳–׳™׳™׳”": "מרכזייה",
    "׳׳¦׳׳׳•׳×": "מצלמות",
    "׳©׳¨׳×׳™׳": "שרתים",
    "׳׳¨׳›׳–׳™׳™׳” ׳׳ ׳׳•׳’׳™׳×": "מרכזייה אנלוגית",
    "׳׳₪׳׳™׳§׳¦׳™׳” Cloud Softphone": "אפליקציית Cloud Softphone",
    "׳‘׳™׳§׳•׳¨ ׳˜׳›׳ ׳׳™ ׳‘׳×׳©׳׳•׳": "ביקור טכנאי בתשלום",
    "׳‘׳™׳§׳•׳¨ ׳׳׳ ׳×׳©׳׳•׳": "ביקור ללא תשלום",
    "׳׳©׳׳•׳—": "משלוח",
    "׳׳§׳•׳— ׳ ׳™׳׳‘׳•׳¡": "לקוח נימבוס",
    "׳׳§׳•׳— ׳”׳•׳˜": "לקוח הוט",
}

def normalize_legacy_hebrew_text(value):
    text = str(value or "").strip()
    if not text:
        return ""
    mapped = LEGACY_HEBREW_TEXT_MAP.get(text)
    if mapped is not None:
        return mapped
    repaired = _repair_broken_hebrew_text(text)
    return LEGACY_HEBREW_TEXT_MAP.get(repaired, repaired)


SUPPORT_USER_NAME_ALIASES = {
    "זוהרה": "זורה",
    "זורה": "זורה",
    "איציק": "יצחק.ק",
    "יצחק.ק": "יצחק.ק",
    "מוסטפא.ח": "מוסטפה.ח",
    "מוסטפה.ח": "מוסטפה.ח",
    "מוסטפא.א": "מוסטפה.א",
    "מוסטפה.א": "מוסטפה.א",
}
SUPPORT_USER_NAME_CASEFOLD_ALIASES = {
    "admin": "Admin",
    "eugeni": "יבגני",
    "yevgeni": "יבגני",
    "evgeni": "יבגני",
    "nir": "ניר",
    "golan": "גולן",
    "asaf": "אסף",
    "assafh": "אסף",
    "zura": "זורה",
    "zohara": "זורה",
    "isaac": "יצחק.ק",
    "yossi": "יוסף",
    "yossigorbov": "יוסף",
    "pelecom2016": "מוסטפה.ח",
    "mustafa.h": "מוסטפה.ח",
    "mostafa.h": "מוסטפה.ח",
    "mostpc55": "מוסטפה.א",
    "mustafa.a": "מוסטפה.א",
    "mostafa.a": "מוסטפה.א",
    "nastia": "נסטיה",
    "nastya": "נסטיה",
    "nastiya": "נסטיה",
}


def canonical_support_user_name(value):
    normalized = normalize_legacy_hebrew_text(value)
    direct_match = SUPPORT_USER_NAME_ALIASES.get(normalized)
    if direct_match is not None:
        return direct_match

    compact = " ".join(str(normalized or "").strip().split())
    if not compact:
        return ""

    normalized_casefold = compact.casefold()
    casefold_match = SUPPORT_USER_NAME_CASEFOLD_ALIASES.get(normalized_casefold)
    if casefold_match is not None:
        return casefold_match

    local_part = normalized_casefold.split("@", 1)[0]
    local_part_match = SUPPORT_USER_NAME_CASEFOLD_ALIASES.get(local_part)
    if local_part_match is not None:
        return local_part_match

    trimmed_local_part = local_part
    while trimmed_local_part and trimmed_local_part[-1].isdigit():
        trimmed_local_part = trimmed_local_part[:-1]
        trimmed_local_part_match = SUPPORT_USER_NAME_CASEFOLD_ALIASES.get(trimmed_local_part)
        if trimmed_local_part_match is not None:
            return trimmed_local_part_match

    first_token = compact.split(" ", 1)[0]
    first_token_direct_match = SUPPORT_USER_NAME_ALIASES.get(first_token)
    if first_token_direct_match is not None:
        return first_token_direct_match

    first_token_casefold = first_token.casefold()
    first_token_casefold_match = SUPPORT_USER_NAME_CASEFOLD_ALIASES.get(first_token_casefold)
    if first_token_casefold_match is not None:
        return first_token_casefold_match

    alpha_prefix_match = re.match(r"^[A-Za-z]+", local_part)
    if alpha_prefix_match:
        alias = SUPPORT_USER_NAME_CASEFOLD_ALIASES.get(alpha_prefix_match.group(0).casefold())
        if alias is not None:
            return alias

    hebrew_prefix_match = re.match(r"^[֐-׿]+", compact)
    if hebrew_prefix_match:
        alias = SUPPORT_USER_NAME_ALIASES.get(hebrew_prefix_match.group(0))
        if alias is not None:
            return alias

    return compact


def normalize_legacy_hebrew_data(value):
    if isinstance(value, dict):
        return {key: normalize_legacy_hebrew_data(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_legacy_hebrew_data(item) for item in value]
    if isinstance(value, tuple):
        return tuple(normalize_legacy_hebrew_data(item) for item in value)
    if isinstance(value, str):
        return normalize_legacy_hebrew_text(value)
    return value
SUPABASE_BUCKET_URL = (os.environ.get("SUPABASE_BUCKET_URL") or "").strip()
SUPABASE_BUCKET_REGION = (os.environ.get("SUPABASE_BUCKET_REGION") or "").strip()
SUPABASE_BUCKET_ACCESS_KEY = (os.environ.get("SUPABASE_BUCKET_ACCESS_KEY") or "").strip()
SUPABASE_BUCKET_SECRET_KEY = (os.environ.get("SUPABASE_BUCKET_SECRET_KEY") or "").strip()
NASTIA_NOTIFICATION_EMAIL = (os.environ.get("NASTIA_NOTIFICATION_EMAIL") or "nastya@nimbusip.com").strip()
NASTIA_APP_LOGIN_URL = (os.environ.get("NASTIA_APP_LOGIN_URL") or "https://multi-services-gilt.vercel.app/login").strip()
RACHELI_NOTIFICATION_EMAIL = (os.environ.get("RACHELI_NOTIFICATION_EMAIL") or "racheli@nimbusip.com").strip()
HOT_FIELD_REPORT_CUSTOMER_EMAIL = (os.environ.get("HOT_FIELD_REPORT_CUSTOMER_EMAIL") or NASTIA_NOTIFICATION_EMAIL).strip()
FIELD_REPORT_SUPPORTED_BOARD_SLUGS = {"hot-kiryot", "pais"}
NIMBUS_LOGO_PATH = next((
    path for path in [
        os.path.join(app.static_folder or "template", "brand", "nimbus-logo-pdf.png"),
        os.path.join(app.static_folder or "template", "brand", "nimbus-logo.png"),
    ]
    if os.path.exists(path)
), os.path.join(app.static_folder or "template", "brand", "nimbus-logo.png"))
PAIS_NOTIFICATION_FROM = (
    os.environ.get("PAIS_NOTIFICATION_FROM")
    or os.environ.get("NASTIA_NOTIFICATION_FROM")
    or ""
).strip()
TECHNICIAN_NOTIFICATION_EMAILS = {
    "\u05d2\u05d5\u05dc\u05df": "golan@nimbusip.com",
    "\u05d0\u05e1\u05e3": "assafh@nimbusip.com",
    "\u05d9\u05d5\u05e1\u05e3": "yossigorbov@hotmail.com",
    "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d7": "pelecom2016@gmail.com",
    "\u05de\u05d5\u05e1\u05d8\u05e4\u05d4.\u05d0": "mostpc55@gmail.com",
    "\u05d9\u05e6\u05d7\u05e7.\u05e7": "isaac@nimbusip.com",
    "\u05d6\u05d5\u05e8\u05d4": "zura@nimbusip.com",
    "\u05e0\u05d9\u05e8": "support@nimbusip.com",
    "\u05d9\u05d1\u05d2\u05e0\u05d9": "support@nimbusip.com",
}
PAIS_CALENDAR_GUEST_EMAILS = dict(TECHNICIAN_NOTIFICATION_EMAILS)
SUPPORT_APP_BASE_URL = (
    os.environ.get("SUPPORT_APP_BASE_URL")
    or os.environ.get("APP_BASE_URL")
    or ""
).strip().rstrip("/")
TECHNICIAN_REMINDER_CRON_TOKEN = (
    os.environ.get("TECHNICIAN_REMINDER_CRON_TOKEN")
    or os.environ.get("CRON_SECRET")
    or ""
).strip()
TECHNICIAN_REMINDER_UPDATE_FIELD = "system.technician_reminder_sent"
TECHNICIAN_REMINDER_TARGET_HOUR = 8
TECHNICIAN_REMINDER_TARGET_MINUTE = 30
TECHNICIAN_REMINDER_WINDOW_MINUTES = 10
SUPPORT_TICKET_DUPLICATE_WINDOW_SECONDS = 15
RESEND_API_KEY = (os.environ.get("RESEND_API_KEY") or "").strip()
RESEND_API_URL = (os.environ.get("RESEND_API_URL") or "https://api.resend.com/emails").strip()
RESEND_FROM = (
    os.environ.get("RESEND_FROM")
    or os.environ.get("EMAIL_FROM")
    or PAIS_NOTIFICATION_FROM
    or os.environ.get("SMTP_FROM")
    or os.environ.get("SMTP_USERNAME")
).strip()
SMTP_HOST = (os.environ.get("SMTP_HOST") or "").strip()
SMTP_PORT = int((os.environ.get("SMTP_PORT") or "587").strip())
SMTP_USERNAME = (os.environ.get("SMTP_USERNAME") or "").strip()
SMTP_PASSWORD = (os.environ.get("SMTP_PASSWORD") or "").strip()
SMTP_FROM = (os.environ.get("SMTP_FROM") or SMTP_USERNAME or f"no-reply@{ALLOWED_EMAIL_DOMAIN}").strip()
SMTP_USE_TLS = env_flag("SMTP_USE_TLS", True)
SMTP_USE_SSL = env_flag("SMTP_USE_SSL", False)
WEB_PUSH_VAPID_PUBLIC_KEY = (os.environ.get("WEB_PUSH_VAPID_PUBLIC_KEY") or "").strip()
WEB_PUSH_VAPID_PRIVATE_KEY = (os.environ.get("WEB_PUSH_VAPID_PRIVATE_KEY") or "").strip()
WEB_PUSH_VAPID_SUBJECT = (os.environ.get("WEB_PUSH_VAPID_SUBJECT") or "mailto:support@nimbusip.com").strip()
PUSH_SUBSCRIPTIONS_SHEET_NAME = "push_subscriptions"
PUSH_SUBSCRIPTION_HEADERS = [
    "endpoint",
    "p256dh",
    "auth",
    "user_email",
    "support_user",
    "full_name",
    "user_agent",
    "active",
    "created_at",
    "updated_at",
]


def configured_nastia_notification_email():
    return (os.environ.get("NASTIA_NOTIFICATION_EMAIL") or NASTIA_NOTIFICATION_EMAIL or "nastya@nimbusip.com").strip()


def configured_support_app_base_url():
    explicit_value = (
        os.environ.get("SUPPORT_APP_BASE_URL")
        or os.environ.get("APP_BASE_URL")
        or SUPPORT_APP_BASE_URL
        or ""
    ).strip().rstrip("/")
    if explicit_value:
        return explicit_value

    login_url = (os.environ.get("NASTIA_APP_LOGIN_URL") or NASTIA_APP_LOGIN_URL or "").strip()
    parsed = urlparse(login_url)
    if not (parsed.scheme and parsed.netloc):
        return ""
    return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")


def configured_technician_reminder_cron_token():
    return (
        os.environ.get("TECHNICIAN_REMINDER_CRON_TOKEN")
        or os.environ.get("CRON_SECRET")
        or TECHNICIAN_REMINDER_CRON_TOKEN
        or ""
    ).strip()


def configured_resend_api_key():
    return (
        os.environ.get("RESEND_API_KEY")
        or os.environ.get("RESEND_KEY")
        or os.environ.get("RESEND_TOKEN")
        or ""
    ).strip()


def configured_resend_api_url():
    return (os.environ.get("RESEND_API_URL") or RESEND_API_URL or "https://api.resend.com/emails").strip()


def configured_resend_from():
    return (
        os.environ.get("RESEND_FROM")
        or os.environ.get("EMAIL_FROM")
        or ""
    ).strip()


def configured_smtp_host():
    return (os.environ.get("SMTP_HOST") or SMTP_HOST or "").strip()


def configured_smtp_port():
    raw_value = (os.environ.get("SMTP_PORT") or str(SMTP_PORT or "587")).strip()
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return 587


def configured_smtp_username():
    return (os.environ.get("SMTP_USERNAME") or SMTP_USERNAME or "").strip()


def configured_smtp_password():
    return (os.environ.get("SMTP_PASSWORD") or SMTP_PASSWORD or "").strip()


def configured_smtp_from():
    return (
        os.environ.get("SMTP_FROM")
        or configured_smtp_username()
        or SMTP_FROM
        or f"no-reply@{ALLOWED_EMAIL_DOMAIN}"
    ).strip()


def configured_smtp_use_tls():
    if "SMTP_USE_TLS" in os.environ:
        return env_flag("SMTP_USE_TLS", True)
    return SMTP_USE_TLS


def configured_smtp_use_ssl():
    if "SMTP_USE_SSL" in os.environ:
        return env_flag("SMTP_USE_SSL", False)
    return SMTP_USE_SSL


def configured_web_push_vapid_public_key():
    return (os.environ.get("WEB_PUSH_VAPID_PUBLIC_KEY") or WEB_PUSH_VAPID_PUBLIC_KEY or "").strip()


def configured_web_push_vapid_private_key():
    return (os.environ.get("WEB_PUSH_VAPID_PRIVATE_KEY") or WEB_PUSH_VAPID_PRIVATE_KEY or "").strip()


def configured_web_push_vapid_subject():
    return (os.environ.get("WEB_PUSH_VAPID_SUBJECT") or WEB_PUSH_VAPID_SUBJECT or "mailto:support@nimbusip.com").strip()


def web_push_enabled():
    return bool(
        webpush
        and configured_web_push_vapid_public_key()
        and configured_web_push_vapid_private_key()
        and configured_web_push_vapid_subject()
    )
TICKET_BOARD_DEFAULTS = {
    "support": {
        "slug": "support",
        "name": "נימבוס",
        "icon_path": "https://tel1.nimbusip.com/themes/default/images/logo.png",
        "route_path": "/support-tickets",
        "workflow": "standard",
        "paste_template": "",
        "report_enabled": True,
        "sort_order": 1,
    },
    "pais": {
        "slug": "pais",
        "name": "מפעל הפיס",
        "icon_path": "/picture/pais.png",
        "route_path": "/pais-tickets",
        "workflow": "coordination",
        "paste_template": "pais",
        "report_enabled": True,
        "sort_order": 2,
    },
    "hot-kiryot": {
        "slug": "hot-kiryot",
        "name": "הוט קריאות",
        "icon_path": "https://hot.nimbusip.com/themes/default/images/logo.png",
        "route_path": "/hot-kiryot-tickets",
        "workflow": "coordination",
        "paste_template": "hot-kiryot",
        "report_enabled": True,
        "sort_order": 3,
    },
}
SERVICE_ACTIVITY = {
    "configuration": {},
    "sms": {},
    "bot": {},
    "recordings": {},
    "f2m": {},
    "recording_storage": {},
    "human_service": {},
    "support_tickets": {},
    "pais_tickets": {},
    "hot_tickets": {},
    "nastia_tickets": {},
}
SMS_PENDING_CACHE_TTL_SECONDS = 20
SMS_CGR_CACHE_TTL_SECONDS = 20
SMS_PENDING_CACHE = {"expires_at": 0.0, "value": None}
SMS_CGR_CACHE = {"expires_at": 0.0, "value": None}
FEATURE_REPORT_COUNTS_CACHE_TTL_SECONDS = 60
FEATURE_REPORT_MONTHLY_TOTALS_CACHE_TTL_SECONDS = 120
FEATURE_REPORT_COUNTS_CACHE = {}
FEATURE_REPORT_MONTHLY_TOTALS_CACHE = {}
FEATURE_STATUS_CACHE = {}
FEATURE_STATUS_LOCK = Lock()
FEATURE_STATUS_TTL = 60
DASHBOARD_WAITING_TOTAL_CACHE_TTL_SECONDS = 30
DASHBOARD_WAITING_TOTAL_CACHE = {"expires_at": 0.0, "value": None}


def invalidate_sms_sheet_cache():
    SMS_PENDING_CACHE["expires_at"] = 0.0
    SMS_PENDING_CACHE["value"] = None
    SMS_CGR_CACHE["expires_at"] = 0.0
    SMS_CGR_CACHE["value"] = None
    invalidate_dashboard_waiting_total_cache()


def invalidate_feature_report_cache():
    FEATURE_REPORT_COUNTS_CACHE.clear()
    FEATURE_REPORT_MONTHLY_TOTALS_CACHE.clear()


def invalidate_dashboard_waiting_total_cache():
    DASHBOARD_WAITING_TOTAL_CACHE["expires_at"] = 0.0
    DASHBOARD_WAITING_TOTAL_CACHE["value"] = None


def cache_clone(value):
    return copy.deepcopy(value)


def cache_get(cache_store):
    cached_value = cache_store.get("value")
    expires_at = float(cache_store.get("expires_at") or 0.0)
    if cached_value is None or expires_at <= time.time():
        return None
    return cache_clone(cached_value)


def cache_set(cache_store, value, ttl_seconds):
    cache_store["value"] = cache_clone(value)
    cache_store["expires_at"] = time.time() + max(float(ttl_seconds or 0), 0.0)
    return cache_clone(value)


def keyed_cache_get(cache_map, cache_key):
    cache_store = cache_map.get(cache_key)
    if not isinstance(cache_store, dict):
        return None
    return cache_get(cache_store)


def keyed_cache_set(cache_map, cache_key, value, ttl_seconds):
    cache_store = {"expires_at": 0.0, "value": None}
    cache_map[cache_key] = cache_store
    return cache_set(cache_store, value, ttl_seconds)


def keyed_cache_stale_get(cache_map, cache_key):
    cache_store = cache_map.get(cache_key)
    if not isinstance(cache_store, dict):
        return None
    cached_value = cache_store.get("value")
    if cached_value is None:
        return None
    return cache_clone(cached_value)


def is_google_sheets_quota_error(exc):
    text = str(exc or "").lower()
    return (
        getattr(exc, "code", None) == 429
        or "quota exceeded" in text
        or "read requests per minute per user" in text
        or "sheets.googleapis.com" in text and "429" in text
    )


def ensure_log_file():
    log_path = app_log_path(os.path.basename(LOG_FILE))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    if not os.path.exists(log_path):
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("")


def append_log(customers):
    """
    customers: list of dicts with keys: name, domain, did
    """
    ensure_log_file()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_path = app_log_path(os.path.basename(LOG_FILE))
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"=== {ts} | Status -> {STATUS_DONE} | Count: {len(customers)} ===\n")
        f.write("שם לקוח\tDomain\tDID\n")
        for c in customers:
            name = (c.get("name") or "").strip()
            domain = (c.get("domain") or "").strip()
            did = (c.get("did") or "").strip()
            f.write(f"{name}\t{domain}\t{did}\n")
        f.write("\n")


def ensure_support_log_file():
    log_path = support_log_path()
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    if not os.path.exists(log_path):
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("")


def israel_now():
    return datetime.now(ZoneInfo("Asia/Jerusalem"))


def ticket_display_name(value):
    normalized = normalize_legacy_hebrew_text(value)
    compact = " ".join(str(normalized or "").strip().split())
    if not compact:
        return ""
    if any("֐" <= ch <= "׿" for ch in compact):
        return canonical_support_user_name(compact)
    parts = [part for part in compact.split(" ") if part]
    if len(parts) >= 2:
        compact = f"{parts[0]}.{parts[1][:1]}"
    return canonical_support_user_name(compact)


def support_user_name():
    role = (session.get("role") or "").strip().lower()
    full_name = ticket_display_name(session.get("full_name") or "")
    if full_name and role != "hot_submitter":
        return full_name
    raw = (session.get("username") or session.get("email") or "").strip()
    local = raw.split("@")[0].lower()
    if raw.lower() == "business.support@hot.net.il":
        return "HOT"
    if local == "admin":
        return "Admin"
    if local in {"eugeni", "yevgeni", "evgeni"}:
        return "יבגני"
    if local == "nir":
        return "ניר"
    if local == "golan":
        return "גולן"
    if local in {"asaf", "assafh"}:
        return "אסף"
    if local in {"zura", "zohara"}:
        return "זורה"
    if local == "isaac":
        return "יצחק.ק"
    if local in {"yossi", "yossigorbov"}:
        return "יוסף"
    if local in {"pelecom2016", "mustafa.h", "mostafa.h"}:
        return "מוסטפה.ח"
    if local in {"mostpc55", "mustafa.a", "mostafa.a"}:
        return "מוסטפה.א"
    if local in {"nastia", "nastya", "nastiya"}:
        return "נסטיה"
    return canonical_support_user_name(raw.split("@")[0]) or "Admin"


def support_user_is_admin():
    role = (session.get("role") or "").strip().lower()
    if role in {"admin", "admin_no_user_management"}:
        return True
    return current_user_is_root_admin()


def support_user_can_manage_users():
    role = (session.get("role") or "").strip().lower()
    if role == "admin":
        return True
    return current_user_is_root_admin()


def support_user_is_assigned_technician():
    return (session.get("role") or "").strip().lower() in {"assigned_technician", "external_technician"}


def support_user_is_hot_submitter():
    return (session.get("role") or "").strip().lower() == "hot_submitter"


def support_user_is_nastya():
    raw = (session.get("username") or session.get("email") or "").strip()
    local = raw.split("@")[0].lower()
    if local in {"nastia", "nastya", "nastiya"}:
        return True
    return canonical_support_user_name(session.get("full_name") or support_user_name()) in COORDINATION_USERS


def support_user_can_set_cancelled_status(actor_name=None):
    if support_user_is_admin():
        return True
    actor = canonical_support_user_name(actor_name or support_user_name())
    return actor in COORDINATION_USERS or support_user_is_nastya()


def assigned_technician_allowed_statuses():
    return {"בוצע", "נכשל"}


def normalize_ticket_status(board_slug, status):
    normalized_board = (board_slug or "").strip().lower()
    raw_status = normalize_legacy_hebrew_text(status)
    if not raw_status:
        return "ממתין" if board_supports_coordination(normalized_board) else "Waiting"
    if raw_status in COORDINATION_PENDING_ALIASES:
        return COORDINATION_PENDING_STATUS
    if normalized_board == "support":
        if raw_status == "Waiting":
            return "ממתין"
        if raw_status == "Done":
            return "בוצע"
    return raw_status


def status_is_coordination_pending(status):
    return normalize_ticket_status("pais", status) == COORDINATION_PENDING_STATUS


def ticket_owner_name(ticket):
    ticket = ticket or {}
    details = ticket.get("details") or {}
    if board_supports_coordination(ticket.get("board_slug")):
        worker = canonical_support_user_name(details.get("coordinated_worker"))
        if worker or ticket.get("board_slug") != "support":
            return worker
    return canonical_support_user_name(ticket.get("assigned_to"))


def support_ticket_attachment_names(ticket=None, attachment_files=None):
    names = []
    if attachment_files is not None:
        for file_storage in attachment_files or []:
            filename = str(getattr(file_storage, "filename", "") or "").strip()
            if filename:
                names.append(filename.lower())
    else:
        for attachment in (ticket or {}).get("attachments") or []:
            filename = str((attachment or {}).get("original_name") or "").strip()
            if filename:
                names.append(filename.lower())
    return sorted(set(names))


def support_ticket_duplicate_signature(ticket, attachment_files=None):
    ticket = normalize_support_ticket(ticket or {})
    return json.dumps({
        "creator": str(ticket.get("creator") or "").strip(),
        "board_slug": str(ticket.get("board_slug") or "").strip(),
        "ticket_type": str(ticket.get("ticket_type") or "").strip(),
        "service_type": str(ticket.get("service_type") or "").strip(),
        "domain": str(ticket.get("domain") or "").strip(),
        "priority": str(ticket.get("priority") or "").strip(),
        "description": str(ticket.get("description") or "").strip(),
        "solution": str(ticket.get("solution") or "").strip(),
        "status": str(ticket.get("status") or "").strip(),
        "assigned_to": canonical_support_user_name(ticket.get("assigned_to")),
        "details": normalize_legacy_hebrew_data(ticket.get("details") or {}),
        "attachments": support_ticket_attachment_names(ticket=ticket, attachment_files=attachment_files),
    }, ensure_ascii=False, sort_keys=True)


def find_recent_duplicate_support_ticket(ticket_payload, attachment_files=None, window_seconds=SUPPORT_TICKET_DUPLICATE_WINDOW_SECONDS):
    candidate_created_at = parse_support_ticket_datetime(ticket_payload.get("created_at")) or israel_now()
    signature = support_ticket_duplicate_signature(ticket_payload, attachment_files=attachment_files)
    for ticket in load_support_tickets(ticket_payload.get("board_slug")):
        existing_created_at = parse_support_ticket_datetime(ticket.get("created_at"))
        if not existing_created_at:
            continue
        age_seconds = (candidate_created_at - existing_created_at).total_seconds()
        if age_seconds < 0 or age_seconds > window_seconds:
            continue
        if support_ticket_duplicate_signature(ticket) == signature:
            return ticket
    return None


def assigned_technician_can_access_ticket(ticket, actor_name=None):
    actor_name = canonical_support_user_name(actor_name or support_user_name())
    return (
        support_user_is_assigned_technician()
        and ticket_owner_name(ticket) == actor_name
    )


def normalize_support_ticket(ticket):
    ticket = normalize_legacy_hebrew_data(dict(ticket or {}))
    ticket["id"] = int(ticket.get("id") or 0)
    ticket["ticket_id"] = f"#{ticket['id']:04d}"
    ticket.setdefault("board_slug", "support")
    ticket["status"] = normalize_ticket_status(ticket.get("board_slug"), ticket.get("status"))
    ticket.setdefault("assigned_to", "")
    ticket["assigned_to"] = canonical_support_user_name(ticket.get("assigned_to"))
    ticket.setdefault("solution", "")
    ticket.setdefault("priority", "Medium")
    ticket.setdefault("details", {})
    if isinstance(ticket["details"], dict) and ticket["details"].get("coordinated_worker"):
        ticket["details"]["coordinated_worker"] = canonical_support_user_name(ticket["details"].get("coordinated_worker"))
    ticket.setdefault("attachments", [])
    ticket.setdefault("updates", [])
    ticket["attachment_count"] = int(ticket.get("attachment_count") or len(ticket.get("attachments") or []))
    ticket["has_full_details"] = bool(ticket.get("has_full_details", True))
    ticket["created_at_display"] = (ticket.get("created_at_display") or "").strip() or format_support_ticket_datetime(ticket.get("created_at"))
    latest_edit_at = latest_ticket_update_at(ticket)
    if latest_edit_at:
        ticket["last_edited_at"] = latest_edit_at.isoformat(timespec="seconds")
        ticket["last_edited_at_display"] = format_support_ticket_datetime(latest_edit_at)
    else:
        ticket.setdefault("last_edited_at", "")
        ticket.setdefault("last_edited_at_display", "")
    ticket["list_timestamp_display"] = ticket.get("last_edited_at_display") or ticket.get("created_at_display") or ""
    return ticket


def support_ticket_is_done(ticket):
    return normalize_ticket_status(ticket.get("board_slug"), ticket.get("status")) in {"Done", CANCELLED_TICKET_STATUS, "בוצע", "נכשל"}


def support_ticket_is_open(ticket):
    return not support_ticket_is_done(ticket)


def ticket_is_coordinated_and_done(ticket):
    status = normalize_ticket_status(ticket.get("board_slug"), ticket.get("status"))
    worker = str((ticket.get("details") or {}).get("coordinated_worker") or "").strip()
    return status in {"בוצע", "Done"} and bool(worker)


def ticket_was_coordinated(ticket):
    return normalize_ticket_status(ticket.get("board_slug"), ticket.get("status")) == "תואם" or ticket_is_coordinated_and_done(ticket)


def ticket_matches_status_filter(ticket, status_filter):
    if status_filter == "תואם ובוצע":
        return ticket_is_coordinated_and_done(ticket)
    board_slug = ticket.get("board_slug")
    return normalize_ticket_status(board_slug, ticket.get("status")) == normalize_ticket_status(board_slug, status_filter)


def normalize_allowed_pages(values):
    if not values:
        return sorted(FULL_ACCESS_PAGES)
    if isinstance(values, str):
        values = [values]
    normalized = set()
    for value in values or []:
        raw = str(value).strip().lower()
        if not raw or raw.startswith(ACCESS_LEVEL_TOKEN_PREFIX):
            continue
        if raw == "all":
            return sorted(FULL_ACCESS_PAGES)
        mapped = LEGACY_ALLOWED_PAGE_ALIASES.get(raw, raw)
        if mapped in FULL_ACCESS_PAGES:
            normalized.add(mapped)
    return sorted(normalized)


def normalize_allowed_pages_with_legacy_portals(values):
    pages = normalize_allowed_pages(values)
    # Older permission lists granted portal access through the home dashboard.
    if (
        "portals" not in pages
        and EXPLICIT_PORTAL_PERMISSION_TOKEN not in (values or [])
        and can_access_home_dashboard_for_allowed_pages(pages)
    ):
        return sorted(pages + ["portals"])
    return pages


def normalize_stored_allowed_pages(values):
    pages = normalize_allowed_pages_with_legacy_portals(values)
    if (
        EXPLICIT_PAGES_TOKEN not in (values or [])
        and {"features_report", "features_status"}.issubset(pages)
        and "tickets_monthly_report" not in pages
    ):
        return sorted(pages + ["tickets_monthly_report"])
    return pages


def normalize_access_level(value):
    normalized = (value or "").strip().lower()
    if normalized in {ACCESS_LEVEL_READ_ONLY, "readonly", "read-only", "read only", "ro"}:
        return ACCESS_LEVEL_READ_ONLY
    return ACCESS_LEVEL_READ_WRITE


def access_level_token(value):
    return f"{ACCESS_LEVEL_TOKEN_PREFIX}{normalize_access_level(value)}"


def access_level_from_allowed_pages(values):
    if isinstance(values, str):
        values = [values]
    for value in values or []:
        raw = str(value or "").strip().lower()
        if raw.startswith(ACCESS_LEVEL_TOKEN_PREFIX):
            return normalize_access_level(raw[len(ACCESS_LEVEL_TOKEN_PREFIX):])
    return ACCESS_LEVEL_READ_WRITE


NIMBUS_TECHNICIAN_PREFIX = "nimbus_technician:"


def stored_nimbus_technician(pages):
    values = [pages] if isinstance(pages, str) else pages or []
    for value in values:
        if isinstance(value, str) and value.startswith(NIMBUS_TECHNICIAN_PREFIX):
            return value[len(NIMBUS_TECHNICIAN_PREFIX):].strip()
    return ""


def build_allowed_pages_payload(pages, access_level, role, nimbus_technician=""):
    metadata = [EXPLICIT_PAGES_TOKEN, EXPLICIT_PORTAL_PERMISSION_TOKEN, access_level_token(access_level)]
    if "nimbus_360" in pages and nimbus_technician:
        metadata.append(NIMBUS_TECHNICIAN_PREFIX + nimbus_technician)
    if role == "admin_no_user_management":
        metadata.append(LIMITED_ADMIN_TOKEN)
    return sorted(pages + metadata)


def selected_user_management_pages(values, role):
    pages = normalize_allowed_pages(values) if values else []
    if role == "admin_no_user_management":
        pages = [page for page in pages if page != "user_management"]
    return pages


def allowed_pages_for_role(role):
    normalized_role = (role or "").strip().lower()
    if normalized_role == "admin_no_user_management":
        return sorted(page for page in FULL_ACCESS_PAGES if page != "user_management")
    if normalized_role == "tickets_only":
        return sorted(TICKETS_ONLY_ALLOWED_PAGES)
    if normalized_role == "hot_submitter":
        return ["hot_tickets"]
    if normalized_role in {"assigned_technician", "external_technician"}:
        return ["hot_tickets", "pais_tickets", "support_tickets"]
    return sorted(FULL_ACCESS_PAGES)


def persisted_user_role(role, allowed_pages=None):
    normalized_role = (role or "user").strip().lower()
    if normalized_role == "admin_no_user_management":
        return "admin"
    return normalized_role


def effective_user_role(role, allowed_pages=None):
    normalized_role = (role or "user").strip().lower()
    normalized_allowed_pages = set(normalize_allowed_pages(allowed_pages))
    limited_admin_pages = set(allowed_pages_for_role("admin_no_user_management"))
    if (
        normalized_role == "admin"
        and "user_management" not in normalized_allowed_pages
        and limited_admin_pages.issubset(normalized_allowed_pages)
    ):
        return "admin_no_user_management"
    return normalized_role


def current_session_email_local():
    raw = (session.get("username") or session.get("email") or "").strip().lower()
    return raw.split("@")[0] if raw else ""


def current_user_is_root_admin():
    return current_session_email_local() in ROOT_ADMIN_LOCALS


def allowed_pages_for_current_user():
    if current_user_is_root_admin():
        return set(FULL_ACCESS_PAGES)
    return set(normalize_allowed_pages_with_legacy_portals(session.get("allowed_pages")))


def current_user_access_level():
    if current_user_is_root_admin():
        return ACCESS_LEVEL_READ_WRITE
    return normalize_access_level(
        session.get("access_level") or access_level_from_allowed_pages(session.get("allowed_pages"))
    )


def current_user_can_write():
    return current_user_access_level() == ACCESS_LEVEL_READ_WRITE


def user_can_access_page(page_key):
    normalized_page_key = (page_key or "").strip().lower()
    if normalized_page_key == "home":
        return can_access_home_dashboard()
    if normalized_page_key == "dashboard_reports":
        return can_access_reports_dashboard()
    return normalized_page_key in allowed_pages_for_current_user()


def can_access_reports_dashboard():
    allowed = allowed_pages_for_current_user()
    return bool(allowed.intersection(REPORT_ALLOWED_PAGES))


def permission_group_keys(allowed_pages=None):
    allowed = set(allowed_pages or allowed_pages_for_current_user())
    groups = set()
    if allowed.intersection({"sms", "bot", "f2m", "recording_storage", "human_service", "record", "nimbus_360"}):
        groups.add("services")
    if allowed.intersection(REPORT_ALLOWED_PAGES):
        groups.add("reports")
    if allowed.intersection(TICKETS_ONLY_ALLOWED_PAGES):
        groups.add("tickets")
    if allowed.intersection({"user_management", "configuration"}):
        groups.add("admin")
    return groups


def can_access_home_dashboard_for_allowed_pages(allowed_pages):
    allowed = set(allowed_pages or [])
    return "home" in allowed and len(permission_group_keys(allowed)) >= 2


def can_access_home_dashboard():
    return can_access_home_dashboard_for_allowed_pages(allowed_pages_for_current_user())


def first_ticket_route(allowed_pages=None):
    allowed = set(allowed_pages or allowed_pages_for_current_user())
    if "support_tickets" in allowed:
        return url_for("support_tickets_page")
    if "pais_tickets" in allowed:
        return url_for("pais_tickets_page")
    if "hot_tickets" in allowed:
        return url_for("hot_kiryot_tickets_page")
    if "nastia_tickets" in allowed:
        return url_for("nastia_tickets_page")
    return url_for("support_tickets_page")


def first_service_route(allowed_pages=None):
    allowed = set(allowed_pages or allowed_pages_for_current_user())
    if "sms" in allowed:
        return "/sms"
    if "bot" in allowed:
        return "/bot"
    if "f2m" in allowed:
        return "/f2m"
    if "recording_storage" in allowed:
        return "/recording-storage"
    if "human_service" in allowed:
        return "/human-service"
    if "record" in allowed:
        return "/record"
    if "nimbus_360" in allowed:
        return "/nimbus-360-central"
    return "/sms"


def landing_page_options_for_allowed_pages(allowed_pages):
    allowed = set(normalize_allowed_pages(allowed_pages))
    options = []
    if "home" in allowed:
        options.append("/home")
    if can_access_home_dashboard_for_allowed_pages(allowed):
        options.extend(["/dashboard-services", "/dashboard-service-tickets"])
    if allowed.intersection(REPORT_ALLOWED_PAGES):
        options.append("/dashboard-reports")
    if "sms" in allowed:
        options.append("/sms")
    if "bot" in allowed:
        options.append("/bot")
    if "f2m" in allowed:
        options.append("/f2m")
    if "recording_storage" in allowed:
        options.append("/recording-storage")
    if "human_service" in allowed:
        options.append("/human-service")
    if "record" in allowed:
        options.append("/record")
    if "support_tickets" in allowed:
        options.append("/support-tickets")
    if "pais_tickets" in allowed:
        options.append("/pais-tickets")
    if "hot_tickets" in allowed:
        options.append("/hot-kiryot-tickets")
    if "nastia_tickets" in allowed:
        options.append("/nastia-tickets")
    if "user_management" in allowed:
        options.append("/user-management")
    if "configuration" in allowed:
        options.append("/configuration")
    if "portals" in allowed:
        options.append("/portals")
    if "nimbus_360" in allowed:
        options.append("/nimbus-360-central")
    return list(dict.fromkeys(options))


def normalize_landing_page(landing_page, allowed_pages):
    normalized_landing = (landing_page or "").strip()
    allowed = set(normalize_allowed_pages(allowed_pages))
    options = landing_page_options_for_allowed_pages(allowed)
    if not options:
        return ""
    if normalized_landing in options:
        return normalized_landing
    if normalized_landing == "/dashboard-reports" and allowed.intersection(REPORT_ALLOWED_PAGES):
        return "/dashboard-reports"
    if normalized_landing == "/dashboard-services":
        return first_service_route(allowed)
    if normalized_landing == "/dashboard-service-tickets":
        return first_ticket_route(allowed)
    return options[0]


def first_allowed_route():
    allowed = allowed_pages_for_current_user()
    if support_user_is_assigned_technician():
        if "pais_tickets" in allowed:
            return url_for("pais_tickets_page")
        if "hot_tickets" in allowed:
            return url_for("hot_kiryot_tickets_page")
        if "support_tickets" in allowed:
            return url_for("support_tickets_page")
    landing_page = normalize_landing_page((session.get("landing_page") or "").strip(), allowed)
    if landing_page != (session.get("landing_page") or ""):
        session["landing_page"] = landing_page
    if landing_page == "/dashboard-reports" and can_access_reports_dashboard():
        return landing_page
    if landing_page in {"/home", "/dashboard-services", "/dashboard-service-tickets"}:
        if can_access_home_dashboard():
            return landing_page
    else:
        landing_key = route_page_key(landing_page) if landing_page else None
        if landing_page and landing_key and user_can_access_page(landing_key):
            return landing_page
    if can_access_home_dashboard():
        return url_for("home")
    if "tickets_monthly_report" in allowed:
        return url_for("tickets_monthly_report_page")
    if "features_status" in allowed:
        return url_for("features_status_page")
    if "features_report" in allowed:
        return url_for("features_report_page")
    if "feature_cancellations" in allowed:
        return url_for("feature_cancellations_page")
    if "support_tickets" in allowed:
        return url_for("support_tickets_page")
    if "pais_tickets" in allowed:
        return url_for("pais_tickets_page")
    if "hot_tickets" in allowed:
        return url_for("hot_kiryot_tickets_page")
    if "configuration" in allowed:
        return url_for("configuration_page")
    if "portals" in allowed:
        return url_for("portals_page")
    if "nimbus_360" in allowed:
        return url_for("nimbus_360_central")
    return url_for("home")



@app.context_processor
def inject_navigation_permissions():
    allowed = allowed_pages_for_current_user() if session.get("logged_in") else set()
    ticket_labels = {
        "support_tickets": "קריאות שירות",
        "pais_tickets": "קריאות שירות פיס",
        "hot_tickets": "קריאות שירות הוט",
        "nastia_tickets": "קריאות שירות נסטיה",
    }
    ticket_keys = [key for key in ("support_tickets", "pais_tickets", "hot_tickets", "nastia_tickets") if key in allowed]
    single_ticket_key = ticket_keys[0] if len(ticket_keys) == 1 else ""
    return {
        "nav_can_access_home": can_access_home_dashboard() if session.get("logged_in") else False,
        "nav_can_access_nimbus_360": "nimbus_360" in allowed,
        "nav_can_access_portals": "portals" in allowed,
        "nav_can_access_tickets": bool(allowed.intersection(TICKETS_ONLY_ALLOWED_PAGES)),
        "nav_tickets_route": first_ticket_route(allowed) if ticket_keys else url_for("support_tickets_page"),
        "nav_tickets_label": ticket_labels.get(single_ticket_key, "קריאות"),
        "nav_report_labels": [p["label"] for p in REPORT_CARDS if p["key"] in allowed],
        "nav_can_access_reports": bool(allowed.intersection(REPORT_ALLOWED_PAGES)),
        "nav_can_access_recordings": "record" in allowed,
        "nav_can_access_human_service": "human_service" in allowed,
        "nav_can_access_recording_storage": "recording_storage" in allowed,
        "nav_can_access_f2m": "f2m" in allowed,
        "nav_can_access_bot": "bot" in allowed,
        "nav_can_access_sms": "sms" in allowed,
        "nav_can_access_configuration": "configuration" in allowed,
        "nav_first_allowed_route": first_allowed_route() if session.get("logged_in") else url_for("login"),
    }
def support_page_key(board_slug=None, queue_slug=None):
    normalized_queue = (queue_slug or "").strip().lower()
    if normalized_queue == "nastia":
        return "nastia_tickets"
    normalized_board = (board_slug or "support").strip().lower()
    if normalized_board == "pais":
        return "pais_tickets"
    if normalized_board == "hot-kiryot":
        return "hot_tickets"
    return "support_tickets"


def attachment_allowed_page_keys(ticket_folder, filename=""):
    normalized_folder = (ticket_folder or "").strip()
    normalized_name = secure_filename(filename or "")
    if not re.fullmatch(r"TicketID\d{4}", normalized_folder):
        return set()

    for ticket in load_support_tickets():
        attachments = ticket.get("attachments") or []
        for attachment in attachments:
            if (attachment.get("folder") or "").strip() != normalized_folder:
                continue
            saved_name = secure_filename(attachment.get("saved_name") or "")
            if normalized_name and saved_name and saved_name != normalized_name:
                continue
            allowed = {board_page_key(ticket.get("board_slug"))}
            if pais_ticket_is_coordination(ticket):
                allowed.add("nastia_tickets")
            return allowed
    return set()


def can_access_attachment(ticket_folder, filename=""):
    allowed_page_keys = attachment_allowed_page_keys(ticket_folder, filename)
    return bool(allowed_page_keys and any(user_can_access_page(page_key) for page_key in allowed_page_keys))


def route_page_key(path):
    normalized_path = (path or "").strip().lower()
    if normalized_path in {"", "/"}:
        return None
    if normalized_path.startswith("/support-ticket-attachment"):
        ticket_folder = (request.view_args or {}).get("ticket_folder") or ""
        filename = (request.view_args or {}).get("filename") or ""
        allowed_page_keys = attachment_allowed_page_keys(ticket_folder, filename)
        return next(iter(sorted(allowed_page_keys))) if allowed_page_keys else None
    if normalized_path == "/support-tickets-data":
        return support_page_key(request.args.get("board"), request.args.get("queue"))
    if normalized_path in {"/push-subscriptions/subscribe", "/push-subscriptions/unsubscribe"}:
        ticket_pages = sorted(allowed_pages_for_current_user().intersection(TICKETS_ONLY_ALLOWED_PAGES))
        return ticket_pages[0] if ticket_pages else None
    if normalized_path == "/support-tickets-create":
        return support_page_key(request.form.get("board_slug"))
    if normalized_path in {
        "/support-tickets-update",
        "/support-tickets-attachments",
        "/support-tickets-attachment-delete",
        "/support-tickets-delete",
    }:
        payload = request.get_json(silent=True) if request.is_json else None
        ticket_id = ""
        board_slug = ""
        queue_slug = ""
        if isinstance(payload, dict):
            ticket_id = payload.get("ticket_id") or ""
            board_slug = payload.get("board_slug") or ""
            queue_slug = payload.get("source_ticket_queue") or ""
        else:
            ticket_id = request.form.get("ticket_id") or ""
            board_slug = request.form.get("board_slug") or ""
            queue_slug = request.form.get("queue") or ""
        ticket = find_support_ticket(load_support_tickets(), ticket_id) if ticket_id else None
        if ticket:
            board_slug = ticket.get("board_slug") or board_slug
        return support_page_key(board_slug, queue_slug)
    if normalized_path.startswith("/support-tickets"):
        return "support_tickets"
    if normalized_path.startswith("/pais-tickets"):
        return "pais_tickets"
    if normalized_path.startswith("/hot-kiryot-tickets"):
        return "hot_tickets"
    if normalized_path.startswith("/nastia-tickets"):
        return "nastia_tickets"
    for card in REPORT_CARDS:
        if normalized_path.startswith(card["path"]):
            return card["key"]
    if normalized_path == "/dashboard-reports":
        return "dashboard_reports"
    if normalized_path == "/portals":
        return "portals"
    if normalized_path.startswith("/nimbus-360-central/customer/") or normalized_path in {
        "/nimbus-360-central",
        "/nimbus-360-central-data",
    }:
        return "nimbus_360"
    if normalized_path.startswith("/dashboard-data") or normalized_path in {
        "/home",
        "/dashboard-services",
        "/dashboard-service-tickets",
        "/dashboard-service-tickets",
    }:
        return "home"
    if normalized_path.startswith("/configuration"):
        return "configuration"
    if normalized_path.startswith("/sms"):
        return "sms"
    if normalized_path.startswith("/bot"):
        return "bot"
    if normalized_path.startswith("/f2m"):
        return "f2m"
    if normalized_path.startswith("/recording-storage"):
        return "recording_storage"
    if normalized_path.startswith("/human-service"):
        return "human_service"
    if normalized_path.startswith("/record"):
        return "record"
    if normalized_path.startswith("/user-management"):
        return "user_management"
    return None


@app.after_request
def ensure_utf8_charset(response):
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "charset=" in content_type:
        return response
    if response.mimetype in {"text/html", "text/css", "application/javascript", "text/javascript", "application/json"}:
        response.headers["Content-Type"] = f"{response.mimetype}; charset=utf-8"
    return response


@app.before_request
def enforce_page_access():
    if not session.get("logged_in"):
        return None
    if request.path == "/dashboard-reports" and can_access_reports_dashboard():
        return None
    page_key = route_page_key(request.path)
    if not page_key or user_can_access_page(page_key):
        return None
    if (request.path.endswith("-data") or request.method != "GET"
            or request.path.startswith("/support-ticket-attachment")
            or request.endpoint == "user_management_nimbus_technicians"):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    return redirect(first_allowed_route())


def pais_ticket_is_coordination(ticket):
    if not board_supports_coordination((ticket.get("board_slug") or "").strip().lower()):
        return False
    details = ticket.get("details") or {}
    return (
        status_is_coordination_pending(ticket.get("status"))
        or bool((details.get("coordinated_worker") or "").strip())
        or bool((details.get("visit_date") or "").strip())
        or bool((details.get("visit_hour_from") or "").strip())
        or bool((details.get("visit_hour_to") or "").strip())
    )


def supabase_ticketing_enabled():
    return bool(SUPABASE_URL and SUPABASE_KEY)


def normalize_supabase_url(url):
    cleaned = (url or "").strip().rstrip("/")
    if cleaned.endswith("/rest/v1"):
        return cleaned[:-8]
    return cleaned


SUPABASE_URL = normalize_supabase_url(_RAW_SUPABASE_URL)


def default_ticket_boards():
    return normalize_legacy_hebrew_data([
        dict(board)
        for board in sorted(TICKET_BOARD_DEFAULTS.values(), key=lambda item: item["sort_order"])
    ])


def get_ticket_board(board_slug):
    board = TICKET_BOARD_DEFAULTS.get((board_slug or "").strip().lower())
    if board:
        return normalize_legacy_hebrew_data(dict(board))
    return normalize_legacy_hebrew_data(dict(TICKET_BOARD_DEFAULTS["support"]))


def board_supports_coordination(board_slug):
    return (board_slug or "").strip().lower() in {"support", "pais", "hot-kiryot"}


def board_has_coordination_report(board_slug):
    return bool(get_ticket_board(board_slug).get("report_enabled"))


def board_statuses(board_slug):
    normalized_board = (board_slug or "").strip().lower()
    if normalized_board == "support":
        return PAIS_STATUSES
    return PAIS_STATUSES if board_supports_coordination(board_slug) else SUPPORT_STATUSES


def board_page_key(board_slug):
    normalized_board_slug = (board_slug or "").strip().lower()
    if normalized_board_slug == "pais":
        return "pais_tickets"
    if normalized_board_slug == "hot-kiryot":
        return "hot_tickets"
    return "support_tickets"


def support_page_key(board_slug, queue_slug=""):
    normalized_queue = (queue_slug or "").strip().lower()
    if normalized_queue == "nastia":
        return "nastia_tickets"
    return board_page_key(board_slug)


def technician_notification_email(worker_name):
    return TECHNICIAN_NOTIFICATION_EMAILS.get(canonical_support_user_name(worker_name), "")


def support_ticket_assignee_choices(tickets=None):
    seen = set()
    choices = []

    def add_name(value):
        name = ticket_display_name(value)
        key = name.casefold() if isinstance(name, str) else name
        if not name or key in seen:
            return
        seen.add(key)
        choices.append(name)

    try:
        for profile in list_user_profiles():
            if profile.get("active") and (profile.get("full_name") or "").strip():
                add_name(profile.get("full_name"))
    except Exception:
        pass

    for legacy_name in SUPPORT_USERS:
        add_name(legacy_name)

    if tickets is None:
        try:
            tickets = load_support_tickets()
        except Exception:
            tickets = []

    for ticket in tickets or []:
        add_name((ticket or {}).get("assigned_to"))

    return choices


def support_ticket_assignee_set(tickets=None):
    return set(support_ticket_assignee_choices(tickets=tickets))


def technician_support_user_choices(tickets=None):
    known_names = {canonical_support_user_name(name) for name in TECHNICIAN_SUPPORT_USERS}
    known_names.update(canonical_support_user_name(name) for name in TECHNICIAN_NOTIFICATION_EMAILS.keys())
    seen = set()
    choices = []

    def add_name(value):
        name = canonical_support_user_name(value)
        if not name or name in seen or name not in known_names:
            return
        seen.add(name)
        choices.append(name)

    for worker_name in TECHNICIAN_SUPPORT_USERS:
        add_name(worker_name)

    if tickets is None:
        try:
            tickets = load_support_tickets()
        except Exception:
            tickets = []

    for ticket in tickets or []:
        add_name((ticket or {}).get("assigned_to"))
        add_name(((ticket or {}).get("details") or {}).get("coordinated_worker"))

    return choices


def technician_support_user_set(tickets=None):
    return set(technician_support_user_choices(tickets=tickets))


def parse_iso_date_value(value):
    raw_value = str(value or "").strip()
    if not raw_value:
        return None
    try:
        return datetime.strptime(raw_value, "%Y-%m-%d").date()
    except ValueError:
        return None


def technician_reminder_within_delivery_window(now=None):
    local_now = now or israel_now()
    if local_now.tzinfo is None:
        local_now = local_now.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))
    else:
        local_now = local_now.astimezone(ZoneInfo("Asia/Jerusalem"))
    target_time = local_now.replace(
        hour=TECHNICIAN_REMINDER_TARGET_HOUR,
        minute=TECHNICIAN_REMINDER_TARGET_MINUTE,
        second=0,
        microsecond=0,
    )
    return abs((local_now - target_time).total_seconds()) <= TECHNICIAN_REMINDER_WINDOW_MINUTES * 60


def support_ticket_reference_number(ticket):
    ticket_label = str(ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}").strip()
    details = ticket.get("details") or {}
    if (ticket.get("board_slug") or "").strip().lower() == "hot-kiryot":
        return (details.get("call_number") or "").strip() or ticket_label.lstrip("#")
    return ticket_label.lstrip("#")


def support_ticket_app_link(ticket):
    base_url = configured_support_app_base_url()
    if base_url:
        return base_url
    return (NASTIA_APP_LOGIN_URL or "").strip()


def technician_reminder_contact_value(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "support":
        return (details.get("service_contact") or "").strip()
    if board_slug == "hot-kiryot":
        return (details.get("on_site_contact") or details.get("technical_contact") or "").strip()
    name = (details.get("contact_name") or "").strip()
    phone = (details.get("contact_phone") or "").strip()
    if name and phone:
        return f"{name} | {phone}"
    return phone or name


def technician_reminder_summary_value(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "support":
        return (ticket.get("description") or details.get("service_mode") or "").strip()
    if board_slug == "hot-kiryot":
        return (details.get("issue_summary") or "").strip()
    return (details.get("customer_request") or "").strip()


def technician_reminder_ticket_context(ticket):
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    board = get_ticket_board(board_slug)
    details = ticket.get("details") or {}
    return {
        "board_name": (ticket.get("service_type") or board.get("name") or "").strip() or board.get("name") or "קריאת שירות",
        "ticket_label": str(ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}").strip(),
        "reference_number": support_ticket_reference_number(ticket),
        "address": coordination_ticket_calendar_address(ticket),
        "contact_value": technician_reminder_contact_value(ticket),
        "summary": technician_reminder_summary_value(ticket),
        "visit_date": (details.get("visit_date") or "").strip(),
        "visit_hour_from": (details.get("visit_hour_from") or "").strip(),
        "visit_hour_to": (details.get("visit_hour_to") or "").strip(),
        "app_link": support_ticket_app_link(ticket),
    }


def technician_reminder_delivery_marker(reminder_date, to_email):
    return f"{(reminder_date or '').strip()}|{(to_email or '').strip().lower()}"


def technician_reminder_already_sent(ticket, reminder_date, to_email):
    marker = technician_reminder_delivery_marker(reminder_date, to_email)
    for update in ticket.get("updates") or []:
        field_name = (update.get("field") or update.get("field_name") or "").strip()
        new_value = (update.get("to") or update.get("new_value") or "").strip()
        if field_name == TECHNICIAN_REMINDER_UPDATE_FIELD and new_value == marker:
            return True
    return False


def record_technician_reminder_delivery(tickets, reminder_date, worker_name, to_email, sent_at=None):
    reminder_tickets = [ticket for ticket in (tickets or []) if int(ticket.get("id") or 0) > 0]
    if not reminder_tickets:
        return

    sent_at_value = sent_at or israel_now().isoformat(timespec="seconds")
    marker = technician_reminder_delivery_marker(reminder_date, to_email)
    updates_payload = [{
        "ticket_id": int(ticket.get("id") or 0),
        "changed_at": sent_at_value,
        "actor": "System",
        "field_name": TECHNICIAN_REMINDER_UPDATE_FIELD,
        "old_value": (worker_name or "").strip(),
        "new_value": marker,
    } for ticket in reminder_tickets]

    if supabase_ticketing_enabled():
        _supabase_request(
            "POST",
            "ticket_updates",
            json_body=updates_payload,
            prefer="return=minimal",
        )
        return

    persisted = load_support_tickets()
    persisted_by_id = {int(ticket.get("id") or 0): ticket for ticket in persisted}
    for payload in updates_payload:
        local_ticket = persisted_by_id.get(payload["ticket_id"])
        if not local_ticket:
            continue
        local_ticket.setdefault("updates", []).append({
            "at": payload["changed_at"],
            "actor": payload["actor"],
            "field": payload["field_name"],
            "from": payload["old_value"],
            "to": payload["new_value"],
        })
    save_support_tickets(persisted)


def build_technician_daily_reminder_email(worker_name, tickets, reminder_date):
    normalized_tickets = sorted(
        [normalize_support_ticket(ticket) for ticket in tickets],
        key=lambda item: (
            str((item.get("details") or {}).get("visit_hour_from") or ""),
            int(item.get("id") or 0),
        ),
    )
    contexts = [technician_reminder_ticket_context(ticket) for ticket in normalized_tickets]
    reminder_date_display = reminder_date
    parsed_date = parse_iso_date_value(reminder_date)
    if parsed_date:
        reminder_date_display = parsed_date.strftime("%d.%m.%Y")

    subject_numbers = [context["reference_number"] for context in contexts if context.get("reference_number")]
    subject_preview = ", ".join(subject_numbers[:3]) if subject_numbers else reminder_date_display
    if len(subject_numbers) > 3:
        subject_preview = f"{subject_preview} ועוד {len(subject_numbers) - 3}"
    subject = f"תזכורת מס' קריאה : {subject_preview}"

    body_lines = [
        f"שלום {worker_name},",
        f"זוהי תזכורת לקריאות השירות שלך לתאריך {reminder_date_display}.",
        "",
    ]
    for index, context in enumerate(contexts, start=1):
        visit_window = " - ".join([value for value in [context["visit_hour_from"], context["visit_hour_to"]] if value]) or "-"
        body_lines.extend([
            f"{index}. [{context['board_name']}] מס' קריאה: {context['reference_number']}",
            f"מספר פנימי: {context['ticket_label']}",
            f"שעת ביקור: {visit_window}",
            f"כתובת: {context['address'] or '-'}",
            f"נייד / איש קשר: {context['contact_value'] or '-'}",
            f"תקציר: {context['summary'] or '-'}",
            f"קישור לאפליקציה: {context['app_link'] or NASTIA_APP_LOGIN_URL or '-'}",
            "",
        ])

    cards_html = "".join(
        f"""
        <div style="border:1px solid #e7dfd2;border-radius:12px;background:#fff;padding:16px 18px;margin:0 0 14px;">
          <div style="font-size:12px;color:#7b7267;font-weight:700;">{xml_escape(context['board_name'])}</div>
          <div style="font-size:22px;font-weight:800;margin-top:4px;">מס' קריאה: {xml_escape(context['reference_number'])}</div>
          <div style="font-size:13px;color:#7b7267;margin-top:4px;">מספר פנימי: {xml_escape(context['ticket_label'])}</div>
          <table role="presentation" style="width:100%;border-collapse:collapse;margin-top:14px;">
            <tr>
              <td style="padding:6px 0;color:#6a6258;font-weight:700;width:34%;">שעת ביקור</td>
              <td style="padding:6px 0;color:#1f2f46;">{xml_escape(" - ".join([value for value in [context['visit_hour_from'], context['visit_hour_to']] if value]) or "-")}</td>
            </tr>
            <tr>
              <td style="padding:6px 0;color:#6a6258;font-weight:700;">כתובת</td>
              <td style="padding:6px 0;color:#1f2f46;">{_pais_email_multiline_html(context['address'])}</td>
            </tr>
            <tr>
              <td style="padding:6px 0;color:#6a6258;font-weight:700;">נייד / איש קשר</td>
              <td style="padding:6px 0;color:#1f2f46;">{_pais_email_multiline_html(context['contact_value'])}</td>
            </tr>
            <tr>
              <td style="padding:6px 0;color:#6a6258;font-weight:700;">תקציר</td>
              <td style="padding:6px 0;color:#1f2f46;">{_pais_email_multiline_html(context['summary'])}</td>
            </tr>
          </table>
          <div style="margin-top:16px;text-align:center;">
            <a href="{xml_escape(context['app_link'] or NASTIA_APP_LOGIN_URL or '#')}" style="display:inline-block;background:#1f4f8f;color:#ffffff;text-decoration:none;padding:11px 18px;border-radius:8px;font-weight:700;">
              מעבר לקריאה באפליקציה
            </a>
          </div>
        </div>
        """
        for context in contexts
    )
    html_body = f"""\
<!DOCTYPE html>
<html lang="he" dir="rtl">
  <body style="margin:0;padding:24px;background:#f5f1ea;font-family:Arial,'Noto Sans Hebrew',sans-serif;color:#1f2f46;">
    <div style="max-width:760px;margin:0 auto;background:#fbfaf7;border:1px solid #ded5c9;border-radius:14px;overflow:hidden;">
      <div style="padding:20px 24px;background:linear-gradient(135deg,#eef4ff 0%,#f9f3e8 100%);border-bottom:1px solid #ded5c9;">
        <div style="font-size:13px;color:#7b7267;font-weight:700;">תזכורת יומית לטכנאי</div>
        <div style="font-size:28px;font-weight:800;margin-top:6px;">{xml_escape(worker_name)}</div>
        <div style="font-size:15px;color:#4d647e;margin-top:8px;">{xml_escape(reminder_date_display)} | {len(contexts)} קריאות מתואמות</div>
      </div>
      <div style="padding:24px;">
        <p style="margin:0 0 18px;font-size:15px;">אלו קריאות השירות המתואמות שלך להיום.</p>
        {cards_html}
      </div>
    </div>
  </body>
</html>
"""
    return subject, "\n".join(body_lines).strip(), html_body


def collect_technician_reminder_groups(reminder_date):
    reminder_groups = {}
    skipped_workers = []
    for ticket in load_support_tickets():
        if not board_supports_coordination(ticket.get("board_slug")) or support_ticket_is_done(ticket):
            continue
        details = ticket.get("details") or {}
        worker_name = (details.get("coordinated_worker") or "").strip()
        visit_date = (details.get("visit_date") or "").strip()
        if not worker_name or visit_date != reminder_date:
            continue
        to_email = technician_notification_email(worker_name)
        if not to_email:
            skipped_workers.append(worker_name)
            continue
        if technician_reminder_already_sent(ticket, reminder_date, to_email):
            continue
        reminder_groups.setdefault((worker_name, to_email), []).append(ticket)
    return reminder_groups, sorted(set(skipped_workers))


def send_daily_technician_reminders(reminder_date=None, force=False):
    now = israel_now()
    target_date = reminder_date or now.strftime("%Y-%m-%d")
    if not force and not technician_reminder_within_delivery_window(now):
        return {
            "ok": True,
            "skipped": True,
            "reason": "outside_delivery_window",
            "local_time": now.strftime("%Y-%m-%d %H:%M:%S %Z"),
            "target_date": target_date,
            "sent": [],
            "errors": [],
            "skipped_workers": [],
        }

    reminder_groups, skipped_workers = collect_technician_reminder_groups(target_date)
    result = {
        "ok": True,
        "skipped": False,
        "reason": "",
        "local_time": now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "target_date": target_date,
        "sent": [],
        "errors": [],
        "skipped_workers": skipped_workers,
    }

    for (worker_name, to_email), tickets in sorted(reminder_groups.items(), key=lambda item: item[0][0]):
        subject, body, html_body = build_technician_daily_reminder_email(worker_name, tickets, target_date)
        try:
            send_plain_email(
                to_email,
                subject,
                body,
                from_address=default_notification_from_address(),
                html_body=html_body,
            )
            record_technician_reminder_delivery(
                tickets,
                target_date,
                worker_name,
                to_email,
                sent_at=now.isoformat(timespec="seconds"),
            )
            result["sent"].append({
                "worker": worker_name,
                "email": to_email,
                "ticket_ids": [ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}" for ticket in tickets],
                "count": len(tickets),
            })
        except Exception as exc:
            result["ok"] = False
            result["errors"].append({
                "worker": worker_name,
                "email": to_email,
                "message": str(exc),
            })

    return result


def technician_reminder_request_authorized():
    expected_token = configured_technician_reminder_cron_token()
    if app.config.get("TESTING") and not expected_token:
        return True
    if session.get("logged_in") and support_user_is_admin():
        return True
    if not expected_token:
        return True
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header == f"Bearer {expected_token}":
        return True
    provided_token = (
        request.headers.get("X-Reminder-Token")
        or request.args.get("token")
        or request.form.get("token")
        or ""
    ).strip()
    return provided_token == expected_token


def _supabase_headers(prefer=None):
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _supabase_error_message(response):
    try:
        payload = response.json()
    except ValueError:
        return response.text or f"Supabase request failed with status {response.status_code}"
    return (
        payload.get("message")
        or payload.get("details")
        or payload.get("hint")
        or f"Supabase request failed with status {response.status_code}"
    )


def _supabase_request(method, path, *, params=None, json_body=None, prefer=None, timeout=20):
    response = requests.request(
        method,
        f"{SUPABASE_URL}/rest/v1/{path.lstrip('/')}",
        headers=_supabase_headers(prefer=prefer),
        params=params,
        json=json_body,
        timeout=timeout,
    )
    if response.status_code >= 400:
        raise RuntimeError(_supabase_error_message(response))
    return response




def _supabase_auth_headers():
    return {
        "apikey": SUPABASE_AUTH_KEY,
        "Authorization": f"Bearer {SUPABASE_AUTH_KEY}",
        "Content-Type": "application/json",
    }


def _supabase_auth_request(method, path, *, json_body=None, params=None):
    response = requests.request(
        method,
        f"{SUPABASE_URL}/auth/v1/{path.lstrip('/')}",
        headers=_supabase_auth_headers(),
        params=params,
        json=json_body,
        timeout=20,
    )
    if response.status_code >= 400:
        raise RuntimeError(_supabase_error_message(response))
    return response


def _supabase_table_name(configured_value, default_name):
    raw = str(configured_value or "").strip()
    if not raw:
        return default_name
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        path = (parsed.path or "").rstrip("/")
        if "/rest/v1/" in path:
            return path.split("/rest/v1/", 1)[1].strip("/") or default_name
        return path.strip("/") or default_name
    return raw.strip("/") or default_name


def supabase_users_table_name():
    return _supabase_table_name(SUPABASE_USERS_TABLE, "UserAuth")


def supabase_user_invites_table_name():
    return _supabase_table_name(SUPABASE_USER_INVITES_TABLE, "app_user_invites")


def supabase_user_groups_table_name():
    return _supabase_table_name(SUPABASE_USER_GROUPS_TABLE, "app_user_groups")


def supabase_auth_enabled():
    return bool(SUPABASE_URL and SUPABASE_AUTH_KEY)


def supabase_users_enabled():
    return bool(supabase_ticketing_enabled() and supabase_users_table_name())


def hash_user_invite_token(token):
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def generate_user_invite_token():
    return secrets.token_urlsafe(32)


def user_password_is_valid(password):
    value = str(password or "")
    if len(value) < USER_PASSWORD_MIN_LENGTH:
        return False
    if not re.search(r"[A-Z]", value):
        return False
    if not re.search(r"\d", value):
        return False
    return True


def normalize_user_profile_row(row):
    row = dict(row or {})
    stored_pages = row.get("allowed_pages")
    allowed_pages = normalize_stored_allowed_pages(stored_pages)
    access_level = access_level_from_allowed_pages(stored_pages)
    role = (row.get("role") or "user").strip().lower()
    if role == "admin" and LIMITED_ADMIN_TOKEN in (stored_pages or []):
        role = "admin_no_user_management"
    elif EXPLICIT_PAGES_TOKEN not in (stored_pages or []):
        role = effective_user_role(role, allowed_pages)
    return {
        "id": (row.get("id") or "").strip(),
        "email": (row.get("email") or "").strip().lower(),
        "full_name": (row.get("full_name") or "").strip(),
        "role": role,
        "group_code": (row.get("group_code") or "").strip(),
        "allowed_pages": allowed_pages,
        "nimbus_technician": stored_nimbus_technician(stored_pages),
        "access_level": access_level,
        "landing_page": normalize_landing_page((row.get("landing_page") or "").strip(), allowed_pages),
        "scope_type": (row.get("scope_type") or "").strip(),
        "scope_value": (row.get("scope_value") or "").strip(),
        "active": bool(row.get("active", True)),
        "invited_at": row.get("invited_at") or "",
        "onboarded_at": row.get("onboarded_at") or "",
        "last_login_at": row.get("last_login_at") or "",
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def get_user_profile_by_email(email):
    normalized_email = (email or "").strip().lower()
    if not (supabase_users_enabled() and normalized_email):
        return None
    response = _supabase_request(
        "GET",
        supabase_users_table_name(),
        params={
            "select": "id,email,full_name,role,group_code,allowed_pages,landing_page,scope_type,scope_value,active,invited_at,onboarded_at,last_login_at,created_at,updated_at",
            "email": f"eq.{normalized_email}",
            "limit": "1",
        },
    )
    rows = response.json() or []
    if not rows:
        return None
    return normalize_user_profile_row(rows[0])


def get_user_profile_by_id(user_id):
    normalized_user_id = str(user_id or "").strip()
    if not (supabase_users_enabled() and normalized_user_id):
        return None
    response = _supabase_request(
        "GET",
        supabase_users_table_name(),
        params={
            "select": "id,email,full_name,role,group_code,allowed_pages,landing_page,scope_type,scope_value,active,invited_at,onboarded_at,last_login_at,created_at,updated_at",
            "id": f"eq.{normalized_user_id}",
            "limit": "1",
        },
    )
    rows = response.json() or []
    if not rows:
        return None
    return normalize_user_profile_row(rows[0])


def list_user_profiles():
    if not supabase_users_enabled():
        return []
    response = _supabase_request(
        "GET",
        supabase_users_table_name(),
        params={
            "select": "id,email,full_name,role,group_code,allowed_pages,landing_page,scope_type,scope_value,active,invited_at,onboarded_at,last_login_at,created_at,updated_at",
            "order": "created_at.desc",
        },
    )
    return [normalize_user_profile_row(row) for row in (response.json() or [])]


def list_user_groups():
    if not supabase_ticketing_enabled():
        return []
    try:
        response = _supabase_request(
            "GET",
            supabase_user_groups_table_name(),
            params={"select": "id,code,name", "order": "name.asc"},
        )
    except Exception:
        return []
    rows = response.json() or []
    return [
        {
            "id": row.get("id"),
            "code": (row.get("code") or "").strip(),
            "name": (row.get("name") or "").strip(),
        }
        for row in rows
    ]


def create_supabase_auth_user(email, full_name=""):
    temp_password = secrets.token_urlsafe(24) + "A1"
    payload = {
        "email": email,
        "password": temp_password,
        "email_confirm": True,
        "user_metadata": {"full_name": full_name or ""},
    }
    response = _supabase_auth_request("POST", "admin/users", json_body=payload)
    return response.json()


def update_supabase_auth_user(user_id, payload):
    response = _supabase_auth_request("PUT", f"admin/users/{user_id}", json_body=payload)
    return response.json()


def list_supabase_auth_users(page=1, per_page=1000):
    response = _supabase_auth_request(
        "GET",
        "admin/users",
        params={"page": page, "per_page": per_page},
    )
    payload = response.json() or {}
    if isinstance(payload, dict):
        users = payload.get("users") or []
    elif isinstance(payload, list):
        users = payload
    else:
        users = []
    return [dict(user or {}) for user in users]


def find_supabase_auth_user_by_email(email):
    normalized_email = (email or "").strip().lower()
    if not (supabase_auth_enabled() and normalized_email):
        return None

    page = 1
    per_page = 1000
    while True:
        users = list_supabase_auth_users(page=page, per_page=per_page)
        if not users:
            return None
        for user in users:
            if (user.get("email") or "").strip().lower() == normalized_email:
                return user
        if len(users) < per_page:
            return None
        page += 1


def sign_in_supabase_auth_user(email, password):
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={
            "apikey": SUPABASE_AUTH_KEY,
            "Authorization": f"Bearer {SUPABASE_AUTH_KEY}",
            "Content-Type": "application/json",
        },
        json={"email": email, "password": password},
        timeout=20,
    )
    if response.status_code >= 400:
        raise RuntimeError(_supabase_error_message(response))
    return response.json()


def revoke_open_user_invites(user_id):
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        return
    _supabase_request(
        "PATCH",
        supabase_user_invites_table_name(),
        params={
            "user_id": f"eq.{normalized_user_id}",
            "used_at": "is.null",
            "revoked_at": "is.null",
        },
        json_body={"revoked_at": datetime.now(timezone.utc).isoformat()},
        prefer="return=minimal",
    )


def create_user_invite_record(email, user_id):
    token = generate_user_invite_token()
    token_hash = hash_user_invite_token(token)
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=USER_INVITE_LINK_TTL_HOURS)).isoformat()
    payload = {
        "email": email,
        "user_id": user_id,
        "token_hash": token_hash,
        "invited_by": None,
        "expires_at": expires_at,
    }
    _supabase_request(
        "POST",
        supabase_user_invites_table_name(),
        json_body=payload,
        prefer="return=representation",
    )
    return {"token": token, "expires_at": expires_at}


def get_invite_by_token(token):
    hashed = hash_user_invite_token(token)
    response = _supabase_request(
        "GET",
        supabase_user_invites_table_name(),
        params={
            "select": "id,email,user_id,expires_at,used_at,revoked_at,created_at",
            "token_hash": f"eq.{hashed}",
            "limit": "1",
        },
    )
    rows = response.json() or []
    if not rows:
        return None
    return rows[0]


def invite_is_usable(invite_row):
    if not invite_row:
        return False
    if invite_row.get("used_at") or invite_row.get("revoked_at"):
        return False
    expires_at = invite_row.get("expires_at") or ""
    try:
        return datetime.now(timezone.utc) < datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError:
        return False


def build_user_invite_link(token):
    base_url = configured_support_app_base_url() or request.url_root.rstrip("/")
    return f"{base_url}/welcome?token={quote(token)}"


def send_user_invite_email(to_address, invite_link, full_name=""):
    greeting_name = (full_name or "").strip() or (to_address or "").split("@")[0]
    subject = "Nimbus הזמנה להגדרת משתמש"
    body = (
        f"שלום {greeting_name},\n\n"
        "נוצר עבורך משתמש חדש במערכת Nimbus.\n"
        "כדי להגדיר סיסמה ראשונית ולהפעיל את החשבון, יש לפתוח את הקישור הבא:\n\n"
        f"{invite_link}\n\n"
        f"הקישור תקף ל-{USER_INVITE_LINK_TTL_HOURS} שעות."
    )
    html_body = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;direction:rtl;text-align:right;max-width:640px;margin:0 auto;">
      <h2 style="color:#163f72;">ברוך/ה הבא/ה ל-Nimbus</h2>
      <p>שלום {xml_escape(greeting_name)},</p>
      <p>נוצר עבורך משתמש חדש במערכת. כדי להגדיר סיסמה ראשונית ולהפעיל את החשבון, יש ללחוץ על הכפתור:</p>
      <p style="margin:24px 0;">
        <a href="{xml_escape(invite_link)}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:10px;font-weight:700;">הגדרת סיסמה ראשונית</a>
      </p>
      <p>אם הכפתור לא נפתח, אפשר להעתיק את הקישור הבא:</p>
      <p dir="ltr" style="word-break:break-all;">{xml_escape(invite_link)}</p>
      <p>הקישור תקף ל-{USER_INVITE_LINK_TTL_HOURS} שעות.</p>
    </div>
    """
    send_plain_email(
        to_address,
        subject,
        body,
        from_address=USER_INVITE_FROM,
        html_body=html_body,
    )







def send_registration_request_email(requested_email, full_name="", organization=""):
    normalized_email = (requested_email or "").strip().lower()
    display_name = (full_name or "").strip()
    organization_name = (organization or "").strip()
    recipient = (USER_REGISTRATION_REQUEST_TO or "").strip()
    if not recipient:
        raise RuntimeError("Registration approval email recipient is not configured")

    requested_at = datetime.now(timezone.utc).astimezone().strftime('%d/%m/%Y %H:%M')
    subject = "Nimbus בקשת הרשמה חדשה"
    body_lines = [
        "התקבלה בקשת הרשמה חדשה לעמוד ההתחברות של Nimbus.",
        "",
        f"אימייל מבוקש: {normalized_email}",
    ]
    if display_name:
        body_lines.append(f"שם מלא: {display_name}")
    if organization_name:
        body_lines.append(f"שם מחלקה: {organization_name}")
    body_lines.extend([
        f"תאריך: {requested_at}",
        "",
        "יש לבדוק את הבקשה ולאשר יצירת משתמש לפי הצורך.",
    ])
    body = "\n".join(body_lines)

    html_name = f"<p><strong>שם מלא:</strong> {xml_escape(display_name)}</p>" if display_name else ""
    html_organization = f"<p><strong>שם מחלקה:</strong> {xml_escape(organization_name)}</p>" if organization_name else ""
    html_body = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;direction:rtl;text-align:right;max-width:640px;margin:0 auto;">
      <h2 style="color:#163f72;">בקשת הרשמה חדשה</h2>
      <p>התקבלה בקשת הרשמה חדשה לעמוד ההתחברות של Nimbus.</p>
      <p><strong>אימייל מבוקש:</strong> {xml_escape(normalized_email)}</p>
      {html_name}
      {html_organization}
      <p><strong>תאריך:</strong> {xml_escape(requested_at)}</p>
      <p>יש לבדוק את הבקשה ולאשר יצירת משתמש לפי הצורך.</p>
    </div>
    """
    send_plain_email(
        recipient,
        subject,
        body,
        from_address=USER_INVITE_FROM,
        html_body=html_body,
    )


def find_login_account_by_email(email):
    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        return {"profile": None, "auth_user": None, "email": ""}
    profile = get_user_profile_by_email(normalized_email)
    auth_user = None
    if profile and profile.get("id"):
        auth_user = {"id": profile.get("id"), "email": profile.get("email") or normalized_email}
    elif supabase_auth_enabled():
        try:
            auth_user = find_supabase_auth_user_by_email(normalized_email)
        except Exception:
            auth_user = None

    return {
        "profile": profile,
        "auth_user": auth_user,
        "email": normalized_email,
    }


def reset_login_account_password(email, new_password):
    account = find_login_account_by_email(email)
    profile = account.get("profile") or {}
    auth_user = account.get("auth_user") or {}
    user_id = str((profile.get("id") or auth_user.get("id") or "")).strip()
    if not user_id:
        raise ValueError("No account found for this email")
    if not supabase_auth_enabled():
        raise RuntimeError("Supabase Auth is not configured")

    update_payload = {"password": new_password, "email_confirm": True}
    full_name = (profile.get("full_name") or "").strip()
    if full_name:
        update_payload["user_metadata"] = {"full_name": full_name}
    update_supabase_auth_user(user_id, update_payload)
    return account
def set_user_management_profile_active(user_id, active):
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("מזהה משתמש חסר")
    profile = get_user_profile_by_id(normalized_user_id)
    if not profile:
        raise ValueError("המשתמש לא נמצא")

    _supabase_request(
        "PATCH",
        supabase_users_table_name(),
        params={"id": f"eq.{normalized_user_id}"},
        json_body={"active": bool(active)},
        prefer="return=minimal",
    )
    return get_user_profile_by_id(normalized_user_id) or {**profile, "active": bool(active)}

def update_user_management_profile(user_id, email, full_name, role, group_code, allowed_pages, landing_page, scope_type, scope_value, access_level, nimbus_technician=None):
    normalized_user_id = str(user_id or "").strip()
    if not normalized_user_id:
        raise ValueError("מזהה משתמש חסר")
    normalized_email = (email or "").strip().lower()
    if not full_name:
        raise ValueError("Full name is required")
    if not normalized_email:
        raise ValueError("אימייל הוא שדה חובה")
    if not email_address_is_valid(normalized_email):
        raise ValueError("כתובת האימייל לא תקינה")
    if role not in {"admin", "admin_no_user_management", "user", "tickets_only", "hot_submitter", "assigned_technician", "external_technician"}:
        raise ValueError("תפקיד לא תקין")

    allowed_pages = selected_user_management_pages(allowed_pages, role)
    access_level = normalize_access_level(access_level)
    landing_page = normalize_landing_page(landing_page, allowed_pages)
    persisted_role = persisted_user_role(role, allowed_pages)
    if not allowed_pages:
        raise ValueError("יש לבחור לפחות עמוד מורשה אחד")

    profile = get_user_profile_by_id(normalized_user_id)
    if not profile:
        raise ValueError("המשתמש לא נמצא")

    existing_profile = get_user_profile_by_email(normalized_email)
    if existing_profile and existing_profile.get("id") != normalized_user_id:
        raise ValueError("כבר קיים חשבון עם האימייל הזה")

    technician = selected_nimbus_technician(allowed_pages, nimbus_technician, profile)
    update_supabase_auth_user(
        normalized_user_id,
        {
            "email": normalized_email,
            "email_confirm": True,
            "user_metadata": {"full_name": full_name or ""},
        },
    )

    response = _supabase_request(
        "PATCH",
        supabase_users_table_name(),
        params={"id": f"eq.{normalized_user_id}"},
        json_body={
            "email": normalized_email,
            "full_name": full_name,
            "role": persisted_role,
            "group_code": group_code,
            "allowed_pages": build_allowed_pages_payload(allowed_pages, access_level, role, technician),
            "landing_page": landing_page,
            "scope_type": scope_type or None,
            "scope_value": scope_value or None,
        },
        prefer="return=representation",
    )
    rows = response.json() or []
    if not rows:
        raise ValueError("המשתמש לא נמצא")

    if normalized_email != (profile.get("email") or "").strip().lower():
        revoke_open_user_invites(normalized_user_id)

    return normalize_user_profile_row(rows[0])

def create_or_refresh_user_invite(email, full_name, role, group_code, allowed_pages, landing_page, scope_type, scope_value, access_level, nimbus_technician=None):
    normalized_email = (email or "").strip().lower()
    allowed_pages = selected_user_management_pages(allowed_pages, role)
    access_level = normalize_access_level(access_level)
    landing_page = normalize_landing_page(landing_page, allowed_pages)
    persisted_role = persisted_user_role(role, allowed_pages)
    if not full_name:
        raise ValueError("Full name is required")
    if not normalized_email:
        raise ValueError("Email is required")
    if not email_address_is_valid(normalized_email):
        raise ValueError("Invalid email address")
    if not supabase_auth_enabled():
        raise RuntimeError("Supabase Auth is not configured")

    invited_at = datetime.now(timezone.utc).isoformat()
    existing_account = False
    profile = get_user_profile_by_email(normalized_email)
    technician = selected_nimbus_technician(allowed_pages, nimbus_technician, profile)
    if profile:
        existing_account = True
        user_id = profile["id"]
        _supabase_request(
            "PATCH",
            supabase_users_table_name(),
            params={"id": f"eq.{user_id}"},
            json_body={
                "full_name": full_name,
                "role": persisted_role,
                "group_code": group_code,
                "allowed_pages": build_allowed_pages_payload(allowed_pages, access_level, role, technician),
                "landing_page": landing_page,
                "scope_type": scope_type or None,
                "scope_value": scope_value or None,
                "active": True,
                "invited_at": invited_at,
            },
            prefer="return=minimal",
        )
        try:
            update_supabase_auth_user(user_id, {"email": normalized_email, "email_confirm": True, "user_metadata": {"full_name": full_name or ""}})
        except Exception:
            pass
    else:
        auth_user = None
        try:
            auth_user = create_supabase_auth_user(normalized_email, full_name=full_name)
        except Exception:
            auth_user = find_supabase_auth_user_by_email(normalized_email)
            if not auth_user:
                raise
            existing_account = True

        user_id = (auth_user.get("id") or "").strip()
        if not user_id:
            raise RuntimeError("Failed to create Supabase auth user")

        try:
            update_supabase_auth_user(user_id, {"email": normalized_email, "email_confirm": True, "user_metadata": {"full_name": full_name or ""}})
        except Exception:
            pass

        _supabase_request(
            "POST",
            supabase_users_table_name(),
            json_body={
                "id": user_id,
                "email": normalized_email,
                "full_name": full_name,
                "role": persisted_role,
                "group_code": group_code,
                "allowed_pages": build_allowed_pages_payload(allowed_pages, access_level, role, technician),
                "landing_page": landing_page,
                "scope_type": scope_type or None,
                "scope_value": scope_value or None,
                "active": True,
                "invited_at": invited_at,
            },
            prefer="return=representation",
        )

    revoke_open_user_invites(user_id)
    invite = create_user_invite_record(normalized_email, user_id)
    invite_link = build_user_invite_link(invite["token"])
    send_user_invite_email(normalized_email, invite_link, full_name=full_name)
    return {
        "user_id": user_id,
        "email": normalized_email,
        "invite_link": invite_link,
        "expires_at": invite["expires_at"],
        "existing_account": existing_account,
    }


def supabase_storage_enabled():
    return bool(SUPABASE_URL and SUPABASE_KEY and SUPABASE_STORAGE_BUCKET)


def running_on_vercel():
    return bool((os.environ.get("VERCEL") or "").strip())


def app_log_dir():
    if running_on_vercel():
        return os.path.join(tempfile.gettempdir(), "app_logs")
    return LOG_DIR


def app_log_path(filename):
    return os.path.join(app_log_dir(), filename)


def support_log_path():
    if running_on_vercel():
        return app_log_path(os.path.basename(SUPPORT_LOG_FILE))
    return SUPPORT_LOG_FILE


_INFORU_LOG_TABLE_CACHE = None


def normalize_did_value(value):
    raw = str(value or "").strip()
    if not re.fullmatch(r"\+?[0-9()\s.-]+", raw):
        return ""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("972") and len(digits) in (11, 12):
        return "0" + digits[3:]
    return digits


def supabase_inforu_log_enabled():
    return bool(SUPABASE_URL and SUPABASE_KEY and INFORU_LOG_TABLE and INFORU_LOG_DID_COLUMN and INFORU_LOG_SENT_AT_COLUMN)


def inforu_log_table_candidates():
    candidates = []
    for table_name in (INFORU_LOG_TABLE, "inforu_logs", "inforu_log"):
        table_name = (table_name or "").strip()
        if table_name and table_name not in candidates:
            candidates.append(table_name)
    return candidates


def resolve_inforu_log_table_name():
    global _INFORU_LOG_TABLE_CACHE
    if _INFORU_LOG_TABLE_CACHE:
        return _INFORU_LOG_TABLE_CACHE

    last_error = None
    for table_name in inforu_log_table_candidates():
        try:
            _supabase_request(
                "GET",
                table_name,
                params={
                    "select": f"{INFORU_LOG_DID_COLUMN},{INFORU_LOG_SENT_AT_COLUMN}",
                    "limit": "1",
                    "order": f"{INFORU_LOG_SENT_AT_COLUMN}.desc",
                },
            )
            _INFORU_LOG_TABLE_CACHE = table_name
            return table_name
        except Exception as exc:
            last_error = exc

    raise RuntimeError(last_error or "Inforu Supabase log table is not available")


def inforu_log_dir():
    if running_on_vercel():
        return os.path.join(tempfile.gettempdir(), "did_inforu")
    return "did_inforu"


def inforu_log_path():
    return os.path.join(inforu_log_dir(), INFORU_LOG_FILENAME)


def read_local_inforu_log_text():
    path = inforu_log_path()

    if not os.path.exists(path):
        fallback_dir = inforu_log_dir()
        if os.path.isdir(fallback_dir):
            txt_files = [f for f in os.listdir(fallback_dir) if f.lower().endswith(".txt")]
            if txt_files:
                path = os.path.join(fallback_dir, txt_files[0])
            else:
                return ""
        else:
            return ""

    with open(path, "rb") as f:
        raw = f.read()

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        content = raw.decode("cp1255", errors="replace")

    if "׳" in content:
        try:
            repaired = content.encode("latin1", errors="ignore").decode("utf-8", errors="ignore")
            if repaired.strip():
                content = repaired
        except Exception:
            pass

    return content


def format_sent_date(sent_at):
    raw = str(sent_at or "").strip()
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%d.%m.%Y")
    except Exception:
        return raw


def parse_local_inforu_log_entries():
    text = read_local_inforu_log_text()
    if not text.strip():
        return []

    entries = []
    matches = list(re.finditer(r"==(\d{2}\.\d{2}\.\d{4})==", text))
    if not matches:
        for did in re.findall(r"0\d{8,9}", text):
            entries.append({
                "did": did,
                "sent_at": "",
                "sent_date": "",
                "source": "local",
            })
        return entries

    for index, match in enumerate(matches):
        sent_date = match.group(1)
        block_start = match.end()
        block_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[block_start:block_end]
        try:
            sent_at = datetime.strptime(sent_date, "%d.%m.%Y").isoformat()
        except Exception:
            sent_at = ""
        for did in re.findall(r"0\d{8,9}", block):
            entries.append({
                "did": did,
                "sent_at": sent_at,
                "sent_date": sent_date,
                "source": "local",
            })

    return entries


def load_supabase_inforu_log_entries():
    if not supabase_inforu_log_enabled():
        return []

    table_name = resolve_inforu_log_table_name()
    rows = []
    while True:
        page = _supabase_request("GET", table_name, params={
            "select": f"{INFORU_LOG_DID_COLUMN},{INFORU_LOG_SENT_AT_COLUMN}",
            "order": f"{INFORU_LOG_SENT_AT_COLUMN}.desc,{INFORU_LOG_DID_COLUMN}",
            "limit": 500, "offset": len(rows),
        }).json()
        rows.extend(page)
        if len(page) < 500:
            break

    entries = []
    for row in rows:
        did = normalize_did_value(row.get(INFORU_LOG_DID_COLUMN))
        if not did:
            continue
        sent_at = str(row.get(INFORU_LOG_SENT_AT_COLUMN) or "").strip()
        entries.append({
            "did": did,
            "sent_at": sent_at,
            "sent_date": format_sent_date(sent_at),
            "source": "supabase",
        })
    return entries


def sort_inforu_log_entries(entries):
    def sort_key(entry):
        raw = str(entry.get("sent_at") or "").strip()
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return (dt, entry.get("did") or "")
        except Exception:
            return (datetime.min, entry.get("did") or "")

    return sorted(entries, key=sort_key, reverse=True)


def collect_inforu_log_entries():
    entries = []
    supabase_error = None

    if supabase_inforu_log_enabled():
        try:
            entries.extend(load_supabase_inforu_log_entries())
        except Exception as exc:
            supabase_error = exc

    entries.extend(parse_local_inforu_log_entries())

    latest_by_did = {}
    for entry in entries:
        did = normalize_did_value(entry.get("did"))
        if not did:
            continue
        normalized = {
            "did": did,
            "sent_at": str(entry.get("sent_at") or "").strip(),
            "sent_date": str(entry.get("sent_date") or "").strip(),
            "source": entry.get("source") or "local",
        }
        current = latest_by_did.get(did)
        if current is None:
            latest_by_did[did] = normalized
            continue

        current_sent_at = current.get("sent_at") or ""
        next_sent_at = normalized.get("sent_at") or ""
        if next_sent_at >= current_sent_at:
            if current.get("source") == "supabase" and normalized.get("source") != "supabase":
                normalized["source"] = "supabase"
            latest_by_did[did] = normalized

    merged = sort_inforu_log_entries(list(latest_by_did.values()))
    return merged, supabase_error


def inforu_sent_numbers():
    entries, _ = collect_inforu_log_entries()
    numbers = {entry["did"] for entry in entries if entry.get("did")}
    if supabase_ticketing_enabled():
        numbers.update(filter(None, map(normalize_did_value, sms_lookup.confirmed_dids(_supabase_request))))
    return numbers


def append_local_inforu_log_entries(entries):
    entries = [entry for entry in entries if normalize_did_value(entry.get("did"))]
    if not entries:
        return

    log_dir = inforu_log_dir()
    os.makedirs(log_dir, exist_ok=True)
    path = inforu_log_path()

    grouped = {}
    for entry in sort_inforu_log_entries(entries):
        sent_date = entry.get("sent_date") or format_sent_date(entry.get("sent_at")) or datetime.now().strftime("%d.%m.%Y")
        grouped.setdefault(sent_date, []).append(normalize_did_value(entry.get("did")))

    with open(path, "a", encoding="utf-8") as f:
        for sent_date, dids in grouped.items():
            numbers_str = " , ".join(dict.fromkeys(dids))
            block = f"""
=={sent_date}==
\u05e9\u05dc\u05d5\u05dd \u05e8\u05d1,
\u05d0\u05e0\u05d5 \u05d7\u05d1\u05e8\u05ea \u05e0\u05d9\u05de\u05d1\u05d5\u05e1 \u05d8\u05dc\u05e7\u05d5\u05dd \u05d1\u05e2\"\u05de (\u05d7.\u05e4 514684125), \u05de\u05d0\u05e9\u05e8\u05d9\u05dd \u05d1\u05d6\u05d0\u05ea \u05db\u05d9 \u05de\u05e1\u05e4\u05e8\u05d9 \u05d4\u05e7\u05d5 \u05d4\u05d1\u05d0\u05d9\u05dd:
{numbers_str}
\u05d4\u05dd \u05d1\u05d1\u05e2\u05dc\u05d5\u05ea\u05e0\u05d5/\u05d1\u05d1\u05e2\u05dc\u05d5\u05ea \u05dc\u05e7\u05d5\u05d7 \u05e9\u05dc\u05e0\u05d5 \u05d5\u05d0\u05d9\u05e0\u05dd \u05de\u05ea\u05d7\u05d6\u05d9\u05dd.
\u05e0\u05e9\u05de\u05d7 \u05dc\u05d1\u05d9\u05e6\u05d5\u05e2 \u05d0\u05d9\u05de\u05d5\u05ea \u05de\u05e1\u05e4\u05e8 \u05dc\u05e6\u05d5\u05e8\u05da \u05e7\u05d9\u05d3\u05d5\u05dd \u05d4\u05e7\u05de\u05ea \u05d4\u05e9\u05d9\u05e8\u05d5\u05ea.
\u05ea\u05d5\u05d3\u05d4

"""
            f.write(block)


def save_inforu_log_entries(entries):
    clean_entries = []
    for entry in entries:
        did = normalize_did_value(entry.get("did"))
        if not did:
            continue
        sent_at = str(entry.get("sent_at") or "").strip() or datetime.now(timezone.utc).isoformat()
        clean_entries.append({
            "did": did,
            "sent_at": sent_at,
            "sent_date": format_sent_date(sent_at),
            "source": entry.get("source") or "supabase",
        })

    if not clean_entries:
        return

    supabase_error = None
    if supabase_inforu_log_enabled():
        try:
            table_name = resolve_inforu_log_table_name()
            payload = []
            for entry in clean_entries:
                payload.append({
                    INFORU_LOG_DID_COLUMN: entry["did"],
                    INFORU_LOG_SENT_AT_COLUMN: entry["sent_at"],
                })
            _supabase_request(
                "POST",
                table_name,
                json_body=payload,
                prefer="return=minimal",
            )
        except Exception as exc:
            supabase_error = exc
            print(f"Inforu Supabase log warning: {exc}")

    append_local_inforu_log_entries(clean_entries)

    if supabase_inforu_log_enabled() and supabase_error:
        raise supabase_error


def build_inforu_log_text(entries):
    lines = []
    for entry in sort_inforu_log_entries(entries):
        sent_date = entry.get("sent_date") or format_sent_date(entry.get("sent_at")) or "-"
        source = entry.get("source") or "local"
        lines.append(f"{sent_date}\t{entry.get('did') or ''}\t{source}")
    return "\n".join(lines)


def _supabase_storage_headers(*, content_type=None, extra_headers=None):
    headers = _supabase_headers()
    if content_type:
        headers["Content-Type"] = content_type
    if extra_headers:
        headers.update(extra_headers)
    return headers


def _supabase_storage_url(path):
    return f"{SUPABASE_URL}/storage/v1/{path.lstrip('/')}"


def _supabase_storage_object_path(ticket_folder, saved_name):
    object_parts = [part for part in (SUPABASE_STORAGE_PREFIX, ticket_folder, saved_name) if part]
    return "/".join(object_parts)


def upload_supabase_storage_object(object_path, file_storage, content_type):
    if not supabase_storage_enabled():
        raise RuntimeError("SUPABASE_STORAGE_BUCKET is not configured")
    file_storage.stream.seek(0)
    response = requests.post(
        _supabase_storage_url(f"object/{SUPABASE_STORAGE_BUCKET}/{quote(object_path, safe='/')}"),
        headers=_supabase_storage_headers(
            content_type=content_type,
            extra_headers={"x-upsert": "false", "cache-control": "3600"},
        ),
        data=file_storage.stream.read(),
        timeout=20,
    )
    if response.status_code >= 400:
        raise RuntimeError(_supabase_error_message(response))
    return response


def delete_supabase_storage_object(object_path):
    if not supabase_storage_enabled():
        return
    response = requests.delete(
        _supabase_storage_url(f"object/{SUPABASE_STORAGE_BUCKET}"),
        headers=_supabase_storage_headers(content_type="application/json"),
        json={"prefixes": [object_path]},
        timeout=20,
    )
    if response.status_code >= 400 and response.status_code != 404:
        raise RuntimeError(_supabase_error_message(response))


def download_supabase_storage_object(object_path):
    if not supabase_storage_enabled():
        return None
    response = requests.get(
        _supabase_storage_url(f"object/authenticated/{SUPABASE_STORAGE_BUCKET}/{quote(object_path, safe='/')}"),
        headers=_supabase_storage_headers(),
        timeout=20,
    )
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise RuntimeError(_supabase_error_message(response))
    return response


def load_ticket_boards():
    if not supabase_ticketing_enabled():
        return normalize_legacy_hebrew_data(default_ticket_boards())

    try:
        response = _supabase_request(
            "GET",
            "ticket_boards",
            params={
                "select": "slug,name,icon_path,route_path,sort_order",
                "order": "sort_order.asc",
            },
        )
        rows = response.json()
        if not isinstance(rows, list) or not rows:
            return default_ticket_boards()
        merged_rows = []
        seen_slugs = set()
        for row in rows:
            board_slug = (row.get("slug") or "").strip().lower()
            default_board = TICKET_BOARD_DEFAULTS.get(board_slug, {})
            merged_rows.append({**default_board, **row})
            if board_slug:
                seen_slugs.add(board_slug)
        for board_slug, default_board in TICKET_BOARD_DEFAULTS.items():
            if board_slug not in seen_slugs:
                merged_rows.append(dict(default_board))
        return normalize_legacy_hebrew_data(sorted(merged_rows, key=lambda item: item.get("sort_order", 999)))
    except Exception:
        return normalize_legacy_hebrew_data(default_ticket_boards())


def _merge_supabase_ticket_rows(ticket_rows, attachments, updates):
    attachments_by_ticket = {}
    for attachment in attachments:
        ticket_id = int(attachment.get("ticket_id") or 0)
        attachments_by_ticket.setdefault(ticket_id, []).append({
            "original_name": attachment.get("original_name") or "",
            "saved_name": attachment.get("saved_name") or "",
            "folder": attachment.get("folder") or "",
            "url": attachment.get("url") or "",
        })

    updates_by_ticket = {}
    for update in updates:
        ticket_id = int(update.get("ticket_id") or 0)
        updates_by_ticket.setdefault(ticket_id, []).append({
            "at": update.get("changed_at") or "",
            "actor": update.get("actor") or "",
            "field": update.get("field_name") or "",
            "from": update.get("old_value") or "",
            "to": update.get("new_value") or "",
        })

    merged = []
    for row in ticket_rows:
        ticket_id = int(row.get("id") or 0)
        merged.append(normalize_support_ticket({
            **row,
            "attachments": attachments_by_ticket.get(ticket_id, []),
            "updates": updates_by_ticket.get(ticket_id, []),
        }))
    return merged


def _load_supabase_tickets(board_slug=None, *, created_from=None, created_before=None, before_id=None, limit=None, include_related=True):
    params = {
        "select": "id,board_slug,created_at,created_at_display,creator,ticket_type,service_type,domain,priority,description,solution,status,assigned_to,details",
        "order": "id.desc",
    }
    if board_slug:
        params["board_slug"] = f"eq.{board_slug}"
    if created_from:
        params["created_at"] = f"gte.{created_from.isoformat()}"
    elif created_before:
        params["created_at"] = f"lt.{created_before.isoformat()}"
    if before_id:
        params["id"] = f"lt.{int(before_id)}"
    if limit:
        params["limit"] = str(max(1, int(limit)))

    response = _supabase_request("GET", "support_tickets", params=params)
    ticket_rows = response.json()
    if not ticket_rows:
        return []

    if not include_related:
        return _merge_supabase_ticket_rows(ticket_rows, [], [])

    ticket_ids = [str(int(ticket.get("id") or 0)) for ticket in ticket_rows if int(ticket.get("id") or 0) > 0]
    id_filter = f"in.({','.join(ticket_ids)})"
    attachments = []
    try:
        attachments = _supabase_request(
            "GET",
            "ticket_attachments",
            params={
                "select": "ticket_id,original_name,saved_name,folder,url",
                "ticket_id": id_filter,
                "order": "id.asc",
            },
        ).json()
    except Exception as exc:
        print(f"Supabase ticket attachments warning for board {board_slug or 'all'}: {exc}")

    updates = []
    try:
        updates = _supabase_request(
            "GET",
            "ticket_updates",
            params={
                "select": "ticket_id,changed_at,actor,field_name,old_value,new_value",
                "ticket_id": id_filter,
                "order": "id.asc",
            },
        ).json()
    except Exception as exc:
        print(f"Supabase ticket updates warning for board {board_slug or 'all'}: {exc}")

    return _merge_supabase_ticket_rows(ticket_rows, attachments, updates)


def build_support_ticket_summary(ticket):
    normalized = normalize_support_ticket(ticket)
    summary = dict(normalized)
    attachments = list(summary.get("attachments") or [])
    summary["attachment_count"] = len(attachments)
    summary["attachments"] = attachments[:1]
    details = dict(summary.get("details") or {})
    details.pop("field_report", None)
    summary["details"] = details
    summary["updates"] = []
    summary["has_full_details"] = False
    return summary


def load_support_tickets(board_slug=None, *, created_from=None, created_before=None, before_id=None, limit=None, include_related=True):
    if supabase_ticketing_enabled():
        try:
            return _load_supabase_tickets(
                board_slug=board_slug,
                created_from=created_from,
                created_before=created_before,
                before_id=before_id,
                limit=limit,
                include_related=include_related,
            )
        except Exception as exc:
            print(f"Supabase ticket load warning for board {board_slug or 'all'}: {exc}")

    ensure_support_log_file()
    tickets = []
    with open(support_log_path(), "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                tickets.append(normalize_support_ticket(json.loads(line)))
            except json.JSONDecodeError:
                continue
    if board_slug:
        tickets = [ticket for ticket in tickets if ticket.get("board_slug") == board_slug]
    if created_from:
        tickets = [
            ticket for ticket in tickets
            if (parse_support_ticket_datetime(ticket.get("created_at")) or datetime.min.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))) >= created_from
        ]
    if created_before:
        tickets = [
            ticket for ticket in tickets
            if (parse_support_ticket_datetime(ticket.get("created_at")) or datetime.max.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))) < created_before
        ]
    if before_id:
        tickets = [ticket for ticket in tickets if int(ticket.get("id") or 0) < int(before_id)]
    tickets.sort(key=lambda item: int(item.get("id") or 0), reverse=True)
    if limit:
        tickets = tickets[:max(1, int(limit))]
    if not include_related:
        tickets = [normalize_support_ticket({**ticket, "attachments": [], "updates": []}) for ticket in tickets]
    return tickets


def load_support_ticket(ticket_id, board_slug=None, *, include_related=True):
    try:
        numeric_id = int(str(ticket_id).replace("#", ""))
    except ValueError:
        return None

    if supabase_ticketing_enabled():
        try:
            params = {
                "select": "id,board_slug,created_at,created_at_display,creator,ticket_type,service_type,domain,priority,description,solution,status,assigned_to,details",
                "id": f"eq.{numeric_id}",
                "limit": "1",
            }
            if board_slug:
                params["board_slug"] = f"eq.{board_slug}"
            rows = _supabase_request("GET", "support_tickets", params=params).json()
            if not rows:
                return None
            if not include_related:
                ticket = _merge_supabase_ticket_rows(rows, [], [])[0]
                ticket["has_full_details"] = False
                return ticket
            attachments = _supabase_request(
                "GET",
                "ticket_attachments",
                params={
                    "select": "ticket_id,original_name,saved_name,folder,url",
                    "ticket_id": f"eq.{numeric_id}",
                    "order": "id.asc",
                },
            ).json()
            updates = _supabase_request(
                "GET",
                "ticket_updates",
                params={
                    "select": "ticket_id,changed_at,actor,field_name,old_value,new_value",
                    "ticket_id": f"eq.{numeric_id}",
                    "order": "id.asc",
                },
            ).json()
            return _merge_supabase_ticket_rows(rows, attachments, updates)[0]
        except Exception as exc:
            print(f"Supabase single ticket load warning for {numeric_id}: {exc}")

    return find_support_ticket(load_support_tickets(board_slug=board_slug), numeric_id)


def save_support_tickets(tickets):
    ensure_support_log_file()
    with open(support_log_path(), "w", encoding="utf-8") as f:
        for ticket in tickets:
            f.write(json.dumps(ticket, ensure_ascii=False) + "\n")


def next_support_ticket_id():
    if supabase_ticketing_enabled():
        try:
            response = _supabase_request(
                "GET",
                "support_tickets",
                params={"select": "id", "order": "id.desc", "limit": "1"},
            )
            rows = response.json()
            return int(rows[0]["id"]) + 1 if rows else 1
        except Exception:
            pass
    tickets = load_support_tickets()
    return max([int(ticket.get("id") or 0) for ticket in tickets] or [0]) + 1


def support_ticket_stats(tickets, current_support_user=""):
    board_waiting = {
        "pais": len([
            t for t in tickets
            if (t.get("board_slug") or "").strip().lower() == "pais"
            and status_is_coordination_pending(t.get("status"))
        ]),
        "hot-kiryot": len([
            t for t in tickets
            if (t.get("board_slug") or "").strip().lower() == "hot-kiryot"
            and status_is_coordination_pending(t.get("status"))
        ]),
    }
    normalized_current_user = canonical_support_user_name(current_support_user)
    my_tickets = [
        ticket for ticket in tickets
        if normalized_current_user and ticket_owner_name(ticket) == normalized_current_user
    ]
    my_open_tickets = [ticket for ticket in my_tickets if support_ticket_is_open(ticket)]
    return {
        "all": len(tickets),
        "waiting": len([t for t in tickets if support_ticket_is_open(t)]),
        "done": len([t for t in tickets if support_ticket_is_done(t)]),
        "coordination": len([t for t in tickets if status_is_coordination_pending(t.get("status"))]),
        "unassigned": len([t for t in tickets if not t.get("assigned_to")]),
        "my": len(my_tickets),
        "my_open": len(my_open_tickets),
        "my_open_ticket_ids": [
            int(ticket.get("id") or 0)
            for ticket in my_open_tickets
            if int(ticket.get("id") or 0) > 0
        ],
        "board_waiting": board_waiting,
    }


def parse_ticket_created_at(ticket):
    return parse_support_ticket_datetime(ticket.get("created_at"))


def parse_support_ticket_datetime(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))
    return parsed


def format_support_ticket_datetime(value):
    parsed = value if isinstance(value, datetime) else parse_support_ticket_datetime(value)
    if not parsed:
        return ""
    return parsed.astimezone(ZoneInfo("Asia/Jerusalem")).strftime("%d/%m/%Y %H:%M")


def latest_ticket_update_at(ticket):
    latest = parse_support_ticket_datetime(ticket.get("last_edited_at"))
    for update in ticket.get("updates") or []:
        parsed = parse_support_ticket_datetime(update.get("at"))
        if parsed and (latest is None or parsed > latest):
            latest = parsed
    return latest


def parse_date_filter(value, *, end_of_day=False):
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d")
    except ValueError:
        return None
    zone = ZoneInfo("Asia/Jerusalem")
    if end_of_day:
        return parsed.replace(hour=23, minute=59, second=59, tzinfo=zone)
    return parsed.replace(tzinfo=zone)


def filter_tickets_by_created_range(tickets, date_from=None, date_to=None):
    if not date_from and not date_to:
        return list(tickets)
    filtered = []
    for ticket in tickets:
        created_at = parse_ticket_created_at(ticket)
        if not created_at:
            continue
        if date_from and created_at < date_from:
            continue
        if date_to and created_at > date_to:
            continue
        filtered.append(ticket)
    return filtered


def parse_visit_hour(value):
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%H:%M")
    except ValueError:
        return None


def visit_slot_is_valid(visit_hour_from, visit_hour_to):
    start = parse_visit_hour(visit_hour_from)
    end = parse_visit_hour(visit_hour_to)
    if not start or not end:
        return False
    if start.minute != 0 or end.minute != 0:
        return False
    if start.hour < VISIT_SLOT_START_HOUR or end.hour > VISIT_SLOT_END_HOUR:
        return False
    return (end - start) == timedelta(hours=2)


def coordination_slot_conflicts(ticket_id, coordinated_worker, visit_date, visit_hour_from, visit_hour_to):
    if not coordinated_worker or not visit_date or not visit_hour_from or not visit_hour_to:
        return None
    for ticket in load_support_tickets():
        if not board_supports_coordination(ticket.get("board_slug")):
            continue
        if int(ticket.get("id") or 0) == int(ticket_id or 0):
            continue
        details = ticket.get("details") or {}
        if (details.get("coordinated_worker") or "").strip() != coordinated_worker:
            continue
        if (details.get("visit_date") or "").strip() != visit_date:
            continue
        existing_start = parse_visit_hour(details.get("visit_hour_from"))
        existing_end = parse_visit_hour(details.get("visit_hour_to"))
        requested_start = parse_visit_hour(visit_hour_from)
        requested_end = parse_visit_hour(visit_hour_to)
        if not all((existing_start, existing_end, requested_start, requested_end)):
            continue
        if requested_start >= existing_end or existing_start >= requested_end:
            continue
        return ticket
    return None


def pais_report_range(period, date_from_raw=None, date_to_raw=None):
    custom_from = parse_date_filter(date_from_raw, end_of_day=False)
    custom_to = parse_date_filter(date_to_raw, end_of_day=True)
    if custom_from and not custom_to:
        custom_to = israel_now().replace(hour=23, minute=59, second=59, microsecond=0)
    if custom_from or custom_to:
        return custom_from, custom_to

    if period == "all":
        return None, None

    now = israel_now()
    if period == "weekly":
        start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "monthly":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now.replace(hour=23, minute=59, second=59, microsecond=0)
    return start, end


def build_ticket_board_report(tickets, status_filter="", period="daily", date_from_raw="", date_to_raw="", worker_filter=""):
    worker_filter = canonical_support_user_name(worker_filter)
    report_from, report_to = pais_report_range(period, date_from_raw, date_to_raw)
    period_filtered = filter_tickets_by_created_range(tickets, report_from, report_to)
    filtered = list(period_filtered)
    if status_filter:
        filtered = [ticket for ticket in filtered if ticket_matches_status_filter(ticket, status_filter)]
    if worker_filter:
        filtered = [ticket for ticket in filtered if ticket_owner_name(ticket) == worker_filter]

    leaderboard_users = technician_support_user_choices(tickets)
    leaderboard = []
    for user in leaderboard_users:
        user_tickets = [ticket for ticket in filtered if ticket_owner_name(ticket) == user]
        done_count = len([ticket for ticket in user_tickets if support_ticket_is_done(ticket)])
        waiting_count = len([ticket for ticket in user_tickets if support_ticket_is_open(ticket)])
        coordination_count = len([ticket for ticket in user_tickets if status_is_coordination_pending(ticket.get("status"))])
        total_count = len(user_tickets)
        completion_rate = round((done_count / total_count) * 100, 1) if total_count else 0
        leaderboard.append({
            "user": user,
            "total": total_count,
            "done": done_count,
            "waiting": waiting_count,
            "coordination": coordination_count,
            "completion_rate": completion_rate,
            "active": user == worker_filter,
        })
    leaderboard.sort(key=lambda item: (-item["done"], -item["total"], item["user"]))

    return {
        "period": period,
        "date_from": report_from.strftime("%Y-%m-%d") if report_from else "",
        "date_to": report_to.strftime("%Y-%m-%d") if report_to else "",
        "status": status_filter,
        "worker": worker_filter,
        "tickets": filtered,
        "period_done_total": len([ticket for ticket in period_filtered if support_ticket_is_done(ticket)]),
        "summary": {
            "total": len(filtered),
            "done": len([ticket for ticket in filtered if support_ticket_is_done(ticket)]),
            "waiting": len([ticket for ticket in filtered if support_ticket_is_open(ticket)]),
            "coordination": len([ticket for ticket in filtered if status_is_coordination_pending(ticket.get("status"))]),
            "failed": len([ticket for ticket in filtered if ticket.get("status") == "נכשל"]),
            "coordinated": len([ticket for ticket in filtered if ticket_was_coordinated(ticket)]),
        },
        "leaderboard": leaderboard,
    }


TICKET_MONTHLY_REPORT_BOARD_SLUGS = ("support", "pais", "hot-kiryot")
TICKET_MONTHLY_REPORT_MONTHS_BACK = 6


def month_input_value(date_value):
    return date_value.strftime("%Y-%m")


def month_display_value(date_value):
    return date_value.strftime("%m/%Y")


def month_start(date_value):
    return date_value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(date_value):
    if date_value.month == 12:
        return date_value.replace(year=date_value.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return date_value.replace(month=date_value.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)


def add_months(date_value, delta_months):
    year = date_value.year + ((date_value.month - 1 + delta_months) // 12)
    month = ((date_value.month - 1 + delta_months) % 12) + 1
    return date_value.replace(year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0)


def parse_ticket_report_month(month_value):
    raw = str(month_value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.strptime(raw, "%Y-%m")
    except ValueError:
        return None
    return parsed.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))


def resolve_ticket_report_month(month_value=""):
    parsed = parse_ticket_report_month(month_value)
    if parsed:
        return month_start(parsed)
    return month_start(israel_now())


def ticket_month_range(month_value=""):
    selected_month = resolve_ticket_report_month(month_value)
    start = month_start(selected_month)
    end = next_month_start(start) - timedelta(seconds=1)
    return selected_month, start, end


def ticket_report_reference(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "hot-kiryot":
        return (details.get("call_number") or "").strip() or (ticket.get("ticket_id") or "")
    if board_slug == "pais":
        return (details.get("terminal_number") or "").strip() or (ticket.get("ticket_id") or "")
    return ticket.get("ticket_id") or ""


def ticket_report_business_name(ticket):
    details = ticket.get("details") or {}
    return (
        (details.get("customer_name") or "").strip()
        or (details.get("business_name") or "").strip()
    )


def ticket_report_secondary_value(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "support":
        return (details.get("service_address") or "").strip()
    return (details.get("address") or "").strip()


def ticket_report_row(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    created_at = parse_ticket_created_at(ticket)
    visit_date = (details.get("visit_date") or "").strip()
    visit_hours = " - ".join(
        [value for value in [(details.get("visit_hour_from") or "").strip(), (details.get("visit_hour_to") or "").strip()] if value]
    )
    return {
        "id": int(ticket.get("id") or 0),
        "ticket_id": ticket.get("ticket_id") or "",
        "board_slug": board_slug,
        "board_name": get_ticket_board(board_slug).get("name") or board_slug,
        "reference_number": ticket_report_reference(ticket),
        "business_name": ticket_report_business_name(ticket),
        "secondary_value": ticket_report_secondary_value(ticket),
        "status": normalize_ticket_status(board_slug, ticket.get("status")),
        "assigned_to": (ticket.get("assigned_to") or "").strip(),
        "coordinated_worker": (details.get("coordinated_worker") or "").strip(),
        "was_coordinated": ticket_was_coordinated(ticket),
        "visit_date": visit_date,
        "visit_hours": visit_hours,
        "created_at": created_at.isoformat() if created_at else "",
        "created_at_display": ticket.get("created_at_display") or "",
    }


def summarize_ticket_report_tickets(tickets):
    total = len(tickets)
    coordinated = len([
        ticket
        for ticket in tickets
        if ticket_was_coordinated(ticket)
    ])
    done = len([ticket for ticket in tickets if support_ticket_is_done(ticket)])
    open_count = len([ticket for ticket in tickets if support_ticket_is_open(ticket)])
    coordination_rate = round((coordinated / total) * 100, 1) if total else 0.0
    return {
        "total": total,
        "coordinated": coordinated,
        "done": done,
        "open": open_count,
        "coordination_rate": coordination_rate,
    }


def build_ticket_monthly_report(month_value=""):
    selected_month, range_start, range_end = ticket_month_range(month_value)
    all_tickets = [
        ticket
        for ticket in load_support_tickets()
        if (ticket.get("board_slug") or "").strip().lower() in TICKET_MONTHLY_REPORT_BOARD_SLUGS
    ]
    month_tickets = filter_tickets_by_created_range(all_tickets, range_start, range_end)

    boards = []
    for board_slug in TICKET_MONTHLY_REPORT_BOARD_SLUGS:
        board_tickets = [ticket for ticket in month_tickets if (ticket.get("board_slug") or "").strip().lower() == board_slug]
        board_summary = summarize_ticket_report_tickets(board_tickets)
        boards.append({
            "slug": board_slug,
            "name": get_ticket_board(board_slug).get("name") or board_slug,
            **board_summary,
        })

    coordinated_rows = [
        ticket_report_row(ticket)
        for ticket in month_tickets
        if ticket_was_coordinated(ticket)
    ]
    coordinated_rows.sort(
        key=lambda item: (
            item.get("visit_date") or "",
            item.get("created_at") or "",
            item.get("reference_number") or "",
        ),
        reverse=True,
    )

    trend_months = []
    trend_end = month_start(israel_now())
    if selected_month > trend_end:
        trend_end = selected_month
    trend_start = add_months(trend_end, -(TICKET_MONTHLY_REPORT_MONTHS_BACK - 1))
    for offset in range(TICKET_MONTHLY_REPORT_MONTHS_BACK):
        trend_month = add_months(trend_start, offset)
        bucket_start = month_start(trend_month)
        bucket_end = next_month_start(bucket_start) - timedelta(seconds=1)
        bucket_tickets = filter_tickets_by_created_range(all_tickets, bucket_start, bucket_end)
        bucket_summary = summarize_ticket_report_tickets(bucket_tickets)
        bucket_boards = {}
        for board_slug in TICKET_MONTHLY_REPORT_BOARD_SLUGS:
            board_bucket_tickets = [
                ticket
                for ticket in bucket_tickets
                if (ticket.get("board_slug") or "").strip().lower() == board_slug
            ]
            bucket_boards[board_slug] = summarize_ticket_report_tickets(board_bucket_tickets)
        trend_months.append({
            "month": month_input_value(trend_month),
            "month_display": month_display_value(trend_month),
            "boards": bucket_boards,
            **bucket_summary,
        })

    busiest_month = max(trend_months, key=lambda item: item["total"], default=None)
    best_coordination_month = max(trend_months, key=lambda item: item["coordination_rate"], default=None)
    all_ticket_rows = [ticket_report_row(ticket) for ticket in month_tickets]
    all_ticket_rows.sort(
        key=lambda item: (
            item.get("visit_date") or "",
            item.get("created_at") or "",
            item.get("reference_number") or "",
        ),
        reverse=True,
    )

    return normalize_legacy_hebrew_data({
        "month": month_input_value(selected_month),
        "month_display": month_display_value(selected_month),
        "date_from": range_start.strftime("%Y-%m-%d"),
        "date_to": range_end.strftime("%Y-%m-%d"),
        "summary": summarize_ticket_report_tickets(month_tickets),
        "boards": boards,
        "trend_months": trend_months,
        "highlights": {
            "busiest_month": busiest_month or {"month_display": "-", "total": 0},
            "best_coordination_month": best_coordination_month or {"month_display": "-", "coordination_rate": 0},
        },
        "all_tickets": all_ticket_rows,
        "coordinated_tickets": coordinated_rows,
    })


def save_support_attachment(file_storage, ticket_number, allowed_extensions=None):
    if not file_storage or not file_storage.filename:
        return None

    original = secure_filename(file_storage.filename)
    ext = os.path.splitext(original)[1].lower()
    allowed_extensions = allowed_extensions or SUPPORT_ATTACHMENT_EXTENSIONS
    if ext not in allowed_extensions:
        raise ValueError("Only image files (JPG, PNG, WEBP, GIF) and PDF files are supported")

    ticket_folder = f"TicketID{ticket_number:04d}"
    timestamp = israel_now().strftime("%Y%m%d%H%M%S%f")
    saved_name = secure_filename(f"{timestamp}_{original}")
    content_type = (file_storage.mimetype or mimetypes.guess_type(original)[0] or "application/octet-stream").strip()

    if supabase_storage_enabled():
        upload_supabase_storage_object(
            _supabase_storage_object_path(ticket_folder, saved_name),
            file_storage,
            content_type,
        )
    else:
        if running_on_vercel():
            raise RuntimeError(
                "Ticket image storage is not configured for Vercel. "
                "Set SUPABASE_STORAGE_BUCKET so attachments can be saved in Supabase Storage."
            )
        folder_path = os.path.join(SUPPORT_SCREEN_DIR, ticket_folder)
        os.makedirs(folder_path, exist_ok=True)
        saved_path = os.path.join(folder_path, saved_name)
        file_storage.save(saved_path)

    return {
        "original_name": file_storage.filename,
        "saved_name": saved_name,
        "folder": ticket_folder,
        "url": f"/support-ticket-attachment/{ticket_folder}/{saved_name}",
    }


def save_support_attachments(attachment_files, ticket_number):
    attachments = []
    for file_storage in attachment_files or []:
        if not file_storage or not file_storage.filename:
            continue
        saved_attachment = save_support_attachment(file_storage, ticket_number)
        if saved_attachment:
            attachments.append(saved_attachment)
    return attachments


def save_generated_support_attachment(content, filename, ticket_number, content_type="application/octet-stream"):
    if not filename:
        raise ValueError("Attachment filename is required")
    generated_file = FileStorage(
        stream=io.BytesIO(content if isinstance(content, (bytes, bytearray)) else bytes(content or b"")),
        filename=filename,
        content_type=content_type,
    )
    return save_support_attachment(generated_file, ticket_number, allowed_extensions=SUPPORT_ATTACHMENT_EXTENSIONS | {".pdf"})


def parse_signature_data_url(signature_data_url, label="חתימה"):
    raw_value = str(signature_data_url or "").strip()
    match = re.fullmatch(r"data:image/(?P<subtype>png|jpeg|jpg);base64,(?P<data>[A-Za-z0-9+/=\s]+)", raw_value, re.IGNORECASE)
    if not match:
        raise ValueError(f"{label} אינה תקינה")
    subtype = match.group("subtype").lower().replace("jpg", "jpeg")
    try:
        image_bytes = base64.b64decode(match.group("data"), validate=True)
    except Exception as exc:
        raise ValueError(f"{label} אינה תקינה") from exc
    if not image_bytes:
        raise ValueError(f"{label} אינה תקינה")
    return image_bytes, subtype


def calculate_work_duration(start_time, end_time):
    start_value = str(start_time or "").strip()
    end_value = str(end_time or "").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", start_value) or not re.fullmatch(r"\d{2}:\d{2}", end_value):
        raise ValueError("יש לבחור שעת התחלה ושעת סיום תקינות")
    start_minutes = int(start_value[:2]) * 60 + int(start_value[3:5])
    end_minutes = int(end_value[:2]) * 60 + int(end_value[3:5])
    if end_minutes <= start_minutes:
        raise ValueError("שעת הסיום חייבת להיות אחרי שעת ההתחלה")
    total_minutes = end_minutes - start_minutes
    hours = total_minutes // 60
    minutes = total_minutes % 60
    return {
        "minutes": total_minutes,
        "label": f"{hours}:{minutes:02d}",
        "decimal_hours": round(total_minutes / 60, 2),
    }


def hot_field_report_attachment_label(ticket, report):
    ticket_label = (ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}").replace("#", "")
    customer_name = secure_filename((ticket.get("details") or {}).get("customer_name") or "customer") or "customer"
    report_stamp = secure_filename(str(report.get("submitted_at_display") or "").replace("/", "-").replace(":", "-").replace(" ", "_")) or israel_now().strftime("%Y%m%d_%H%M")
    return f"hot-field-report-{ticket_label}-{customer_name}-{report_stamp}.pdf"


def normalize_hot_field_report_line_items(items):
    normalized_items = []
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except json.JSONDecodeError:
            items = []
    if not isinstance(items, list):
        items = []
    for row in items:
        if not isinstance(row, dict):
            continue
        item_name = str(row.get("item_name") or "").strip()
        quantity = str(row.get("quantity") or "").strip()
        notes = str(row.get("notes") or "").strip()
        if not any([item_name, quantity, notes]):
            continue
        if quantity:
            if not quantity.isdigit():
                raise ValueError("כמות חייבת להיות מספר בין 1 ל-100")
            quantity_value = int(quantity)
            if quantity_value < 1 or quantity_value > 100:
                raise ValueError("כמות חייבת להיות מספר בין 1 ל-100")
            quantity = str(quantity_value)
        normalized_items.append({
            "item_name": item_name,
            "quantity": quantity,
            "notes": notes,
        })
    return normalized_items


def hot_field_report_photo_rows(photo_attachments):
    rows = []
    for index, attachment in enumerate(photo_attachments or [], start=1):
        label = str(
            attachment.get("original_name")
            or attachment.get("saved_name")
            or f"Photo {index}"
        ).strip() or f"Photo {index}"
        rows.append((f"צילום {index}", label))
    return rows


def build_hot_field_report_pdf(ticket, report, technician_signature_bytes, customer_signature_bytes=None):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    latin_regular_font = get_pdf_font_name("regular", "latin")
    latin_bold_font = get_pdf_font_name("bold", "latin")
    hebrew_regular_font = get_pdf_font_name("regular", "hebrew")
    hebrew_bold_font = get_pdf_font_name("bold", "hebrew")
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "HotFieldReportTitle",
        parent=styles["Normal"],
        fontName=hebrew_bold_font,
        fontSize=18,
        leading=22,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#1f2f46"),
        spaceAfter=10,
    )
    text_style = ParagraphStyle(
        "HotFieldReportText",
        parent=styles["Normal"],
        fontName=hebrew_regular_font,
        fontSize=11,
        leading=16,
        alignment=TA_RIGHT,
        textColor=colors.black,
    )
    label_style = ParagraphStyle(
        "HotFieldReportLabel",
        parent=styles["Normal"],
        fontName=hebrew_bold_font,
        fontSize=10,
        leading=14,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#385475"),
    )
    latin_style = ParagraphStyle(
        "HotFieldReportLatin",
        parent=styles["Normal"],
        fontName=latin_bold_font or latin_regular_font,
        fontSize=11,
        leading=16,
        alignment=TA_LEFT,
        textColor=colors.black,
    )
    section_title_style = ParagraphStyle(
        "HotFieldReportSectionTitle",
        parent=styles["Normal"],
        fontName=hebrew_bold_font,
        fontSize=12,
        leading=16,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#233f65"),
        spaceAfter=4,
    )
    intro_style = ParagraphStyle(
        "HotFieldReportIntro",
        parent=styles["Normal"],
        fontName=hebrew_regular_font,
        fontSize=10.5,
        leading=15,
        alignment=TA_RIGHT,
        textColor=colors.black,
    )
    center_cell_style = ParagraphStyle(
        "HotFieldReportCenterCell",
        parent=text_style,
        alignment=TA_CENTER,
    )

    details = ticket.get("details") or {}
    meta_rows = [
        [
            pdf_paragraph("שם הלקוח בנימבוס", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("nimbus_customer_name") or details.get("customer_name") or details.get("call_number") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("מספר קריאה", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(details.get("call_number") or ticket.get("ticket_id") or "-", latin_style, rtl=False, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("שם פרטי", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("contact_first_name") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("שם משפחה", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("contact_last_name") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("תפקיד", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("role") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("כתובת ההתקנה", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("installation_address") or details.get("address") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("טלפון", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("phone") or "-", latin_style, rtl=False, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
        [
            pdf_paragraph("הערות", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("customer_notes") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
    ]

    story = []
    if os.path.exists(NIMBUS_LOGO_PATH):
        story.append(Image(NIMBUS_LOGO_PATH, width=32 * mm, height=18 * mm, hAlign="LEFT"))
    story.extend([
        pdf_paragraph("Nimbus Telecom", label_style, rtl=False, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
        Spacer(1, 3),
        pdf_paragraph("טופס אישור קבלת ציוד והתקנה", title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
        Spacer(1, 5),
        pdf_paragraph("למילוי ע\"י נציג / הלקוח", section_title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
    ])

    meta_table = Table(meta_rows, colWidths=[40 * mm, 130 * mm], hAlign="RIGHT")
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#d8deea")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8deea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([
        meta_table,
        Spacer(1, 8),
    ])

    line_items = list(report.get("line_items") or [])
    if line_items:
        story.extend([
            pdf_paragraph(
                "הנני מאשר בזאת כי נמסר לידי הציוד המפורט להלן, ובוצעה התקנתו ע\"י טכנאי מטעם נימבוס:",
                intro_style,
                rtl=True,
                latin_font_name=latin_regular_font,
                hebrew_font_name=hebrew_regular_font,
            ),
            Spacer(1, 6),
        ])
        table_rows = [[
            pdf_paragraph("הערות", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph("כמות", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph("שם פריט", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
        ]]
        for row in line_items:
            table_rows.append([
                pdf_paragraph(row.get("notes") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
                pdf_paragraph(row.get("quantity") or "-", center_cell_style, rtl=False, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
                pdf_paragraph(row.get("item_name") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
            ])
        items_table = Table(table_rows, colWidths=[74 * mm, 24 * mm, 72 * mm], hAlign="RIGHT")
        items_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f7fd")),
            ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#bcc8d7")),
            ("INNERGRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#d8deea")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([
            items_table,
            Spacer(1, 8),
        ])

    story.extend([
        pdf_paragraph("הערות נוספות", section_title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
        pdf_paragraph(report.get("additional_notes") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        Spacer(1, 8),
        pdf_paragraph("צילום אזור עבודה", section_title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
    ])

    photo_rows = hot_field_report_photo_rows(report.get("area_photo_attachments") or [])
    if photo_rows:
        photo_table = Table([
            [
                pdf_paragraph(value, text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
                pdf_paragraph(label, label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            ]
            for label, value in photo_rows
        ], colWidths=[128 * mm, 42 * mm], hAlign="RIGHT")
        photo_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#d8deea")),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8deea")),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(photo_table)
    else:
        story.append(pdf_paragraph("-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font))

    customer_signature_cell = (
        Image(io.BytesIO(customer_signature_bytes), width=72 * mm, height=28 * mm, hAlign="CENTER")
        if customer_signature_bytes
        else pdf_paragraph("לא נדרשה חתימת לקוח", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font)
    )
    signature_table = Table([
        [
            pdf_paragraph("חתימת הלקוח", section_title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph("חתימת טכנאי", section_title_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
        ],
        [
            customer_signature_cell,
            Image(io.BytesIO(technician_signature_bytes), width=72 * mm, height=28 * mm, hAlign="CENTER"),
        ],
    ], colWidths=[85 * mm, 85 * mm], hAlign="RIGHT")
    signature_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#d8deea")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8deea")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([
        Spacer(1, 10),
        signature_table,
        Spacer(1, 8),
    ])

    technician_meta_table = Table([
        [
            pdf_paragraph("מועד התקנה", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("installation_date") or "-", latin_style, rtl=False, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
            pdf_paragraph("טכנאי מבצע", label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
            pdf_paragraph(report.get("technician_name") or report.get("submitted_by") or "-", text_style, rtl=True, latin_font_name=latin_regular_font, hebrew_font_name=hebrew_regular_font),
        ],
    ], colWidths=[26 * mm, 48 * mm, 30 * mm, 66 * mm], hAlign="RIGHT")
    technician_meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#d8deea")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8deea")),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(technician_meta_table)
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def send_hot_field_report_email(ticket, report, pdf_filename, pdf_content):
    details = ticket.get("details") or {}
    ticket_label = ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}"
    item_lines = []
    for row in report.get("line_items") or []:
        item_lines.append(
            " / ".join(part for part in [
                str(row.get("item_name") or "").strip() or "-",
                f"כמות: {str(row.get('quantity') or '').strip() or '-'}",
                f"הערות: {str(row.get('notes') or '').strip() or '-'}",
            ] if part)
        )
    body_lines = [
        f"קריאה: {ticket_label}",
        f"מספר קריאה: {(details.get('call_number') or '').strip() or '-'}",
        f"לקוח: {(details.get('customer_name') or '').strip() or '-'}",
        f"שם הלקוח בנימבוס: {(report.get('nimbus_customer_name') or '').strip() or '-'}",
        f"נציג / לקוח: {' '.join(part for part in [(report.get('contact_first_name') or '').strip(), (report.get('contact_last_name') or '').strip()] if part) or '-'}",
        f"תפקיד: {(report.get('role') or '').strip() or '-'}",
        f"כתובת: {(report.get('installation_address') or details.get('address') or '').strip() or '-'}",
        f"טלפון: {(report.get('phone') or '').strip() or '-'}",
        f"הערות: {(report.get('customer_notes') or '').strip() or '-'}",
        f"הערות נוספות: {(report.get('additional_notes') or '').strip() or '-'}",
        f"פריטים: {' | '.join(item_lines) if item_lines else '-'}",
        f"צילומי אזור עבודה: {len(report.get('area_photo_attachments') or [])}",
        f"טכנאי מבצע: {(report.get('technician_name') or report.get('submitted_by') or '').strip() or '-'}",
        f"מועד התקנה: {(report.get('installation_date') or '').strip() or '-'}",
        f"זמן חתימה: {(report.get('submitted_at_display') or '').strip() or '-'}",
    ]
    html_body = "<html><body dir='rtl'><h2>טופס אישור קבלת ציוד והתקנה</h2><ul>" + "".join(
        f"<li><strong>{xml_escape(line.split(':', 1)[0])}:</strong> {xml_escape(line.split(':', 1)[1].strip() if ':' in line else '')}</li>"
        for line in body_lines
    ) + "</ul></body></html>"
    send_plain_email(
        HOT_FIELD_REPORT_CUSTOMER_EMAIL,
        f"{ticket_label} - טופס אישור קבלת ציוד והתקנה",
        "\n".join(body_lines),
        html_body=html_body,
        attachments=[{
            "filename": pdf_filename,
            "content": pdf_content,
            "maintype": "application",
            "subtype": "pdf",
        }],
    )


def save_hot_field_report(ticket_id, actor, payload, area_photo_files=None):
    tickets = load_support_tickets()
    ticket = find_support_ticket(tickets, ticket_id)
    if not ticket:
        raise LookupError("Ticket not found")
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug not in FIELD_REPORT_SUPPORTED_BOARD_SLUGS:
        raise ValueError("טופס החתמה נתמך רק בקריאות הוט ופיס")

    details = dict(ticket.get("details") or {})
    previous_report = details.get("field_report") if isinstance(details.get("field_report"), dict) else {}
    contact_first_name = str(payload.get("contact_first_name") or previous_report.get("contact_first_name") or "").strip()
    contact_last_name = str(payload.get("contact_last_name") or previous_report.get("contact_last_name") or "").strip()
    nimbus_customer_name = str(payload.get("nimbus_customer_name") or previous_report.get("nimbus_customer_name") or details.get("customer_name") or details.get("call_number") or "").strip()
    role = str(payload.get("role") or previous_report.get("role") or "").strip()
    installation_address = str(payload.get("installation_address") or previous_report.get("installation_address") or details.get("address") or "").strip()
    phone = re.sub(r"[^\d+]", "", str(payload.get("phone") or previous_report.get("phone") or "").strip())
    customer_notes = str(payload.get("customer_notes") or previous_report.get("customer_notes") or "").strip()
    additional_notes = str(payload.get("additional_notes") or previous_report.get("additional_notes") or "").strip()
    installation_date = str(payload.get("installation_date") or previous_report.get("installation_date") or israel_now().strftime("%d/%m/%Y")).strip()
    technician_name = str(payload.get("technician_name") or previous_report.get("technician_name") or actor).strip()
    technician_signature_data_url = str(payload.get("technician_signature_data_url") or previous_report.get("technician_signature_data_url") or "").strip()
    customer_signature_data_url = str(payload.get("customer_signature_data_url") or previous_report.get("customer_signature_data_url") or "").strip()
    line_items = normalize_hot_field_report_line_items(payload.get("line_items") or previous_report.get("line_items") or [])

    if not nimbus_customer_name:
        raise ValueError("יש למלא שם הלקוח בנימבוס")
    if not contact_first_name:
        raise ValueError("יש למלא שם פרטי")
    if not installation_address:
        raise ValueError("יש למלא כתובת התקנה")
    if not phone:
        raise ValueError("יש למלא טלפון")
    if not technician_name:
        raise ValueError("יש למלא טכנאי מבצע")

    technician_signature_bytes, _ = parse_signature_data_url(technician_signature_data_url, "חתימת הטכנאי")
    customer_signature_bytes = None
    if customer_signature_data_url:
        customer_signature_bytes, _ = parse_signature_data_url(customer_signature_data_url, "חתימת הלקוח")
    now = israel_now()
    submitted_display = now.strftime("%d/%m/%Y %H:%M")
    merged_photo_attachments = list(previous_report.get("area_photo_attachments") or [])
    if area_photo_files:
        merged_photo_attachments.extend(save_support_attachments(area_photo_files, int(ticket.get("id") or 0)))
    report = {
        "nimbus_customer_name": nimbus_customer_name,
        "contact_first_name": contact_first_name,
        "contact_last_name": contact_last_name,
        "role": role,
        "installation_address": installation_address,
        "phone": phone,
        "customer_notes": customer_notes,
        "line_items": line_items,
        "additional_notes": additional_notes,
        "installation_date": installation_date,
        "technician_name": technician_name,
        "technician_signature_data_url": technician_signature_data_url,
        "customer_signature_data_url": customer_signature_data_url,
        "area_photo_attachments": merged_photo_attachments,
        "submitted_by": actor,
        "submitted_at": now.isoformat(timespec="seconds"),
        "submitted_at_display": submitted_display,
    }
    pdf_content = build_hot_field_report_pdf(ticket, report, technician_signature_bytes, customer_signature_bytes)
    pdf_filename = hot_field_report_attachment_label(ticket, report)
    saved_attachment = save_generated_support_attachment(pdf_content, pdf_filename, int(ticket.get("id") or 0), "application/pdf")
    report["pdf_attachment"] = saved_attachment

    details["field_report"] = report
    now_iso = now.isoformat(timespec="seconds")
    updates = [{
        "changed_at": now_iso,
        "actor": actor,
        "field_name": "details.field_report",
        "old_value": json.dumps(previous_report or {}, ensure_ascii=False),
        "new_value": json.dumps(report, ensure_ascii=False),
    }]
    saved_attachments = list(merged_photo_attachments[len(previous_report.get("area_photo_attachments") or []):]) + [saved_attachment]

    if supabase_ticketing_enabled():
        _supabase_request(
            "PATCH",
            "support_tickets",
            params={"id": f"eq.{ticket['id']}"},
            json_body={"details": details},
            prefer="return=minimal",
        )
        if saved_attachments:
            _supabase_request(
                "POST",
                "ticket_attachments",
                json_body=[{"ticket_id": ticket["id"], **attachment} for attachment in saved_attachments],
                prefer="return=minimal",
            )
        _supabase_request(
            "POST",
            "ticket_updates",
            json_body=[{"ticket_id": ticket["id"], **update} for update in updates],
            prefer="return=minimal",
        )
        normalized_ticket = normalize_support_ticket({
            **ticket,
            "details": details,
            "attachments": (ticket.get("attachments") or []) + saved_attachments,
            "updates": (ticket.get("updates") or []) + [{
                "at": update["changed_at"],
                "actor": update["actor"],
                "field": update["field_name"],
                "from": update["old_value"],
                "to": update["new_value"],
            } for update in updates],
        })
    else:
        persisted = load_support_tickets()
        local_ticket = find_support_ticket(persisted, ticket_id)
        if not local_ticket:
            raise LookupError("Ticket not found")
        local_ticket["details"] = details
        local_ticket["attachments"] = (local_ticket.get("attachments") or []) + saved_attachments
        local_ticket.setdefault("updates", []).extend([{
            "at": update["changed_at"],
            "actor": update["actor"],
            "field": update["field_name"],
            "from": update["old_value"],
            "to": update["new_value"],
        } for update in updates])
        save_support_tickets(persisted)
        normalized_ticket = normalize_support_ticket(local_ticket)

    normalized_ticket["field_report_sent"] = False
    normalized_ticket["field_report_error"] = ""
    if board_slug == "hot-kiryot":
        try:
            send_hot_field_report_email(normalized_ticket, report, pdf_filename, pdf_content)
            normalized_ticket["field_report_sent"] = True
        except Exception as exc:
            normalized_ticket["field_report_error"] = str(exc)
    return normalized_ticket


def smtp_email_enabled():
    return bool(configured_smtp_host() and (configured_smtp_from() or configured_smtp_username()))


def resend_email_enabled():
    return bool(configured_resend_api_key() and configured_resend_from())


def resend_delivery_requested():
    return bool(
        configured_resend_api_key()
        or configured_resend_from()
        or (os.environ.get("EMAIL_PROVIDER") or "").strip().lower() == "resend"
    )


def selected_email_provider():
    explicit_provider = (os.environ.get("EMAIL_PROVIDER") or "").strip().lower()
    if explicit_provider == "smtp":
        return "smtp"
    if explicit_provider == "resend":
        return "resend"
    if resend_delivery_requested():
        return "resend"
    if smtp_email_enabled():
        return "smtp"
    return "none"


def default_notification_from_address():
    if selected_email_provider() == "resend":
        return configured_resend_from()
    return (PAIS_NOTIFICATION_FROM or configured_smtp_from() or configured_smtp_username()).strip()


def user_friendly_email_error(message):
    normalized = str(message or "").strip()
    lowered = normalized.lower()
    if "you can only send testing emails to your own email address" in lowered:
        return "Resend test mode allows sending only to your own verified email address."
    if "domain is not verified" in lowered:
        return "The sender domain is not verified in Resend."
    if "resend is not configured" in lowered:
        return "Resend is not configured."
    if "connection unexpectedly closed" in lowered:
        return "The mail server closed the connection unexpectedly. Please try again."
    if "recipient" in lowered and "not verified" in lowered:
        return "The recipient is not allowed in the current email provider mode."
    if "testing emails" in lowered or "test mode" in lowered:
        return "The current email provider is in test mode. Use your verified inbox or switch local EMAIL_PROVIDER to smtp."
    if normalized:
        provider = selected_email_provider()
        if provider == "resend":
            return f"Failed to send the email invitation via Resend. {normalized}"
        if provider == "smtp":
            return f"Failed to send the email invitation via SMTP. {normalized}"
        return f"Failed to send the email invitation. {normalized}"
    return ""


def _resend_attachment_payload(attachment):
    if not isinstance(attachment, dict):
        return None
    filename = str(attachment.get("filename") or "attachment.txt")
    content = attachment.get("content")
    path = str(attachment.get("path") or "").strip()
    content_type = str(attachment.get("content_type") or attachment.get("contentType") or "").strip()

    payload = {"filename": filename}
    if path:
        payload["path"] = path
    else:
        if isinstance(content, str):
            encoded_content = content
        else:
            encoded_content = base64.b64encode(content or b"").decode("ascii")
        payload["content"] = encoded_content
    if content_type:
        payload["content_type"] = content_type
    return payload


def _resend_error_message(response):
    try:
        error_payload = response.json()
    except ValueError:
        error_payload = {}
    return (
        error_payload.get("message")
        or error_payload.get("error")
        or response.text.strip()
        or f"Resend API request failed with status {response.status_code}"
    )


def _resend_sender_not_authorized(message):
    normalized = str(message or "").strip().lower()
    return "not authorized to send emails from" in normalized or "verify a domain" in normalized


def send_plain_email_via_resend(to_address, subject, body, from_address=None, html_body=None, attachments=None):
    resend_api_key = configured_resend_api_key()
    resend_api_url = configured_resend_api_url()
    preferred_sender = str(from_address or "").strip()
    fallback_sender = str(configured_resend_from() or "").strip()
    sender = preferred_sender or fallback_sender
    if not (resend_api_key and sender):
        raise RuntimeError("Resend is not configured")

    payload = {
        "to": [to_address],
        "subject": subject,
        "text": body,
    }
    if html_body:
        payload["html"] = html_body

    prepared_attachments = [
        prepared for prepared in (_resend_attachment_payload(item) for item in (attachments or []))
        if prepared
    ]
    if prepared_attachments:
        payload["attachments"] = prepared_attachments

    def _send_with_sender(active_sender):
        response = requests.post(
            resend_api_url,
            headers={
                "Authorization": f"Bearer {resend_api_key}",
                "Content-Type": "application/json",
            },
            json={**payload, "from": active_sender},
            timeout=30,
        )
        if response.ok:
            return
        raise RuntimeError(_resend_error_message(response))

    try:
        _send_with_sender(sender)
        return
    except RuntimeError as exc:
        if (
            preferred_sender
            and fallback_sender
            and preferred_sender.strip().lower() != fallback_sender.strip().lower()
            and _resend_sender_not_authorized(str(exc))
        ):
            app.logger.warning(
                "Resend sender %s is not authorized for this API key. Falling back to %s.",
                preferred_sender,
                fallback_sender,
            )
            _send_with_sender(fallback_sender)
            return
        raise


def send_plain_email(to_address, subject, body, from_address=None, html_body=None, attachments=None):
    provider = selected_email_provider()
    if provider == "resend":
        send_plain_email_via_resend(
            to_address,
            subject,
            body,
            from_address=from_address,
            html_body=html_body,
            attachments=attachments,
        )
        return
    if provider != "smtp":
        raise RuntimeError("SMTP or Resend is not configured")

    smtp_host = configured_smtp_host()
    smtp_port = configured_smtp_port()
    smtp_username = configured_smtp_username()
    smtp_password = configured_smtp_password()
    smtp_from = configured_smtp_from()
    smtp_use_tls = configured_smtp_use_tls()
    smtp_use_ssl = configured_smtp_use_ssl()

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = (from_address or smtp_from or smtp_username).strip()
    message["To"] = to_address
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    for attachment in attachments or []:
        if not isinstance(attachment, dict):
            continue
        filename = str(attachment.get("filename") or "attachment.txt")
        content = attachment.get("content") or ""
        maintype = str(attachment.get("maintype") or "application")
        subtype = str(attachment.get("subtype") or "octet-stream")
        if isinstance(content, str):
            content = content.encode("utf-8")
        message.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)

    attempts = 2
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            if smtp_use_ssl:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as smtp:
                    if smtp_username and smtp_password:
                        smtp.login(smtp_username, smtp_password)
                    smtp.send_message(message)
                return

            with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as smtp:
                if smtp_use_tls:
                    smtp.starttls()
                if smtp_username and smtp_password:
                    smtp.login(smtp_username, smtp_password)
                smtp.send_message(message)
            return
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt >= attempts:
                break
            time.sleep(1)

    if last_error is not None:
        raise last_error


def coordination_ticket_has_complete_details(ticket):
    details = ticket.get("details") or {}
    return all([
        (details.get("coordinated_worker") or "").strip(),
        (details.get("visit_date") or "").strip(),
        (details.get("visit_hour_from") or "").strip(),
        (details.get("visit_hour_to") or "").strip(),
    ])


def coordination_ticket_has_any_details(ticket):
    details = ticket.get("details") or {}
    return any([
        (details.get("coordinated_worker") or "").strip(),
        (details.get("visit_date") or "").strip(),
        (details.get("visit_hour_from") or "").strip(),
        (details.get("visit_hour_to") or "").strip(),
    ])


def coordination_ticket_details_changed(previous_ticket, updated_ticket):
    previous_details = (previous_ticket or {}).get("details") or {}
    updated_details = (updated_ticket or {}).get("details") or {}
    fields = ("coordinated_worker", "visit_date", "visit_hour_from", "visit_hour_to")
    return any(
        (previous_details.get(field_name) or "").strip() != (updated_details.get(field_name) or "").strip()
        for field_name in fields
    )


def coordination_ticket_status_changed(previous_ticket, updated_ticket):
    previous_status = normalize_ticket_status(
        (previous_ticket or {}).get("board_slug"),
        (previous_ticket or {}).get("status"),
    )
    updated_status = normalize_ticket_status(
        (updated_ticket or {}).get("board_slug"),
        (updated_ticket or {}).get("status"),
    )
    return previous_status != updated_status


def actor_can_trigger_nastia_notification(actor):
    return (actor or "").strip() in COORDINATION_USERS


def request_targets_nastia_queue(changes):
    payload = changes or {}
    source_page_mode = (payload.get("source_page_mode") or payload.get("page_mode") or "").strip().lower()
    source_ticket_queue = (payload.get("source_ticket_queue") or payload.get("ticket_queue") or "").strip().lower()
    return source_page_mode == "nastia" or source_ticket_queue == "nastia"


def should_notify_nastia(previous_ticket, updated_ticket, enabled=False):
    if not enabled:
        return False
    if not board_supports_coordination((updated_ticket.get("board_slug") or "").strip().lower()):
        return False

    if not coordination_ticket_has_complete_details(updated_ticket):
        return False

    return (
        coordination_ticket_details_changed(previous_ticket, updated_ticket)
        or coordination_ticket_status_changed(previous_ticket, updated_ticket)
    )


def _pais_email_value(value):
    return (str(value or "").strip() or "-")


def _pais_email_multiline_html(value):
    return xml_escape(_pais_email_value(value)).replace("\n", "<br>")


def email_address_is_valid(value):
    return bool(EMAIL_ADDRESS_RE.fullmatch(str(value or "").strip()))


def coordination_ticket_calendar_contact(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "support":
        return (details.get("service_contact") or "").strip()
    if board_slug == "hot-kiryot":
        primary = (details.get("on_site_contact") or "").strip()
        secondary = (details.get("technical_contact") or "").strip()
        if primary and secondary and primary != secondary:
            return f"{primary} | {secondary}"
        return primary or secondary
    name = (details.get("contact_name") or "").strip()
    phone = (details.get("contact_phone") or "").strip()
    if name and phone:
        return f"{name} {phone}"
    return name or phone


def coordination_ticket_calendar_address(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    if board_slug == "support":
        return (details.get("service_address") or details.get("address") or "").strip()
    return (details.get("address") or "").strip()


def coordination_ticket_email_context(ticket):
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    board = get_ticket_board(board_slug)
    board_name = (ticket.get("service_type") or board["name"]).strip() or board["name"]
    ticket_label = ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}"
    details = ticket.get("details") or {}
    calendar_contact = coordination_ticket_calendar_contact(ticket)
    calendar_address = coordination_ticket_calendar_address(ticket)

    top_rows = [
        ("מספר קריאה", ticket_label),
        ("לוח", board_name),
        ("נוצר בתאריך", ticket.get("created_at_display")),
        ("יוצר", ticket.get("creator")),
        ("סטטוס", ticket.get("status")),
        ("משויך ל", ticket.get("assigned_to")),
    ]

    if board_slug == "support":
        detail_rows = [
            ("סוג כרטיס", ticket.get("ticket_type")),
            ("סוג שירות", ticket.get("service_type")),
            ("דומיין", ticket.get("domain")),
            ("עדיפות", ticket.get("priority")),
            ("תיאור", ticket.get("description")),
            ("פתרון", ticket.get("solution")),
            ("סוג לקוח", details.get("customer_type")),
            ("סוג טיפול", details.get("service_mode")),
            ("שם העסק", details.get("business_name")),
            ("איש קשר", details.get("service_contact")),
            ("כתובת", details.get("service_address")),
            ("טכנאי מתואם", details.get("coordinated_worker")),
            ("תאריך ביקור", details.get("visit_date")),
            ("שעת ביקור מ", details.get("visit_hour_from")),
            ("שעת ביקור עד", details.get("visit_hour_to")),
            ("סיכום לאחר ביקור", details.get("visit_summary")),
            ("הערות כשל", details.get("failure_notes")),
        ]
        calendar_description_lines = [
            f"מספר קריאה: {ticket_label}",
            f"סטטוס: {(ticket.get('status') or '').strip() or '-'}",
            f"סוג לקוח: {(details.get('customer_type') or '').strip() or '-'}",
            f"שם העסק: {(details.get('business_name') or '').strip() or '-'}",
            f"תיאור: {(ticket.get('description') or '').strip() or '-'}",
            f"כתובת: {calendar_address or '-'}",
            f"איש קשר: {calendar_contact or '-'}",
            f"טכנאי מתואם: {(details.get('coordinated_worker') or '').strip() or '-'}",
            f"סיכום לאחר ביקור: {(details.get('visit_summary') or '').strip() or '-'}",
        ]
        calendar_summary = f"קריאת שירות נימבוס {ticket_label}"
        location = calendar_address or "נימבוס"
        subject = f"קריאת שירות נימבוס מס' קריאה : {ticket_label}"
    elif board_slug == "hot-kiryot":
        detail_rows = [
            ("שעה ותאריך פתיחת תקלה", details.get("opened_at")),
            ("מספר קריאה שהוקצה", details.get("call_number")),
            ("תומך במוקד שפתח פניה / טיפל בלקוח", details.get("opened_by")),
            ("ח.פ. / מס לקוח", details.get("customer_id")),
            ("שם לקוח", details.get("customer_name")),
            ("קוד קו / ID-LINK", details.get("line_code")),
            ("כתובת", details.get("address")),
            ("איש קשר במקום", details.get("on_site_contact")),
            ("איש קשר טכני מטעם הלקוח", details.get("technical_contact")),
            ("שעות פעילות / זמינות לקוח", details.get("availability_hours")),
            ("בדיקות שבוצעו מרחוק", details.get("remote_checks")),
            ("מהות התקלה", details.get("issue_summary")),
            ("פעולות / בדיקות שטכנאי צריך לבצע", details.get("technician_actions")),
            ("סוג ציוד קיים אצל הלקוח", details.get("equipment_type")),
            ("הסכם שירות ואיזה ציוד באחריות הוט", details.get("service_agreement")),
            ("פרטים טכניים נוספים", details.get("technical_notes")),
            ("טכנאי מתואם", details.get("coordinated_worker")),
            ("תאריך ביקור", details.get("visit_date")),
            ("שעת ביקור מ", details.get("visit_hour_from")),
            ("שעת ביקור עד", details.get("visit_hour_to")),
            ("סיכום לאחר ביקור", details.get("visit_summary")),
            ("הערות כשל", details.get("failure_notes")),
        ]
        calendar_description_lines = [
            f"מספר קריאה: {ticket_label}",
            f"סטטוס: {(ticket.get('status') or '').strip() or '-'}",
            f"לקוח: {(details.get('customer_name') or '').strip() or '-'}",
            f"מהות התקלה: {(details.get('issue_summary') or '').strip() or '-'}",
            f"כתובת: {calendar_address or '-'}",
            f"איש קשר: {calendar_contact or '-'}",
            f"טכנאי מתואם: {(details.get('coordinated_worker') or '').strip() or '-'}",
            f"סיכום לאחר ביקור: {(details.get('visit_summary') or '').strip() or '-'}",
        ]
        calendar_summary = f"קריאת שירות הוט קריאות {ticket_label}"
        location = calendar_address or "הוט קריאות"
        subject = f"קריאת שירות הוט קריאות מס' קריאה : {ticket_label}"
    else:
        terminal_number = (details.get("terminal_number") or "").strip()
        detail_rows = [
            ("מספר מסוף", details.get("terminal_number")),
            ("כתובת", details.get("address")),
            ("כתובת IP סטטית", details.get("static_ip")),
            ("אלטורה", details.get("altura")),
            ("Loop Back", details.get("look_back")),
            ("איש קשר", details.get("contact_name")),
            ("טלפון איש קשר", details.get("contact_phone")),
            ("פניית לקוח", details.get("customer_request")),
            ("פעולות", details.get("actions_taken")),
            ("טכנאי מתואם", details.get("coordinated_worker")),
            ("תאריך ביקור", details.get("visit_date")),
            ("שעת ביקור מ", details.get("visit_hour_from")),
            ("שעת ביקור עד", details.get("visit_hour_to")),
            ("סיכום לאחר ביקור", details.get("visit_summary")),
            ("הערות כשל", details.get("failure_notes")),
        ]
        calendar_description_lines = [
            f"מספר קריאה: {ticket_label}",
            f"סטטוס: {(ticket.get('status') or '').strip() or '-'}",
            f"מספר מסוף: {terminal_number or '-'}",
            f"פניית לקוח: {(details.get('customer_request') or '').strip() or '-'}",
            f"פעולות: {(details.get('actions_taken') or '').strip() or '-'}",
            f"כתובת: {calendar_address or '-'}",
            f"איש קשר: {calendar_contact or '-'}",
            f"טכנאי מתואם: {(details.get('coordinated_worker') or '').strip() or '-'}",
            f"סיכום לאחר ביקור: {(details.get('visit_summary') or '').strip() or '-'}",
        ]
        calendar_summary = f"קריאת שירות מפעל הפיס {ticket_label}"
        location = calendar_address or "מפעל הפיס"
        subject = f"קריאת שירות מפעל הפיס מס' קריאה : {ticket_label}"

    return {
        "board_name": board_name,
        "ticket_label": ticket_label,
        "top_rows": top_rows,
        "detail_rows": detail_rows,
        "calendar_description_lines": calendar_description_lines,
        "calendar_summary": calendar_summary,
        "location": location,
        "subject": subject,
        "body_lines": [f"{label}: {_pais_email_value(value)}" for label, value in top_rows]
        + [""]
        + [f"{label}: {_pais_email_value(value)}" for label, value in detail_rows],
    }


def build_pais_google_calendar_link(ticket):
    details = ticket.get("details") or {}
    visit_date = (details.get("visit_date") or "").strip()
    visit_hour_from = (details.get("visit_hour_from") or "").strip()
    visit_hour_to = (details.get("visit_hour_to") or "").strip()
    if not (visit_date and visit_hour_from and visit_hour_to):
        return None

    try:
        tz = ZoneInfo("Asia/Jerusalem")
        start_at = datetime.strptime(f"{visit_date} {visit_hour_from}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        end_at = datetime.strptime(f"{visit_date} {visit_hour_to}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    except ValueError:
        return None

    email_context = coordination_ticket_email_context(ticket)
    coordinated_worker = (details.get("coordinated_worker") or "").strip()
    guest_email = PAIS_CALENDAR_GUEST_EMAILS.get(coordinated_worker, "")
    start_utc = start_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    end_utc = end_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    params = {
        "action": "TEMPLATE",
        "text": email_context["calendar_summary"],
        "dates": f"{start_utc}/{end_utc}",
        "details": "\n".join(email_context["calendar_description_lines"]),
        "location": email_context["location"],
        "ctz": "Asia/Jerusalem",
    }
    if guest_email:
        params["add"] = guest_email
    query = "&".join(f"{key}={quote(str(value), safe='')}" for key, value in params.items())
    return f"https://calendar.google.com/calendar/render?{query}"


def build_pais_email_html(ticket, calendar_link=None, app_link=None):
    email_context = coordination_ticket_email_context(ticket)

    def render_rows(rows):
        return "".join(
            f"""
            <tr>
              <td style="padding:10px 12px;border-bottom:1px solid #e7dfd2;color:#6a6258;font-weight:700;width:34%;">{xml_escape(label)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e7dfd2;color:#1f2f46;">{_pais_email_multiline_html(value)}</td>
            </tr>
            """
            for label, value in rows
        )

    calendar_button = ""
    if calendar_link:
        calendar_button = f"""
        <div style="margin:20px 0 0;text-align:center;">
          <a href="{xml_escape(calendar_link)}" style="display:inline-block;background:#28a86f;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:700;">
            הוסף ליומן Google
          </a>
        </div>
        """

    app_button = ""
    if app_link:
        app_button = f"""
        <div style="margin:16px 0 0;text-align:center;">
          <a href="{xml_escape(app_link)}" style="display:inline-block;background:#1f4f8f;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:700;">
            מעבר לאפליקציה
          </a>
        </div>
        <div style="margin:12px 0 0;text-align:center;font-size:13px;color:#6a6258;">
          <a href="{xml_escape(app_link)}" style="color:#1f4f8f;text-decoration:none;">{xml_escape(app_link)}</a>
        </div>
        """

    return f"""\
<!DOCTYPE html>
<html lang="he" dir="rtl">
  <body style="margin:0;padding:24px;background:#f5f1ea;font-family:Arial,'Noto Sans Hebrew',sans-serif;color:#1f2f46;">
    <div style="max-width:760px;margin:0 auto;background:#fbfaf7;border:1px solid #ded5c9;border-radius:14px;overflow:hidden;">
      <div style="padding:20px 24px;background:linear-gradient(135deg,#f9f3e8 0%,#eef4ff 100%);border-bottom:1px solid #ded5c9;">
        <div style="font-size:13px;color:#7b7267;font-weight:700;">{xml_escape(email_context['board_name'])}</div>
        <div style="font-size:28px;font-weight:800;margin-top:6px;">{xml_escape(email_context['ticket_label'])}</div>
      </div>
      <div style="padding:24px;">
        <table role="presentation" style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e7dfd2;border-radius:10px;overflow:hidden;">
          {render_rows(email_context["top_rows"])}
        </table>
        <div style="height:16px;"></div>
        <table role="presentation" style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e7dfd2;border-radius:10px;overflow:hidden;">
          {render_rows(email_context["detail_rows"])}
        </table>
        {calendar_button}
        {app_button}
      </div>
    </div>
  </body>
</html>
"""


def should_send_nastia_waiting_alert(previous_ticket, updated_ticket, actor):
    board_slug = (updated_ticket.get("board_slug") or "").strip().lower()
    if not board_supports_coordination(board_slug):
        return False
    if (actor or "").strip() in COORDINATION_USERS:
        return False
    if normalize_ticket_status(board_slug, updated_ticket.get("status")) != COORDINATION_PENDING_STATUS:
        return False
    previous_status = normalize_ticket_status(
        (previous_ticket or {}).get("board_slug"),
        (previous_ticket or {}).get("status"),
    )
    return previous_status != COORDINATION_PENDING_STATUS


def nastia_waiting_alert_rows(ticket):
    details = ticket.get("details") or {}
    board_slug = (ticket.get("board_slug") or "").strip().lower()
    rows = [
        ("סטטוס", normalize_ticket_status(ticket.get("board_slug"), ticket.get("status"))),
    ]
    if board_slug == "support":
        rows.extend([
            ("שם העסק", details.get("business_name")),
            ("איש קשר", details.get("service_contact")),
            ("כתובת", coordination_ticket_calendar_address(ticket)),
        ])
    elif board_slug == "hot-kiryot":
        rows.extend([
            ("מספר קריאה", details.get("call_number")),
            ("שם לקוח", details.get("customer_name")),
            ("כתובת", coordination_ticket_calendar_address(ticket)),
        ])
    else:
        rows.extend([
            ("מספר מסוף", details.get("terminal_number")),
            ("כתובת", coordination_ticket_calendar_address(ticket)),
        ])
    return rows


def build_nastia_waiting_alert_email(ticket):
    board = get_ticket_board((ticket.get("board_slug") or "").strip().lower())
    ticket_label = ticket.get("ticket_id") or f"#{int(ticket.get('id') or 0):04d}"
    subject = f"התראה: {ticket_label} ממתין לתיאום"
    rows = nastia_waiting_alert_rows(ticket)
    body_lines = [
        "קריאה ממתינה לתיאום אצל נסטיה.",
        f"מספר קריאה: {ticket_label}",
        f"לוח: {(ticket.get('service_type') or board['name']).strip() or board['name']}",
    ] + [f"{label}: {_pais_email_value(value)}" for label, value in rows]
    if NASTIA_APP_LOGIN_URL:
        body_lines.extend([
            "",
            f"קישור לאפליקציה: {NASTIA_APP_LOGIN_URL}",
        ])
    rendered_rows = "".join(
        f"""
          <tr>
            <td style="padding:10px 12px{';border-bottom:1px solid #e7dfd2' if index < len(rows) - 1 else ''};color:#6a6258;font-weight:700;width:34%;">{xml_escape(label)}</td>
            <td style="padding:10px 12px{';border-bottom:1px solid #e7dfd2' if index < len(rows) - 1 else ''};color:#1f2f46;">{_pais_email_multiline_html(value)}</td>
          </tr>
        """
        for index, (label, value) in enumerate(rows)
    )
    html_body = f"""\
<!DOCTYPE html>
<html lang="he" dir="rtl">
  <body style="margin:0;padding:24px;background:#f5f1ea;font-family:Arial,'Noto Sans Hebrew',sans-serif;color:#1f2f46;">
    <div style="max-width:540px;margin:0 auto;background:#fbfaf7;border:1px solid #ded5c9;border-radius:14px;overflow:hidden;">
      <div style="padding:20px 24px;background:linear-gradient(135deg,#fff2d8 0%,#eef4ff 100%);border-bottom:1px solid #ded5c9;">
        <div style="font-size:13px;color:#7b7267;font-weight:700;">התראת תיאום</div>
        <div style="font-size:28px;font-weight:800;margin-top:6px;">{xml_escape(ticket_label)}</div>
      </div>
      <div style="padding:24px;">
        <p style="margin:0 0 16px;font-size:16px;font-weight:700;">הקריאה ממתינה לתיאום.</p>
        <table role="presentation" style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e7dfd2;border-radius:10px;overflow:hidden;">
          {rendered_rows}
        </table>
        <div style="margin:18px 0 0;text-align:center;">
          <a href="{xml_escape(NASTIA_APP_LOGIN_URL)}" style="display:inline-block;background:#1f4f8f;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:700;">
            מעבר לאפליקציה
          </a>
        </div>
        <div style="margin:12px 0 0;text-align:center;font-size:13px;color:#6a6258;">
          <a href="{xml_escape(NASTIA_APP_LOGIN_URL)}" style="color:#1f4f8f;text-decoration:none;">{xml_escape(NASTIA_APP_LOGIN_URL)}</a>
        </div>
      </div>
    </div>
  </body>
</html>
"""
    return subject, "\n".join(body_lines), html_body


def nastia_cancellation_alert_rows(previous_ticket, updated_ticket):
    previous_details = (previous_ticket or {}).get("details") or {}
    updated_details = (updated_ticket or {}).get("details") or {}
    board_slug = (updated_ticket.get("board_slug") or "").strip().lower()
    rows = [
        ("סטטוס נוכחי", normalize_ticket_status(updated_ticket.get("board_slug"), updated_ticket.get("status"))),
        ("טכנאי שבוטל", previous_details.get("coordinated_worker")),
        ("תאריך ביקור שבוטל", previous_details.get("visit_date")),
        ("שעת ביקור מ", previous_details.get("visit_hour_from")),
        ("שעת ביקור עד", previous_details.get("visit_hour_to")),
    ]
    if board_slug == "support":
        rows.extend([
            ("שם העסק", updated_details.get("business_name") or previous_details.get("business_name")),
            ("כתובת", coordination_ticket_calendar_address(updated_ticket)),
        ])
    elif board_slug == "hot-kiryot":
        rows.extend([
            ("מספר קריאה", updated_details.get("call_number") or previous_details.get("call_number")),
            ("שם לקוח", updated_details.get("customer_name") or previous_details.get("customer_name")),
            ("כתובת", coordination_ticket_calendar_address(updated_ticket)),
        ])
    else:
        rows.extend([
            ("מספר מסוף", updated_details.get("terminal_number") or previous_details.get("terminal_number")),
            ("כתובת", coordination_ticket_calendar_address(updated_ticket)),
        ])
    return rows


def build_nastia_cancellation_alert_email(previous_ticket, updated_ticket):
    board = get_ticket_board((updated_ticket.get("board_slug") or "").strip().lower())
    ticket_label = updated_ticket.get("ticket_id") or f"#{int(updated_ticket.get('id') or 0):04d}"
    subject = f"התראה: {ticket_label} ביטול ביקור"
    rows = nastia_cancellation_alert_rows(previous_ticket, updated_ticket)
    body_lines = [
        "ביקור שתואם בוטל ונדרש תיאום מחדש.",
        f"מספר קריאה: {ticket_label}",
        f"לוח: {(updated_ticket.get('service_type') or board['name']).strip() or board['name']}",
    ] + [f"{label}: {_pais_email_value(value)}" for label, value in rows]
    if NASTIA_APP_LOGIN_URL:
        body_lines.extend([
            "",
            f"קישור לאפליקציה: {NASTIA_APP_LOGIN_URL}",
        ])
    rendered_rows = "".join(
        f"""
          <tr>
            <td style="padding:10px 12px{';border-bottom:1px solid #e7dfd2' if index < len(rows) - 1 else ''};color:#6a6258;font-weight:700;width:34%;">{xml_escape(label)}</td>
            <td style="padding:10px 12px{';border-bottom:1px solid #e7dfd2' if index < len(rows) - 1 else ''};color:#1f2f46;">{_pais_email_multiline_html(value)}</td>
          </tr>
        """
        for index, (label, value) in enumerate(rows)
    )
    app_link = ""
    if NASTIA_APP_LOGIN_URL:
        app_link = f"""
        <div style="margin:18px 0 0;text-align:center;">
          <a href="{xml_escape(NASTIA_APP_LOGIN_URL)}" style="display:inline-block;background:#8f3d1f;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:700;">
            מעבר לאפליקציה
          </a>
        </div>
        <div style="margin:12px 0 0;text-align:center;font-size:13px;color:#6a6258;">
          <a href="{xml_escape(NASTIA_APP_LOGIN_URL)}" style="color:#8f3d1f;text-decoration:none;">{xml_escape(NASTIA_APP_LOGIN_URL)}</a>
        </div>
        """
    html_body = f"""\
<!DOCTYPE html>
<html lang="he" dir="rtl">
  <body style="margin:0;padding:24px;background:#f5f1ea;font-family:Arial,'Noto Sans Hebrew',sans-serif;color:#1f2f46;">
    <div style="max-width:540px;margin:0 auto;background:#fbfaf7;border:1px solid #ded5c9;border-radius:14px;overflow:hidden;">
      <div style="padding:20px 24px;background:linear-gradient(135deg,#ffe5dd 0%,#fff3e4 100%);border-bottom:1px solid #ded5c9;">
        <div style="font-size:13px;color:#7b7267;font-weight:700;">התראת ביטול ביקור</div>
        <div style="font-size:28px;font-weight:800;margin-top:6px;">{xml_escape(ticket_label)}</div>
      </div>
      <div style="padding:24px;">
        <p style="margin:0 0 16px;font-size:16px;font-weight:700;">הביקור שבוטל דורש תיאום מחדש.</p>
        <table role="presentation" style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e7dfd2;border-radius:10px;overflow:hidden;">
          {rendered_rows}
        </table>
        {app_link}
      </div>
    </div>
  </body>
</html>
"""
    return subject, "\n".join(body_lines), html_body


def should_send_nastia_cancellation_alert(previous_ticket, updated_ticket, enabled=False):
    if not enabled:
        return False
    if not board_supports_coordination((updated_ticket.get("board_slug") or "").strip().lower()):
        return False
    if not coordination_ticket_details_changed(previous_ticket, updated_ticket):
        return False
    if not coordination_ticket_has_any_details(previous_ticket):
        return False
    if coordination_ticket_has_any_details(updated_ticket):
        return False
    return True


def should_notify_racheli(previous_ticket, updated_ticket, actor, changes):
    if (updated_ticket.get("board_slug") or "").strip().lower() != "support":
        return False
    if not actor_can_trigger_nastia_notification(actor) and not request_targets_nastia_queue(changes):
        return False
    previous_mode = ((previous_ticket or {}).get("details") or {}).get("service_mode") or ""
    updated_mode = ((updated_ticket.get("details") or {}).get("service_mode") or "").strip()
    return updated_mode == "משלוח" and previous_mode != updated_mode


def send_racheli_ticket_email(ticket):
    email_context = coordination_ticket_email_context(ticket)
    selected_mode = ((ticket.get("details") or {}).get("service_mode") or "").strip() or "משלוח"
    send_plain_email(
        RACHELI_NOTIFICATION_EMAIL,
        f"{email_context['ticket_label']} - {selected_mode}",
        "\n".join(email_context["body_lines"]),
        from_address=default_notification_from_address(),
        html_body=build_pais_email_html(ticket),
    )


def build_support_ticket_email_message(ticket, app_link=None):
    email_context = coordination_ticket_email_context(ticket)
    calendar_link = build_pais_google_calendar_link(ticket)
    body_lines = list(email_context["body_lines"])
    if calendar_link:
        body_lines.extend([
            "",
            f"הוספה ליומן Google: {calendar_link}",
        ])
    if app_link:
        body_lines.extend([
            "",
            f"קישור לאפליקציה: {app_link}",
        ])
    return {
        "subject": email_context["subject"],
        "body": "\n".join(body_lines),
        "html_body": build_pais_email_html(ticket, calendar_link=calendar_link, app_link=app_link),
    }


def send_support_ticket_email_to_address(ticket, to_address):
    email_payload = build_support_ticket_email_message(ticket, app_link=support_ticket_app_link(ticket))
    send_plain_email(
        str(to_address or "").strip(),
        email_payload["subject"],
        email_payload["body"],
        from_address=default_notification_from_address(),
        html_body=email_payload["html_body"],
    )


def send_nastia_ticket_email(ticket):
    email_payload = build_support_ticket_email_message(ticket, app_link=NASTIA_APP_LOGIN_URL)
    recipient = configured_nastia_notification_email()
    send_plain_email(
        recipient,
        email_payload["subject"],
        email_payload["body"],
        from_address=default_notification_from_address(),
        html_body=email_payload["html_body"],
    )
    return recipient


def send_worker_ticket_email(ticket):
    details = (ticket or {}).get("details") or {}
    worker_name = canonical_support_user_name(details.get("coordinated_worker"))
    to_address = technician_notification_email(worker_name)
    if not to_address:
        return ""
    email_payload = build_support_ticket_email_message(ticket, app_link=NASTIA_APP_LOGIN_URL)
    send_plain_email(
        to_address,
        email_payload["subject"],
        email_payload["body"],
        from_address=default_notification_from_address(),
        html_body=email_payload["html_body"],
    )
    return to_address


def send_nastia_waiting_alert_email(ticket):
    subject, body, html_body = build_nastia_waiting_alert_email(ticket)
    send_plain_email(
        configured_nastia_notification_email(),
        subject,
        body,
        from_address=default_notification_from_address(),
        html_body=html_body,
    )


def send_nastia_cancellation_alert_email(previous_ticket, updated_ticket):
    subject, body, html_body = build_nastia_cancellation_alert_email(previous_ticket, updated_ticket)
    recipient = configured_nastia_notification_email()
    send_plain_email(
        recipient,
        subject,
        body,
        from_address=default_notification_from_address(),
        html_body=html_body,
    )
    return recipient


def send_worker_cancellation_alert_email(previous_ticket, updated_ticket):
    previous_details = (previous_ticket or {}).get("details") or {}
    worker_name = canonical_support_user_name(previous_details.get("coordinated_worker"))
    to_address = technician_notification_email(worker_name)
    if not to_address:
        return ""
    subject, body, html_body = build_nastia_cancellation_alert_email(previous_ticket, updated_ticket)
    send_plain_email(
        to_address,
        subject,
        body,
        from_address=default_notification_from_address(),
        html_body=html_body,
    )
    return to_address


def process_nastia_ticket_notification(previous_ticket, updated_ticket, actor="", enabled=True, cancellation_requested=False):
    result = {
        "notification_attempted": False,
        "notification_sent": False,
        "notification_error": "",
        "notification_error_detail": "",
        "notification_recipients": [],
        "notification_message": "",
    }
    if cancellation_requested and should_send_nastia_cancellation_alert(previous_ticket, updated_ticket, enabled=enabled):
        result["notification_attempted"] = True
        errors = []
        recipients = []
        try:
            nastya_recipient = send_nastia_cancellation_alert_email(previous_ticket, updated_ticket)
            if nastya_recipient:
                recipients.append(nastya_recipient)
            result["notification_sent"] = True
        except Exception as exc:
            print(f"Nastia cancellation alert email warning for ticket {updated_ticket.get('id')}: {exc}")
            errors.append(exc)
        try:
            worker_recipient = send_worker_cancellation_alert_email(previous_ticket, updated_ticket)
            if worker_recipient:
                recipients.append(worker_recipient)
                result["notification_sent"] = True
        except Exception as exc:
            print(f"Worker cancellation alert email warning for ticket {updated_ticket.get('id')}: {exc}")
            errors.append(exc)
        result["notification_recipients"] = recipients
        if recipients:
            result["notification_message"] = f"מייל ביטול נשלח אל: {', '.join(recipients)}"
        if errors:
            result["notification_error"] = user_friendly_email_error(errors[0])
            result["notification_error_detail"] = " | ".join(str(exc) for exc in errors)
        return result

    if should_send_nastia_waiting_alert(previous_ticket, updated_ticket, actor):
        result["notification_attempted"] = True
        try:
            send_nastia_waiting_alert_email(updated_ticket)
            result["notification_sent"] = True
        except Exception as exc:
            print(f"Nastia waiting alert email warning for ticket {updated_ticket.get('id')}: {exc}")
            result["notification_error"] = user_friendly_email_error(exc)
            result["notification_error_detail"] = str(exc)
        return result

    attempted = should_notify_nastia(previous_ticket, updated_ticket, enabled=enabled)
    result["notification_attempted"] = attempted
    if attempted:
        errors = []
        recipients = []
        try:
            nastya_recipient = send_nastia_ticket_email(updated_ticket)
            if nastya_recipient and nastya_recipient not in recipients:
                recipients.append(nastya_recipient)
                result["notification_sent"] = True
        except Exception as exc:
            print(f"Nastia notification email warning for ticket {updated_ticket.get('id')}: {exc}")
            errors.append(exc)
        try:
            worker_recipient = send_worker_ticket_email(updated_ticket)
            if worker_recipient and worker_recipient not in recipients:
                recipients.append(worker_recipient)
                result["notification_sent"] = True
        except Exception as exc:
            print(f"Worker notification email warning for ticket {updated_ticket.get('id')}: {exc}")
            errors.append(exc)
        result["notification_recipients"] = recipients
        if recipients:
            result["notification_message"] = f"מייל תיאום נשלח אל: {', '.join(recipients)}"
        if errors:
            result["notification_error"] = user_friendly_email_error(errors[0])
            result["notification_error_detail"] = " | ".join(str(exc) for exc in errors)
    return result


def process_racheli_ticket_notification(previous_ticket, updated_ticket, actor, changes):
    attempted = should_notify_racheli(previous_ticket, updated_ticket, actor, changes)
    result = {
        "racheli_notification_attempted": attempted,
        "racheli_notification_sent": False,
        "racheli_notification_error": "",
    }
    if not attempted:
        return result
    try:
        send_racheli_ticket_email(updated_ticket)
        result["racheli_notification_sent"] = True
    except Exception as exc:
        print(f"Racheli notification email warning for ticket {updated_ticket.get('id')}: {exc}")
        result["racheli_notification_error"] = str(exc)
    return result


def find_support_ticket(tickets, ticket_id):
    try:
        number = int(str(ticket_id).replace("#", ""))
    except ValueError:
        return None
    for ticket in tickets:
        if int(ticket.get("id") or 0) == number:
            return ticket
    return None


def nastia_notification_enabled(previous_ticket, updated_ticket, actor, changes):
    if bool((changes or {}).get("send_nastia_notification", False)):
        return True
    if bool((changes or {}).get("send_nastia_cancellation_notification", False)):
        return True
    if (
        board_supports_coordination((updated_ticket.get("board_slug") or "").strip().lower())
        and coordination_ticket_status_changed(previous_ticket, updated_ticket)
        and canonical_support_user_name(actor) in TECHNICIAN_SUPPORT_USERS
    ):
        return True
    if not (coordination_ticket_has_complete_details(updated_ticket) and coordination_ticket_details_changed(
        previous_ticket,
        updated_ticket,
    )):
        return False
    return actor_can_trigger_nastia_notification(actor) or request_targets_nastia_queue(changes)


def delete_support_attachments(ticket):
    ticket_folders = set()
    for attachment in ticket.get("attachments") or []:
        folder = (attachment.get("folder") or "").strip()
        saved_name = secure_filename(attachment.get("saved_name") or "")
        if not re.fullmatch(r"TicketID\d{4}", folder):
            continue
        if saved_name and supabase_storage_enabled():
            try:
                delete_supabase_storage_object(_supabase_storage_object_path(folder, saved_name))
            except Exception as exc:
                print(f"Supabase attachment delete warning for {folder}/{saved_name}: {exc}")
        ticket_folders.add(folder)
    for folder in ticket_folders:
        folder_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, folder))
        screen_root = os.path.abspath(SUPPORT_SCREEN_DIR)
        if os.path.commonpath([screen_root, folder_path]) != screen_root:
            continue
        if os.path.isdir(folder_path):
            shutil.rmtree(folder_path, ignore_errors=True)


def ensure_ticket_board_exists(board_slug):
    board = get_ticket_board(board_slug)
    normalized_board_slug = (board.get("slug") or "").strip().lower()
    if not normalized_board_slug or normalized_board_slug == "support":
        return
    _supabase_request(
        "POST",
        "ticket_boards",
        json_body=[{
            "slug": board["slug"],
            "name": board["name"],
            "icon_path": board.get("icon_path") or "",
            "route_path": board["route_path"],
            "sort_order": int(board.get("sort_order") or 1),
        }],
        prefer="resolution=merge-duplicates,return=minimal",
    )


def create_support_ticket_record(ticket_payload, attachment_files=None, attachment_file=None):
    attachment_files = [file_storage for file_storage in (attachment_files or []) if file_storage and file_storage.filename]
    if attachment_file and attachment_file.filename:
        attachment_files.append(attachment_file)

    if not supabase_ticketing_enabled():
        ticket_number = next_support_ticket_id()
        attachments = save_support_attachments(attachment_files, ticket_number)
        ticket = normalize_support_ticket({
            "id": ticket_number,
            **ticket_payload,
            "attachments": attachments,
            "updates": [],
        })
        tickets = load_support_tickets()
        tickets.append(ticket)
        save_support_tickets(tickets)
        return ticket

    ensure_ticket_board_exists(ticket_payload.get("board_slug"))
    response = _supabase_request(
        "POST",
        "support_tickets",
        json_body=[ticket_payload],
        prefer="return=representation",
    )
    rows = response.json()
    if not rows:
        raise RuntimeError("Ticket creation failed")
    ticket = normalize_support_ticket(rows[0])
    attachments = []
    try:
        if attachment_files:
            attachments = save_support_attachments(attachment_files, ticket["id"])
            if attachments:
                _supabase_request(
                    "POST",
                    "ticket_attachments",
                    json_body=[{"ticket_id": ticket["id"], **saved_attachment} for saved_attachment in attachments],
                    prefer="return=minimal",
                )
    except Exception:
        try:
            _supabase_request("DELETE", "support_tickets", params={"id": f"eq.{ticket['id']}"}, prefer="return=minimal")
        except Exception:
            pass
        raise
    ticket["attachments"] = attachments
    ticket["updates"] = []
    return ticket


def append_support_ticket_attachments(ticket_id, attachment_files):
    attachment_files = [file_storage for file_storage in (attachment_files or []) if file_storage and file_storage.filename]
    if not attachment_files:
        raise ValueError("No images were selected")

    tickets = load_support_tickets()
    ticket = find_support_ticket(tickets, ticket_id)
    if not ticket:
        raise LookupError("Ticket not found")

    saved_attachments = save_support_attachments(attachment_files, int(ticket.get("id") or 0))
    if not saved_attachments:
        raise ValueError("No images were selected")

    if supabase_ticketing_enabled():
        _supabase_request(
            "POST",
            "ticket_attachments",
            json_body=[{"ticket_id": ticket["id"], **saved_attachment} for saved_attachment in saved_attachments],
            prefer="return=minimal",
        )
        normalized_ticket = normalize_support_ticket({
            **ticket,
            "attachments": (ticket.get("attachments") or []) + saved_attachments,
        })
        return normalized_ticket

    persisted = load_support_tickets()
    local_ticket = find_support_ticket(persisted, ticket_id)
    if not local_ticket:
        raise LookupError("Ticket not found")
    local_ticket["attachments"] = (local_ticket.get("attachments") or []) + saved_attachments
    save_support_tickets(persisted)
    return normalize_support_ticket(local_ticket)


def delete_support_ticket_attachment(ticket_id, folder, saved_name):
    safe_folder = (folder or "").strip()
    safe_name = secure_filename(saved_name or "")
    if not re.fullmatch(r"TicketID\d{4}", safe_folder) or not safe_name:
        raise ValueError("Invalid attachment")

    tickets = load_support_tickets()
    ticket = find_support_ticket(tickets, ticket_id)
    if not ticket:
        raise LookupError("Ticket not found")

    attachments = list(ticket.get("attachments") or [])
    target_attachment = next(
        (
            attachment for attachment in attachments
            if (attachment.get("folder") or "").strip() == safe_folder
            and secure_filename(attachment.get("saved_name") or "") == safe_name
        ),
        None,
    )
    if not target_attachment:
        raise LookupError("Attachment not found")

    remaining_attachments = [
        attachment for attachment in attachments
        if not (
            (attachment.get("folder") or "").strip() == safe_folder
            and secure_filename(attachment.get("saved_name") or "") == safe_name
        )
    ]

    if supabase_storage_enabled():
        try:
            delete_supabase_storage_object(_supabase_storage_object_path(safe_folder, safe_name))
        except Exception as exc:
            print(f"Supabase attachment delete warning for {safe_folder}/{safe_name}: {exc}")

    file_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, safe_folder, safe_name))
    screen_root = os.path.abspath(SUPPORT_SCREEN_DIR)
    if os.path.commonpath([screen_root, file_path]) == screen_root and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass
        folder_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, safe_folder))
        if os.path.commonpath([screen_root, folder_path]) == screen_root and os.path.isdir(folder_path):
            if not os.listdir(folder_path):
                shutil.rmtree(folder_path, ignore_errors=True)

    if supabase_ticketing_enabled():
        _supabase_request(
            "DELETE",
            "ticket_attachments",
            params={
                "ticket_id": f"eq.{int(ticket.get('id') or 0)}",
                "folder": f"eq.{safe_folder}",
                "saved_name": f"eq.{safe_name}",
            },
            prefer="return=minimal",
        )
        return normalize_support_ticket({
            **ticket,
            "attachments": remaining_attachments,
        })

    persisted = load_support_tickets()
    local_ticket = find_support_ticket(persisted, ticket_id)
    if not local_ticket:
        raise LookupError("Ticket not found")
    local_ticket["attachments"] = remaining_attachments
    save_support_tickets(persisted)
    return normalize_support_ticket(local_ticket)


def recent_attachment_diagnostics(limit=5):
    attachments = []
    if supabase_ticketing_enabled():
        try:
            rows = _supabase_request(
                "GET",
                "ticket_attachments",
                params={
                    "select": "id,ticket_id,original_name,saved_name,folder,url",
                    "order": "id.desc",
                    "limit": str(limit),
                },
            ).json()
        except Exception as exc:
            return {"items": [], "load_error": str(exc)}

        for row in rows:
            folder = (row.get("folder") or "").strip()
            saved_name = secure_filename(row.get("saved_name") or "")
            object_path = _supabase_storage_object_path(folder, saved_name) if folder and saved_name else ""
            local_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, folder, saved_name)) if folder and saved_name else ""
            item = {
                "ticket_id": row.get("ticket_id"),
                "original_name": row.get("original_name") or "",
                "saved_name": saved_name,
                "folder": folder,
                "url": row.get("url") or "",
                "object_path": object_path,
                "local_exists": bool(local_path and os.path.exists(local_path)),
                "supabase_exists": None,
                "supabase_error": "",
            }
            if supabase_storage_enabled() and object_path:
                try:
                    response = download_supabase_storage_object(object_path)
                    item["supabase_exists"] = response is not None
                except Exception as exc:
                    item["supabase_exists"] = False
                    item["supabase_error"] = str(exc)
            attachments.append(item)
        return {"items": attachments, "load_error": ""}

    tickets = load_support_tickets()
    for ticket in sorted(tickets, key=lambda item: int(item.get("id") or 0), reverse=True):
        for attachment in reversed(ticket.get("attachments") or []):
            folder = (attachment.get("folder") or "").strip()
            saved_name = secure_filename(attachment.get("saved_name") or "")
            local_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, folder, saved_name)) if folder and saved_name else ""
            attachments.append({
                "ticket_id": ticket.get("id"),
                "original_name": attachment.get("original_name") or "",
                "saved_name": saved_name,
                "folder": folder,
                "url": attachment.get("url") or "",
                "object_path": "",
                "local_exists": bool(local_path and os.path.exists(local_path)),
                "supabase_exists": None,
                "supabase_error": "",
            })
            if len(attachments) >= limit:
                return {"items": attachments, "load_error": ""}
    return {"items": attachments, "load_error": ""}


def update_support_ticket_record(ticket_id, changes, actor):
    tickets = load_support_tickets()
    ticket = find_support_ticket(tickets, ticket_id)
    if not ticket:
        raise LookupError("Ticket not found")
    previous_ticket = {
        "id": ticket.get("id"),
        "ticket_id": ticket.get("ticket_id"),
        "board_slug": ticket.get("board_slug"),
        "status": ticket.get("status", ""),
        "assigned_to": ticket.get("assigned_to", ""),
        "details": dict(ticket.get("details") or {}),
    }

    updates = []
    now = israel_now().isoformat(timespec="seconds")

    if "assigned_to" in changes:
        assigned_to = (changes.get("assigned_to") or "").strip()
        old_value = ticket.get("assigned_to", "")
        ticket["assigned_to"] = assigned_to
        updates.append({"changed_at": now, "actor": actor, "field_name": "assigned_to", "old_value": old_value, "new_value": assigned_to})

    if "status" in changes:
        status = (changes.get("status") or "").strip()
        old_value = ticket.get("status", "Waiting")
        ticket["status"] = status
        updates.append({"changed_at": now, "actor": actor, "field_name": "status", "old_value": old_value, "new_value": status})

    if "description" in changes:
        description = str(changes.get("description") or "").strip()
        old_value = ticket.get("description", "")
        ticket["description"] = description
        updates.append({"changed_at": now, "actor": actor, "field_name": "description", "old_value": old_value, "new_value": description})

    if "solution" in changes:
        solution = str(changes.get("solution") or "").strip()
        old_value = ticket.get("solution", "")
        ticket["solution"] = solution
        updates.append({"changed_at": now, "actor": actor, "field_name": "solution", "old_value": old_value, "new_value": solution})

    if "details" in changes and isinstance(changes.get("details"), dict):
        detail_fields = {
            "actions_taken",
            "contact_name",
            "contact_phone",
            "on_site_contact",
            "technical_contact",
            "address",
            "technician_actions",
            "coordinated_worker",
            "visit_date",
            "visit_hour_from",
            "visit_hour_to",
            "visit_summary",
            "failure_notes",
            "customer_type",
            "service_mode",
            "business_name",
            "service_contact",
            "service_address",
        }
        details = dict(ticket.get("details") or {})
        for field_name, new_value in changes.get("details", {}).items():
            if field_name not in detail_fields:
                continue
            old_value = str(details.get(field_name) or "")
            updated_value = str(new_value or "").strip()
            if old_value == updated_value:
                continue
            details[field_name] = updated_value
            updates.append({
                "changed_at": now,
                "actor": actor,
                "field_name": f"details.{field_name}",
                "old_value": old_value,
                "new_value": updated_value,
            })
        ticket["details"] = details

    if supabase_ticketing_enabled():
        ticket_updates = [{"ticket_id": ticket["id"], **update} for update in updates]
        patch_payload = {}
        if "assigned_to" in changes:
            patch_payload["assigned_to"] = ticket["assigned_to"]
        if "status" in changes:
            patch_payload["status"] = ticket["status"]
        if "description" in changes:
            patch_payload["description"] = ticket.get("description") or ""
        if "solution" in changes:
            patch_payload["solution"] = ticket.get("solution") or ""
        if "details" in changes:
            patch_payload["details"] = ticket.get("details") or {}
        if patch_payload:
            _supabase_request(
                "PATCH",
                "support_tickets",
                params={"id": f"eq.{ticket['id']}"},
                json_body=patch_payload,
                prefer="return=minimal",
            )
        if ticket_updates:
            _supabase_request(
                "POST",
                "ticket_updates",
                json_body=ticket_updates,
                prefer="return=minimal",
            )
        normalized_ticket = normalize_support_ticket({**ticket, "updates": (ticket.get("updates") or []) + [
            {
                "at": update["changed_at"],
                "actor": update["actor"],
                "field": update["field_name"],
                "from": update["old_value"],
                "to": update["new_value"],
            }
            for update in updates
        ]})
        notification_enabled = nastia_notification_enabled(previous_ticket, normalized_ticket, actor, changes)
        notification_result = process_nastia_ticket_notification(
            previous_ticket,
            normalized_ticket,
            actor,
            enabled=notification_enabled,
            cancellation_requested=bool((changes or {}).get("send_nastia_cancellation_notification", False)),
        )
        normalized_ticket.update(notification_result)
        normalized_ticket.update(process_racheli_ticket_notification(
            previous_ticket,
            normalized_ticket,
            actor,
            changes,
        ))
        return normalized_ticket

    persisted = load_support_tickets()
    local_ticket = find_support_ticket(persisted, ticket_id)
    if not local_ticket:
        raise LookupError("Ticket not found")
    local_updates = local_ticket.setdefault("updates", [])
    for update in updates:
        if "assigned_to" in changes:
            local_ticket["assigned_to"] = ticket["assigned_to"]
        if "status" in changes:
            local_ticket["status"] = ticket["status"]
        if "description" in changes:
            local_ticket["description"] = ticket.get("description") or ""
        if "solution" in changes:
            local_ticket["solution"] = ticket.get("solution") or ""
        if "details" in changes:
            local_ticket["details"] = dict(ticket.get("details") or {})
        local_updates.append({
            "at": update["changed_at"],
            "actor": update["actor"],
            "field": update["field_name"],
            "from": update["old_value"],
            "to": update["new_value"],
        })
    save_support_tickets(persisted)
    normalized_ticket = normalize_support_ticket(local_ticket)
    notification_enabled = nastia_notification_enabled(previous_ticket, normalized_ticket, actor, changes)
    notification_result = process_nastia_ticket_notification(
        previous_ticket,
        normalized_ticket,
        actor,
        enabled=notification_enabled,
        cancellation_requested=bool((changes or {}).get("send_nastia_cancellation_notification", False)),
    )
    normalized_ticket.update(notification_result)
    normalized_ticket.update(process_racheli_ticket_notification(
        previous_ticket,
        normalized_ticket,
        actor,
        changes,
    ))
    return normalized_ticket


def delete_support_ticket_record(ticket_id):
    tickets = load_support_tickets()
    ticket = find_support_ticket(tickets, ticket_id)
    if not ticket:
        raise LookupError("Ticket not found")

    delete_support_attachments(ticket)

    if supabase_ticketing_enabled():
        _supabase_request("DELETE", "ticket_attachments", params={"ticket_id": f"eq.{ticket['id']}"}, prefer="return=minimal")
        _supabase_request("DELETE", "ticket_updates", params={"ticket_id": f"eq.{ticket['id']}"}, prefer="return=minimal")
        _supabase_request("DELETE", "support_tickets", params={"id": f"eq.{ticket['id']}"}, prefer="return=minimal")
        return ticket

    remaining_tickets = [item for item in tickets if int(item.get("id") or 0) != int(ticket.get("id") or 0)]
    save_support_tickets(remaining_tickets)
    return ticket


def _service_key(service_name: str) -> str:
    if service_name == "record":
        return "recordings"
    if service_name in ("recording-storage", "recording_storage"):
        return "recording_storage"
    if service_name in ("human-service", "human_service"):
        return "human_service"
    return service_name


def register_service_activity(service_name: str):
    username = (session.get("username") or "").strip().lower()
    if not username:
        return
    key = _service_key(service_name)
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=ACTIVE_WINDOW_MINUTES)
    users = SERVICE_ACTIVITY.get(key, {})
    users = {u: ts for u, ts in users.items() if ts >= cutoff}
    users[username] = now
    SERVICE_ACTIVITY[key] = users


def get_active_users_for(service_name: str):
    key = _service_key(service_name)
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=ACTIVE_WINDOW_MINUTES)
    users = SERVICE_ACTIVITY.get(key, {})
    users = {u: ts for u, ts in users.items() if ts >= cutoff}
    SERVICE_ACTIVITY[key] = users
    return sorted(users.keys())


def api_error(message, status=500, code="server_error"):
    raw_message = str(message)
    if is_google_sheets_quota_error(message):
        user_message = "המערכת עמוסה כרגע בשל מגבלת קריאה זמנית מול Google Sheets. נסה/י שוב בעוד דקה."
    elif code == "google_auth_or_sheet_error":
        user_message = "אירעה שגיאה זמנית בטעינת הנתונים מהמערכת. נסה/י שוב בעוד רגע."
    else:
        user_message = raw_message
    return jsonify({"ok": False, "code": code, "message": user_message}), status


def _supabase_login_user(username):
    if not supabase_ticketing_enabled():
        return None
    try:
        response = _supabase_request(
            "GET",
            "support_app_users",
            params={
                "select": "email,password_hash,role,allowed_pages,active",
                "email": f"eq.{username}",
                "active": "eq.true",
                "limit": "1",
            },
        )
    except Exception:
        return None
    rows = response.json()
    if not rows:
        return None
    row = rows[0]
    allowed_pages = normalize_stored_allowed_pages(row.get("allowed_pages"))
    role = effective_user_role(row.get("role"), allowed_pages)
    return {
        "email": (row.get("email") or "").strip().lower(),
        "password_hash": (row.get("password_hash") or "").strip(),
        "role": role,
        "allowed_pages": allowed_pages,
    }


def authenticate_login(username, password):
    username = (username or "").strip().lower()
    override = LOGIN_USER_OVERRIDES.get(username)

    profile = get_user_profile_by_email(username)
    if profile and profile.get("active"):
        try:
            sign_in_supabase_auth_user(username, password or "")
        except Exception:
            return None
        return {
            "username": profile["email"],
            "role": profile["role"],
            "allowed_pages": profile["allowed_pages"] or allowed_pages_for_role(profile["role"]),
            "access_level": profile.get("access_level") or ACCESS_LEVEL_READ_WRITE,
            "landing_page": profile.get("landing_page") or "/home",
            "full_name": profile.get("full_name") or "",
        }

    if not override and not username.endswith(f"@{ALLOWED_EMAIL_DOMAIN}"):
        return None

    supabase_user = _supabase_login_user(username)
    if supabase_user:
        if supabase_user["password_hash"] and check_password_hash(supabase_user["password_hash"], password or ""):
            return {
                "username": supabase_user["email"],
                "role": supabase_user["role"],
                "allowed_pages": supabase_user["allowed_pages"] or allowed_pages_for_role(supabase_user["role"]),
                "access_level": access_level_from_allowed_pages(supabase_user.get("allowed_pages")),
            }
        return None

    if override:
        if password == override["password"]:
            return {
                "username": username,
                "role": override["role"],
                "allowed_pages": normalize_allowed_pages(override.get("allowed_pages")),
                "access_level": access_level_from_allowed_pages(override.get("allowed_pages")),
            }
        return None

    if username in ALLOWED_USERS and password == SHARED_PASSWORD:
        role = "admin" if username.split("@")[0] in ROOT_ADMIN_LOCALS else "user"
        return {
            "username": username,
            "role": role,
            "allowed_pages": allowed_pages_for_role(role),
            "access_level": ACCESS_LEVEL_READ_WRITE,
        }
    return None

def service_dashboard_entry(service_name, waiting_loader):
    try:
        waiting = waiting_loader()
        return {
            "waiting": waiting,
            "active_users": get_active_users_for(service_name),
            "ok": True,
        }
    except Exception as exc:
        return {
            "waiting": None,
            "active_users": get_active_users_for(service_name),
            "ok": False,
            "error": str(exc),
        }


def dashboard_services_waiting_total(use_cache=True, allow_stale_on_error=True):
    try:
        if use_cache:
            cached_total = cache_get(DASHBOARD_WAITING_TOTAL_CACHE)
            if cached_total is not None:
                return int(cached_total)

        entries = [
            service_dashboard_entry("sms", lambda: len(get_pending_customers())),
            service_dashboard_entry("bot", lambda: len(get_bot_customers())),
            service_dashboard_entry("f2m", lambda: len(get_f2m_customers())),
            service_dashboard_entry("recordings", get_recordings_waiting_count),
            service_dashboard_entry("recording_storage", lambda: len(get_recording_storage_customers())),
            service_dashboard_entry("human_service", lambda: len(get_human_service_customers())),
        ]
        total = 0
        for entry in entries:
            try:
                total += int(entry.get("waiting") or 0)
            except (TypeError, ValueError):
                continue

        return int(
            cache_set(
                DASHBOARD_WAITING_TOTAL_CACHE,
                total,
                DASHBOARD_WAITING_TOTAL_CACHE_TTL_SECONDS,
            )
        ) if use_cache else total
    except Exception as exc:
        if use_cache and allow_stale_on_error and is_google_sheets_quota_error(exc):
            stale_total = DASHBOARD_WAITING_TOTAL_CACHE.get("value")
            if stale_total is not None:
                return int(stale_total)
        raise


def load_service_account_info():
    creds_source = CREDENTIALS_FILE.strip()
    if not creds_source:
        raise RuntimeError("GOOGLE_APPLICATION_CREDENTIALS is empty.")

    if creds_source.startswith("{"):
        info = json.loads(creds_source)
        source_label = "GOOGLE_APPLICATION_CREDENTIALS (inline JSON)"
    else:
        abs_path = os.path.abspath(creds_source)
        if not os.path.exists(abs_path):
            raise RuntimeError(f"Credentials file not found: {abs_path}")
        with open(abs_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        source_label = abs_path

    if info.get("type") != "service_account":
        raise RuntimeError(
            f"Credentials must be a service account JSON. "
            f"Found type={info.get('type')!r} in {source_label}"
        )

    private_key = info.get("private_key")
    if not private_key:
        raise RuntimeError(f"Missing private_key in {source_label}")

    if "\\n" in private_key and "\n" not in private_key:
        info["private_key"] = private_key.replace("\\n", "\n")

    return info, source_label


def get_gspread_client():
    scope = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive"
    ]
    creds_info, creds_source = load_service_account_info()
    service_account = creds_info.get("client_email") or "unknown"
    key_id = creds_info.get("private_key_id") or "unknown"
    account_hint = f"Service account: {service_account}; key id: {key_id}; loaded from: {creds_source}"
    try:
        creds = Credentials.from_service_account_info(creds_info, scopes=scope)
        creds.refresh(Request())
    except RefreshError as e:
        message = str(e)
        if "invalid_grant" in message or "Invalid JWT Signature" in message:
            raise RuntimeError(
                "Google auth failed: invalid_grant / Invalid JWT Signature. "
                "Use a valid active service-account JSON key for this service account. "
                f"{account_hint}"
            ) from e
        raise RuntimeError(f"Google auth refresh failed ({account_hint}): {message}") from e
    except Exception as e:
        raise RuntimeError(f"Failed to initialize Google credentials ({account_hint}): {e}") from e
    return gspread.authorize(creds)


def get_push_subscriptions_worksheet():
    client = get_gspread_client()
    spreadsheet = client.open_by_key(SPREADSHEET_ID)
    try:
        worksheet = spreadsheet.worksheet(PUSH_SUBSCRIPTIONS_SHEET_NAME)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=PUSH_SUBSCRIPTIONS_SHEET_NAME,
            rows="200",
            cols=str(max(len(PUSH_SUBSCRIPTION_HEADERS), 10)),
        )
    header_values = worksheet.row_values(1)
    if header_values[:len(PUSH_SUBSCRIPTION_HEADERS)] != PUSH_SUBSCRIPTION_HEADERS:
        worksheet.update(
            f"A1:{gspread.utils.rowcol_to_a1(1, len(PUSH_SUBSCRIPTION_HEADERS))}",
            [PUSH_SUBSCRIPTION_HEADERS],
            value_input_option="RAW",
        )
    return worksheet


def _load_push_subscription_rows():
    worksheet = get_push_subscriptions_worksheet()
    rows = worksheet.get_all_values()
    items = []
    for row_number, row in enumerate(rows[1:], start=2):
        item = {
            header: str(row[index]).strip() if index < len(row) else ""
            for index, header in enumerate(PUSH_SUBSCRIPTION_HEADERS)
        }
        endpoint = item.get("endpoint", "")
        if not endpoint:
            continue
        item["row_number"] = row_number
        items.append(item)
    return worksheet, items


def normalize_push_subscription(subscription):
    if not isinstance(subscription, dict):
        return None
    keys = subscription.get("keys") or {}
    endpoint = str(subscription.get("endpoint") or "").strip()
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return None
    return {
        "endpoint": endpoint,
        "keys": {
            "p256dh": p256dh,
            "auth": auth,
        },
    }


def list_push_subscriptions(support_user=""):
    normalized_support_user = canonical_support_user_name(support_user)
    _, rows = _load_push_subscription_rows()
    subscriptions = []
    for row in rows:
        is_active = str(row.get("active") or "").strip().lower() in {"1", "true", "yes", "on"}
        if not is_active:
            continue
        if normalized_support_user and canonical_support_user_name(row.get("support_user")) != normalized_support_user:
            continue
        subscription = normalize_push_subscription({
            "endpoint": row.get("endpoint") or "",
            "keys": {
                "p256dh": row.get("p256dh") or "",
                "auth": row.get("auth") or "",
            },
        })
        if subscription:
            subscriptions.append(subscription)
    return subscriptions


def upsert_push_subscription(subscription, user_email="", support_user="", full_name="", user_agent=""):
    normalized_subscription = normalize_push_subscription(subscription)
    if not normalized_subscription:
        raise ValueError("Invalid push subscription")

    worksheet, rows = _load_push_subscription_rows()
    now_value = israel_now().isoformat(timespec="seconds")
    existing_row = next((row for row in rows if row.get("endpoint") == normalized_subscription["endpoint"]), None)
    record = {
        "endpoint": normalized_subscription["endpoint"],
        "p256dh": normalized_subscription["keys"]["p256dh"],
        "auth": normalized_subscription["keys"]["auth"],
        "user_email": str(user_email or "").strip().lower(),
        "support_user": canonical_support_user_name(support_user),
        "full_name": ticket_display_name(full_name),
        "user_agent": str(user_agent or "").strip(),
        "active": "true",
        "created_at": (existing_row or {}).get("created_at") or now_value,
        "updated_at": now_value,
    }
    row_values = [record.get(header, "") for header in PUSH_SUBSCRIPTION_HEADERS]
    if existing_row:
        row_number = int(existing_row["row_number"])
        worksheet.update(
            f"A{row_number}:{gspread.utils.rowcol_to_a1(row_number, len(PUSH_SUBSCRIPTION_HEADERS))}",
            [row_values],
            value_input_option="RAW",
        )
    else:
        worksheet.append_row(row_values, value_input_option="RAW")
    return normalized_subscription


def deactivate_push_subscription(endpoint):
    normalized_endpoint = str(endpoint or "").strip()
    if not normalized_endpoint:
        return False
    worksheet, rows = _load_push_subscription_rows()
    existing_row = next((row for row in rows if row.get("endpoint") == normalized_endpoint), None)
    if not existing_row:
        return False
    row_number = int(existing_row["row_number"])
    existing_row["active"] = "false"
    existing_row["updated_at"] = israel_now().isoformat(timespec="seconds")
    row_values = [existing_row.get(header, "") for header in PUSH_SUBSCRIPTION_HEADERS]
    worksheet.update(
        f"A{row_number}:{gspread.utils.rowcol_to_a1(row_number, len(PUSH_SUBSCRIPTION_HEADERS))}",
        [row_values],
        value_input_option="RAW",
    )
    return True


def support_ticket_push_destination(ticket):
    board = get_ticket_board(ticket.get("board_slug"))
    route_path = board.get("route_path") or "/support-tickets"
    base_url = configured_support_app_base_url()
    ticket_id = int(ticket.get("id") or 0)
    destination = f"{base_url}{route_path}" if base_url else route_path
    if ticket_id > 0:
        separator = "&" if "?" in destination else "?"
        destination = f"{destination}{separator}open_ticket={ticket_id}"
    return destination


def support_ticket_push_body(ticket):
    details = ticket.get("details") or {}
    board_name = get_ticket_board(ticket.get("board_slug")).get("name") or "קריאות שירות"
    customer_name = (
        details.get("customer_name")
        or details.get("contact_name")
        or details.get("business_name")
        or ticket.get("domain")
        or ticket.get("service_type")
        or ""
    )
    ticket_label = f"#{int(ticket.get('id') or 0):04d}" if int(ticket.get("id") or 0) > 0 else str(ticket.get("ticket_id") or "")
    headline = str(ticket.get("description") or details.get("issue_summary") or details.get("customer_request") or "").strip()
    parts = [part for part in [board_name, customer_name, ticket_label, headline] if str(part or "").strip()]
    summary = " | ".join(parts[:3])
    if headline and headline not in summary:
        summary = f"{summary} ? {headline}" if summary else headline
    return summary or f"קריאה חדשה הוקצתה אליך בלוח {board_name}"


def _web_push_exception_status(exc):
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    if status_code:
        return int(status_code)
    status = getattr(response, "status", None)
    if status:
        try:
            return int(status)
        except (TypeError, ValueError):
            return None
    return None


def send_support_user_push_notification(recipient_name, payload, ttl=43200):
    normalized_recipient = canonical_support_user_name(recipient_name)
    if not normalized_recipient or not web_push_enabled():
        return {"ok": False, "sent": 0, "reason": "disabled", "support_user": normalized_recipient}

    subscriptions = list_push_subscriptions(normalized_recipient)
    if not subscriptions:
        return {"ok": False, "sent": 0, "reason": "no_subscriptions", "support_user": normalized_recipient}

    sent = 0
    for subscription in subscriptions:
        try:
            webpush(
                subscription_info=subscription,
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=configured_web_push_vapid_private_key(),
                vapid_claims={"sub": configured_web_push_vapid_subject()},
                ttl=ttl,
            )
            sent += 1
        except WebPushException as exc:
            status_code = _web_push_exception_status(exc)
            if status_code in {404, 410}:
                try:
                    deactivate_push_subscription(subscription.get("endpoint"))
                except Exception as deactivate_exc:
                    print(f"Push deactivate warning for {normalized_recipient}: {deactivate_exc}")
            print(f"Push send warning for {normalized_recipient}: {exc}")
        except Exception as exc:
            print(f"Push send warning for {normalized_recipient}: {exc}")
    return {
        "ok": sent > 0,
        "sent": sent,
        "support_user": normalized_recipient,
        "subscriptions": len(subscriptions),
    }


def send_ticket_assignment_push(ticket, recipient_name, event_type="assigned"):
    normalized_recipient = canonical_support_user_name(recipient_name)
    board_name = get_ticket_board(ticket.get("board_slug")).get("name") or "קריאות שירות"
    ticket_number = f"#{int(ticket.get('id') or 0):04d}" if int(ticket.get("id") or 0) > 0 else str(ticket.get("ticket_id") or "")
    title = "קריאה חדשה הוקצתה אליך" if event_type == "created" else "קריאה הוקצתה אליך"
    payload = {
        "title": title,
        "body": support_ticket_push_body(ticket),
        "tag": f"support-ticket-{int(ticket.get('id') or 0) or ticket.get('ticket_id') or secrets.token_hex(4)}",
        "icon": "/brand/nimbus-logo.png",
        "badge": "/brand/nimbus-logo.png",
        "url": support_ticket_push_destination(ticket),
        "ticketId": str(int(ticket.get("id") or 0) or ""),
        "ticketNumber": ticket_number,
        "boardSlug": (ticket.get("board_slug") or "support").strip().lower(),
        "boardName": board_name,
        "supportUser": normalized_recipient,
    }
    return send_support_user_push_notification(normalized_recipient, payload)


def maybe_notify_ticket_assignment(previous_ticket, ticket):
    try:
        previous_owner = ticket_owner_name(previous_ticket) if previous_ticket else ""
        current_owner = ticket_owner_name(ticket)
        if not current_owner or current_owner == previous_owner:
            return {"ok": False, "sent": 0, "reason": "unchanged"}
        event_type = "created" if previous_ticket is None else "assigned"
        return send_ticket_assignment_push(ticket, current_owner, event_type=event_type)
    except Exception as exc:
        print(f"Push notification warning: {exc}")
        return {"ok": False, "sent": 0, "reason": "error"}


def digits_only(s: str) -> str:
    return re.sub(r"\D+", "", (s or "").strip())


def normalize_idnumber_for_fireberry(idnumber: str) -> str:
    id_digits = digits_only(idnumber)
    if 0 < len(id_digits) < 9:
        return id_digits.zfill(9)
    return id_digits


def first_number_clean(value: str) -> str:
    """
    Take the first number chunk from a string, keep only digits.
    If length >= 10 -> return first 10
    If length == 9 -> return 9
    Else -> return whatever digits exist
    """
    raw = (value or "").strip()
    if not raw:
        return ""

    parts = re.split(r"[\s,;]+", raw)
    for p in parts:
        d = digits_only(p)
        if d:
            if len(d) >= 10:
                return d[:10]
            if len(d) == 9:
                return d
            return d

    d = digits_only(raw)
    if not d:
        return ""
    if len(d) >= 10:
        return d[:10]
    if len(d) == 9:
        return d
    return d


def normalize_phone_with_zero(value: str) -> str:
    digits = digits_only(value)
    if not digits:
        return ""
    return digits if digits.startswith("0") else f"0{digits}"


def reserve_cgr_numbers(customers):
    normalized_customers = []
    for customer in customers:
        if not isinstance(customer, dict):
            continue
        domain = (customer.get("domain") or "").strip()
        numbercgr = normalize_phone_with_zero(customer.get("numbercgr") or "")
        if not domain or not numbercgr:
            continue
        normalized_customers.append({
            "domain": domain,
            "numbercgr": numbercgr,
        })

    if not normalized_customers:
        return {"updated": 0, "missing_numbers": []}

    customer_by_number = {}
    for customer in normalized_customers:
        customer_by_number[customer["numbercgr"]] = customer["domain"]

    client = get_gspread_client()
    cgr_ws = client.open_by_key(SPREADSHEET_ID).worksheet(CGR_SHEET_NAME)
    cgr_data = cgr_ws.get(f"A{CGR_START_ROW}:E")

    updates = []
    matched_numbers = set()
    current_date = datetime.now(ZoneInfo("Asia/Jerusalem")).strftime("%Y-%m-%d")

    for idx, row in enumerate(cgr_data):
        sheet_number = normalize_phone_with_zero(row[0] if len(row) >= 1 else "")
        if not sheet_number or sheet_number not in customer_by_number or sheet_number in matched_numbers:
            continue

        updates.append({
            "range": (
                f"{gspread.utils.rowcol_to_a1(CGR_START_ROW + idx, CGR_COL_DOMAIN)}:"
                f"{gspread.utils.rowcol_to_a1(CGR_START_ROW + idx, CGR_COL_USED)}"
            ),
            "values": [[customer_by_number[sheet_number], current_date, True]],
        })
        matched_numbers.add(sheet_number)

    if updates:
        cgr_ws.batch_update(updates)
        invalidate_feature_report_cache()

    missing_numbers = sorted(number for number in customer_by_number if number not in matched_numbers)
    return {
        "updated": len(updates),
        "missing_numbers": missing_numbers,
    }


def is_checked(value) -> bool:
    text = str(value or "").strip().lower()
    return text in ("true", "yes", "1", "v", "\u2713", "\u2714")


def is_done_status(value) -> bool:
    return str(value or "").strip() == STATUS_DONE


def fireberry_lookup_by_idnumber(idnumber: str) -> dict:
    id_digits = normalize_idnumber_for_fireberry(idnumber)
    if not id_digits:
        return {"found": False, "domain": "", "did": ""}

    headers = {"tokenid": FIREBERRY_TOKENID}
    body = {
        "objecttype": 1,
        "page_size": 50,
        "page_number": 1,
        "fields": "pcfsystemfield179,accountname,pcfsystemfield256,pcfsystemfield164,pcfsystemfield166",
        "query": f"(idnumber = {id_digits})",
        "sort_type": "desc"
    }

    r = requests.post(FIREBERRY_URL, headers=headers, json=body, timeout=30)
    r.raise_for_status()
    resp = r.json()

    rows = []
    if isinstance(resp, dict):
        inner = resp.get("data")
        if isinstance(inner, dict) and isinstance(inner.get("Data"), list):
            rows = inner.get("Data", [])

    if not rows or not isinstance(rows[0], dict):
        return {"found": False, "domain": "", "did": ""}

    row = rows[0]
    domain = (row.get("pcfsystemfield179") or "").strip()

    main_raw = (row.get("pcfsystemfield166") or "").strip()
    range_raw = (row.get("pcfsystemfield164") or "").strip()
    did_raw = main_raw if main_raw else range_raw
    did = first_number_clean(did_raw)

    return {"found": True, "domain": domain, "did": did}

#//fireberry_lookup_by_idnumber
def fireberry_lookup_domain_by_record_id(record_id):

    headers = {"tokenid": FIREBERRY_TOKENID}

    body = {
        "objecttype": 1,
        "page_size": 1,
        "page_number": 1,
        "fields": "pcfsystemfield179",
        "query": f"(id = {record_id})"
    }

    try:

        r = requests.post(FIREBERRY_URL, headers=headers, json=body, timeout=30)
        r.raise_for_status()

        resp = r.json()

        rows = resp.get("data", {}).get("Data", [])

        if rows:
            return (rows[0].get("pcfsystemfield179") or "").strip()

    except Exception as e:
        print("Fireberry BOT lookup error:", e)

    return ""


def get_drive_service(readonly=True):
    scope = ["https://www.googleapis.com/auth/drive.readonly"] if readonly else ["https://www.googleapis.com/auth/drive"]
    creds_info, creds_source = load_service_account_info()
    try:
        creds = Credentials.from_service_account_info(creds_info, scopes=scope)
        creds.refresh(Request())
    except RefreshError as e:
        message = str(e)
        if "invalid_grant" in message or "Invalid JWT Signature" in message:
            raise RuntimeError(
                "Google auth failed: invalid_grant / Invalid JWT Signature. "
                "Use a valid active service-account JSON key for this service account. "
                f"Loaded from: {creds_source}"
            ) from e
        raise RuntimeError(f"Google auth refresh failed ({creds_source}): {message}") from e
    except Exception as e:
        raise RuntimeError(f"Failed to initialize Google Drive credentials ({creds_source}): {e}") from e
    return build("drive", "v3", credentials=creds)


def extract_order_id_from_record(filename: str) -> str:
    base_name = os.path.splitext(os.path.basename(filename or ""))[0]
    if not base_name:
        return ""
    # Primary rule: first 5 digits from the left side (allows leading spaces).
    match = re.match(r"\s*(\d{5})", base_name)
    if match:
        return match.group(1)
    # Fallback for names like "... - 12249.wav".
    tail_match = re.search(r"(\d{5})\s*$", base_name)
    return tail_match.group(1) if tail_match else ""


def normalize_domain_value(value: str) -> str:
    domain = (value or "").strip()
    if not domain:
        return ""
    if domain.lower() == "accepted":
        return ""
    return domain


RECORDING_CRM_POOL = ThreadPoolExecutor(max_workers=4)
RECORDING_CRM_SECONDS = 3


def get_domain_from_crm(crmordernumber, *, deadline=None):
    def query(body):
        timeout = 20 if deadline is None else deadline - time.monotonic()
        if timeout <= 0:
            return []
        response = requests.post(FIREBERRY_URL, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        return response.json().get("data", {}).get("Data", [])

    try:
        if not crmordernumber:
            return ""
        if not FIREBERRY_TOKENID:
            return ""

        headers = {"tokenid": FIREBERRY_TOKENID}

        order_body = {
            "objecttype": 13,
            "page_size": 1,
            "page_number": 1,
            "fields": "accountid,CrmOrderNumber",
            "query": f"(CrmOrderNumber = '{crmordernumber}')",
            "sort_type": "desc"
        }
        order_rows = query(order_body)
        if not order_rows or not isinstance(order_rows[0], dict):
            return ""

        accountid = str(order_rows[0].get("accountid") or "").strip()
        if not accountid:
            return ""

        account_body = {
            "objecttype": 1,
            "page_size": 1,
            "page_number": 1,
            "fields": "accountid,pcfsystemfield179,accountname",
            "query": f"(accountid = '{accountid}')"
        }
        account_rows = query(account_body)
        if not account_rows or not isinstance(account_rows[0], dict):
            return ""

        value = account_rows[0].get("pcfsystemfield179")
        return normalize_domain_value(str(value).strip() if value is not None else "")

    except Exception as e:
        app.logger.warning("CRM domain lookup failed (%s)", type(e).__name__)
        return ""


def get_pending_customers(use_cache=True, allow_stale_on_error=True, *, refresh_sheet=False,
                          unallocated=None, drafts=None):
    """Provision only from Nimbus. The CGR allocation sheet remains independent."""
    if use_cache and not refresh_sheet:
        cached = cache_get(SMS_PENDING_CACHE)
        if cached is not None:
            return cached
    if not supabase_ticketing_enabled():
        return []
    if unallocated is None:
        unallocated = []
    if drafts is None:
        drafts = nimbus_features.list_drafts(_supabase_request)
    entries = nimbus_features.pending_sms(_supabase_request, set())
    pending = nimbus_features.active_customers(entries, drafts)

    # Keep confirmed numbers reserved until CGR allocation is saved.
    outstanding = _supabase_request("GET", nimbus_features.STATUS, params={
        "select": "order_id,feature_key,numbercgr", "cgr_saved": "eq.false",
        "numbercgr": "not.is.null",
    }).json()
    unallocated.extend({**row, "source": "nimbus"} for row in outstanding if row.get("numbercgr"))

    try:
        if pending:
            free_numbers = get_available_cgr_numbers(use_cache=use_cache, allow_stale_on_error=allow_stale_on_error)
            held = {c["numbercgr"] for c in unallocated}
            available = iter(n for n in free_numbers if n["number"] not in held)
            for cust in pending:
                allocation = next(available, {})
                cust["numbercgr"] = allocation.get("number", "")
                cust["cgr_row"] = allocation.get("row")
                cust["cgr_marked"] = allocation.get("marked", False)
    except Exception:
        for cust in pending:
            cust["numbercgr"] = ""
            cust["cgr_row"] = None
            cust["cgr_marked"] = False

    return cache_set(SMS_PENDING_CACHE, pending, SMS_PENDING_CACHE_TTL_SECONDS) if use_cache else pending


def get_available_cgr_numbers(limit=None, use_cache=True, allow_stale_on_error=True):
    try:
        cached_numbers = cache_get(SMS_CGR_CACHE) if use_cache else None
        if cached_numbers is not None:
            if isinstance(limit, int) and limit > 0:
                return cached_numbers[:limit]
            return cached_numbers

        client = get_gspread_client()
        cgr_ws = client.open_by_key(SPREADSHEET_ID).worksheet(CGR_SHEET_NAME)
        cgr_data = cgr_ws.get(f"A{CGR_START_ROW}:C")

        free_numbers = []

        for idx, row in enumerate(cgr_data):
            a_val = row[0] if len(row) >= 1 else ""
            b_val = row[1] if len(row) >= 2 else ""
            c_val = row[2] if len(row) >= 3 else ""

            if (c_val or "").strip():
                continue

            numbercgr = normalize_phone_with_zero(a_val)
            if not numbercgr:
                continue

            b_norm = (b_val or "").strip().upper()
            marked = bool(b_norm) and b_norm not in ("FALSE", "0", "NO")

            free_numbers.append({
                "number": numbercgr,
                "row": CGR_START_ROW + idx,
                "marked": marked,
            })

        cached_free_numbers = cache_set(SMS_CGR_CACHE, free_numbers, SMS_CGR_CACHE_TTL_SECONDS) if use_cache else free_numbers
        if isinstance(limit, int) and limit > 0:
            return cached_free_numbers[:limit]
        return cached_free_numbers
    except Exception as exc:
        if use_cache and allow_stale_on_error and is_google_sheets_quota_error(exc):
            stale_numbers = SMS_CGR_CACHE.get("value")
            if stale_numbers is not None:
                stale_clone = cache_clone(stale_numbers)
                if isinstance(limit, int) and limit > 0:
                    return stale_clone[:limit]
                return stale_clone
        raise


def get_recordings_waiting_count():
    service = get_drive_service(readonly=True)
    results = service.files().list(
        q=f"'{DRIVE_FOLDER_ID}' in parents and mimeType='audio/wav' and trashed=false",
        fields="files(id)"
    ).execute()
    return len(results.get("files", []))


def parse_report_date(value, preferred_order="mdy"):
    raw = str(value or "").strip()
    if not raw:
        return None

    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        pass

    raw = re.split(r"[,\s]", raw, maxsplit=1)[0]
    parts = re.split(r"[./-]", raw)
    if len(parts) != 3:
        return None

    try:
        first, second, year = [int(part) for part in parts]
        if year < 100:
            year += 2000

        if first > 12 and second <= 12:
            day, month = first, second
        elif second > 12 and first <= 12:
            month, day = first, second
        elif preferred_order == "dmy":
            day, month = first, second
        else:
            month, day = first, second

        return datetime(year, month, day).date()
    except ValueError:
        return None


def report_checkbox_marked(value):
    text = str(value or "").strip().lower()
    return text in ("true", "yes", "1", "v", "\u2713", "\u2714")


def parse_drive_modified_time(value):
    raw = str(value or "").strip()
    if not raw:
        return None

    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.astimezone(ZoneInfo("Asia/Jerusalem")).date()
    except ValueError:
        return None


def normalize_recording_order_id(value):
    digits = digits_only(str(value or ""))
    return digits[:5] if len(digits) >= 5 else ""


def normalize_recording_music_type(value):
    text = re.sub(r"\s+", " ", str(value or "").strip())
    text = text.replace("מוזיקת", "מוסיקת").replace("ללא מוסיקת", "בלי מוסיקת")
    if not text:
        return "without_music"
    if RECORDING_WITHOUT_MUSIC in text:
        return "without_music"
    if RECORDING_WITH_MUSIC in text:
        return "with_music"
    return "unknown"


def extract_recording_business_name(filename):
    base_name = os.path.splitext(os.path.basename(filename or ""))[0].strip()
    order_id = extract_order_id_from_record(base_name)
    if not order_id:
        return base_name

    name = re.sub(rf"^\s*{re.escape(order_id)}\s*[-ג€“ג€”]?\s*", "", base_name)
    name = re.sub(rf"\s*[-ג€“ג€”]\s*{re.escape(order_id)}\s*$", "", name)
    name = re.sub(r"\b\d{7,10}\b", "", name)
    name = re.sub(r"\s*[-ג€“ג€”]\s*$", "", name)
    return re.sub(r"\s+", " ", name).strip()


def get_recording_music_type_by_order(spreadsheet, config, details=None):
    ws = spreadsheet.worksheet(config["category_sheet"])
    rows = ws.get_all_values()[1:]
    order_col = config["order_col"]
    category_col = config["category_col"]
    music_by_order = {}

    for row in rows:
        order_id = normalize_recording_order_id(row[order_col - 1] if len(row) >= order_col else "")
        if not order_id:
            continue
        if details is not None:
            # Only attach customer information when the order identifies one row.
            details[order_id] = row if order_id not in details else []
        music_by_order[order_id] = normalize_recording_music_type(
            row[category_col - 1] if len(row) >= category_col else ""
        )

    return music_by_order


def get_done_recordings_for_month(selected_month, spreadsheet, config, details=None):
    music_by_order = get_recording_music_type_by_order(spreadsheet, config, details)
    service = get_drive_service(readonly=True)
    query = (
        f"'{DRIVE_DONE_FOLDER_ID}' in parents and "
        "mimeType = 'audio/wav' and trashed=false"
    )
    recordings = []
    page_token = None

    while True:
        response = service.files().list(
            q=query,
            fields="nextPageToken, files(id, name, modifiedTime)",
            pageSize=1000,
            pageToken=page_token,
        ).execute()

        for file_item in response.get("files", []):
            modified_date = parse_drive_modified_time(file_item.get("modifiedTime"))
            if not modified_date:
                continue
            if modified_date.year == selected_month.year and modified_date.month == selected_month.month:
                order_id = extract_order_id_from_record(file_item.get("name", ""))
                if not order_id:
                    order_id = normalize_recording_order_id(file_item.get("name", ""))
                music_type = music_by_order.get(order_id, "unknown")
                recordings.append({
                    "order_id": order_id,
                    "business_name": extract_recording_business_name(file_item.get("name", "")),
                    "file_name": file_item.get("name", ""),
                    "modified_date": modified_date,
                    "music_type": music_type if music_type == "with_music" else "without_music",
                })

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return recordings


COMPLETED_HEADERS = ["תאריך ביצוע", "פיצ׳ר", "שם לקוח", "חפ לקוח", "מס הזמנה נימבוס",
                     "מס פרויקט הוט", 'מת"ל', "דומיין", "סטטוס", "מנהל פרויקט", "תאריך הזמנה"]


def completed_row(date, label, row=(), *, order="", name="", agent="", domain=""):
    from services.cancellation_report import clean_agent
    cells = list(row[:7]) + [""] * 7
    ordered = parse_report_date(cells[6], "dmy")
    return [date.strftime("%d/%m/%Y"), label, cells[0] or name, cells[1], cells[4] or order,
            cells[3], clean_agent(agent), domain, STATUS_DONE, cells[5] or "",
            ordered.strftime("%d/%m/%Y") if ordered else ""]


def count_done_recordings_from_drive(selected_month, spreadsheet, config, details):
    studio = {}
    recordings = get_done_recordings_for_month(selected_month, spreadsheet, config, studio)
    result = {
        "count": len(recordings),
        "children": [
            {"key": "recordings_with_music", "label": RECORDING_WITH_MUSIC, "count": 0},
            {"key": "recordings_without_music", "label": RECORDING_WITHOUT_MUSIC, "count": 0},
        ],
    }

    for recording in recordings:
        child = result["children"][0 if recording["music_type"] == "with_music" else 1]
        child["count"] += 1
        row = studio.get(recording["order_id"], [])
        details.append(completed_row(recording["modified_date"], config["label"] + " · " + child["label"],
                                     row, order=recording["order_id"], name=recording["business_name"],
                                     agent=row[10] if len(row) > 10 else ""))

    return result


def iter_month_values(start_month, end_month):
    current = datetime(start_month.year, start_month.month, 1)
    finish = datetime(end_month.year, end_month.month, 1)

    while current <= finish:
        yield current.strftime("%Y-%m")
        if current.month == 12:
            current = datetime(current.year + 1, 1, 1)
        else:
            current = datetime(current.year, current.month + 1, 1)


def count_done_recordings_by_month(start_month, end_month):
    service = get_drive_service(readonly=True)
    query = (
        f"'{DRIVE_DONE_FOLDER_ID}' in parents and "
        "mimeType = 'audio/wav' and trashed=false"
    )
    totals = {month_value: 0 for month_value in iter_month_values(start_month, end_month)}
    page_token = None

    while True:
        response = service.files().list(
            q=query,
            fields="nextPageToken, files(modifiedTime)",
            pageSize=1000,
            pageToken=page_token,
        ).execute()

        for file_item in response.get("files", []):
            modified_date = parse_drive_modified_time(file_item.get("modifiedTime"))
            if not modified_date:
                continue

            month_value = modified_date.strftime("%Y-%m")
            if month_value in totals:
                totals[month_value] += 1

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return totals


def sms_report_completions(spreadsheet, receipts):
    config = FEATURE_REPORT_SERVICES["sms"]
    return sms_completions_from_rows(spreadsheet.worksheet(config["sheet"]).get_all_values(), receipts)


def sms_completions_from_rows(rows, receipts):
    config = FEATURE_REPORT_SERVICES["sms"]
    allocations = (
        (index, (row[5].strip() if len(row) > 5 else "") or row[CGR_COL_NUMBER - 1], row[CGR_COL_DOMAIN - 1],
         parse_report_date(row[CGR_COL_DATE - 1], config["date_order"]))
        for index, row in enumerate(rows[1:], 2)
        if len(row) >= CGR_COL_USED and report_checkbox_marked(row[CGR_COL_USED - 1])
    )
    return nimbus_reports.sms_completions(receipts, allocations)


def sms_report_receipts():
    if not supabase_ticketing_enabled() or "sms" not in FEATURE_REPORT_SERVICES:
        return []
    return list(nimbus_reports.receipts(_supabase_request, sms_only=True))


def count_sheet_feature_by_month(config, start_month, end_month, spreadsheet, sms_receipts=None, details=None):
    totals = {month_value: 0 for month_value in iter_month_values(start_month, end_month)}
    if config.get("sheet") == CGR_SHEET_NAME:
        if sms_receipts is None:
            sms_receipts = sms_report_receipts()
        completions = sms_report_completions(spreadsheet, sms_receipts)
        cards = {}
        if details is not None:
            ids = {item["order_id"] for item in completions if item.get("order_id")
                   and item["date"].strftime("%Y-%m") in totals}
            if ids:
                select = ("id,order_id,order_number,business_id:card->>business_id,business_name:card->>business_name,"
                          "created_at:card->>created_at,project_manager:card->project_manager->>name,"
                          "project:card->>project_number,agent:card->sales_agent->>name,email:card->sales_agent->>email")
                cards = {c["order_id"]: c for c in nimbus_reports.orders(_supabase_request, select=select)
                         if c["order_id"] in ids}
        for item in completions:
            month = item["date"].strftime("%Y-%m")
            if month in totals:
                totals[month] += 1
                if details is not None:
                    card = cards.get(item.get("order_id"), {})
                    row = [card.get("business_name"), card.get("business_id") or "", "",
                           card.get("project") or "", card.get("order_number"), card.get("project_manager"),
                           nimbus_recording_sync.export_order_date(card)]
                    details.append(completed_row(item["date"], config["label"], row,
                                                 agent=card.get("agent") or card.get("email"),
                                                 domain=item.get("domain") or ""))
        return totals
    ws = spreadsheet.worksheet(config["sheet"])
    rows = ws.get_all_values()[1:]

    for row in rows:
        status_col = config["status_col"]
        date_col = config["date_col"]
        status = row[status_col - 1].strip() if len(row) >= status_col else ""
        date_value = row[date_col - 1].strip() if len(row) >= date_col else ""

        if config.get("checkbox"):
            is_done = report_checkbox_marked(status)
        else:
            is_done = status == config["status_value"]

        if not is_done:
            continue

        done_date = parse_report_date(date_value, config.get("date_order", "mdy"))
        # F2M column I is filled only after Apps Script sends the instructions.
        if config["sheet"] in (F2M_SHEET_NAME, *nimbus_storage.SHEETS.values()) and not done_date and len(row) > 16:
            done_date = parse_report_date(row[16], "mdy")
        if not done_date:
            continue

        month_value = done_date.strftime("%Y-%m")
        if month_value in totals:
            totals[month_value] += 1
            if details is not None:
                agent, domain = (12, 18) if config["sheet"] in (BOT_SHEET_NAME, F2M_SHEET_NAME) else (11, 16)
                if config["sheet"] == RECORDING_STORAGE_SHEET_NAME:
                    agent, domain = 12, None
                elif config["sheet"] == nimbus_storage.SHEETS["call_recording"]:
                    agent, domain = 11, 13
                details.append(completed_row(done_date, config["label"], row,
                                             agent=row[agent] if len(row) > agent else "",
                                             domain=row[domain] if domain is not None and len(row) > domain else ""))

    return totals


def get_feature_report_counts(month_value, use_cache=True, allow_stale_on_error=True):
    cache_key = str(month_value or "").strip()
    try:
        selected_month = datetime.strptime(month_value, "%Y-%m")
        sms_receipts = sms_report_receipts()
        if sms_receipts:
            cache_key = (cache_key, hash(json.dumps(sms_receipts, sort_keys=True)))
        if use_cache:
            cached_report = keyed_cache_get(FEATURE_REPORT_COUNTS_CACHE, cache_key)
            if cached_report is not None:
                cached_report["waiting_total"] = dashboard_services_waiting_total()
                return cached_report

        client = get_gspread_client()
        spreadsheet = None
        reports = []
        details = []

        for service_key, config in FEATURE_REPORT_SERVICES.items():
            if spreadsheet is None:
                spreadsheet = client.open_by_key(SPREADSHEET_ID)

            if config.get("source") == "drive_done":
                recording_counts = count_done_recordings_from_drive(selected_month, spreadsheet, config, details)
                reports.append({
                    "key": service_key,
                    "label": config["label"],
                    "count": recording_counts["count"],
                    "children": recording_counts["children"],
                })
                continue

            count = count_sheet_feature_by_month(
                config, selected_month, selected_month, spreadsheet, sms_receipts, details
            )[selected_month.strftime("%Y-%m")]

            reports.append({
                "key": service_key,
                "label": config["label"],
                "count": count,
            })

        report = normalize_legacy_hebrew_data({
            "month": month_value,
            "month_display": selected_month.strftime("%m/%Y"),
            "services": reports,
            "headers": COMPLETED_HEADERS,
            "rows": sorted(details, key=lambda row: row[0][:2], reverse=True),
            "total": sum(item["count"] for item in reports),
            "waiting_total": dashboard_services_waiting_total(),
        })
        return keyed_cache_set(
            FEATURE_REPORT_COUNTS_CACHE,
            cache_key,
            report,
            FEATURE_REPORT_COUNTS_CACHE_TTL_SECONDS,
        ) if use_cache else report
    except Exception as exc:
        if (
            not isinstance(exc, ValueError)
            and use_cache
            and allow_stale_on_error
            and is_google_sheets_quota_error(exc)
        ):
            stale_report = keyed_cache_stale_get(FEATURE_REPORT_COUNTS_CACHE, cache_key)
            if stale_report is not None:
                stale_report["waiting_total"] = dashboard_services_waiting_total()
                return stale_report
        raise


def get_feature_report_monthly_totals(start_month_value, end_month_value, use_cache=True, allow_stale_on_error=True):
    cache_key = f"{start_month_value}:{end_month_value}"
    try:
        start_month = datetime.strptime(start_month_value, "%Y-%m")
        end_month = datetime.strptime(end_month_value, "%Y-%m")
        if start_month > end_month:
            raise ValueError("Start month must be before end month")

        sms_receipts = sms_report_receipts()
        if sms_receipts:
            cache_key = (cache_key, hash(json.dumps(sms_receipts, sort_keys=True)))
        if use_cache:
            cached_totals = keyed_cache_get(FEATURE_REPORT_MONTHLY_TOTALS_CACHE, cache_key)
            if cached_totals is not None:
                return cached_totals

        monthly_totals = {month_value: 0 for month_value in iter_month_values(start_month, end_month)}
        client = get_gspread_client()
        spreadsheet = None

        for config in FEATURE_REPORT_SERVICES.values():
            if spreadsheet is None:
                spreadsheet = client.open_by_key(SPREADSHEET_ID)

            if config.get("source") == "drive_done":
                service_totals = count_done_recordings_by_month(start_month, end_month)
            else:
                service_totals = count_sheet_feature_by_month(config, start_month, end_month, spreadsheet, sms_receipts)

            for month_value, count in service_totals.items():
                monthly_totals[month_value] += count

        months = []
        for month_value in iter_month_values(start_month, end_month):
            month_label = datetime.strptime(month_value, "%Y-%m").strftime("%m/%Y")
            months.append({
                "month": month_value,
                "month_display": month_label,
                "total": monthly_totals[month_value],
            })

        totals_payload = normalize_legacy_hebrew_data({
            "start_month": start_month_value,
            "end_month": end_month_value,
            "months": months,
        })
        return keyed_cache_set(
            FEATURE_REPORT_MONTHLY_TOTALS_CACHE,
            cache_key,
            totals_payload,
            FEATURE_REPORT_MONTHLY_TOTALS_CACHE_TTL_SECONDS,
        ) if use_cache else totals_payload
    except Exception as exc:
        if (
            not isinstance(exc, ValueError)
            and use_cache
            and allow_stale_on_error
            and is_google_sheets_quota_error(exc)
        ):
            stale_totals = keyed_cache_stale_get(FEATURE_REPORT_MONTHLY_TOTALS_CACHE, cache_key)
            if stale_totals is not None:
                return stale_totals
        raise


def get_feature_report_graph_range():
    now = datetime.now(ZoneInfo("Asia/Jerusalem"))
    start_year = now.year if now.month >= 4 else now.year - 1
    start_month = f"{start_year}-04"
    end_month = now.strftime("%Y-%m")
    return start_month, end_month


def normalize_feature_status_customer_id(value):
    digits_only = re.sub(r"\D", "", str(value or ""))
    if not digits_only:
        return ""
    return digits_only.lstrip("0") or digits_only


def normalize_feature_status_order_id(value):
    key = nimbus_recording_sync.order_key(value)
    if key:
        return key
    return re.sub(r"\D", "", str(value or "")).lstrip("0")


def normalize_feature_status_text(value):
    text = str(value or "").strip()
    text = re.sub(r"\s+", " ", text)
    text = text.replace(", ", ",").replace(" ,", ",")
    return text


def normalize_feature_status_lookup_text(value):
    text = normalize_feature_status_text(value)
    text = re.sub(r"\d+", " ", text)
    text = re.sub(r"[_\-ג€“ג€”/\\]+", " ", text)
    text = re.sub(r"[^\w\u0590-\u05FF, ]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip().lower()


def canonicalize_feature_status_project_manager(value):
    name = normalize_feature_status_text(value)
    name = re.sub(r"\s*[-–:]?\s*(?:לא פעיל(?:ה)?|[\d -]{8,})$", "", name).strip()
    if not name or "@" in name or not re.search(r"[a-zA-Zא-ת]", name) or name.casefold() in {
        "מנהל פרויקט", "מנהל פרוייקט", "project manager",
    }:
        return ""
    # Only whole aliases match. A shared first name or surname is not an identity.
    for canonical, aliases in FEATURE_STATUS_PROJECT_MANAGER_ALIASES.items():
        if name == canonical or name in aliases:
            return canonical
    return name


def canonicalize_feature_status_label(value):
    raw_text = normalize_feature_status_text(value)
    if not raw_text:
        return "לא הוגדר"
    lookup_text = normalize_feature_status_lookup_text(raw_text)
    if "בוצע" in lookup_text and "לא בוצע" not in lookup_text:
        return "בוצע"
    if "טעות" in lookup_text and "מספר" in lookup_text:
        return "טעות במספר"
    if "כפילות" in lookup_text:
        return "כפילות"
    if "לא הוגדר" in lookup_text:
        return "לא הוגדר"
    if "לא הועבר" in lookup_text and "נוסח" in lookup_text:
        return "לא הועבר נוסח"
    if "מבוטל" in lookup_text or "בוטל" in lookup_text:
        return "מבוטל"
    if "ממתין" in lookup_text:
        return "ממתין"
    if "נשלחה" in lookup_text and "הודעה" in lookup_text:
        return "נשלחה הודעה"
    if "נשלח" in lookup_text and "הודעה" in lookup_text:
        return "נשלחה הודעה"
    return raw_text


def resolve_feature_status_value(row, config):
    status_value = (row[config["status_col"] - 1] if len(row) >= config["status_col"] else "").strip()
    if status_value:
        return status_value

    completed_date_col = config.get("completed_date_col")
    if completed_date_col and len(row) >= completed_date_col:
        completed_date_value = (row[completed_date_col - 1] or "").strip()
        if parse_report_date(completed_date_value, config.get("date_order", "mdy")):
            return STATUS_DONE

    return "לא הוגדר"


def feature_status_selected_month(month_value=""):
    raw = str(month_value or "").strip()
    if raw:
        try:
            parsed = datetime.strptime(raw, "%Y-%m")
            return parsed.date().replace(day=1)
        except ValueError as exc:
            raise ValueError("חודש לא תקין") from exc
    now = datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    return now.replace(day=1)


def feature_status_entry_matches(entry, query_text="", query_type="all", status_filter="", project_manager_filter=""):
    normalized_status_filter = canonicalize_feature_status_label(status_filter) if status_filter else ""
    entry_status = canonicalize_feature_status_label(entry.get("status"))
    if normalized_status_filter == "סטטוס אחר":
        if entry_status in FEATURE_STATUS_COUNTER_ORDER:
            return False
    elif normalized_status_filter and entry_status != normalized_status_filter:
        return False
    normalized_manager_filter = canonicalize_feature_status_project_manager(project_manager_filter) if project_manager_filter else ""
    if normalized_manager_filter and canonicalize_feature_status_project_manager(entry.get("project_manager")) != normalized_manager_filter:
        return False

    normalized_query = normalize_feature_status_text(query_text)
    if not normalized_query:
        return True

    if query_type == "customer_id":
        key = normalize_feature_status_customer_id(normalized_query)
        return bool(key) and normalize_feature_status_customer_id(entry.get("customer_id")) == key
    if query_type == "order_id":
        number = str(entry.get("order_id") or "").upper()
        if nimbus_forms.ORDER_NUMBER.fullmatch(normalized_query.upper()) and nimbus_forms.ORDER_NUMBER.fullmatch(number):
            return number == normalized_query.upper()
        key = normalize_feature_status_order_id(normalized_query)
        return bool(key) and normalize_feature_status_order_id(number) == key
    if query_type == "project_manager":
        name = canonicalize_feature_status_project_manager(normalized_query)
        return bool(name) and canonicalize_feature_status_project_manager(entry.get("project_manager")) == name

    text_query = normalized_query.lower()
    customer_query = normalize_feature_status_customer_id(normalized_query)
    order_query = normalize_feature_status_order_id(normalized_query)
    return any(
        text_query in str(entry.get(field_name) or "").lower()
        for field_name in ("business_name", "customer_id", "order_id", "status", "service_label", "project_manager")
    ) or bool(customer_query and customer_query == normalize_feature_status_customer_id(entry.get("customer_id"))) \
        or bool(order_query and order_query == normalize_feature_status_order_id(entry.get("order_id")))


def sort_feature_status_project_managers(managers):
    ordered = []
    seen = set()
    for name in FEATURE_STATUS_PROJECT_MANAGERS_ORDER:
        if name in managers and name not in seen:
            ordered.append(name)
            seen.add(name)
    for name in sorted(managers):
        if name not in seen:
            ordered.append(name)
            seen.add(name)
    return ordered


def feature_status_snapshot(*, allocations=False):
    # Share unfiltered rows across months, filters and exports. Never mutate a published snapshot.
    with FEATURE_STATUS_LOCK:
        cache = FEATURE_STATUS_CACHE.setdefault("allocations" if allocations else "features", {})
        now = time.monotonic()
        if now < cache.get("retry_at", 0):
            if "rows" not in cache:
                raise RuntimeError("Google Sheets quota exceeded")
            return cache["rows"], cache["updated"]
        if now < cache.get("expires", 0):
            return cache["rows"], ""

        if allocations:
            ranges = {CGR_SHEET_NAME: gspread.utils.absolute_range_name(CGR_SHEET_NAME, "A:F")}
        else:
            ranges = {}
            for config in FEATURE_STATUS_SERVICES:
                # Site numbers appear in different columns up to R.
                ranges[config["sheet"]] = gspread.utils.absolute_range_name(config["sheet"], "A:R")
        try:
            client = get_gspread_client()
            client.set_timeout((5, 25))
            response = client.http_client.values_batch_get(SPREADSHEET_ID, list(ranges.values()))
            values = response["valueRanges"]
            if len(values) != len(ranges):
                raise ValueError("Incomplete feature status response")
            rows = {name: result.get("values", []) for name, result in zip(ranges, values)}
        except Exception as exc:
            if not is_google_sheets_quota_error(exc):
                raise
            cache["retry_at"] = time.monotonic() + FEATURE_STATUS_TTL
            if "rows" not in cache:
                raise
            return cache["rows"], cache["updated"]
        cache.update(rows=rows, updated=israel_now().strftime("%d/%m/%Y %H:%M"),
                     expires=time.monotonic() + FEATURE_STATUS_TTL, retry_at=0)
        return rows, ""


def feature_status_sheet_rows(rows, config, *, exact_status=False):
    from services.cancellation_report import clean_agent

    headers = rows[0] if rows else []
    agent_columns = [i for field in ('מת"ל', 'מת״ל', 'מתל', 'מייל מתל', 'מייל מת"ל', 'מייל מת״ל')
                     for i, title in enumerate(headers) if title.strip() == field]
    site = next((i for i, title in enumerate(headers) if title.strip() == "מספר אתר"), None)
    for index, row in enumerate(rows[1:], start=2):
        def cell(field):
            column = config[field] - 1
            return normalize_legacy_hebrew_text(row[column].strip()) if column < len(row) else ""

        agents = [clean_agent(row[i]) for i in agent_columns if i < len(row)]
        agent = next((v for v in agents if v and "@" not in v), None) or next(filter(bool, agents), "")
        yield dict(sales_agent=agent, row=index, sheet=config["sheet"], business_name=cell("business_col"),
                   customer_id=cell("customer_col"), order_id=cell("order_col"),
                   site_number=row[site].strip() if site is not None and site < len(row) else "",
                   project_number=row[3].strip() if len(row) > 3 else "",  # HOT project, column D
                   project_manager=cell("project_manager_col"), notes=cell("notes_col"),
                   status=(cell("status_col") or "לא הוגדר") if exact_status else
                          normalize_legacy_hebrew_text(resolve_feature_status_value(row, config)),
                   date=parse_report_date(cell("date_col"), config["date_order"]))


def merged_feature_status_sources(read_sheet, query_text, project_manager_filter):
    cards, receipts = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        use_nimbus = supabase_ticketing_enabled()
        if use_nimbus:
            orders_job = pool.submit(list, nimbus_reports.orders(_supabase_request))
            receipts_job = pool.submit(list, nimbus_reports.receipts(_supabase_request))
        # SMS is exported to Sheets. Only Forms orders and their receipts supply customer status.
        sheets = {config["key"]: list(feature_status_sheet_rows(read_sheet(config["sheet"]), config))
                  for config in FEATURE_STATUS_SERVICES if config["key"] != "sms"}
        if use_nimbus:
            cards, receipts = orders_job.result(), receipts_job.result()
    monthly_sms = not str(query_text or "").strip() and not project_manager_filter
    manual_sms = any(not r.get("numbercgr") and r["feature_key"].split(":")[0] in nimbus_forms.SMS_SKUS
                     for r in receipts)
    completions = (sms_completions_from_rows(read_sheet(CGR_SHEET_NAME), receipts) if monthly_sms or manual_sms
                   else nimbus_reports.sms_completions(receipts, []))
    nimbus_rows = nimbus_reports.status_rows(cards, receipts, completions)
    available_project_managers = {
        canonicalize_feature_status_project_manager(card.get("project_manager")) for card in cards
    } - {""}

    configs = list(FEATURE_STATUS_SERVICES)
    for sku, key in nimbus_reports.NIMBUS_ONLY.items():
        if nimbus_rows.get(key):
            configs.append({"key": key, "label": nimbus_forms.SKU_FEATURES[sku], "sheet": "Nimbus 360"})
    sources = []
    for config in configs:
        sheet_rows = sheets.get(config["key"], [])
        combined = nimbus_reports.merge_rows(sheet_rows, nimbus_rows[config["key"]])
        if config["key"] == "sms" and monthly_sms:
            # Legacy completed SMS is counted by allocated number, never by a second order row.
            combined = [entry for entry in combined if not (
                canonicalize_feature_status_label(entry["status"]) == STATUS_DONE
                and not entry.get("sms_receipt")
            )]
            combined.extend(dict(item, sheet=CGR_SHEET_NAME, status=STATUS_DONE, customer_id="",
                                 order_id="", project_manager="") for item in completions if not item.get("order_id"))

        sources.append((config, combined))
    return sources, available_project_managers


def build_feature_status_dashboard(month_value="", query_text="", query_type="all", status_filter="", project_manager_filter="", *, sheet_month=False, include_notes=False):
    selected_month = feature_status_selected_month(month_value)
    all_months = bool(str(query_text or "").strip()) and query_type in {"all", "customer_id", "order_id"}
    stale_since = ""
    if sheet_month:
        snapshot, stale_since = feature_status_snapshot()

        def read_sheet(name):
            nonlocal stale_since
            if name == CGR_SHEET_NAME:
                allocations, stale = feature_status_snapshot(allocations=True)
                stale_since = stale_since or stale
                return allocations[name]
            return snapshot[name]
    else:
        spreadsheet = get_gspread_client().open_by_key(SPREADSHEET_ID)

        def read_sheet(name):
            return spreadsheet.worksheet(name).get_all_values()

    services = []
    all_entries = []
    query_scope_entries = []
    available_statuses = set()
    sheet_month = sheet_month and not all_months
    if sheet_month:
        available_project_managers = set()
        sources = ((config, feature_status_sheet_rows(read_sheet(config["sheet"]), config, exact_status=True))
                   for config in FEATURE_STATUS_SERVICES)
    else:
        sources, available_project_managers = merged_feature_status_sources(read_sheet, query_text, project_manager_filter)

    for config, combined in sources:
        entries = []
        for source in combined:
            entry_date = source["date"]
            if not all_months and (not entry_date or entry_date.replace(day=1) != selected_month):
                continue
            row_index = source["row"]
            source_sheet = source["sheet"]
            status_value = source["status"]
            business_name = source["business_name"]
            customer_id = source["customer_id"]
            order_id = source["order_id"]
            project_manager = source["project_manager"]
            canonical_project_manager = canonicalize_feature_status_project_manager(project_manager)
            canonical_status = canonicalize_feature_status_label(status_value)
            display_status = canonical_status if canonical_status in set(FEATURE_STATUS_COUNTER_ORDER) | {"לא הוגדר"} else status_value

            entry = {
                "row": row_index,
                "business_name": business_name,
                "customer_id": customer_id,
                "order_id": order_id,
                "project_number": source.get("project_number", ""),
                "site_number": source.get("site_number", ""),
                "sales_agent": source.get("sales_agent", ""),
                "notes": source.get("notes", "") if include_notes else "",
                "project_manager": canonical_project_manager or project_manager,
                "project_manager_raw": project_manager,
                "status": status_value if sheet_month else display_status,
                "status_raw": status_value,
                "status_category": canonical_status,
                "date": entry_date.strftime("%Y-%m-%d") if entry_date else "",
                "date_display": entry_date.strftime("%d/%m/%Y") if entry_date else "",
                "service_key": config["key"],
                "service_label": normalize_legacy_hebrew_text(config["label"]),
                "sheet": normalize_legacy_hebrew_text(source_sheet),
            }
            available_statuses.add(canonical_status)
            if canonical_project_manager:
                available_project_managers.add(canonical_project_manager)
            if not feature_status_entry_matches(
                entry,
                query_text=query_text,
                query_type=query_type,
                status_filter="",
                project_manager_filter=project_manager_filter,
            ):
                continue
            query_scope_entries.append(entry)
            if not feature_status_entry_matches(
                entry,
                query_text="",
                query_type="all",
                status_filter=status_filter,
                project_manager_filter="",
            ):
                continue
            entries.append(entry)
            all_entries.append(entry)

        if sheet_month:
            entries.sort(key=lambda entry: (entry["date"], entry["row"]), reverse=True)
        # Allocation domains supply SMS counters, not customer feature cards.
        visible_entries = [
            entry for entry in entries
            if not (config["key"] == "sms" and entry["sheet"] == CGR_SHEET_NAME)
        ]
        services.append({
            "key": config["key"],
            "label": config["label"],
            "sheet": " / ".join(dict.fromkeys(entry["sheet"] for entry in visible_entries)) or normalize_legacy_hebrew_text(config["sheet"]),
            "found": bool(entries),
            "entry_count": len(entries),
            "done_count": len([entry for entry in entries if entry.get("status_category") == "בוצע"]),
            "waiting_count": len([entry for entry in entries if entry.get("status_category") == "ממתין"]),
            "entries": visible_entries,
        })

    all_entries.sort(key=lambda item: (item.get("date") or "", item.get("service_label") or "", item.get("business_name") or ""), reverse=True)
    services = sorted(services, key=lambda item: (-item["entry_count"], item["label"]))
    total_entries = len(all_entries)
    done_count = len([entry for entry in all_entries if entry.get("status_category") == "בוצע"])
    waiting_count = len([entry for entry in all_entries if entry.get("status_category") == "ממתין"])
    other_count = total_entries - done_count - waiting_count
    status_counts = {status_name: 0 for status_name in FEATURE_STATUS_COUNTER_ORDER}
    status_counts["סטטוס אחר"] = 0
    for entry in query_scope_entries:
        status_name = canonicalize_feature_status_label(entry.get("status"))
        if status_name in status_counts:
            status_counts[status_name] += 1
        else:
            status_counts["סטטוס אחר"] += 1

    visible_entries = [
        entry for entry in all_entries
        if not (entry["service_key"] == "sms" and entry["sheet"] == CGR_SHEET_NAME)
    ]

    return normalize_legacy_hebrew_data({
        "month": selected_month.strftime("%Y-%m"),
        "month_display": "כל החודשים" if all_months else selected_month.strftime("%m/%Y"),
        "all_months": all_months,
        "stale_since": stale_since,
        "query": str(query_text or "").strip(),
        "query_type": query_type if query_type in {"all", "customer_id", "order_id", "project_manager"} else "all",
        "status_filter": str(status_filter or "").strip(),
        "project_manager_filter": str(project_manager_filter or "").strip(),
        "services": services,
        "entries": visible_entries,
        "visible_entry_count": len(visible_entries),
        "available_statuses": sorted(available_statuses),
        "available_project_managers": sort_feature_status_project_managers(available_project_managers),
        "status_counts": [{"label": label, "count": status_counts.get(label, 0)} for label in FEATURE_STATUS_COUNTER_ORDER + ["סטטוס אחר"]],
        "summary": {
            "total_entries": total_entries,
            "done_count": done_count,
            "waiting_count": waiting_count,
            "other_count": other_count,
            "services_count": len([service for service in services if service["entry_count"] > 0]),
        },
    })


def build_feature_status_export_rows(entries):
    rows = []
    for entry in entries or []:
        rows.append([
            entry.get("service_label") or "-",
            entry.get("business_name") or "-",
            entry.get("status") or entry.get("status_category") or "לא הוגדר",
            entry.get("order_id") or "-",
            entry.get("customer_id") or "-",
            entry.get("project_manager") or entry.get("project_manager_raw") or "-",
            entry.get("date_display") or entry.get("date") or "-",
            entry.get("site_number") or "",
            entry.get("sales_agent") or "",
            entry.get("notes") or "",
        ])
    return rows


def collapse_feature_status_entries(entries):
    if not entries:
        return []

    filtered = []
    for entry in entries:
        status_value = (entry.get("status") or "").strip()
        if status_value == "כפילות":
            continue
        filtered.append({
            "business_name": (entry.get("business_name") or "").strip(),
            "customer_id": (entry.get("customer_id") or "").strip(),
            "status": status_value or "לא הוגדר",
        })

    source_entries = filtered or [{
        "business_name": (entries[0].get("business_name") or "").strip() if entries else "",
        "customer_id": (entries[0].get("customer_id") or "").strip() if entries else "",
        "status": "לא הוגדר",
    }]
    statuses = [entry["status"] for entry in source_entries]

    if "בוצע" in statuses:
        final_status = "בוצע"
    else:
        final_status = next((status for status in statuses if status != "לא הוגדר"), "לא הוגדר")

    primary_entry = next(
        (entry for entry in source_entries if entry["status"] == final_status),
        source_entries[0],
    )
    return [{
        "business_name": primary_entry["business_name"],
        "customer_id": primary_entry["customer_id"],
        "status": final_status,
    }]


def lookup_feature_status_by_customer_id(customer_id):
    normalized_customer_id = normalize_feature_status_customer_id(customer_id)
    if not normalized_customer_id:
        raise ValueError("יש להזין מספר ח.פ של העסק")

    dashboard = build_feature_status_dashboard(query_text=normalized_customer_id, query_type="customer_id")
    services = []
    business_names = list(dict.fromkeys(entry["business_name"] for entry in dashboard["entries"]
                                        if entry["business_name"]))
    by_key = {service["key"]: service for service in dashboard["services"]}
    ordered_keys = [config["key"] for config in FEATURE_STATUS_SERVICES]
    ordered_keys.extend(key for key in by_key if key not in ordered_keys)
    for key in ordered_keys:
        service = by_key[key]
        entries = collapse_feature_status_entries(service["entries"])
        services.append({**service, "found": bool(entries), "entry_count": len(entries), "entries": entries})

    found_count = len([service for service in services if service["found"]])
    return {
        "customer_id": normalized_customer_id,
        "business_names": business_names,
        "services": services,
        "found_count": found_count,
        "missing_count": len(services) - found_count,
    }


def get_pdf_font_name(weight="regular", script="hebrew"):
    cache_key = f"{script}:{weight}"
    cached_name = PDF_FONT_NAMES.get(cache_key)
    if cached_name:
        return cached_name

    font_alias = f"AppPdfFont{script.title().replace('_', '')}{weight.title().replace('_', '')}"
    font_paths = PDF_FONT_CANDIDATES.get(script, {}).get(weight, [])

    for font_path in font_paths:
        if not font_path or not os.path.exists(font_path):
            continue
        try:
            pdfmetrics.registerFont(TTFont(font_alias, font_path))
            PDF_FONT_NAMES[cache_key] = font_alias
            return font_alias
        except Exception:
            continue

    fallback = {
        "regular": "Helvetica",
        "bold": "Helvetica-Bold",
        "extra_bold": "Helvetica-Bold",
    }.get(weight, "Helvetica")
    PDF_FONT_NAMES[cache_key] = fallback
    return fallback


def format_rtl_pdf_text(value):
    text = str(value or "").replace("\r\n", "\n").strip()
    if not text:
        return "-"
    if not HEBREW_TEXT_RE.search(text):
        return text

    return "\n".join(get_display(line) for line in text.split("\n"))


def pdf_paragraph(value, style, rtl=False, latin_font_name=None, hebrew_font_name=None):
    text = format_rtl_pdf_text(value) if rtl else str(value or "-").replace("\r\n", "\n").strip() or "-"
    markup = xml_escape(text)
    paragraph_style = style
    if latin_font_name and hebrew_font_name:
        paragraph_style = ParagraphStyle(
            f"{style.name}{latin_font_name}",
            parent=style,
            fontName=latin_font_name,
        )
        # The bundled Hebrew font has no Latin letters or digits.
        markup = HEBREW_TEXT_RE.sub(
            lambda match: f'<font name="{hebrew_font_name}">{match[0]}</font>',
            markup,
        )
    return Paragraph(markup.replace("\n", "<br/>"), paragraph_style)


def build_pdf_buffer(title, metadata_rows, headers, rows, rtl_columns=None, emphasis_columns=None,
                     emphasis_meta_labels=None, *, pagesize=A4, column_widths=None):
    rtl_columns = set(rtl_columns or [])
    emphasis_columns = set(emphasis_columns or [])
    emphasis_meta_labels = {str(label) for label in (emphasis_meta_labels or [])}
    buffer = io.BytesIO()
    latin_bold_font = get_pdf_font_name("bold", "latin")
    latin_extra_bold_font = get_pdf_font_name("extra_bold", "latin")
    hebrew_bold_font = get_pdf_font_name("bold", "hebrew")
    hebrew_extra_bold_font = get_pdf_font_name("extra_bold", "hebrew")
    styles = getSampleStyleSheet()
    normal_style = styles.get("Normal") if hasattr(styles, "get") else None
    heading_style = styles.get("Heading1", normal_style) if hasattr(styles, "get") else normal_style
    body_style = styles.get("BodyText", normal_style) if hasattr(styles, "get") else normal_style
    title_style = ParagraphStyle(
        "PdfTitle",
        parent=heading_style,
        fontName=hebrew_extra_bold_font,
        fontSize=19,
        leading=23,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#0f2f57"),
        spaceAfter=10,
    )
    meta_label_style = ParagraphStyle(
        "PdfMetaLabel",
        parent=body_style,
        fontName=latin_bold_font,
        fontSize=11,
        leading=14,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#233f65"),
    )
    meta_value_style = ParagraphStyle(
        "PdfMetaValue",
        parent=body_style,
        fontName=latin_bold_font,
        fontSize=11,
        leading=14,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#0f172a"),
    )
    meta_value_emphasis_style = ParagraphStyle(
        "PdfMetaValueEmphasis",
        parent=meta_value_style,
        fontName=latin_extra_bold_font,
        fontSize=12,
        leading=15,
        textColor=colors.HexColor("#0b1f3a"),
    )
    header_style = ParagraphStyle(
        "PdfHeader",
        parent=body_style,
        fontName=latin_extra_bold_font,
        fontSize=11,
        leading=13,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    cell_style = ParagraphStyle(
        "PdfCell",
        parent=body_style,
        fontName=latin_bold_font,
        fontSize=10,
        leading=12,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#111827"),
    )
    emphasis_cell_style = ParagraphStyle(
        "PdfCellEmphasis",
        parent=cell_style,
        fontName=latin_extra_bold_font,
        fontSize=11,
        leading=13,
        textColor=colors.HexColor("#0b1f3a"),
    )

    doc = SimpleDocTemplate(
        buffer,
        pagesize=pagesize,
        rightMargin=14 * mm,
        leftMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )

    story = [pdf_paragraph(title, title_style, rtl=True, latin_font_name=latin_extra_bold_font, hebrew_font_name=hebrew_extra_bold_font)]
    for label, value in metadata_rows:
        value_style = meta_value_emphasis_style if str(label) in emphasis_meta_labels else meta_value_style
        story.append(
            Table(
                [[
                    pdf_paragraph(label, meta_label_style, rtl=True, latin_font_name=latin_bold_font, hebrew_font_name=hebrew_bold_font),
                    pdf_paragraph(value, value_style, rtl=True, latin_font_name=latin_extra_bold_font if str(label) in emphasis_meta_labels else latin_bold_font, hebrew_font_name=hebrew_extra_bold_font if str(label) in emphasis_meta_labels else hebrew_bold_font),
                ]],
                colWidths=[40 * mm, 130 * mm],
                hAlign="RIGHT",
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]),
            )
        )
    story.append(Spacer(1, 10))

    table_data = [[
        pdf_paragraph(header, header_style, rtl=True, latin_font_name=latin_extra_bold_font, hebrew_font_name=hebrew_extra_bold_font)
        for header in headers
    ]]
    for row in rows:
        table_data.append([
            pdf_paragraph(
                value,
                emphasis_cell_style if index in emphasis_columns else cell_style,
                rtl=index in rtl_columns,
                latin_font_name=latin_extra_bold_font if index in emphasis_columns else latin_bold_font,
                hebrew_font_name=hebrew_extra_bold_font if index in emphasis_columns else hebrew_bold_font,
            )
            for index, value in enumerate(row)
        ])

    table = Table(table_data, colWidths=column_widths, repeatRows=1, hAlign="RIGHT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4f91")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.65, colors.HexColor("#c7d4e6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fbff")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(table)
    doc.build(story)
    buffer.seek(0)
    return buffer


def build_ticket_board_export_rows(report):
    rows = []
    for index, ticket in enumerate(report["tickets"], start=1):
        details = ticket.get("details") or {}
        if (ticket.get("board_slug") or "").strip().lower() == "support":
            reference_value = details.get("business_name") or ticket.get("service_type") or ""
            secondary_value = details.get("service_address") or ""
        elif (ticket.get("board_slug") or "").strip().lower() == "hot-kiryot":
            reference_value = details.get("call_number") or ""
            secondary_value = details.get("customer_name") or ""
        else:
            reference_value = details.get("terminal_number") or ""
            secondary_value = details.get("address") or ""
        rows.append({
            "counter": index,
            "reference": reference_value,
            "secondary": secondary_value,
        })
    return rows


def ticket_board_export_config(board_slug):
    normalized_board = (board_slug or "").strip().lower()
    if normalized_board == "hot-kiryot":
        return {
            "headers": ["#", "מספר קריאה", "שם לקוח"],
            "csv_fields": ["counter", "call_number", "customer_name"],
            "row_mapper": lambda row: {
                "counter": row["counter"],
                "call_number": row["reference"],
                "customer_name": row["secondary"],
            },
            "pdf_row_mapper": lambda row: [row["counter"], row["reference"], row["secondary"]],
            "rtl_columns": {1, 2},
        }
    if normalized_board == "support":
        return {
            "headers": ["#", "Business", "Address"],
            "csv_fields": ["counter", "business_name", "address"],
            "row_mapper": lambda row: {
                "counter": row["counter"],
                "business_name": row["reference"],
                "address": row["secondary"],
            },
            "pdf_row_mapper": lambda row: [row["counter"], row["reference"], row["secondary"]],
            "rtl_columns": {2},
        }
    return {
        "headers": ["#", "Terminal Number", "Address"],
        "csv_fields": ["counter", "terminal_number", "address"],
        "row_mapper": lambda row: {
            "counter": row["counter"],
            "terminal_number": row["reference"],
            "address": row["secondary"],
        },
        "pdf_row_mapper": lambda row: [row["counter"], row["reference"], row["secondary"]],
        "rtl_columns": {2},
    }


def build_features_export_rows(report):
    rows = []
    for service in report.get("services", []):
        rows.append([service.get("label") or "", report.get("month_display") or "", service.get("count") or 0])
        for child in service.get("children") or []:
            rows.append([f"{service.get('label') or ''} - {child.get('label') or ''}", report.get("month_display") or "", child.get("count") or 0])
    rows.append(["Total", report.get("month_display") or "", report.get("total") or 0])
    return rows


# ================= ROOT =================
@app.route("/")
def root():
    return redirect(url_for("login"))


# ================= LOGIN =================
@app.route("/login", methods=["GET", "POST"])
def login():

    # If already logged in ג†’ go to home
    if session.get("logged_in"):
        return redirect(url_for("home"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password")

        auth = authenticate_login(username, password)
        if auth:
            session["logged_in"] = True
            session["username"] = auth["username"]
            session["role"] = auth["role"]
            session["allowed_pages"] = [*auth["allowed_pages"], EXPLICIT_PORTAL_PERMISSION_TOKEN]
            session["access_level"] = auth.get("access_level") or ACCESS_LEVEL_READ_WRITE
            session["landing_page"] = auth.get("landing_page") or ""
            session["full_name"] = auth.get("full_name") or ""
            profile = get_user_profile_by_email(auth["username"])
            session["profile_id"] = profile["id"] if profile else None
            if profile:
                _supabase_request(
                    "PATCH",
                    supabase_users_table_name(),
                    params={"id": f"eq.{profile['id']}"},
                    json_body={"last_login_at": datetime.now(timezone.utc).isoformat()},
                    prefer="return=minimal",
                )
            return redirect(first_allowed_route())

        return render_template("login.html", error="Invalid username or password")

    return render_template("login.html")


@app.route("/login/request-registration", methods=["POST"])
def login_request_registration():
    payload = request.get_json(silent=True) or request.form or {}
    email = (payload.get("email") or "").strip().lower()
    full_name = (payload.get("full_name") or "").strip()
    organization = (payload.get("organization") or "").strip()

    if not email:
        return jsonify({"ok": False, "message": "Email is required"}), 400
    if not full_name:
        return jsonify({"ok": False, "message": "Full name is required"}), 400
    if not email_address_is_valid(email):
        return jsonify({"ok": False, "message": "Please enter a valid email address"}), 400
    if not organization:
        return jsonify({"ok": False, "message": "Please choose an organization"}), 400
    if organization not in LOGIN_REGISTRATION_ORGANIZATIONS:
        return jsonify({"ok": False, "message": "Selected organization is not valid"}), 400

    account = find_login_account_by_email(email)
    if account.get("profile") or account.get("auth_user"):
        return jsonify({
            "ok": False,
            "account_exists": True,
            "message": "Account already exists. Please use Forgot password.",
        }), 400

    try:
        send_registration_request_email(email, full_name=full_name, organization=organization)
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({
        "ok": True,
        "message": "Registration request delivered",
    })


@app.route("/login/forgot-password/check", methods=["POST"])
def login_forgot_password_check():
    payload = request.get_json(silent=True) or request.form or {}
    email = (payload.get("email") or "").strip().lower()

    if not email:
        return jsonify({"ok": False, "message": "Email is required"}), 400
    if not email_address_is_valid(email):
        return jsonify({"ok": False, "message": "Please enter a valid email address"}), 400

    account = find_login_account_by_email(email)
    if not (account.get("profile") or account.get("auth_user")):
        return jsonify({"ok": False, "message": "No account found for this email"}), 404

    return jsonify({"ok": True, "message": "Email found. You can set a new password now."})


@app.route("/login/forgot-password/reset", methods=["POST"])
def login_forgot_password_reset():
    payload = request.get_json(silent=True) or request.form or {}
    email = (payload.get("email") or "").strip().lower()
    password = payload.get("password") or ""
    confirm_password = payload.get("confirm_password") or ""

    if not email:
        return jsonify({"ok": False, "message": "Email is required"}), 400
    if not email_address_is_valid(email):
        return jsonify({"ok": False, "message": "Please enter a valid email address"}), 400
    if not password:
        return jsonify({"ok": False, "message": "New password is required"}), 400
    if password != confirm_password:
        return jsonify({"ok": False, "message": "Passwords do not match"}), 400
    if not user_password_is_valid(password):
        return jsonify({
            "ok": False,
            "message": f"Password must be at least {USER_PASSWORD_MIN_LENGTH} characters long and include one capital letter and one digit",
        }), 400

    try:
        reset_login_account_password(email, password)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 404
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({"ok": True, "message": f"Password updated successfully for {email}. You can sign in now."})


# ================= HOME =================
@app.route("/home")
def home():

    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not can_access_home_dashboard():
        return redirect(first_allowed_route())

    register_service_activity("dashboard")
    return render_template("home.html", current_user=session.get("username", ""), show_user_management_card=support_user_can_manage_users())


@app.before_request
def enforce_nimbus_technician():
    if not session.get("logged_in") or not request.path.startswith("/nimbus-360-central"):
        return None
    # Re-read the managed account so changes apply to existing login sessions too.
    try:
        profile_id = session.get("profile_id")
        profile = (get_user_profile_by_id(profile_id) if profile_id
                   else get_user_profile_by_email(session.get("username")))
        if not profile:
            if profile_id:
                return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
            return None
        if not profile["active"] or ("nimbus_360" not in profile["allowed_pages"] and not current_user_is_root_admin()):
            return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
        g.nimbus_technician = profile.get("nimbus_technician", "")
        if profile.get("access_level") in (ACCESS_LEVEL_READ_ONLY, ACCESS_LEVEL_READ_WRITE):
            if session.get("access_level") != profile["access_level"]:
                session["access_level"] = profile["access_level"]
        number = (request.view_args or {}).get("order_number")
        if not g.nimbus_technician or not number:
            return None
        card = get_nimbus_customer_card(number) if nimbus_forms.ORDER_NUMBER.fullmatch(number) else None
        if not card or (card.get("technician_name") or "").strip() != g.nimbus_technician:
            return api_error("ההזמנה לא נמצאה", 404, "order_not_found")
        if request.method == "PATCH":
            payload = request.get_json(silent=True)
            if isinstance(payload, dict) and payload.get("order_id") and payload["order_id"] != card.get("order_id"):
                return api_error("ההזמנה לא נמצאה", 404, "order_not_found")
        g.nimbus_checked_card = card
    except (requests.RequestException, RuntimeError, ValueError, KeyError, TypeError, AttributeError,
            nimbus_forms.FormsConfigurationError, nimbus_forms.FormsResponseError) as exc:
        app.logger.warning("Nimbus access check failed (%s)", type(exc).__name__)
        return api_error("לא ניתן לבדוק את הרשאות Nimbus 360 כרגע", 503, "access_unavailable")


@app.get("/nimbus-360-central")
def nimbus_360_central():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    can_edit_domain = nimbus_order_inbox.enabled() and current_user_can_write()
    return render_template("nimbus_360.html", can_edit_domain=can_edit_domain,
                           nimbus_technician=g.get("nimbus_technician", ""))


@app.post("/api/nimbus-360/forms/orders")
def nimbus_360_receive_orders():
    token = os.getenv("NIMBUS_360_PUSH_TOKEN", "").strip()
    authorization = request.headers.get("Authorization", "")
    if not token or not secrets.compare_digest(authorization.encode("utf-8"), f"Bearer {token}".encode("utf-8")):
        return jsonify({"ok": False, "message": "Unauthorized"}), 401
    if not request.is_json:
        return jsonify({"ok": False, "message": "Expected application/json"}), 415
    if (request.content_length or 0) > nimbus_forms.MAX_RESPONSE_BYTES:
        return jsonify({"ok": False, "message": "Request body too large"}), 413
    body = request.stream.read(nimbus_forms.MAX_RESPONSE_BYTES + 1)
    if len(body) > nimbus_forms.MAX_RESPONSE_BYTES:
        return jsonify({"ok": False, "message": "Request body too large"}), 413
    try:
        snapshots = nimbus_order_inbox.prepare_batch(json.loads(body))
    except (ValueError, RecursionError):
        return jsonify({"ok": False, "message": "Expected 1 to 50 valid order snapshots with order IDs and revisions"}), 400
    if not supabase_ticketing_enabled():
        return jsonify({"ok": False, "message": "Nimbus 360 storage unavailable"}), 503
    try:
        applied = nimbus_order_inbox.save(_supabase_request, snapshots)
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        app.logger.warning("Nimbus order webhook storage failed: %s", type(exc).__name__)
        return jsonify({"ok": False, "message": "Nimbus 360 storage unavailable"}), 503
    return jsonify({"ok": True, "received": len(snapshots), "applied": applied})


def get_nimbus_customer_card(order_number):
    checked = g.get("nimbus_checked_card")
    if checked and checked.get("order_number") == order_number and request.method != "PATCH":
        return checked
    if nimbus_order_inbox.enabled():
        return nimbus_order_inbox.find(_supabase_request, order_number, single=True)
    return nimbus_forms.get_customer_card(order_number)


STUDIO_STATUS_CACHE = {}
CARD_CANCELLATIONS_CACHE = {}
CANCELLATION_SKUS = {
    BOT_SHEET_NAME: nimbus_features.SERVICES["bot"],
    HUMAN_SERVICE_SHEET_NAME: nimbus_features.SERVICES["human"],
    F2M_SHEET_NAME: nimbus_features.SERVICES["f2m"],
    RECORDING_STORAGE_SHEET_NAME: nimbus_features.SERVICES["storage"],
    RECORDING_OPENING_SHEET_NAME: nimbus_features.SERVICES["recording"],
    "- אולפן": nimbus_features.SERVICES["recording"],
    "שלוחות מוקלטות": nimbus_features.SERVICES["call_recording"],
    SHEET_NAME: nimbus_forms.SMS_SKUS,
}


def customer_cancellations(card):
    from services.cancellation_report import card_cancellations

    if not card or not any(not item.get("completed") and nimbus_forms.sku_key(item) in skus
                           for item in card.get("features") or [] for skus in CANCELLATION_SKUS.values()):
        return {}
    try:
        rows = cache_get(CARD_CANCELLATIONS_CACHE)
        if rows is None:
            book = get_gspread_client().open_by_key(SPREADSHEET_ID)
            rows = book.worksheet("ביטולים").get("C:H")
            result = card_cancellations(card, rows, CANCELLATION_SKUS)
            cache_set(CARD_CANCELLATIONS_CACHE, rows, 30)
            return result
        return card_cancellations(card, rows, CANCELLATION_SKUS)
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError, ValueError) as exc:
        app.logger.warning("Card cancellations unavailable: %s", type(exc).__name__)
        return {}


def customer_studio_status(card):
    if not card or not any(nimbus_forms.recording_export_sku(item) and not item.get("completed")
                           for item in card.get("features") or []):
        return ""
    try:
        rows = cache_get(STUDIO_STATUS_CACHE)
        if rows is None:
            book = get_gspread_client().open_by_key(SPREADSHEET_ID)
            data = book.worksheet(RECORDING_OPENING_SHEET_NAME).get("B:I")
            if not data or len(data[0]) < 8 or data[0][3].strip() != "מס הזמנה נימבוס" or data[0][7].strip() != "סטטוס":
                raise RuntimeError("Unexpected studio headers")
            rows = cache_set(STUDIO_STATUS_CACHE, data[1:], 30)
        return nimbus_recording_sync.studio_status(card, rows)
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError, ValueError) as exc:
        app.logger.warning("Studio status unavailable: %s", type(exc).__name__)
        return "סטטוס אולפן לא זמין"


def local_pbx_enabled():
    return (os.name == "nt" and not os.getenv("VERCEL")
            and request.remote_addr in {"127.0.0.1", "::1"}
            and request.host.partition(":")[0] in {"localhost", "127.0.0.1"})


def shared_pbx_enabled():
    return bool(os.getenv("NIMBUS_PBX_KEY"))


def pbx_request(method, path, **kwargs):
    try:
        return _supabase_request(method, path, **kwargs)
    except (requests.RequestException, RuntimeError) as exc:
        app.logger.warning("PBX storage failed for %s (%s)", path, type(exc).__name__)
        raise RuntimeError("PBX storage unavailable") from None


def load_pbx(order_number):
    if shared_pbx_enabled():
        return nimbus_pbx.shared_load(pbx_request, order_number)
    return nimbus_pbx.load(order_number)


@app.post("/api/nimbus-pbx/setup")
def receive_pbx_setup():
    if not shared_pbx_enabled():
        return jsonify(ok=False), 503
    auth = request.headers.get("Authorization", "")
    if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", auth):
        return jsonify(ok=False), 403
    if not request.is_json or not 0 < (request.content_length or 0) <= 65536:
        return jsonify(ok=False), 400
    data = request.get_json(silent=True)
    if not nimbus_pbx.valid_setup(data):
        return jsonify(ok=False), 400
    try:
        devices = pbx_request("GET", "nimbus_pbx_devices", params={
            "token_hash": "eq." + hashlib.sha256(auth[7:].encode()).hexdigest(),
            "enabled": "is.true", "select": "technician", "limit": 1,
        }).json()
        if not devices or devices[0]["technician"] != data["created_by"]:
            return jsonify(ok=False), 403
        if not nimbus_pbx.store(pbx_request, data):
            return jsonify(ok=False), 409
    except (OSError, RuntimeError, KeyError, ValueError, TypeError):
        return jsonify(ok=False), 503
    return jsonify(ok=True, run_id=data["run_id"]), 200, {"Cache-Control": "no-store"}


def may_view_pbx_extension():
    return session.get("logged_in") and user_can_access_page("nimbus_360")


def may_view_pbx_passwords():
    return may_view_pbx_extension() and current_user_can_write() and user_can_access_page("home")


@app.post("/nimbus-360-central/customer/<order_number>/pbx/password")
def nimbus_pbx_password(order_number):
    if not (shared_pbx_enabled() or local_pbx_enabled()) or not nimbus_forms.ORDER_NUMBER.fullmatch(order_number):
        return jsonify(ok=False), 404
    if (not may_view_pbx_extension()
            or request.headers.get("Origin") != request.host_url.rstrip("/") or not request.is_json):
        return jsonify(ok=False), 403
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("target"), str):
        return jsonify(ok=False), 400
    target = payload["target"]
    if target in ("installer", "cdruser"):
        if not may_view_pbx_passwords():
            return jsonify(ok=False), 403
    elif not re.fullmatch(r"[0-9]{1,12}", target):
        return jsonify(ok=False), 400
    try:
        record = load_pbx(order_number)
        if not record or record["run_id"] != payload.get("run_id"):
            return jsonify(ok=False), 409
        if target == "installer":
            lines = record["extensions"]
            if not lines or not all(lines.values()):
                return jsonify(ok=False, error="missing_password"), 422
            return jsonify(ok=True, extensions=lines), 200, {"Cache-Control": "private, no-store"}
        password = record["password"] if target == "cdruser" else record["extensions"].get(target)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return jsonify(ok=False), 503
    if not password:
        return jsonify(ok=False), 404
    return jsonify(ok=True, password=password), 200, {"Cache-Control": "private, no-store"}


def manual_pbx_creator():
    return (session.get("full_name") or session.get("username") or "").strip()


@app.patch("/nimbus-360-central/customer/<order_number>/business")
@app.post("/nimbus-360-central/customer/<order_number>/pbx/manual")
def nimbus_customer_edit(order_number):
    if not (session.get("logged_in") and user_can_access_page("nimbus_360") and current_user_can_write()
            and request.headers.get("Origin") == request.host_url.rstrip("/")):
        return api_error("אין הרשאה לעריכת הכרטיס", 403, "access_denied")
    manual = request.method == "POST"
    if not nimbus_order_inbox.enabled() or (manual and not shared_pbx_enabled()):
        return api_error("השמירה בשרת אינה זמינה כרגע", 503, "storage_unavailable")
    data = request.get_json(silent=True)
    if (not nimbus_forms.ORDER_NUMBER.fullmatch(order_number) or not isinstance(data, dict)
            or not isinstance(data.get("order_id"), str) or (request.content_length or 0) > 65536):
        return api_error("נתוני הזמנה לא תקינים", 400, "invalid_order")
    try:
        order_id = str(UUID(data["order_id"]))
    except ValueError:
        return api_error("מזהה הזמנה לא תקין", 400, "invalid_order")
    try:
        if manual:
            record = nimbus_pbx.manual_setup(order_number, data, manual_pbx_creator(), israel_now())
        else:
            changes = nimbus_order_inbox.business_changes(data.get("changes"))
            previous = data.get("previous")
            if not isinstance(previous, dict) or not changes.keys() <= previous.keys():
                raise ValueError("יש לרענן את הכרטיס לפני העריכה")
    except ValueError as exc:
        message = "יש לבדוק את פרטי המרכזייה, תאריך ההקמה ומספרי השלוחות" if manual else str(exc)
        return api_error(message, 400, "invalid_fields")
    try:
        technician = g.get("nimbus_technician") or None
        if manual:
            saved = nimbus_pbx.store(pbx_request, record, manual_order_id=order_id, technician=technician)
        else:
            saved = _supabase_request("POST", "rpc/nimbus_edit_business", json_body={
                "p_order": order_number, "p_id": order_id, "p_technician": technician,
                "p_changes": changes, "p_previous": {k: previous[k] for k in changes},
            }).json() is True
    except (RuntimeError, requests.RequestException, ValueError, KeyError, TypeError):
        return api_error("לא ניתן לאמת את השמירה כרגע. יש לרענן את הכרטיס", 502, "save_failed")
    if not saved:
        message = ("כבר קיימת מרכזייה או שהדומיין אינו תואם להזמנה. יש לרענן את הכרטיס" if manual
                   else "פרטי ההזמנה השתנו. יש לרענן את הכרטיס")
        return api_error(message, 409, "order_changed")
    return jsonify(ok=True), 200, {"Cache-Control": "no-store"}


@app.get("/nimbus-360-central/customer/<order_number>")
def nimbus_360_customer(order_number):
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    card = error = retry_after = None
    status = 200
    if nimbus_forms.ORDER_NUMBER.fullmatch(order_number):
        try:
            card = get_nimbus_customer_card(order_number)
        except nimbus_forms.FormsConfigurationError:
            error, status = "החיבור ל־Nimbus Forms טרם הוגדר", 503
        except nimbus_forms.FormsRateLimitError as exc:
            error, status = "Nimbus Forms עמוס כרגע. נסה/י שוב בעוד רגע.", 429
            retry_after = exc.retry_after
        except (requests.RequestException, nimbus_forms.FormsResponseError, RuntimeError) as exc:
            detail = str(exc) if isinstance(exc, nimbus_forms.FormsResponseError) else type(exc).__name__
            app.logger.warning("Nimbus Forms customer request failed: %s", detail)
            error, status = "לא ניתן לטעון את כרטיס הלקוח כרגע", 502

    if card is None and error is None:
        error, status = "לא נמצאה הזמנה עבור כרטיס הלקוח", 404

    headers = {"Cache-Control": "no-store"}
    if retry_after:
        headers["Retry-After"] = retry_after
    domain_edit_url = ""
    pbx = None
    pbx_enabled = bool(card and (shared_pbx_enabled() or local_pbx_enabled()))
    pbx_error = False
    if pbx_enabled:
        try:
            pbx = nimbus_pbx.overview(load_pbx(order_number))
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            pbx_error = True
    if card is not None and nimbus_order_inbox.enabled() and current_user_can_write():
        domain_edit_url = url_for("nimbus_360_customer_domain", order_number=order_number)
    return render_template(
        "nimbus_360_customer.html", card=card, error=error, domain_edit_url=domain_edit_url,
        pbx=pbx, pbx_enabled=pbx_enabled, pbx_error=pbx_error, pbx_can_reveal=may_view_pbx_passwords(),
        pbx_can_view_extension=may_view_pbx_extension(),
        pbx_can_create=bool(domain_edit_url and shared_pbx_enabled() and card.get("order_id")),
        centrex_licenses=nimbus_forms.centrex_licenses(card) if card and not pbx else 0,
        pbx_creator=manual_pbx_creator(),
        business_previous={key: card.get(key) for key in (
            "phone_range", "phone_range_start", "discrete_phone_numbers", "contact_name", "phone"
        )} if card and domain_edit_url else {},
        studio_status=customer_studio_status(card),
        cancellations=customer_cancellations(card),
        missing_project=bool(card and not nimbus_recording_sync.export_project_number(card)),
        whatsapp_number=nimbus_forms.whatsapp_number, recording_skus=nimbus_features.SERVICES["recording"],
    ), status, headers


@app.route("/nimbus-360-central/customer/<order_number>/recordings", methods=["GET", "POST"])
@app.get("/nimbus-360-central/customer/<order_number>/recordings/<file_id>")
def nimbus_customer_recordings(order_number, file_id=None):
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי להאזין להקלטות", 401, "login_required")
    if not nimbus_forms.ORDER_NUMBER.fullmatch(order_number) or (
        file_id and not re.fullmatch(r"[A-Za-z0-9_-]+", file_id)
    ):
        return api_error("פרטי ההקלטה אינם תקינים", 400, "invalid_recording")
    try:
        card = get_nimbus_customer_card(order_number)
        if not card or not any(nimbus_forms.sku_key(i) in nimbus_features.SERVICES["recording"]
                               for i in card.get("features") or []):
            return api_error("הקלטת פתיח לא נמצאה בהזמנה", 404, "recording_not_found")
        files = get_drive_service(readonly=True).files()
        folders = (DRIVE_FOLDER_ID, DRIVE_DONE_FOLDER_ID)
        if file_id:
            item = files.get(fileId=file_id, fields="id,name,parents,trashed,mimeType,size").execute()
            if not nimbus_recordings.matches(item, folders, order_number):
                return api_error("ההקלטה לא נמצאה בהזמנה", 404, "recording_not_found")
            return nimbus_recordings.audio_response(files, item, request, download=request.args.get("download") == "1")

        selected = None
        if request.method == "POST":
            payload = request.get_json(silent=True)
            key = payload.get("feature_key") if isinstance(payload, dict) else None
            selected = next((item for item in card["features"]
                             if key and item.get("feature_key") == key
                             and nimbus_forms.sku_key(item) in nimbus_features.SERVICES["recording"]), None)
            if not selected or not card.get("order_id"):
                return api_error("פריט ההקלטה אינו קיים בהזמנה", 409, "stale_recording")

        recordings = []
        found_done = False
        for item in nimbus_recordings.find(files, folders, order_number):
            if DRIVE_DONE_FOLDER_ID in item["parents"]:
                found_done = True
            recordings.append({
                "name": item["name"],
                "preview": 0 < int(item.get("size") or 0) <= nimbus_recordings.PREVIEW_LIMIT,
                # Opening the player uses POST, but only the GET route contains the file ID.
                "url": url_for("nimbus_customer_recordings", _method="GET",
                               order_number=order_number, file_id=item["id"]),
            })
        completed = bool(selected and selected.get("completed"))
        warning = None
        if selected and found_done and not completed and current_user_can_write():
            try:
                nimbus_features.mark_service(_supabase_request, [{
                    "order_id": card["order_id"], "feature_key": selected["feature_key"],
                }])
                completed = True
            except (RuntimeError, requests.RequestException) as exc:
                app.logger.warning("Recording completion sync failed: %s", type(exc).__name__)
                warning = "ההקלטה נמצאה בתיקיית Done, אך הסטטוס לא נשמר. נסו לפתוח את הנגן שוב."
        return jsonify({"ok": True, "recordings": recordings, "completed": completed, "warning": warning}), 200, {
            "Cache-Control": "private, no-store"
        }
    except Exception as exc:
        app.logger.warning("Customer recording lookup failed: %s", type(exc).__name__)
        return api_error("לא ניתן לטעון את ההקלטות כרגע", 502, "recording_unavailable")


@app.patch("/nimbus-360-central/customer/<order_number>/project")
def nimbus_complete_project(order_number):
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי להשלים מספר פרויקט", 401, "login_required")
    if not current_user_can_write():
        return api_error("למשתמש זה מוגדרת הרשאת קריאה בלבד", 403, "access_denied")
    data = request.get_json(silent=True)
    if not nimbus_forms.ORDER_NUMBER.fullmatch(order_number) or not isinstance(data, dict):
        return api_error("הזמנה לא תקינה", 400, "invalid_order")
    try:
        order_id = str(UUID(str(data.get("order_id"))))
    except ValueError:
        return api_error("הזמנה לא תקינה", 400, "invalid_order")
    project = data.get("project_number")
    if data.get("auto") is not True or project is not None:
        if not isinstance(project, str) or len(project) > 20 or not nimbus_recording_sync.export_project_number(data):
            return api_error("יש להזין מספר פרויקט תקין", 400, "invalid_project")
        project = project.strip()
    if not nimbus_order_inbox.enabled() or not supabase_ticketing_enabled():
        return api_error("שמירת מספר הפרויקט אינה זמינה", 503, "storage_unavailable")
    try:
        result = _supabase_request("POST", "rpc/nimbus_complete_project", json_body={
            "p_order": order_number, "p_id": order_id, "p_project": project,
        }).json()
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        app.logger.warning("Project completion failed: %s", type(exc).__name__)
        return api_error("לא ניתן לשמור מספר פרויקט כרגע", 502, "project_failed")
    if result["state"] == "missing":
        return api_error("ההזמנה לא נמצאה", 404, "order_not_found")
    if result["state"] == "saved":
        invalidate_feature_report_cache()
        try:
            card = get_nimbus_customer_card(order_number)
            if not card or str(card.get("order_id")) != order_id:
                raise RuntimeError("Order changed during project completion")
            sku = next((item["recording_export_sku"] for item in card.get("features", [])
                        if item.get("recording_export_sku") and not item.get("completed")), None)
            if sku:
                response = app.make_response(export_studio_order(order_number, sku, card))
                result["studio"] = response.get_json()
        except (requests.RequestException, RuntimeError, ValueError, gspread.exceptions.GSpreadException) as exc:
            app.logger.warning("Project saved but studio export failed: %s", type(exc).__name__)
            result["studio"] = {"ok": False, "message": "לא ניתן להוסיף לגיליון האולפן כרגע"}
    return jsonify(ok=True, **result)


@app.patch("/nimbus-360-central/customer/<order_number>/domain")
def nimbus_360_customer_domain(order_number):
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי לערוך את הדומיין", 401, "login_required")
    if not current_user_can_write():
        return api_error("למשתמש זה מוגדרת הרשאת קריאה בלבד", 403, "access_denied")
    payload = request.get_json(silent=True)
    domain = payload.get("customer_domain") if isinstance(payload, dict) else None
    if not nimbus_forms.ORDER_NUMBER.fullmatch(order_number) or not isinstance(domain, str) or len(domain) > 255 or "\x00" in domain:
        return api_error("ערך הדומיין או מספר ההזמנה אינם תקינים", 400, "invalid_customer_domain")
    order_id = payload.get("order_id")
    if order_id is not None:
        try:
            order_id = str(UUID(order_id)) if isinstance(order_id, str) else None
        except ValueError:
            order_id = None
        if order_id is None:
            return api_error("ערך הדומיין או מספר ההזמנה אינם תקינים", 400, "invalid_customer_domain")
    if not nimbus_order_inbox.enabled() or not supabase_ticketing_enabled():
        return api_error("לא ניתן לעדכן את הדומיין כרגע", 503, "domain_storage_unavailable")
    try:
        saved_domain = nimbus_order_inbox.update_customer_domain(
            _supabase_request, order_number, domain.strip(), order_id=order_id,
        )
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        app.logger.warning("Nimbus customer domain update failed: %s", type(exc).__name__)
        return api_error("לא ניתן לעדכן את הדומיין כרגע", 502, "domain_update_failed")
    if saved_domain is None:
        return api_error("לא נמצאה הזמנה עבור כרטיס הלקוח", 404, "order_not_found")
    return jsonify({"ok": True, "customer_domain": saved_domain})


@app.post("/nimbus-360-central/customer/<order_number>/recording-export/<sku>")
def nimbus_360_recording_export(order_number, sku):
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי להוסיף הקלטת פתיח לגיליון", 401, "login_required")
    if not current_user_can_write():
        return api_error("למשתמש זה מוגדרת הרשאת קריאה בלבד", 403, "access_denied")
    if not request.is_json or not nimbus_forms.ORDER_NUMBER.fullmatch(order_number) or sku not in nimbus_forms.RECORDING_OPENING_SKUS:
        return api_error("מספר ההזמנה או פריט ההקלטה אינו תקין", 400, "invalid_recording_export")
    return export_studio_order(order_number, sku)


def export_studio_order(order_number, sku, card=None):
    duplicate = {"ok": True, "added": False, "message": "הזמנה קיימת בגיליון"}
    try:
        spreadsheet = get_gspread_client().open_by_key(SPREADSHEET_ID)
        worksheet = spreadsheet.worksheet(RECORDING_OPENING_SHEET_NAME)
        if nimbus_recording_sync.order_key(order_number) in nimbus_recording_sync.existing_orders(worksheet):
            return jsonify(duplicate)
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError) as exc:
        app.logger.warning("Nimbus recording export Sheets lookup failed: %s", type(exc).__name__)
        return api_error("לא ניתן לבדוק את גיליון הקלטות הפתיח כרגע", 502, "sheet_unavailable")
    try:
        if card is None:
            card = get_nimbus_customer_card(order_number)
    except nimbus_forms.FormsRateLimitError as exc:
        response, status = api_error("Nimbus Forms עמוס כרגע. נסה/י שוב בעוד רגע.", 429, "forms_rate_limited")
        response.headers["Retry-After"] = exc.retry_after
        return response, status
    except (nimbus_forms.FormsConfigurationError, nimbus_forms.FormsResponseError, requests.RequestException, RuntimeError) as exc:
        app.logger.warning("Nimbus recording export Forms lookup failed: %s", type(exc).__name__)
        return api_error("לא ניתן לטעון את ההזמנה מ־Nimbus Forms כרגע", 502, "forms_unavailable")
    if not card or not any(item.get("recording_export_sku") == sku for item in card["features"]):
        return api_error("הקלטת הפתיח לא נמצאה בהזמנה", 404, "recording_not_found")
    branch = nimbus_recording_sync.branch_key(card.get("branch_name"))
    if not branch:
        return api_error("שם הסניף חסר בהזמנה ולכן לא ניתן לבדוק כפילות", 422, "branch_name_missing")
    try:
        cards = list(nimbus_recording_sync.inbox_cards(
            _supabase_request, "id,order_number,branch_name:card->>branch_name,business_id:card->>business_id,"
            "project_number:card->>project_number,site_number:card->>site_number,project_manager:card->project_manager,"
            "project_completion:card->>project_completion,status:card->>status",
        )) if nimbus_order_inbox.enabled() else [card]
        card = nimbus_recording_sync.ProjectIndex(cards).for_export(card)
        if not nimbus_recording_sync.export_project_number(card):
            return api_error("יש להזין מספר פרויקט בהזמנה לפני הוספתה לגיליון האולפן", 422, "project_number_missing")
        branches = nimbus_recording_sync.branch_index(cards)
        added = nimbus_recording_sync.append_missing(
            spreadsheet, worksheet, [(branch, nimbus_recording_sync.build_row(card, sku))], branches,
            restore=True,
        )
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError) as exc:
        app.logger.warning("Nimbus recording export Sheets request failed: %s", type(exc).__name__)
        return api_error("לא ניתן לעדכן את גיליון הקלטות הפתיח כרגע", 502, "sheet_unavailable")
    if not added:
        return jsonify({"ok": True, "added": False, "message": "ההזמנה או הסניף כבר קיימים בגיליון"})
    return jsonify({
        "ok": True,
        "added": True,
        "message": "נוספה שורה לגיליון הקלטת פתיח - אולפן",
    }), 201


def nimbus_nightly_sync_guard():
    secret = (os.getenv("CRON_SECRET") or "").strip()
    authorization = request.headers.get("Authorization", "")
    if not secret or not secrets.compare_digest(authorization.encode("utf-8"), f"Bearer {secret}".encode("utf-8")):
        return jsonify({"ok": False, "message": "Unauthorized"}), 401
    if datetime.now(nimbus_recording_sync.ISRAEL).hour != 22:
        return jsonify({"ok": True, "skipped": True})


@app.get("/api/cron/nimbus-bot-sync", defaults={"human": False})
@app.get("/api/cron/nimbus-human-sync", defaults={"human": True})
def nimbus_answering_sync_cron(human):
    response = nimbus_nightly_sync_guard()
    if response is not None:
        return response
    sheet_name = HUMAN_SERVICE_SHEET_NAME if human else BOT_SHEET_NAME
    try:
        spreadsheet = get_gspread_client().open_by_key(SPREADSHEET_ID)
        worksheet = spreadsheet.worksheet(sheet_name)
        result = nimbus_bot_sync.sync_inbox(spreadsheet, worksheet, _supabase_request, human=human)
        if result.get("completed"):
            invalidate_feature_report_cache()
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError) as exc:
        app.logger.warning("Nightly Nimbus sync failed for %s: %s", sheet_name, type(exc).__name__)
        return jsonify({"ok": False, "message": "Answering service sync failed"}), 502
    return jsonify({"ok": True, **result})


def invalidate_storage_reports():
    invalidate_feature_report_cache()
    invalidate_dashboard_waiting_total_cache()
    with FEATURE_STATUS_LOCK:
        FEATURE_STATUS_CACHE.pop("features", None)


@app.get("/api/cron/nimbus-storage-sync")
def nimbus_storage_sync_cron():
    response = nimbus_nightly_sync_guard()
    if response is not None:
        return response
    book = get_gspread_client().open_by_key(SPREADSHEET_ID)
    added = nimbus_storage.sync(book, nimbus_sms_sheet.snapshots(_supabase_request), request=_supabase_request)
    invalidate_storage_reports()
    return jsonify(ok=True, added=added)


@app.get("/api/cron/nimbus-f2m-sync")
def nimbus_f2m_sync_cron():
    response = nimbus_nightly_sync_guard()
    if response is not None:
        return response
    book = get_gspread_client().open_by_key(SPREADSHEET_ID)
    added = nimbus_f2m.sync(book, nimbus_f2m.snapshots(_supabase_request), request=_supabase_request)
    invalidate_feature_report_cache()
    invalidate_dashboard_waiting_total_cache()
    return jsonify({"ok": True, "added": added})


@app.get("/api/cron/nimbus-sms-sync")
def nimbus_sms_sync_cron():
    response = nimbus_nightly_sync_guard()
    if response is not None:
        return response
    try:
        book = get_gspread_client().open_by_key(SPREADSHEET_ID)
        result = nimbus_sms_sheet.sync(book, nimbus_sms_sheet.snapshots(_supabase_request), refresh_agents=True)
        invalidate_feature_report_cache()
        return jsonify(ok=True, **result)
    except Exception as exc:
        app.logger.warning("Nightly SMS export failed (%s)", type(exc).__name__)
        return api_error("SMS export failed", 502, "sms_export_failed")


@app.get("/api/cron/nimbus-recording-sync")
def nimbus_recording_sync_cron():
    response = nimbus_nightly_sync_guard()
    if response is not None:
        return response
    try:
        spreadsheet = get_gspread_client().open_by_key(SPREADSHEET_ID)
        worksheet = spreadsheet.worksheet(RECORDING_OPENING_SHEET_NAME)
        if nimbus_order_inbox.enabled():
            result = nimbus_recording_sync.sync_inbox(spreadsheet, worksheet, _supabase_request)
        else:
            result = nimbus_recording_sync.sync(spreadsheet, worksheet)
    except (gspread.exceptions.GSpreadException, requests.RequestException, RuntimeError,
            nimbus_forms.FormsConfigurationError, nimbus_forms.FormsResponseError) as exc:
        app.logger.warning("Nightly Nimbus recording sync failed: %s", type(exc).__name__)
        return jsonify({"ok": False, "message": "Studio recording sync failed"}), 502
    return jsonify({"ok": True, **result})


@app.get("/nimbus-360-central-data")
def nimbus_360_central_data():
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי להציג את הלקוחות", 401, "login_required")

    query = request.args.get("order_number", "").strip().upper()
    after = request.args.get("after", "0")
    if query and not (nimbus_forms.ORDER_NUMBER.fullmatch(query) or nimbus_forms.ORDER_SUFFIX.fullmatch(query)):
        return api_error("יש להזין מספר הזמנה מלא או את הספרות שאחרי המקף האחרון", 400, "invalid_order_number")
    if not nimbus_forms.CHANGE_CURSOR.fullmatch(after):
        return api_error("מזהה העמוד אינו תקין", 400, "invalid_cursor")

    use_inbox = nimbus_order_inbox.enabled()
    try:
        if use_inbox:
            if query:
                customers, next_after = nimbus_order_inbox.find(_supabase_request, query), None
            else:
                customers, next_after = nimbus_order_inbox.customer_page(
                    _supabase_request, after, technician=g.get("nimbus_technician"))
        elif query:
            customers, next_after = nimbus_forms.find_customers(query), None
        else:
            customers, next_after = nimbus_forms.load_customer_page(after)
    except nimbus_forms.FormsConfigurationError:
        return api_error("החיבור ל־Nimbus Forms טרם הוגדר", 503, "forms_not_configured")
    except nimbus_forms.FormsRateLimitError as exc:
        response, status = api_error("Nimbus Forms עמוס כרגע. נסה/י שוב בעוד רגע.", 429, "forms_rate_limited")
        response.headers["Retry-After"] = exc.retry_after
        return response, status
    except (requests.RequestException, nimbus_forms.FormsResponseError, RuntimeError) as exc:
        detail = str(exc) if isinstance(exc, nimbus_forms.FormsResponseError) else type(exc).__name__
        app.logger.warning("Nimbus Forms request failed: %s", detail)
        return api_error("לא ניתן לטעון את הלקוחות מ־Nimbus Forms כרגע", 502, "forms_unavailable")

    technician = g.get("nimbus_technician")
    if technician:
        customers = [c for c in customers if (c.get("technician_name") or "").strip() == technician]
    response = jsonify({
        "ok": True,
        "customers": customers,
        "next_after": next_after,
        "next_page_delay_ms": 0 if use_inbox else 2000,
    })
    response.headers["Cache-Control"] = "no-store"
    return response


def render_dashboard_group_page(template_name):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not can_access_home_dashboard():
        return redirect(first_allowed_route())

    register_service_activity("dashboard")
    allowed_pages = allowed_pages_for_current_user()
    return render_template(
        template_name,
        current_user=session.get("username", ""),
        can_access_home=can_access_home_dashboard(),
        can_access_support="support_tickets" in allowed_pages,
        can_access_pais="pais_tickets" in allowed_pages,
        can_access_hot="hot_tickets" in allowed_pages,
        can_access_nastia="nastia_tickets" in allowed_pages,
        ticket_board_links_count=sum(1 for key in ("support_tickets", "pais_tickets", "hot_tickets", "nastia_tickets") if key in allowed_pages),
    )


@app.route("/dashboard-services")
def dashboard_services_page():
    return render_dashboard_group_page("dashboard_services.html")


@app.route("/dashboard-service-tickets")
def dashboard_service_tickets_page():
    return render_dashboard_group_page("dashboard_service_tickets.html")


@app.route("/dashboard-reports")
def dashboard_reports_page():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not can_access_reports_dashboard():
        return redirect(first_allowed_route())

    register_service_activity("dashboard")
    allowed_pages = allowed_pages_for_current_user()
    return render_template(
        "dashboard_reports.html",
        current_user=session.get("username", ""),
        can_access_home=can_access_home_dashboard(),
        reports=[card for card in REPORT_CARDS if card["key"] in allowed_pages],
    )


@app.route("/user-management")
def user_management_page():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return redirect(first_allowed_route())
    return render_template("user_management.html", page_groups=PAGE_GROUPS, current_user=session.get("username", ""))


NIMBUS_TECHNICIANS_CACHE = {}


def nimbus_technician_names():
    cached = cache_get(NIMBUS_TECHNICIANS_CACHE)
    if cached is not None:
        return cached
    names = set()
    cursor = "0"
    while cursor is not None:
        if nimbus_order_inbox.enabled():
            rows, cursor = nimbus_order_inbox.page(
                _supabase_request, cursor, limit=500, select="id,technician_name:card->>technician_name")
        else:
            rows, cursor = nimbus_forms.load_customer_page(cursor)
        for row in rows:
            name = (row.get("technician_name") or "").strip()
            if name:
                names.add(name)
    return cache_set(NIMBUS_TECHNICIANS_CACHE, sorted(names), 60)


def selected_nimbus_technician(pages, selected, profile):
    if "nimbus_360" not in pages:
        return ""
    previous = (profile or {}).get("nimbus_technician", "")
    if selected is None:
        return previous
    if not isinstance(selected, str):
        raise ValueError("בחירת טכנאי אינה תקינה")
    name = selected.strip()
    if name and name != previous and name not in nimbus_technician_names():
        raise ValueError("יש לבחור טכנאי מרשימת Nimbus 360")
    return name


@app.get("/user-management/nimbus-technicians")
def user_management_nimbus_technicians():
    if not session.get("logged_in") or not support_user_can_manage_users():
        return api_error("אין הרשאה לניהול משתמשים", 403, "access_denied")
    try:
        return jsonify(ok=True, technicians=nimbus_technician_names()), 200, {"Cache-Control": "no-store"}
    except (requests.RequestException, RuntimeError, ValueError, KeyError, TypeError,
            nimbus_forms.FormsConfigurationError, nimbus_forms.FormsResponseError) as exc:
        app.logger.warning("Nimbus technician list unavailable (%s)", type(exc).__name__)
        return api_error("טעינת רשימת הטכנאים נכשלה", 502, "technicians_unavailable")


@app.route("/user-management-data")
def user_management_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    return jsonify({
        "ok": True,
        "users": list_user_profiles(),
        "groups": list_user_groups(),
        "can_write": current_user_can_write(),
        "current_access_level": current_user_access_level(),
    })


@app.route("/user-management-invite", methods=["POST"])
def user_management_invite():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403

    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip().lower()
    full_name = (payload.get("full_name") or "").strip()
    role = (payload.get("role") or "user").strip().lower()
    group_code = (payload.get("group_code") or "").strip()
    landing_page = (payload.get("landing_page") or "/home").strip() or "/home"
    scope_type = (payload.get("scope_type") or "").strip()
    scope_value = (payload.get("scope_value") or "").strip()
    access_level = normalize_access_level(payload.get("access_level"))
    allowed_pages = selected_user_management_pages(payload.get("allowed_pages"), role)

    if role not in {"admin", "admin_no_user_management", "user", "tickets_only", "hot_submitter", "assigned_technician", "external_technician"}:
        return jsonify({"ok": False, "message": "תפקיד לא תקין"}), 400
    if not full_name:
        return jsonify({"ok": False, "message": "Full name is required"}), 400
    if not allowed_pages:
        return jsonify({"ok": False, "message": "יש לבחור לפחות עמוד מורשה אחד"}), 400

    try:
        result = create_or_refresh_user_invite(
            email,
            full_name,
            role,
            group_code,
            allowed_pages,
            landing_page,
            scope_type,
            scope_value,
            access_level,
            nimbus_technician=payload.get("nimbus_technician"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({"ok": True, **result})


@app.route("/user-management/<user_id>/resend-invite", methods=["POST"])
def user_management_resend_invite(user_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403

    profile = get_user_profile_by_id(user_id)
    if not profile:
        return jsonify({"ok": False, "message": "המשתמש לא נמצא"}), 404

    try:
        result = create_or_refresh_user_invite(
            profile["email"],
            profile["full_name"],
            profile["role"],
            profile["group_code"],
            profile["allowed_pages"],
            profile["landing_page"],
            profile["scope_type"],
            profile["scope_value"],
            profile.get("access_level"),
        )
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({"ok": True, **result})




@app.post("/user-management/<user_id>/permission")
def change_user_permission(user_id):
    if not (session.get("logged_in") and support_user_can_manage_users() and current_user_can_write()):
        return api_error("אין הרשאה לשנות עמודים", 403, "access_denied")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("page"), str):
        return api_error("בקשה לא תקינה", 400)
    page, action = payload["page"], payload.get("action")
    if page not in FULL_ACCESS_PAGES or action not in ("add", "remove"):
        return api_error("הרשאה לא תקינה", 400)
    try:
        profile = get_user_profile_by_id(user_id)
        if not profile or profile["id"] != user_id:
            return api_error("המשתמש לא נמצא", 404)
        pages = set(profile["allowed_pages"])
        if payload.get("expected") != sorted(pages) or (page in pages) != (action == "remove"):
            return api_error("ההרשאות השתנו. יש לרענן את הרשימה", 409)
        if action == "add":
            pages.add(page)
        else:
            pages.remove(page)
        allowed = selected_user_management_pages(sorted(pages), profile["role"])
        if not allowed or set(allowed) != pages:
            return api_error("נדרש לפחות עמוד אחד והרשאות שתואמות לתפקיד", 400)
        params = {"id": f"eq.{user_id}"}
        if profile["updated_at"]:
            params["updated_at"] = f"eq.{profile['updated_at']}"
        selected = payload.get("nimbus_technician") if page == "nimbus_360" else None
        try:
            technician = selected_nimbus_technician(allowed, selected, profile)
        except ValueError as exc:
            return api_error(str(exc), 400)
        changes = {"allowed_pages": build_allowed_pages_payload(
            allowed, profile["access_level"], profile["role"], technician)}
        landing = normalize_landing_page(profile["landing_page"], allowed)
        if landing != profile["landing_page"]:
            changes["landing_page"] = landing
        rows = _supabase_request("PATCH", supabase_users_table_name(), params=params,
                                 json_body=changes, prefer="return=representation").json()
        if not rows:
            return api_error("המשתמש השתנה. יש לרענן את הרשימה", 409)
        updated = normalize_user_profile_row(rows[0])
    except Exception as exc:
        app.logger.warning("Permission update failed (%s)", type(exc).__name__)
        return api_error("שמירת ההרשאה נכשלה", 502)
    if profile["email"] == (session.get("username") or "").strip().lower():
        session["allowed_pages"] = [*updated["allowed_pages"], EXPLICIT_PORTAL_PERMISSION_TOKEN]
        session["landing_page"] = updated["landing_page"]
    return jsonify(ok=True, user=updated)


@app.route("/user-management/<user_id>/update", methods=["POST"])
def user_management_update(user_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403

    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip().lower()
    full_name = (payload.get("full_name") or "").strip()
    role = (payload.get("role") or "user").strip().lower()
    group_code = (payload.get("group_code") or "").strip()
    landing_page = (payload.get("landing_page") or "/home").strip() or "/home"
    scope_type = (payload.get("scope_type") or "").strip()
    scope_value = (payload.get("scope_value") or "").strip()
    access_level = normalize_access_level(payload.get("access_level"))
    allowed_pages = payload.get("allowed_pages")

    existing_profile = get_user_profile_by_id(user_id)
    previous_email = (existing_profile or {}).get("email") or ""
    try:
        updated_profile = update_user_management_profile(
            user_id,
            email,
            full_name,
            role,
            group_code,
            allowed_pages,
            landing_page,
            scope_type,
            scope_value,
            access_level,
            nimbus_technician=payload.get("nimbus_technician"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    session_username = (session.get("username") or "").strip().lower()
    updated_email = (updated_profile.get("email") or "").strip().lower()
    if session_username and session_username in {previous_email.strip().lower(), updated_email}:
        session["username"] = updated_email
        session["role"] = updated_profile.get("role") or "user"
        session["allowed_pages"] = [*(updated_profile.get("allowed_pages") or []), EXPLICIT_PORTAL_PERMISSION_TOKEN]
        session["access_level"] = updated_profile.get("access_level") or ACCESS_LEVEL_READ_WRITE
        session["landing_page"] = updated_profile.get("landing_page") or ""
        session["full_name"] = updated_profile.get("full_name") or ""

    return jsonify({"ok": True, "user": updated_profile, "message": "פרטי המשתמש נשמרו"})


@app.route("/user-management/<user_id>/reset-password", methods=["POST"])
def user_management_reset_password(user_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403

    profile = get_user_profile_by_id(user_id)
    if not profile:
        return jsonify({"ok": False, "message": "המשתמש לא נמצא"}), 404

    try:
        result = create_or_refresh_user_invite(
            profile["email"],
            profile["full_name"],
            profile["role"],
            profile["group_code"],
            profile["allowed_pages"],
            profile["landing_page"],
            profile["scope_type"],
            profile["scope_value"],
            profile.get("access_level"),
        )
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({"ok": True, **result, "message": f"קישור לאיפוס סיסמה נשלח אל {result.get('email') or profile['email']}"})



@app.route("/user-management/<user_id>/set-active", methods=["POST"])
def user_management_set_active(user_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_can_manage_users():
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403

    payload = request.get_json(silent=True) or {}
    active = bool(payload.get("active", True))
    profile = get_user_profile_by_id(user_id)
    if not profile:
        return jsonify({"ok": False, "message": "המשתמש לא נמצא"}), 404

    session_username = (session.get("username") or "").strip().lower()
    if not active and session_username and session_username == (profile.get("email") or "").strip().lower():
        return jsonify({"ok": False, "message": "לא ניתן לחסום את המשתמש המחובר כעת"}), 400

    try:
        updated_profile = set_user_management_profile_active(user_id, active)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(str(exc)) or str(exc)}), 500

    return jsonify({
        "ok": True,
        "user": updated_profile,
        "message": "המשתמש הופעל מחדש" if active else "המשתמש נחסם",
    })

@app.route("/welcome", methods=["GET", "POST"])
@app.route("/welcome/", methods=["GET", "POST"])
def welcome_page():
    token = (request.values.get("token") or "").strip()
    invite = None
    invite_error = ""
    if token:
        try:
            invite = get_invite_by_token(token)
        except Exception as exc:
            invite_error = str(exc)
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        if not token:
            invite_error = "Missing invite token"
        elif invite_error:
            pass
        elif not invite_is_usable(invite):
            invite_error = "This invite link is invalid or expired"
        elif email != (invite.get("email") or "").strip().lower():
            invite_error = "The email does not match the invited user"
        elif password != confirm_password:
            invite_error = "Passwords do not match"
        elif not user_password_is_valid(password):
            invite_error = "Password must be at least 12 characters and include one capital letter and one digit"
        else:
            try:
                update_supabase_auth_user(invite.get("user_id"), {"password": password, "email_confirm": True})
                _supabase_request(
                    "PATCH",
                    supabase_user_invites_table_name(),
                    params={"id": f"eq.{invite.get('id')}"},
                    json_body={"used_at": datetime.now(timezone.utc).isoformat()},
                    prefer="return=minimal",
                )
                _supabase_request(
                    "PATCH",
                    supabase_users_table_name(),
                    params={"id": f"eq.{invite.get('user_id')}"},
                    json_body={"onboarded_at": datetime.now(timezone.utc).isoformat(), "active": True},
                    prefer="return=minimal",
                )
                return render_template("welcome.html", token=token, invite_email=email, success="Password set successfully. You can now sign in.", error="")
            except Exception as exc:
                invite_error = str(exc)
        return render_template("welcome.html", token=token, invite_email=email, success="", error=invite_error)

    invite_email = ""
    if invite and invite_is_usable(invite):
        invite_email = (invite.get("email") or "").strip().lower()
    elif token and not invite_error:
        invite_error = "This invite link is invalid or expired"
    return render_template("welcome.html", token=token, invite_email=invite_email, success="", error=invite_error)


@app.route("/tickets-monthly-report")
def tickets_monthly_report_page():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not user_can_access_page("tickets_monthly_report"):
        return redirect(first_allowed_route())

    register_service_activity("dashboard")
    return render_template("tickets_monthly_report.html", current_user=session.get("username", ""))


@app.route("/tickets-monthly-report-data")
def tickets_monthly_report_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not user_can_access_page("tickets_monthly_report"):
        return redirect(first_allowed_route())

    month_value = (request.args.get("month") or "").strip()
    report = build_ticket_monthly_report(month_value)
    return jsonify({"ok": True, "report": report})


@app.route("/tickets-monthly-report-export")
def tickets_monthly_report_export():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not user_can_access_page("tickets_monthly_report"):
        return redirect(first_allowed_route())

    export_format = request.args.get("format", "pdf")
    board = request.args.get("board", "all")
    metric = request.args.get("metric", "all")
    metric_labels = {
        "all": "כל הקריאות",
        "coordinated": "קריאות מתואמות",
        "coordination": "ממתין לתיאום",
        "open": "קריאות פתוחות",
    }
    if (
        export_format not in {"pdf", "csv"}
        or board not in ("all", *TICKET_MONTHLY_REPORT_BOARD_SLUGS)
        or metric not in metric_labels
    ):
        return api_error("אפשרויות יצוא לא תקינות", 400, "invalid_export_options")

    report = build_ticket_monthly_report(request.args.get("month", ""))
    metric_matches = {
        "all": lambda row: True,
        "coordinated": lambda row: row["was_coordinated"],
        "coordination": lambda row: row["status"] in {*COORDINATION_PENDING_ALIASES, "ממתין"},
        "open": lambda row: row["status"] not in {"תואם", "בוצע", "נכשל", "Done"},
    }[metric]
    rows = [
        [
            row["board_name"],
            row["reference_number"] or row["ticket_id"] or "-",
            row["business_name"] or "-",
            row["secondary_value"] or "-",
            row["coordinated_worker"] or row["assigned_to"] or "-",
            " | ".join(filter(None, (row["visit_date"], row["visit_hours"]))) or "-",
            row["created_at_display"] or "-",
        ]
        for row in report["all_tickets"]
        if (board == "all" or row["board_slug"] == board) and metric_matches(row)
    ]
    headers = ["מקור", "מספר קריאה", "בית עסק / לקוח", "כתובת העסק", "טכנאי מתואם", "מועד ביקור", "נוצר"]
    filename = f"service-tickets-{report['month']}-{board}-{metric}.{export_format}"

    if export_format == "csv":
        csv_text = io.StringIO(newline="")
        writer = csv.writer(csv_text)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([
                f"'{value}" if value != "-" and value.lstrip().startswith(("=", "+", "-", "@")) else value
                for value in row
            ])
        output = io.BytesIO(csv_text.getvalue().encode("utf-8-sig"))
        mimetype = "text/csv"
    else:
        output = build_pdf_buffer(
            title='דו"ח קריאות שירות חודשי',
            metadata_rows=[
                ("חודש", report["month_display"]),
                ("מקור", "הכל" if board == "all" else get_ticket_board(board)["name"]),
                ("תצוגה", metric_labels[metric]),
                ("תוצאות", str(len(rows))),
            ],
            headers=headers[::-1],
            rows=[row[::-1] for row in rows] or [["", "", "", "אין רשומות ליצוא", "", "", ""]],
            rtl_columns=range(len(headers)),
            pagesize=A4[::-1],
            column_widths=[width * mm for width in (33, 36, 31, 53, 44, 32, 30)],
        )
        mimetype = "application/pdf"

    return send_file(output, mimetype=mimetype, as_attachment=True, download_name=filename)


@app.route("/portals")
def portals_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("dashboard")
    return render_template("portals.html", current_user=session.get("username", ""))


@app.route("/configuration")
def configuration_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not user_can_access_page("configuration"):
        return redirect(first_allowed_route())

    register_service_activity("configuration")
    return render_template("configuration.html", current_user=session.get("username", ""))


# ================= SMS PAGE =================
@app.route("/sms")
def sms_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("sms")
    return render_template("index.html", current_user=session.get("username", ""))


# ================= BOT PAGE =================
@app.route("/bot")
def bot_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("bot")
    return render_template("bot.html", current_user=session.get("username", ""))


# ================= F2M PAGE =================
@app.route("/f2m")
def f2m_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("f2m")
    return render_template("f2m.html", current_user=session.get("username", ""))


# ================= RECORDING STORAGE PAGE =================
@app.route("/recording-storage")
def recording_storage_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("recording_storage")
    return render_template("recording_storage.html", current_user=session.get("username", ""))


# ================= HUMAN SERVICE PAGE =================
@app.route("/human-service")
def human_service_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("human_service")
    return render_template("human_service.html", current_user=session.get("username", ""))


# ================= RECORD PAGE =================
@app.route("/record")
def record_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("recordings")
    return render_template("record.html", current_user=session.get("username", ""))


@app.get("/feature-cancellations")
def feature_cancellations_page():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    return render_template("feature_cancellations.html", current_user=session.get("username", ""),
                           can_send=current_user_can_write())


def report_mail_parameters():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, None
    email, month = data.get("email"), data.get("month")
    if (not isinstance(email, str) or not email_address_is_valid(email)
            or any(c in email for c in ",;<>\r\n") or len(email) > 254
            or not isinstance(month, str) or (month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month))):
        return None, None
    return email.strip(), month


@app.post("/api/cron/completed-features")
def daily_completed_features():
    token = os.getenv("DAILY_FEATURES_TOKEN", "").strip()
    auth = request.headers.get("Authorization", "")
    if not token or not secrets.compare_digest(auth.encode(), f"Bearer {token}".encode()):
        return jsonify(ok=False), 401
    month = israel_now().strftime("%Y-%m")
    try:
        report = get_feature_report_counts(month, use_cache=False, allow_stale_on_error=False)
        if not report["rows"]:
            return "", 204, {"Cache-Control": "no-store"}
        content = completed_features_excel(report, report["rows"])
        response = send_file(io.BytesIO(content), as_attachment=True,
                             download_name=f"Nimbus-Completed-Features-{month}.xlsx",
                             mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response.headers["Cache-Control"] = "private, no-store"
        return response
    except Exception as exc:
        app.logger.warning("Daily features export failed (%s)", type(exc).__name__)
        return jsonify(ok=False), 502


def completed_features_excel(report, rows):
    from services.report_excel import text_workbook
    return text_workbook("פיצ'רים לאחר ביצוע", report["headers"], rows,
                         (18, 34, 34, 18, 25, 22, 34, 22, 14, 24, 18))


@app.post("/features-report-send")
def features_report_send():
    if not session.get("logged_in") or not current_user_can_write() or not user_can_access_page("features_report"):
        return jsonify(ok=False), 403
    email, month = report_mail_parameters()
    if not email or not month or month.startswith("0000"):
        return jsonify(ok=False), 400
    feature = request.get_json().get("feature", "")
    if not isinstance(feature, str):
        return jsonify(ok=False), 400
    try:
        report = get_feature_report_counts(month, allow_stale_on_error=False)
        rows = [row for row in report["rows"] if not feature or row[1] == feature]
        if not rows:
            return jsonify(ok=False), 400
        period = report["month_display"]
        title = f"דוח ביצועים – {feature}" if feature else "דוח פיצ'רים שבוצעו"
        scope = f"הפיצ'ר {feature}" if feature else "כל הפיצ'רים"
        content = completed_features_excel(report, rows)
        send_plain_email(
            email, f"Nimbus 360 | {title} – {period}",
            f"שלום,\n\nמצורף דוח עבור {scope} לחודש {period}.\nסך הביצועים בדוח הוא {len(rows)}.\n\nNimbus 360",
            attachments=[dict(filename=f"Nimbus-Completed-Features-{month}.xlsx", content=content,
                              maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")],
        )
    except Exception as exc:
        app.logger.warning("Completed features email failed (%s)", type(exc).__name__)
        return jsonify(ok=False), 502
    return jsonify(ok=True)


@app.post("/feature-cancellations-send")
def feature_cancellations_send():
    from services.cancellation_report import load_report, report_excel
    if not session.get("logged_in") or not current_user_can_write() or not user_can_access_page("feature_cancellations"):
        return jsonify(ok=False), 403
    email, month = report_mail_parameters()
    if not email:
        return jsonify(ok=False), 400
    period = f"{month[5:]}/{month[:4]}" if month else "שלושת החודשים האחרונים"
    try:
        report = load_report(get_gspread_client().open_by_key(SPREADSHEET_ID))
        content = report_excel(report, month)
        if content is None:
            return jsonify(ok=False, message="אין ביטולים לשליחה בטווח שנבחר מתוך שלושת החודשים האחרונים."), 400
        send_plain_email(
            email.strip(), f"Nimbus 360 | דוח ביטולים – {period}",
            f"שלום,\n\nמצורף דוח הביטולים עבור {period}. הדוח כולל רק ביטולים משלושת החודשים האחרונים.\n\nNimbus 360",
            attachments=[dict(filename=f"Nimbus-Cancellations-{month or 'all'}.xlsx",
                              content=content, maintype="application",
                              subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")],
        )
    except Exception as exc:
        app.logger.warning("Cancellation email failed (%s)", type(exc).__name__)
        return jsonify(ok=False), 502
    return jsonify(ok=True)


@app.get("/feature-cancellations-data")
def feature_cancellations_data():
    if not session.get("logged_in"):
        return api_error("נדרשת התחברות", 401, "login_required")
    from services.cancellation_report import load_report
    try:
        result = load_report(get_gspread_client().open_by_key(SPREADSHEET_ID))
    except Exception as exc:
        app.logger.warning("Cancellation report failed (%s)", type(exc).__name__)
        return api_error("טעינת גיליון הביטולים נכשלה", 502, "cancellations_failed")
    response = jsonify(ok=True, **result)
    response.cache_control.no_store = True
    return response


@app.route("/features-report")
def features_report_page():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    return render_template("features_report.html", current_user=session.get("username", ""),
                           can_send=current_user_can_write())


@app.route("/features-status")
def features_status_page():
    return render_template(
        "features_status.html",
        current_user=session.get("username", ""),
        can_send=session.get("logged_in") and current_user_can_write() and user_can_access_page("features_status"),
    )


@app.post("/features-status-send")
def features_status_send():
    from services.report_excel import text_workbook
    if not session.get("logged_in") or not current_user_can_write() or not user_can_access_page("features_status"):
        return jsonify(ok=False), 403
    email, month = report_mail_parameters()
    if not email or not month or month.startswith("0000"):
        return jsonify(ok=False), 400
    data = request.get_json()
    feature = data.get("feature", "")
    status = data.get("status", "")
    manager = data.get("project_manager", "")
    if not all(isinstance(value, str) for value in (feature, status, manager)):
        return jsonify(ok=False), 400
    try:
        report = build_feature_status_dashboard(month, status_filter=status,
                                                project_manager_filter=manager, sheet_month=True, include_notes=True)
        if report["stale_since"]:
            return jsonify(ok=False, message="הנתונים לא עדכניים. יש לרענן את הדוח ולנסות שוב בעוד דקה."), 503
        fields = ("date_display", "service_label", "business_name", "customer_id", "order_id",
                  "project_number", "site_number", "project_manager", "sales_agent", "status", "notes")
        rows = [[entry[key] for key in fields] for entry in report["entries"]
                if not feature or entry["service_key"] == feature]
        if not rows:
            return jsonify(ok=False, message="אין נתונים לשליחה בסינון שנבחר."), 400
        headers = ["תאריך", "פיצ'ר", "שם לקוח", "ח.פ לקוח", "מס' הזמנה", "מס' פרויקט", "מספר אתר", "מנהל פרויקט", 'מת"ל', "סטטוס", "הערות"]
        content = text_workbook("סטטוס פיצ'רים", headers, rows, (16, 28, 34, 18, 25, 20, 18, 26, 30, 28, 48), wrap_column=11)
        period = report["month_display"]
        title = "דוח סטטוס פיצ'רים" + (f" – {rows[0][1]}" if feature else "")
        send_plain_email(
            email, f"Nimbus 360 | {title} – {period}",
            f"שלום,\n\nמצורף {title} לחודש {period}.\nמספר הרשומות בדוח: {len(rows)}\n\nNimbus 360",
            attachments=[dict(filename=f"Nimbus-Feature-Status-{month}.xlsx", content=content,
                              maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")],
        )
    except Exception as exc:
        app.logger.warning("Feature status email failed (%s)", type(exc).__name__)
        return jsonify(ok=False), 502
    return jsonify(ok=True)


@app.route("/features-status-data")
def features_status_data():
    try:
        if request.args.get("customer_id") and len(request.args) == 1:
            return jsonify({"ok": True, **lookup_feature_status_by_customer_id(request.args["customer_id"])})
        payload = build_feature_status_dashboard(
            month_value=request.args.get("month", ""),
            query_text=request.args.get("query", "") or request.args.get("customer_id", ""),
            query_type=request.args.get("query_type", "all"),
            status_filter=request.args.get("status", ""),
            project_manager_filter=request.args.get("project_manager", ""),
            sheet_month=request.args.get("source") == "sheets",
            include_notes=bool(session.get("logged_in")),
        )
    except ValueError as exc:
        return api_error(exc, 400, "invalid_features_status_query")
    except Exception as exc:
        return api_error(exc, 500, "google_auth_or_sheet_error")
    return jsonify({"ok": True, **payload})


@app.route("/features-status-export")
def features_status_export():
    export_format = (request.args.get("format") or "pdf").strip().lower()
    if export_format not in {"csv", "pdf"}:
        export_format = "pdf"

    try:
        payload = build_feature_status_dashboard(
            month_value=request.args.get("month", ""),
            query_text=request.args.get("query", "") or request.args.get("customer_id", ""),
            query_type=request.args.get("query_type", "all"),
            status_filter=request.args.get("status", ""),
            project_manager_filter=request.args.get("project_manager", ""),
            sheet_month=request.args.get("source") == "sheets",
            include_notes=bool(session.get("logged_in")),
        )
    except ValueError as exc:
        return api_error(exc, 400, "invalid_features_status_query")
    except Exception as exc:
        return api_error(exc, 500, "google_auth_or_sheet_error")

    rows = build_feature_status_export_rows(payload.get("entries") or [])
    if export_format == "csv":
        for row in rows:
            for index in (-3, -2, -1):
                if row[index].lstrip().startswith(("=", "+", "-", "@")):
                    row[index] = "'" + row[index]
    headers = ["שירות", "שם עסק", "סטטוס", "מספר הזמנה", "ח.פ", "מנהל פרויקט", "תאריך", "מספר אתר", 'מת"ל', "הערות"]
    query_type_label = {
        "all": "כללי",
        "customer_id": "ח.פ",
        "order_id": "מספר הזמנה",
        "project_manager": "מנהל פרויקט",
    }.get(payload.get("query_type"), "כללי")
    active_project_manager = payload.get("query") if payload.get("query_type") == "project_manager" else payload.get("project_manager_filter")

    if export_format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        csv_buffer = io.BytesIO(("\ufeff" + output.getvalue()).encode("utf-8"))
        csv_buffer.seek(0)
        return send_file(
            csv_buffer,
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"features-status-{payload['month']}.csv",
        )

    pdf_rows = rows or [["-", "לא נמצאו תוצאות לייצוא", "-", "-", "-", "-", "-", "", "", ""]]
    pdf_buffer = build_pdf_buffer(
        title="דו\"ח סטטוס פיצ'רים",
        metadata_rows=[
            ("חודש", payload.get("month_display") or ""),
            ("מנהל פרויקט", active_project_manager or "כל המנהלים"),
            ("סטטוס", payload.get("status_filter") or "כל הסטטוסים"),
            ("סוג חיפוש", query_type_label),
            ("תוצאות", len(rows)),
        ],
        headers=headers,
        rows=pdf_rows,
        rtl_columns={0, 1, 2, 5, 8, 9},
        pagesize=A4[::-1],
        column_widths=[width * mm for width in (24, 28, 24, 26, 24, 26, 25, 22, 32, 36)],
        emphasis_columns={2},
        emphasis_meta_labels={"חודש", "מנהל פרויקט", "סטטוס", "תוצאות"},
    )
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"features-status-{payload['month']}.pdf",
    )


@app.route("/features-report-data")
def features_report_data():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    month_value = request.args.get("month", datetime.now().strftime("%Y-%m"))

    try:
        report = get_feature_report_counts(month_value)
    except ValueError:
        return jsonify({"ok": False, "error": "Invalid month"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    response = jsonify(ok=True, report=report)
    response.cache_control.no_store = True
    return response


@app.route("/features-report-export")
def features_report_export():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    month_value = request.args.get("month", datetime.now().strftime("%Y-%m"))
    export_format = (request.args.get("format") or "pdf").strip().lower()

    try:
        report = get_feature_report_counts(month_value)
    except ValueError:
        return jsonify({"ok": False, "error": "Invalid month"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    if export_format == "csv":
        rows = [["Service", "Month", "Completed Count"], *build_features_export_rows(report)]
        output = io.StringIO()
        for row in rows:
            output.write(",".join(f'"{str(value).replace(chr(34), chr(34) + chr(34))}"' for value in row))
            output.write("\r\n")
        csv_buffer = io.BytesIO(("\ufeff" + output.getvalue()).encode("utf-8"))
        csv_buffer.seek(0)
        return send_file(
            csv_buffer,
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"features-report-{report['month']}.csv",
        )

    rows = build_features_export_rows(report)
    pdf_buffer = build_pdf_buffer(
        title="דו\"ח פיצ'רים",
        metadata_rows=[
            ("Month", report.get("month_display") or ""),
            ("Total", report.get("total") or 0),
        ],
        headers=["Service", "Month", "Completed Count"],
        rows=rows,
        rtl_columns={0},
        emphasis_columns={1, 2},
        emphasis_meta_labels={"Month", "Total"},
    )
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"features-report-{report['month']}.pdf",
    )


@app.route("/features-report-monthly-totals")
def features_report_monthly_totals():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    default_start_month, default_end_month = get_feature_report_graph_range()
    start_month = request.args.get("start_month", default_start_month)
    end_month = request.args.get("end_month", default_end_month)

    try:
        totals = get_feature_report_monthly_totals(start_month, end_month)
    except ValueError:
        return jsonify({"ok": False, "error": "Invalid month range"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    return jsonify({"ok": True, **totals})


@app.route("/features-report-recordings-detail")
def features_report_recordings_detail():

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    month_value = request.args.get("month", datetime.now().strftime("%Y-%m"))

    try:
        selected_month = datetime.strptime(month_value, "%Y-%m")
    except ValueError:
        return jsonify({"ok": False, "error": "Invalid month"}), 400

    try:
        client = get_gspread_client()
        spreadsheet = client.open_by_key(SPREADSHEET_ID)
        config = FEATURE_REPORT_SERVICES["recordings"]
        recordings = get_done_recordings_for_month(selected_month, spreadsheet, config)
        recordings.sort(key=lambda item: (
            item.get("modified_date") or datetime.min,
            item.get("order_id") or "",
            item.get("business_name") or "",
        ))

        rows = [["שם העסק", "מס' הזמנה"]]
        for recording in recordings:
            rows.append([
                recording.get("business_name") or "",
                recording.get("order_id") or "",
            ])

        output = io.StringIO()
        for row in rows:
            output.write(",".join(f'"{str(value).replace(chr(34), chr(34) + chr(34))}"' for value in row))
            output.write("\r\n")

        data = io.BytesIO(("\ufeff" + output.getvalue()).encode("utf-8"))
        data.seek(0)
        return send_file(
            data,
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"recordings_detail_{month_value}.csv",
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/dashboard-data")
def dashboard_data():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")

    register_service_activity("dashboard")

    return jsonify({
        "ok": True,
        "sms": service_dashboard_entry("sms", lambda: len(get_pending_customers())),
        "bot": service_dashboard_entry("bot", lambda: len(get_bot_customers())),
        "recordings": service_dashboard_entry("recordings", get_recordings_waiting_count),
        "f2m": service_dashboard_entry("f2m", lambda: len(get_f2m_customers())),
        "recording_storage": service_dashboard_entry("recording_storage", lambda: len(get_recording_storage_customers())),
        "human_service": service_dashboard_entry("human_service", lambda: len(get_human_service_customers())),
        "support_tickets": service_dashboard_entry(
            "support_tickets",
            lambda: len([t for t in load_support_tickets("support") if support_ticket_is_open(t)]),
        ),
        "pais_tickets": service_dashboard_entry(
            "pais_tickets",
            lambda: len([t for t in load_support_tickets("pais") if support_ticket_is_open(t)]),
        ),
        "hot_tickets": service_dashboard_entry(
            "hot_tickets",
            lambda: len([t for t in load_support_tickets("hot-kiryot") if support_ticket_is_open(t)]),
        ),
        "nastia_tickets": service_dashboard_entry(
            "nastia_tickets",
            lambda: len([
                t for t in load_support_tickets()
                if board_supports_coordination(t.get("board_slug")) and status_is_coordination_pending(t.get("status"))
            ]),
        ),
    })


def render_ticket_board_page(board_slug):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    board = get_ticket_board(board_slug)
    register_service_activity(support_page_key(board_slug))
    allowed_pages = allowed_pages_for_current_user()
    board_page_key = support_page_key(board["slug"])
    if not user_can_access_page(board_page_key):
        return redirect(first_allowed_route())
    can_write_board = current_user_can_write()
    assigned_technician_mode = support_user_is_assigned_technician()
    hot_submitter_mode = support_user_is_hot_submitter()
    return render_template(
        "support_tickets.html",
        current_user=session.get("username", ""),
        is_admin=support_user_is_admin(),
        support_user=support_user_name(),
        support_users=support_ticket_assignee_choices(),
        technician_users=technician_support_user_choices(),
        ticket_boards=load_ticket_boards(),
        ticket_board=board,
        page_mode="board",
        page_title=board["name"],
        page_subtitle=board["name"],
        page_icon_path=board.get("icon_path") or "",
        ticket_queue="",
        show_create_button=not assigned_technician_mode and can_write_board,
        show_pais_report=board_has_coordination_report(board["slug"]) and not assigned_technician_mode and not hot_submitter_mode,
        service_types=SUPPORT_SERVICE_TYPES,
        ticket_types=SUPPORT_TICKET_TYPES,
        priorities=SUPPORT_PRIORITIES,
        support_delivery_options=SUPPORT_DELIVERY_OPTIONS,
        support_customer_types=SUPPORT_CUSTOMER_TYPES,
        support_statuses=SUPPORT_STATUSES,
        pais_statuses=PAIS_STATUSES,
        nastia_notification_email=configured_nastia_notification_email(),
        ticket_operator_mode="assigned_technician" if assigned_technician_mode else "default",
        can_upload_ticket_attachments=can_write_board,
        can_manage_existing_ticket_attachments=can_write_board and not hot_submitter_mode,
        can_delete_ticket_attachments=can_write_board and not assigned_technician_mode and not hot_submitter_mode,
        can_edit_existing_tickets=can_write_board and not hot_submitter_mode,
        can_view_board_report=board_has_coordination_report(board["slug"]) and not assigned_technician_mode and not hot_submitter_mode,
        can_delete_tickets=current_session_email_local() in {"admin", "zura"},
        default_ticket_scope="my" if assigned_technician_mode else "all",
        current_user_email=(session.get("username") or session.get("email") or ""),
        current_user_full_name=(session.get("full_name") or ""),
        push_enabled=web_push_enabled(),
        push_public_key=configured_web_push_vapid_public_key(),
        access_level=current_user_access_level(),
        can_write_board=can_write_board,
        can_access_home=can_access_home_dashboard(),
        can_access_support="support_tickets" in allowed_pages,
        can_access_pais="pais_tickets" in allowed_pages,
        can_access_hot="hot_tickets" in allowed_pages,
        can_access_nastia="nastia_tickets" in allowed_pages,
        ticket_board_links_count=sum(1 for key in ("support_tickets", "pais_tickets", "hot_tickets", "nastia_tickets") if key in allowed_pages),
    )


@app.route("/support-tickets")
def support_tickets_page():
    return render_ticket_board_page("support")


@app.route("/support-tickets-storage-health")
def support_tickets_storage_health():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not support_user_is_admin():
        return jsonify({"ok": False, "message": "Admin access required"}), 403

    diagnostics = recent_attachment_diagnostics(limit=5)
    attachment_mode = "supabase" if supabase_storage_enabled() else "local"
    warning = ""
    if running_on_vercel() and attachment_mode == "local":
        warning = (
            "Attachments are currently using local storage on Vercel. "
            "Set SUPABASE_STORAGE_BUCKET to keep uploaded images available."
        )

    return jsonify({
        "ok": True,
        "runtime": {
            "on_vercel": running_on_vercel(),
            "ticketing_uses_supabase": supabase_ticketing_enabled(),
            "storage_uses_supabase": supabase_storage_enabled(),
            "supabase_url_configured": bool(SUPABASE_URL),
            "supabase_key_configured": bool(SUPABASE_KEY),
            "supabase_storage_bucket_configured": bool(SUPABASE_STORAGE_BUCKET),
            "supabase_storage_bucket": SUPABASE_STORAGE_BUCKET,
            "supabase_bucket_url_configured": bool(SUPABASE_BUCKET_URL),
            "supabase_bucket_region_configured": bool(SUPABASE_BUCKET_REGION),
            "supabase_bucket_access_key_configured": bool(SUPABASE_BUCKET_ACCESS_KEY),
            "supabase_bucket_secret_key_configured": bool(SUPABASE_BUCKET_SECRET_KEY),
            "attachment_mode": attachment_mode,
            "warning": warning,
        },
        "recent_attachments": diagnostics["items"],
        "load_error": diagnostics["load_error"],
    })


@app.route("/pais-tickets")
def pais_tickets_page():
    return render_ticket_board_page("pais")


@app.route("/hot-kiryot-tickets")
def hot_kiryot_tickets_page():
    return render_ticket_board_page("hot-kiryot")


@app.route("/nastia-tickets")
def nastia_tickets_page():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if support_user_is_assigned_technician() or not user_can_access_page("nastia_tickets"):
        return redirect(first_allowed_route())
    board = get_ticket_board("pais")
    register_service_activity("nastia_tickets")
    allowed_pages = allowed_pages_for_current_user()
    can_write_board = current_user_can_write()
    return render_template(
        "support_tickets.html",
        current_user=session.get("username", ""),
        is_admin=support_user_is_admin(),
        support_user=support_user_name(),
        support_users=support_ticket_assignee_choices(),
        technician_users=technician_support_user_choices(),
        ticket_boards=load_ticket_boards(),
        ticket_board=board,
        page_mode="nastia",
        page_title="נסטיה",
        page_subtitle="תאום ביקורי טכנאי",
        page_icon_path=board.get("icon_path") or "",
        ticket_queue="nastia",
        show_create_button=False,
        show_pais_report=False,
        service_types=SUPPORT_SERVICE_TYPES,
        ticket_types=SUPPORT_TICKET_TYPES,
        priorities=SUPPORT_PRIORITIES,
        support_delivery_options=SUPPORT_DELIVERY_OPTIONS,
        support_customer_types=SUPPORT_CUSTOMER_TYPES,
        support_statuses=SUPPORT_STATUSES,
        pais_statuses=PAIS_STATUSES,
        nastia_notification_email=configured_nastia_notification_email(),
        ticket_operator_mode="default",
        can_upload_ticket_attachments=True,
        can_manage_existing_ticket_attachments=True,
        can_delete_ticket_attachments=True,
        can_edit_existing_tickets=True,
        can_view_board_report=False,
        can_delete_tickets=current_session_email_local() in {"admin", "zura"},
        default_ticket_scope="all",
        current_user_email=(session.get("username") or session.get("email") or ""),
        current_user_full_name=(session.get("full_name") or ""),
        push_enabled=web_push_enabled(),
        push_public_key=configured_web_push_vapid_public_key(),
        access_level=current_user_access_level(),
        can_write_board=can_write_board,
        can_access_home=can_access_home_dashboard(),
        can_access_support="support_tickets" in allowed_pages,
        can_access_pais="pais_tickets" in allowed_pages,
        can_access_hot="hot_tickets" in allowed_pages,
        can_access_nastia="nastia_tickets" in allowed_pages,
        ticket_board_links_count=sum(1 for key in ("support_tickets", "pais_tickets", "hot_tickets", "nastia_tickets") if key in allowed_pages),
    )


def _support_tickets_base_visible_rows(tickets, queue_slug, current_support_user, assigned_technician_mode):
    visible = list(tickets)
    if queue_slug == "nastia":
        visible = [ticket for ticket in visible if pais_ticket_is_coordination(ticket)]
    if assigned_technician_mode:
        visible = [
            ticket for ticket in visible
            if assigned_technician_can_access_ticket(ticket, current_support_user)
        ]
    return visible


def _support_tickets_apply_filters(
    tickets,
    board_slug,
    queue_slug,
    scope,
    status_filter,
    assignee_filter,
    worker_filter,
    priority_filter,
    date_from,
    date_to,
    search,
    current_support_user,
    assigned_technician_mode,
):
    filtered = _support_tickets_base_visible_rows(
        tickets,
        queue_slug,
        current_support_user,
        assigned_technician_mode,
    )

    effective_scope = "my" if assigned_technician_mode else scope
    effective_assignee_filter = "" if assigned_technician_mode else assignee_filter

    if effective_scope == "my":
        if assigned_technician_mode:
            filtered = [
                ticket for ticket in filtered
                if assigned_technician_can_access_ticket(ticket, current_support_user)
            ]
        else:
            filtered = [ticket for ticket in filtered if ticket.get("assigned_to") == current_support_user]
    elif effective_scope == "unassigned":
        filtered = [ticket for ticket in filtered if not ticket.get("assigned_to")]

    if status_filter:
        filtered = [ticket for ticket in filtered if ticket_matches_status_filter(ticket, status_filter)]
    if effective_assignee_filter:
        filtered = [ticket for ticket in filtered if ticket.get("assigned_to") == effective_assignee_filter]
    if worker_filter:
        filtered = [ticket for ticket in filtered if ticket_owner_name(ticket) == worker_filter]
    if priority_filter:
        filtered = [ticket for ticket in filtered if ticket.get("priority") == priority_filter]

    parsed_date_from = parse_date_filter(date_from, end_of_day=False)
    parsed_date_to = parse_date_filter(date_to, end_of_day=True)
    if parsed_date_from and not parsed_date_to:
        parsed_date_to = israel_now().replace(hour=23, minute=59, second=59, microsecond=0)
    filtered = filter_tickets_by_created_range(
        filtered,
        parsed_date_from,
        parsed_date_to,
    )

    if search:
        if board_slug == "pais":
            filtered = [
                ticket for ticket in filtered
                if (
                    search in str((ticket.get("details") or {}).get("terminal_number") or "").lower()
                    or search in str((ticket.get("details") or {}).get("address") or "").lower()
                )
            ]
        elif board_slug == "hot-kiryot":
            filtered = [
                ticket for ticket in filtered
                if any(
                    search in str((ticket.get("details") or {}).get(field_name) or "").lower()
                    for field_name in ("call_number", "customer_name", "address", "line_code", "issue_summary")
                )
                or search in str(ticket.get("ticket_id") or "").lower()
                or search in str(ticket.get("id") or "").lower()
            ]
        else:
            filtered = [
                ticket for ticket in filtered
                if search in json.dumps(ticket, ensure_ascii=False).lower()
            ]

    return filtered


def _sort_support_tickets_for_response(tickets, queue_slug):
    if queue_slug == "nastia":
        tickets.sort(
            key=lambda item: (
                0 if normalize_ticket_status(item.get("board_slug"), item.get("status")) in {"ממתין", COORDINATION_PENDING_STATUS} else 1,
                -int(item.get("id") or 0),
            )
        )
    else:
        tickets.sort(key=lambda item: int(item.get("id") or 0), reverse=True)
    return tickets


def _build_support_tickets_meta_payload(
    board_slug,
    queue_slug,
    scope,
    status_filter,
    assignee_filter,
    worker_filter,
    priority_filter,
    date_from,
    date_to,
    search,
    current_support_user,
    assigned_technician_mode,
):
    meta_source_tickets = load_support_tickets(include_related=False) if queue_slug == "nastia" else load_support_tickets(board_slug, include_related=False)
    base_tickets = _support_tickets_base_visible_rows(
        meta_source_tickets,
        queue_slug,
        current_support_user,
        assigned_technician_mode,
    )
    filtered_tickets = _support_tickets_apply_filters(
        meta_source_tickets,
        board_slug,
        queue_slug,
        scope,
        status_filter,
        assignee_filter,
        worker_filter,
        priority_filter,
        date_from,
        date_to,
        search,
        current_support_user,
        assigned_technician_mode,
    )

    return {
        "stats": support_ticket_stats(base_tickets, current_support_user),
        "next_id": f"#{next_support_ticket_id():04d}",
        "current_user": current_support_user,
        "board": get_ticket_board(board_slug),
        "users": support_ticket_assignee_choices(filtered_tickets),
        "statuses": board_statuses(board_slug),
    }


@app.route("/support-tickets-data")
def support_tickets_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    board_slug = (request.args.get("board") or "support").strip().lower()
    queue_slug = (request.args.get("queue") or "").strip().lower()
    page_key = support_page_key(board_slug, queue_slug)
    if not user_can_access_page(page_key):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")

    register_service_activity(page_key)

    batch_size_raw = (request.args.get("batch_size") or "200").strip()
    try:
        batch_size = max(50, min(int(batch_size_raw), 500))
    except ValueError:
        batch_size = 200

    before_id_raw = (request.args.get("before_id") or "").strip()
    try:
        before_id = int(before_id_raw) if before_id_raw else None
    except ValueError:
        before_id = None

    response_mode = (request.args.get("window") or "all").strip().lower()
    return_summaries = str(request.args.get("summaries") or "").strip().lower() in {"1", "true", "yes"}
    include_meta = str(request.args.get("include_meta") or "1").strip().lower() in {"1", "true", "yes"}
    scope = (request.args.get("scope") or "all").strip().lower()
    status_filter = (request.args.get("status") or "").strip()
    assignee_filter = (request.args.get("assignee") or "").strip()
    worker_filter = canonical_support_user_name((request.args.get("worker") or "").strip())
    priority_filter = (request.args.get("priority") or "").strip()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    search = (request.args.get("search") or "").strip().lower()
    if search and response_mode == "current_month":
        response_mode = "all"
    current_support_user = support_user_name()
    assigned_technician_mode = support_user_is_assigned_technician()
    current_month_start = israel_now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    load_kwargs = {}
    if response_mode == "current_month":
        if queue_slug != "nastia":
            load_kwargs["created_from"] = current_month_start
    elif response_mode == "older":
        load_kwargs["created_before"] = current_month_start
        load_kwargs["limit"] = batch_size
        if before_id:
            load_kwargs["before_id"] = before_id
    elif before_id:
        load_kwargs["before_id"] = before_id
        load_kwargs["limit"] = batch_size
    if return_summaries:
        load_kwargs["include_related"] = False

    tickets = load_support_tickets(**load_kwargs) if queue_slug == "nastia" else load_support_tickets(board_slug, **load_kwargs)
    if response_mode == "current_month" and queue_slug == "nastia":
        # Pending coordination stays actionable until scheduled, regardless of
        # the month in which the ticket was opened.
        tickets = [
            ticket for ticket in tickets
            if status_is_coordination_pending(ticket.get("status"))
            or (
                parse_support_ticket_datetime(ticket.get("created_at"))
                or datetime.min.replace(tzinfo=ZoneInfo("Asia/Jerusalem"))
            ) >= current_month_start
        ]
    filtered = _support_tickets_apply_filters(
        tickets,
        board_slug,
        queue_slug,
        scope,
        status_filter,
        assignee_filter,
        worker_filter,
        priority_filter,
        date_from,
        date_to,
        search,
        current_support_user,
        assigned_technician_mode,
    )
    filtered = _sort_support_tickets_for_response(filtered, queue_slug)

    has_more = False
    next_before_id = None
    if response_mode == "older" and filtered:
        next_before_id = min(int(item.get("id") or 0) for item in filtered)
        older_probe_kwargs = {
            "created_before": current_month_start,
            "before_id": next_before_id,
            "limit": 1,
            "include_related": False,
        }
        older_probe = load_support_tickets(**older_probe_kwargs) if queue_slug == "nastia" else load_support_tickets(board_slug, **older_probe_kwargs)
        has_more = bool(older_probe)
    elif response_mode == "current_month":
        older_probe_kwargs = {
            "created_before": current_month_start,
            "limit": 1,
            "include_related": False,
        }
        older_probe = load_support_tickets(**older_probe_kwargs) if queue_slug == "nastia" else load_support_tickets(board_slug, **older_probe_kwargs)
        has_more = bool(older_probe)
        if has_more:
            next_before_id = int(older_probe[0].get("id") or 0)

    response_tickets = [build_support_ticket_summary(ticket) for ticket in filtered] if return_summaries else filtered
    payload = {
        "tickets": response_tickets,
        "background": {
            "mode": response_mode,
            "has_more": has_more,
            "next_before_id": next_before_id,
            "current_month_start": current_month_start.date().isoformat(),
        },
    }
    if include_meta:
        payload.update(_build_support_tickets_meta_payload(
            board_slug,
            queue_slug,
            scope,
            status_filter,
            assignee_filter,
            worker_filter,
            priority_filter,
            date_from,
            date_to,
            search,
            current_support_user,
            assigned_technician_mode,
        ))

    return jsonify(payload)


@app.route("/support-tickets-meta-data")
def support_tickets_meta_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    board_slug = (request.args.get("board") or "support").strip().lower()
    queue_slug = (request.args.get("queue") or "").strip().lower()
    page_key = support_page_key(board_slug, queue_slug)
    if not user_can_access_page(page_key):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")

    register_service_activity(page_key)

    scope = (request.args.get("scope") or "all").strip().lower()
    status_filter = (request.args.get("status") or "").strip()
    assignee_filter = (request.args.get("assignee") or "").strip()
    worker_filter = canonical_support_user_name((request.args.get("worker") or "").strip())
    priority_filter = (request.args.get("priority") or "").strip()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    search = (request.args.get("search") or "").strip().lower()
    current_support_user = support_user_name()
    assigned_technician_mode = support_user_is_assigned_technician()

    return jsonify(_build_support_tickets_meta_payload(
        board_slug,
        queue_slug,
        scope,
        status_filter,
        assignee_filter,
        worker_filter,
        priority_filter,
        date_from,
        date_to,
        search,
        current_support_user,
        assigned_technician_mode,
    ))


@app.route("/support-ticket-detail-data/<ticket_id>")
def support_ticket_detail_data(ticket_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    board_slug = (request.args.get("board") or "support").strip().lower()
    queue_slug = (request.args.get("queue") or "").strip().lower()
    page_key = support_page_key(board_slug, queue_slug)
    if not user_can_access_page(page_key):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")

    register_service_activity(page_key)
    ticket = load_support_ticket(ticket_id, None if queue_slug == "nastia" else board_slug)
    if not ticket:
        return api_error("הקריאה לא נמצאה", 404, "ticket_not_found")
    if queue_slug == "nastia" and not pais_ticket_is_coordination(ticket):
        return api_error("אין הרשאה לגשת לקריאה זו", 403, "access_denied")
    current_support_user = support_user_name()
    if support_user_is_assigned_technician() and not assigned_technician_can_access_ticket(ticket, current_support_user):
        return api_error("אין הרשאה לגשת לקריאה זו", 403, "access_denied")
    ticket["has_full_details"] = True
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/pais-tickets-report-data")
def pais_tickets_report_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    board_slug = (request.args.get("board") or "pais").strip().lower()
    if not board_has_coordination_report(board_slug):
        return jsonify({"ok": False, "message": "Report not enabled"}), 400
    register_service_activity(board_page_key(board_slug))
    status_filter = (request.args.get("status") or "").strip()
    period = (request.args.get("period") or "monthly").strip().lower()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    worker_filter = canonical_support_user_name((request.args.get("worker") or "").strip())
    if period not in {"all", "daily", "weekly", "monthly"}:
        period = "monthly"

    report = build_ticket_board_report(
        load_support_tickets(board_slug),
        status_filter=status_filter,
        period=period,
        date_from_raw=date_from,
        date_to_raw=date_to,
        worker_filter=worker_filter,
    )
    return jsonify({"ok": True, "board": get_ticket_board(board_slug), **report})


@app.route("/pais-tickets-report-export")
def pais_tickets_report_export():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    board_slug = (request.args.get("board") or "pais").strip().lower()
    if not board_has_coordination_report(board_slug):
        return jsonify({"ok": False, "message": "Report not enabled"}), 400
    register_service_activity(board_page_key(board_slug))
    status_filter = (request.args.get("status") or "").strip()
    period = (request.args.get("period") or "monthly").strip().lower()
    export_format = (request.args.get("format") or "csv").strip().lower()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    worker_filter = canonical_support_user_name((request.args.get("worker") or "").strip())
    if period not in {"all", "daily", "weekly", "monthly"}:
        period = "monthly"
    if export_format not in {"csv", "pdf"}:
        export_format = "csv"

    report = build_ticket_board_report(
        load_support_tickets(board_slug),
        status_filter=status_filter,
        period=period,
        date_from_raw=date_from,
        date_to_raw=date_to,
        worker_filter=worker_filter,
    )

    board = get_ticket_board(board_slug)
    rows = build_ticket_board_export_rows(report)
    export_config = ticket_board_export_config(board_slug)
    csv_rows = [export_config["row_mapper"](row) for row in rows]
    report_date_label = f"{report['date_from']}_to_{report['date_to']}" if (report.get("date_from") or report.get("date_to")) else "all_dates"

    if export_format == "pdf":
        pdf_buffer = build_pdf_buffer(
            title=board.get("name") or "דו\"ח קריאות",
            metadata_rows=[
                ("Period", report.get("period") or ""),
                ("Dates", f"{report.get('date_from') or ''} - {report.get('date_to') or ''}"),
                ("Status", report.get("status") or "All"),
                ("Rows", len(rows)),
            ],
            headers=export_config["headers"],
            rows=[export_config["pdf_row_mapper"](row) for row in rows] or [["-", "-", "No rows found for this report."]],
            rtl_columns=export_config["rtl_columns"],
            emphasis_columns={0},
            emphasis_meta_labels={"Dates", "Rows"},
        )
        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"{board_slug}_tickets_{period}_{report_date_label}.pdf",
        )

    csv_text = io.StringIO()
    writer = csv.DictWriter(csv_text, fieldnames=export_config["csv_fields"])
    writer.writeheader()
    for row in csv_rows:
        writer.writerow(row)
    total_row = {field_name: "" for field_name in export_config["csv_fields"]}
    total_row[export_config["csv_fields"][0]] = "TOTAL"
    if len(export_config["csv_fields"]) > 1:
        total_row[export_config["csv_fields"][1]] = len(rows)
    writer.writerow(total_row)

    output = io.BytesIO(("\ufeff" + csv_text.getvalue()).encode("utf-8"))
    output.seek(0)
    return send_file(
        output,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"{board_slug}_tickets_{period}_{report_date_label}.csv",
    )


@app.route("/api/cron/technician-reminders", methods=["GET", "POST"])
def technician_reminders_cron():
    if not technician_reminder_request_authorized():
        return jsonify({"ok": False, "message": "Unauthorized"}), 401

    payload = request.get_json(silent=True) if request.is_json else {}
    force_raw = (
        request.args.get("force")
        or request.form.get("force")
        or (payload or {}).get("force")
        or ""
    )
    reminder_date = (
        request.args.get("date")
        or request.form.get("date")
        or (payload or {}).get("date")
        or ""
    ).strip()
    if reminder_date and not parse_iso_date_value(reminder_date):
        return jsonify({"ok": False, "message": "Invalid date. Use YYYY-MM-DD."}), 400

    result = send_daily_technician_reminders(
        reminder_date=reminder_date or None,
        force=str(force_raw).strip().lower() in {"1", "true", "yes", "on"},
    )
    return jsonify(result), (200 if result.get("ok") else 207)


@app.route("/support-tickets-create", methods=["POST"])
def support_tickets_create():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if support_user_is_assigned_technician():
        return jsonify({"ok": False, "message": "Technician accounts cannot create tickets"}), 403

    board_slug = (request.form.get("board_slug") or "support").strip().lower()
    board = get_ticket_board(board_slug)
    service_type = (request.form.get("service_type") or "").strip()
    domain = (request.form.get("domain") or "").strip()
    ticket_type = (request.form.get("ticket_type") or "").strip()
    priority = (request.form.get("priority") or "Medium").strip()
    description = (request.form.get("description") or "").strip()
    solution = (request.form.get("solution") or "").strip()
    assigned_to = (request.form.get("assigned_to") or "").strip()
    details = {}

    if support_user_is_hot_submitter() and board["slug"] != "hot-kiryot":
        return jsonify({"ok": False, "message": "HOT accounts can only create HOT tickets"}), 403
    if support_user_is_hot_submitter():
        assigned_to = ""

    assigned_to = ticket_display_name(assigned_to)
    if assigned_to and assigned_to not in support_ticket_assignee_set():
        return jsonify({"ok": False, "message": "Invalid assignee"}), 400

    now = israel_now()

    if board["slug"] == "pais":
        terminal_number = (request.form.get("terminal_number") or "").strip()
        address = (request.form.get("address") or "").strip()
        customer_request = (request.form.get("customer_request") or "").strip()
        actions_taken = (request.form.get("actions_taken") or "").strip()
        if not terminal_number:
            return jsonify({"ok": False, "message": "מספר מסוף הוא שדה חובה"}), 400
        if not address:
            return jsonify({"ok": False, "message": "כתובת היא שדה חובה"}), 400
        if not customer_request:
            return jsonify({"ok": False, "message": "פניית לקוח היא שדה חובה"}), 400
        details = {
            "terminal_number": terminal_number,
            "address": address,
            "static_ip": (request.form.get("static_ip") or "").strip(),
            "altura": (request.form.get("altura") or "").strip(),
            "look_back": (request.form.get("look_back") or "").strip(),
            "contact_name": (request.form.get("contact_name") or "").strip(),
            "contact_phone": (request.form.get("contact_phone") or "").strip(),
            "customer_request": customer_request,
            "actions_taken": actions_taken,
            "coordinated_worker": "",
            "visit_date": "",
            "visit_hour_from": "",
            "visit_hour_to": "",
            "visit_summary": "",
            "failure_notes": "",
        }
        service_type = board["name"]
        domain = ""
        priority = "Medium"
        ticket_type = "שירות"
        description = ""
        solution = ""
    elif board["slug"] == "support":
        if ticket_type not in SUPPORT_TICKET_TYPES:
            return jsonify({"ok": False, "message": "Invalid ticket type"}), 400
        if priority not in SUPPORT_PRIORITIES:
            return jsonify({"ok": False, "message": "Invalid priority"}), 400
        if service_type == "מרכזייה" and not domain:
            return jsonify({"ok": False, "message": "Domain is required for מרכזייה"}), 400
        if not description:
            return jsonify({"ok": False, "message": "Description is required"}), 400
        service_mode = (request.form.get("service_mode") or "").strip()
        if service_mode and service_mode not in SUPPORT_DELIVERY_OPTIONS:
            return jsonify({"ok": False, "message": "Invalid service mode"}), 400
        customer_type = (request.form.get("customer_type") or "").strip()
        if customer_type and customer_type not in SUPPORT_CUSTOMER_TYPES:
            return jsonify({"ok": False, "message": "Invalid customer type"}), 400
        business_name = (request.form.get("business_name") or "").strip()
        service_contact = (request.form.get("service_contact") or "").strip()
        service_address = (request.form.get("service_address") or "").strip()
        if service_mode and not all([business_name, service_contact, service_address]):
            return jsonify({"ok": False, "message": "יש למלא שם העסק, איש קשר וכתובת עבור סוג הטיפול שנבחר"}), 400
        details = {
            "customer_type": customer_type,
            "service_mode": service_mode,
            "business_name": business_name,
            "service_contact": service_contact,
            "service_address": service_address,
            "coordinated_worker": "",
            "visit_date": "",
            "visit_hour_from": "",
            "visit_hour_to": "",
            "visit_summary": "",
            "failure_notes": "",
        }
    elif board["slug"] == "hot-kiryot":
        call_number = (request.form.get("call_number") or "").strip()
        address = (request.form.get("address") or "").strip()
        customer_name = (request.form.get("customer_name") or "").strip()
        issue_summary = (request.form.get("issue_summary") or "").strip()
        if not call_number:
            return jsonify({"ok": False, "message": "מספר קריאה הוא שדה חובה"}), 400
        if not address:
            return jsonify({"ok": False, "message": "כתובת היא שדה חובה"}), 400
        if not customer_name:
            return jsonify({"ok": False, "message": "שם לקוח הוא שדה חובה"}), 400
        if not issue_summary:
            return jsonify({"ok": False, "message": "מהות התקלה היא שדה חובה"}), 400
        details = {
            "opened_at": (request.form.get("opened_at") or "").strip(),
            "call_number": call_number,
            "opened_by": (request.form.get("opened_by") or "").strip(),
            "customer_id": (request.form.get("customer_id") or "").strip(),
            "customer_name": customer_name,
            "line_code": (request.form.get("line_code") or "").strip(),
            "address": address,
            "on_site_contact": (request.form.get("on_site_contact") or "").strip(),
            "technical_contact": (request.form.get("technical_contact") or "").strip(),
            "availability_hours": (request.form.get("availability_hours") or "").strip(),
            "remote_checks": (request.form.get("remote_checks") or "").strip(),
            "issue_summary": issue_summary,
            "technician_actions": (request.form.get("technician_actions") or "").strip(),
            "equipment_type": (request.form.get("equipment_type") or "").strip(),
            "service_agreement": (request.form.get("service_agreement") or "").strip(),
            "technical_notes": (request.form.get("technical_notes") or "").strip(),
            "coordinated_worker": "",
            "visit_date": "",
            "visit_hour_from": "",
            "visit_hour_to": "",
            "visit_summary": "",
            "failure_notes": "",
        }
        service_type = board["name"]
        domain = ""
        priority = "Medium"
        ticket_type = "שירות"
        description = ""
        solution = ""
    else:
        if ticket_type not in SUPPORT_TICKET_TYPES:
            return jsonify({"ok": False, "message": "Invalid ticket type"}), 400
        if priority not in SUPPORT_PRIORITIES:
            return jsonify({"ok": False, "message": "Invalid priority"}), 400
        if service_type == "מרכזייה" and not domain:
            return jsonify({"ok": False, "message": "Domain is required for מרכזייה"}), 400
        if not description:
            return jsonify({"ok": False, "message": "Description is required"}), 400

    ticket_payload = {
        "created_at": now.isoformat(timespec="seconds"),
        "created_at_display": now.strftime("%d/%m/%Y %H:%M"),
        "creator": support_user_name(),
        "board_slug": board["slug"],
        "ticket_type": ticket_type,
        "service_type": service_type,
        "domain": domain,
        "priority": priority,
        "description": description,
        "solution": solution,
        "status": normalize_ticket_status(board["slug"], "ממתין" if board_supports_coordination(board["slug"]) else "Waiting"),
        "assigned_to": assigned_to,
        "details": details,
    }

    attachment_files = [file_storage for file_storage in request.files.getlist("attachments") if file_storage and file_storage.filename]
    if not attachment_files:
        legacy_attachment = request.files.get("attachment")
        if legacy_attachment and legacy_attachment.filename:
            attachment_files.append(legacy_attachment)

    duplicate_ticket = find_recent_duplicate_support_ticket(ticket_payload, attachment_files=attachment_files)
    if duplicate_ticket:
        return jsonify({"ok": True, "ticket": duplicate_ticket, "duplicate": True})

    try:
        ticket = create_support_ticket_record(ticket_payload, attachment_files=attachment_files)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502

    maybe_notify_ticket_assignment(None, ticket)
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/support-tickets-update", methods=["POST"])
def support_tickets_update():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if support_user_is_hot_submitter():
        return jsonify({"ok": False, "message": "HOT accounts can only view tickets and create new ones"}), 403

    payload = request.get_json(silent=True) or {}
    actor = support_user_name()
    target_ticket = None

    if support_user_is_assigned_technician():
        target_ticket = find_support_ticket(load_support_tickets(), payload.get("ticket_id"))
        if not target_ticket:
            return jsonify({"ok": False, "message": "Ticket not found"}), 404
        if not assigned_technician_can_access_ticket(target_ticket, actor):
            return jsonify({"ok": False, "message": "Access denied"}), 403
        if "assigned_to" in payload:
            return jsonify({"ok": False, "message": "Technician accounts cannot reassign tickets"}), 403
        status = normalize_ticket_status(target_ticket.get("board_slug"), payload.get("status"))
        payload["status"] = status
        if status not in assigned_technician_allowed_statuses():
            return jsonify({"ok": False, "message": "Technician accounts can only set status to בוצע או נכשל"}), 403
        if status == "נכשל" and not isinstance(payload.get("details"), dict):
            return jsonify({"ok": False, "message": "יש למלא סיבת כשל"}), 400
        if "details" in payload:
            details = payload.get("details")
            if not isinstance(details, dict):
                return jsonify({"ok": False, "message": "Invalid details payload"}), 400
            allowed_detail_fields = {"failure_notes", "visit_summary"}
            if (target_ticket.get("board_slug") or "").strip().lower() == "pais":
                allowed_detail_fields.add("actions_taken")
            disallowed_fields = {
                field_name for field_name, value in details.items()
                if field_name not in allowed_detail_fields and str(value or "").strip()
            }
            if disallowed_fields:
                return jsonify({"ok": False, "message": "Technician accounts can only update allowed ticket notes"}), 403
            if status == "נכשל" and not str(details.get("failure_notes") or "").strip():
                return jsonify({"ok": False, "message": "יש למלא סיבת כשל"}), 400

    if "details" in payload and isinstance(payload.get("details"), dict):
        target_ticket = target_ticket or find_support_ticket(load_support_tickets(), payload.get("ticket_id"))
        details = dict((target_ticket or {}).get("details") or {})
        details.update(payload["details"])
        payload["details"] = details
        rescheduling_from_nastia = (
            board_supports_coordination((target_ticket or {}).get("board_slug"))
            and (request_targets_nastia_queue(payload) or actor_can_trigger_nastia_notification(actor))
            and coordination_ticket_has_complete_details({"details": details})
            and coordination_ticket_details_changed(target_ticket, {"details": details})
            and not payload.get("send_nastia_cancellation_notification")
        )
        if rescheduling_from_nastia:
            previous_details = (target_ticket or {}).get("details") or {}
            old_start = parse_visit_hour(previous_details.get("visit_hour_from"))
            old_end = parse_visit_hour(previous_details.get("visit_hour_to"))
            # A legacy one-hour visit can be reassigned directly. Upgrade its
            # unchanged hours to the current two-hour window on rescheduling.
            if (
                old_start and old_end and old_end - old_start == timedelta(hours=1)
                and all(details.get(field) == previous_details.get(field)
                        for field in ("visit_hour_from", "visit_hour_to"))
            ):
                details["visit_hour_to"] = (old_start + timedelta(hours=2)).strftime("%H:%M")
            if not payload.get("status") or normalize_ticket_status(
                (target_ticket or {}).get("board_slug"), payload.get("status")
            ) == normalize_ticket_status((target_ticket or {}).get("board_slug"), (target_ticket or {}).get("status")):
                payload["status"] = "תואם"
        if all([
            (details.get("coordinated_worker") or "").strip(),
            (details.get("visit_date") or "").strip(),
            (details.get("visit_hour_from") or "").strip(),
            (details.get("visit_hour_to") or "").strip(),
        ]) and not (payload.get("status") or "").strip():
            payload["status"] = "תואם"
        elif (
            bool(payload.get("send_nastia_cancellation_notification"))
            and not any([
                (details.get("coordinated_worker") or "").strip(),
                (details.get("visit_date") or "").strip(),
                (details.get("visit_hour_from") or "").strip(),
                (details.get("visit_hour_to") or "").strip(),
            ])
        ):
            payload["status"] = COORDINATION_PENDING_STATUS

    available_technicians = technician_support_user_set()
    available_assignees = support_ticket_assignee_set()

    if "assigned_to" in payload:
        assigned_to = ticket_display_name((payload.get("assigned_to") or "").strip())
        payload["assigned_to"] = assigned_to
        if assigned_to and assigned_to not in available_assignees:
            return jsonify({"ok": False, "message": "Invalid assignee"}), 400

    if "status" in payload:
        target_ticket = target_ticket or find_support_ticket(load_support_tickets(), payload.get("ticket_id"))
        status = normalize_ticket_status((target_ticket or {}).get("board_slug"), payload.get("status"))
        payload["status"] = status
        if status not in ALL_TICKET_STATUSES:
            return jsonify({"ok": False, "message": "Invalid status"}), 400
        if status == CANCELLED_TICKET_STATUS:
            if not support_user_can_set_cancelled_status(actor):
                return jsonify({"ok": False, "message": "Only Admin or Nastya can set status to בוטל"}), 403
            current_status = normalize_ticket_status((target_ticket or {}).get("board_slug"), (target_ticket or {}).get("status"))
            if current_status == "בוצע":
                return jsonify({"ok": False, "message": "לא ניתן להעביר קריאה עם סטטוס בוצע לסטטוס בוטל"}), 400
            details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
            details.update({
                "coordinated_worker": "",
                "visit_date": "",
                "visit_hour_from": "",
                "visit_hour_to": "",
            })
            payload["details"] = details
            payload["send_nastia_cancellation_notification"] = True
    if "details" in payload and isinstance(payload.get("details"), dict):
        details = payload["details"]
        customer_type = (details.get("customer_type") or "").strip()
        if customer_type and customer_type not in SUPPORT_CUSTOMER_TYPES:
            return jsonify({"ok": False, "message": "Invalid customer type"}), 400
        service_mode = (details.get("service_mode") or "").strip()
        if service_mode and service_mode not in SUPPORT_DELIVERY_OPTIONS:
            return jsonify({"ok": False, "message": "Invalid service mode"}), 400
        if service_mode and not all([
            (details.get("business_name") or "").strip(),
            (details.get("service_contact") or "").strip(),
            (details.get("service_address") or "").strip(),
        ]):
            return jsonify({"ok": False, "message": "יש למלא שם העסק, איש קשר וכתובת עבור סוג הטיפול שנבחר"}), 400
        coordinated_worker = canonical_support_user_name((details.get("coordinated_worker") or "").strip())
        details["coordinated_worker"] = coordinated_worker
        visit_date = (details.get("visit_date") or "").strip()
        visit_hour_from = (details.get("visit_hour_from") or "").strip()
        visit_hour_to = (details.get("visit_hour_to") or "").strip()
        if coordinated_worker and coordinated_worker not in available_technicians:
            return jsonify({"ok": False, "message": "Invalid coordinated worker"}), 400
        if any([coordinated_worker, visit_date, visit_hour_from, visit_hour_to]) and not all([coordinated_worker, visit_date, visit_hour_from, visit_hour_to]):
            return jsonify({"ok": False, "message": "יש למלא עובד, תאריך ושעת ביקור מלאה"}), 400
        if visit_hour_from or visit_hour_to:
            previous_details = (target_ticket or {}).get("details") or {}
            unchanged_slot = bool(target_ticket) and all(
                (details.get(field) or "").strip() == (previous_details.get(field) or "").strip()
                for field in ("coordinated_worker", "visit_date", "visit_hour_from", "visit_hour_to")
            )
            if not unchanged_slot and not visit_slot_is_valid(visit_hour_from, visit_hour_to):
                return jsonify({"ok": False, "message": "יש לבחור חלון תיאום של שעתיים בין 09:00 ל-18:00"}), 400
        conflicting_ticket = coordination_slot_conflicts(
            payload.get("ticket_id"),
            coordinated_worker,
            visit_date,
            visit_hour_from,
            visit_hour_to,
        )
        if conflicting_ticket:
            return jsonify({
                "ok": False,
                "message": f"העובד {coordinated_worker} כבר תפוס בתאריך {visit_date} בין {visit_hour_from} ל-{visit_hour_to}",
            }), 400
        if (payload.get("status") or "").strip() == "נכשל" and not (details.get("failure_notes") or "").strip():
            return jsonify({"ok": False, "message": "יש למלא סיבת כשל"}), 400
    previous_ticket = find_support_ticket(load_support_tickets(), payload.get("ticket_id"))
    try:
        ticket = update_support_ticket_record(payload.get("ticket_id"), payload, actor)
    except LookupError:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    maybe_notify_ticket_assignment(previous_ticket, ticket)
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/push-subscriptions/subscribe", methods=["POST"])
def push_subscriptions_subscribe():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not allowed_pages_for_current_user().intersection(TICKETS_ONLY_ALLOWED_PAGES):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")
    if not web_push_enabled():
        return jsonify({"ok": False, "message": "Push notifications are not configured"}), 503

    payload = request.get_json(silent=True) or {}
    subscription = payload.get("subscription")
    normalized_subscription = normalize_push_subscription(subscription)
    if not normalized_subscription:
        return jsonify({"ok": False, "message": "Invalid push subscription"}), 400

    try:
        upsert_push_subscription(
            normalized_subscription,
            user_email=(session.get("username") or session.get("email") or ""),
            support_user=support_user_name(),
            full_name=(session.get("full_name") or support_user_name() or ""),
            user_agent=request.headers.get("User-Agent") or "",
        )
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True})


@app.route("/push-subscriptions/unsubscribe", methods=["POST"])
def push_subscriptions_unsubscribe():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not allowed_pages_for_current_user().intersection(TICKETS_ONLY_ALLOWED_PAGES):
        return api_error("אין הרשאה לגשת לעמוד זה", 403, "access_denied")

    payload = request.get_json(silent=True) or {}
    endpoint = ""
    subscription = payload.get("subscription") if isinstance(payload, dict) else None
    if isinstance(subscription, dict):
        endpoint = str(subscription.get("endpoint") or "").strip()
    if not endpoint:
        endpoint = str(payload.get("endpoint") or "").strip()
    if not endpoint:
        return jsonify({"ok": False, "message": "Missing endpoint"}), 400

    try:
        deactivate_push_subscription(endpoint)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True})


@app.route("/support-users-send-test-push", methods=["POST"])
def support_users_send_test_push():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if not support_user_is_admin():
        return jsonify({"ok": False, "message": "Admin access required"}), 403
    if not web_push_enabled():
        return jsonify({"ok": False, "message": "Push notifications are not configured"}), 503

    payload = request.get_json(silent=True) or {}
    support_user = str(payload.get("support_user") or "").strip()
    if not support_user:
        return jsonify({"ok": False, "message": "Missing support_user"}), 400

    normalized_support_user = canonical_support_user_name(support_user)
    title = str(payload.get("title") or "בדיקת Push").strip() or "בדיקת Push"
    body = str(payload.get("body") or f"בדיקת push עבור {normalized_support_user}").strip() or f"בדיקת push עבור {normalized_support_user}"
    url = str(payload.get("url") or "/support-tickets").strip() or "/support-tickets"
    notification_payload = {
        "title": title,
        "body": body,
        "tag": f"support-test-{normalized_support_user or secrets.token_hex(4)}",
        "icon": "/brand/nimbus-logo.png",
        "badge": "/brand/nimbus-logo.png",
        "url": url,
        "ticketId": "",
        "ticketNumber": "",
        "boardSlug": "support",
        "boardName": "בדיקה",
        "supportUser": normalized_support_user,
    }

    try:
        result = send_support_user_push_notification(normalized_support_user, notification_payload)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502

    status_code = 200 if result.get("ok") else 409
    return jsonify({
        "ok": bool(result.get("ok")),
        "support_user": normalized_support_user,
        "sent": int(result.get("sent") or 0),
        "subscriptions": int(result.get("subscriptions") or 0),
        "reason": result.get("reason") or "",
    }), status_code


@app.route("/support-tickets-send-email", methods=["POST"])
def support_tickets_send_email():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if not support_user_is_admin():
        return jsonify({"ok": False, "message": "Admin access required"}), 403

    payload = request.get_json(silent=True) or {}
    ticket_id = payload.get("ticket_id")
    to_address = str(payload.get("email") or "").strip()
    if not email_address_is_valid(to_address):
        return jsonify({"ok": False, "message": "יש להזין כתובת מייל תקינה"}), 400

    ticket = find_support_ticket(load_support_tickets(), ticket_id)
    if not ticket:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404

    try:
        send_support_ticket_email_to_address(ticket, to_address)
    except Exception as exc:
        return jsonify({"ok": False, "message": user_friendly_email_error(exc) or str(exc)}), 502

    return jsonify({"ok": True, "message": "מייל נשלח בהצלחה"})


@app.route("/support-tickets-attachments", methods=["POST"])
def support_tickets_attachments():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if support_user_is_hot_submitter():
        return jsonify({"ok": False, "message": "HOT accounts cannot modify existing tickets"}), 403

    ticket_id = (request.form.get("ticket_id") or "").strip()
    if support_user_is_assigned_technician():
        target_ticket = find_support_ticket(load_support_tickets(), ticket_id)
        if not target_ticket:
            return jsonify({"ok": False, "message": "Ticket not found"}), 404
        if not assigned_technician_can_access_ticket(target_ticket):
            return jsonify({"ok": False, "message": "Access denied"}), 403

    attachment_files = [file_storage for file_storage in request.files.getlist("attachments") if file_storage and file_storage.filename]
    if not attachment_files:
        legacy_attachment = request.files.get("attachment")
        if legacy_attachment and legacy_attachment.filename:
            attachment_files.append(legacy_attachment)

    try:
        ticket = append_support_ticket_attachments(ticket_id, attachment_files)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except LookupError:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/support-tickets-field-report", methods=["POST"])
def support_tickets_field_report():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if not support_user_is_assigned_technician():
        return jsonify({"ok": False, "message": "Technician access required"}), 403

    payload = request.get_json(silent=True) or {}
    area_photo_files = []
    if not payload and request.form:
        raw_payload = (request.form.get("payload") or "").strip()
        if raw_payload:
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError as exc:
                return jsonify({"ok": False, "message": f"Invalid payload: {exc}"}), 400
        else:
            payload = request.form.to_dict(flat=True)
    if request.files:
        area_photo_files = [
            file_storage
            for file_storage in request.files.getlist("area_photos")
            if file_storage and file_storage.filename
        ]
    ticket_id = payload.get("ticket_id")
    target_ticket = find_support_ticket(load_support_tickets(), ticket_id)
    if not target_ticket:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404
    if not assigned_technician_can_access_ticket(target_ticket):
        return jsonify({"ok": False, "message": "Access denied"}), 403
    if (target_ticket.get("board_slug") or "").strip().lower() not in FIELD_REPORT_SUPPORTED_BOARD_SLUGS:
        return jsonify({"ok": False, "message": "טופס החתמה נתמך רק בקריאות הוט ופיס"}), 400

    try:
        ticket = save_hot_field_report(ticket_id, support_user_name(), payload, area_photo_files=area_photo_files)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except LookupError:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/support-tickets-attachment-delete", methods=["POST"])
def support_tickets_attachment_delete():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if support_user_is_hot_submitter():
        return jsonify({"ok": False, "message": "HOT accounts cannot modify existing tickets"}), 403
    if support_user_is_assigned_technician():
        return jsonify({"ok": False, "message": "Technician accounts cannot delete attachments"}), 403

    payload = request.get_json(silent=True) or {}
    try:
        ticket = delete_support_ticket_attachment(
            payload.get("ticket_id"),
            payload.get("folder"),
            payload.get("saved_name"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    except LookupError as exc:
        message = str(exc) or "Attachment not found"
        status = 404
        if "ticket" in message.lower():
            message = "Ticket not found"
        else:
            message = "Attachment not found"
        return jsonify({"ok": False, "message": message}), status
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True, "ticket": ticket})


@app.route("/support-tickets-delete", methods=["POST"])
def support_tickets_delete():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not current_user_can_write():
        return jsonify({"ok": False, "message": "למשתמש זה מוגדרת הרשאת קריאה בלבד"}), 403
    if not support_user_is_admin():
        return jsonify({"ok": False, "message": "Admin access required"}), 403

    payload = request.get_json(silent=True) or {}
    try:
        ticket = delete_support_ticket_record(payload.get("ticket_id"))
    except LookupError:
        return jsonify({"ok": False, "message": "Ticket not found"}), 404
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502
    return jsonify({"ok": True, "deleted_ticket_id": ticket.get("ticket_id")})


@app.route("/support-ticket-attachment/<ticket_folder>/<filename>")
def support_ticket_attachment(ticket_folder, filename):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not can_access_attachment(ticket_folder, filename):
        return api_error("Access denied", 403, "access_denied")

    if not re.fullmatch(r"TicketID\d{4}", ticket_folder):
        return jsonify({"ok": False, "message": "Invalid ticket folder"}), 400

    safe_name = secure_filename(filename)
    file_path = os.path.abspath(os.path.join(SUPPORT_SCREEN_DIR, ticket_folder, safe_name))
    screen_root = os.path.abspath(SUPPORT_SCREEN_DIR)
    if os.path.commonpath([screen_root, file_path]) == screen_root and os.path.exists(file_path):
        return send_file(file_path)

    if supabase_storage_enabled():
        object_path = _supabase_storage_object_path(ticket_folder, safe_name)
        try:
            response = download_supabase_storage_object(object_path)
        except RuntimeError as exc:
            return jsonify({"ok": False, "message": str(exc)}), 502
        if response is not None:
            return send_file(
                io.BytesIO(response.content),
                mimetype=response.headers.get("Content-Type") or mimetypes.guess_type(safe_name)[0] or "application/octet-stream",
                download_name=safe_name,
            )

    return jsonify({"ok": False, "message": "Attachment not found"}), 404


@app.route("/favicon.ico")
def favicon():
    return redirect("/favicon/favicon.jpg", code=307)


@app.route("/recordings-data")
def recordings_data():

    if not session.get("logged_in"):
        return redirect(url_for("login"))
    register_service_activity("recordings")

    service = get_drive_service(readonly=True)
    results = service.files().list(
        q=f"'{DRIVE_FOLDER_ID}' in parents and mimeType='audio/wav' and trashed=false",
        fields="files(id,name)"
    ).execute()

    signer = URLSafeSerializer(app.secret_key, salt="recording-orders")
    output = []
    for item in results.get("files", []):
        order_id = extract_order_id_from_record(item.get("name", ""))
        output.append({
            "name": item.get("name", ""), "file_id": item.get("id", ""),
            "order_id": order_id, "domain": "",
            "lookup": signer.dumps(order_id) if order_id else "",
        })
    return jsonify(output)


@app.post("/recordings-domains")
def recordings_domains():
    if not session.get("logged_in"):
        return api_error("יש להתחבר כדי להציג את הדומיינים", 401, "login_required")
    payload = request.get_json(silent=True)
    tokens = payload.get("lookups") if isinstance(payload, dict) else None
    if (not isinstance(tokens, list) or not 1 <= len(tokens) <= 100
            or not all(isinstance(token, str) and len(token) <= 128 for token in tokens)
            or payload.get("source") not in ("nimbus", "crm")):
        return api_error("בקשת דומיינים לא תקינה", 400, "invalid_request")
    signer = URLSafeSerializer(app.secret_key, salt="recording-orders")
    try:
        order_ids = list(dict.fromkeys(signer.loads(token) for token in tokens))
    except BadData:
        return api_error("יש לרענן את רשימת ההקלטות", 400, "invalid_order")
    if payload["source"] == "nimbus":
        def fetch_domains(method, path, **kwargs):
            return _supabase_request(method, path, timeout=3, **kwargs)

        try:
            return jsonify(nimbus_bot_sync.pending_domains(fetch_domains, order_ids))
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            app.logger.warning("Nimbus recording domain lookup failed (%s)", type(exc).__name__)
            return api_error("לא ניתן לטעון דומיינים כרגע", 502, "lookup_unavailable")

    # Share one CRM time budget across the queue, including both lookups per order.
    deadline = time.monotonic() + RECORDING_CRM_SECONDS
    jobs = {key: RECORDING_CRM_POOL.submit(get_domain_from_crm, key, deadline=deadline)
            for key in order_ids}
    # A connection timeout can repeat for each resolved IP address.
    finished, pending = wait_for_futures(jobs.values(), timeout=max(0, deadline - time.monotonic()))
    for job in pending:
        job.cancel()
    domain_by_order = {}
    for key, job in jobs.items():
        domain = normalize_domain_value(job.result()) if job in finished else ""
        domain_by_order[key] = "" if domain.lower() == "missing" else domain

    return jsonify(domain_by_order)


@app.route("/download-record/<file_id>/<domain>")
def download_record(file_id, domain):

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    service = get_drive_service(readonly=True)
    request_drive = service.files().get_media(fileId=file_id)

    file_data = io.BytesIO()
    downloader = MediaIoBaseDownload(file_data, request_drive)

    done = False
    while not done:
        _, done = downloader.next_chunk()

    file_data.seek(0)

    if domain == "nodomain":
        domain = ""

    filename = f"{domain}_IVR.wav" if domain else "record_IVR.wav"
    return send_file(
        file_data,
        mimetype="audio/wav",
        as_attachment=True,
        download_name=filename
    )


@app.route("/mark-done/<file_id>", methods=["POST"])
def mark_record_done(file_id):

    if not session.get("logged_in"):
        return redirect(url_for("login"))

    service = get_drive_service(readonly=False)

    file_meta = service.files().get(fileId=file_id, fields="id,parents,name").execute()
    current_parents = file_meta.get("parents", [])
    order_number = extract_order_id_from_record(file_meta.get("name", ""))
    items = []
    if order_number and supabase_ticketing_enabled():
        items = nimbus_features.service_items(_supabase_request, order_number, "recording")
        selected = request.form.get("feature_key")
        if selected:
            items = [item for item in items if item["feature_key"] == selected]
            if not items:
                return api_error("יש לרענן את רשימת ההקלטות", 409, "stale_feature")
        if len(items) > 1:
            return jsonify({"ok": False, "choices": items}), 409

    done_query = (
        f"'{DRIVE_FOLDER_ID}' in parents and "
        f"name = '{DRIVE_DONE_FOLDER_NAME}' and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed=false"
    )
    done_search = service.files().list(q=done_query, fields="files(id,name)").execute().get("files", [])

    if done_search:
        done_folder_id = done_search[0]["id"]
    else:
        done_folder = service.files().create(
            body={
                "name": DRIVE_DONE_FOLDER_NAME,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [DRIVE_FOLDER_ID]
            },
            fields="id"
        ).execute()
        done_folder_id = done_folder["id"]

    if done_folder_id not in current_parents:
        if DRIVE_FOLDER_ID not in current_parents:
            return api_error("Recording not found", 404, "invalid_recording")
        moved = service.files().update(
            fileId=file_id, addParents=done_folder_id, removeParents=DRIVE_FOLDER_ID, fields="id,parents"
        ).execute()
        if done_folder_id not in moved.get("parents", []):
            return api_error("Recording move was not confirmed", 502, "move_failed")
    try:
        nimbus_features.mark_service(_supabase_request, items)
    except (RuntimeError, requests.RequestException):
        return api_error("הקובץ הועבר. יש ללחוץ שוב על Done לשמירת הסטטוס", 502, "feature_save_failed")

    return jsonify({"ok": True})


# ================= LOGOUT =================
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))
##Load data
@app.route("/load-data")
def load_data():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")
    register_service_activity("sms")
    try:
        unallocated = []
        drafts = nimbus_features.list_drafts(_supabase_request) if supabase_ticketing_enabled() else []
        customers = get_pending_customers(refresh_sheet=True, unallocated=unallocated, drafts=drafts)
        return jsonify({
            "ok": True,
            "customers": customers,
            "drafts": drafts,
            "unallocated": [{key: item[key] for key in ("order_id", "feature_key", "source")}
                            for item in unallocated],
            "inforu_sent_numbers": sorted(inforu_sent_numbers()),
        })
    except Exception as exc:
        return api_error(exc, 500, "google_auth_or_sheet_error")

@app.post("/sms/draft")
def sms_draft():
    if not session.get("logged_in") or not current_user_can_write():
        return api_error("אין הרשאה לשנות סטטוס", 403, "access_denied")
    payload = request.get_json(silent=True) or {}
    keys = payload.get("draft_keys", [payload.get("draft_key")])
    draft = payload.get("draft")
    if (not isinstance(draft, bool) or not isinstance(keys, list) or not keys
            or (not draft and len(keys) != 1)
            or any(not isinstance(key, str) or not re.fullmatch(r"(?:order:[0-9]{1,12}|sheet:[a-f0-9]{64})", key)
                   for key in keys)):
        return api_error("פרטי טיוטה לא תקינים", 400, "invalid_draft")
    keys = list(dict.fromkeys(keys))
    try:
        if draft:
            customers = get_pending_customers(allow_stale_on_error=False, refresh_sheet=True)
            pending = {customer["draft_key"]: customer for customer in customers}
            if not pending.keys() >= set(keys):
                return api_error("ההזמנה אינה ממתינה. יש לרענן את הרשימה", 409, "not_pending")
            records = [{
                "draft_key": key, "order_number": pending[key].get("order_number"),
                "customer_name": pending[key].get("name") or "",
            } for key in keys]
            _supabase_request("POST", nimbus_features.DRAFTS, json_body=records,
                              prefer="resolution=ignore-duplicates")
        else:
            _supabase_request("DELETE", nimbus_features.DRAFTS, params={"draft_key": f"eq.{keys[0]}"})
        invalidate_sms_sheet_cache()
        return jsonify({"ok": True})
    except (requests.RequestException, RuntimeError, gspread.exceptions.GSpreadException):
        return api_error("עדכון הטיוטה נכשל", 502, "draft_failed")


#Firebarry Sync by ID number
@app.route("/fireberry-by-id", methods=["POST"])
def fireberry_by_id():
    payload = request.get_json(silent=True) or {}
    idnumber = (payload.get("idnumber") or "").strip()

    if not idnumber:
        return jsonify({"ok": False, "message": "Missing idnumber"}), 400

    try:
        result = fireberry_lookup_by_idnumber(idnumber)
        return jsonify({"ok": True, **result})
    except requests.HTTPError as e:
        return jsonify({"ok": False, "message": f"Fireberry HTTP error: {str(e)}"}), 502
    except Exception as e:
        return jsonify({"ok": False, "message": f"Error: {str(e)}"}), 500


@app.route("/sms-domain-lookup", methods=["POST"])
def sms_domain_lookup():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain and payload.get("all") is not True:
        return jsonify({"ok": False, "message": "Missing domain"}), 400

    def legacy_rows():
        book = get_gspread_client().open_by_key(SPREADSHEET_ID)
        return book.worksheet(CGR_SHEET_NAME).get("C2:F")

    records, rows, unavailable = [], [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {CGR_SHEET_NAME: pool.submit(legacy_rows)}
        if supabase_ticketing_enabled():
            for table in (nimbus_features.STATUS, sms_lookup.ALLOCATIONS):
                jobs[table] = pool.submit(list, sms_lookup.saved_rows(_supabase_request, table))
        for source, job in jobs.items():
            try:
                (rows if source == CGR_SHEET_NAME else records).extend(job.result())
            except Exception as exc:
                app.logger.warning("SMS lookup failed for %s (%s)", source, type(exc).__name__)
                unavailable.append(source)
    if len(unavailable) == len(jobs):
        return api_error("לא ניתן לטעון את נתוני ההקמות כרגע", 502, "lookup_unavailable")
    items = sms_lookup.combine(records, rows, domain, parse_report_date, report_checkbox_marked, CGR_SHEET_NAME)
    return jsonify({"ok": True, "found": bool(items), "items": items, "partial": bool(unavailable),
                    **(items[0] if items else {})}), 200, {"Cache-Control": "private, no-store"}


@app.route("/domain-by-order", methods=["POST"])
def domain_by_order():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    payload = request.get_json(silent=True) or {}
    order_id = (payload.get("order_id") or "").strip()

    if not order_id:
        return jsonify({"ok": False, "message": "Missing order_id"}), 400

    domain = get_domain_from_crm(order_id)
    return jsonify({
        "ok": True,
        "found": bool(domain),
        "domain": domain,
    })


def mirror_sms_completion(order_ids):
    if not order_ids:
        return
    try:
        book = get_gspread_client().open_by_key(SPREADSHEET_ID)
        nimbus_sms_sheet.mark_completed(_supabase_request, book, order_ids)
    except Exception as exc:
        # Retry from receipts on nightly export. Never repeat VOIPAPPZ provisioning.
        app.logger.warning("SMS sheet status update deferred (%s)", type(exc).__name__)


@app.post("/sms/status-done")
def sms_status_done():
    """Manual completion for customers already provisioned outside the application."""
    if not session.get("logged_in") or not current_user_can_write():
        return api_error("אין הרשאה לעדכון סטטוס", 403, "access_denied")
    payload = request.get_json(silent=True)
    customers = payload.get("customers") if isinstance(payload, dict) else None
    if not isinstance(customers, list) or not customers or not all(isinstance(c, dict) for c in customers):
        return api_error("יש לבחור לקוחות", 400, "missing_customers")
    try:
        drafts = nimbus_features.list_drafts(_supabase_request) if supabase_ticketing_enabled() else []
        hidden = {d["draft_key"] for d in drafts}
        if all(c.get("order_id") and not c.get("sheet_row") for c in customers):
            nimbus_features.mark_external_sms(_supabase_request, customers, hidden)
            mirror_sms_completion([c["order_id"] for c in customers])
        elif all(not c.get("order_id") and c.get("source") != "nimbus"
                 and type(c.get("sheet_row")) is int for c in customers):
            sheet = get_gspread_client().open_by_key(SPREADSHEET_ID).worksheet(SHEET_NAME)
            rows = sheet.get_all_values()
            updates = {}
            for customer in customers:
                index = customer["sheet_row"]
                if index in updates or not 2 <= index <= len(rows):
                    raise ValueError("Invalid sheet row")
                row = rows[index - 1]
                if (len(row) < COL_K or row[COL_STATUS - 1].strip() != STATUS_PENDING
                        or row[COL_K - 1].strip() != K_REQUIRED_VALUE
                        or not row[COL_SMS_TEXT - 1].strip()
                        or row[COL_SMS_TEXT - 1].strip() != customer.get("original_text")):
                    raise ValueError("Sheet row changed")
                key = nimbus_features.draft_key({
                    "sheet_row": index, "order_number": row[4], "name": row[COL_NAME - 1].strip(),
                    "idnumber": row[COL_IDNUMBER - 1].strip(),
                })
                if key in hidden or key != customer.get("draft_key"):
                    raise ValueError("Sheet customer changed")
                updates[index] = {"range": gspread.utils.rowcol_to_a1(index, COL_STATUS), "values": [[STATUS_DONE]]}
            sheet.batch_update(list(updates.values()))
        else:
            raise ValueError("Invalid selection")
    except (ValueError, TypeError):
        return api_error("הבחירה אינה עדכנית. יש לרענן את הרשימה ולבחור שוב.", 409, "stale_selection")
    except (RuntimeError, requests.RequestException, gspread.exceptions.GSpreadException):
        return api_error("עדכון הסטטוס נכשל. יש לרענן את הרשימה.", 502, "status_failed")
    invalidate_sms_sheet_cache()
    invalidate_feature_report_cache()
    return jsonify({"ok": True, "updated": len(customers)})


@app.route("/mark-done", methods=["POST"])
def mark_done():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    try:
        payload = request.get_json(silent=True) or {}
        customers = payload.get("customers", [])

        if not isinstance(customers, list) or not customers:
            return api_error("No customers provided.", 400, "missing_customers")

        rows = []
        cgr_updates = []
        clean_customers = []
        receipts = []

        for c in customers:
            if not isinstance(c, dict):
                continue

            if c.get("source") == "nimbus" or c.get("order_id"):
                try:
                    receipt = nimbus_features.sms_receipt(_supabase_request, c)
                except ValueError:
                    return api_error("טרם התקבל אישור מ־VOIPAPPZ", 409, "not_confirmed")
                receipts.append(receipt)
                continue
            r = c.get("sheet_row")
            cgr_row = c.get("cgr_row")

            if not isinstance(r, int) or r < 2:
                continue

            name = (c.get("name") or "").strip()
            domain = (c.get("domain") or "").strip()
            did = (c.get("did") or "").strip()

            rows.append(r)
            clean_customers.append({
                "name": name,
                "domain": domain,
                "did": did,
            })

            if isinstance(cgr_row, int) and domain:
                cgr_updates.append({
                    "range": (
                        f"{gspread.utils.rowcol_to_a1(cgr_row, CGR_COL_DOMAIN)}:"
                        f"{gspread.utils.rowcol_to_a1(cgr_row, CGR_COL_USED)}"
                    ),
                    "values": [[domain, datetime.now().strftime("%Y-%m-%d"), True]],
                })

        if not rows and not receipts:
            return api_error("No valid rows to update.", 400, "missing_rows")

        client = get_gspread_client()
        spreadsheet = client.open_by_key(SPREADSHEET_ID)

        unsaved = [r for r in receipts if not r["cgr_saved"]]
        if unsaved:
            cgr_ws = spreadsheet.worksheet(CGR_SHEET_NAME)
            # Recheck the actual number, not the browser's row index.
            allocations = cgr_ws.get(f"A{CGR_START_ROW}:E")
            by_number = {normalize_phone_with_zero(row[0]): (idx, row)
                         for idx, row in enumerate(allocations, CGR_START_ROW) if row}
            for receipt in unsaved:
                allocation = by_number.get(receipt["numbercgr"])
                if not allocation:
                    return api_error("NumberCGRT לא נמצא", 409, "missing_number")
                idx, current = allocation
                if len(current) > 2 and current[2].strip() not in ("", receipt["domain"]):
                    return api_error("NumberCGRT כבר בשימוש", 409, "number_in_use")
                cgr_updates.append({
                    "range": f"C{idx}:E{idx}",
                    "values": [[receipt["domain"], datetime.now(nimbus_recording_sync.ISRAEL).strftime("%Y-%m-%d"), True]],
                })
                clean_customers.append({"name": receipt["domain"], "domain": receipt["domain"], "did": receipt["did"]})
        updates = []
        for r in rows:
            updates.append({
                "range": gspread.utils.rowcol_to_a1(r, COL_STATUS),
                "values": [[STATUS_DONE]],
            })

        if updates:
            spreadsheet.worksheet(SHEET_NAME).batch_update(updates)

        if cgr_updates:
            cgr_ws = spreadsheet.worksheet(CGR_SHEET_NAME)
            cgr_ws.batch_update(cgr_updates)
            invalidate_feature_report_cache()
            for receipt in unsaved:
                nimbus_features.finish_sms(_supabase_request, receipt)

        try:
            append_log(clean_customers)
        except Exception as log_exc:
            print(f"Mark-done log warning: {log_exc}")

        invalidate_sms_sheet_cache()
        return jsonify({
            "ok": True,
            "updated": len(clean_customers) + sum(r["cgr_saved"] for r in receipts),
        })
    except Exception as exc:
        return api_error(exc, 500, "mark_done_failed")

@app.route("/send-inforu-mail", methods=["POST"])
def send_inforu_mail():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    payload = request.get_json(silent=True) or {}
    dids = payload.get("dids", [])
    # normalize numbers
    dids = list(filter(None, map(normalize_did_value, dids)))

    if not dids:
        return jsonify({"ok": False, "message": "No DID provided"}), 400

    # remove duplicates
    dids = list(dict.fromkeys(dids))

    try:
        existing_numbers = inforu_sent_numbers()
    except (RuntimeError, requests.RequestException):
        return api_error("בדיקת רשימת ה־DID נכשלה. לא נשלח מייל ל־Inforu.", 502, "did_lookup_failed")

    # filter only new numbers
    new_dids = [d for d in dids if d not in existing_numbers]

    if not new_dids:
        return jsonify({"ok": True, "added": 0, "numbers": [], "skipped": dids})

    numbers_str = " , ".join(new_dids)

    if not TOKEN_INFORU:
        return jsonify({
            "ok": False,
            "message": "Inforu Make webhook is not configured. Set TOKEN_INFORU or INFORU_MAKE_WEBHOOK_URL.",
        }), 500

    def build_inforu_webhook_error_message(exc, response=None):
        details = ""
        webhook_response = response or getattr(exc, "response", None)
        if webhook_response is not None:
            try:
                payload = webhook_response.json()
            except ValueError:
                payload = None

            if isinstance(payload, dict):
                for key in ("message", "error", "detail"):
                    value = payload.get(key)
                    if isinstance(value, str) and value.strip():
                        details = value.strip()
                        break
                if not details and payload:
                    details = json.dumps(payload, ensure_ascii=False)
            elif payload not in (None, ""):
                details = json.dumps(payload, ensure_ascii=False)

            if not details:
                response_text = (getattr(webhook_response, "text", "") or "").strip()
                if response_text:
                    details = response_text

            if not details:
                status_code = getattr(webhook_response, "status_code", None)
                if status_code:
                    details = f"Webhook request failed with status {status_code}."

        if not details:
            details = str(exc).strip()

        return details or "Failed to send Inforu email via Make webhook."

    try:
        response = requests.post(
            TOKEN_INFORU,
            json={
                "body": numbers_str,
                "numbers": ", ".join(new_dids),
                "count": len(new_dids),
            },
            timeout=20,
        )
        response.raise_for_status()
    except Exception as e:
        error_message = build_inforu_webhook_error_message(e, response if "response" in locals() else None)
        print("Make webhook error:", error_message)
        return jsonify({
            "ok": False,
            "message": error_message,
        }), 502

    sent_at = datetime.now(ZoneInfo("Asia/Jerusalem")).isoformat()
    log_entries = [{"did": did, "sent_at": sent_at, "source": "supabase"} for did in new_dids]
    try:
        save_inforu_log_entries(log_entries)
    except Exception as exc:
        app.logger.warning("Inforu mail sent but log write failed (%s)", type(exc).__name__)

    return jsonify({
        "ok": True,
        "added": len(new_dids),
        "numbers": new_dids,
        "entries": sort_inforu_log_entries(log_entries),
    })


@app.route("/reserve-numbercgr", methods=["POST"])
def reserve_numbercgr():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    try:
        payload = request.get_json(silent=True) or {}
        customers = payload.get("customers", [])

        if not isinstance(customers, list) or not customers:
            return api_error("No customers provided.", 400, "missing_customers")

        result = reserve_cgr_numbers(customers)
        invalidate_sms_sheet_cache()
        return jsonify({
            "ok": True,
            **result,
        })
    except Exception as exc:
        return api_error(exc, 500, "reserve_numbercgr_failed")


@app.route("/available-numbercgr", methods=["GET"])
def available_numbercgr():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    try:
        numbers = get_available_cgr_numbers(limit=1)
        if not numbers:
            return jsonify({"ok": True, "found": False})

        return jsonify({
            "ok": True,
            "found": True,
            "number": numbers[0]["number"],
            "row": numbers[0]["row"],
            "marked": bool(numbers[0]["marked"]),
        })
    except Exception as exc:
        return api_error(exc, 500, "available_numbercgr_failed")


# ================================
# RETURN INFORU LOG TO FRONTEND
# ================================

@app.route("/inforu-log-data", methods=["GET"])
def get_inforu_log_data():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    entries, supabase_error = collect_inforu_log_entries()
    return jsonify({
        "ok": True,
        "entries": entries,
        "sent_numbers": [entry["did"] for entry in entries if entry.get("did")],
        "warning": str(supabase_error) if supabase_error else "",
    })

@app.route("/inforu-log", methods=["GET"])
def get_inforu_log():
    if not session.get("logged_in"):
        return api_error("Unauthorized", 401, "unauthorized")

    entries, _ = collect_inforu_log_entries()
    return build_inforu_log_text(entries)


@app.route("/export", methods=["POST"])
def export_csv():

    data = request.get_json(silent=True)
    if not isinstance(data, list) or not data:
        return jsonify({"ok": False, "message": "No data to export."}), 400
    
    

    rows_out = []
    cgr_updates = []

    for r in data:
        if not isinstance(r, dict):
            continue

        domain = (r.get("Domain") or "").strip()
        caller_id = (r.get("DID") or "").strip()
        numbercgr = (r.get("NumberCGR") or "").strip()
        template_txt = (r.get("Text") or "").strip()
        cgr_row = int(r.get("cgr_row") or 0)

        num_digits = digits_only(numbercgr)
        if num_digits:
            numbercgr = num_digits if num_digits.startswith("0") else ("0" + num_digits)

        rows_out.append({
            "name": domain,
            "caller_id_number": caller_id,
            "did": numbercgr,
            "template": template_txt
        }
        )
        # Update חיפ_סמס columns C:E with Domain, date, and used checkbox.
        if isinstance(cgr_row, int) and cgr_row >= 1 and domain:
            cgr_updates.append({
                "range": (
                    f"{gspread.utils.rowcol_to_a1(cgr_row, CGR_COL_DOMAIN)}:"
                    f"{gspread.utils.rowcol_to_a1(cgr_row, CGR_COL_USED)}"
                ),
                "values": [[domain, datetime.now().strftime("%Y-%m-%d"), True]]
            })

    spreadsheet = None
    try:
        if cgr_updates:
            client = get_gspread_client()
            spreadsheet = client.open_by_key(SPREADSHEET_ID)
    except Exception as e:
        print("SHEET OPEN ERROR:", e)

    if spreadsheet and cgr_updates:
        try:
            cgr_ws = spreadsheet.worksheet(CGR_SHEET_NAME)
            cgr_ws.batch_update(cgr_updates)
        except Exception as e:
            print("CGR UPDATE ERROR:", e)

    if spreadsheet and cgr_updates:
        invalidate_sms_sheet_cache()
        invalidate_feature_report_cache()

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["name", "caller_id_number", "number", "template"])
    writer.writeheader()
    for row in rows_out:
        writer.writerow({
            "name": row["name"],
            "caller_id_number": row["caller_id_number"],
            "number": row["did"],
            "template": row["template"],
        })

    csv_bytes = io.BytesIO()
    csv_bytes.write("\ufeff".encode("utf-8"))
    csv_bytes.write(output.getvalue().encode("utf-8"))
    csv_bytes.seek(0)

    response = send_file(csv_bytes, mimetype="text/csv", as_attachment=True, download_name="sms_export.csv")
    response.headers["X-SMS-Empty-Text-Status-Count"] = "0"
    return response

def normalize_voipappz_sms_url(url):
    if not url:
        return url

    parsed = urlparse(url)
    if parsed.hostname != "cloud.voipappz.io" or parsed.port not in (443, 9443):
        return url

    netloc = parsed.hostname
    return urlunparse(parsed._replace(netloc=netloc))


def summarize_sms_response_message(response, fallback="API Error"):
    if response is None:
        return fallback

    if isinstance(response, str):
        text = response.strip()
        return text or fallback

    if isinstance(response, (int, float, bool)):
        return str(response)

    if isinstance(response, list):
        messages = []
        for item in response:
            message = summarize_sms_response_message(item, fallback="")
            if message and message not in messages:
                messages.append(message)
        return "; ".join(messages) or fallback

    if isinstance(response, dict):
        prioritized_keys = ("message", "error", "detail", "title", "description", "status")
        for key in prioritized_keys:
            if key in response:
                message = summarize_sms_response_message(response.get(key), fallback="")
                if message:
                    return message

        errors = response.get("errors")
        if errors is not None:
            message = summarize_sms_response_message(errors, fallback="")
            if message:
                return message

        field_messages = []
        for key, value in response.items():
            if key in prioritized_keys or key == "errors":
                continue
            message = summarize_sms_response_message(value, fallback="")
            if message:
                field_messages.append(f"{key}: {message}")

        if field_messages:
            return "; ".join(field_messages)

    return fallback


def voipappz_confirmed(status_code, body):
    if status_code not in (200, 201):
        return False
    if isinstance(body, str):
        return body.strip().lower() in {"created", "success", "ok"}
    if not isinstance(body, dict) or body.get("error") or body.get("errors"):
        return False
    status = str(body.get("status", "")).strip().lower()
    if (any(str(body.get(key)).lower() in {"false", "0"} for key in ("success", "ok"))
            or status in {"failed", "failure", "error", "false", "rejected"}
            or (status.isdigit() and int(status) >= 400)):
        return False
    environment = body.get("environment")
    if isinstance(environment, list):
        environment = environment[0] if environment else None
    return bool((isinstance(environment, dict) and environment.get("name") and not environment.get("errors"))
                or body.get("success") is True or body.get("ok") is True
                or status in {"created", "success", "ok", "200", "201"}
                or str(body.get("message", "")).strip().lower() in {"created", "success", "ok"})


@app.route("/create-sms", methods=["POST"])
def create_sms():
    if not session.get("logged_in") or not current_user_can_write():
        return api_error("אין הרשאה להקמת SMS", 403, "access_denied")

    payload = request.get_json(silent=True) or {}
    customers = payload.get("customers", [])

    if not customers:
        return jsonify({"ok": False, "message": "No customers selected"}), 400

    hidden = set()
    if any(c.get("draft_key") or c.get("order_id") for c in customers):
        try:
            hidden = {row["draft_key"] for row in nimbus_features.list_drafts(_supabase_request)}
        except (RuntimeError, requests.RequestException):
            return api_error("בדיקת סטטוס הטיוטה נכשלה", 502, "draft_check_failed")

    results = []
    confirmed_orders = set()

    headers = {
        "Authorization": SMS_TOKEN,
        "Content-Type": "application/x-www-form-urlencoded",
    }

    for c in customers:

        domain = (c.get("domain") or "").strip()
        did = (c.get("did") or "").strip()
        number = (c.get("numbercgr") or "").strip()
        template = (c.get("text") or "").strip()
        template = re.sub(r"[\s\u200b\ufeff]+$", "", template)

        if c.get("draft_key") in hidden:
            results.append({"domain": domain, "success": False, "message": "ההזמנה בטיוטה. יש להחזיר אותה לממתינים"})
            continue

        if not number:
            results.append({"domain": domain, "success": False, "message": "יש למלא NumberCGRT"})
            continue

        if not template:
            results.append({"domain": domain, "success": False, "message": "יש למלא נוסח SMS"})
            continue

        if not domain:
            results.append({
                "domain": "UNKNOWN",
                "success": False,
                "response": "Missing Domain",
                "message": "Missing Domain"
            })
            continue

        entry = None
        if c.get("source") == "nimbus" or c.get("order_id"):
            try:
                entry = nimbus_features.verify_sms(_supabase_request, c)
                if nimbus_features.draft_key(entry) in hidden:
                    raise ValueError("Draft order")
                if entry["confirmed"]:
                    results.append({"domain": entry["domain"], "success": True, "message": SMS_CREATED_MESSAGE})
                    continue
                if not did or not number or not template:
                    raise ValueError("Missing Nimbus SMS fields")
            except (ValueError, RuntimeError, requests.RequestException):
                results.append({"domain": domain, "success": False,
                                "message": "לא ניתן לאמת את פרטי ההזמנה. יש לרענן את הרשימה."})
                continue

        api_payload = {
            "type": "sms",
            "environment_name": domain,
            "vml[0][caller_id_number]": did,
            "vml[0][number]": number,
            "vml[0][template]": template,
            "subscription[0][plan_uuid]": "ca9c7d19-8041-4d3f-b8ce-d1b6884c6237",
        }

        try:

            r = requests.post(
                normalize_voipappz_sms_url(SMS_URL),
                headers=headers,
                data=api_payload,
                timeout=30
            )

            try:
                resp = r.json()
            except ValueError:
                resp = r.text

            if voipappz_confirmed(r.status_code, resp):
                if entry:
                    try:
                        nimbus_features.confirm_sms(_supabase_request, entry, domain, did, number, template)
                        confirmed_orders.add(entry["order_id"])
                        invalidate_feature_report_cache()
                        invalidate_sms_sheet_cache()
                    except (RuntimeError, requests.RequestException):
                        results.append({"domain": domain, "success": False,
                                        "message": "ההקמה אושרה אך שמירת האישור נכשלה. יש לבדוק לפני יצירה חוזרת."})
                        continue
                else:
                    try:
                        sms_lookup.save_confirmation(_supabase_request, c, domain, number, did)
                    except (RuntimeError, requests.RequestException) as exc:
                        app.logger.warning("SMS allocation write failed (%s)", type(exc).__name__)
                        results.append({
                            "domain": domain, "success": True, "response": SMS_CREATED_MESSAGE,
                            "warning": "ההקמה אושרה אך השמירה ב־Supabase נכשלה. אין לבצע הקמה חוזרת.",
                        })
                        continue
                results.append({
                    "domain": domain,
                    "success": True,
                    "response": SMS_CREATED_MESSAGE,
                    "message": SMS_CREATED_MESSAGE
                })

            else:

                results.append({
                    "domain": domain,
                    "success": False,
                    "response": resp,
                    "message": summarize_sms_response_message(resp)
                })

        except requests.exceptions.RequestException:
            results.append({
                "domain": domain,
                "success": False,
                "message": "לא התקבל אישור מ־VOIPAPPZ. יש לבדוק את ההקמה לפני ניסיון חוזר."
            })

    mirror_sms_completion(confirmed_orders)
    return jsonify({
        "ok": True,
        "results": results
    })



def get_bot_customers(include_domains=False):

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(BOT_SHEET_NAME)

    customers = nimbus_bot_sync.pending_customers(ws)

    if include_domains and supabase_ticketing_enabled():
        try:
            businesses = customers + [
                previous for customer in customers for previous in customer["previous_businesses"]
            ]
            domains = nimbus_bot_sync.pending_domains(
                _supabase_request, (business["order_number"] for business in businesses),
            )
            for business in businesses:
                business["domain"] = domains.get(business["order_number"]) or business["domain"]
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            app.logger.warning("Nimbus bot domain lookup failed (%s)", type(exc).__name__)

    return customers


def get_f2m_customers(include_domains=False):

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(F2M_SHEET_NAME)

    data = ws.get_all_values()

    customers = []

    if not data or len(data) < 2:
        return customers

    rows = data[1:]

    for i, row in enumerate(rows, start=2):

        name = row[0].strip() if len(row) >= 1 else ""
        order_id = row[4].strip() if len(row) >= 5 else ""
        status = row[7].strip() if len(row) >= 8 else ""
        email = row[9].strip() if len(row) >= 10 else ""

        if status == STATUS_DONE or (not email and status != nimbus_f2m.PENDING):
            continue

        customers.append({
            "row": i,
            "name": name,
            "order_id": order_id,
            "domain": nimbus_f2m.domain_value(row[18]) if len(row) > 18 else "",
            "email": email,
            "can_complete": nimbus_f2m.valid_email(email),
            "status": status or STATUS_PENDING
        })

    if include_domains:
        numbers = {c["order_id"] for c in customers if c["order_id"]}
        domains = {}
        if supabase_ticketing_enabled():
            try:
                domains = nimbus_bot_sync.pending_domains(_supabase_request, numbers)
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                app.logger.warning("F2M domain lookup failed (%s)", type(exc).__name__)
        for customer in customers:
            number = customer["order_id"]
            customer["domain"] = nimbus_f2m.domain_value(domains.get(number)) or customer["domain"]
            if not customer["domain"] and nimbus_forms.ORDER_SUFFIX.fullmatch(number):
                customer["lookup_domain"] = True
    return customers


# Keep unfinished orders visible across month boundaries after the December rollout.
RECORDING_QUEUE_START = datetime(2026, 12, 1).date()


def get_recording_storage_customers(include_domains=False):
    book = get_gspread_client().open_by_key(SPREADSHEET_ID)
    customers = []
    for service, title in nimbus_storage.SHEETS.items():
        rows = book.worksheet(title).get("A:N")
        pending = []
        for entry in nimbus_storage.queue(rows, service):
            row = rows[entry["row"] - 1]
            ordered = parse_report_date(row[6], "dmy") if len(row) > 6 else None
            if ordered and ordered >= RECORDING_QUEUE_START:
                pending.append(entry)
        customers.extend(reversed(pending))
    if include_domains and customers and supabase_ticketing_enabled():
        try:
            domains = nimbus_bot_sync.pending_domains(_supabase_request, (c["order_id"] for c in customers))
            for customer in customers:
                customer["domain"] = domains.get(customer["order_id"]) or customer["domain"]
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            app.logger.warning("Recording domain lookup failed: %s", type(exc).__name__)
    return customers


def get_human_service_customers(include_domains=False):

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(HUMAN_SERVICE_SHEET_NAME)

    data = ws.get_all_values()
    customers = []

    if not data or len(data) < 2:
        return customers

    domain_by_order_id = {}

    for i, row in enumerate(data[1:], start=2):
        name = row[0].strip() if len(row) >= 1 else ""
        order_id = row[4].strip() if len(row) >= 5 else ""
        hip_number = normalize_phone_with_zero(row[9] if len(row) >= 10 else "")
        done = is_checked(row[13] if len(row) >= 14 else "")

        if done or not hip_number:
            continue

        domain = ""
        if include_domains and order_id:
            if order_id not in domain_by_order_id:
                domain_by_order_id[order_id] = get_domain_from_crm(order_id)
            domain = domain_by_order_id[order_id]

        customers.append({
            "row": i,
            "name": name,
            "order_id": order_id,
            "domain": domain,
            "hip": hip_number
        })

    return customers


@app.route("/bot-data")
def bot_data():
    register_service_activity("bot")

    customers = get_bot_customers(include_domains=True)

    return jsonify({
        "count": len(customers),
        "customers": customers
    })


@app.route("/f2m-data")
def f2m_data():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")
    register_service_activity("f2m")

    customers = get_f2m_customers(include_domains=True)

    return jsonify({
        "count": len(customers),
        "customers": customers
    })


@app.route("/recording-storage-data")
def recording_storage_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("recording_storage")
    customers = get_recording_storage_customers(include_domains=True)

    return jsonify({
        "count": len(customers),
        "customers": customers
    })


@app.route("/human-service-data")
def human_service_data():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    register_service_activity("human_service")
    customers = get_human_service_customers(include_domains=False)

    return jsonify({
        "count": len(customers),
        "customers": customers
    })


def complete_sheet_feature(ws, row, column, value, service):
    number = ws.cell(row, 5).value if supabase_ticketing_enabled() else None
    items = nimbus_features.service_items(_supabase_request, number, service) if number else []
    ws.update_cell(row, column, value)
    nimbus_features.mark_service(_supabase_request, items)


@app.route("/bot-done", methods=["POST"])
def bot_done():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")

    payload = request.get_json(silent=True) or {}

    row = payload.get("row")

    if not row:
        return jsonify({"ok": False})

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(BOT_SHEET_NAME)

    complete_sheet_feature(ws, row, 16, True, "bot")

    return jsonify({"ok": True})


@app.route("/f2m-done", methods=["POST"])
def f2m_done():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")

    payload = request.get_json(silent=True) or {}

    row = payload.get("row")

    if not isinstance(row, int) or row < 2:
        return jsonify({"ok": False, "message": "Invalid row"}), 400

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(F2M_SHEET_NAME)

    # Never confirm a different recipient if rows moved since the queue loaded.
    rows = ws.get("A:S")
    current = rows[row - 1] if row <= len(rows) else []
    if (len(current) < 10 or current[4].strip() != payload.get("order_id")
            or current[9].strip() != payload.get("email") or not nimbus_f2m.valid_email(current[9].strip())):
        return api_error("פרטי ההזמנה השתנו או שכתובת המייל אינה תקינה. יש לרענן את הרשימה.", 409, "f2m_changed")
    number = current[4].strip()
    key = nimbus_recording_sync.order_key(number)
    other_pending = key and any(
        i != row and len(r) > 7 and nimbus_recording_sync.order_key(r[4]) == key
        and r[7].strip() != STATUS_DONE for i, r in enumerate(rows, 1)
    )
    items = (nimbus_features.service_items(_supabase_request, number, "f2m")
             if key and not other_pending and supabase_ticketing_enabled() else [])
    if current[7].strip() != STATUS_DONE:
        timestamp = datetime.now(nimbus_recording_sync.ISRAEL).strftime("%m/%d/%Y %H:%M")
        ws.batch_update([{"range": f"H{row}", "values": [[STATUS_DONE]]},
                         {"range": f"Q{row}", "values": [[timestamp]]}], raw=True)
    invalidate_feature_report_cache()
    invalidate_dashboard_waiting_total_cache()
    nimbus_features.mark_service(_supabase_request, items)

    return jsonify({"ok": True})


@app.route("/recording-storage-done", methods=["POST"])
def recording_storage_done():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")

    payload = request.get_json(silent=True) or {}
    row = payload.get("row")

    service = payload.get("service")
    if not isinstance(row, int) or row < 2 or not isinstance(service, str) or service not in nimbus_storage.SHEETS:
        return jsonify({"ok": False, "message": "Invalid row"}), 400

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(nimbus_storage.SHEETS[service])
    values = ws.get(f"A{row}:J{row}")
    current = next(nimbus_storage.queue([[], *values], service), None)
    if not current or any(current[k] != payload.get(k) for k in ("order_id", "project", "detail", "name")):
        return jsonify(ok=False, message="השורה השתנתה, יש לרענן את הרשימה"), 409
    items = []
    if supabase_ticketing_enabled():
        items = nimbus_features.service_items(_supabase_request, current["order_id"], service, project=current["project"])
        if service == "storage":
            size = nimbus_storage.size_key(current["detail"])
            if size or len(items) > 1:
                items = [i for i in items if nimbus_storage.SIZES.get(i["feature_key"].split(":")[0]) == size]
    now = datetime.now(nimbus_recording_sync.ISRAEL)
    ws.batch_update([
        {"range": f"H{row}:I{row}", "values": [[STATUS_DONE, now.strftime("%d/%m/%Y")]]},
        {"range": f"Q{row}", "values": [[now.strftime("%m/%d/%Y")]]},
    ], raw=True)
    invalidate_storage_reports()
    nimbus_features.mark_service(_supabase_request, items)

    return jsonify({"ok": True})


@app.route("/human-service-done", methods=["POST"])
def human_service_done():
    if not session.get("logged_in"):
        return api_error("Login required", 401, "login_required")

    payload = request.get_json(silent=True) or {}
    row = payload.get("row")

    if not isinstance(row, int) or row < 2:
        return jsonify({"ok": False, "message": "Invalid row"}), 400

    client = get_gspread_client()
    ws = client.open_by_key(SPREADSHEET_ID).worksheet(HUMAN_SERVICE_SHEET_NAME)
    complete_sheet_feature(ws, row, HUMAN_SERVICE_DONE_COL, True, "human")

    return jsonify({"ok": True})

#//Dashboard Page
@app.route("/dashboard")
def dashboard():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    return render_template("home.html", current_user=session.get("username", ""), show_user_management_card=support_user_can_manage_users())

    

if __name__ == "__main__":
    app.run(port=5059, debug=True)











