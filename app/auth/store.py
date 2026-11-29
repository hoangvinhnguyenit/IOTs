"""Lưu tài khoản và quyền.

- Có SUPABASE_URL + SUPABASE_SERVICE_KEY: lưu trên Supabase (bảng app_users).
- Không có: lưu vào file JSON (chỉ phù hợp chạy máy cá nhân hoặc Docker,
  vì Vercel không cho ghi file lâu dài).
"""
import hashlib
import json
import os
import threading

import requests


class JsonStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def _save(self, users):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(users, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def all(self):
        return sorted(self._load().values(), key=lambda u: u["username"])

    def get(self, username):
        return self._load().get(username)

    def put(self, user):
        with self.lock:
            users = self._load()
            users[user["username"]] = user
            self._save(users)

    def delete(self, username):
        with self.lock:
            users = self._load()
            users.pop(username, None)
            self._save(users)


class SupabaseStore:
    def __init__(self, url, key):
        self.url = url.rstrip("/") + "/rest/v1/app_users"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    def _request(self, method, params=None, **kwargs):
        headers = {**self.headers, **kwargs.pop("headers", {})}
        res = requests.request(method, self.url, params=params, headers=headers,
                               timeout=8, **kwargs)
        res.raise_for_status()
        return res

    def all(self):
        return self._request("GET", {"select": "*", "order": "username"}).json()

    def get(self, username):
        rows = self._request("GET", {"select": "*", "username": f"eq.{username}"}).json()
        return rows[0] if rows else None

    def put(self, user):
        self._request("POST", {"on_conflict": "username"}, json=user,
                      headers={"Prefer": "resolution=merge-duplicates"})

    def delete(self, username):
        self._request("DELETE", {"username": f"eq.{username}"})


class EnvAdminStore:
    """Chế độ tạm trên Vercel khi chưa có Supabase: chỉ một tài khoản quản trị
    lấy từ biến môi trường, không lưu được thay đổi."""

    readonly = True

    def __init__(self):
        self.user = None
        password = os.getenv("ADMIN_PASSWORD", "")
        if len(password) < 8:
            return
        username = os.getenv("ADMIN_USERNAME", "admin").strip().lower()
        # Muối cố định để mọi máy chủ Vercel tạo cùng một mã băm (giữ được đăng nhập).
        salt = hashlib.sha256(f"{os.getenv('SECRET_KEY', '')}:{username}".encode()).hexdigest()[:16]
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600000).hex()
        self.user = {"username": username, "role": "admin", "devices": [], "active": True,
                     "password_hash": f"pbkdf2:sha256:600000${salt}${digest}"}

    def all(self):
        return [dict(self.user)] if self.user else []

    def get(self, username):
        if self.user and username == self.user["username"]:
            return dict(self.user)
        return None


def create_store():
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_KEY")
    if url and key:
        return SupabaseStore(url, key)
    if os.getenv("VERCEL"):
        return EnvAdminStore()
    default = os.path.join(os.path.dirname(__file__), "..", "..", "data", "users.json")
    return JsonStore(os.getenv("USERS_FILE", os.path.abspath(default)))
