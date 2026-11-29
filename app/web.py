import base64
import logging
import os
import secrets
from datetime import timedelta

import openai
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

from setup import OPENAI_API_KEY
from .auth import security as sec
from .auth.store import create_store
from .bot import generate_Content
from .devices import DEVICE_IDS, DEVICES
from .services.call_esp8266 import get_sensor_data, get_status, light_control

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def create_app(store=None):
    app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"),
                static_folder=os.path.join(ROOT, "static"))
    app.logger.setLevel(logging.INFO)

    secret = os.getenv("SECRET_KEY")
    if not secret:
        app.logger.warning("Chưa đặt SECRET_KEY: phiên đăng nhập sẽ mất khi khởi động lại.")
        secret = secrets.token_hex(32)
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.getenv("VERCEL")),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    store = store or create_store()
    readonly = getattr(store, "readonly", False)
    READONLY_MSG = "Chế độ tạm: chưa kết nối Supabase nên không lưu được tài khoản."

    @app.before_request
    def load_user():
        g.user = None
        if request.endpoint == "static":
            return
        sec.bootstrap_admin(store)
        username = session.get("username")
        if username:
            user = store.get(username)
            if user and user["active"] and session.get("stamp") == sec.session_stamp(user):
                g.user = user
            else:
                session.clear()
        sec.check_csrf()

    @app.context_processor
    def inject():
        return {"user": g.get("user"), "csrf_token": sec.csrf_token,
                "devices": DEVICES, "roles": sec.ROLES,
                "allowed": sec.allowed_devices(g.get("user"))}

    # ---------- Đăng nhập ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            user = store.get(username) if sec.USERNAME_RE.match(username) else None
            if sec.verify_password(user, request.form.get("password", "")) and user["active"]:
                session.clear()
                session.permanent = True
                session["username"] = username
                session["stamp"] = sec.session_stamp(user)
                return redirect(url_for("dashboard"))
            error = "Sai tên đăng nhập, mật khẩu hoặc tài khoản đã bị khóa."
        return render_template("login.html", error=error, no_users=not store.all(),
                               no_secret=readonly and not os.getenv("SECRET_KEY"))

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ---------- Trang ----------
    @app.route("/")
    @sec.login_required
    def home():
        return render_template("home.html")

    @app.route("/introduction")
    @sec.login_required
    def dashboard():
        return render_template("introduction.html")

    # ---------- Phân quyền ----------
    @app.route("/permissions")
    @sec.admin_required
    def permissions():
        return render_template("permissions.html", users=store.all(), readonly=readonly)

    @app.route("/permissions/create", methods=["POST"])
    @sec.admin_required
    def create_user():
        if readonly:
            flash(READONLY_MSG, "error")
            return redirect(url_for("permissions"))
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not sec.USERNAME_RE.match(username):
            flash("Tên đăng nhập gồm 3–32 ký tự: a-z, 0-9, dấu _ . -", "error")
        elif len(password) < sec.MIN_PASSWORD:
            flash(f"Mật khẩu cần ít nhất {sec.MIN_PASSWORD} ký tự.", "error")
        elif store.get(username):
            flash("Tên đăng nhập đã tồn tại.", "error")
        else:
            store.put(sec.new_user(username, password, request.form.get("role"),
                                   request.form.getlist("devices")))
            flash(f"Đã tạo tài khoản {username}.", "ok")
        return redirect(url_for("permissions"))

    @app.route("/permissions/<username>", methods=["POST"])
    @sec.admin_required
    def update_user(username):
        if readonly:
            flash(READONLY_MSG, "error")
            return redirect(url_for("permissions"))
        target = store.get(username) or abort(404)
        is_self = username == g.user["username"]

        if request.form.get("action") == "delete":
            if is_self:
                flash("Không thể xóa tài khoản đang đăng nhập.", "error")
            else:
                store.delete(username)
                flash(f"Đã xóa {username}.", "ok")
            return redirect(url_for("permissions"))

        password = request.form.get("password", "")
        if password and len(password) < sec.MIN_PASSWORD:
            flash(f"Mật khẩu mới cần ít nhất {sec.MIN_PASSWORD} ký tự.", "error")
            return redirect(url_for("permissions"))

        # Không cho tự hạ quyền hoặc tự khóa, để luôn còn một quản trị viên.
        if not is_self:
            role = request.form.get("role")
            target["role"] = role if role in sec.ROLES else "member"
            target["active"] = request.form.get("active") == "on"
        if target["role"] != "admin":
            chosen = request.form.getlist("devices")
            target["devices"] = [d for d in DEVICE_IDS if d in chosen]
        if password:
            target["password_hash"] = sec.new_user(username, password)["password_hash"]
        store.put(target)
        if is_self and password:
            session["stamp"] = sec.session_stamp(target)
        flash(f"Đã lưu quyền của {username}.", "ok")
        return redirect(url_for("permissions"))

    # ---------- Thiết bị ----------
    def device_reply(result):
        ok = not result["content"].startswith("Lỗi")
        return jsonify({"message": result["content"]}), 200 if ok else 502

    @app.route("/toggle_led<led>", methods=["POST"])
    @sec.login_required
    def toggle_led(led):
        if led not in DEVICE_IDS:
            abort(404)
        if led not in sec.allowed_devices(g.user):
            return jsonify({"message": f"Bạn không có quyền điều khiển đèn {led}."}), 403
        return device_reply(light_control(status="toggle", led=led))

    @app.route("/control_all", methods=["POST"])
    @sec.login_required
    def control_all():
        action = "on" if request.args.get("action") == "on" else "off"
        leds = sec.allowed_devices(g.user)
        if not leds:
            return jsonify({"message": "Bạn không có quyền điều khiển thiết bị nào."}), 403
        for led in leds:
            result = light_control(status=action, led=led)
            if result["content"].startswith("Lỗi"):
                break
        return device_reply(result)

    @app.route("/get_status")
    @sec.login_required
    def device_status():
        return jsonify(get_status())

    @app.route("/esp_sensor")
    @sec.login_required
    def esp_sensor():
        sensor = get_sensor_data()
        return jsonify({"temperature": sensor.get("temperature"),
                        "humidity": sensor.get("humidity"),
                        "message": sensor.get("content")})

    # ---------- Trợ lý AI ----------
    @app.route("/bot", methods=["POST"])
    @sec.login_required
    def bot():
        req = request.get_json(silent=True) or {}
        response = generate_Content(prompt=req.get("message"),
                                    attchment=req.get("attchment"),
                                    allowed=sec.allowed_devices(g.user))
        return jsonify({"model": response})

    @app.route("/tts", methods=["POST"])
    @sec.login_required
    def tts():
        text = (request.get_json(silent=True) or {}).get("text", "").strip()
        if not text:
            return jsonify({"error": "Text is required"}), 400
        try:
            client = openai.OpenAI(api_key=OPENAI_API_KEY)
            audio = client.audio.speech.create(model="gpt-4o-mini-tts", voice="alloy",
                                               response_format="mp3", input=text)
            return jsonify({"audio": base64.b64encode(audio.read()).decode()})
        except Exception:
            app.logger.exception("TTS generation failed")
            return jsonify({"error": "Không tạo được giọng nói."}), 500

    return app
