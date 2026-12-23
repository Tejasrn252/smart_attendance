"""Boot one HTTPS-proxied container with its own persistent storage."""
import os
import secrets
from pathlib import Path


def configure_storage():
    volume = Path("/storage")
    # Linux bind mounts may share their parent device number.
    if not volume.is_mount() and not any(
        line.split()[4] == str(volume)
        for line in Path("/proc/self/mountinfo").read_text().splitlines()
    ):
        raise RuntimeError("Attach a persistent volume at /storage before starting this service.")
    os.umask(0o077)
    private = volume / "attendance"
    private.mkdir(mode=0o700, exist_ok=True)
    if os.getuid() == 0:
        import pwd
        user = pwd.getpwnam("attendance")
        os.chown(private, user.pw_uid, user.pw_gid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
    key = private / ".session-key"
    if not key.exists():
        with key.open("x", encoding="ascii") as out:
            out.write(secrets.token_hex(32))
    os.environ.update(
        APP_ENV="production", CAMERA_MODE="browser",
        SECRET_KEY=key.read_text(encoding="ascii").strip(),
        ATTENDANCE_DATA_DIR=str(private),
        DATABASE_URL=f"sqlite:///{private / 'attendance.db'}",
    )


if __name__ == "__main__":
    configure_storage()
    from serve import start
    start(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
