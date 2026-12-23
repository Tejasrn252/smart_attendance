from datetime import datetime, timezone

from flask_login import UserMixin

from extensions import db


class Admin(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    attendances = db.relationship("Attendance", backref="admin", lazy=True)


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    roll_no = db.Column(db.String(50), unique=True, nullable=False)
    face_encoding = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    attendances = db.relationship("Attendance", backref="student", lazy=True)


class Attendance(db.Model):
    __table_args__ = (
        db.Index("uq_daily_attendance", "attendance_date", "student_id", unique=True),
        db.Index("ix_attendance_created", "created_at"),
    )

    method = db.Column(db.String(16), nullable=False, server_default="legacy")
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    admin_id = db.Column(db.Integer, db.ForeignKey("admin.id"), nullable=False)
    attendance_date = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
