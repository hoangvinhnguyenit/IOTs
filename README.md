# CHATBOT - **PYTHON WEB**

## Mục Lục
[Khởi chạy project](#cài-môi-trường-ảo-và-setup-thư-viện)

[Khởi chạy project bằng `Docker` (nếu máy đã có docker)](#chạy-dự-án-bằng-dockerfile)

[Lưu ý dự án cần](#lưu-ý)

### Cài môi trường ảo và setup thư viện 
`Lưu ý`: 

* **Cài môi trường ảo**
```powershell
python -m venv .env
```

* **Active môi trường ảo**
```powershell
.env\Scripts\activate
```

* **Chạy lệnh cài toàn bộ thư viện cần thiết của dự án**
```powershell
pip install -r requirement.txt
```

* **Chạy dự án**
```
python main.py
```

Truy cập vào [localhost](http://localhost:80)

### Chạy dự án bằng Dockerfile
Hãy đảm bảo rằng `terminal` đang trỏ cùng thư mục với `dockerfile`
- **Build image**
```powershell
docker build -t ahihi:v1 .
```

- **Khởi chạy container**
```powershell
docker-compose up -d
```

Truy cập vào [localhost](http://localhost:80)

### Thư Mục Dư Án
```
📦fps_project
 ┣ 📂app
 ┃ ┣ 📂bot
 ┃ ┃ ┣ 📜declaration_funcs.json
 ┃ ┃ ┣ 📜declaration_funcs.py
 ┃ ┃ ┣ 📜function_handler.py
 ┃ ┃ ┣ 📜generate_content.py
 ┃ ┃ ┣ 📜generate_history_chat.py
 ┃ ┃ ┣ 📜generate_image.py
 ┃ ┃ ┣ 📜generate_video.py
 ┃ ┃ ┗ 📜__init__.py
 ┃ ┣ 📂services
 ┃ ┃ ┣ 📜send_mail.py
 ┃ ┃ ┗ 📜__init__.py
 ┃ ┣ 📜models.py
 ┃ ┗ 📜__init__.py
 ┣ 📂static
 ┃ ┣ 📂images
 ┃ ┃ ┣ 📜ahihi-logo.png
 ┃ ┃ ┣ 📜fps-logo.png
 ┃ ┃ ┗ 📜image-removebg-preview.png
 ┃ ┣ 📜highlight.code.css
 ┃ ┣ 📜scripts.js
 ┃ ┗ 📜style.css
 ┣ 📂templates
 ┃ ┣ 📜home.html
 ┃ ┣ 📜introduction.html
 ┃ ┗ 📜layout.html
 ┣ 📜docker-compose.yml
 ┣ 📜Dockerfile
 ┣ 📜main.py
 ┣ 📜requirement.txt
 ┗ 📜setup.py
```

### Lưu ý
Hãy đảm bảo rằng dự án bạn phải thỏa những điều kiện sau:
- Hãy trỏ `terminal/powershell` đúng thư mục của file main của dự án.
- Cài đặt toàn bộ thư viện mà dự án cần ở file [thư viện cần của dự án](./requirement.txt)
- Thiết lập các bộ phận cần thiết như (API keys, ...) tại file [setup.py](./setup.py)

## Đăng nhập và phân quyền

1. Đặt trong `.env`: `SECRET_KEY` (chuỗi ngẫu nhiên dài), `ADMIN_PASSWORD` (từ 8 ký tự).
2. Chạy `python main.py`, đăng nhập bằng tài khoản `admin`.
3. Vào **Phân quyền** để tạo thành viên và chọn thiết bị được phép.

Chạy máy cá nhân hoặc Docker: tài khoản lưu ở `data/users.json`.

Vercel chưa có Supabase (chế độ tạm): chỉ đặt `SECRET_KEY`, `ADMIN_USERNAME`,
`ADMIN_PASSWORD` rồi Redeploy. Chỉ có một tài khoản admin, không thêm/sửa được.

## Kết nối Supabase

1. Supabase > **SQL Editor**: chạy toàn bộ `supabase/schema.sql`.
2. Lấy **Project URL** (`https://<mã-dự-án>.supabase.co`) và **Secret key**
   (Project Settings > API Keys; `sb_secret_...` hoặc `service_role` cũ).
3. Đặt `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SECRET_KEY`, `ADMIN_USERNAME`,
   `ADMIN_PASSWORD` trong `.env` (máy cá nhân) hoặc Environment Variables (Vercel), rồi deploy lại.

Không đưa Secret key vào mã nguồn hoặc trình duyệt.

CSDL tạo trước khi có phân quyền chức năng: chạy thêm `supabase/002_features.sql`.

## Nhiệt độ, độ ẩm

1. Chạy `supabase/003_climate.sql` trong SQL Editor.
2. Trên máy luôn bật, cùng mạng với ESP32: `python collector.py`.
3. Trang **Nhiệt độ, độ ẩm** > bật thu dữ liệu và chọn chu kỳ (phút).
