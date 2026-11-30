"""Danh sách thiết bị: lấy từ bảng devices trên Supabase.
Chưa kết nối Supabase (hoặc lỗi) thì dùng danh sách mặc định bên dưới."""
import logging

from flask import current_app, g, has_app_context

DEVICES = [
    {"id": "1", "name": "Đèn 1", "type": "light", "icon": "bi-lightbulb"},
    {"id": "2", "name": "Đèn 2", "type": "light", "icon": "bi-lightbulb"},
    {"id": "3", "name": "Đèn 3", "type": "light", "icon": "bi-lightbulb"},
    {"id": "4", "name": "Đèn 4", "type": "light", "icon": "bi-lightbulb"},
]
ICONS = {"light": "bi-lightbulb", "fan": "bi-fan", "other": "bi-plug"}


def list_devices():
    """Các thiết bị đang sử dụng."""
    if not has_app_context():
        return DEVICES
    if "devices" not in g:
        g.devices = DEVICES
        db = current_app.config.get("DB")
        if db:
            try:
                rows = db.select("devices", {"select": "id,name,type,is_active", "order": "id"})
                if rows:
                    g.devices = [{**r, "icon": ICONS.get(r["type"], "bi-plug")}
                                 for r in rows if r["is_active"]]
            except Exception:
                logging.getLogger(__name__).exception("Không đọc được bảng devices")
    return g.devices


def device_ids():
    return [d["id"] for d in list_devices()]
