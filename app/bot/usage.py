"""Trả lời câu hỏi thống kê của chatbot: giờ dùng, kWh và tiền điện (số liệu thật).

Số liệu lấy từ Supabase (v_energy_daily), do cơ sở dữ liệu tính; AI không tự đoán.
Tiền điện tính theo biểu giá bậc thang trong app/tariff.py, theo TRỌN THÁNG."""
from datetime import date, datetime, timedelta, timezone

from ..db import in_list
from ..pages import daily_rows
from ..tariff import bill

VN = timezone(timedelta(hours=7))
MAX_DAYS = 366
SOURCES = {"web": "trên web", "chat_text": "bằng chatbot (gõ)", "chat_voice": "bằng chatbot (giọng nói)",
           "system": "công tắc tay hoặc hệ thống"}


def money(value):
    return f"{value:,.0f}".replace(",", ".") + " đ"


def kwh_text(value):
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " kWh"


def hours_text(minutes):
    total = round(minutes)
    hours, rest = divmod(total, 60)
    if hours and rest:
        return f"{hours} giờ {rest} phút"
    return f"{hours} giờ" if hours else f"{rest} phút"


def parse_day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def resolve_period(args, today):
    """Trả về (từ ngày, đến ngày, nhãn) hoặc None nếu khoảng thời gian không hợp lệ."""
    period = str(args.get("period") or "today").lower()
    if period == "today":
        return today, today, "hôm nay"
    if period == "yesterday":
        day = today - timedelta(days=1)
        return day, day, "hôm qua"
    if period == "last_7_days":
        return today - timedelta(days=6), today, "7 ngày gần nhất"
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today, "tuần này"
    if period == "this_month":
        return today.replace(day=1), today, f"tháng {today.month}/{today.year}"
    if period == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last, f"tháng {last.month}/{last.year}"
    if period == "custom":
        first, last = parse_day(args.get("from_date")), parse_day(args.get("to_date"))
        if not first and not last:
            return None
        last = min(last or today, today)
        first = min(first or last, today)
        first, last = min(first, last), max(first, last)
        if (last - first).days >= MAX_DAYS:
            first = last - timedelta(days=MAX_DAYS - 1)
        label = first.strftime("%d/%m/%Y") if first == last else \
            f"{first.strftime('%d/%m/%Y')} đến {last.strftime('%d/%m/%Y')}"
        return first, last, label
    return None


def month_bills(db, allowed, first, last):
    """Tiền điện của từng tháng chạm tới khoảng [first, last], theo toàn bộ sản lượng tháng đó."""
    end = (last.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    totals = {}
    for row in daily_rows(db, allowed, False, first.replace(day=1), end, "day,energy_kwh"):
        key = row["day"][:7]
        totals[key] = totals.get(key, 0.0) + float(row["energy_kwh"])
    return [(f"{k[5:]}/{k[:4]}", bill(v)) for k, v in sorted(totals.items())]


def last_event(db, device_id):
    rows = db.select("device_events", {
        "select": "is_on,source,username,occurred_at", "device_id": f"eq.{device_id}",
        "is_simulated": "is.false", "order": "occurred_at.desc,id.desc", "limit": "1"})
    if not rows:
        return None
    row = rows[0]
    when = datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00")).astimezone(VN)
    who = f", tài khoản {row['username']}" if row.get("username") else ""
    return (f"Lần gần nhất: {'bật' if row['is_on'] else 'tắt'} lúc {when.strftime('%H:%M %d/%m/%Y')}, "
            f"{SOURCES.get(row['source'], row['source'])}{who}.")


def usage_report(db, allowed, features, args, names=None):
    """Văn bản trả lời; luôn kiểm tra quyền xem thống kê và quyền với từng thiết bị."""
    if "energy" not in features:
        return "Bạn không có quyền xem thống kê điện."
    if not db:
        return "Chưa kết nối cơ sở dữ liệu nên không tra được thống kê."
    if not allowed:
        return "Bạn chưa được cấp quyền với thiết bị nào."

    today = datetime.now(VN).date()
    resolved = resolve_period(args, today)
    if not resolved:
        return "Mình chưa hiểu khoảng thời gian. Hãy nói rõ, ví dụ: hôm nay, tuần này, tháng này hoặc từ ngày đến ngày."
    first, last, label = resolved

    device = str(args.get("device") or "all").lower().strip()
    if device != "all":
        if device not in allowed:
            return f"Bạn không có quyền xem thiết bị {device}, hoặc thiết bị này không tồn tại."
        scope = [device]
    else:
        scope = list(allowed)

    rows = daily_rows(db, scope, False, first, last, "device_id,device_name,day,minutes_on,energy_kwh")
    per_device = {}
    for r in rows:
        item = per_device.setdefault(r["device_id"], {"name": r["device_name"], "minutes": 0.0, "kwh": 0.0})
        item["minutes"] += float(r["minutes_on"])
        item["kwh"] += float(r["energy_kwh"])

    if not per_device:
        lines = [f"Chưa có dữ liệu sử dụng ({label}) cho thiết bị được hỏi."]
    else:
        block = [f"Thống kê {label}:"]
        for key in sorted(per_device):
            d = per_device[key]
            block.append(f"- {d['name']}: {hours_text(d['minutes'])}, {kwh_text(d['kwh'])}")
        lines = [block[0], "\n".join(block[1:])]
        if len(per_device) > 1:
            lines.append(f"**Tổng:** {hours_text(sum(d['minutes'] for d in per_device.values()))}, "
                         f"{kwh_text(sum(d['kwh'] for d in per_device.values()))}")
            longest = max(per_device.values(), key=lambda d: d["minutes"])
            costliest = max(per_device.values(), key=lambda d: d["kwh"])
            if longest["minutes"] > 0:
                if longest is costliest:
                    lines.append(f"**Dùng nhiều nhất:** {longest['name']} ({hours_text(longest['minutes'])}, "
                                 f"{kwh_text(longest['kwh'])}).")
                else:
                    lines.append(f"**Dùng lâu nhất:** {longest['name']} ({hours_text(longest['minutes'])}). "
                                 f"**Tốn điện nhất:** {costliest['name']} ({kwh_text(costliest['kwh'])}).")

    for month, b in month_bills(db, list(allowed), first, last):
        lines.append(f"Tiền điện tháng {month} (trọn tháng, mọi thiết bị bạn được xem): "
                     f"{kwh_text(b['kwh'])} → {money(b['total'])} gồm VAT {b['vat_rate']}%.")
    if device != "all":
        event = last_event(db, device)
        if event:
            lines.append(event)
    return "\n\n".join(lines)
