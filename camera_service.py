"""Single-terminal recognition, with either a local or browser camera."""
import json
import logging
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ATTENDANCE_DATA_DIR", BASE_DIR / "data")).resolve()
FACES_DIR = DATA_DIR / "faces"
MODEL_DIR = DATA_DIR / "model"
MODEL_PATH = MODEL_DIR / "lbph_model.yml"
LABELS_PATH = MODEL_DIR / "labels.json"
CASCADE_DIR = BASE_DIR / "data" / "haarcascades"
FACE_SIZE = (200, 200)
# LBPH distances are lower for closer matches. Reject ambiguous identities.
CONFIDENCE_THRESHOLD = 55.0
MIN_DISTANCE_GAP = 10.0
FRAME_TTL = 1.5
IDLE_TIMEOUT = 3.0
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DetectionState:
    student_id: int | None = None
    name: str = ""
    roll_no: str = ""
    confidence: float | None = None
    live: bool = False
    blink_count: int = 0
    face_found: bool = False
    message: str = "Starting camera…"


def load_cascade(filename):
    for folder in (CASCADE_DIR, Path(cv2.data.haarcascades)):
        path = folder / filename
        if path.exists():
            cascade = cv2.CascadeClassifier(str(path))
            if not cascade.empty():
                return cascade
    raise RuntimeError(f"Could not load {filename}")


class AttendanceCameraService:
    def __init__(self):
        self._lock = threading.RLock()
        self._thread = None
        self._expiry_worker = None
        self._last_request = float("-inf")
        self._capture = None
        self._student_labels = {}
        self._recognizer = None
        self._trained = Counter()
        self._clear_frame()
        self._face_cascade = load_cascade("haarcascade_frontalface_default.xml")
        self._eye_cascade = load_cascade("haarcascade_eye_tree_eyeglasses.xml")
        FACES_DIR.mkdir(parents=True, exist_ok=True)
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        if MODEL_PATH.exists():
            try:
                model = cv2.face.LBPHFaceRecognizer_create()
                model.read(str(MODEL_PATH))
                self._set_model(model)
            except (AttributeError, cv2.error):
                log.exception("Could not read recognition model. Retrain from enrollment.")

    def _reset_match(self):
        self._stable_student_id = None
        self._stable_frames = 0
        self._last_eye_visible = None
        self._closed_at = None
        self._blink_count = 0

    def _clear_frame(self, message="Starting camera…"):
        self._reset_match()
        self._source = None
        self._sample = None
        self._jpeg = None
        self._frame_time = float("-inf")
        self._latest_state = DetectionState(message=message)

    def _set_model(self, model):
        counts = Counter(map(int, model.getLabels().flatten())) if model is not None else Counter()
        with self._lock:
            self._recognizer = model
            self._trained = counts
            self._clear_frame()

    def invalidate_model(self):
        MODEL_PATH.unlink(missing_ok=True)
        self._set_model(None)

    def sync_student_labels(self, label_map):
        with self._lock:
            self._student_labels = dict(label_map)
            self._clear_frame()
        temporary = LABELS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(label_map, ensure_ascii=False), encoding="utf-8")
        temporary.replace(LABELS_PATH)

    def model_ready(self, student_id=None, sample_count=None):
        with self._lock:
            if student_id is None:
                return bool(self._trained)
            return bool(sample_count and self._trained[student_id] == sample_count)

    def _samples(self, student_id):
        folder = FACES_DIR / str(student_id)
        return (p for p in folder.glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg"})

    def count_samples(self, student_id):
        return sum(1 for _ in self._samples(student_id))

    def capture_enrollment_sample(self, student_id):
        with self._lock:
            if not self._fresh() or self._sample is None:
                raise ValueError("Wait for a clear camera view with exactly one face.")
            sample = self._sample
            self._sample = None
        folder = FACES_DIR / str(student_id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"sample_{time.time_ns()}.png"
        if not cv2.imwrite(str(path), sample):
            raise OSError("Could not write face sample")
        return self.count_samples(student_id)

    def train_model(self, required_student=None):
        samples, labels = [], []
        for student_id in self._student_labels:
            for path in self._samples(student_id):
                image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
                if image is not None:
                    samples.append(cv2.resize(image, FACE_SIZE))
                    labels.append(student_id)
        if not samples or (required_student is not None and required_student not in labels):
            raise ValueError("Capture a clear sample for this student before training.")
        model = cv2.face.LBPHFaceRecognizer_create()
        model.train(samples, np.array(labels, dtype=np.int32))
        temporary = MODEL_PATH.with_suffix(".tmp.yml")
        try:
            model.write(str(temporary))
            temporary.replace(MODEL_PATH)
        finally:
            temporary.unlink(missing_ok=True)
        self._set_model(model)
        return len(samples)

    def _predict(self, face):
        if self._recognizer is None:
            return None, None
        collector = cv2.face.StandardCollector_create()
        self._recognizer.predict_collect(face, collector)
        ranked = collector.getResults(True)
        if not ranked:
            return None, None
        label, distance = ranked[0]
        if label not in self._student_labels or not (0 <= distance <= CONFIDENCE_THRESHOLD):
            return None, None
        for other, score in ranked[1:]:
            if other != label:
                if score - distance < MIN_DISTANCE_GAP:
                    return None, None
                break
        return int(label), round(float(distance), 1)

    def browser_frame(self, source, frame):
        """Never carry a previous tab's blink or sample into another session."""
        with self._lock:
            if self._source != source or not self._fresh():
                self._clear_frame()
            now = time.monotonic()
            self._frame_time = float("-inf")
            state = self._process_frame(frame, now)
            self._source = source
            self._latest_state = state
            self._frame_time = now
            if self._expiry_worker is None:
                self._expiry_worker = threading.Thread(target=self._expire_browser_frame, daemon=True)
                self._expiry_worker.start()
            return state

    def _expire_browser_frame(self):
        # Also clean up after a tab crash or network disconnect with no stop request.
        while True:
            with self._lock:
                if self._source is None or not self._fresh():
                    if self._source is not None:
                        self._clear_frame()
                    self._expiry_worker = None
                    return
                delay = max(.05, FRAME_TTL - (time.monotonic() - self._frame_time))
            time.sleep(delay)

    def end_browser_stream(self, source):
        with self._lock:
            if source == self._source:
                self._clear_frame()

    def _track_blink(self, student_id, visible, now):
        if self._stable_student_id != student_id:
            self._reset_match()
            self._stable_student_id = student_id
        self._stable_frames += 1
        if self._last_eye_visible and not visible:
            self._closed_at = now
        if visible and self._closed_at is not None:
            if now - self._closed_at <= 1:
                self._blink_count += 1
            self._closed_at = None
        self._last_eye_visible = visible
        return self._blink_count >= 1 and self._stable_frames >= 3

    def _process_frame(self, frame, now):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self._face_cascade.detectMultiScale(gray, scaleFactor=1.18, minNeighbors=5, minSize=(80, 80))
        self._sample = None
        if len(faces) != 1:
            self._reset_match()
            message = "Only one person should be in view." if len(faces) else "Center your face in the frame."
            return DetectionState(message=message)

        x, y, w, h = map(int, faces[0])
        crop = gray[y:y+h, x:x+w]
        # Save a clean crop before drawing any preview overlays.
        self._sample = cv2.resize(crop, FACE_SIZE)
        student_id, distance = self._predict(self._sample)
        cv2.rectangle(frame, (x, y), (x+w, y+h), (181, 224, 42), 2)
        if student_id is None:
            self._reset_match()
            message = "Face not recognized." if self.model_ready() else "Enroll a student and train the model first."
            return DetectionState(face_found=True, message=message)

        eyes = self._eye_cascade.detectMultiScale(crop[:int(h * .65)], scaleFactor=1.15, minNeighbors=6)
        live = self._track_blink(student_id, len(eyes) > 0, now)
        meta = self._student_labels[student_id]
        return DetectionState(
            student_id=student_id, name=meta["name"], roll_no=meta["roll_no"],
            confidence=distance, live=live, blink_count=self._blink_count, face_found=True,
            message="Blink detected. Check the student's name." if live else "Look at the camera and blink once.",
        )

    def _read_frame(self):
        if self._capture is None:
            if os.name == "nt":
                self._capture = cv2.VideoCapture(0, cv2.CAP_DSHOW)
                if not self._capture.isOpened():
                    self._release()
            if self._capture is None:
                self._capture = cv2.VideoCapture(0)
            if self._capture.isOpened():
                self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
                self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        ok, frame = self._capture.read()
        if not ok or frame is None:
            raise OSError("Camera unavailable")
        return frame

    def _release(self):
        if self._capture is not None:
            self._capture.release()
            self._capture = None

    def _capture_loop(self):
        while True:
            with self._lock:
                if time.monotonic() - self._last_request > IDLE_TIMEOUT:
                    self._clear_frame()
                    self._release()
                    self._thread = None
                    return
            try:
                frame = self._read_frame()
                now = time.monotonic()
                with self._lock:
                    if not self._fresh():
                        self._reset_match()
                    state = self._process_frame(frame, now)
                    ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
                    if not ok:
                        raise OSError("Frame encoding failed")
                    self._latest_state = state
                    self._frame_time = now
                    self._jpeg = jpeg.tobytes()
                time.sleep(.04)
            except Exception as error:
                if not isinstance(error, OSError):
                    log.exception("Frame processing failed")
                with self._lock:
                    self._clear_frame("Camera unavailable. Check the connection and close other camera apps.")
                self._release()
                time.sleep(1)

    def _fresh(self):
        return time.monotonic() - self._frame_time < FRAME_TTL

    def preview(self):
        # Short requests recheck authorization and leave server threads free between frames.
        with self._lock:
            self._last_request = time.monotonic()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._capture_loop, daemon=True)
                self._thread.start()
            return self._jpeg if self._fresh() else None

    def current_state(self, source=None):
        with self._lock:
            if self._source != source:
                return DetectionState(message="Waiting for this camera.")
            if (self._jpeg is not None or source is not None) and not self._fresh():
                return DetectionState(message="Camera feed interrupted. Waiting for a fresh frame.")
            return self._latest_state


camera_service = AttendanceCameraService()
