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
        headers = {}
        secure = url.startswith("https://")
        if not secure:
            # ESP32 chỉ phục vụ một kết nối mỗi lần. Với https (Cloudflare) thì giữ kết nối
            # để các lệnh sau không phải bắt tay TLS lại từ đầu.
            headers["Connection"] = "close"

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
    state = {}   # trạng thái mới nhất mà ESP trả về trong phản hồi (firmware mới)

    for l in leds:
        url = f"{base_url()}/led{l}/{status}"
        response = call_esp(url)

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
        try:
            data = response.json()
            # Chỉ tin trạng thái của đèn vừa điều khiển: khi gửi song song, trạng thái các đèn
            # khác trong cùng phản hồi có thể đã cũ.
            if isinstance(data, dict) and data.get(f"led{l}") in ("ON", "OFF"):
                state[f"led{l}"] = data[f"led{l}"]
        except Exception:
            pass

    return {
        "content": f"Đã {status} LED {led}",
        "image": [],
        "state": state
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
