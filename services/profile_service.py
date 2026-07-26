"""User profile updates, avatar processing, and password changes."""

from __future__ import annotations

import re
import sqlite3
import uuid
from io import BytesIO
from pathlib import Path

from flask import current_app, session, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename

from db import get_db
from utils.security import validate_password, validate_username, verify_password

PHONE_RE = re.compile(r"^09\d{8}$")


def avatar_url(profile_pic: str | None) -> str | None:
    """Resolve stored avatar path or absolute URL for templates."""
    if not profile_pic:
        return None
    if profile_pic.startswith(("http://", "https://")):
        return profile_pic
    return url_for("static", filename=profile_pic)


def initials_for(full_name: str | None) -> str:
    if not full_name:
        return "?"
    parts = [p for p in full_name.strip().split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def update_profile(
    user: sqlite3.Row,
    *,
    full_name: str,
    username: str,
    phone_number: str,
    bio: str,
    role: str = "",
) -> str | None:
    from services.auth_service import normalize_role

    full_name = full_name.strip()
    username = username.strip().lower()
    phone_number = phone_number.strip()
    bio = bio.strip()
    role_value = normalize_role(role)

    if not full_name or len(full_name) < 2 or len(full_name) > 100:
        return "Full name must be between 2 and 100 characters."

    username_err = validate_username(username)
    if username_err:
        return username_err

    if not role_value:
        return "Choose whether you are Deaf or Hearing."

    if phone_number and not PHONE_RE.fullmatch(phone_number):
        return "Phone must be a 10-digit Ethiopian number starting with 09."

    if len(bio) > 500:
        return "Bio must be 500 characters or fewer."

    db = get_db()
    taken = db.execute(
        "SELECT id FROM users WHERE username = ? AND id != ?",
        (username, user["id"]),
    ).fetchone()
    if taken:
        return "That username is already taken."

    db.execute(
        """
        UPDATE users
        SET full_name = ?,
            username = ?,
            phone_number = ?,
            bio = ?,
            role = ?,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (
            full_name,
            username,
            phone_number or None,
            bio or None,
            role_value,
            user["id"],
        ),
    )
    db.commit()

    session["user_name"] = full_name
    session["user_role"] = role_value
    return None


def change_password(
    user: sqlite3.Row,
    *,
    current_password: str,
    new_password: str,
    confirm_password: str,
) -> str | None:
    has_password = bool(user["password_hash"])

    if has_password:
        if not verify_password(user["password_hash"], current_password):
            return "Current password is incorrect."
    elif current_password:
        return "This account has no password yet — leave current password blank."

    err = validate_password(new_password)
    if err:
        return err
    if new_password != confirm_password:
        return "New passwords do not match."
    if has_password and verify_password(user["password_hash"], new_password):
        return "New password must be different from the current one."

    db = get_db()
    db.execute(
        """
        UPDATE users
        SET password_hash = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (generate_password_hash(new_password), user["id"]),
    )
    db.commit()
    return None


def save_avatar(user: sqlite3.Row, file: FileStorage) -> tuple[str | None, str | None]:
    """
    Validate, resize, and store an avatar.
    Returns (relative_static_path, error).
    """
    if not file or not file.filename:
        return None, "Choose an image to upload."

    filename = secure_filename(file.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    allowed = current_app.config["AVATAR_ALLOWED_EXTENSIONS"]
    if ext not in allowed:
        return None, "Use a JPG, PNG, or WebP image."

    raw = file.read()
    max_bytes = current_app.config["AVATAR_MAX_BYTES"]
    if len(raw) > max_bytes:
        return None, "Image must be 2 MB or smaller."
    if not raw:
        return None, "The uploaded file is empty."

    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except UnidentifiedImageError:
        return None, "Could not read that image. Try another file."
    except OSError:
        return None, "Could not process that image."

    # Normalize orientation from EXIF, then strip metadata by re-encoding
    image = _exif_transpose(image)
    image = image.convert("RGB")

    edge = current_app.config["AVATAR_MAX_EDGE"]
    image.thumbnail((edge, edge), Image.Resampling.LANCZOS)

    upload_dir = Path(current_app.root_path) / current_app.config["UPLOAD_FOLDER"]
    upload_dir.mkdir(parents=True, exist_ok=True)

    out_name = f"{user['id']}_{uuid.uuid4().hex}.webp"
    out_path = upload_dir / out_name
    image.save(out_path, format="WEBP", quality=85, method=4)

    relative = f"uploads/avatars/{out_name}"
    _delete_local_avatar(user["profile_pic"])

    db = get_db()
    db.execute(
        """
        UPDATE users
        SET profile_pic = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (relative, user["id"]),
    )
    db.commit()
    session["user_avatar"] = relative
    return relative, None


def remove_avatar(user: sqlite3.Row) -> None:
    _delete_local_avatar(user["profile_pic"])
    db = get_db()
    db.execute(
        """
        UPDATE users
        SET profile_pic = NULL, updated_at = datetime('now')
        WHERE id = ?
        """,
        (user["id"],),
    )
    db.commit()
    session.pop("user_avatar", None)


def _delete_local_avatar(profile_pic: str | None) -> None:
    if not profile_pic or profile_pic.startswith(("http://", "https://")):
        return
    if ".." in profile_pic or profile_pic.startswith(("/", "\\")):
        return
    path = Path(current_app.root_path) / "static" / profile_pic
    if path.is_file() and "uploads" in path.parts:
        try:
            path.unlink()
        except OSError:
            pass


def _exif_transpose(image: Image.Image) -> Image.Image:
    try:
        from PIL import ImageOps

        return ImageOps.exif_transpose(image) or image
    except Exception:  # noqa: BLE001
        return image
