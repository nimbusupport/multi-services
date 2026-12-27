import io
import struct
import unittest
import wave
from unittest.mock import Mock, patch

import app as application
from services import nimbus_features, nimbus_forms, nimbus_recording_sync as studio


class StudioExportTests(unittest.TestCase):
    def test_studio_row_includes_business_id_and_project_manager(self):
        card = {"order_number": "ORD-2026-13604", "branch_name": "Branch",
                "project_number": "123", "business_id": " 001234567 ",
                "project_manager": {"name": " שם בדיקה "},
                "features": [nimbus_forms.normalize_card_item({"sku": "HOT-000484"})]}
        row = studio.build_row(card, "HOT-000484")
        self.assertEqual((row[1], row[5]), ("001234567", "שם בדיקה"))
        self.assertEqual(studio.recording_candidates([card])[0][1], row)
        empty = studio.build_row({**card, "project_manager": None, "business_id": None}, "HOT-000484")
        self.assertEqual((empty[1], empty[5]), ("", ""))

    @patch("app.supabase_ticketing_enabled", return_value=True)
    @patch("app.nimbus_order_inbox.enabled", return_value=True)
    @patch("app._supabase_request")
    def test_project_completion(self, db, *_):
        order_id = "00000000-0000-4000-8000-000000000001"
        number = "ORD-2026-50149"
        path = "/nimbus-360-central/customer/" + number + "/project"

        def complete(access="read_write", **data):
            with application.app.test_request_context(path, method="PATCH", json=dict(order_id=order_id, **data)):
                application.session.update(logged_in=True, access_level=access)
                return application.app.make_response(application.app.dispatch_request())

        self.assertEqual(complete("read_only", auto=True).status_code, 403)
        for invalid in ["", "000", "5a", "5.2", None]:
            self.assertEqual(complete(project_number=invalid).status_code, 400)
        db.assert_not_called()
        db.return_value.json.return_value = {"state": "manual"}
        self.assertEqual(complete(auto=True).json["state"], "manual")
        db.assert_called_once_with("POST", "rpc/nimbus_complete_project", json_body={
            "p_id": order_id, "p_order": number, "p_project": None})
        db.return_value.json.return_value = {"state": "saved", "project_number": "49743"}
        card = {"order_id": order_id, "features": [{"recording_export_sku": "HOT-000484"}]}
        with patch.object(application, "get_nimbus_customer_card", return_value=card), \
                patch.object(application, "export_studio_order", return_value={"ok": True, "added": True}) as export:
            result = complete(project_number="49743").json
            self.assertEqual(result["project_number"], "49743")
            self.assertTrue(result["studio"]["added"])
            export.assert_called_once_with(number, "HOT-000484", card)
            export.side_effect = RuntimeError()
            result = complete(auto=True).json
            self.assertTrue(result["ok"])
            self.assertFalse(result["studio"]["ok"])

    def test_restore_missing_studio_row_with_prior_metadata(self):
        book, sheet = Mock(), Mock()
        row = ["name", "", "", "49743", "50149"]
        old = {studio.order_metadata_id("50149"), studio.branch_metadata_id("name")}
        book.fetch_sheet_metadata.return_value = {"developerMetadata": [{"metadataId": x} for x in old]}
        sheet.get.side_effect = [[], [row]]
        self.assertEqual(studio.append_missing(book, sheet, [("name", row)], {}, restore=True), 1)
        batch = book.batch_update.call_args.args[0]["requests"]
        new = {r["createDeveloperMetadata"]["developerMetadata"]["metadataId"] for r in batch[:-1]}
        self.assertEqual(len(new), 2)
        self.assertTrue(new.isdisjoint(old))
        self.assertEqual(studio.append_missing(book, sheet, [("name", row)], {}, restore=True), 0)
        book.batch_update.assert_called_once()

    def test_568_is_exportable_on_new_and_previous_cards_only_with_project(self):
        item = nimbus_forms.normalize_card_item({"sku": "HOT-000568"})
        self.assertEqual(item["recording_export_sku"], "HOT-000568")
        card = {"order_number": "ORD-2026-00120", "branch_name": "Branch",
                "features": [{**item, "recording_export_sku": None}]}
        feature, = nimbus_features.with_status(card, [])["features"]
        self.assertEqual(feature["recording_export_sku"], "HOT-000568")
        for project in (None, "", " ", 0, "000"):
            self.assertEqual(studio.recording_candidates([{**card, "project_number": project}]), [])
        candidates = studio.recording_candidates([{**card, "project_number": "456"}])
        (_, row), = candidates
        self.assertEqual((row[3], row[4], row[7]), ("456", "00120", "ללא מוזיקת רקע"))
        self.assertEqual(studio.missing_candidates(candidates, {"120"}, set()), {})
        self.assertEqual(studio.missing_candidates(candidates, set(), {"branch"}), {})


class CustomerRecordingTests(unittest.TestCase):
    def setUp(self):
        self.path = "/nimbus-360-central/customer/ORD-2026-09905/recordings"
        self.files = Mock()
        drive = patch.object(application, "get_drive_service")
        drive.start().return_value.files.return_value = self.files
        self.addCleanup(drive.stop)
        self.key = "HOT-000568:1"
        card = patch.object(application, "get_nimbus_customer_card", return_value={
            "order_id": "example-order",
            "features": [{"sku": "HOT-000568", "feature_key": self.key},
                         {"sku": "HOT-000484", "feature_key": "HOT-000484:1"},
                         {"sku": "HOT-000513", "feature_key": "HOT-000513:1"}],
        })
        self.card = card.start()
        self.addCleanup(card.stop)
        self.item = {"id": "sample_1", "name": "הקלטת פתיח - 09905.wav", "size": "10",
                     "mimeType": "audio/wav", "parents": [application.DRIVE_DONE_FOLDER_ID]}

    def get(self, suffix="", headers=None, logged_in=True):
        app = application.app
        with app.test_request_context(self.path + suffix, headers=headers):
            application.session["logged_in"] = logged_in
            return app.make_response(app.dispatch_request())

    def open_player(self, items, key=None, read_only=False):
        self.files.list.return_value.execute.return_value = {"files": items}
        app = application.app
        with app.test_request_context(self.path, method="POST", json={"feature_key": key or self.key}):
            application.session.update(logged_in=True, access_level="read_only" if read_only else "read_write")
            return app.make_response(app.dispatch_request())

    @patch("app._supabase_request")
    def test_done_folder_updates_only_clicked_feature_once(self, db):
        waiting = {**self.item, "id": "waiting", "parents": [application.DRIVE_FOLDER_ID]}
        result = self.open_player([waiting, self.item, {**self.item, "id": "second"}]).get_json()
        self.assertTrue(result["completed"])
        self.assertEqual(len(result["recordings"]), 3)
        db.assert_called_once_with("POST", "nimbus_360_feature_status",
                                   json_body=[{"order_id": "example-order", "feature_key": self.key}],
                                   prefer="resolution=ignore-duplicates")
        self.card.return_value["features"][0]["completed"] = True
        self.assertTrue(self.open_player([self.item]).get_json()["completed"])
        self.assertTrue(self.open_player([waiting]).get_json()["completed"])
        db.assert_called_once()

    @patch("app._supabase_request")
    def test_waiting_and_unrelated_files_never_change_status(self, db):
        waiting = {**self.item, "parents": [application.DRIVE_FOLDER_ID]}
        unrelated = {**self.item, "id": "other", "name": "09906.wav"}
        self.assertFalse(self.open_player([waiting, unrelated]).get_json()["completed"])
        self.assertFalse(self.open_player([]).get_json()["completed"])
        self.assertEqual(self.open_player([self.item], key="HOT-000513:1").status_code, 409)
        self.assertFalse(self.open_player([self.item], read_only=True).get_json()["completed"])
        db.assert_not_called()

    @patch("app._supabase_request", side_effect=RuntimeError("unavailable"))
    def test_failed_status_write_does_not_block_player(self, db):
        result = self.open_player([self.item]).get_json()
        self.assertFalse(result["completed"])
        self.assertTrue(result["warning"])
        self.assertEqual(len(result["recordings"]), 1)

    def test_both_folders_pagination_and_distinct_files(self):
        waiting = {**self.item, "name": "09905 - הקלטה.wav", "id": "waiting",
                   "parents": [application.DRIVE_FOLDER_ID]}
        other = {**self.item, "name": "מספר 123409905.wav", "id": "other"}
        done = {**self.item, "name": "עוד הקלטה - 09905.wav", "id": "sample_2"}
        self.files.list.return_value.execute.side_effect = [
            {"files": [waiting, other, self.item], "nextPageToken": "next"},
            {"files": [done, self.item]},
        ]
        result = self.get().get_json()["recordings"]
        self.assertEqual([item["url"].split("/")[-1] for item in result], ["waiting", "sample_1", "sample_2"])
        params = self.files.list.call_args.kwargs
        self.assertIn(application.DRIVE_FOLDER_ID, params["q"])
        self.assertIn(application.DRIVE_DONE_FOLDER_ID, params["q"])
        self.assertEqual(params["pageToken"], "next")
        self.files.get_media.assert_not_called()

    def test_post_player_links_to_audio_file_not_json_list(self):
        item, = self.open_player([self.item], read_only=True).get_json()["recordings"]
        self.assertEqual(item["url"], self.path + "/sample_1")
        self.files.get.return_value.execute.return_value = self.item
        media = self.files.get_media.return_value
        media.headers = {}
        media.execute.return_value = b"0123456789"
        suffix = item["url"][len(self.path):]
        for query in ("?preview=1", "?download=1"):
            response = self.get(suffix + query)
            self.assertEqual(response.mimetype, "audio/wav")
            self.assertEqual(response.data, b"0123456789")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertTrue(response.headers["Content-Disposition"].endswith(".wav"))

    def test_only_authorized_order_and_audio_files(self):
        self.assertEqual(self.get(logged_in=False).status_code, 401)
        self.card.assert_not_called()
        for changed in ({"parents": ["another-folder"]}, {"name": "09906 - other.wav"},
                        {"name": "ORD-2025-09905.wav"}, {"trashed": True}, {"mimeType": "text/plain"}):
            self.files.get.return_value.execute.return_value = {**self.item, **changed}
            self.assertEqual(self.get("/sample_1").status_code, 404)
        self.card.return_value = {"features": [{"sku": "HOT-000513"}]}
        self.assertEqual(self.get().status_code, 404)
        self.files.get_media.assert_not_called()

    def test_seek_and_download(self):
        self.files.get.return_value.execute.return_value = self.item
        media = self.files.get_media.return_value
        media.headers = {}
        media.execute.return_value = b"345"
        result = self.get("/sample_1", headers={"Range": "bytes=3-5"})
        self.assertEqual(result.status_code, 206)
        self.assertEqual(result.headers["Content-Range"], "bytes 3-5/10")
        self.assertEqual(result.data, b"345")
        self.assertEqual(media.headers["Range"], "bytes=3-5")
        self.assertEqual(self.get("/sample_1", headers={"Range": "bytes=20-"}).status_code, 416)
        media.execute.return_value = b"0123456789"
        result = self.get("/sample_1?download=1")
        self.assertEqual(result.status_code, 200)
        self.assertIn("attachment", result.headers["Content-Disposition"])
        self.assertEqual(result.data, b"0123456789")

    def test_short_mulaw_preview_decodes_without_modifying_download(self):
        fmt = struct.pack("<HHIIHHH", 7, 2, 44100, 88200, 2, 8, 0)
        body = (b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt +
                b"fact\x04\0\0\0\x02\0\0\0data\x04\0\0\0\xff\x7f\x00\x80")
        original = b"RIFF" + struct.pack("<I", len(body)) + body
        item = {**self.item, "size": str(len(original))}
        self.files.list.return_value.execute.return_value = {"files": [item]}
        self.assertTrue(self.get().get_json()["recordings"][0]["preview"])
        self.files.get.return_value.execute.return_value = item
        media = self.files.get_media.return_value
        media.headers = {}
        media.execute.return_value = original
        response = self.get("/sample_1?preview=1")
        self.assertNotIn("Range", media.headers)
        self.assertEqual(response.mimetype, "audio/wav")
        with wave.open(io.BytesIO(response.data)) as wav:
            self.assertEqual(wav.getparams()[:4], (2, 2, 44100, 2))
            self.assertEqual(struct.unpack("<4h", wav.readframes(2)), (0, 0, -32124, 32124))
        self.assertEqual(self.get("/sample_1?download=1&preview=1").data, original)
