"""Encrypted Domain v3 handoff by exact order, shared or local."""
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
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


def _cipher():
    from cryptography.fernet import Fernet
    return Fernet(os.environ["NIMBUS_PBX_KEY"].strip().encode())


def shared_load(request, order):
    from cryptography.fernet import InvalidToken
    rows = request("GET", "nimbus_pbx_setups", params={
        "order_number": "eq." + order, "select": "run_id,domain,encrypted_data", "limit": 1,
    }).json()
    if not rows:
        return None
    row = rows[0]
    try:
        record = json.loads(_cipher().decrypt(row["encrypted_data"].encode()))
    except InvalidToken:
        raise ValueError("Invalid PBX data") from None
    if (record["order"], record["domain"], record["run_id"]) != (order, row["domain"], row["run_id"]):
        raise ValueError("PBX order mismatch")
    return record


def valid_setup(record):
    fields = {"order", "domain", "password", "username", "run_id", "created_by", "domain_created_at"}
    if not isinstance(record, dict) or set(record) != fields | {"extensions"}:
        return False

    def valid_text(value):
        return isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable()

    if not all(valid_text(record[k]) for k in fields):
        return False
    lines = record["extensions"]
    if (not re.fullmatch(r"ORD-[0-9]{4}-[0-9]{1,12}", record["order"])
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", record["domain"])
            or not re.fullmatch(r"[0-9a-f]{32}", record["run_id"])
            or not isinstance(lines, dict) or not 1 <= len(lines) <= 100
            or not all(re.fullmatch("[0-9]{1,12}", n) and (v is None or valid_text(v)) for n, v in lines.items())):
        return False
    from datetime import timezone, timedelta
    try:
        created = datetime.fromisoformat(record["domain_created_at"])
        return created.tzinfo is not None and created <= datetime.now(timezone.utc) + timedelta(minutes=10)
    except ValueError:
        return False


def manual_setup(order, payload, creator, now):
    stamp = payload.get("created")
    created = now
    if stamp:
        if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", stamp):
            raise ValueError("Invalid creation date")
        created = datetime.fromisoformat(stamp).replace(tzinfo=ZoneInfo("Asia/Jerusalem"))
        if datetime.fromtimestamp(created.timestamp(), created.tzinfo) != created or created > now:
            raise ValueError("Invalid creation date")
    lines = payload.get("extensions")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValueError("Invalid extensions")
    extensions = {}
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("number"), str):
            raise ValueError("Invalid extension")
        number = line["number"].strip()
        if number in extensions or not isinstance(line.get("password"), str) or not line["password"].strip():
            raise ValueError("Invalid extension")
        extensions[number] = line["password"]
    record = dict(order=order, run_id=secrets.token_hex(16), created_by=creator,
                  domain_created_at=created.isoformat(), extensions=extensions,
                  domain=payload.get("domain"), username=payload.get("username"), password=payload.get("password"))
    if not valid_setup(record) or not record["username"].strip() or not record["password"].strip():
        raise ValueError("Invalid PBX fields")
    return record


def store(request, record, *, manual_order_id=None, technician=None):
    encrypted = _cipher().encrypt(json.dumps(record, ensure_ascii=False).encode()).decode()
    body = {
        "p_order": record["order"], "p_domain": record["domain"], "p_run": record["run_id"],
        "p_created": record["domain_created_at"], "p_data": encrypted,
    }
    rpc = "rpc/nimbus_store_pbx"
    if manual_order_id is not None:
        rpc = "rpc/nimbus_create_manual_pbx"
        body.update(p_id=manual_order_id, p_technician=technician)
    ok = request("POST", rpc, json_body=body).json()
    return ok is True and shared_load(request, record["order"]) == record
