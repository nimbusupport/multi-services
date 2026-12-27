"""Read the local Windows user's encrypted Domain v3 handoff by exact order."""
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo


def load(order):
    if os.name != "nt" or not re.fullmatch(r"ORD-[0-9]{4}-[0-9]{1,12}", order):
        return None
    path = Path(os.environ["LOCALAPPDATA"]) / "Nimbus360" / "pbx" / (order + ".bin")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buffer))
    target = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError()
    try:
        data = json.loads(ctypes.string_at(target.data, target.size))
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))
    if data.get("order") != order:
        raise ValueError("PBX order mismatch")
    return data


def overview(data):
    if not data:
        return None
    created = datetime.fromisoformat(data["domain_created_at"]).astimezone(ZoneInfo("Asia/Jerusalem"))
    return {
        "domain": data["domain"], "username": data["username"],
        "created_by": data["created_by"], "created": created.strftime("%d/%m/%Y %H:%M"),
        "run_id": data["run_id"],
        "extensions": [(number, bool(secret)) for number, secret in data["extensions"].items()],
    }
