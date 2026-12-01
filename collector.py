"""Bộ thu nhiệt độ, độ ẩm định kỳ.

Chạy trên máy luôn bật, CÙNG MẠNG với ESP32:   python collector.py
Bật/tắt và chọn chu kỳ ở trang "Nhiệt độ, độ ẩm" trên web.
Cần trong .env: SUPABASE_URL, SUPABASE_SERVICE_KEY, ESP8266_HOST."""
import logging
import math
import time
from datetime import datetime, timezone

try:
    from dotenv import load_dotenv
    load_dotenv()   # phải nạp trước khi đọc ESP8266_HOST
except ImportError:
    pass

from app.db import create_db
from app.services.call_esp8266 import get_sensor_data

CHECK_EVERY = 15   # giây: đọc lại cài đặt và báo còn chạy
log = logging.getLogger("collector")


def number(value, low, high):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and low <= value <= high else None


def tick(db, state, read=get_sensor_data, clock=time.monotonic):
    """Một vòng: đọc cài đặt, đến hạn thì lấy một mẫu."""
    rows = db.select("sensor_settings", {"select": "enabled,interval_minutes", "id": "eq.1"})
    if not rows:
        raise RuntimeError("Chưa có cài đặt: hãy chạy supabase/003_climate.sql")
    settings, report = rows[0], {"last_seen_at": datetime.now(timezone.utc).isoformat()}
    if not settings["enabled"]:
        state["last"] = None
    elif state.get("last") is None or clock() - state["last"] >= settings["interval_minutes"] * 60:
        state["last"] = clock()
        data = read()
        temperature = number(data.get("temperature"), -40, 85)
        humidity = number(data.get("humidity"), 0, 100)
        if temperature is None and humidity is None:
            report["last_error"] = str(data.get("content") or "Giá trị cảm biến không hợp lệ")[:200]
            log.warning("Không đọc được cảm biến: %s", report["last_error"])
        else:
            db.insert("sensor_readings", {"temperature": temperature, "humidity": humidity})
            report["last_error"] = None
            log.info("Đã lưu %s °C, %s %%", temperature, humidity)
    db.update("sensor_settings", {"id": "eq.1"}, report)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    db = create_db()
    if not db:
        raise SystemExit("Thiếu SUPABASE_URL hoặc SUPABASE_SERVICE_KEY trong .env")
    log.info("Bộ thu đang chạy. Nhấn Ctrl+C để dừng.")
    state = {}
    while True:
        try:
            tick(db, state)
        except Exception as error:
            log.warning("Lỗi, sẽ thử lại: %s", error)
        time.sleep(CHECK_EVERY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
