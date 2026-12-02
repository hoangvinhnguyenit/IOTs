"""Trang Nhiệt độ - Độ ẩm: biểu đồ theo khoảng ngày và bật/tắt thu dữ liệu định kỳ."""
from datetime import date, datetime, timedelta, timezone

from flask import abort, flash, g, redirect, render_template, request, url_for

from .auth import security as sec

VN = timezone(timedelta(hours=7))
MAX_DAYS = 366
HOURLY_UP_TO = 3          # khoảng ngắn thì vẽ theo giờ, dài thì theo ngày
ROWS_PER_PAGE = 15
ALIVE = timedelta(seconds=90)
METRICS = (("temp", "Nhiệt độ", "°C", "#e8590c"), ("hum", "Độ ẩm", "%", "#1c7ed6"))


def parse_day(value):
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        return None
    return day if day.year >= 2000 else None


def combine(rows, hourly):
    """Gộp các dòng v_sensor_hourly thành điểm theo giờ hoặc theo ngày."""
    points = {}
    for r in rows:
        moment = datetime.fromisoformat(r["hour_local"])
        key = moment if hourly else datetime.combine(moment.date(), datetime.min.time())
        point = points.setdefault(key, {m: {"n": 0, "sum": 0.0, "min": None, "max": None}
                                        for m in ("temp", "hum")})
        for m in ("temp", "hum"):
            if not r[f"{m}_count"]:
                continue
            p, low, high = point[m], float(r[f"{m}_min"]), float(r[f"{m}_max"])
            p["n"] += r[f"{m}_count"]
            p["sum"] += float(r[f"{m}_sum"])
            p["min"] = low if p["min"] is None else min(p["min"], low)
            p["max"] = high if p["max"] is None else max(p["max"], high)
    for point in points.values():
        for p in point.values():
            p["avg"] = p["sum"] / p["n"] if p["n"] else None
    return dict(sorted(points.items()))


def chart(points, metric, first, last, hourly):
    """Tọa độ SVG (khung 1000 x 300). Chỗ thiếu dữ liệu thì đường bị ngắt."""
    values = [(k, p[metric]) for k, p in points.items() if p[metric]["n"]]
    if not values:
        return None
    low = min(p["min"] for _, p in values)
    high = max(p["max"] for _, p in values)
    pad = max((high - low) * 0.1, 1)
    bottom, top = low - pad, high + pad
    start = datetime.combine(first, datetime.min.time())
    step = timedelta(hours=1) if hourly else timedelta(days=1)
    slots = ((last - first).days + 1) * (24 if hourly else 1)

    def x(moment):
        return round(((moment - start) / step + 0.5) / slots * 1000, 2)

    def y(value):
        return round((top - value) / (top - bottom) * 300, 2)

    segments, previous = [], None
    for key, p in values:
        if previous is None or key - previous > step:
            segments.append([])
        segments[-1].append((x(key), y(p["avg"]), y(p["max"]), y(p["min"])))
        previous = key
    lines, bands, dots = [], [], []
    for seg in segments:
        if len(seg) == 1:
            dots.append((seg[0][0], seg[0][1]))
            continue
        lines.append(" ".join(f"{a},{b}" for a, b, _, _ in seg))
        bands.append(" ".join([f"{a},{hi}" for a, _, hi, _ in seg] +
                              [f"{a},{lo}" for a, _, _, lo in reversed(seg)]))

    marks = []
    for i in range(6):
        moment = start + step * round(i * (slots - 1) / 5)
        label = moment.strftime("%d/%m %Hh" if hourly else "%d/%m")
        if label not in marks:
            marks.append(label)
    total = sum(p["n"] for _, p in values)
    return {"lines": lines, "bands": bands, "dots": dots, "marks": marks,
            "axis": [top, (top + bottom) / 2, bottom],
            "avg": sum(p["sum"] for _, p in values) / total, "min": low, "max": high,
            "tips": [{"x": x(k), "text": f"{k.strftime('%d/%m %H:00' if hourly else '%d/%m/%Y')}: "
                                          f"{p['avg']:.1f}"} for k, p in values],
            "width": round(1000 / slots, 2)}


def register_climate(app):
    def read_settings(db):
        rows = db.select("sensor_settings", {"select": "*", "id": "eq.1"})
        if not rows:
            return None
        settings = rows[0]
        seen = settings.get("last_seen_at")
        # Còn sống nếu báo trong vòng 2 chu kỳ (tối thiểu 90 giây) cộng 1 phút
        limit = max(ALIVE, timedelta(minutes=2 * settings["interval_minutes"] + 1))
        settings["alive"] = bool(seen) and datetime.now(timezone.utc) - datetime.fromisoformat(
            seen.replace("Z", "+00:00")) < limit
        return settings

    @app.route("/climate")
    @sec.feature_required("climate")
    def climate():
        today = datetime.now(VN).date()
        sim = request.args.get("sim") == "1"
        first, last = parse_day(request.args.get("from")), parse_day(request.args.get("to"))
        if not first and not last:
            last, first = today, today - timedelta(days=6)
        else:
            last = min(last or today, today)
            first = min(first or last, today)
            first, last = min(first, last), max(first, last)
            first = max(first, last - timedelta(days=MAX_DAYS - 1))
        hourly = (last - first).days < HOURLY_UP_TO
        context = {"first": first, "last": last, "today": today, "sim": sim, "hourly": hourly,
                   "metrics": METRICS, "charts": {}, "rows": [], "page_no": 1, "pages": 1,
                   "settings": None, "problem": None}
        db = app.config.get("DB")
        if not db:
            context["problem"] = "Chưa kết nối Supabase. Hãy đặt SUPABASE_URL và SUPABASE_SERVICE_KEY."
        else:
            try:
                context["settings"] = read_settings(db)
                rows = []
                while True:   # Supabase trả tối đa 1000 dòng mỗi lần
                    batch = db.select("v_sensor_hourly", {
                        "select": "*", "is_simulated": "is.true" if sim else "is.false",
                        "hour_local": [f"gte.{first.isoformat()}",
                                       f"lt.{(last + timedelta(days=1)).isoformat()}"],
                        "order": "hour_local", "limit": "1000", "offset": str(len(rows))})
                    rows += batch
                    if len(batch) < 1000:
                        break
                points = combine(rows, hourly)
                context["charts"] = {m: chart(points, m, first, last, hourly) for m, *_ in METRICS}
                newest = list(points.items())[::-1]
                pages = max((len(newest) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE, 1)
                number = min(max(request.args.get("page", 1, type=int), 1), pages)
                context.update(page_no=number, pages=pages,
                               rows=newest[(number - 1) * ROWS_PER_PAGE:number * ROWS_PER_PAGE])
            except Exception:
                app.logger.exception("Không đọc được dữ liệu cảm biến")
                context["problem"] = "Không đọc được dữ liệu. Hãy chạy supabase/003_climate.sql trên Supabase."
        return render_template("climate.html", **context)

    @app.route("/climate/collector", methods=["POST"])
    @sec.admin_required
    def climate_collector():
        db = app.config.get("DB") or abort(400, "Chưa kết nối Supabase.")
        minutes = request.form.get("interval_minutes", type=int)
        enabled = request.form.get("action") == "on"
        if request.form.get("action") not in ("on", "off", "save"):
            abort(400)
        if minutes is None or not 1 <= minutes <= 1440:
            flash("Chu kỳ phải từ 1 đến 1440 phút.", "error")
        else:
            values = {"interval_minutes": minutes, "updated_by": g.user["username"],
                      "updated_at": datetime.now(timezone.utc).isoformat()}
            if request.form.get("action") != "save":
                values["enabled"] = enabled
            try:
                db.update("sensor_settings", {"id": "eq.1"}, values)
                flash("Đã lưu cài đặt thu dữ liệu.", "ok")
            except Exception:
                app.logger.exception("Không lưu được cài đặt")
                flash("Không lưu được. Hãy chạy supabase/003_climate.sql.", "error")
        return redirect(url_for("climate"))
