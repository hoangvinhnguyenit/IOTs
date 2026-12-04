"""Hẹn giờ bật/tắt thiết bị.

Web chỉ lưu lịch vào bảng `schedules`. ESP32 tự lấy lịch (hàm Supabase esp_schedules, mỗi phút),
tự bật/tắt đúng giờ Việt Nam và báo lại từng lần bật/tắt (esp_event) để vào nhật ký và thống kê điện.
Vì vậy không cần dịch vụ cron bên ngoài và lịch vẫn chạy khi web/tunnel gián đoạn."""
import re
from datetime import date, datetime, time, timedelta, timezone

from flask import abort, flash, g, redirect, render_template, request, url_for

from .auth import security as sec

VN = timezone(timedelta(hours=7))
ALIVE = timedelta(minutes=3)       # ESP32 lấy lịch mỗi phút; quá thời gian này thì cảnh báo
MAX_PER_USER = 30
DAY_NAMES = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)(:[0-5]\d)?$")
QUICK_MINUTES = (5, 10, 15, 30, 60, 120)


# ---------- Tính mốc chạy (thuần, dễ kiểm thử) ----------
def parse_time(value):
    """'18:30' hoặc '18:30:00' -> time; rỗng/sai -> None."""
    match = TIME_RE.match(value or "")
    return time(int(match.group(1)), int(match.group(2))) if match else None


def hhmm(value):
    return (value or "")[:5]


def day_events(schedule, day):
    """Các mốc (thời điểm, 'on'/'off') của lịch bắt đầu vào ngày `day`.
    Giờ tắt không sau giờ bật thì tắt vào ngày hôm sau (ví dụ bật 22:00, tắt 06:00)."""
    if schedule.get("run_date"):
        if date.fromisoformat(schedule["run_date"]) != day:
            return []
    elif day.isoweekday() not in (schedule.get("days") or []):
        return []
    on, off = parse_time(schedule.get("on_time")), parse_time(schedule.get("off_time"))
    events = []
    if on:
        events.append((datetime.combine(day, on, VN), "on"))
    if off:
        off_day = day + timedelta(days=1) if on and off <= on else day
        events.append((datetime.combine(off_day, off, VN), "off"))
    return events


def parse_stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def next_event(schedule, now, days_ahead=8):
    """Mốc kế tiếp sau `now`, để hiện trên trang."""
    if not schedule.get("is_active"):
        return None
    found = []
    for offset in range(-1, days_ahead):
        for moment, action in day_events(schedule, now.date() + timedelta(days=offset)):
            if moment > now:
                found.append((moment, action))
    return min(found) if found else None


# ---------- Giao diện + chạy lịch ----------
def register_schedules(app, recorder, store):
    def database():
        return app.config.get("DB")

    def mine(params):
        """Thành viên chỉ thấy/sửa lịch của mình."""
        if g.user["role"] != "admin":
            params["created_by"] = f"eq.{g.user['username']}"
        return params

    def describe(schedule, now):
        item = dict(schedule)
        item["on"], item["off"] = hhmm(schedule.get("on_time")), hhmm(schedule.get("off_time"))
        if schedule.get("run_date"):
            item["when"] = "Một lần, " + date.fromisoformat(schedule["run_date"]).strftime("%d/%m/%Y")
        elif len(schedule.get("days") or []) == 7:
            item["when"] = "Hằng ngày"
        else:
            item["when"] = ", ".join(DAY_NAMES[d - 1] for d in sorted(schedule["days"]))
        upcoming = next_event(schedule, now)
        if upcoming:
            moment, action = upcoming
            label = "bật" if action == "on" else "tắt"
            item["next"] = f"{label} lúc {moment:%H:%M} {moment:%d/%m}"
        else:
            item["next"] = None
        return item

    # ---------- Trang ----------
    @app.route("/schedules")
    @sec.feature_required("schedules")
    def schedules():
        db = database()
        now = datetime.now(VN)
        problem, items, state = None, [], None
        if not db:
            problem = "Chưa kết nối Supabase. Hãy đặt SUPABASE_URL và SUPABASE_SERVICE_KEY."
        else:
            try:
                rows = db.select("schedules", mine({"select": "*", "order": "id.desc"}))
                items = [describe(r, now) for r in rows]
                state = (db.select("scheduler_state", {"select": "last_run_at", "id": "eq.1"}) or [None])[0]
            except Exception:
                app.logger.exception("Không đọc được lịch hẹn giờ")
                problem = "Không đọc được lịch. Hãy chạy supabase/005_schedules.sql trong Supabase."
        last = parse_stamp(state["last_run_at"]) if state else None
        running = bool(last and now - last <= ALIVE)
        return render_template("schedules.html", problem=problem, items=items, now=now,
                               running=running, last_run=last,
                               days=list(enumerate(DAY_NAMES, 1)), quick=QUICK_MINUTES,
                               owners=g.user["role"] == "admin", today=now.date().isoformat())

    def chosen_devices():
        allowed = sec.allowed_devices(g.user)
        return [d for d in request.form.getlist("devices") if d in allowed]

    @app.route("/schedules/save", methods=["POST"])
    @sec.feature_required("schedules")
    def schedule_save():
        db = database() or abort(400, "Chưa kết nối Supabase.")
        form = request.form
        devices = chosen_devices()
        on, off = parse_time(form.get("on_time")), parse_time(form.get("off_time"))
        once = form.get("repeat") == "once"
        days = sorted({int(d) for d in form.getlist("days") if d in "1234567" and len(d) == 1})
        run_date = None
        if once:
            try:
                run_date = date.fromisoformat(form.get("run_date", ""))
            except ValueError:
                run_date = None
        name = form.get("name", "").strip()[:60]

        if not devices:
            flash("Hãy chọn ít nhất một thiết bị (trong phạm vi bạn được cấp quyền).", "error")
        elif not on and not off:
            flash("Hãy nhập giờ bật hoặc giờ tắt.", "error")
        elif once and not run_date:
            flash("Hẹn một lần cần chọn ngày.", "error")
        elif once and run_date < datetime.now(VN).date():
            flash("Ngày hẹn đã qua.", "error")
        elif not once and not days:
            flash("Hãy chọn ít nhất một ngày trong tuần.", "error")
        elif on and off and on == off:
            flash("Giờ bật và giờ tắt không được trùng nhau.", "error")
        else:
            try:
                count = len(db.select("schedules", {"select": "id", "created_by": f"eq.{g.user['username']}"}))
                if count >= MAX_PER_USER:
                    flash(f"Mỗi tài khoản tối đa {MAX_PER_USER} lịch. Hãy xóa bớt lịch cũ.", "error")
                    return redirect(url_for("schedules"))
                db.insert("schedules", {
                    "name": name or "Hẹn giờ", "device_ids": devices,
                    "on_time": on.strftime("%H:%M") if on else None,
                    "off_time": off.strftime("%H:%M") if off else None,
                    "days": days if not once else [1, 2, 3, 4, 5, 6, 7],
                    "run_date": run_date.isoformat() if run_date else None,
                    "created_by": g.user["username"]})
                flash("Đã thêm lịch hẹn giờ.", "ok")
            except Exception:
                app.logger.exception("Không lưu được lịch")
                flash("Không lưu được lịch. Đã chạy supabase/005_schedules.sql chưa?", "error")
        return redirect(url_for("schedules"))

    @app.route("/schedules/quick", methods=["POST"])
    @sec.feature_required("schedules")
    def schedule_quick():
        """Hẹn nhanh: bật/tắt sau N phút (lịch một lần)."""
        db = database() or abort(400, "Chưa kết nối Supabase.")
        devices = chosen_devices()
        action = "on" if request.form.get("action") == "on" else "off"
        minutes = request.form.get("minutes", type=int)
        if not devices:
            flash("Hãy chọn ít nhất một thiết bị (trong phạm vi bạn được cấp quyền).", "error")
        elif minutes not in QUICK_MINUTES:
            flash("Thời gian hẹn nhanh không hợp lệ.", "error")
        else:
            # Làm tròn xuống phút; ESP32 lấy lịch mỗi phút nên nhỏ nhất là 5 phút
            target = (datetime.now(VN) + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
            if target <= datetime.now(VN):
                target += timedelta(minutes=1)
            try:
                db.insert("schedules", {
                    "name": f"{'Bật' if action == 'on' else 'Tắt'} sau {minutes} phút",
                    "device_ids": devices, f"{action}_time": target.strftime("%H:%M"),
                    "days": [1, 2, 3, 4, 5, 6, 7], "run_date": target.date().isoformat(),
                    "created_by": g.user["username"]})
                flash(f"Sẽ {'bật' if action == 'on' else 'tắt'} lúc {target:%H:%M}.", "ok")
            except Exception:
                app.logger.exception("Không lưu được lịch nhanh")
                flash("Không lưu được lịch. Đã chạy supabase/005_schedules.sql chưa?", "error")
        return redirect(url_for("schedules"))

    @app.route("/schedules/<int:schedule_id>", methods=["POST"])
    @sec.feature_required("schedules")
    def schedule_update(schedule_id):
        db = database() or abort(400, "Chưa kết nối Supabase.")
        params = mine({"id": f"eq.{schedule_id}"})
        try:
            if request.form.get("action") == "delete":
                if db.delete("schedules", params):
                    flash("Đã xóa lịch.", "ok")
            else:
                active = request.form.get("active") == "1"
                values = {"is_active": active}
                if active:   # bật lại lịch một lần đã quá ngày thì không có ý nghĩa
                    row = (db.select("schedules", {**params, "select": "run_date"}) or [None])[0]
                    if row and row["run_date"] and date.fromisoformat(row["run_date"]) < datetime.now(VN).date():
                        flash("Lịch một lần này đã quá ngày, hãy tạo lịch mới.", "error")
                        return redirect(url_for("schedules"))
                db.update("schedules", params, values)
        except Exception:
            app.logger.exception("Không cập nhật được lịch")
            flash("Không cập nhật được lịch.", "error")
        return redirect(url_for("schedules"))
