import requests
import time
import os
import re

ESP8266_HOST = os.getenv("ESP8266_HOST", "10.191.57.211")

REQUEST_TIMEOUT = (2, 3)
MAX_RETRY = 3

session = requests.Session()


def base_url():
    """IP hoặc tên nội bộ dùng http; tên miền (Cloudflare Tunnel) dùng https."""
    host = ESP8266_HOST.strip().rstrip("/")
    if "://" in host:
        return host
    local = re.fullmatch(r"[0-9.]+(:\d+)?|[^.]+(:\d+)?|.+\.local(:\d+)?", host)
    return f"{'http' if local else 'https'}://{host}"


def call_esp(url):

    try:
        headers = {
            "Connection": "close"
        }
        secure = url.startswith("https://")

        # Cloudflare Access: chỉ gửi token qua https
        client_id = os.getenv("CF_ACCESS_CLIENT_ID", "").strip()
        client_secret = os.getenv("CF_ACCESS_CLIENT_SECRET", "").strip()
        if secure and client_id and client_secret:
            headers["CF-Access-Client-Id"] = client_id
            headers["CF-Access-Client-Secret"] = client_secret

        return session.get(
            url,
            timeout=(5, 8) if secure else REQUEST_TIMEOUT,
            headers=headers,
            allow_redirects=False   # bị chuyển tới trang đăng nhập thì coi là lỗi
        )

    except requests.exceptions.Timeout:
        return "TIMEOUT"

    except requests.exceptions.ConnectionError:
        return "CONN_ERROR"

    except Exception as e:
        return str(e)

def light_control(status=None, led="all"):

    if not status:
        return {
            "content": "Không có lệnh điều khiển mới.",
            "image": []
        }

    status = str(status).lower().strip()
    led = str(led).lower().strip()

    if status not in ["on", "off", "toggle"]:
        return {
            "content": f"Lệnh không hợp lệ: {status}",
            "image": []
        }

    # Mã lạ bị từ chối, không được hiểu thành "tất cả".
    if led != "all" and not re.fullmatch(r"[a-z0-9_-]{1,16}", led):
        return {
            "content": f"Lỗi: mã thiết bị không hợp lệ: {led}",
            "image": []
        }

    leds = ["1", "2", "3", "4"] if led == "all" else [led]

    result = {}

    for l in leds:
        url = f"{base_url()}/led{l}/{status}"
        response = call_esp(url)

        # Firmware không có lệnh toggle: đọc trạng thái rồi gửi on/off.
        if (status == "toggle" and not isinstance(response, str)
                and response.status_code == 404):
            current = get_status().get(f"led{l}")
            if current in ("ON", "OFF"):
                action = "off" if current == "ON" else "on"
                response = call_esp(f"{base_url()}/led{l}/{action}")

        if isinstance(response, str):
            return {
                "content": f"Lỗi ESP: {response}",
                "image": []
            }

        if response.status_code != 200:
            return {
                "content": f"Lỗi ESP: HTTP {response.status_code}",
                "image": []
            }

        result[l] = "OK"

    return {
        "content": f"Đã {status} LED {led}",
        "image": []
    }


def get_status():
    url = f"{base_url()}/status"

    for attempt in range(MAX_RETRY):
        response = call_esp(url)

        if isinstance(response, str):
            time.sleep(0.5)
            continue

        if response.status_code != 200:
            time.sleep(0.5)
            continue

        try:
            return response.json()
        except Exception as e:
            return {
                "led1": "UNKNOWN",
                "led2": "UNKNOWN",
                "led3": "UNKNOWN",
                "led4": "UNKNOWN",
                "error": str(e)
            }

    return {
        "led1": "UNKNOWN",
        "led2": "UNKNOWN",
        "led3": "UNKNOWN",
        "led4": "UNKNOWN"
    }


def get_sensor_data():

    url = f"{base_url()}/sensor"

    for attempt in range(MAX_RETRY):

        response = call_esp(url)

        if isinstance(response, str):
            time.sleep(0.5)
            continue

        if response.status_code != 200:
            time.sleep(0.5)
            continue

        try:

            data = response.json()

            return {
                "content": (
                    f"Nhiệt độ: {data['temperature']}°C\n"
                    f"Độ ẩm: {data['humidity']}%"
                ),
                "temperature": data["temperature"],
                "humidity": data["humidity"],
                "image": []
            }

        except Exception as e:
            return {
                "content": f"Lỗi parse JSON: {e}",
                "image": []
            }

    return {
        "content": "Không đọc được dữ liệu DHT11",
        "image": []
    }
