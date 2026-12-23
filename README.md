![Smart Attendance — Take attendance with a webcam or class roster](docs/cover.png)

<p align="center">
  <a href="#quick-start">Quick start</a> &nbsp; · &nbsp;
  <a href="#classroom-walkthrough">Classroom walkthrough</a> &nbsp; · &nbsp;
  <a href="#how-it-works">How it works</a> &nbsp; · &nbsp;
  <a href="docs/operations.md">Deployment guide</a>
</p>

**Smart Attendance** helps a teacher check in a class, find students who haven't arrived and export attendance records. The local version runs recognition on the classroom computer. The [cloud version](docs/operations.md#cloud-deployment) uses a browser webcam and processes frames on a private attendance server. Students can also check in without enrolling a face.

![Illustrated dashboard showing 32 of 36 students present, seven days of attendance and recent check-ins](docs/dashboard.svg)

*Dashboard illustration with fictional data. Select **Not checked in** in the app to see the four students still missing from today's list.*

## Quick start

For a fresh installation on Windows, use Git and Python 3.15. If you already have attendance data, [follow the upgrade steps](docs/operations.md#upgrade-an-existing-installation) first.

```powershell
git clone https://github.com/Tejasrn252/smart_attendance.git
cd smart_attendance
py -3.15 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe app.py
```

Open [localhost on port 5000](http://127.0.0.1:5000). On a new local database, create the first administrator account and sign in. With the default temporary signing key, restarting the server signs you out. [Configure a persistent key](docs/operations.md#start-on-windows) for regular use.

## Classroom walkthrough

| Task | Where to go |
| --- | --- |
| Build the roster | In **Students**, enter a name and a unique roll number. |
| Enroll a consenting student | Select **Enroll**, capture about ten slightly different views, then select **Train model**. |
| Check in by camera | Open **Live attendance** and start the camera. Have one student blink. Check the suggested name, enter the roll number from their ID and confirm the check-in. |
| Check in manually | In **Students**, find the student by name or roll number and select **Mark present**. |
| Review the day | Open **Dashboard** to see recent arrivals or select a day in the chart to open its report. |
| Export records | In **Reports**, apply the date or student filter and select **Export CSV**. The file includes all matching pages. |

## How it works

- **Recognition.** OpenCV detects a single face, crops a grayscale sample and compares it with the local LBPH model. The blink check looks for eyes to disappear and reappear while the same student stays in view.
- **Recording.** Flask records the administrator, check-in method and local attendance date. A database constraint prevents a second check-in for the same student on the same day.
- **Privacy.** Browser mode requires camera permission and sends frames over HTTPS. Hiding the page stops capture. **Students → Edit → Remove face data** removes an enrollment while keeping the attendance history.

> [!IMPORTANT]
> Face matches can be wrong. A blink cannot rule out replay attacks. Automatic marking is disabled. Check the student's ID and use manual attendance when uncertain. Protect the database, samples and backups with restricted access and encrypted storage.

## Run the tests

```powershell
.\venv\Scripts\python.exe -m unittest -v
.\venv\Scripts\python.exe -m pip check
```

The [test suite](test_app.py) uses temporary storage and simulated camera frames. It covers login, enrollment, concurrent check-ins, database upgrades and CSV downloads. Test real recognition quality separately on the classroom webcam.

## Project files

| File | Responsibility |
| --- | --- |
| [app.py](app.py) | Authentication, roster, check-ins, reporting and exports |
| [camera_service.py](camera_service.py) | Webcam lifecycle, sample capture, model training and blink detection |
| [models.py](models.py) | Administrator, student and attendance tables |
| [templates](templates) and [static](static) | Responsive screens, local icons and browser interactions |
| [serve.py](serve.py) | Single-process Waitress server for a private HTTPS deployment |

[Installation, backup, deployment and troubleshooting →](docs/operations.md)
