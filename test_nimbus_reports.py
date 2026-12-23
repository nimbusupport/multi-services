import unittest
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
    def setUp(self):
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
        for mock in (patch.object(app, "supabase_ticketing_enabled", return_value=True),
                     patch.object(reports, "orders", return_value=self.cards),
                     patch.object(reports, "receipts", return_value=self.receipts),
                     patch.object(app, "dashboard_services_waiting_total", return_value=0),
                     patch.object(app, "FEATURE_REPORT_SERVICES", {"sms": app.FEATURE_REPORT_SERVICES["sms"]}),
                     patch.object(app, "get_gspread_client", return_value=Mock(open_by_key=lambda key: book))):
            mock.start()
            self.addCleanup(mock.stop)
        app.invalidate_feature_report_cache()
        self.addCleanup(app.invalidate_feature_report_cache)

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
        result = app.build_feature_status_dashboard("2026-12", "מעין כהן", "project_manager")
        self.assertCountEqual(result["available_project_managers"], ["מעין כהן", "דנה כהן"])
        entry, = result["entries"]
        self.assertEqual(entry["order_id"], "ORD-2026-00905")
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
