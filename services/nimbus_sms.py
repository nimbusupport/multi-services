"""Synchronize a confirmed Nimbus SMS service with its Forms preparation task."""
import json
import os
import time
from uuid import NAMESPACE_URL, uuid5

import requests

from services import nimbus_features as features, nimbus_forms as forms, nimbus_order_inbox as inbox


class SyncError(RuntimeError):
    pass


def lookup(entry):
    records = forms.order_records(forms.fetch_orders({"order_id": entry["order_id"]}))
    if len(records) != 1 or records[0].get("order_id") != entry["order_id"]:
        raise SyncError("Order mismatch")
    record = records[0]
    tasks = forms.sms_tasks(record["payload"], entry["sms_item_id"])
    if len(tasks) != 1 or not tasks[0].get("task_id"):
        raise SyncError("Missing or ambiguous SMS task")
    task = tasks[0]
    sources = task["sources"]
    if (len(sources) != 1 or sources[0].get("component_product_id")
            or sources[0].get("quantity", 1) != 1 or task.get("instances")):
        raise SyncError("Expected one standalone SMS service")
    return record, task


def check_before_creation(request, entry):
    record, task = lookup(entry)
    if task.get("status") not in ("available", "in_progress"):
        inbox.save(request, inbox.prepare_batch(record))
        raise SyncError("Task unavailable")
    matches = [item for item in forms.customer_card_items(record["payload"])
               if item.get("is_sms") and item.get("order_item_id") == entry["sms_item_id"]]
    if len(matches) != 1 or matches[0]["sms_texts"] != [entry["text"]]:
        inbox.save(request, inbox.prepare_batch(record))
        raise SyncError("Refresh the order before provisioning")


def patch_task(receipt, task, operation, data):
    body = {
        "order_id": receipt["order_id"], "order_item_id": receipt["sms_item_id"],
        "task_id": task["task_id"], "operation": operation, "data": data,
    }
    # An uncertain response must be retried with the same key for the same mutation.
    key = uuid5(NAMESPACE_URL, json.dumps(body, sort_keys=True))
    response = requests.patch(
        os.environ["FORMSURL"].strip().rstrip("/") + "/apps/integrations/nimbus/v1/central-orders/preparation",
        headers={"Authorization": "Bearer " + os.environ["FORMSTOKEN"].strip(),
                 "Accept": "application/json", "Idempotency-Key": str(key)},
        json=body, timeout=(3, 12), allow_redirects=False,
    )
    if response.status_code != 200:
        raise SyncError(f"Forms {operation} HTTP {response.status_code}")
    result = response.json()
    if not isinstance(result, dict) or any(result.get(k) != body[k] for k in ("order_id", "task_id")):
        raise SyncError("Unexpected preparation receipt")


def matches(value, data):
    return isinstance(value, dict) and all(value.get(k) == v for k, v in data.items())


def sync(request, receipt):
    if not receipt.get("forms_pending"):
        return
    record, task = lookup(receipt)
    identifier = next((value for value in (
        (task.get("configuration") or {}).get("sms_identifier"),
        (task.get("result") or {}).get("sms_identifier"),
        record.get("order_number"), record["payload"]["order"].get("order_number"),
    ) if isinstance(value, str) and value.strip()), None)
    if not identifier:
        raise SyncError("Missing SMS identifier")
    data = {"sms_identifier": identifier, "sms_text": receipt["sms_text"]}
    if task.get("status") in ("available", "in_progress"):
        if task["status"] == "available":
            patch_task(receipt, task, "claim", {})
        if not matches(task.get("configuration"), data):
            patch_task(receipt, task, "configure", data)
        patch_task(receipt, task, "complete_sms", data)
        for delay in (0, 0.4, 1):
            if delay:
                time.sleep(delay)
            record, current = lookup(receipt)
            if current["task_id"] != task["task_id"]:
                raise SyncError("Task changed")
            if current.get("status") == "completed":
                task = current
                break
    if task.get("status") != "completed" or not matches(task.get("result"), data):
        raise SyncError("SMS completion not verified")
    inbox.save(request, inbox.prepare_batch(record))
    request("PATCH", features.STATUS, params={
        "order_id": "eq." + receipt["order_id"], "feature_key": "eq." + receipt["feature_key"],
    }, json_body={"forms_pending": False})
