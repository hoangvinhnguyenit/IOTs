"""Hẹn giờ bật/tắt thiết bị.

Lịch lưu ở bảng `schedules`. Vercel không có tiến trình chạy nền, nên một dịch vụ cron
bên ngoài gọi GET /cron/schedules mỗi phút (kèm CRON_SECRET); mỗi lần gọi chạy các mốc đã đến hạn.
Mỗi mốc chỉ chạy một lần: "giành" mốc bằng một lệnh UPDATE có điều kiện trước khi điều khiển."""
import hmac
import logging
import os
import re
from datetime import date, datetime, time, timedelta, timezone

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from .auth import security as sec

VN = timezone(timedelta(hours=7))
GRACE = timedelta(minutes=10)      # trễ tối đa vẫn còn chạy (cron chậm, ESP tạm mất kết nối)
ALIVE = timedelta(minutes=3)       # quá thời gian này chưa có lần gọi cron thì cảnh báo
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


def due_events(schedule, now):
    """Mốc đã đến hạn (trong GRACE) và chưa chạy."""
    due = []
    for offset in (0, -1):   # lịch bắt đầu hôm nay, hoặc hôm qua (tắt qua đêm)
        for moment, action in day_events(schedule, now.date() + timedelta(days=offset)):
            last = parse_stamp(schedule.get(f"last_{action}_at"))
            if moment <= now < moment + GRACE and (last is None or last < moment):
                due.append((moment, action))
    return sorted(due)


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


def finished(schedule, now):
    """Lịch một lần đã chạy hết các mốc (hoặc đã quá hạn) thì tự tắt."""
    if not schedule.get("run_date"):
        return False
    events = day_events(schedule, date.fromisoformat(schedule["run_date"]))
    if not events:
        return True
    for moment, action in events:
        last = parse_stamp(schedule.get(f"last_{action}_at"))
        if not (last and last >= moment) and now < moment + GRACE:
            return False   # mốc này chưa chạy và chưa quá hạn
    return True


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
                state = (db.select("scheduler_state", {"select": "*", "id": "eq.1"}) or [None])[0]
            except Exception:
                app.logger.exception("Không đọc được lịch hẹn giờ")
                problem = "Không đọc được lịch. Hãy chạy supabase/005_schedules.sql trong Supabase."
        last = parse_stamp(state["last_run_at"]) if state else None
        running = bool(last and now - last <= ALIVE)
        return render_template("schedules.html", problem=problem, items=items, now=now,
                               running=running, last_run=last, has_secret=bool(os.getenv("CRON_SECRET")),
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
            # Làm tròn lên phút kế tiếp để mốc không nằm trong quá khứ khi cron chạy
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
                if active:   # bật lại: các mốc đã qua quá thời gian chờ sẽ không chạy bù
                    values["last_error"] = None
                    row = (db.select("schedules", {**params, "select": "run_date"}) or [None])[0]
                    if row and row["run_date"] and date.fromisoformat(row["run_date"]) < datetime.now(VN).date():
                        flash("Lịch một lần này đã quá ngày, hãy tạo lịch mới.", "error")
                        return redirect(url_for("schedules"))
                db.update("schedules", params, values)
        except Exception:
            app.logger.exception("Không cập nhật được lịch")
            flash("Không cập nhật được lịch.", "error")
        return redirect(url_for("schedules"))

    # ---------- Bộ chạy (gọi từ cron bên ngoài) ----------
    def authorized():
        secret = os.getenv("CRON_SECRET", "")
        if not secret:
            return None
        sent = request.headers.get("Authorization", "")
        sent = sent[7:] if sent.startswith("Bearer ") else (request.headers.get("X-Cron-Secret") or
                                                           request.args.get("key", ""))
        return hmac.compare_digest(sent.encode(), secret.encode())

    def claim(db, schedule, action, moment):
        """Giành mốc: chỉ một lần gọi cron cùng lúc được chạy. Trả về giá trị cũ để hoàn lại khi lỗi."""
        field = f"last_{action}_at"
        stamp = moment.astimezone(timezone.utc).isoformat()
        rows = db.update("schedules", {
            "id": f"eq.{schedule['id']}",
            "or": f"({field}.is.null,{field}.lt.{stamp})"}, {field: stamp}, returning=True)
        return bool(rows)

    def run_event(db, schedule, action, moment):
        """Chạy một mốc. Trả về (thành công, thông báo lỗi)."""
        owner = store.get(schedule["created_by"]) if schedule.get("created_by") else None
        if not owner or not owner.get("active") or "schedules" not in sec.allowed_features(owner):
            return True, "Chủ lịch không còn quyền hẹn giờ"   # không thử lại
        leds = [d for d in schedule["device_ids"] if d in sec.allowed_devices(owner)]
        if not leds:
            recorder.rejected("automation", owner["username"], "denied",
                              {"status": action, "schedule_id": schedule["id"]},
                              "Chủ lịch không còn quyền với thiết bị trong lịch")
            return True, "Chủ lịch không còn quyền với thiết bị trong lịch"
        results = recorder.control_many(leds, action, "automation", owner["username"])
        errors = [r["content"] for r in results if r["content"].startswith("Lỗi")]
        return not errors, "; ".join(errors)[:300] or None

    @app.route("/cron/schedules")
    def cron_schedules():
        ok = authorized()
        if ok is None:
            return jsonify({"message": "Chưa đặt CRON_SECRET nên hẹn giờ chưa được bật."}), 503
        if not ok:
            return jsonify({"message": "Sai khóa."}), 401
        db = database()
        if not db:
            return jsonify({"message": "Chưa kết nối Supabase."}), 503
        now = datetime.now(VN)
        ran, failed = [], []
        try:
            rows = db.select("schedules", {"select": "*", "is_active": "is.true"})
            for schedule in rows:
                for moment, action in due_events(schedule, now):
                    previous = schedule.get(f"last_{action}_at")
                    if not claim(db, schedule, action, moment):
                        continue
                    success, error = run_event(db, schedule, action, moment)
                    if success:
                        db.update("schedules", {"id": f"eq.{schedule['id']}"}, {"last_error": error})
                        ran.append(f"{schedule['id']}:{action}")
                    else:   # hoàn lại để phút sau thử lại, đến hết GRACE
                        db.update("schedules", {"id": f"eq.{schedule['id']}"},
                                  {f"last_{action}_at": previous, "last_error": error})
                        failed.append(f"{schedule['id']}:{action}")
                    schedule[f"last_{action}_at"] = moment.isoformat() if success else previous
                if finished(schedule, now):
                    db.update("schedules", {"id": f"eq.{schedule['id']}"}, {"is_active": False})
            db.update("scheduler_state", {"id": "eq.1"},
                      {"last_run_at": datetime.now(timezone.utc).isoformat(), "last_error": None})
        except Exception as error:
            app.logger.exception("Lỗi chạy hẹn giờ")
            try:
                db.update("scheduler_state", {"id": "eq.1"}, {"last_error": str(error)[:300]})
            except Exception:
                pass
            return jsonify({"message": "Lỗi khi chạy hẹn giờ."}), 500
        return jsonify({"ran": ran, "failed": failed, "time": now.isoformat()})
