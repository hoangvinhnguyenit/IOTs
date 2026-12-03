import hmac
import os
import re
import secrets
from functools import wraps

from flask import abort, g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..devices import device_ids

ROLES = {"admin": "Quản trị viên", "member": "Thành viên"}
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
MIN_PASSWORD = 8

# Chức năng web có thể cấp: mã -> (tên, route của trang). Trang Phân quyền chỉ dành cho admin.
FEATURES = {
    "dashboard": ("Bảng điều khiển", "dashboard"),
    "assistant": ("Trợ lý AI", "home"),
    "energy": ("Thống kê điện", "energy"),
    "climate": ("Nhiệt độ, độ ẩm", "climate"),
    "history": ("Lịch sử", "history"),
    "chats": ("Lịch sử chat", "chats"),
    "schedules": ("Hẹn giờ", "schedules"),
    "devices": ("Thiết bị", "device_list"),
}
DEFAULT_FEATURES = ["dashboard", "assistant", "energy", "climate", "history", "chats"]


def new_user(username, password, role="member", devices=()):
    return {
        "username": username,
        "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
        "role": role if role in ROLES else "member",
        "devices": [d for d in device_ids() if d in devices],
        "active": True,
    }


def verify_password(user, password):
    return bool(user) and check_password_hash(user["password_hash"], password)


def bootstrap_admin(store):
    """Tạo tài khoản quản trị đầu tiên từ biến môi trường (chỉ khi chưa có ai)."""
    password = os.getenv("ADMIN_PASSWORD", "")
    if len(password) < MIN_PASSWORD or store.all():
        return
    username = os.getenv("ADMIN_USERNAME", "admin").strip().lower()
    store.put(new_user(username, password, "admin"))


def allowed_devices(user):
    if not user or not user.get("active"):
        return []
    if user["role"] == "admin":
        return device_ids()
    return [d for d in device_ids() if d in user.get("devices", [])]


def allowed_features(user):
    if not user or not user.get("active"):
        return []
    if user["role"] == "admin":
        return list(FEATURES)
    chosen = user.get("features")
    if chosen is None:  # tài khoản cũ, chưa phân quyền chức năng
        chosen = DEFAULT_FEATURES
    return [f for f in FEATURES if f in chosen]


def landing_endpoint(user):
    features = allowed_features(user)
    return FEATURES[features[0]][1] if features else None


def feature_required(feature):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if feature not in allowed_features(g.user):
                message = "Bạn không có quyền dùng chức năng này."
                if request.headers.get("X-Requested-With") or request.is_json:
                    return jsonify({"message": message}), 403
                abort(403, message)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def session_stamp(user):
    # Đổi mật khẩu thì phiên đăng nhập cũ hết hiệu lực.
    return user["password_hash"][-16:]


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    if not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()) or not sent:
        abort(400, "Phiên làm việc không hợp lệ, hãy tải lại trang.")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            if request.method == "GET" and not request.headers.get("X-Requested-With"):
                return redirect(url_for("login"))
            return jsonify({"message": "Bạn cần đăng nhập."}), 401
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403, "Chỉ quản trị viên được truy cập trang này.")
        return view(*args, **kwargs)
    return wrapper
