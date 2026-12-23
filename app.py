import csv
import io
import secrets
import shutil
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone

import click
import cv2
import numpy as np
from PIL import Image
from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, inspect, or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from camera_service import FACES_DIR, camera_service
from extensions import db, login_manager
from models import Admin, Attendance, Student

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)
login_manager.init_app(app)
login_manager.login_view = "login"
# A single process owns the recognizer and serializes changes to its samples.
roster_lock = threading.RLock()
auth_lock = threading.Lock()
failures = defaultdict(deque)
dummy_password = generate_password_hash(secrets.token_hex(24))


def sync_labels():
    camera_service.sync_student_labels({
        s.id: {"name": s.name, "roll_no": s.roll_no} for s in Student.query.all()
    })


def initialize_database():
    with app.app_context():
        db.create_all()
        # create_all skips existing tables. Upgrade legacy installations without
        # guessing which record to retain if a day already contains duplicates.
        with db.engine.begin() as conn:
            duplicates = conn.execute(text(
                "SELECT 1 FROM attendance GROUP BY attendance_date, student_id "
                "HAVING COUNT(*) > 1 LIMIT 1"
            )).first()
            if duplicates:
                raise RuntimeError("Duplicate daily attendance found. Back up and reconcile duplicates before startup.")
            if "method" not in {c["name"] for c in inspect(conn).get_columns("attendance")}:
                conn.execute(text("ALTER TABLE attendance ADD COLUMN method VARCHAR(16) DEFAULT 'legacy' NOT NULL"))
            for index in Attendance.__table__.indexes:
                index.create(conn, checkfirst=True)
        sync_labels()


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin(username, password):
    """Provision an administrator locally, including on production installations."""
    initialize_database()
    username = username.strip()
    if not username or len(username) > 80 or len(password.strip()) < 12:
        raise click.ClickException("Use a username up to 80 characters and a password of at least 12 characters.")
    if Admin.query.filter_by(username=username).first():
        raise click.ClickException("Username already exists.")
    db.session.add(Admin(username=username, password_hash=generate_password_hash(password)))
    db.session.commit()
    click.echo("Administrator created.")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(Admin, int(user_id)) if user_id.isdecimal() else None


def api_request():
    return request.path.startswith(("/camera/", "/api/"))


@login_manager.unauthorized_handler
def unauthorized():
    if api_request():
        return jsonify(ok=False, message="Session expired. Sign in again."), 401
    return redirect(url_for("login"))


@app.template_global()
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


@app.before_request
def validate_request():
    if request.endpoint == "browser_frame" and app.config["BROWSER_CAMERA"]:
        request.max_content_length = 256 * 1024
    if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
        token = request.headers.get("X-CSRF-Token") or request.form.get("_csrf", "")
        expected = session.get("_csrf")
        if not expected or not token.isascii() or not secrets.compare_digest(expected, token):
            message = "This page has expired. Refresh and try again."
            if api_request():
                return jsonify(ok=False, message=message), 403
            flash(message, "error")
            return redirect(url_for("index"), code=303)


@app.after_request
def protect_response(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    if app.config["PRODUCTION"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return response


@app.template_filter("local_time")
def local_time(value, fmt="%I:%M %p"):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime(fmt)


def allow_setup():
    if app.config["PRODUCTION"]:
        return len(app.config["SETUP_CODE"]) >= 32 and not Admin.query.first()
    return request.remote_addr in {"127.0.0.1", "::1"} and not Admin.query.first()


@app.get("/healthz")
def health():
    db.session.execute(text("SELECT 1 FROM admin LIMIT 1"))
    return jsonify(status="ok")


@app.get("/")
def index():
    return redirect(url_for("dashboard" if current_user.is_authenticated else "login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if not allow_setup():
        return redirect(url_for("index"))
    if request.method == "POST":
        if app.config["PRODUCTION"]:
            supplied = request.form.get("setup_code", "").strip()
            if login_limited(request.remote_addr):
                abort(429)
            if not secrets.compare_digest(supplied.encode(), app.config["SETUP_CODE"].encode()):
                flash("Invalid setup code.", "error")
                return render_template("auth.html", setup=True, title="Set up your account"), 403
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or len(username) > 80 or len(password.strip()) < 12:
            flash("Enter a username and a password of at least 12 characters.", "error")
        elif password != request.form.get("confirm_password"):
            flash("Passwords do not match.", "error")
        else:
            with auth_lock:
                if not allow_setup():
                    return redirect(url_for("index"))
                db.session.add(Admin(username=username, password_hash=generate_password_hash(password)))
                db.session.commit()
            flash("Account created. Sign in to continue.", "success")
            return redirect(url_for("login"))
    return render_template("auth.html", setup=True, title="Set up your account")


def login_limited(address):
    now = time.monotonic()
    with auth_lock:
        for key in list(failures):
            attempts = failures[key]
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if not attempts:
                del failures[key]
        if len(failures[address]) >= 8:
            return True
        failures[address].append(now)
        return False


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if allow_setup():
        return redirect(url_for("register"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if login_limited(request.remote_addr):
            flash("Too many attempts. Wait a minute before signing in again.", "error")
            return render_template("auth.html", title="Sign in"), 429, {"Retry-After": "60"}
        admin = Admin.query.filter_by(username=username).first()
        if check_password_hash(admin.password_hash if admin else dummy_password, password) and admin:
            with auth_lock:
                failures.pop(request.remote_addr, None)
            session.clear()
            session.permanent = True
            session["camera_session"] = secrets.token_hex(16)
            login_user(admin)
            return redirect(url_for("dashboard"))
        flash("Incorrect username or password.", "error")
    return render_template("auth.html", title="Sign in")


@app.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("login"))


def attendance_query():
    return Attendance.query.options(joinedload(Attendance.student), joinedload(Attendance.admin)).order_by(
        Attendance.created_at.desc(), Attendance.id.desc()
    )


def dashboard_data():
    today = date.today()
    start = today - timedelta(days=6)
    counts = dict(db.session.query(Attendance.attendance_date, func.count(Attendance.id)).filter(
        Attendance.attendance_date.between(start, today)
    ).group_by(Attendance.attendance_date).all())
    total = Student.query.count()
    present = counts.get(today, 0)
    days = [start + timedelta(days=i) for i in range(7)]
    return dict(
        today=today.strftime("%A, %d %B %Y"), total_students=total, present_today=present,
        remaining=max(0, total - present), total_sessions=Attendance.query.count(),
        attendance_rate=round(100 * present / total, 1) if total else 0,
        week=[dict(label=d.strftime("%a"), count=counts.get(d, 0), date=d.isoformat()) for d in days],
        recent=[dict(name=r.student.name, roll=r.student.roll_no, time=local_time(r.created_at))
                for r in attendance_query().filter_by(attendance_date=today).limit(5)],
    )


@app.get("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", title="Dashboard", **dashboard_data())


@app.get("/api/dashboard-stats")
@login_required
def dashboard_stats():
    return jsonify(dashboard_data())


def search(query):
    term = request.args.get("q", "").strip()[:120]
    if term:
        query = query.filter(or_(Student.name.icontains(term, autoescape=True),
                                 Student.roll_no.icontains(term, autoescape=True)))
    return query


def paginate(query):
    page = max(1, min(1000000, request.args.get("page", 1, type=int)))
    return query.paginate(page=page, per_page=20, error_out=False)


@app.template_global()
def page_link(page):
    return url_for(request.endpoint, page=page, status=request.args.get("status", ""), q=request.args.get("q", ""), date=request.args.get("date", ""))


def save_student(student):
    name = request.form.get("name", "").strip()
    roll = request.form.get("roll_no", "").strip()
    if not name or len(name) > 120 or not roll or len(roll) > 50 or not (name + roll).isprintable():
        flash("Enter a valid name (up to 120 characters) and roll number (up to 50).", "error")
        return False
    duplicate = Student.query.filter(func.lower(Student.roll_no) == roll.lower(), Student.id != student.id).first()
    if duplicate:
        flash("This roll number is already registered.", "error")
        return False
    student.name, student.roll_no = name, roll
    db.session.add(student)
    try:
        db.session.flush()
        if request.endpoint == "students" and camera_service.count_samples(student.id):
            db.session.rollback()
            flash("An old enrollment needs cleanup before this ID can be reused.", "error")
            return False
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("This roll number is already registered.", "error")
        return False
    sync_labels()
    return True


@app.route("/students", methods=["GET", "POST"])
@login_required
def students():
    if request.method == "POST":
        with roster_lock:
            if save_student(Student()):
                flash("Student added. Select Enroll to set up face recognition.", "success")
                return redirect(url_for("students"))
    query = search(Student.query)
    present = Student.attendances.any(Attendance.attendance_date == date.today())
    if request.args.get("status") == "pending":
        query = query.filter(~present)
    page = paginate(query.order_by(Student.id.desc()))
    marked = set(db.session.scalars(db.select(Attendance.student_id).where(
        Attendance.attendance_date == date.today(), Attendance.student_id.in_([s.id for s in page.items])
    )))
    for student in page.items:
        student.samples = camera_service.count_samples(student.id)
        student.trained = camera_service.model_ready(student.id, student.samples)
    return render_template("students.html", title="Students", page=page, marked=marked)


@app.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@login_required
def edit_student(student_id):
    with roster_lock:
        student = db.get_or_404(Student, student_id)
        if request.method == "POST" and save_student(student):
            flash("Student updated.", "success")
            return redirect(url_for("students"))
        return render_template("student_edit.html", title="Edit student", student=student)


def remove_enrollment(student_id):
    # Remove the old model first so an interrupted rebuild cannot recognize
    # a removed face or associate it with a reused student ID.
    camera_service.invalidate_model()
    folder = FACES_DIR / str(student_id)
    if folder.exists():
        try:
            shutil.rmtree(folder)
        except OSError:
            app.logger.exception("Unable to remove enrollment folder for %d", student_id)
            flash("Some face samples could not be removed. Check storage permissions and retry.", "error")
            return False
    try:
        camera_service.train_model()
    except ValueError:
        pass  # No remaining usable samples.
    except Exception:
        app.logger.exception("Retraining failed after removal")
        flash("Recognition paused. Retrain the model from a remaining enrollment.", "error")
    return True


@app.post("/students/<int:student_id>/remove-enrollment")
@login_required
def clear_enrollment(student_id):
    with roster_lock:
        db.get_or_404(Student, student_id)
        if remove_enrollment(student_id):
            flash("Face enrollment removed. Attendance history retained.", "success")
    return redirect(url_for("students"))


@app.post("/students/<int:student_id>/delete")
@login_required
def delete_student(student_id):
    with roster_lock:
        student = db.get_or_404(Student, student_id)
        if remove_enrollment(student_id):
            Attendance.query.filter_by(student_id=student_id).delete()
            db.session.delete(student)
            db.session.commit()
            sync_labels()
            flash("Student and attendance history deleted.", "success")
    return redirect(url_for("students"))

@app.get("/students/<int:student_id>/enroll")
@login_required
def enroll_student(student_id):
    student = db.get_or_404(Student, student_id)
    count = camera_service.count_samples(student_id)
    return render_template("enroll.html", title="Face enrollment", student=student,
                           sample_count=count, model_ready=camera_service.model_ready(student_id, count))


@app.get("/attendance/live")
@login_required
def live_attendance():
    return render_template("live_attendance.html", title="Live attendance", model_ready=camera_service.model_ready())


@app.get("/camera/enroll/<int:student_id>/feed")
@app.get("/camera/live/feed")
@login_required
def camera_feed(student_id=None):
    if app.config["BROWSER_CAMERA"]:
        abort(404)
    if student_id is not None:
        db.get_or_404(Student, student_id)
    jpeg = camera_service.preview()
    if jpeg is None:
        return jsonify(message=camera_service.current_state().message), 202
    return Response(jpeg, mimetype="image/jpeg")


def browser_source(student_id=None):
    if not app.config["BROWSER_CAMERA"]:
        return None
    tab = request.headers.get("X-Camera-Tab", "")
    if (not session.get("camera_session") or len(tab) != 36
            or any(c not in "0123456789abcdef-" for c in tab)):
        abort(400, description="Sign in again and restart the camera.")
    return (session["camera_session"], tab, student_id)


@app.post("/camera/browser/frame")
@app.post("/camera/browser/<int:student_id>/frame")
@login_required
def browser_frame(student_id=None):
    if not app.config["BROWSER_CAMERA"]:
        abort(404)
    source = browser_source(student_id)
    if request.mimetype != "image/jpeg":
        abort(400, description="Expected a JPEG camera frame.")
    try:
        with Image.open(io.BytesIO(request.get_data()), formats=["JPEG"]) as image:
            if image.width > 960 or image.height > 960 or min(image.size) < 80:
                raise ValueError
            frame = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    except (ValueError, OSError, Image.DecompressionBombError):
        abort(400, description="Invalid camera frame.")
    with roster_lock:
        if student_id is not None:
            db.get_or_404(Student, student_id)
        state = camera_service.browser_frame(source, frame)
        if student_id is not None:
            return jsonify(face_found=state.face_found)
        return status_payload(state)


@app.post("/camera/browser/stop")
@app.post("/camera/browser/<int:student_id>/stop")
@login_required
def browser_stop(student_id=None):
    if not app.config["BROWSER_CAMERA"]:
        abort(404)
    with roster_lock:
        camera_service.end_browser_stream(browser_source(student_id))
    return jsonify(ok=True)


@app.post("/camera/enroll/<int:student_id>/<any(capture,train):action>")
@login_required
def enrollment_action(student_id, action):
    with roster_lock:
        if not db.session.get(Student, student_id):
            return jsonify(ok=False, message="Student no longer exists."), 404
        try:
            if action == "capture":
                if app.config["BROWSER_CAMERA"]:
                    state = camera_service.current_state(browser_source(student_id))
                    if not state.face_found:
                        raise ValueError("Wait for one clear face in this preview.")
                count = camera_service.capture_enrollment_sample(student_id)
                return jsonify(ok=True, sample_count=count, message="Sample saved. Train the model after your last capture.")
            total = camera_service.train_model(required_student=student_id)
            return jsonify(ok=True, samples=total, message=f"Model trained on {total} samples across the roster.")
        except ValueError as exc:
            return jsonify(ok=False, message=str(exc)), 400
        except Exception:
            app.logger.exception("Enrollment failed")
            return jsonify(ok=False, message="Enrollment failed. Check storage and camera setup."), 503


@app.get("/api/live-status")
@login_required
def live_status():
    return status_payload(camera_service.current_state(browser_source()))


def status_payload(state):
    marked = state.student_id is not None and Attendance.query.filter_by(
        student_id=state.student_id, attendance_date=date.today()
    ).first() is not None
    result = asdict(state)
    result.pop("roll_no")
    return jsonify(**result, marked_today=marked)


def record_attendance(student_id, method):
    student = db.session.get(Student, student_id)
    if not student:
        return jsonify(ok=False, message="Student no longer exists."), 404
    now = datetime.now(timezone.utc)
    day = now.astimezone().date()
    record = Attendance(student_id=student.id, admin_id=current_user.id, attendance_date=day,
                        created_at=now, method=method)
    db.session.add(record)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if not Attendance.query.filter_by(student_id=student_id, attendance_date=day).first():
            raise
        return jsonify(ok=True, already_marked=True, message=f"{student.name} is already present today.")
    return jsonify(ok=True, already_marked=False, message=f"Marked {student.name} present.")


@app.post("/api/live-mark")
@login_required
def live_mark():
    with roster_lock:
        state = camera_service.current_state(browser_source())
        if not state.student_id or not state.live or state.student_id != request.form.get("student_id", type=int):
            return jsonify(ok=False, message="Face changed or blink missing. Check the preview and retry."), 409
        expected = request.form.get("roll_no", "").strip().casefold()
        if not expected or state.roll_no.casefold() != expected:
            return jsonify(ok=False, message="Roll number does not match the face. Check the roster."), 409
        return record_attendance(state.student_id, "camera")


@app.post("/api/mark-present/<int:student_id>")
@login_required
def mark_present(student_id):
    with roster_lock:
        return record_attendance(student_id, "manual")


def filtered_records():
    query = search(attendance_query().join(Attendance.student))
    selected = request.args.get("date", "")
    if selected:
        try:
            day = date.fromisoformat(selected)
            if day.isoformat() != selected:
                raise ValueError
        except ValueError:
            abort(400, description="Use a valid date in YYYY-MM-DD format.")
        query = query.filter(Attendance.attendance_date == day)
    return query


@app.get("/attendance")
@app.get("/reports", endpoint="reports")
@login_required
def attendance():
    reporting = request.endpoint == "reports"
    query = filtered_records()
    distinct = query.order_by(None).with_entities(Attendance.student_id).distinct().count() if reporting else None
    return render_template("attendance.html", title="Reports" if reporting else "Attendance records",
                           reporting=reporting, page=paginate(query), distinct=distinct)


def csv_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


@app.get("/reports/export")
@login_required
def export_reports():
    # A streamed response can outlive Flask's request-scoped ORM session.
    # Give the iterator ownership of its connection, including on disconnect.
    engine = db.engine
    statement = filtered_records().join(Attendance.admin).with_entities(
        Student.name, Student.roll_no, Admin.username, Attendance.attendance_date,
        Attendance.created_at, Attendance.method
    ).statement
    selected = request.args.get("date", "")
    suffix = f"_{selected}" if selected else ""

    def rows():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["Student Name", "Roll No", "Marked By", "Date", "Time", "Method"])
        yield "\ufeff" + buffer.getvalue()
        with engine.connect() as connection:
            with connection.execution_options(yield_per=250).execute(statement) as records:
                for row in records:
                    buffer.seek(0)
                    buffer.truncate()
                    writer.writerow([csv_text(row.name), csv_text(row.roll_no), csv_text(row.username),
                                     row.attendance_date.isoformat(), local_time(row.created_at, "%H:%M:%S"), row.method])
                    yield buffer.getvalue()

    return Response(rows(), mimetype="text/csv", headers={
        "Content-Disposition": f'attachment; filename="attendance_report{suffix}.csv"'
    })


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def handle_error(error):
    db.session.rollback()
    message = error.description if error.code == 400 else {
        404: "We couldn't find that page or record.",
        413: "The submitted form was too large.",
        500: "Something went wrong. Check your records before trying again.",
    }[error.code]
    if api_request():
        return jsonify(ok=False, message=message), error.code
    return render_template("error.html", title=error.name, message=message), error.code


if __name__ == "__main__":
    initialize_database()
    app.run(debug=False, threaded=True, use_reloader=False)
