<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&height=180&color=0:22d3ee,45:34d399,100:a78bfa&text=Smart%20Attendance&fontColor=ffffff&fontAlignY=35&desc=Face%20recognition%20attendance%20with%20blink%20liveness&descAlignY=58" alt="Smart Attendance banner" />

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img alt="Flask" src="https://img.shields.io/badge/Flask-3.1.2-000000?style=for-the-badge&logo=flask&logoColor=white" />
  <img alt="OpenCV" src="https://img.shields.io/badge/OpenCV-LBPH-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-Local_DB-003B57?style=for-the-badge&logo=sqlite&logoColor=white" />
</p>

<h3>Modern Flask dashboard for student attendance, webcam enrollment, face recognition, blink-based anti-spoofing, reports, and CSV export.</h3>

</div>

---

## Project Preview

Smart Attendance is a colorful web app that turns a laptop webcam into an attendance terminal. Admins can register students, capture face samples, train an OpenCV LBPH model, verify live faces with blink liveness, mark attendance, and export filtered reports.

<table>
  <tr>
    <td><strong>Secure access</strong></td>
    <td>Admin register, login, logout, and protected dashboard routes.</td>
  </tr>
  <tr>
    <td><strong>Student workflow</strong></td>
    <td>Add, edit, delete, enroll, and monitor training status for students.</td>
  </tr>
  <tr>
    <td><strong>Face recognition</strong></td>
    <td>OpenCV Haar cascades plus LBPH recognizer for webcam-based identification.</td>
  </tr>
  <tr>
    <td><strong>Liveness check</strong></td>
    <td>Blink detection helps prevent simple photo-based spoofing during live attendance.</td>
  </tr>
  <tr>
    <td><strong>Reports</strong></td>
    <td>Date filtering, attendance history, dashboard stats, and CSV export.</td>
  </tr>
</table>

## Tech Stack

| Layer | Tools |
| --- | --- |
| Backend | Flask, Flask-Login, Flask-SQLAlchemy |
| Computer vision | OpenCV contrib, Haar cascades, LBPH recognizer |
| Database | SQLite by default, configurable through `DATABASE_URL` |
| Frontend | Jinja templates, responsive CSS, glass-style dashboard UI |
| Utilities | python-dotenv, NumPy, Pillow, SciPy |

## Quick Start

```powershell
git clone https://github.com/Tejasrn252/smart_attendance.git
cd smart_attendance

python -m venv venv
.\venv\Scripts\Activate.ps1

pip install -r requirements.txt
copy .env.example .env

python app.py
```

Open the local Flask URL shown in the terminal, then create your admin account.

## Environment

Create a `.env` file from `.env.example`:

```env
SECRET_KEY=change-me
DATABASE_URL=sqlite:///attendance.db
```

For development, SQLite works out of the box. The app creates runtime folders and database files locally as needed.

## Demo Flow

1. Register an admin account and log in.
2. Add students with name and roll number.
3. Open each student's enrollment page.
4. Capture 8 to 12 clear face samples per student.
5. Train the recognition model from the enrollment page.
6. Open Live Attendance and verify face plus blink status.
7. Mark attendance after the blink check passes.
8. Use Reports to filter by date or export a CSV file.

## Project Structure

```text
smart_attendance/
|-- app.py                  # Flask routes, auth, dashboard, reports, APIs
|-- camera_service.py       # Webcam, enrollment, recognition, liveness logic
|-- config.py               # App configuration
|-- extensions.py           # Shared Flask extensions
|-- models.py               # Admin, Student, Attendance models
|-- requirements.txt        # Python dependencies
|-- static/
|   `-- style.css           # Dashboard and app styling
|-- templates/              # Jinja pages
|-- data/
|   `-- haarcascades/       # Face and eye cascade classifiers
`-- instance/               # Local database output, ignored by Git
```

## Data Safety

The repository intentionally ignores local runtime data:

| Ignored path | Why |
| --- | --- |
| `instance/`, `*.db` | Local SQLite databases |
| `data/faces/` | Captured face samples |
| `data/model/` | Trained LBPH model files |
| `venv/`, `.venv/` | Local Python environments |
| `*.log`, `__pycache__/` | Generated runtime files |

## Troubleshooting

| Issue | Fix |
| --- | --- |
| Camera does not open | Close other apps using the webcam and restart Flask. |
| `cv2.face` is missing | Install `opencv-contrib-python`, not only `opencv-python`. |
| Recognition says unknown | Capture more clear samples and retrain the model. |
| Attendance does not mark | Make sure a known face is detected and blink liveness has passed. |

## Status

<p>
  <img alt="Auth" src="https://img.shields.io/badge/Auth-ready-34d399?style=flat-square" />
  <img alt="Enrollment" src="https://img.shields.io/badge/Enrollment-ready-22d3ee?style=flat-square" />
  <img alt="Recognition" src="https://img.shields.io/badge/Recognition-ready-a78bfa?style=flat-square" />
  <img alt="Reports" src="https://img.shields.io/badge/Reports-ready-f59e0b?style=flat-square" />
</p>

Built for a smooth classroom demo: enroll, train, verify, mark, and export.
