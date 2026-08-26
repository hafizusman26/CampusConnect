from __future__ import annotations

import os
import json
import sqlite3
import urllib.error
import urllib.request
import smtplib
import secrets
from email.message import EmailMessage
from datetime import UTC, date, datetime
from pathlib import Path

from flask import Flask, current_app, g, jsonify, request, send_from_directory, session, redirect
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from PIL import Image


BASE_DIR = Path(__file__).resolve().parent
CATEGORIES = {"Wallet", "Keys", "Phone", "Student Card", "Earbuds", "Other"}
REPORT_TYPES = {"lost", "found"}
STATUSES = {"open", "matched", "returned"}
ALLOWED_IMAGES = {"png", "jpg", "jpeg", "webp"}


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_mapping(
        DATABASE=os.environ.get(
            "CAMPUSCONNECT_DATABASE",
            str(BASE_DIR / "instance" / "campusconnect.sqlite3"),
        ),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        SECRET_KEY=os.environ.get("CAMPUSCONNECT_SECRET_KEY", "dev-change-this-secret"),
        UPLOAD_FOLDER=os.environ.get(
            "CAMPUSCONNECT_UPLOAD_FOLDER",
            str(BASE_DIR / "instance" / "uploads"),
        ),
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    @app.teardown_appcontext
    def close_database(_error=None):
        database = g.pop("database", None)
        if database is not None:
            database.close()

    @app.get("/")
    def index():
        return send_from_directory(BASE_DIR, "index.html")

    @app.get("/dashboard")
    def dashboard():
        if current_user() is None:
            return redirect("/#account")
        return send_from_directory(BASE_DIR, "dashboard.html")

    @app.get("/admin")
    def admin_page():
        user = current_user()
        if not user or user["role"] != "admin":
            return redirect("/#account")
        return send_from_directory(BASE_DIR, "admin.html")

    @app.get("/uploads/<path:filename>")
    def uploaded_file(filename: str):
        return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

    @app.get("/<path:filename>")
    def static_files(filename: str):
        if filename not in {
            "style.css", "script.js", "dashboard.css", "dashboard.js",
            "admin.css", "admin.js"
        }:
            return jsonify(error="Not found"), 404
        return send_from_directory(BASE_DIR, filename)

    @app.get("/api/health")
    def health():
        return jsonify(status="ok")

    @app.post("/api/auth/register")
    def register():
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name", "")).strip()
        email = str(payload.get("email", "")).strip().lower()
        password = str(payload.get("password", ""))
        if not 2 <= len(name) <= 80:
            return jsonify(error="Name must contain 2 to 80 characters"), 400
        if "@" not in email or len(email) > 120:
            return jsonify(error="Please provide a valid email address"), 400
        if len(password) < 8:
            return jsonify(error="Password must contain at least 8 characters"), 400
        database = get_db()
        try:
            admin_email = os.environ.get("CAMPUSCONNECT_ADMIN_EMAIL", "").strip().lower()
            role = "admin" if admin_email and email == admin_email else "student"
            cursor = database.execute(
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, email, generate_password_hash(password), role, datetime.now(UTC).isoformat(timespec="seconds")),
            )
            database.commit()
        except sqlite3.IntegrityError:
            return jsonify(error="An account with this email already exists"), 409
        session.clear()
        session["user_id"] = cursor.lastrowid
        return jsonify(user=current_user()), 201

    @app.post("/api/auth/login")
    def login():
        payload = request.get_json(silent=True) or {}
        email = str(payload.get("email", "")).strip().lower()
        password = str(payload.get("password", ""))
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            return jsonify(error="Incorrect email or password"), 401
        session.clear()
        session["user_id"] = user["id"]
        return jsonify(user=serialize_user(user))

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return "", 204

    @app.get("/api/auth/me")
    def me():
        return jsonify(user=current_user())

    @app.get("/api/notifications")
    def notifications():
        user, error = require_user()
        if error:
            return error
        rows = get_db().execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
            (user["id"],),
        ).fetchall()
        return jsonify([serialize_notification(row) for row in rows])

    @app.patch("/api/notifications/<int:notification_id>")
    def read_notification(notification_id: int):
        user, error = require_user()
        if error:
            return error
        database = get_db()
        database.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notification_id, user["id"]))
        database.commit()
        return jsonify(status="read")

    @app.post("/api/chat")
    def chat():
        payload = request.get_json(silent=True) or {}
        message = str(payload.get("message", "")).strip()
        history = payload.get("history", [])
        if not 1 <= len(message) <= 500:
            return jsonify(error="Message must contain 1 to 500 characters"), 400
        if not isinstance(history, list):
            history = []

        database = get_db()
        counts = database.execute(
            """
            SELECT
                SUM(report_type = 'lost') AS lost_count,
                SUM(report_type = 'found') AS found_count,
                SUM(status = 'matched' AND report_type = 'lost') AS match_count,
                SUM(status = 'returned' AND report_type = 'lost') AS returned_count
            FROM items
            """
        ).fetchone()
        stats = {
            "lost": counts["lost_count"] or 0,
            "found": counts["found_count"] or 0,
            "matched": counts["match_count"] or 0,
            "returned": counts["returned_count"] or 0,
        }

        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            return jsonify(reply=local_chat_reply(message, stats), mode="local")

        try:
            reply = openai_chat_reply(api_key, message, history[-6:], stats)
            return jsonify(reply=reply, mode="ai")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
            return jsonify(reply=local_chat_reply(message, stats), mode="local")

    @app.get("/api/items")
    def list_items():
        user = current_user()
        if user and user["role"] == "admin":
            rows = get_db().execute("SELECT * FROM items ORDER BY created_at DESC, id DESC").fetchall()
        elif user:
            rows = get_db().execute(
                "SELECT * FROM items WHERE is_private = 0 OR user_id = ? ORDER BY created_at DESC, id DESC",
                (user["id"],),
            ).fetchall()
        else:
            rows = get_db().execute("SELECT * FROM items WHERE is_private = 0 ORDER BY created_at DESC, id DESC").fetchall()
        return jsonify([serialize_item(row) for row in rows])

    @app.post("/api/items")
    def create_item():
        user, auth_error = require_user()
        if auth_error:
            return auth_error
        raw_payload = request.form.to_dict() if request.content_type and "multipart/form-data" in request.content_type else request.get_json(silent=True)
        payload, error = validated_payload(raw_payload)
        if error:
            return jsonify(error=error), 400

        image_filename, image_error = save_uploaded_image(request.files.get("image"))
        if image_error:
            return jsonify(error=image_error), 400
        is_private = str((raw_payload or {}).get("isPrivate", "false")).lower() in {"true", "1", "on"}

        database = get_db()
        cursor = database.execute(
            """
            INSERT INTO items
                (item_name, category, location, event_date, description,
                 report_type, status, created_at, user_id, image_filename, is_private)
            VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?)
            """,
            (
                payload["itemName"], payload["category"], payload["location"],
                payload["eventDate"], payload["description"],
                payload["reportType"], datetime.now(UTC).isoformat(timespec="seconds"),
                user["id"], image_filename, int(is_private),
            ),
        )
        database.commit()
        row = database.execute("SELECT * FROM items WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return jsonify(serialize_item(row)), 201

    @app.put("/api/items/<int:item_id>")
    def update_item(item_id: int):
        user, auth_error = require_user()
        if auth_error:
            return auth_error
        database = get_db()
        current = database.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if current is None:
            return jsonify(error="Report not found"), 404
        if not can_manage_item(user, current):
            return jsonify(error="You can only edit your own reports"), 403

        raw_payload = request.form.to_dict() if request.content_type and "multipart/form-data" in request.content_type else request.get_json(silent=True)
        payload, error = validated_payload(raw_payload, current["report_type"])
        if error:
            return jsonify(error=error), 400

        image_filename = current["image_filename"]
        if request.files.get("image"):
            image_filename, image_error = save_uploaded_image(request.files.get("image"))
            if image_error:
                return jsonify(error=image_error), 400
        is_private = str((raw_payload or {}).get("isPrivate", current["is_private"])).lower() in {"true", "1", "on"}

        database.execute(
            """
            UPDATE items
            SET item_name = ?, category = ?, location = ?, event_date = ?, description = ?, image_filename = ?, is_private = ?
            WHERE id = ?
            """,
            (
                payload["itemName"], payload["category"], payload["location"],
                payload["eventDate"], payload["description"], image_filename, int(is_private), item_id,
            ),
        )
        database.commit()
        row = database.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return jsonify(serialize_item(row))

    @app.delete("/api/items/<int:item_id>")
    def delete_item(item_id: int):
        user, auth_error = require_user()
        if auth_error:
            return auth_error
        database = get_db()
        item = database.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            return jsonify(error="Report not found"), 404
        if not can_manage_item(user, item):
            return jsonify(error="You can only delete your own reports"), 403
        if item["matched_with"]:
            database.execute(
                "UPDATE items SET status = 'open', matched_with = NULL WHERE id = ?",
                (item["matched_with"],),
            )
        database.execute("DELETE FROM items WHERE id = ?", (item_id,))
        database.commit()
        return "", 204

    @app.get("/api/matches")
    def match_suggestions():
        database = get_db()
        user = current_user()
        privacy_sql = "" if user and user["role"] == "admin" else " AND (is_private = 0 OR user_id = ?)" if user else " AND is_private = 0"
        params = (user["id"],) if user and user["role"] != "admin" else ()
        lost_items = database.execute("SELECT * FROM items WHERE report_type = 'lost' AND status = 'open'" + privacy_sql, params).fetchall()
        found_items = database.execute("SELECT * FROM items WHERE report_type = 'found' AND status = 'open'" + privacy_sql, params).fetchall()
        suggestions = []
        for lost_item in lost_items:
            for found_item in found_items:
                match = calculate_match(lost_item, found_item)
                if match["score"] >= 50:
                    suggestions.append(
                        {
                            "lostItem": serialize_item(lost_item),
                            "foundItem": serialize_item(found_item),
                            **match,
                        }
                    )
        suggestions.sort(key=lambda suggestion: suggestion["score"], reverse=True)
        return jsonify(suggestions)

    @app.post("/api/matches")
    def confirm_match():
        user, auth_error = require_user()
        if auth_error:
            return auth_error
        payload = request.get_json(silent=True) or {}
        lost_id = payload.get("lostId")
        found_id = payload.get("foundId")
        if not isinstance(lost_id, int) or not isinstance(found_id, int):
            return jsonify(error="Valid lost and found report IDs are required"), 400

        database = get_db()
        lost_item = database.execute("SELECT * FROM items WHERE id = ?", (lost_id,)).fetchone()
        found_item = database.execute("SELECT * FROM items WHERE id = ?", (found_id,)).fetchone()
        if lost_item is None or found_item is None:
            return jsonify(error="One or both reports were not found"), 404
        if lost_item["report_type"] != "lost" or found_item["report_type"] != "found":
            return jsonify(error="The selected reports have invalid types"), 400
        if lost_item["status"] != "open" or found_item["status"] != "open":
            return jsonify(error="Only open reports can be matched"), 409
        if calculate_match(lost_item, found_item)["score"] < 50:
            return jsonify(error="These reports do not meet the matching threshold"), 400
        if not (can_manage_item(user, lost_item) or can_manage_item(user, found_item)):
            return jsonify(error="You can only confirm matches involving your report"), 403

        database.execute(
            "UPDATE items SET status = 'matched', matched_with = ? WHERE id = ?",
            (found_id, lost_id),
        )
        database.execute(
            "UPDATE items SET status = 'matched', matched_with = ? WHERE id = ?",
            (lost_id, found_id),
        )
        database.commit()
        notify_item_owners(database, [lost_item, found_item], "match", "A smart match was confirmed for your report.")
        database.commit()
        return jsonify(status="matched")

    @app.patch("/api/items/<int:item_id>/status")
    def update_status(item_id: int):
        user, auth_error = require_user()
        if auth_error:
            return auth_error
        requested_status = (request.get_json(silent=True) or {}).get("status")
        if requested_status not in {"open", "returned"}:
            return jsonify(error="Status must be open or returned"), 400

        database = get_db()
        item = database.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            return jsonify(error="Report not found"), 404
        if not can_manage_item(user, item):
            return jsonify(error="You can only update your own reports"), 403

        partner_id = item["matched_with"]
        if requested_status == "returned" and item["status"] != "matched":
            return jsonify(error="Only matched reports can be marked returned"), 409

        database.execute(
            "UPDATE items SET status = ?, matched_with = ? WHERE id = ?",
            (requested_status, partner_id if requested_status == "returned" else None, item_id),
        )
        if partner_id:
            database.execute(
                "UPDATE items SET status = ?, matched_with = ? WHERE id = ?",
                (requested_status, item_id if requested_status == "returned" else None, partner_id),
            )
        database.commit()
        return jsonify(status=requested_status)

    @app.get("/api/admin/overview")
    def admin_overview():
        user, auth_error = require_admin()
        if auth_error:
            return auth_error
        database = get_db()
        users = database.execute("SELECT id, name, email, role, created_at FROM users ORDER BY created_at DESC").fetchall()
        items = database.execute("SELECT * FROM items ORDER BY created_at DESC").fetchall()
        return jsonify(
            users=[dict(row) for row in users],
            items=[serialize_item(row) for row in items],
            statistics={
                "users": len(users),
                "reports": len(items),
                "returned": sum(item["status"] == "returned" for item in items),
                "private": sum(bool(item["is_private"]) for item in items),
            },
        )

    @app.patch("/api/admin/users/<int:user_id>/role")
    def admin_update_role(user_id: int):
        _user, auth_error = require_admin()
        if auth_error:
            return auth_error
        role = (request.get_json(silent=True) or {}).get("role")
        if role not in {"student", "admin"}:
            return jsonify(error="Role must be student or admin"), 400
        database = get_db()
        database.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        database.commit()
        return jsonify(status="updated")

    with app.app_context():
        init_db()

    return app


def get_db() -> sqlite3.Connection:
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE"])
        g.database.row_factory = sqlite3.Row
        g.database.execute("PRAGMA foreign_keys = ON")
    return g.database


def init_db() -> None:
    connection = sqlite3.connect(current_app.config["DATABASE"])
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name TEXT NOT NULL,
            category TEXT NOT NULL,
            location TEXT NOT NULL,
            event_date TEXT NOT NULL,
            description TEXT NOT NULL,
            report_type TEXT NOT NULL CHECK (report_type IN ('lost', 'found')),
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'matched', 'returned')),
            matched_with INTEGER REFERENCES items(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(items)").fetchall()}
    migrations = {
        "user_id": "ALTER TABLE items ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE SET NULL",
        "image_filename": "ALTER TABLE items ADD COLUMN image_filename TEXT",
        "image_hash": "ALTER TABLE items ADD COLUMN image_hash TEXT",
        "is_private": "ALTER TABLE items ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0",
    }
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'admin')),
            created_at TEXT NOT NULL
        )
        """
    )
    for name, statement in migrations.items():
        if name not in columns:
            connection.execute(statement)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute("CREATE INDEX IF NOT EXISTS idx_items_type_status ON items(report_type, status)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_items_user ON items(user_id)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read)")
    connection.execute("PRAGMA optimize")
    connection.commit()
    connection.close()


def validated_payload(payload: dict | None, forced_type: str | None = None):
    if not isinstance(payload, dict):
        return None, "A JSON request body is required"
    values = {
        key: str(payload.get(key, "")).strip()
        for key in ("itemName", "category", "location", "eventDate", "description", "reportType")
    }
    if forced_type:
        values["reportType"] = forced_type
    if not 2 <= len(values["itemName"]) <= 80:
        return None, "Item name must contain 2 to 80 characters"
    if values["category"] not in CATEGORIES:
        return None, "Please select a valid category"
    if not 2 <= len(values["location"]) <= 100:
        return None, "Location must contain 2 to 100 characters"
    if not 10 <= len(values["description"]) <= 500:
        return None, "Description must contain 10 to 500 characters"
    if values["reportType"] not in REPORT_TYPES:
        return None, "Report type must be lost or found"
    try:
        event_date = date.fromisoformat(values["eventDate"])
    except ValueError:
        return None, "Please provide a valid date"
    if event_date > date.today():
        return None, "The report date cannot be in the future"
    return values, None


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        session.clear()
        return None
    return serialize_user(row)


def serialize_user(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


def require_user():
    user = current_user()
    if user is None:
        return None, (jsonify(error="Please sign in to continue"), 401)
    return user, None


def require_admin():
    user, error = require_user()
    if error:
        return None, error
    if user["role"] != "admin":
        return None, (jsonify(error="Administrator access is required"), 403)
    return user, None


def can_manage_item(user: dict, item: sqlite3.Row) -> bool:
    return user["role"] == "admin" or item["user_id"] == user["id"]


def serialize_notification(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "kind": row["kind"], "message": row["message"],
        "isRead": bool(row["is_read"]), "createdAt": row["created_at"],
    }


def serialize_item(row: sqlite3.Row) -> dict:
    user = current_user()
    return {
        "id": row["id"],
        "itemName": row["item_name"],
        "category": row["category"],
        "location": row["location"],
        "eventDate": row["event_date"],
        "description": row["description"],
        "reportType": row["report_type"],
        "status": row["status"],
        "matchedWith": row["matched_with"],
        "createdAt": row["created_at"],
        "imageUrl": f"/uploads/{row['image_filename']}" if row["image_filename"] else None,
        "isPrivate": bool(row["is_private"]),
        "isOwner": bool(user and (user["role"] == "admin" or row["user_id"] == user["id"])),
    }


def save_uploaded_image(upload):
    if not upload or not upload.filename:
        return None, None
    filename = secure_filename(upload.filename)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ALLOWED_IMAGES:
        return None, "Images must be PNG, JPG, JPEG, or WebP"
    stored_name = f"{secrets.token_hex(12)}.{extension}"
    target = Path(current_app.config["UPLOAD_FOLDER"]) / stored_name
    try:
        upload.save(target)
        with Image.open(target) as image:
            image.verify()
    except Exception:
        target.unlink(missing_ok=True)
        return None, "The uploaded file is not a valid image"
    return stored_name, None


def perceptual_hash(filename: str | None) -> str | None:
    if not filename:
        return None
    try:
        with Image.open(Path(current_app.config["UPLOAD_FOLDER"]) / filename) as image:
            pixels = list(image.convert("L").resize((8, 8)).getdata())
        average = sum(pixels) / len(pixels)
        return "".join("1" if pixel >= average else "0" for pixel in pixels)
    except Exception:
        return None


def visual_similarity(first: str | None, second: str | None) -> int:
    hash_a, hash_b = perceptual_hash(first), perceptual_hash(second)
    if not hash_a or not hash_b:
        return 0
    return round(100 * sum(a == b for a, b in zip(hash_a, hash_b)) / len(hash_a))


def calculate_match(lost_item: sqlite3.Row, found_item: sqlite3.Row) -> dict:
    score = 0
    reasons = []
    lost_name = lost_item["item_name"].strip().lower()
    found_name = found_item["item_name"].strip().lower()
    lost_location = lost_item["location"].strip().lower()
    found_location = found_item["location"].strip().lower()

    if lost_item["category"] == found_item["category"]:
        score += 40
        reasons.append("same category")
    if lost_name in found_name or found_name in lost_name:
        score += 30
        reasons.append("similar item name")
    if lost_location == found_location or lost_location in found_location or found_location in lost_location:
        score += 20
        reasons.append("similar location")
    lost_date = date.fromisoformat(lost_item["event_date"])
    found_date = date.fromisoformat(found_item["event_date"])
    if abs((lost_date - found_date).days) <= 7:
        score += 10
        reasons.append("dates within 7 days")
    similarity = visual_similarity(lost_item["image_filename"], found_item["image_filename"])
    if similarity >= 75:
        score = min(100, score + 20)
        reasons.append(f"images look {similarity}% similar")
    return {"score": score, "reasons": reasons}


def notify_item_owners(database, items, kind: str, message: str) -> None:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    notified = set()
    for item in items:
        user_id = item["user_id"]
        if not user_id or user_id in notified:
            continue
        notified.add(user_id)
        database.execute(
            "INSERT INTO notifications (user_id, kind, message, created_at) VALUES (?, ?, ?, ?)",
            (user_id, kind, message, now),
        )
        user = database.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
        if user:
            send_optional_email(user["email"], "CampusConnect update", message)


def send_optional_email(recipient: str, subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST", "").strip()
    sender = os.environ.get("SMTP_FROM", "").strip()
    if not host or not sender:
        return
    email = EmailMessage()
    email["From"], email["To"], email["Subject"] = sender, recipient, subject
    email.set_content(body)
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.starttls()
            username, password = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
            if username and password:
                smtp.login(username, password)
            smtp.send_message(email)
    except (OSError, smtplib.SMTPException, ValueError):
        current_app.logger.warning("Optional notification email could not be sent")


def local_chat_reply(message: str, stats: dict) -> str:
    question = message.lower()
    words = set(question.replace("?", "").replace("!", "").replace(",", "").split())
    if words.intersection({"hello", "hi", "hey"}):
        return "Hi! I’m the CampusConnect assistant. Ask me how to report, search, match, edit, or return an item."
    if "lost" in question and any(word in question for word in ("report", "submit", "add")):
        return "Select Report Lost Item, add the name, category, last location, date and a useful description, then submit the form."
    if "found" in question and any(word in question for word in ("report", "submit", "add")):
        return "Select Report Found Item, describe what you found, choose its category, location and date, then submit the report."
    if any(word in question for word in ("match", "matching", "score")):
        return "Matches use category, similar names, location and dates. Suggestions scoring 50% or more appear in Match Suggestions for confirmation."
    if any(word in question for word in ("search", "filter", "find")):
        return "Use Search Reports under Recent Reports. You can also filter by category, lost/found type and status."
    if any(word in question for word in ("edit", "change", "update")):
        return "Choose Edit on the report card, update the form, and select Update Report."
    if any(word in question for word in ("delete", "remove")):
        return "Choose Delete on the report card and confirm it in the centered dialog. Deletion cannot be undone."
    if any(word in question for word in ("return", "returned", "owner")):
        return "After confirming a match, use Mark Returned on either matched report. CampusConnect updates both sides of the match."
    if any(word in question for word in ("stat", "how many", "count")):
        return f"CampusConnect currently has {stats['lost']} lost reports, {stats['found']} found reports, {stats['matched']} confirmed matches and {stats['returned']} returned items."
    return "I can help with reporting lost or found items, searching, match suggestions, editing, deleting, and marking items returned. What would you like to do?"


def openai_chat_reply(api_key: str, message: str, history: list, stats: dict) -> str:
    safe_history = []
    for entry in history:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        content = str(entry.get("content", ""))[:500]
        if role in {"user", "assistant"} and content:
            safe_history.append({"role": role, "content": content})

    instructions = (
        "You are CampusConnect Assistant, a concise support chatbot for a university lost-and-found web app. "
        "Help users report, search, edit, match, and return items. Never claim you performed an action. "
        "Never reveal private data, request passwords, or decide item ownership. Keep replies under 100 words. "
        f"Current aggregate statistics: {stats}."
    )
    body = json.dumps({
        "model": os.environ.get("OPENAI_MODEL", "gpt-5.6-terra"),
        "instructions": instructions,
        "input": [*safe_history, {"role": "user", "content": message}],
        "max_output_tokens": 220,
        "store": False,
    }).encode("utf-8")
    api_request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(api_request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    output_text = str(data.get("output_text", "")).strip()
    if not output_text:
        raise ValueError("Empty model response")
    return output_text


app = create_app()


if __name__ == "__main__":
    app.run(debug=False)
