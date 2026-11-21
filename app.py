from datetime import date
import csv
import io
import shutil

from dotenv import load_dotenv
from flask import Flask, Response, flash, jsonify, make_response, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from camera_service import FACES_DIR, LABELS_PATH, MODEL_PATH, camera_service
from extensions import db, login_manager

load_dotenv()

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)
login_manager.init_app(app)
login_manager.login_view = "login"

from models import Admin, Student, Attendance  # noqa: E402


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(Admin, int(user_id))


# ── Helpers ──────────────────────────────────────────────────────────

def _sync_labels():
    """Write student labels to disk so the camera service stays in sync."""
    camera_service.sync_student_labels(
        {
            row.id: {"name": row.name, "roll_no": row.roll_no}
            for row in Student.query.order_by(Student.id).all()
        }
    )


# ── Auth routes ──────────────────────────────────────────────────────

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
            return render_template("auth.html", mode="register")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("auth.html", mode="register")

        if Admin.query.filter_by(username=username).first():
            flash("Username already exists.", "error")
            return render_template("auth.html", mode="register")

        admin = Admin(username=username, password_hash=generate_password_hash(password))
        db.session.add(admin)
        db.session.commit()
        flash("Admin account created. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = Admin.query.filter_by(username=username).first()

        if not admin or not check_password_hash(admin.password_hash, password):
            flash("Invalid username or password.", "error")
            return render_template("auth.html", mode="login")

        login_user(admin)
        return redirect(url_for("dashboard"))

    return render_template("auth.html", mode="login")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


# ── Dashboard ────────────────────────────────────────────────────────

@app.route("/dashboard")
@login_required
def dashboard():
    total_students = Student.query.count()
    present_today = Attendance.query.filter_by(attendance_date=date.today()).count()
    total_sessions = Attendance.query.count()
    attendance_rate = round((present_today / total_students) * 100, 1) if total_students else 0
    recent_attendance = Attendance.query.order_by(Attendance.created_at.desc()).limit(5).all()
    students = Student.query.order_by(Student.created_at.desc()).all()
    return render_template(
        "dashboard.html",
        total_students=total_students,
        present_today=present_today,
        total_sessions=total_sessions,
        attendance_rate=attendance_rate,
        recent_attendance=recent_attendance,
        students=students,
    )


# ── Student CRUD ─────────────────────────────────────────────────────

@app.route("/students", methods=["GET", "POST"])
@login_required
def students():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        roll_no = request.form.get("roll_no", "").strip()
        if not name or not roll_no:
            flash("Student name and roll number are required.", "error")
            return redirect(url_for("students"))
        if Student.query.filter_by(roll_no=roll_no).first():
            flash("Roll number already exists.", "error")
            return redirect(url_for("students"))
        student = Student(name=name, roll_no=roll_no)
        db.session.add(student)
        db.session.commit()
        _sync_labels()
        flash("Student added.", "success")
        return redirect(url_for("students"))

    student_rows = Student.query.order_by(Student.created_at.desc()).all()
    for student in student_rows:
        sample_count = camera_service._count_samples(student.id)
        student.sample_count = sample_count
        if sample_count == 0:
            student.enrollment_status = "Enrollment pending"
        elif camera_service.model_ready():
            student.enrollment_status = "Trained"
        else:
            student.enrollment_status = f"{sample_count} samples captured"
    return render_template("students.html", students=student_rows)


@app.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@login_required
def edit_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        flash("Student not found.", "error")
        return redirect(url_for("students"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        roll_no = request.form.get("roll_no", "").strip()

        if not name or not roll_no:
            flash("Student name and roll number are required.", "error")
            return render_template("student_edit.html", student=student)

        duplicate = Student.query.filter(Student.roll_no == roll_no, Student.id != student.id).first()
        if duplicate:
            flash("Roll number already exists.", "error")
            return render_template("student_edit.html", student=student)

        student.name = name
        student.roll_no = roll_no
        db.session.commit()
        _sync_labels()
        flash("Student updated.", "success")
        return redirect(url_for("students"))

    return render_template("student_edit.html", student=student)


@app.route("/students/<int:student_id>/delete", methods=["POST"])
@login_required
def delete_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        flash("Student not found.", "error")
        return redirect(url_for("students"))

    Attendance.query.filter_by(student_id=student.id).delete()
    db.session.delete(student)
    db.session.commit()

    student_faces_dir = FACES_DIR / str(student_id)
    if student_faces_dir.exists():
        shutil.rmtree(student_faces_dir)

    _sync_labels()

    try:
        camera_service.train_model()
    except ValueError:
        if MODEL_PATH.exists():
            MODEL_PATH.unlink()
        if LABELS_PATH.exists():
            LABELS_PATH.unlink()
        camera_service.refresh_model()

    flash("Student deleted.", "success")
    return redirect(url_for("students"))


# ── Face enrollment ──────────────────────────────────────────────────

@app.route("/students/<int:student_id>/enroll")
@login_required
def enroll_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        flash("Student not found.", "error")
        return redirect(url_for("students"))
    sample_count = camera_service._count_samples(student_id)
    return render_template(
        "enroll.html",
        student=student,
        sample_count=sample_count,
        model_ready=camera_service.model_ready(),
    )


@app.route("/camera/enroll/<int:student_id>/feed")
@login_required
def enroll_feed(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        return "Student not found", 404
    return Response(camera_service.mjpeg_frame_generator(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/camera/enroll/<int:student_id>/capture", methods=["POST"])
@login_required
def capture_enrollment_sample(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        return jsonify({"ok": False, "message": "Student not found"}), 404
    try:
        _, sample_count = camera_service.capture_enrollment_sample(student_id)
        return jsonify({"ok": True, "message": "Sample captured", "sample_count": sample_count})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@app.route("/camera/enroll/<int:student_id>/train", methods=["POST"])
@login_required
def train_recognition_model(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        return jsonify({"ok": False, "message": "Student not found"}), 404
    try:
        _sync_labels()
        total_samples = camera_service.train_model()
        return jsonify({"ok": True, "message": "Model trained", "samples": total_samples})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ── Live attendance ──────────────────────────────────────────────────

@app.route("/attendance/live")
@login_required
def live_attendance():
    return render_template("live_attendance.html", state=camera_service.current_state())


@app.route("/camera/live/feed")
@login_required
def live_feed():
    return Response(camera_service.mjpeg_frame_generator(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/live-status")
@login_required
def live_status():
    state = camera_service.current_state()
    marked_today = False
    if state.student_id:
        marked_today = (
            Attendance.query.filter_by(student_id=state.student_id, attendance_date=date.today()).first()
            is not None
        )
    return jsonify(
        {
            "student_id": state.student_id,
            "name": state.name,
            "roll_no": state.roll_no,
            "confidence": state.confidence,
            "live": state.live,
            "blink_count": state.blink_count,
            "face_found": state.face_found,
            "marked_today": marked_today,
            "message": state.message,
        }
    )


@app.route("/api/live-mark", methods=["POST"])
@login_required
def live_mark():
    state = camera_service.current_state()
    if not state.student_id:
        return jsonify({"ok": False, "message": "No recognized student in view."}), 400
    if not state.live:
        return jsonify({"ok": False, "message": "Liveness check not passed yet."}), 400

    student = db.session.get(Student, state.student_id)
    if not student:
        return jsonify({"ok": False, "message": "Student not found."}), 404

    existing = Attendance.query.filter_by(student_id=student.id, attendance_date=date.today()).first()
    if existing:
        return jsonify({"ok": True, "already_marked": True, "message": f"{student.name} is already marked present today."})

    attendance = Attendance(student_id=student.id, admin_id=current_user.id, attendance_date=date.today())
    db.session.add(attendance)
    db.session.commit()
    camera_service.refresh_model()
    return jsonify({"ok": True, "already_marked": False, "message": f"Marked {student.name} present."})


# ── Attendance records ───────────────────────────────────────────────

@app.route("/attendance")
@login_required
def attendance():
    attendance_rows = Attendance.query.order_by(Attendance.created_at.desc()).all()
    return render_template("attendance.html", attendance_rows=attendance_rows)


# ── Reports & CSV export ────────────────────────────────────────────

@app.route("/reports")
@login_required
def reports():
    selected_date = request.args.get("date", "")
    query = Attendance.query
    if selected_date:
        try:
            report_date = date.fromisoformat(selected_date)
            query = query.filter_by(attendance_date=report_date)
        except ValueError:
            flash("Invalid date format. Use YYYY-MM-DD.", "error")
            selected_date = ""

    attendance_rows = query.order_by(Attendance.created_at.desc()).all()
    total_marked = len(attendance_rows)
    unique_students = len({row.student_id for row in attendance_rows})
    return render_template(
        "reports.html",
        attendance_rows=attendance_rows,
        selected_date=selected_date,
        total_marked=total_marked,
        unique_students=unique_students,
    )


@app.route("/reports/export")
@login_required
def export_reports():
    selected_date = request.args.get("date", "")
    query = Attendance.query
    filename = "attendance_report.csv"
    if selected_date:
        try:
            report_date = date.fromisoformat(selected_date)
            query = query.filter_by(attendance_date=report_date)
            filename = f"attendance_report_{selected_date}.csv"
        except ValueError:
            flash("Invalid date format. Use YYYY-MM-DD.", "error")
            return redirect(url_for("reports"))

    rows = query.order_by(Attendance.created_at.desc()).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Student Name", "Roll No", "Marked By", "Date", "Time"])
    for row in rows:
        writer.writerow([
            row.student.name,
            row.student.roll_no,
            row.admin.username,
            row.attendance_date.isoformat(),
            row.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        ])

    response = make_response(buffer.getvalue())
    response.headers["Content-Type"] = "text/csv"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.route("/api/dashboard-stats")
@login_required
def dashboard_stats():
    total_students = Student.query.count()
    present_today = Attendance.query.filter_by(attendance_date=date.today()).count()
    total_sessions = Attendance.query.count()
    attendance_rate = round((present_today / total_students) * 100, 1) if total_students else 0
    return jsonify(
        {
            "total_students": total_students,
            "present_today": present_today,
            "total_sessions": total_sessions,
            "attendance_rate": attendance_rate,
        }
    )


@app.route("/api/mark-present/<int:student_id>", methods=["POST"])
@login_required
def mark_present(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        return {"ok": False, "message": "Student not found"}, 404

    existing = Attendance.query.filter_by(student_id=student.id, attendance_date=date.today()).first()
    if existing:
        return {"ok": True, "message": "Already marked present"}

    attendance = Attendance(student_id=student.id, admin_id=current_user.id, attendance_date=date.today())
    db.session.add(attendance)
    db.session.commit()
    return {"ok": True, "message": "Attendance marked"}


# ── Entry point ──────────────────────────────────────────────────────

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        _sync_labels()
        camera_service.refresh_model()
    app.run(debug=False, threaded=True, use_reloader=False)
