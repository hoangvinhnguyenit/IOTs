"""Truy cập Supabase qua REST (chỉ dùng ở server, bằng khóa bí mật)."""
import os

import requests


def config():
    """Trả về (url, key) hoặc None nếu chưa cấu hình."""
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_SECRET_KEY") or "").strip()
    if url.endswith("/rest/v1"):
        url = url[:-len("/rest/v1")]
    return (url, key) if url and key else None


def auth_headers(key):
    # Khóa mới (sb_secret_...) chỉ gửi qua apikey; khóa service_role cũ (JWT) gửi cả hai.
    if key.startswith("sb_"):
        return {"apikey": key}
    return {"apikey": key, "Authorization": f"Bearer {key}"}


class Database:
    def __init__(self, url, key):
        self.base = url + "/rest/v1/"
        self.session = requests.Session()
        self.session.headers.update(auth_headers(key))

    def _request(self, method, table, **kwargs):
        res = self.session.request(method, self.base + table, timeout=8, **kwargs)
        res.raise_for_status()
        return res

    def select(self, table, params=None):
        return self._request("GET", table, params=params or {"select": "*"}).json()

    def insert(self, table, row):
        return self._request("POST", table, json=row,
                             headers={"Prefer": "return=representation"}).json()

    def update(self, table, params, values, returning=False):
        """Sửa các dòng khớp params. returning=True: trả về các dòng đã sửa (để biết có sửa được không)."""
        headers = {"Prefer": "return=representation"} if returning else None
        res = self._request("PATCH", table, params=params, json=values, headers=headers)
        return res.json() if returning else None

    def delete(self, table, params):
        """Xóa các dòng khớp params và trả về số dòng đã xóa. Bắt buộc có điều kiện lọc."""
        if not params:
            raise ValueError("Xóa phải có điều kiện lọc")
        return len(self._request("DELETE", table, params=params,
                                 headers={"Prefer": "return=representation"}).json())


def create_db():
    cfg = config()
    return Database(*cfg) if cfg else None


def in_list(values):
    """Bộ lọc PostgREST: in.("a","b")."""
    quoted = ",".join('"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"' for v in values)
    return f"in.({quoted})"
