<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&height=180&color=0:22d3ee,45:34d399,100:a78bfa&text=Smart%20Attendance%20System&fontColor=ffffff&fontAlignY=35&desc=AI%20Biometric%20Face%20Recognition%20with%20Anti-Spoofing%20Liveness&descAlignY=58" alt="Smart Attendance banner" />

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13%20%7C%203.15-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img alt="Flask" src="https://img.shields.io/badge/Flask-3.1.3-000000?style=for-the-badge&logo=flask&logoColor=white" />
  <img alt="OpenCV" src="https://img.shields.io/badge/OpenCV-LBPH-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-Local_DB-003B57?style=for-the-badge&logo=sqlite&logoColor=white" />
</p>

<h3>Automated classroom & workplace attendance terminal powered by OpenCV LBPH Face Recognizer, Eye-Blink Liveness Anti-Spoofing, and a Modern Glassmorphism Dashboard.</h3>

</div>

---

## 🌟 Highlights & Key Features

- 👤 **Biometric Face Enrollment**: Guided live webcam enrollment capturing multi-angle face samples (grayscale 200x200 normalized).
- 🧠 **On-Device LBPH Model Training**: Trains the OpenCV Local Binary Patterns Histograms (LBPH) classifier dynamically with one click.
- 👁️ **Eye-Blink Anti-Spoofing Liveness**: Detects genuine human blinking using Haar Cascade eye tracking to block photo/screen spoof attacks.
- ⚡ **Auto-Mark Mode**: Instantly marks verified students present with audio chime confirmation when liveness is achieved.
- 📊 **Real-Time Glassmorphism Dashboard**: Auto-refreshing statistics (total enrolled, attendance rate, present count, recent logs).
- 📈 **Reports & CSV Export**: Historical search, single-day attendance filtering, and instant CSV downloads with full student names and timestamps.
- 📱 **Fully Responsive UI**: Modern dark theme built with Tailwind CSS, custom glass panels, and desktop + mobile navigation.

---

## 📐 Architecture & Tech Stack

| Component | Technology | Description |
|---|---|---|
| **Backend Framework** | Flask 3.1.3 | Lightweight, threaded web server |
| **Authentication** | Flask-Login & Werkzeug | Password hashing & session management |
| **Database ORM** | Flask-SQLAlchemy & SQLite | Relational schema with auto-foreign key mapping |
| **Computer Vision** | OpenCV Contrib (`cv2.face`) | Haar Cascades (`frontalface`, `eye_tree`) + LBPH Recognizer |
| **Anti-Spoofing** | Haar Eye Detection | Tracks eye blink transitions to confirm live human presence |
| **Frontend** | Jinja2, Tailwind CSS, Glass UI | Responsive dark mode with Web Audio API chimes |

---

## 🚀 Quick Start Guide

### 1. Clone & Enter Project Directory
```powershell
git clone https://github.com/Tejasrn252/smart_attendance.git
cd smart_attendance
```

### 2. Activate Virtual Environment
```powershell
.\venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment
A default `.env` is configured for local SQLite. You can customize keys:
```env
SECRET_KEY=smart-attendance-presentation-key-2026
DATABASE_URL=sqlite:///attendance.db
```

### 5. Launch the Server
```powershell
python app.py
```
Open **`http://127.0.0.1:5000`** in your web browser.

---

## 🎬 Presentation Demo Flow

1. **Sign In**: Log in using your admin credentials (or click *Register* to create a new admin).
2. **Dashboard**: Highlight real-time metric cards and enrolled student summary.
3. **Student Management**: Add a new student (Name + Roll Number).
4. **Biometric Enrollment**:
   - Click **Enroll** next to the student.
   - Click **Capture Sample** 8–10 times while subtly tilting head.
   - Click **Train Model** (instant LBPH recognizer compilation).
5. **Live Verification**:
   - Open **Live Attendance**.
   - Align face with the camera.
   - Blink once: watch HUD turn from **Waiting** to **Verified ✅**.
   - With **Auto-mark** enabled, hearing the success chime confirms attendance!
6. **Reports**:
   - Filter by date or view historical records.
   - Click **Export CSV** to download a spreadsheet.

---

## 📁 Clean Project Layout

```text
smart_attendance/
├── app.py                  # Core Flask application, auth, APIs, and routes
├── camera_service.py       # OpenCV video stream, LBPH recognizer & blink detector
├── config.py               # Flask environment configuration
├── extensions.py           # Shared SQLAlchemy and LoginManager instances
├── models.py               # Admin, Student, and Attendance relational models
├── requirements.txt        # Frozen dependency specifications
├── .env                    # Runtime environment variables
├── .gitignore              # Git ignore rules for clean repo maintenance
├── static/
│   └── style.css           # Glassmorphism styling, responsive layout, animations
├── templates/
│   ├── base.html           # Unified responsive shell (sidebar, mobile drawer, toasts)
│   ├── auth.html           # Glass login & registration interface
│   ├── dashboard.html      # Analytics overview & live stats polling
│   ├── students.html       # Student roster & registration
│   ├── student_edit.html   # Student profile updater
│   ├── enroll.html         # Face sample capture & model trainer
│   ├── live_attendance.html# Real-time webcam HUD & auto-mark terminal
│   ├── attendance.html     # Comprehensive attendance log table
│   └── reports.html        # Date-range filtering & CSV export
├── data/
│   ├── haarcascades/       # Pretrained frontal face & eye cascade XMLs
│   ├── faces/              # Grayscale enrollment sample repository
│   └── model/              # Serialized LBPH model (yml) & label map (json)
└── instance/
    └── attendance.db       # SQLite local database
```

---

<div align="center">
  <sub>Built for seamless live academic presentations & biometric access demonstrations.</sub>
</div>
