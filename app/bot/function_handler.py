from ..devices import DEVICE_IDS
from ..services.call_esp8266 import get_sensor_data, light_control


def _reply(text):
    return {"content": text, "image": []}


def callback_func(target: str, args: dict = None, allowed=()):
    """Chỉ gọi các hàm được liệt kê ở đây, và kiểm tra quyền trước khi điều khiển."""
    args = args or {}

    if target == "get_sensor_data":
        return get_sensor_data()

    if target == "light_control":
        status = str(args.get("status", "")).lower().strip()
        led = str(args.get("led") or "all").lower().strip()
        if led != "all" and led not in DEVICE_IDS:
            return _reply(f"Không có đèn {led}.")

        wanted = DEVICE_IDS if led == "all" else [led]
        permitted = [d for d in wanted if d in allowed]
        if not permitted:
            return _reply("Bạn không có quyền điều khiển thiết bị này.")
        if permitted == list(DEVICE_IDS):
            return light_control(status=status, led="all")

        messages = []
        for item in permitted:
            result = light_control(status=status, led=item)
            messages.append(result["content"])
            if result["content"].startswith("Lỗi"):
                break
        denied = [d for d in wanted if d not in allowed]
        if denied:
            messages.append("Không có quyền với đèn " + ", ".join(denied) + ".")
        return _reply("\n\n".join(messages))

    return _reply("Chức năng không được hỗ trợ.")
