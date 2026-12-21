import os
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import requests

from services import nimbus_sms as sms, nimbus_forms as forms


class FormsSmsTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.receipt = dict(order_id="00000000-0000-4000-8000-000000000001", sms_item_id="item",
                            forms_pending=True, sms_text="נוסח מתוקן", feature_key="HOT-000049:1:0")
        self.task = dict(task_id="task", task_type="sms", status="available",
                         sources=[dict(order_item_id="item", quantity=1)])
        self.record = dict(order_id=self.receipt["order_id"], revision=1, payload={
            "order": {"order_number": "ORD-2026-00123"},
            "technical_preparation": [self.task],
            "order_items": [{"sku": "HOT-000049", "order_item_id": "item"}],
            "service_requirements": {"configured_units": [{"order_item_id": "item", "sms_text": "מקור"}]},
        })
        for p in (patch.dict(os.environ, FORMSURL="https://forms.invalid", FORMSTOKEN="test"),
                  patch.object(forms, "fetch_orders", side_effect=lambda params: {"records": [deepcopy(self.record)]})):
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(requests, "patch", side_effect=self.mutate)
        self.send = p.start()
        self.addCleanup(p.stop)

    def mutate(self, url, *, json, **kwargs):
        self.assertTrue(url.endswith("/central-orders/preparation"))
        self.assertEqual(json["order_item_id"], "item")
        op = json["operation"]
        if op == "claim":
            self.assertEqual(json["data"], {})
            self.task["status"] = "in_progress"
        elif op == "configure":
            self.task["configuration"] = json["data"]
        else:
            self.assertEqual(op, "complete_sms")
            self.task.update(status="completed", result=json["data"])
        self.record["revision"] += 1
        response = Mock(status_code=200)
        response.json.return_value = dict(order_id=self.record["order_id"], task_id="task")
        return response

    def test_new_task_uses_order_number_and_preserves_sales(self):
        sms.check_before_creation(self.db, {**self.receipt, "text": "מקור"})
        sms.sync(self.db, self.receipt)
        calls = self.send.call_args_list
        self.assertEqual([c.kwargs["json"]["operation"] for c in calls], ["claim", "configure", "complete_sms"])
        self.assertEqual(len({c.kwargs["headers"]["Idempotency-Key"] for c in calls}), 3)
        self.assertEqual(self.task["result"], {"sms_identifier": "ORD-2026-00123", "sms_text": "נוסח מתוקן"})
        self.assertEqual(self.record["payload"]["service_requirements"]["configured_units"][0]["sms_text"], "מקור")
        saved = self.db.call_args_list[0].kwargs["json_body"]["snapshots"][0]
        self.assertEqual(saved["card"]["features"][0]["sms_texts"], ["נוסח מתוקן"])
        self.assertEqual(self.db.call_args.kwargs["json_body"], {"forms_pending": False})

    def test_retry_after_lost_completion_response(self):
        self.task.update(status="in_progress", configuration={"sms_identifier": "existing", "sms_text": "טיוטה"})
        self.assertEqual(forms.customer_card_from_record(self.record)["features"][0]["sms_texts"], ["טיוטה"])

        def lost(*args, **kwargs):
            response = self.mutate(*args, **kwargs)
            if self.task["status"] == "completed":
                raise requests.Timeout()
            return response

        self.send.side_effect = lost
        with self.assertRaises(requests.Timeout):
            sms.sync(self.db, self.receipt)
        self.db.assert_not_called()
        sms.sync(self.db, self.receipt)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.task["result"]["sms_identifier"], "existing")
        self.assertEqual(self.db.call_args.kwargs["json_body"], {"forms_pending": False})

    def test_mismatch_does_not_confirm(self):
        self.task.update(status="completed", result={"sms_text": "אחר"})
        with self.assertRaises(sms.SyncError):
            sms.sync(self.db, self.receipt)
        self.send.assert_not_called()
        self.db.assert_not_called()

    def test_ambiguous_task_rejected_before_provisioning(self):
        self.record["payload"]["technical_preparation"].append(dict(self.task, task_id="other"))
        with self.assertRaises(sms.SyncError):
            sms.check_before_creation(self.db, self.receipt)
        self.send.assert_not_called()
