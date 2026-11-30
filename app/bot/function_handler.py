from ..devices import device_ids
from ..services.call_esp8266 import get_sensor_data


def _reply(text):
    return {"content": text, "image": []}


def callback_func(target: str, args: dict = None, allowed=(), ctx=None):
    """Chỉ gọi các hàm được liệt kê ở đây, và kiểm tra quyền trước khi điều khiển.

    ctx: đối tượng ghi lịch sử và điều khiển thiết bị (xem app/web.py)."""
    args = args or {}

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
