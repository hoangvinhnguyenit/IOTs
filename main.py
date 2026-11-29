import os

from app.web import create_app

_app = create_app()

if __name__ == "__main__":
    # Chỉ bật debug khi tự đặt FLASK_DEBUG=1 (debug cho phép chạy mã từ xa).
    _app.run(host="0.0.0.0", port=8080, debug=os.getenv("FLASK_DEBUG") == "1")
