import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import app
from services import nimbus_reports as reports


def card(number, manager, sku="HOT-000049"):
    return dict(order_id=number, order_number="ORD-2026-" + number,
                business_name="עסק", business_id="001234567", project_manager=manager,
                created_at="2026-10-01T01:00:00Z",
                features=[dict(sku=sku, sms_texts=["שלום"], is_sms=sku == "HOT-000049")])


def receipt(number, cgr, pending=False):
    return dict(order_id=number, feature_key="HOT-000049:1:0", forms_pending=pending,
                confirmed_at="2026-11-30T22:05:00Z", numbercgr=cgr)


class NimbusReportTests(unittest.TestCase):
    @patch.dict("os.environ", DAILY_FEATURES_TOKEN="test-token")
    @patch("app.israel_now")
    @patch("app.send_plain_email")
    def test_daily_features(self, send, now):
        from datetime import datetime
        from io import BytesIO
        from openpyxl import load_workbook
        client = app.app.test_client()
        path = "/api/cron/completed-features"
        headers = {"Authorization": "Bearer test-token"}
        self.assertEqual(client.post(path).status_code, 401)
        now.return_value = datetime(2026, 12, 27, 19)
        response = client.post(path, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        with patch.object(app, "get_feature_report_counts", return_value={"rows": []}):
            self.assertEqual(client.post(path, headers=headers).status_code, 204)
        send.assert_not_called()
        sheet = load_workbook(BytesIO(response.data)).active
        self.assertEqual(sheet.title, "פיצ'רים לאחר ביצוע")
        report = app.get_feature_report_counts("2026-12")
        self.assertEqual([[v or "" for v in row] for row in sheet.values], [report["headers"], *report["rows"]])

    def setUp(self):
        self.all_services = app.FEATURE_REPORT_SERVICES.copy()
        self.cards = [card("00905", " מעיין  כהן "), card("00906", "דנה כהן"),
                      card("00907", "מעין כהן"), card("00908", "דנה כהן", "HOT-000515")]
        self.receipts = [receipt("00905", "0771234567"), receipt("00906", "0771234568"),
                         receipt("00907", "0771234569", True)]
        self.sheets = {s["sheet"]: [["header"]] for s in app.FEATURE_STATUS_SERVICES}
        self.sheets[app.CGR_SHEET_NAME] = [
            ["header"], ["771234567", "", "1000", "2027-01-01", "TRUE"],
            ["0772222222", "", "2000", "2026-12-01", "TRUE"],
            ["0772222222", "", "2000", "2026-12-02", "TRUE"],
            ["0771234569", "", "3000", "2026-12-10", "TRUE"],
        ]
        self.sheets[app.SHEET_NAME].append(["עסק", "1234567", "", "", "905", "דנה כהן",
                                            "01/10/2026", "ממתין"])
        book = Mock()
        book.worksheet.side_effect = lambda name: Mock(get_all_values=lambda: self.sheets[name])
        self.book = book
        self.google = Mock(open_by_key=lambda key: book)
        self.batch = self.google.http_client.values_batch_get
        self.batch.side_effect = lambda key, ranges: {"valueRanges": [
            {"values": self.sheets[config["sheet"]]} for config in app.FEATURE_STATUS_SERVICES
        ]}
        for mock in (patch.object(app, "supabase_ticketing_enabled", return_value=True),
                     patch.object(app, "FEATURE_STATUS_CACHE", {}),
                     patch.object(reports, "orders", return_value=self.cards),
                     patch.object(reports, "receipts", return_value=self.receipts),
                     patch.object(app, "dashboard_services_waiting_total", return_value=0),
                     patch.object(app, "FEATURE_REPORT_SERVICES", {"sms": app.FEATURE_REPORT_SERVICES["sms"]}),
                     patch.object(app, "get_gspread_client", return_value=self.google)):
            mock.start()
            self.addCleanup(mock.stop)
        app.invalidate_feature_report_cache()
        self.addCleanup(app.invalidate_feature_report_cache)

    @patch("app.register_service_activity")
    @patch("app.send_plain_email")
    def test_completed_month_table_and_mail(self, send, activity):
        from io import BytesIO
        from openpyxl import load_workbook

        client = app.app.test_client()
        with client.session_transaction() as session:
            session.update(logged_in=True, username="manager@example.com", role="user",
                           allowed_pages=["features_report"], access_level="read_write")
        self.assertIn("פיצ'רים לאחר ביצוע", client.get("/features-report").get_data(as_text=True))
        self.assertIn('class="feature-done">בוצע', client.get("/dashboard-reports").get_data(as_text=True))
        report = client.get("/features-report-data?month=2026-12").json["report"]
        self.assertEqual(len(report["rows"]), report["total"])
        self.assertEqual(report["total"], 3)
        self.assertTrue(all(row[0].endswith("/12/2026") and row[8] == "בוצע" for row in report["rows"]))
        self.assertEqual(report["headers"][10], "תאריך הזמנה")
        self.assertEqual(next(r[10] for r in report["rows"] if r[4] == "ORD-2026-00905"), "01/10/2026")
        self.assertIn("ORD-2026-00905", [r[4] for r in report["rows"]])
        path = "/features-report-send"
        data = {"email": "user@example.com", "month": "2026-12"}
        for bad in [{"month": ""}, {"month": "2026-13"}, {"email":"a,b@example.com"}, {"month":"2027-01"}]:
            self.assertEqual(client.post(path, json={**data, **bad}).status_code, 400)
        send.assert_not_called()
        self.assertTrue(client.post(path, json=data).json["ok"])
        self.assertEqual(send.call_args.args[0], data["email"])
        self.assertIn("12/2026", send.call_args.args[1])
        file, = send.call_args.kwargs["attachments"]
        sheet = load_workbook(BytesIO(file["content"])).active
        self.assertEqual([[v or "" for v in row] for row in sheet.values], [report["headers"], *report["rows"]])
        send.reset_mock()
        bot_rows = [row.copy() for row in report["rows"][:2]]
        for row in bot_rows:
            row[1] = "BOT"
        mixed = {**report, "rows": report["rows"] + bot_rows, "total": 5}
        with patch.object(app, "get_feature_report_counts", return_value=mixed):
            for invalid in ("unknown", None, []):
                self.assertEqual(client.post(path, json={**data, "feature": invalid}).status_code, 400)
            send.assert_not_called()
            self.assertTrue(client.post(path, json={**data, "feature": "BOT"}).json["ok"])
            self.assertIn("BOT", send.call_args.args[1])
            self.assertIn("הוא 2.", send.call_args.args[2])
            filtered = load_workbook(BytesIO(send.call_args.kwargs["attachments"][0]["content"])).active
            self.assertEqual([[v or "" for v in row] for row in list(filtered.values)[1:]], bot_rows)
            self.assertTrue(client.post(path, json={**data, "feature": ""}).json["ok"])
            full = load_workbook(BytesIO(send.call_args.kwargs["attachments"][0]["content"])).active
            self.assertEqual(full.max_row, 6)
        send.side_effect = RuntimeError()
        self.assertEqual(client.post(path, json=data).status_code, 502)
        with client.session_transaction() as session:
            session["access_level"] = "read_only"
        self.assertEqual(client.post(path, json=data).status_code, 403)
        with client.session_transaction() as session:
            session.update(access_level="read_write", allowed_pages=["feature_cancellations"])
        self.assertEqual(client.post(path, json=data).status_code, 403)

    @patch("app.get_done_recordings_for_month")
    def test_completed_details_match_all_service_counts(self, recordings):
        recordings.return_value = [dict(order_id="00123", business_name="אולפן",
                                        modified_date=reports.local_date("2026-12-03"), music_type="with_music")]
        for config in (self.all_services["bot"], self.all_services["human"]):
            row = ["לקוח", "001", "", "123", "00456", "", "", "בוצע"] + [""] * 11
            row[config["date_col"]-1] = "12/02/2026"
            self.sheets[config["sheet"]].extend([row, row[:7] + ["ממתין"] + row[8:]])
        with patch.dict(app.FEATURE_REPORT_SERVICES, self.all_services, clear=True):
            report = app.get_feature_report_counts("2026-12", use_cache=False)
        self.assertEqual(report["total"], 6)
        self.assertEqual(len(report["rows"]), 6)
        self.assertEqual(report["rows"][0][2], "אולפן")
        self.assertEqual({r[1] for r in report["rows"][1:3]}, {"BOT", "מוקד"})

    def test_completed_order_date_from_column_g(self):
        for config in self.all_services.values():
            if config.get("checkbox"):
                continue
            with self.subTest(service=config["label"]):
                row = ["לקוח", "001", "", "123", "456", "מנהל", " 2/11/2026 16:02"]
                result = app.completed_row(datetime(2026, 12, 5), config["label"], row)
                self.assertEqual(result[0], "05/12/2026")
                self.assertEqual(result[10], "02/11/2026")
                self.assertEqual(app.completed_row(datetime(2026, 12, 5), config["label"])[10], "")

    def test_number_dedup_across_months_and_forms_retry(self):
        self.assertEqual(app.get_feature_report_counts("2026-12")["total"], 3)
        self.assertEqual(app.get_feature_report_counts("2027-01")["total"], 0)
        graph = app.get_feature_report_monthly_totals("2026-11", "2027-01")
        self.assertEqual([m["total"] for m in graph["months"]], [0, 3, 0])
        dashboard = app.build_feature_status_dashboard("2026-12")
        self.assertEqual(dashboard["summary"]["done_count"], 3)
        self.assertEqual(len(dashboard["entries"]), 2)
        self.receipts[-1]["forms_pending"] = False
        self.assertEqual(app.get_feature_report_counts("2026-12")["total"], 4)
        graph = app.get_feature_report_monthly_totals("2026-11", "2027-01")
        self.assertEqual(graph["months"][1]["total"], 4)

    def test_exact_manager_and_search_types_share_merged_results(self):
        self.cards[0]["project_number"] = "00123"
        result = app.build_feature_status_dashboard("2026-12", "מעין כהן", "project_manager")
        self.assertCountEqual(result["available_project_managers"], ["מעין כהן", "דנה כהן"])
        entry, = result["entries"]
        self.assertEqual(entry["order_id"], "ORD-2026-00905")
        self.assertEqual(entry["project_number"], "00123")
        self.assertEqual(entry["date"], "2026-12-01")
        self.assertEqual(entry["status"], "בוצע")
        self.assertEqual(app.build_feature_status_export_rows([entry])[0][5], "מעין כהן")
        for query in ("ORD-2026-00905", "00905", "905"):
            found = app.build_feature_status_dashboard("2026-10", query, "order_id")
            self.assertEqual(found["entries"], [entry])
        other = app.build_feature_status_dashboard("2026-12", "דנה כהן", "project_manager")
        self.assertEqual([x["order_id"] for x in other["entries"]], ["ORD-2026-00906"])
        ids = app.build_feature_status_dashboard("2026-12", "1234567", "customer_id", "ממתין")
        self.assertEqual(len(ids["entries"]), 2)
        self.assertFalse(app.build_feature_status_dashboard("2026-12", "עסק", "customer_id")["entries"])

    @patch("app.register_service_activity")
    @patch("app.send_plain_email")
    def test_monthly_status_mail(self, send, activity):
        from io import BytesIO
        from openpyxl import load_workbook

        client = app.app.test_client()
        path = "/features-status-send"
        data = dict(email="test@example.com", month="2026-12")
        self.assertEqual(client.post(path, json=data).status_code, 403)
        with client.session_transaction() as session:
            session.update(logged_in=True, username="manager@example.com", role="user",
                           allowed_pages=["features_status"], access_level="read_write")
        self.assertIn('id="status-mail"', client.get("/features-status").get_data(as_text=True))
        base = ["עסק", "00123", "", "00456", "905", "דנה כהן", "01/12/2026"]
        self.sheets[app.SHEET_NAME][0] = [""] * 11 + ['מת"ל', "מייל מתל", "", "מספר אתר"]
        self.sheets[app.SHEET_NAME].extend([base + ["ממתין לאישור", "", "", "לתאם עם הלקוח", "שם בדיקה", "other@example.com", "פניה", "00057"]] * 31 + [base + ["בוצע"]])
        self.sheets[app.SHEET_NAME].append(base[:5] + ["מעין כהן", base[6], "ממתין"])
        self.sheets[app.BOT_SHEET_NAME].append(base + ["ממתין"])
        for invalid in [dict(email="a,b@example.com"), dict(month=""), dict(month="2026-13"),
                        dict(feature="unknown"), dict(status=[]), dict(month="2027-01")]:
            self.assertEqual(client.post(path, json={**data, **invalid}).status_code, 400)
        send.assert_not_called()
        filtered = dict(data, feature="sms", status="ממתין", project_manager="דנה כהן")
        self.assertTrue(client.post(path, json=filtered).json["ok"])
        self.assertEqual(send.call_args.args[0], data["email"])
        file, = send.call_args.kwargs["attachments"]
        sheet = load_workbook(BytesIO(file["content"])).active
        self.assertEqual(sheet.max_row, 32)
        self.assertEqual(list(sheet.values)[1], ("01/12/2026", "SMS", "עסק", "00123", "905",
                                                "00456", "00057", "דנה כהן", "שם בדיקה", "ממתין לאישור", "לתאם עם הלקוח"))
        self.assertEqual(sheet["G1"].value, "מספר אתר")
        self.assertEqual(sheet["I1"].value, 'מת"ל')
        self.assertEqual(sheet["K1"].value, "הערות")
        self.assertTrue(sheet["K2"].alignment.wrap_text)
        self.assertTrue(client.post(path, json=data).json["ok"])
        full = load_workbook(BytesIO(send.call_args.kwargs["attachments"][0]["content"])).active
        self.assertEqual(full.max_row, 35)
        self.batch.assert_called_once()
        send.side_effect = RuntimeError()
        self.assertEqual(client.post(path, json=data).status_code, 502)
        send.reset_mock()
        app.FEATURE_STATUS_CACHE["features"]["expires"] = 0
        self.batch.side_effect = RuntimeError("Quota exceeded")
        self.assertEqual(client.post(path, json=data).status_code, 503)
        with client.session_transaction() as session:
            session["access_level"] = "read_only"
        self.assertNotIn('id="status-mail"', client.get("/features-status").get_data(as_text=True))
        self.assertEqual(client.post(path, json=data).status_code, 403)
        with client.session_transaction() as session:
            session.update(allowed_pages=["features_report"], access_level="read_write")
        self.assertEqual(client.post(path, json=data).status_code, 403)
        send.assert_not_called()

    def test_monthly_sheet_view_keeps_each_feature_status(self):
        base = ["עסק", "1234567", "", "00456", "905", "דנה כהן"]
        self.sheets[app.SHEET_NAME].extend([
            base + ["01/12/2026", "ממתין לאישור", "", "", "הערה ראשונה", "", "", "", "", "לא להצגה"],
            base + ["31/12/2026", "בוצע", "", "", "הערה שנייה"],
            base + ["01/01/2027", "מבוטל"],
        ])
        self.sheets[app.RECORDING_OPENING_SHEET_NAME].append(base + ["02.12.2026, 13:20", "", "בבדיקה", "הערת אולפן"])
        self.sheets[app.F2M_SHEET_NAME].append(base + ["03/12/2026", "", "04/12/2026"])
        client = app.app.test_client()
        with client.session_transaction() as session:
            session.update(logged_in=True, allowed_pages=["features_status"])
        params = dict(month="2026-12", source="sheets")
        data = client.get("/features-status-data", query_string=params).get_json()
        self.assertEqual(data["summary"]["total_entries"], 4)
        self.assertEqual(data["visible_entry_count"], 4)
        self.assertEqual([row["notes"] for row in data["entries"]],
                         ["הערה שנייה", "", "הערת אולפן", "הערה ראשונה"])
        self.assertEqual({item["project_number"] for item in data["entries"]}, {"00456"})
        self.assertEqual([item["status"] for item in data["entries"]],
                         ["בוצע", "לא הוגדר", "בבדיקה", "ממתין לאישור"])
        self.assertEqual(data["services"][0]["key"], "sms")
        self.assertEqual(data["services"][0]["entry_count"], 2)
        params.update(status="ממתין", query_type="project_manager", query="דנה כהן")
        result = client.get("/features-status-data", query_string=params).get_json()
        self.assertEqual([item["status"] for item in result["entries"]], ["ממתין לאישור"])
        csv = client.get("/features-status-export", query_string=dict(params, format="csv"))
        self.assertIn("ממתין לאישור", csv.get_data(as_text=True))
        self.assertIn("הערה ראשונה", csv.get_data(as_text=True))
        self.assertNotIn("לא להצגה", csv.get_data(as_text=True))
        self.batch.assert_called_once()
        self.assertEqual(len(self.batch.call_args.args[1]), 7)
        self.assertIn("'SMS'!A:R", self.batch.call_args.args[1])
        self.assertIn(f"'{app.HUMAN_SERVICE_SHEET_NAME}'!A:R", self.batch.call_args.args[1])
        self.book.worksheet.assert_not_called()

    def test_status_concurrent_requests_and_quota_recovery(self):
        from concurrent.futures import ThreadPoolExecutor
        def load(month):
            return app.build_feature_status_dashboard(month, sheet_month=True)

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(load, ["2026-10", "2026-12"] * 5))
        self.assertEqual([r["visible_entry_count"] for r in results], [1, 0] * 5)
        self.batch.assert_called_once()
        app.FEATURE_STATUS_CACHE["features"]["expires"] = 0
        fetch = self.batch.side_effect
        self.batch.side_effect = RuntimeError("Quota exceeded")
        stale = load("2026-10")
        self.assertTrue(stale["stale_since"])
        self.assertEqual(stale["entries"], results[0]["entries"])
        self.assertEqual(load("2026-12")["visible_entry_count"], 0)
        self.assertEqual(self.batch.call_count, 2)
        app.FEATURE_STATUS_CACHE["features"]["retry_at"] = 0
        self.batch.side_effect = fetch
        self.assertFalse(load("2026-10")["stale_since"])
        self.assertEqual(self.batch.call_count, 3)

    def test_status_cold_quota_error_does_not_repeat_requests(self):
        self.batch.side_effect = RuntimeError("Quota exceeded")
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "(?i)quota exceeded"):
                app.build_feature_status_dashboard("2026-12", sheet_month=True)
        self.batch.assert_called_once()

    def test_status_search_reuses_monthly_snapshot_and_manual_allocations(self):
        self.receipts.append(receipt("00908", None))
        features = self.batch.side_effect
        self.batch.side_effect = lambda key, ranges: (
            {"valueRanges": [{"values": self.sheets[app.CGR_SHEET_NAME]}]}
            if len(ranges) == 1 else features(key, ranges)
        )
        app.build_feature_status_dashboard("2026-12", sheet_month=True)
        for number in ("905", "906"):
            found = app.build_feature_status_dashboard("2026-10", number, "order_id", sheet_month=True)
            self.assertEqual(len(found["entries"]), 1)
        self.assertEqual([len(call.args[1]) for call in self.batch.call_args_list], [7, 1])
        self.book.worksheet.assert_not_called()

    def test_sms_sheet_cannot_create_or_override_forms_orders(self):
        self.cards.append(card("00909", "דנה כהן"))
        for number in ("909", "999"):
            self.sheets[app.SHEET_NAME].append(["עסק", "1234567", "", "", number, "", "01/10/2026", "בוצע"])
        entry, = app.build_feature_status_dashboard("2026-10", "909", "order_id")["entries"]
        self.assertEqual((entry["status"], entry["sheet"]), ("ממתין", "Nimbus 360"))
        self.assertFalse(app.build_feature_status_dashboard("2026-10", "999", "order_id")["entries"])
        self.assertNotIn((app.SHEET_NAME,), [call.args for call in self.book.worksheet.call_args_list])

    def test_sheet_and_nimbus_bot_use_single_current_manager(self):
        self.sheets[app.BOT_SHEET_NAME].append(["עסק", "1234567", "", "", "908", "מעין כהן",
                                                "01/10/2026", "ממתין"])
        self.receipts.append(dict(order_id="00908", feature_key="HOT-000515:1",
                                  confirmed_at="2026-12-12T09:00:00Z"))
        data = app.build_feature_status_dashboard("2026-12", "908", "order_id")
        item, = data["entries"]
        self.assertEqual((item["project_manager"], item["status"]), ("דנה כהן", "בוצע"))
        self.assertEqual(item["date"], "2026-12-12")
        self.assertIn("Nimbus 360", item["sheet"])

    def test_external_sms_counts_once_for_missing_domain_on_mark_date(self):
        self.cards.append(card("00909", "דנה כהן"))
        self.receipts.append(dict(order_id="00909", feature_key="HOT-000049:1:0",
                                  numbercgr=None, domain="6769", confirmed_at="2026-12-20T08:00:00Z"))
        self.receipts.append(dict(self.receipts[-1]))
        result = app.build_feature_status_dashboard("2026-12", status_filter="בוצע")
        self.assertEqual(result["summary"]["done_count"], 4)
        self.assertEqual(app.get_feature_report_counts("2026-12")["total"], 4)
        self.assertEqual(app.get_feature_report_counts("2026-10")["total"], 0)

    def test_existing_domain_keeps_original_date_and_distinct_real_numbers(self):
        self.cards.append(card("29865", "דנה כהן"))
        self.receipts.append(dict(order_id="29865", feature_key="HOT-000049:1:0",
                                  numbercgr=None, domain="6769", confirmed_at="2027-01-02T08:00:00Z"))
        self.sheets[app.CGR_SHEET_NAME].append(["772327458", "", "6769", "12/17/2026", "TRUE", "0772327458"])
        result = app.build_feature_status_dashboard("2026-12", status_filter="בוצע")
        self.assertEqual(result["summary"]["done_count"], 4)
        item, = [entry for entry in result["entries"] if entry["order_id"] == "ORD-2026-29865"]
        self.assertEqual(item["date"], "2026-12-17")
        self.assertEqual(app.get_feature_report_counts("2027-01")["total"], 0)
        self.assertEqual(app.get_feature_report_counts("2026-12")["total"], 4)
        self.sheets[app.CGR_SHEET_NAME].append(["0772327499", "", "6769", "12/01/2026", "TRUE"])
        self.assertEqual(app.get_feature_report_counts("2026-12", use_cache=False)["total"], 5)

    def test_existing_nimbus_domain_not_counted_twice(self):
        self.receipts[0]["domain"] = "6769"
        self.cards.append(card("29865", "דנה כהן"))
        self.receipts.append(dict(order_id="29865", feature_key="HOT-000049:1:0",
                                  numbercgr=None, domain="6769", confirmed_at="2026-12-20T08:00:00Z"))
        self.assertEqual(app.get_feature_report_counts("2026-12")["total"], 3)
        self.assertEqual(app.build_feature_status_dashboard("2026-12")["summary"]["done_count"], 3)
        query = app.build_feature_status_dashboard(query_type="order_id", query_text="29865")
        self.assertEqual(query["entries"][0]["status"], "בוצע")
