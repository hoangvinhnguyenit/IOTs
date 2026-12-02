"""Trang Thiết bị, Thống kê điện và Lịch sử.

Server đọc Supabase bằng khóa bí mật (bỏ qua RLS), nên MỌI truy vấn ở đây
phải tự lọc theo người đăng nhập."""
import re
from datetime import date, datetime, timedelta, timezone

from flask import abort, flash, g, redirect, render_template, request, session, url_for

from .auth import security as sec
from .db import in_list
from .tariff import TIERS, bill

VN = timezone(timedelta(hours=7))
TYPES = {"light": "Đèn", "fan": "Quạt", "other": "Khác"}
SOURCES = {"web": "Nút trên web", "chat_text": "Chatbot (chữ)", "chat_voice": "Chatbot (giọng nói)",
           "automation": "Tự động", "physical": "Công tắc", "system": "Đồng bộ từ ESP"}
VERDICTS = {"allowed": "Cho phép", "denied": "Không có quyền", "invalid": "Không hợp lệ",
            "need_confirm": "Chờ xác nhận", "clarify": "Cần hỏi lại"}
PERIODS = {1: "Hôm nay", 7: "7 ngày", 30: "30 ngày"}
DAYS_PER_PAGE = 10
ROWS_PER_PAGE = 15
CHATS_PER_PAGE = 5


def page_number(name):
    return min(max(request.args.get(name, 1, type=int), 1), 100000)


def select_page(db, table, params, number, size):
    """Trả về (dòng của trang, còn trang sau không): đọc dư 1 dòng để biết."""
    rows = db.select(table, {**params, "limit": str(size + 1), "offset": str((number - 1) * size)})
    return rows[:size], len(rows) > size
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]
MAX_RANGE = 366  # số ngày tối đa mỗi lần xem
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def parse_day(value):
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        return None
    return day if day.year >= 2000 else None


def daily_rows(db, allowed, sim, first, last, select):
    """Đọc v_energy_daily từ ngày first đến last, đủ mọi dòng (Supabase giới hạn 1000/lần)."""
    rows = []
    while True:
        batch = db.select("v_energy_daily", {
            "select": select, "is_simulated": "is.true" if sim else "is.false",
            "day": [f"gte.{first.isoformat()}", f"lte.{last.isoformat()}"],
            "device_id": in_list(allowed), "order": "day.desc,device_id",
            "limit": "1000", "offset": str(len(rows))})
        rows += batch
        if len(batch) < 1000:
            return rows


def vn_time(value):
    if not value:
        return ""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(VN).strftime("%d/%m/%Y %H:%M:%S")


def register_pages(app, store):
    app.add_template_filter(vn_time)
    app.add_template_filter(lambda v: f"{v:,.0f}".replace(",", "."), "vnd")

    def page(template, loader, **context):
        """Gọi loader(db); chưa cấu hình hoặc lỗi thì hiện thông báo thay vì sập trang."""
        db = app.config.get("DB")
        problem = None
        if not db:
            problem = "Chưa kết nối Supabase. Hãy đặt SUPABASE_URL và SUPABASE_SERVICE_KEY."
        else:
            try:
                context.update(loader(db))
            except Exception:
                app.logger.exception("Không đọc được Supabase")
                problem = "Không đọc được Supabase. Kiểm tra khóa kết nối và đã chạy file SQL chưa."
        return render_template(template, problem=problem, **context)

    def own(params):
        """Thành viên chỉ thấy dữ liệu của chính mình."""
        if g.user["role"] != "admin":
            params["username"] = f"eq.{g.user['username']}"
        return params

    def monthly_bills(db, allowed, sim, first, last):
        """Tiền theo TRỌN THÁNG (giá bậc thang tính theo tháng), từ tháng của first đến last."""
        today = datetime.now(VN).date()
        end = (last.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        totals = {}
        for r in daily_rows(db, allowed, sim, first.replace(day=1), end, "day,energy_kwh"):
            key = r["day"][:7]
            totals[key] = totals.get(key, 0.0) + float(r["energy_kwh"])
        return [{"label": f"{k[5:]}/{k[:4]}", "current": k == today.isoformat()[:7],
                 **bill(v)}
                for k, v in sorted(totals.items(), reverse=True)]

    # ---------- Thống kê điện ----------
    @app.route("/energy")
    @sec.feature_required("energy")
    def energy():
        sim = request.args.get("sim") == "1"  # xem dữ liệu chạy thử
        today = datetime.now(VN).date()
        first = parse_day(request.args.get("from"))
        last = parse_day(request.args.get("to"))
        custom = bool(first or last)
        note = None
        if custom:
            # Thiếu một đầu thì lấy đầu còn lại; nhập ngược thì đổi chỗ.
            last = min(last or today, today)
            first = min(first or last, today)
            first, last = min(first, last), max(first, last)
            if (last - first).days >= MAX_RANGE:
                first = last - timedelta(days=MAX_RANGE - 1)
                note = f"Chỉ xem tối đa {MAX_RANGE} ngày mỗi lần."
            days = None
        else:
            days = request.args.get("days", 7, type=int)
            if days not in PERIODS:
                days = 7
            last, first = today, today - timedelta(days=days - 1)
        count = (last - first).days + 1

        def load(db):
            allowed = sec.allowed_devices(g.user)
            if not allowed:
                return {}
            rows = daily_rows(db, allowed, sim, first, last,
                              "device_id,device_name,day,minutes_on,energy_kwh")
            by_device, by_day = {}, {(first + timedelta(i)).isoformat(): 0.0 for i in range(count)}
            for r in rows:
                kwh, minutes = float(r["energy_kwh"]), float(r["minutes_on"])
                item = by_device.setdefault(r["device_id"], {"name": r["device_name"], "kwh": 0.0, "hours": 0.0})
                item["kwh"] += kwh
                item["hours"] += minutes / 60
                by_day[r["day"]] = by_day.get(r["day"], 0.0) + kwh
            pages = max((count + DAYS_PER_PAGE - 1) // DAYS_PER_PAGE, 1)
            number = min(page_number("page"), pages)
            days_shown = list(by_day.items())[(number - 1) * DAYS_PER_PAGE:number * DAYS_PER_PAGE]
            # Nút chọn nhanh: giữ 3 tháng gần nhất. Chọn ngày: các tháng trong khoảng.
            if custom:
                bill_from, bill_to = first, last
            else:
                year, month = divmod(today.year * 12 + today.month - 3, 12)
                bill_from, bill_to = date(year, month + 1, 1), today
            colors = {d: i % 6 for i, d in enumerate(sorted(allowed))}  # màu cố định theo thiết bị
            return {"bills": monthly_bills(db, allowed, sim, bill_from, bill_to),
                    "by_device": [{**by_device[k], "color": colors.get(k, 0)} for k in sorted(by_device)], "by_day": dict(days_shown),
                    "series": [(date.fromisoformat(k), v) for k, v in by_day.items()],
                    "weekdays": {k: WEEKDAYS[date.fromisoformat(k).weekday()] for k, _ in days_shown},
                    "day_page": number, "day_pages": pages,
                    "total_kwh": sum(d["kwh"] for d in by_device.values()),
                    "total_hours": sum(d["hours"] for d in by_device.values()),
                    "peak": max(by_day.values(), default=0)}

        return page("energy.html", load, sim=sim, days=days, periods=PERIODS, note=note,
                    first=first, last=last, today=today, by_device=[], by_day={}, series=[], weekdays={}, day_page=1, day_pages=1,
                    total_kwh=0, total_hours=0, peak=0, bills=[], tiers=TIERS)

    # ---------- Lịch sử điều khiển ----------
    @app.route("/history")
    @sec.feature_required("history")
    def history():
        def load(db):
            allowed = sec.allowed_devices(g.user)
            ev, cmd = page_number("ev"), page_number("cmd")
            events, ev_next = [], False
            if allowed:
                events, ev_next = select_page(db, "device_events", {
                    "select": "device_id,is_on,source,username,power_w,occurred_at,is_simulated",
                    "device_id": in_list(allowed), "order": "occurred_at.desc,id.desc"}, ev, ROWS_PER_PAGE)
            commands, cmd_next = select_page(db, "command_logs", own({
                "select": "device_id,source,username,arguments,verdict,success,error_message,received_at",
                "order": "received_at.desc,id.desc"}), cmd, ROWS_PER_PAGE)
            names = {d["id"]: d["name"] for d in db.select("devices", {"select": "id,name"})}
            return {"events": events, "commands": commands, "names": names,
                    "ev_page": ev, "ev_next": ev_next, "cmd_page": cmd, "cmd_next": cmd_next}

        return page("history.html", load, events=[], commands=[], names={},
                    sources=SOURCES, verdicts=VERDICTS, size=ROWS_PER_PAGE,
                    ev_page=1, ev_next=False, cmd_page=1, cmd_next=False)

    # ---------- Lịch sử chat ----------
    @app.route("/chats")
    @sec.feature_required("chats")
    def chats():
        def load(db):
            number = page_number("page")
            sessions, has_next = select_page(db, "chat_sessions", own({
                "select": "id,username,title,created_at", "order": "created_at.desc,id"}),
                number, CHATS_PER_PAGE)
            by_id = {s["id"]: {**s, "messages": []} for s in sessions}
            if by_id:
                for m in db.select("chat_messages", {
                        "select": "session_id,role,input_type,content,created_at",
                        "session_id": in_list(by_id), "order": "id.desc", "limit": "1000"}):
                    by_id[m["session_id"]]["messages"].insert(0, m)
            return {"sessions": list(by_id.values()), "page_no": number, "has_next": has_next}

        return page("chats.html", load, sessions=[], page_no=1, has_next=False, size=CHATS_PER_PAGE)

    @app.route("/chats/delete", methods=["POST"])
    @sec.feature_required("chats")
    def chats_delete():
        """Xóa một hội thoại (id) hoặc toàn bộ (all=1). Thành viên chỉ xóa được của mình."""
        db = app.config.get("DB")
        if not db:
            flash("Chưa kết nối Supabase nên không xóa được.", "error")
            return redirect(url_for("chats"))
        everything = request.form.get("all") == "1"
        params = {}
        if not everything:
            chat_id = request.form.get("id", "")
            if not UUID_RE.fullmatch(chat_id):
                abort(400, "Hội thoại không hợp lệ.")
            params["id"] = f"eq.{chat_id}"
        elif g.user["role"] == "admin":
            params["id"] = "not.is.null"   # quản trị: xóa tất cả người dùng
        if g.user["role"] != "admin":
            params["username"] = f"eq.{g.user['username']}"
        try:
            count = db.delete("chat_sessions", params)   # tin nhắn xóa theo (on delete cascade)
        except Exception:
            app.logger.exception("Xóa lịch sử chat thất bại")
            flash("Không xóa được. Vui lòng thử lại.", "error")
            return redirect(url_for("chats"))
        session.pop("chat_id", None)   # lần chat kế tiếp mở hội thoại mới
        flash(f"Đã xóa {count} hội thoại." if count else "Không có hội thoại nào để xóa.", "ok")
        return redirect(url_for("chats"))

    # ---------- Thiết bị và công suất ----------
    @app.route("/devices")
    @sec.feature_required("devices")
    def device_list():
        return page("devices.html",
                    lambda db: {"items": db.select("devices", {"select": "*", "order": "id"})},
                    items=[], types=TYPES)

    @app.route("/devices/save", methods=["POST"])
    @sec.feature_required("devices")
    def device_save():
        db = app.config.get("DB") or abort(400, "Chưa kết nối Supabase.")
        form = request.form
        new = form.get("action") == "create"
        device_id = form.get("id", "").strip().lower()
        name = form.get("name", "").strip()
        try:
            power = float(form.get("rated_power_w", "").replace(",", "."))
        except ValueError:
            power = -1
        if not re.fullmatch(r"[a-z0-9_-]{1,16}", device_id):
            flash("Mã thiết bị gồm 1–16 ký tự: a-z, 0-9, dấu _ -", "error")
        elif device_id == "all":
            flash("Không dùng mã 'all'.", "error")
        elif not name or not 0 <= power <= 100000:
            flash("Cần nhập tên và công suất hợp lệ (W).", "error")
        else:
            values = {"name": name[:60], "rated_power_w": power,
                      "type": form.get("type") if form.get("type") in TYPES else "other"}
            try:
                if new:
                    db.insert("devices", {"id": device_id, **values})
                else:
                    values["is_active"] = form.get("is_active") == "on"
                    db.update("devices", {"id": f"eq.{device_id}"}, values)
                flash(f"Đã lưu thiết bị {name}.", "ok")
            except Exception:
                app.logger.exception("Không lưu được thiết bị")
                flash("Không lưu được. Mã thiết bị có thể đã tồn tại.", "error")
        return redirect(url_for("device_list"))
