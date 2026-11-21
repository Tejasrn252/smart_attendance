import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACES_DIR = DATA_DIR / "faces"
MODEL_DIR = DATA_DIR / "model"
MODEL_PATH = MODEL_DIR / "lbph_model.yml"
LABELS_PATH = MODEL_DIR / "labels.json"
FRONTAL_FACE_CASCADE = DATA_DIR / "haarcascades" / "haarcascade_frontalface_default.xml"
EYE_CASCADE = DATA_DIR / "haarcascades" / "haarcascade_eye_tree_eyeglasses.xml"
FACE_SIZE = (200, 200)
CONFIDENCE_THRESHOLD = 75.0


@dataclass
class DetectionState:
    student_id: int | None = None
    name: str = "Unknown"
    roll_no: str = ""
    confidence: float | None = None
    live: bool = False
    blink_count: int = 0
    face_found: bool = False
    message: str = "Camera initializing..."
    sample_count: int = 0


class AttendanceCameraService:
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._running = False
        self._capture = None
        self._latest_frame = None
        self._latest_state = DetectionState()
        self._recognizer = None
        self._student_labels = {}
        self._stable_student_id = None
        self._stable_frames = 0
        self._last_eye_visible = None
        self._blink_count = 0
        self._face_cascade = self._load_cascade(
            FRONTAL_FACE_CASCADE,
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml",
        )
        self._eye_cascade = self._load_cascade(
            EYE_CASCADE,
            cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml",
        )
        self._ensure_directories()
        self._load_model()

    def _ensure_directories(self):
        FACES_DIR.mkdir(parents=True, exist_ok=True)
        MODEL_DIR.mkdir(parents=True, exist_ok=True)

    def _load_cascade(self, local_path, fallback_path):
        cascade = cv2.CascadeClassifier(str(local_path)) if local_path.exists() else cv2.CascadeClassifier(fallback_path)
        if cascade.empty() and local_path.exists():
            cascade = cv2.CascadeClassifier(fallback_path)
        if cascade.empty():
            raise RuntimeError(f"Unable to load cascade classifier from {local_path}")
        return cascade

    def _get_capture(self):
        if self._capture is None:
            # Try DirectShow first on Windows
            self._capture = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            if not self._capture.isOpened():
                self._capture.release()
                self._capture = cv2.VideoCapture(0)
            if self._capture.isOpened():
                self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
                self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        return self._capture

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(target=self._capture_loop, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._running = False
            if self._capture is not None:
                self._capture.release()
                self._capture = None

    def _load_model(self):
        self._recognizer = None
        self._student_labels = {}

        if LABELS_PATH.exists():
            try:
                with LABELS_PATH.open("r", encoding="utf-8") as handle:
                    labels_data = json.load(handle)
                    self._student_labels = {int(key): value for key, value in labels_data.items()}
            except Exception:
                self._student_labels = {}

        if hasattr(cv2, "face") and MODEL_PATH.exists():
            try:
                self._recognizer = cv2.face.LBPHFaceRecognizer_create()
                self._recognizer.read(str(MODEL_PATH))
            except Exception:
                self._recognizer = None

    def refresh_model(self):
        self._load_model()

    def sync_student_labels(self, label_map):
        self._student_labels = {int(key): value for key, value in label_map.items()}
        with LABELS_PATH.open("w", encoding="utf-8") as handle:
            json.dump({str(key): value for key, value in self._student_labels.items()}, handle, indent=2)

    def _get_largest_face(self, gray_frame):
        faces = self._face_cascade.detectMultiScale(
            gray_frame,
            scaleFactor=1.18,
            minNeighbors=5,
            minSize=(80, 80),
        )
        if len(faces) == 0:
            return None
        return max(faces, key=lambda box: box[2] * box[3])

    def _preprocess_face(self, gray_frame, face_box):
        x, y, w, h = face_box
        crop = gray_frame[y : y + h, x : x + w]
        resized = cv2.resize(crop, FACE_SIZE)
        return resized

    def _count_samples(self, student_id):
        student_dir = FACES_DIR / str(student_id)
        if not student_dir.exists():
            return 0
        return len([path for path in student_dir.iterdir() if path.suffix.lower() in {".png", ".jpg", ".jpeg"}])

    def _capture_single_frame(self):
        capture = self._get_capture()
        if not capture.isOpened():
            raise RuntimeError("Camera is offline or in use by another app.")
        ok, frame = capture.read()
        if not ok or frame is None:
            raise RuntimeError("Unable to read video frame from camera.")
        return frame

    def capture_enrollment_sample(self, student_id):
        frame = self.snapshot_frame()
        if frame is None:
            frame = self._capture_single_frame()

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        face_box = self._get_largest_face(gray)
        if face_box is None:
            raise ValueError("No face detected in camera view. Please face the camera directly.")

        face_image = self._preprocess_face(gray, face_box)
        student_dir = FACES_DIR / str(student_id)
        student_dir.mkdir(parents=True, exist_ok=True)
        file_name = f"sample_{int(time.time() * 1000)}.png"
        sample_path = student_dir / file_name
        cv2.imwrite(str(sample_path), face_image)
        return sample_path, self._count_samples(student_id)

    def train_model(self):
        if not hasattr(cv2, "face"):
            raise RuntimeError("OpenCV face module is not available.")

        samples = []
        labels = []
        for student_dir in FACES_DIR.iterdir():
            if not student_dir.is_dir():
                continue
            try:
                student_id = int(student_dir.name)
            except ValueError:
                continue
            for image_path in student_dir.iterdir():
                if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                    continue
                image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
                if image is None:
                    continue
                image = cv2.resize(image, FACE_SIZE)
                samples.append(image)
                labels.append(student_id)

        if not samples:
            raise ValueError("Add at least one face sample before training.")

        recognizer = cv2.face.LBPHFaceRecognizer_create()
        recognizer.train(samples, np.array(labels))
        recognizer.write(str(MODEL_PATH))
        self.refresh_model()
        return len(samples)

    def snapshot_frame(self):
        with self._lock:
            if self._latest_frame is None:
                return None
            return self._latest_frame.copy()

    def _predict(self, gray_face):
        if self._recognizer is None:
            return None, None
        try:
            label, distance = self._recognizer.predict(gray_face)
            if distance > CONFIDENCE_THRESHOLD:
                return None, distance
            return int(label), distance
        except Exception:
            return None, None

    def _update_blink_state(self, face_gray):
        eyes = self._eye_cascade.detectMultiScale(face_gray, scaleFactor=1.15, minNeighbors=6)
        eye_visible = len(eyes) > 0

        if self._last_eye_visible is True and not eye_visible:
            self._blink_count += 1

        self._last_eye_visible = eye_visible
        return eye_visible

    def _student_meta(self, student_id):
        return self._student_labels.get(int(student_id), {})

    def _process_frame(self, frame):
        output = frame.copy()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        face_box = self._get_largest_face(gray)
        detection = DetectionState(message="Looking for face...")

        if face_box is None:
            self._stable_student_id = None
            self._stable_frames = 0
            self._last_eye_visible = None
            self._blink_count = 0
            return output, detection

        x, y, w, h = face_box
        face_gray = self._preprocess_face(gray, face_box)
        student_id, confidence = self._predict(face_gray)
        eye_visible = self._update_blink_state(gray[y : y + h, x : x + w])

        name = "Unknown"
        roll_no = ""
        face_found = True
        live = False
        message = "Face detected"

        if student_id is None:
            self._stable_student_id = None
            self._stable_frames = 0
            message = "Unrecognized face"
        else:
            meta = self._student_meta(student_id)
            name = meta.get("name", f"Student {student_id}")
            roll_no = meta.get("roll_no", "")
            if self._stable_student_id == student_id:
                self._stable_frames += 1
            else:
                self._stable_student_id = student_id
                self._stable_frames = 1
                self._blink_count = 0
                self._last_eye_visible = eye_visible

            live = self._blink_count >= 1 and self._stable_frames >= 2
            message = "Live face verified!" if live else "Please blink once for liveness check"

        detection = DetectionState(
            student_id=student_id,
            name=name,
            roll_no=roll_no,
            confidence=round(float(confidence), 1) if confidence is not None else None,
            live=live,
            blink_count=self._blink_count,
            face_found=face_found,
            message=message,
            sample_count=0,
        )

        with self._lock:
            self._latest_state = detection

        # Draw visual bounding box & HUD on camera output
        color = (34, 197, 94) if student_id is not None else (70, 70, 240)
        cv2.rectangle(output, (x, y), (x + w, y + h), color, 2)

        # Header tag
        tag = f"{name}"
        if roll_no:
            tag += f" ({roll_no})"
        cv2.putText(output, tag, (x, max(24, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        # Bottom info tag
        sub_tag = f"Blinks: {self._blink_count} | Live: {'YES' if live else 'WAITING'}"
        cv2.putText(output, sub_tag, (x, y + h + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 2)

        return output, detection

    def _capture_loop(self):
        while True:
            with self._lock:
                if not self._running:
                    break
            try:
                frame = self._capture_single_frame()
                annotated, detection = self._process_frame(frame)
                with self._lock:
                    self._latest_frame = annotated
                    self._latest_state = detection
            except Exception as exc:
                with self._lock:
                    self._latest_state = DetectionState(message=str(exc))
                time.sleep(0.5)
            time.sleep(0.03)

    def _make_placeholder_frame(self, text="Camera warming up..."):
        img = np.zeros((480, 640, 3), dtype=np.uint8)
        img[:] = (15, 23, 42)  # Dark slate background
        cv2.putText(img, text, (80, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (165, 243, 252), 2)
        cv2.putText(img, "Please make sure your webcam is connected", (80, 280), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (148, 163, 184), 1)
        _, buffer = cv2.imencode(".jpg", img)
        return buffer.tobytes()

    def mjpeg_frame_generator(self):
        self.start()
        waited = 0
        while True:
            frame = self.snapshot_frame()
            if frame is None:
                if waited > 15:
                    # Provide placeholder so stream doesn't hang
                    buffer_bytes = self._make_placeholder_frame(self.current_state().message or "Initializing Camera...")
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buffer_bytes + b"\r\n"
                    time.sleep(0.5)
                    continue
                waited += 1
                time.sleep(0.1)
                continue
            waited = 0
            ok, buffer = cv2.imencode(".jpg", frame)
            if not ok:
                continue
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buffer.tobytes() + b"\r\n"

    def current_state(self):
        with self._lock:
            return self._latest_state

    def model_ready(self):
        return self._recognizer is not None


camera_service = AttendanceCameraService()
