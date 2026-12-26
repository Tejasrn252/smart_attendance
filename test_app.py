"""Run with python -m unittest -v in a fresh interpreter. No physical camera needed."""
import csv
import io
import os
import shutil
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

sandbox = tempfile.TemporaryDirectory()
root = Path(sandbox.name).resolve()
with patch.dict(os.environ, {
    "APP_ENV": "test", "DATABASE_URL": "sqlite:///" + (root / "test.db").as_posix(),
    "ATTENDANCE_DATA_DIR": str(root), "SECRET_KEY": "test-only-" * 5,
    "CAMERA_MODE": "local", "SETUP_CODE": "",
}):
    import app as web
    import camera_service as camera
    from app import Admin, Attendance, Student, app, db

if camera.DATA_DIR != root or app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:///" + (root / "test.db").as_posix():
    raise RuntimeError("Tests require isolated storage. Start a fresh interpreter.")

app.config["TESTING"] = True
password = "temporary-testing-password"
credentials = {"username": "tester", "password": password}


def tearDownModule():
    with app.app_context():
        db.session.remove()
        db.engine.dispose()
    sandbox.cleanup()


class AttendanceTests(unittest.TestCase):
    def setUp(self):
        with app.app_context():
            db.drop_all()
        web.failures.clear()
        camera.camera_service.invalidate_model()
        for folder in camera.FACES_DIR.iterdir():
            shutil.rmtree(folder)
        web.initialize_database()
        self.client = app.test_client()
        self.client.get("/register")

    def post(self, path, client=None, **fields):
        client = client or self.client
        with client.session_transaction() as session:
            fields["_csrf"] = session["_csrf"]
        return client.post(path, data=fields)

    def sign_in(self):
        self.post("/register", **credentials, confirm_password=password)
        response = self.post("/login", **credentials)
        self.assertEqual(response.location, "/dashboard")
        self.client.get("/dashboard")

    def student(self, name="A Student", roll="CS001"):
        return self.post("/students", name=name, roll_no=roll)

    def test_first_admin_only_and_csrf(self):
        self.assertEqual(self.client.post("/register", data=credentials).status_code, 303)
        self.post("/register", **credentials, confirm_password="wrong")
        with app.app_context():
            self.assertEqual(Admin.query.count(), 0)
        self.sign_in()
        self.assertEqual(self.client.get("/register").status_code, 302)
        self.post("/register", username="another", password=password, confirm_password=password)
        self.assertEqual(self.client.post("/api/mark-present/1").status_code, 403)
        self.assertEqual(self.client.get("/logout").status_code, 405)
        self.post("/logout")
        self.assertEqual(self.client.get("/api/live-status").status_code, 401)
        with app.app_context():
            self.assertEqual(Admin.query.count(), 1)

    def test_production_requires_cli_and_secret(self):
        from config import session_key
        with patch.dict(os.environ, SECRET_KEY="change-me"), self.assertRaises(RuntimeError):
            session_key(True)
        with patch.dict(app.config, PRODUCTION=True):
            self.assertEqual(self.client.get("/register").status_code, 302)
            runner = app.test_cli_runner()
            response = runner.invoke(args=["create-admin", "operator"], input=password+"\n"+password+"\n")
            self.assertEqual(response.exit_code, 0, response.output)
            self.assertEqual(self.client.get("/login").status_code, 200)

    def test_throttle(self):
        self.post("/register", **credentials, confirm_password=password)
        with patch.object(web, "check_password_hash", return_value=False):
            for _ in range(8):
                self.assertEqual(self.post("/login", **credentials).status_code, 200)
            self.assertEqual(self.post("/login", **credentials).status_code, 429)

    def test_roster_validation_search_and_delete(self):
        self.sign_in()
        self.student("D'Souza <test>")
        self.student(roll="cs001")
        self.student(" ", "CS002")
        self.student("x" * 121, "CS003")
        with app.app_context():
            self.assertEqual(Student.query.count(), 1)
        self.assertIn(b"&lt;test&gt;", self.client.get("/students?q=souza").data)
        self.assertNotIn(b"&lt;test&gt;", self.client.get("/students?q=%25").data)
        self.post("/students/1/edit", name="Updated", roll_no="AB-123")
        self.post("/api/mark-present/1")
        self.assertNotIn(b"Updated", self.client.get("/students?status=pending").data)
        self.post("/students/1/delete")
        with app.app_context():
            self.assertEqual(Student.query.count(), 0)
            self.assertEqual(Attendance.query.count(), 0)

    def test_concurrent_marks_and_unique_index(self):
        self.sign_in()
        self.student()
        cookie = self.client.get_cookie("session").value

        def mark(_):
            client = app.test_client()
            client.set_cookie("session", cookie)
            return self.post("/api/mark-present/1", client=client).json["already_marked"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sorted(pool.map(mark, range(4))), [False, True, True, True])
        stats = self.client.get("/api/dashboard-stats").json
        self.assertEqual((stats["present_today"], stats["remaining"], stats["attendance_rate"]), (1, 0, 100))
        with app.app_context():
            db.session.add(Attendance(student_id=1, admin_id=1, attendance_date=date.today()))
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()
            self.assertEqual(Attendance.query.one().method, "manual")

    def test_reports_and_csv(self):
        self.sign_in()
        self.student("=formula", "+002")
        self.student("Other", "CS003")
        self.post("/api/mark-present/1")
        self.post("/api/mark-present/2")
        suffix = "?q=002&date=" + date.today().isoformat()
        page = self.client.get("/reports" + suffix)
        self.assertIn(b"=formula", page.data)
        self.assertNotIn(b"Other", page.data)
        export = self.client.get("/reports/export" + suffix)
        rows = list(csv.reader(io.StringIO(export.data.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][:3], ["'=formula", "'+002", "tester"])
        self.assertEqual(rows[1][-1], "manual")
        self.assertIn("no-store", export.headers["Cache-Control"])
        self.assertEqual(self.client.get("/reports/export?date=bad").status_code, 400)
        self.assertEqual(self.client.get("/reports?date=2024-02-30").status_code, 400)

    def test_export_releases_connection_on_completion_and_disconnect(self):
        self.sign_in()
        self.student()
        self.post("/api/mark-present/1")
        with app.app_context():
            pool = db.engine.pool
        for _ in range(3):
            self.assertIn(b"CS001", self.client.get("/reports/export").data)
            self.assertEqual(pool.checkedout(), 0)
            download = self.client.get("/reports/export", buffered=False)
            chunks = iter(download.response)
            next(chunks)
            self.assertIn(b"CS001", next(chunks))
            download.close()
            self.assertEqual(pool.checkedout(), 0)

    def test_pagination_and_export_all_results(self):
        self.sign_in()
        with app.app_context():
            for i in range(25):
                student = Student(name="Student", roll_no=f"R{i:02d}")
                db.session.add(Attendance(student=student, admin_id=1, attendance_date=date.today()))
            db.session.commit()
        self.assertIn(b"Page 2 of 2", self.client.get("/attendance?page=2").data)
        self.assertIn(b"Page 1 of 2", self.client.get("/students").data)
        self.assertEqual(len(self.client.get("/reports/export").data.splitlines()), 26)

    def legacy_table(self, duplicate):
        with app.app_context(), db.engine.begin() as conn:
            conn.execute(text("DROP TABLE attendance"))
            conn.execute(text("CREATE TABLE attendance (id INTEGER PRIMARY KEY, student_id INTEGER, "
                              "admin_id INTEGER, attendance_date DATE, created_at DATETIME)"))
            for _ in range(2 if duplicate else 1):
                conn.execute(text("INSERT INTO attendance(student_id,admin_id,attendance_date) "
                                  "VALUES(1,1,'2023-01-01')"))

    def test_legacy_migration_is_repeatable(self):
        self.legacy_table(False)
        web.initialize_database()
        web.initialize_database()
        with app.app_context():
            self.assertEqual(Attendance.query.one().method, "legacy")
            self.assertTrue(any(index["unique"] for index in inspect(db.engine).get_indexes("attendance")))

    def test_legacy_duplicates_are_preserved(self):
        self.legacy_table(True)
        with self.assertRaisesRegex(RuntimeError, "Duplicate"):
            web.initialize_database()
        with app.app_context():
            self.assertEqual(db.session.scalar(text("SELECT COUNT(*) FROM attendance")), 2)

    def test_camera_requires_fresh_matching_identity(self):
        self.sign_in()
        self.student()
        service = camera.camera_service
        service._latest_state = camera.DetectionState(student_id=1, roll_no="CS001", live=True, face_found=True)
        service._jpeg = b"test"
        service._frame_time = time.monotonic() - 3
        self.assertEqual(self.post("/api/live-mark", student_id=1, roll_no="CS001").status_code, 409)
        service._frame_time = time.monotonic()
        self.assertEqual(self.post("/api/live-mark", student_id=2).status_code, 409)
        self.assertEqual(self.post("/api/live-mark", student_id=1).status_code, 409)
        self.assertEqual(self.post("/api/live-mark", student_id=1, roll_no="CS002").status_code, 409)
        self.assertFalse(self.post("/api/live-mark", student_id=1, roll_no="CS001").json["already_marked"])
        self.assertTrue(self.client.get("/api/live-status").json["marked_today"])
        with app.app_context():
            self.assertEqual(Attendance.query.one().method, "camera")

    def test_cloud_setup_and_health(self):
        with patch.dict(app.config, PRODUCTION=True, SETUP_CODE="a"*48, SESSION_COOKIE_SECURE=True):
            self.assertEqual(self.client.get("/healthz").json, {"status": "ok"})
            page = self.client.get("/register", base_url="https://localhost")
            self.assertIn(b"Private setup code", page.data)
            self.assertIn("Strict-Transport-Security", page.headers)
            self.assertEqual(self.post("/register", **credentials, confirm_password=password).status_code, 403)
            self.post("/register", **credentials, confirm_password=password, setup_code="a"*48)
            self.assertEqual(self.client.get("/register").status_code, 302)
            with app.app_context():
                self.assertEqual(Admin.query.count(), 1)

    def test_rejects_weak_or_ambiguous_predictions(self):
        service = camera.camera_service
        with patch.object(service, "_student_labels", {1:{}, 2:{}}), \
                patch.object(service, "_recognizer", Mock()), \
                patch.object(camera.cv2.face, "StandardCollector_create") as collect:
            ranked = collect.return_value.getResults
            ranked.return_value = [(1, 69.0)]
            self.assertIsNone(service._predict(None)[0])
            ranked.return_value = [(1, 36.0), (1, 37.0), (2, 42.0)]
            self.assertIsNone(service._predict(None)[0])
            ranked.return_value = [(1, 36.0), (1, 37.0), (2, 61.0)]
            self.assertEqual(service._predict(None)[0], 1)

    @patch.dict(app.config, BROWSER_CAMERA=True)
    def test_browser_camera_isolation_and_capture(self):
        self.sign_in()
        self.student()
        with self.client.session_transaction() as session:
            headers = {"X-CSRF-Token":session["_csrf"], "X-Camera-Tab":"1"*36}
        other = dict(headers, **{"X-Camera-Tab":"2"*36})
        for page, endpoint in [("/attendance/live", "/camera/browser/frame"),
                               ("/students/1/enroll", "/camera/browser/1/frame")]:
            html = self.client.get(page).data
            self.assertIn(endpoint.encode(), html)
            self.assertIn(b'<select id="camera-source"', html)
            self.assertIn(b'Show cameras', html)
        self.assertEqual(self.client.get("/camera/live/feed").status_code, 404)
        frame = np.zeros((240, 320, 3), np.uint8)
        payload = camera.cv2.imencode(".jpg", frame)[1].tobytes()

        def send(path, data=payload):
            return self.client.post(path, data=data, content_type="image/jpeg", headers=headers)

        endpoint = "/camera/browser/1/frame"
        self.assertEqual(send(endpoint, b"invalid").status_code, 400)
        self.assertEqual(send(endpoint, b"x"*270000).status_code, 413)
        cascade = Mock()
        cascade.detectMultiScale.return_value = [(20, 20, 120, 120)]
        service = camera.camera_service
        with patch.object(service, "_face_cascade", cascade):
            self.assertTrue(send(endpoint).json["face_found"])
            capture = "/camera/enroll/1/capture"
            self.assertEqual(self.client.post(capture, headers=other).status_code, 400)
            self.assertEqual(self.client.post(capture, headers=headers).json["sample_count"], 1)
            self.assertEqual(self.client.post("/camera/enroll/1/train", headers=headers).status_code, 200)
            eyes = Mock()
            eyes.detectMultiScale.side_effect = [[1], [], [1]]
            with patch.object(service, "_eye_cascade", eyes):
                for _ in range(3):
                    response = send("/camera/browser/frame")
            self.assertTrue(response.json["live"])
            self.assertFalse(self.client.get("/api/live-status", headers=other).json["live"])
            data = {"student_id":1, "roll_no":"CS001"}
            self.assertEqual(self.client.post("/api/live-mark", headers=other, data=data).status_code, 409)
            self.assertTrue(self.client.post("/api/live-mark", headers=headers, data=data).json["ok"])
            self.client.post("/camera/browser/stop", headers=headers)
            self.assertFalse(self.client.get("/api/live-status", headers=headers).json["live"])

    def test_blink_requires_reopening_and_same_identity(self):
        track = camera.camera_service._track_blink
        self.assertFalse(track(1, True, 1))
        self.assertFalse(track(1, False, 1.1))
        self.assertFalse(track(2, True, 1.2))
        self.assertFalse(track(2, False, 1.3))
        self.assertFalse(track(2, True, 3))
        self.assertFalse(track(2, False, 3.1))
        self.assertTrue(track(2, True, 3.2))

    def test_synthetic_enrollment_training_and_removal(self):
        self.sign_in()
        self.student()
        self.student("Second", "CS002")
        service = camera.camera_service
        path = "/camera/enroll/1/"
        self.assertEqual(self.post(path + "capture").status_code, 400)
        frame = np.full((240, 240, 3), 128, dtype=np.uint8)
        box = (20, 20, 150, 150)
        cascade = Mock()
        with patch.object(service, "_face_cascade", cascade):
            cascade.detectMultiScale.return_value = [box, box]
            service._process_frame(frame, time.monotonic())
            self.assertIsNone(service._sample)
            cascade.detectMultiScale.return_value = [box]
            service._process_frame(frame, time.monotonic())
            self.assertTrue(np.all(service._sample == 128))
            service._frame_time = time.monotonic()
            self.assertEqual(self.post(path + "capture").json["sample_count"], 1)
            self.assertEqual(self.post(path + "train").json["samples"], 1)
        self.assertTrue(service.model_ready(1, 1))
        self.assertFalse(service.model_ready(2, 0))
        self.assertEqual(self.post("/camera/enroll/2/train").status_code, 400)
        self.assertEqual(service._predict(np.full((200, 200), 128, dtype=np.uint8))[0], 1)
        self.post("/students/1/delete")
        self.assertFalse(camera.MODEL_PATH.exists())
        self.assertFalse(service.model_ready())
        self.assertEqual(service.count_samples(1), 0)

    def test_remove_face_keeps_history_and_other_enrollments(self):
        self.sign_in()
        self.student()
        self.student("Second", "CS002")
        self.post("/api/mark-present/1")
        service = camera.camera_service
        for student_id in [1, 2]:
            service._sample = np.full((200, 200), student_id, dtype=np.uint8)
            service._frame_time = time.monotonic()
            service.capture_enrollment_sample(student_id)
        service.train_model()
        self.post("/students/1/remove-enrollment")
        self.assertFalse(service.model_ready(1, 1))
        self.assertTrue(service.model_ready(2, 1))
        self.assertEqual(service.count_samples(1), 0)
        with app.app_context():
            self.assertEqual(Student.query.count(), 2)
            self.assertEqual(Attendance.query.one().student_id, 1)

    def test_preview_stops_after_idle(self):
        service = camera.camera_service
        fake_camera = Mock()
        fake_camera.read.return_value = (True, np.zeros((100, 100, 3), dtype=np.uint8))
        with patch.object(camera.cv2, "VideoCapture", return_value=fake_camera), patch.object(camera, "IDLE_TIMEOUT", .3):
            service.preview()
            worker = service._thread
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            fake_camera.release.assert_called_once()
            self.assertIsNone(service._jpeg)
            self.assertFalse(service.current_state().live)


if __name__ == "__main__":
    unittest.main()
