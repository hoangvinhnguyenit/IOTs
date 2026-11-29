import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.web import create_app

# Vercel yêu cầu biến tên "app"
app = create_app()
