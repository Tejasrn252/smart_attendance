# Installation and operations

[Back to Smart Attendance](../README.md)

## Start on Windows

The existing project uses a Python 3.15 virtual environment. From the project directory, start it with the following command.

```powershell
.\venv\Scripts\python.exe app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Use the existing administrator account. An empty database offers one-time account setup from the local computer. New accounts require at least 12 characters in the password.

On a clean checkout, prepare the environment first.

```powershell
py -3.15 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Save the generated value privately as `SECRET_KEY` in `.env`. Development uses a temporary signing key if one is missing, too short or matches the old example. In that case a restart signs everyone out. Environment variables take priority over `.env`.

## Upgrade an existing installation

1. Stop the server. Make a restricted backup of `instance/attendance.db`, `data/faces`, `data/model` and the configuration. Keep these together when restoring. For a custom database or data path, back up the configured locations.
2. Check that `DATABASE_URL` points to the intended database. The default `sqlite:///attendance.db` is relative to Flask's instance directory. The app now loads `.env` before reading configuration.
3. Start the app. Startup adds a check-in method column, a timestamp index and a unique student/date index. Existing rows appear as **Legacy**. If there are duplicate student/date pairs, startup stops and leaves those records for review. Review the original entries with the attendance administrator before resolving any duplicates.
4. Check the roster, sample counts and a past report. If the model is unavailable, open an enrolled student and select **Train model**. Test with a consenting volunteer before classroom use.

## Take attendance

- **Students** lets you add, search and edit students. Roll numbers must be unique. Use the **Not checked in** filter to find remaining students.
- For face enrollment, confirm consent, choose **Enroll** and capture about ten well-lit views with small changes of angle. **Train model** rebuilds the recognizer using readable samples across the roster. A new capture requires retraining.
- In **Live attendance**, have one student face the camera and blink. Check the suggested name, enter their roll number from their ID, and confirm **Mark present**. A mismatch blocks the check-in. Automatic marking is disabled.
- For a student who declines enrollment or a camera failure, use **Students → Mark present**. Confirm the student’s identity first. Both methods record the administrator and allow one entry per student per local calendar day.
- **Reports** filters by date and name or roll number. Select **Apply filters** before **Export CSV**. The download includes all matching pages. Times display in the server’s local time zone. Keep the server clock and time zone correct.
- Use **Students → Edit → Remove face data** to remove an enrollment while keeping history. The trash button deletes the student, samples and all associated attendance records. Both actions affect the active installation. Manage retained backups separately.

## Cloud deployment

The Docker image runs one Waitress process and uses the operator's browser webcam. Begin with an empty volume. Keep existing enrollment images, models, records and secrets on the original computer.

1. Connect the GitHub repository to a Railway service using the Dockerfile. Choose one replica and attach a persistent volume at `/storage`. The container refuses to start without this mount. The default time zone is `Asia/Kolkata`.
2. Generate a one-time private setup code locally with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Set it as `SETUP_CODE` in the service's private environment. Never put it in Git, a URL or a log. The application generates a separate signing key on the volume.
3. Deploy, check `/healthz`, then generate an HTTPS domain targeting the service's assigned `PORT` (default 8080). The service must be reachable only through an HTTPS proxy. The health response contains no student information.
4. Open the HTTPS address, enter the private setup code and create the first administrator. Verify login, remove the environment variable and redeploy with the same volume. Registration closes after the first account. Confirm the account survives the redeployment.
5. Use test data to verify manual attendance, duplicate handling, exports and sign-out. Obtain consent before using the camera. On enrollment and live attendance pages, select **Show cameras** if prompted and allow access. Choose your physical webcam under **Camera source**, then select **Start camera**. The browser remembers the last camera you successfully started. Selecting another source stops sharing until you start it. Use one active terminal at a time. Changing browser tabs resets the verification state.
6. Test correct matches, rejection of other people, camera pause and permission denial before classroom use. A browser can send prerecorded frames. Always verify the student and ID in person. Keep manual attendance available.

The volume holds the roster, signing key, face samples and model. Restrict access, configure private backups and verify a restore before relying on the deployment. Do not publish a link until HTTPS, sign-in and access control have been verified.

## Deployment on one supervised terminal

Use a single server process. In local mode, all signed-in operators can view the same physical camera on the server and manage the entire roster. The server releases the webcam after about three seconds without preview requests. Use separate physical installations and separate data directories for independent cameras.

1. Install the production dependencies and set a unique private `SECRET_KEY`. Set `APP_ENV=production` in `.env`. Production disables browser registration and requires HTTPS cookies.
2. If an administrator is needed, provision one locally while the server is stopped. Replace `operator` with the requested username. The command prompts for the password.

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-production.txt
.\venv\Scripts\python.exe -m flask --app app create-admin operator
.\venv\Scripts\python.exe serve.py
```

3. Serve the application at the root of a private HTTPS site through a local reverse proxy forwarding to `127.0.0.1:5000`. Restrict access to authorized operators. Configure proxy login limits per client. The application limits sign-in attempts to eight per minute per connecting address, which may be shared by all clients behind a proxy. Keep the local Flask development server for testing only.
4. Keep the database, face images, model files, configuration and backups outside public web directories. The app stores these files without application-level encryption. Use encrypted storage and restrictive file permissions. Set a retention schedule, provide a manual option and test restoration on isolated storage.
5. Before use, verify HTTPS sign-in, logout, camera disconnect and recovery, manual fallback, duplicate prevention and CSV export. Check recognition on representative students under actual lighting. LBPH can misidentify people. Eye visibility is a heuristic and can be fooled by images, recordings or lighting changes. Review the name and retain human oversight.

## Verification and troubleshooting

```powershell
.\venv\Scripts\python.exe -m unittest -v
.\venv\Scripts\python.exe -m pip check
```

Tests use temporary storage, simulated frames and the installed OpenCV recognizer. They cover access control, enrollment lifecycle, duplicate submissions, legacy upgrades, filters and export. They do not measure real-world recognition accuracy.

If the camera stays unavailable, check the server computer's camera permissions, close other webcam apps and use **Pause camera** followed by **Resume camera**. If there is no match, check the student’s training status and lighting. If the browser shows a stale session message, sign in again and reload old tabs.

Set `ATTENDANCE_DATA_DIR` to a private absolute path to relocate generated `faces` and `model` directories. Keep those directories paired with their corresponding database. Cascade XML files remain under `data/haarcascades`.
