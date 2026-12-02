"""Ghi lịch sử vào Supabase. Ghi lỗi chỉ được cảnh báo, không làm hỏng việc điều khiển."""
import logging
from datetime import datetime, timedelta, timezone

from .db import in_list
from .services import call_esp8266 as esp

log = logging.getLogger(__name__)
SENSOR_INTERVAL = timedelta(minutes=5)


def now():
    return datetime.now(timezone.utc).isoformat()


class Recorder:
    def __init__(self, db):
        self.db = db

    def _safe(self, action, default=None):
        if not self.db:
            return default
        try:
            return action()
        except Exception:
            log.exception("Không ghi/đọc được Supabase")
            return default

    def add(self, table, row):
        rows = self._safe(lambda: self.db.insert(table, row))
        return rows[0] if rows else None

    def states(self, ids):
        if not ids:
            return {}
        rows = self._safe(lambda: self.db.select(
            "device_states", {"select": "device_id,is_on", "device_id": in_list(ids)}))
        if rows is None:
            return None  # không đọc được CSDL
        return {r["device_id"]: r["is_on"] for r in rows}

    # ---------- Điều khiển ----------
    def control(self, led, action, source, username, message_id=None, llm_done_at=None, received_at=None):
        """Điều khiển MỘT thiết bị, ghi command_logs và device_events."""
        received_at = received_at or now()
        before = (self.states([led]) or {}).get(led) if action == "toggle" else None
        sent_at = now()
        result = esp.light_control(status=action, led=led)
        done_at = now()
        ok = not result["content"].startswith("Lỗi")

        command = self.add("command_logs", {
            "username": username, "device_id": led, "source": source, "message_id": message_id,
            "function_name": "light_control", "arguments": {"status": action, "led": led},
            "verdict": "allowed", "success": ok,
            "error_message": None if ok else result["content"],
            "received_at": received_at, "llm_done_at": llm_done_at,
            "sent_at": sent_at, "done_at": done_at})

        if ok and self.db:
            is_on = action == "on"
            if action == "toggle":
                # Ưu tiên trạng thái thật từ ESP; không đọc được thì đảo trạng thái đã lưu.
                value = esp.get_status().get(f"led{led}")
                is_on = value == "ON" if value in ("ON", "OFF") else not before
            self.add("device_events", {
                "device_id": led, "is_on": is_on, "source": source, "username": username,
                "command_id": command["id"] if command else None, "occurred_at": done_at})
        return result

    def rejected(self, source, username, verdict, args, message, device_id=None,
                 message_id=None, function_name="light_control"):
        """Lệnh bị chặn: thiếu quyền (denied) hoặc không hợp lệ (invalid)."""
        self.add("command_logs", {
            "username": username, "device_id": device_id, "source": source,
            "message_id": message_id, "function_name": function_name, "arguments": args,
            "verdict": verdict, "success": False, "error_message": message})

    def sync_status(self, status, ids):
        """Trạng thái trên ESP khác CSDL (công tắc tay, mất điện...) thì ghi sự kiện."""
        if not self.db:
            return
        saved = self.states(ids)
        if saved is None:
            return
        for led in ids:
            value = status.get(f"led{led}")
            if value not in ("ON", "OFF"):
                continue
            is_on = value == "ON"
            if saved.get(led, False) != is_on:
                self.add("device_events", {"device_id": led, "is_on": is_on, "source": "system"})

    # ---------- Cảm biến ----------
    def sensor(self, data):
        """Lưu tối đa 5 phút một mẫu, và chỉ khi trang Nhiệt độ - Độ ẩm đang bật thu dữ liệu."""
        if not self.db or data.get("temperature") is None:
            return
        settings = self._safe(lambda: self.db.select(
            "sensor_settings", {"select": "enabled", "id": "eq.1"}))
        if not settings or not settings[0]["enabled"]:
            return   # tắt, chưa có cài đặt hoặc không đọc được: không lưu
        last = self._safe(lambda: self.db.select(
            "sensor_readings", {"select": "recorded_at", "order": "recorded_at.desc", "limit": "1"}))
        if last is None:
            return
        if last:
            previous = datetime.fromisoformat(last[0]["recorded_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - previous < SENSOR_INTERVAL:
                return
        self.add("sensor_readings", {"temperature": data.get("temperature"),
                                     "humidity": data.get("humidity")})

    # ---------- Hội thoại ----------
    def chat_session(self, username, session_id, title):
        if session_id:
            return session_id
        row = self.add("chat_sessions", {"username": username, "title": title[:80]})
        return row["id"] if row else None

    def history(self, session_id, before_id, limit=8, max_age_hours=2, max_chars=800):
        """Các tin nhắn gần nhất của phiên chat (cũ trước, mới sau), để AI hiểu câu hỏi nối tiếp."""
        if not self.db or not session_id or not before_id:
            return []
        since = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat()
        rows = self._safe(lambda: self.db.select("chat_messages", {
            "select": "id,role,content", "session_id": f"eq.{session_id}",
            "role": "in.(user,assistant)", "id": f"lt.{before_id}", "created_at": f"gte.{since}",
            "order": "id.desc", "limit": str(limit)})) or []
        return [{"role": r["role"], "content": (r["content"] or "")[:max_chars]}
                for r in reversed(rows) if r.get("content")]

    def message(self, session_id, role, content, input_type="text", usage=None):
        if not session_id:
            return None
        usage = usage or {}
        row = self.add("chat_messages", {
            "session_id": session_id, "role": role, "content": content, "input_type": input_type,
            "model": usage.get("model"), "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens")})
        return row["id"] if row else None
