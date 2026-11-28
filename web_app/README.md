# Web app

Giao diện hỏi đáp cho hệ thống Agentic RAG nha khoa. Backend FastAPI phục vụ API và giao diện React đã build sẵn
(`frontend/dist/`) trong một tiến trình, nên khi chạy không cần Node.js.

- Người dùng có tài khoản (quyền `user` hoặc `admin`). Lịch sử trò chuyện lưu trong PostgreSQL.
- Mỗi câu hỏi được trả lời độc lập: pipeline không nhận các câu trước. Cuộc trò chuyện chỉ dùng để nhóm tin nhắn.
- Người dùng thường chỉ nhận câu trả lời. Trace của pipeline (route, các vòng tìm kiếm, đoạn tài liệu, CHECK, thời
  gian) được lưu kèm mỗi câu trả lời và chỉ hiện ở trang quản trị `/admin`.

## Cấu trúc

```
web_app/
  run_app.py              khởi chạy uvicorn
  requirements.txt        thư viện của web app
  backend/
    main.py               kiểm tra bảng, tạo admin, nạp pipeline, phục vụ giao diện
    api/                  auth, conversations, chat (SSE), admin, health
    core/                 settings, auth (cookie phiên), jobs (hàng đợi pipeline), mock_pipeline, security
    db/                   kết nối và truy vấn PostgreSQL
  frontend/
    src/pages/            LoginPage, ChatPage, AdminPage
    src/features/shell/   khung chung: menu bên trái, tiêu đề trang, trạng thái hệ thống
    src/features/chat/    trạng thái chat (context) và các phần của màn hình chat
    src/components/       TraceView, icons (SVG vẽ tay)
    dist/                 bản build để backend phục vụ
```

## Chuẩn bị

1. PostgreSQL của dự án: `docker compose up -d postgres` ở thư mục gốc. Các bảng của web app (`app_users`,
   `app_sessions`, `chat_conversations`, `chat_messages`) nằm ở mục 6 của `init.sql`, nên database tạo mới đã có sẵn.
   Với database có từ trước, tạo các bảng này một lần (không đụng tới dữ liệu khác):

   ```bash
   python -m web_app.backend.db.database
   ```

   Khi khởi động, app chỉ kiểm tra các bảng này và dừng nếu thiếu bảng hoặc không kết nối được DB.

   Với pipeline thật, app nạp kho tri thức của Tool 1 vào cùng database: khoảng 22.500 đoạn văn của 5 nhóm bệnh và
   vector của mô hình nhúng từng nhóm (bảng `dental_clinic_knowledge`, `chunk_embeddings`, `kb_group_chunks`). Lần
   khởi động đầu mất vài phút; các lần sau bỏ qua nhóm có dữ liệu không đổi. Tool 1 tìm trên kho này bằng pgvector
   (xem [system/README.md](../system/README.md#hai-bản-tool-1)).
2. `.env` ở thư mục gốc (sao chép từ `.env.example`): `POSTGRES_*` và tài khoản quản trị
   `ADMIN_USERNAME`, `ADMIN_PASSWORD`. Tài khoản này được tạo nếu chưa có. Nếu đã có, app chỉ đảm bảo quyền admin và
   không đổi mật khẩu.
3. Thư viện Python, chạy ở thư mục gốc:

   ```bash
   pip install -r web_app/requirements.txt
   pip install -e system              # package dental_rag; pipeline thật: pip install -e "system[model,db]"
   ```

## Chạy

Pipeline giả (không cần GPU, Ollama; dùng để phát triển giao diện):

```bash
python web_app/run_app.py --mock
```

Pipeline thật (Ollama phiên bản 0.40.16 trở lên đang chạy, GPU cho mô hình nhúng):

```bash
python web_app/run_app.py
```

Giao diện ở `http://127.0.0.1:8000`, tài liệu API ở `/docs`. Khi pipeline thật không khởi tạo được (ví dụ Ollama chưa
chạy, không tải được mô hình), app dừng và in lý do; app không tự chuyển sang pipeline giả. Pipeline giả chỉ chạy với
`--mock` (hoặc `MOCK_PIPELINE=1`); trace của các câu trả lời đó có `mock: true` và được đánh dấu ở trang quản trị.

## API

| Phương thức, đường dẫn | Quyền | Mô tả |
|---|---|---|
| `POST /api/auth/register` | công khai | `{username, password}`; tạo tài khoản `user` và đăng nhập |
| `POST /api/auth/login`, `POST /api/auth/logout` | công khai | đặt hoặc xóa cookie phiên (HttpOnly, 7 ngày) |
| `GET /api/auth/me` | user | người dùng hiện tại |
| `GET /api/conversations` | user | cuộc trò chuyện của chính mình |
| `GET /api/conversations/{id}` | chủ sở hữu | tin nhắn (không có trace); `pending` khi câu trả lời còn đang chạy |
| `DELETE /api/conversations/{id}` | chủ sở hữu | xóa mềm: ẩn với người dùng, vẫn hiện ở trang quản trị |
| `POST /api/chat` | user | `{question, conversation_id?}`; trả SSE |
| `GET /api/admin/conversations` | admin | mọi cuộc trò chuyện; lọc `username`, `outcome`; `limit`, `offset` |
| `GET /api/admin/conversations/{id}` | admin | tin nhắn kèm `trace`, `outcome`, `latency_ms`, `error` |
| `GET /api/admin/users` | admin | danh sách người dùng |
| `GET /api/health` | công khai | trạng thái pipeline, Ollama, DB, GPU |

Sự kiện SSE của `/api/chat`:

- `conversation`: `{conversation_id}`, gửi đầu tiên (cuộc mới được tạo khi không truyền id).
- `progress`: `{stage}` thuộc `queued`, `route`, `search`, `check`, `answer`. Chỉ có tên bước, không kèm dữ liệu.
- `final`: `{message_id, content, tone}`; `tone = "warning"` với câu trả lời bị chặn vì an toàn.
- `error`: `{message}` (thông báo chung; chi tiết lỗi chỉ lưu cho admin).
- `done`.

Pipeline chạy trong một luồng riêng, mỗi lúc một câu hỏi, tối đa `MAX_QUEUE_SIZE` câu chờ. Khi hàng đợi đầy, API trả
503 và không lưu gì. Khi người dùng đóng trang giữa chừng, pipeline vẫn chạy hết và lưu câu trả lời.

## Phát triển giao diện

```bash
cd web_app/frontend
npm ci
npm run dev      # http://localhost:5173, chuyển /api sang backend ở cổng 8000
npm run build    # cập nhật dist/
```

Giao diện dùng bảng màu "Trời & Tím" (trời `#3468F0`, tím `#7C68F6`, nền `#ECF1FA`) với bề mặt kính mờ (`.glass`),
định nghĩa bằng biến CSS trong `src/index.css` và tự đổi theo chế độ sáng/tối của hệ điều hành. Không dùng thư viện
icon; logo và icon vẽ tay nằm trong `src/components/icons.tsx`. Font Be Vietnam Pro và JetBrains Mono được đóng gói
qua `@fontsource`, nên chạy được khi không có mạng.

Sau khi đăng nhập, mọi trang nằm trong `features/shell/AppShell.tsx`: menu bên trái (`NavSidebar.tsx`, mở rộng hoặc
thu gọn chỉ còn icon, nhớ lựa chọn trong trình duyệt; admin có thêm nhóm "Quản trị") và khung nội dung bên phải.
Trạng thái chat nằm trong provider `features/chat/context.tsx`; các phần `Thread`, `Composer`, `TopicsPanel` đọc từ
context. Breakpoint `short` (chiều cao dưới 760 px) thu gọn khoảng trống và thẻ phụ trên màn hình thấp.

## Kiểm thử

```bash
python -m pytest tests/test_web_api.py -v
```

Test dùng database `<POSTGRES_DB>_test` trên cùng server (tự tạo), hoặc `TEST_DATABASE_URL` nếu có. Không kết nối được
PostgreSQL thì test được bỏ qua.
