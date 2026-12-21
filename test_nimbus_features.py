import unittest
from unittest.mock import Mock, patch

import requests

import app as sms
from services import nimbus_features as features, nimbus_forms as forms


class NimbusFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.order_id = "00000000-0000-4000-8000-000000000001"
        self.card = forms.customer_card_from_record({"payload": {
            "order": {"order_number": "ORD-2026-09905", "project_number": 456},
            "customer": {"business_name": "עסק"},
            "telephony": {"phone_range_start": "031234567", "domain_number": "1000",
                          "discrete_phone_numbers": ["048884363", "048884366"]},
            "order_items": [{"sku": "HOT-000513", "order_item_id": "one"},
                            {"sku": "HOT-000049", "order_item_id": "two"},
                            {"sku": "HOT-000484"}],
            "service_requirements": {"configured_units": [
                {"order_item_id": "one", "sms_text": "שלום"},
                {"order_item_id": "two", "sms_text": "נוסח נוסף"},
            ]},
        }})
        self.row = {**self.card, "order_id": self.order_id, "customer_domain": "6658", "receipts": []}
        self.entries = list(features.sms_entries(self.row))
        self.customer = {**self.entries[0], "numbercgr": "0772123456"}
        self.request = Mock()
        self.request.return_value.json.return_value = [self.row]
        self.db = patch.object(sms, "_supabase_request", self.request)
        self.db.start()
        self.addCleanup(self.db.stop)
        drafts = patch.object(features, "list_drafts", return_value=[])
        self.drafts = drafts.start()
        self.addCleanup(drafts.stop)
        self.addCleanup(sms.invalidate_sms_sheet_cache)

    def test_did_and_eligibility(self):
        self.assertEqual([c["text"] for c in self.entries], ["שלום", "נוסח נוסף"])
        self.assertEqual(self.customer["did"], "048884363")
        self.assertEqual(self.customer["domain"], "6658")
        self.assertEqual(list(features.pending_sms(self.request, {"9905"})), [])
        self.row.update(discrete_phone_numbers=[], customer_domain=None)
        entry = next(features.sms_entries(self.row))
        self.assertEqual((entry["did"], entry["domain"]), ("031234567", "1000"))
        self.row["features"][0]["sms_texts"] = [" "]
        self.assertEqual(len(list(features.sms_entries(self.row))), 1)
        for value in (None, " ", 0):
            self.assertEqual(list(features.sms_entries({**self.row, "project_number": value})), [])

    @patch("app.inforu_sent_numbers", return_value=set())
    @patch("app.supabase_ticketing_enabled", return_value=True)
    @patch("app.get_available_cgr_numbers", return_value=[{"number": "0772123456", "row": 312, "marked": True}])
    @patch("app.get_gspread_client")
    def test_load_data_prefers_sheet_even_after_cached_nimbus_results(self, client, numbers, enabled, sent):
        sheet = client.return_value.open_by_key.return_value.worksheet.return_value
        header = [""] * 11
        ready = ["עסק", "123", "", "", "09905", "", "", sms.STATUS_PENDING, "", "שלום", sms.K_REQUIRED_VALUE]
        sheet.get_all_values.side_effect = [
            [header], [header, ready], [header, [*ready[:7], sms.STATUS_DONE, *ready[8:]]]
        ]
        with sms.app.test_request_context("/load-data"):
            sms.session["logged_in"] = True
            direct = sms.load_data().get_json()["customers"]
            self.assertEqual([c["source"] for c in direct], ["nimbus", "nimbus"])
            self.request.reset_mock()
            customers = sms.load_data().get_json()["customers"]
            self.assertEqual(self.request.call_args.args, ("GET", features.STATUS))
            self.assertEqual(len(customers), 1)
            self.assertEqual(customers[0]["sheet_row"], 2)
            self.assertEqual(customers[0]["numbercgr"], "0772123456")
            self.assertNotIn("order_id", customers[0])
            self.request.reset_mock()
            self.assertEqual(sms.load_data().get_json()["customers"], [])
            self.assertEqual([c.args[1] for c in self.request.call_args_list],
                             [features.inbox.TABLE, features.STATUS])

    @patch("app.get_gspread_client")
    def test_sheet_failure_does_not_trigger_nimbus(self, client):
        client.side_effect = RuntimeError("Google Sheets unavailable")
        with self.assertRaises(RuntimeError):
            sms.get_pending_customers(refresh_sheet=True)
        self.request.assert_not_called()

    @patch("app.supabase_ticketing_enabled", return_value=True)
    @patch("app.get_available_cgr_numbers", return_value=[])
    @patch("app.get_gspread_client")
    def test_ineligible_sheet_rows_do_not_block_nimbus(self, client, numbers, enabled):
        sheet = client.return_value.open_by_key.return_value.worksheet.return_value
        sheet.get_all_values.return_value = [
            [""] * 11,
            ["עסק", "", "", "", "", "", "", sms.STATUS_PENDING, "", "שלום", ""],
            ["עסק", "", "", "", "", "", "", sms.STATUS_PENDING, "", "", sms.K_REQUIRED_VALUE],
        ]
        customers = sms.get_pending_customers(use_cache=False)
        self.assertEqual([c["source"] for c in customers], ["nimbus", "nimbus"])
        sheet.batch_update.assert_called_once()

    def test_multiple_texts_require_all_confirmations(self):
        self.card["features"][0]["sms_texts"].append("נוסח שלישי")
        keys = [{"feature_key": entry["feature_key"]} for entry in features.sms_entries(self.row)]
        self.assertFalse(features.with_status(self.card, keys[:1])["features"][0]["completed"])
        self.assertTrue(features.with_status(self.card, keys[:2])["features"][0]["completed"])

    @patch("app.nimbus_sms.check_before_creation")
    @patch("app.nimbus_sms.sync")
    @patch("app.requests.post")
    def test_edited_text_is_sent_to_voipappz_and_forms(self, post, sync, check):
        post.return_value.status_code = 201
        post.return_value.json.return_value = {"success": True}
        customer = {**self.customer, "original_text": "שלום", "text": "שלום מתוקן"}
        result = self.call("/create-sms", sms.create_sms, [customer]).get_json()
        self.assertTrue(result["results"][0]["success"])
        self.assertEqual(post.call_args.kwargs["data"]["vml[0][template]"], "שלום מתוקן")
        self.assertEqual(self.row["features"][0]["sms_texts"], ["שלום"])
        self.assertEqual(self.request.call_args.kwargs["json_body"]["sms_text"], "שלום מתוקן")
        self.assertEqual(sync.call_args.args[1]["sms_text"], "שלום מתוקן")
        for invalid in [{"text": "  "}, {"original_text": "שונה במקור"}]:
            result = self.call("/create-sms", sms.create_sms, [{**customer, **invalid}]).get_json()
            self.assertFalse(result["results"][0]["success"])
        post.assert_called_once()

    @patch("app.requests.post")
    def test_draft_hides_same_order_across_sources_and_blocks_stale_creation(self, post):
        self.drafts.return_value = [{"draft_key": "order:9905"}]
        sheet = {"sheet_row": 5, "order_number": "9905"}
        self.assertEqual(features.active_customers([sheet, *self.entries], self.drafts.return_value), [])
        result = self.call("/create-sms", sms.create_sms, [self.customer]).get_json()
        self.assertFalse(result["results"][0]["success"])
        post.assert_not_called()
        self.assertEqual(len(features.active_customers(self.entries, [])), 2)

    @patch("app.get_pending_customers")
    def test_draft_restore_is_scoped_and_does_not_store_text(self, pending):
        pending.return_value = features.active_customers(self.entries, [])
        for draft in [True, False]:
            with sms.app.test_request_context("/sms/draft", method="POST",
                                              json={"draft_key": "order:9905", "draft": draft}):
                sms.session.update(logged_in=True, access_level="read_write")
                self.assertTrue(sms.sms_draft().get_json()["ok"])
            self.assertEqual(self.request.call_args.args, ("POST" if draft else "DELETE", features.DRAFTS))
            if draft:
                body, = self.request.call_args.kwargs["json_body"]
                self.assertEqual(set(body), {"draft_key", "order_number", "customer_name"})
            else:
                self.assertEqual(self.request.call_args.kwargs["params"], {"draft_key": "eq.order:9905"})

    @patch("app.get_pending_customers")
    def test_bulk_draft_only_selected_orders_in_one_write(self, pending):
        pending.return_value = features.active_customers([
            self.customer, {"order_number": "12345"}, {"order_number": "32123"},
        ], [])
        payload = {"draft": True, "draft_keys": ["order:9905", "order:32123", "order:9905"]}
        with sms.app.test_request_context("/sms/draft", method="POST", json=payload):
            sms.session.update(logged_in=True, access_level="read_write")
            self.assertTrue(sms.sms_draft().get_json()["ok"])
        pending.assert_called_once()
        self.request.assert_called_once()
        records = self.request.call_args.kwargs["json_body"]
        self.assertEqual([row["draft_key"] for row in records], ["order:9905", "order:32123"])
        self.request.reset_mock()
        payload["draft_keys"].append("order:98765")
        with sms.app.test_request_context("/sms/draft", method="POST", json=payload):
            sms.session.update(logged_in=True, access_level="read_write")
            self.assertEqual(sms.sms_draft()[1], 409)
        self.request.assert_not_called()

    def test_confirmed_entry_hidden_even_before_cgr_save(self):
        self.row["receipts"] = [{**self.customer, "cgr_saved": False}]
        outstanding = []
        pending = list(features.pending_sms(self.request, set(), unallocated=outstanding))
        self.assertEqual([e["text"] for e in pending], ["נוסח נוסף"])
        self.assertEqual([e["numbercgr"] for e in outstanding], ["0772123456"])
        self.row["receipts"][0]["cgr_saved"] = True
        outstanding.clear()
        self.assertEqual(list(features.pending_sms(self.request, set(), unallocated=outstanding)), pending)
        self.assertEqual(outstanding, [])

    @patch("app.supabase_ticketing_enabled", return_value=True)
    @patch("app.get_drive_service")
    def test_multiple_recordings_require_choice_before_moving_file(self, drive, enabled):
        self.row["features"].append({"sku": "HOT-000487"})
        files = drive.return_value.files.return_value
        files.get.return_value.execute.return_value = {"name": "09905.wav", "parents": [sms.DRIVE_FOLDER_ID]}
        with sms.app.test_request_context("/mark-done/file", method="POST"):
            sms.session["logged_in"] = True
            result, code = sms.mark_record_done("file")
            self.assertEqual(code, 409)
            self.assertEqual(len(result.get_json()["choices"]), 2)
            files.update.assert_not_called()
        files.list.return_value.execute.return_value = {"files": [{"id": "done"}]}
        files.update.return_value.execute.return_value = {"parents": ["done"]}
        with sms.app.test_request_context("/mark-done/file", method="POST", data={"feature_key": "HOT-000487:1"}):
            sms.session["logged_in"] = True
            self.assertTrue(sms.mark_record_done("file").get_json()["ok"])
        self.assertEqual(self.request.call_args.kwargs["json_body"],
                         [{"order_id": self.order_id, "feature_key": "HOT-000487:1"}])

    def call(self, endpoint, func, customers):
        with sms.app.test_request_context(endpoint, method="POST", json={"customers": customers}):
            sms.session.update(logged_in=True, access_level="read_write")
            return func()

    @patch("app.get_gspread_client")
    @patch("app.nimbus_sms.sync")
    @patch("app.requests.post")
    def test_external_done_changes_only_selected_sms_without_allocation(self, post, sync, sheets):
        selected = dict(self.customer, original_text=self.customer["text"], text="עריכה זמנית")
        result = self.call("/sms/status-done", sms.sms_status_done, [selected])
        self.assertEqual(result.get_json(), {"ok": True, "updated": 1})
        self.assertEqual(self.request.call_args.args, ("POST", features.STATUS))
        saved, = self.request.call_args.kwargs["json_body"]
        self.assertEqual(saved, {"order_id": self.order_id, "feature_key": self.customer["feature_key"],
                                 "domain": "6658", "sms_item_id": "one"})
        self.row["receipts"] = [{**saved, "cgr_saved": True, "forms_pending": False}]
        self.assertEqual(list(features.sms_entries(self.row, include_unallocated=True)), self.entries[1:])
        card = features.with_status(self.card, self.row["receipts"])
        self.assertEqual([f["completed"] for f in card["features"]], [True, False, False])
        self.assertEqual(card["features"][0]["sms_texts"], ["שלום"])
        post.assert_not_called()
        sync.assert_not_called()
        sheets.assert_not_called()

    def test_external_done_rejects_stale_selection_drafts_and_read_only(self):
        selected = [dict(c, original_text=c["text"]) for c in self.entries]
        for invalid in ({"feature_key": "HOT-000484:1"}, {"original_text": "שונה"}):
            customers = [selected[0], {**selected[1], **invalid}]
            self.assertEqual(self.call("/sms/status-done", sms.sms_status_done, customers)[1], 409)
        self.drafts.return_value = [{"draft_key": features.draft_key(self.customer)}]
        self.assertEqual(self.call("/sms/status-done", sms.sms_status_done, selected)[1], 409)
        with sms.app.test_request_context("/sms/status-done", method="POST", json={"customers": selected}):
            sms.session.update(logged_in=True, access_level="read_only")
            self.assertEqual(sms.sms_status_done()[1], 403)
        self.assertTrue(all(c.args[0] == "GET" for c in self.request.call_args_list))

    @patch("app.get_gspread_client")
    def test_external_sheet_done_only_updates_status_column(self, client):
        book = client.return_value.open_by_key.return_value
        sheet = book.worksheet.return_value
        sheet.get_all_values.return_value = [
            [], ["עסק", "", "", "", "09905", "", "", sms.STATUS_PENDING, "", "שלום", sms.K_REQUIRED_VALUE],
        ]
        customer = dict(sheet_row=2, draft_key="order:9905", original_text="שלום", domain="1000", cgr_row=314)
        result = self.call("/sms/status-done", sms.sms_status_done, [customer])
        self.assertTrue(result.get_json()["ok"])
        book.worksheet.assert_called_once_with(sms.SHEET_NAME)
        sheet.batch_update.assert_called_once_with([{"range": "H2", "values": [["בוצע"]]}])

    @patch("app.nimbus_sms.check_before_creation")
    @patch("app.nimbus_sms.sync")
    @patch("app.requests.post")
    def test_receipt_only_after_confirmed_response(self, post, sync, check):
        bad = Mock(status_code=200)
        bad.json.return_value = {"errors": ["rejected"]}
        good = Mock(status_code=201)
        good.json.return_value = {"environment": [{"name": "6658"}]}
        post.side_effect = [bad, requests.ReadTimeout(), good]
        for expected in (False, False, True):
            response = self.call("/create-sms", sms.create_sms, [self.customer])
            self.assertEqual(response.get_json()["results"][0]["success"], expected)
            self.assertEqual(self.request.call_args.args[0], "POST" if expected else "GET")
        receipt = self.request.call_args.kwargs["json_body"]
        sync.assert_called_once()
        self.assertEqual(receipt["feature_key"], self.customer["feature_key"])
        self.assertFalse(receipt["cgr_saved"])
        self.row["receipts"].append(receipt)
        self.assertFalse(features.with_status(self.card, [receipt])["features"][0]["completed"])
        receipt["forms_pending"] = False
        self.call("/create-sms", sms.create_sms, [self.customer])
        self.assertEqual(post.call_count, 3)
        updated = features.with_status(self.card, [receipt])
        self.assertEqual([f["completed"] for f in updated["features"]], [True, False, False])
        receipt["cgr_saved"] = True
        self.assertEqual([c["text"] for c in features.sms_entries(self.row)], ["נוסח נוסף"])

    @patch("app.get_gspread_client")
    @patch("app.requests.post")
    @patch("app.nimbus_sms.check_before_creation")
    @patch("app.nimbus_sms.sync")
    def test_forms_retry_uses_stored_text_without_recreating(self, sync, check, post, client):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"success": True}
        sync.side_effect = [requests.Timeout(), RuntimeError("unavailable"), None]
        edited = dict(self.customer, original_text=self.customer["text"], text="נוסח מתוקן")
        result = self.call("/create-sms", sms.create_sms, [edited]).get_json()["results"][0]
        self.assertFalse(result["success"])
        self.assertTrue(result["forms_pending"])
        receipt = self.request.call_args.kwargs["json_body"]
        self.request.return_value.json.return_value = [receipt]
        self.assertEqual(self.call("/mark-done", sms.mark_done, [self.customer])[1], 502)
        client.assert_not_called()
        cgr = client.return_value.open_by_key.return_value.worksheet.return_value
        cgr.get.return_value = [[receipt["numbercgr"], "", ""]]
        with patch("app.append_log"):
            self.assertTrue(self.call("/mark-done", sms.mark_done, [self.customer]).get_json()["ok"])
        self.assertEqual(sync.call_args.args[1]["sms_text"], "נוסח מתוקן")
        post.assert_called_once()
        cgr.batch_update.assert_called_once()

    @patch("app.append_log")
    @patch("app.get_gspread_client")
    def test_direct_done_requires_receipt_and_only_updates_cgr(self, client, log):
        self.request.return_value.json.return_value = []
        self.assertEqual(self.call("/mark-done", sms.mark_done, [self.customer])[1], 409)
        client.assert_not_called()
        self.request.return_value.json.return_value = [{**self.customer, "cgr_saved": False}]
        book = client.return_value.open_by_key.return_value
        cgr = book.worksheet.return_value
        cgr.get.return_value = [["0772123456", "", ""]]
        result = self.call("/mark-done", sms.mark_done, [{**self.customer, "sheet_row": 99}])
        self.assertTrue(result.get_json()["ok"])
        self.assertTrue(all(c.args == (sms.CGR_SHEET_NAME,) for c in book.worksheet.call_args_list))
        update = cgr.batch_update.call_args.args[0][0]
        self.assertEqual(update["range"], f"C{sms.CGR_START_ROW}:E{sms.CGR_START_ROW}")
        self.assertEqual(update["values"][0][::2], ["6658", True])
        self.assertEqual(self.request.call_args.kwargs["json_body"], {"cgr_saved": True})

    @patch("app.supabase_ticketing_enabled", return_value=True)
    @patch("app.get_drive_service")
    def test_recording_requires_confirmed_move(self, drive, enabled):
        files = drive.return_value.files.return_value
        files.get.return_value.execute.return_value = {"name": "09905.wav", "parents": [sms.DRIVE_FOLDER_ID]}
        files.list.return_value.execute.return_value = {"files": [{"id": "done"}]}
        files.update.return_value.execute.side_effect = [{"parents": []}, {"parents": ["done"]}]
        with sms.app.test_request_context("/mark-done/file", method="POST"):
            sms.session["logged_in"] = True
            self.assertEqual(sms.mark_record_done("file")[1], 502)
            self.assertEqual(self.request.call_args.args[0], "GET")
            self.assertTrue(sms.mark_record_done("file").get_json()["ok"])
        receipts = self.request.call_args.kwargs["json_body"]
        self.assertEqual(receipts, [{"order_id": self.order_id, "feature_key": "HOT-000484:1"}])
