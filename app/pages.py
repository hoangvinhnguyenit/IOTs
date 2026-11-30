"""Trang Thiết bị, Thống kê điện và Lịch sử.

Server đọc Supabase bằng khóa bí mật (bỏ qua RLS), nên MỌI truy vấn ở đây
phải tự lọc theo người đăng nhập."""
import re
from datetime import date, datetime, timedelta, timezone

from flask import abort, flash, g, redirect, render_template, request, url_for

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
LIMIT = 100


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

    def monthly_bills(db, allowed, sim):
        """Giá bậc thang tính theo tháng, nên không phụ thuộc bộ lọc số ngày."""
        today = datetime.now(VN).date()
        year, month = divmod(today.year * 12 + today.month - 1 - 2, 12)
        rows = db.select("v_energy_daily", {
            "select": "day,energy_kwh", "is_simulated": "is.true" if sim else "is.false",
            "day": f"gte.{date(year, month + 1, 1).isoformat()}",
            "device_id": in_list(allowed), "order": "day.desc", "limit": "1000"})
        totals = {}
        for r in rows:
            key = r["day"][:7]
            totals[key] = totals.get(key, 0.0) + float(r["energy_kwh"])
        return [{"label": f"{k[5:]}/{k[:4]}", "current": k == today.isoformat()[:7],
                 **bill(v, date.fromisoformat(k + "-01"))}
                for k, v in sorted(totals.items(), reverse=True)]

    # ---------- Thống kê điện ----------
    @app.route("/energy")
    @sec.feature_required("energy")
    def energy():
        days = request.args.get("days", 7, type=int)
        if days not in PERIODS:
            days = 7
        sim = request.args.get("sim") == "1"  # xem dữ liệu chạy thử

        def load(db):
            allowed = sec.allowed_devices(g.user)
            if not allowed:
                return {}
            since = datetime.now(VN).date() - timedelta(days=days - 1)
            rows = db.select("v_energy_daily", {
                "select": "device_id,device_name,day,minutes_on,energy_kwh",
                "is_simulated": "is.true" if sim else "is.false", "day": f"gte.{since.isoformat()}",
                "device_id": in_list(allowed), "order": "day.desc,device_id", "limit": "1000"})
            by_device, by_day = {}, {(since + timedelta(i)).isoformat(): 0.0 for i in range(days)}
            for r in rows:
                kwh, minutes = float(r["energy_kwh"]), float(r["minutes_on"])
                item = by_device.setdefault(r["device_id"], {"name": r["device_name"], "kwh": 0.0, "hours": 0.0})
                item["kwh"] += kwh
                item["hours"] += minutes / 60
                by_day[r["day"]] = by_day.get(r["day"], 0.0) + kwh
            return {"bills": monthly_bills(db, allowed, sim),
                    "by_device": [by_device[k] for k in sorted(by_device)], "by_day": by_day,
                    "total_kwh": sum(d["kwh"] for d in by_device.values()),
                    "total_hours": sum(d["hours"] for d in by_device.values()),
                    "peak": max(by_day.values(), default=0)}

        return page("energy.html", load, sim=sim, days=days, periods=PERIODS, by_device=[], by_day={},
                    total_kwh=0, total_hours=0, peak=0, bills=[], tiers=TIERS)

    # ---------- Lịch sử điều khiển ----------
    @app.route("/history")
    @sec.feature_required("history")
    def history():
        def load(db):
            allowed = sec.allowed_devices(g.user)
            events = []
            if allowed:
                events = db.select("device_events", {
                    "select": "device_id,is_on,source,username,power_w,occurred_at,is_simulated",
                    "device_id": in_list(allowed), "order": "occurred_at.desc", "limit": str(LIMIT)})
            commands = db.select("command_logs", own({
                "select": "device_id,source,username,arguments,verdict,success,error_message,received_at",
                "order": "received_at.desc", "limit": str(LIMIT)}))
            names = {d["id"]: d["name"] for d in db.select("devices", {"select": "id,name"})}
            return {"events": events, "commands": commands, "names": names}

        return page("history.html", load, events=[], commands=[], names={},
                    sources=SOURCES, verdicts=VERDICTS, limit=LIMIT)

    # ---------- Lịch sử chat ----------
    @app.route("/chats")
    @sec.feature_required("chats")
    def chats():
        def load(db):
            sessions = db.select("chat_sessions", own({
                "select": "id,username,title,created_at", "order": "created_at.desc", "limit": "20"}))
            by_id = {s["id"]: {**s, "messages": []} for s in sessions}
            if by_id:
                for m in db.select("chat_messages", {
                        "select": "session_id,role,input_type,content,created_at",
                        "session_id": in_list(by_id), "order": "id.desc", "limit": "500"}):
                    by_id[m["session_id"]]["messages"].insert(0, m)
            return {"sessions": list(by_id.values())}

        return page("chats.html", load, sessions=[])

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
