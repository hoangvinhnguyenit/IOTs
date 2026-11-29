"""Danh sách thiết bị. Thêm thiết bị mới (ví dụ quạt) thì khai báo ở đây
và bổ sung lệnh tương ứng trong services/call_esp8266.py."""

DEVICES = [
    {"id": "1", "name": "Đèn 1", "icon": "bi-lightbulb"},
    {"id": "2", "name": "Đèn 2", "icon": "bi-lightbulb"},
    {"id": "3", "name": "Đèn 3", "icon": "bi-lightbulb"},
    {"id": "4", "name": "Đèn 4", "icon": "bi-lightbulb"},
]
DEVICE_IDS = [d["id"] for d in DEVICES]
