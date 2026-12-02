from ..devices import device_ids, list_devices
from ..services.call_esp8266 import get_sensor_data, get_status
from .usage import usage_report


def _reply(text):
    return {"content": text, "image": []}


def _device_status():
    status = get_status()
    groups = {"ON": [], "OFF": [], None: []}
    for device in list_devices():
        value = status.get(f"led{device['id']}")
        groups[value if value in ("ON", "OFF") else None].append(device["name"])
    if not groups["ON"] and not groups["OFF"]:
        return _reply("Không đọc được trạng thái thiết bị từ ESP32.")
    lines = [f"Đang bật: {', '.join(groups['ON']) or 'không có'}.",
             f"Đang tắt: {', '.join(groups['OFF']) or 'không có'}."]
    if groups[None]:
        lines.append(f"Chưa rõ: {', '.join(groups[None])}.")
    return _reply("\n\n".join(lines))


def callback_func(target: str, args: dict = None, allowed=(), ctx=None):
    """Chỉ gọi các hàm được liệt kê ở đây, và kiểm tra quyền trước khi điều khiển.

    ctx: đối tượng ghi lịch sử và điều khiển thiết bị (xem app/web.py)."""
    args = args or {}

    if target == "get_usage_stats":
        return _reply(usage_report(ctx.db, allowed, ctx.features, args))

    if target == "get_device_status":
        return _device_status()

    if target == "get_sensor_data":
        return ctx.sensor(get_sensor_data())

    if target == "light_control":
        status = str(args.get("status", "")).lower().strip()
        led = str(args.get("led") or "all").lower().strip()
        known = device_ids()
        if status not in ("on", "off", "toggle"):
            message = f"Lệnh không hợp lệ: {status}"
            ctx.rejected("invalid", args, message)
            return _reply(message)
        if led != "all" and led not in known:
            message = f"Không có thiết bị {led}."
            ctx.rejected("invalid", args, message)
            return _reply(message)

        wanted = known if led == "all" else [led]
        for item in wanted:
            if item not in allowed:
                ctx.rejected("denied", args, "Không có quyền", device_id=item)
        permitted = [d for d in wanted if d in allowed]
        if not permitted:
            return _reply("Bạn không có quyền điều khiển thiết bị này.")

        messages = []
        for item in permitted:
            result = ctx.control(item, status)
            messages.append(result["content"])
            if result["content"].startswith("Lỗi"):
                break
        denied = [d for d in wanted if d not in allowed]
        if denied:
            messages.append("Không có quyền với thiết bị " + ", ".join(denied) + ".")
        return _reply("\n\n".join(messages))

    ctx.rejected("invalid", args, "Chức năng không được hỗ trợ.", function_name=target)
    return _reply("Chức năng không được hỗ trợ.")
