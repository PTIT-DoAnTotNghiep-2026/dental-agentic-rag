# 🦷 Dental Agentic RAG - Web Application

Tài liệu hướng dẫn triển khai và vận hành ứng dụng Web phục vụ đồ án tốt nghiệp **Dental Agentic RAG (Trợ lý Tư vấn Nha khoa Thông minh Đa tầng)**.

---

## 📌 1. Tổng quan Kiến trúc

Ứng dụng được thiết kế theo nguyên tắc **Gọn nhẹ - Độc lập - Tối ưu tài nguyên máy tính cá nhân**:

- **Backend:** FastAPI (Python 3.13), cung cấp REST API và Server-Sent Events (SSE) để truyền dữ liệu thời gian thực theo từng bước suy luận của Agent.
- **Frontend:** React 19 + TypeScript + Tailwind CSS, đóng gói sẵn (pre-compiled SPA) vào thư mục `dist/` (tổng kích thước chỉ ~85 KB gzipped).
- **Mô hình triển khai:** **Single-Process**. Khi chạy thật, chỉ cần duy nhất 1 tiến trình Python (`uvicorn`) phục vụ toàn bộ API và tệp tĩnh giao diện người dùng, **hoàn toàn không cần chạy Node.js trong môi trường triển khai**.
- **Bộ nhớ đệm:** Đảm bảo toàn bộ cache của Hugging Face và PyTorch được cô lập tại ổ D (`.hf_cache/`), không làm đầy ổ C của hệ điều hành.

---

## 🚀 2. Hướng dẫn Khởi chạy Nhanh

### Yêu cầu tiên quyết:
- Đã cài đặt môi trường ảo Python tại `data_pipeline/.venv` (đã có PyTorch, FastAPI, Uvicorn, SSE-Starlette).
- Đã cấu hình tệp `.env` tại thư mục gốc `dental-agentic-rag/` (sao chép từ `.env.example`).

---

### Cách 1: Chạy Thử nghiệm (Chế độ Mock - Không cần GPU, không cần Ollama)
Dành cho việc kiểm tra giao diện, sửa frontend, hoặc máy của thành viên không có GPU rời:

```bash
# Từ thư mục gốc dental-agentic-rag:
.\data_pipeline\.venv\Scripts\python.exe web_app/run_app.py --mock
```

- **Giao diện Web:** [http://127.0.0.1:8000](http://127.0.0.1:8000)
- **Tài liệu Swagger:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

---

### Cách 2: Chạy Thực tế Đầy đủ (Pipeline thật với GPU + Ollama)
Dành cho việc demo trực tiếp với mô hình Qwen3.5-4B LoRA Orchestrator và mô hình nhúng BGE-M3 fine-tuned:

1. **Khởi động Ollama:**
   ```bash
   ollama serve
   ```
2. **Khởi chạy Web App:**
   ```bash
   .\data_pipeline\.venv\Scripts\python.exe web_app/run_app.py
   ```
3. Truy cập [http://127.0.0.1:8000](http://127.0.0.1:8000).

---

## 📡 3. Đặc tả API

### 1. `POST /api/chat` (Server-Sent Events)
Gửi câu hỏi tư vấn nha khoa và nhận về luồng sự kiện theo từng bước của Agent.

- **Request Body (JSON):**
  ```json
  {
    "query": "Tôi bị ê buốt răng khi uống nước đá lạnh",
    "topic_override": "e-buot",
    "mode": "expert"
  }
  ```
- **Luồng sự kiện SSE (`text/event-stream`):**
  - `event: queued` — Vị trí trong hàng đợi tuần tự.
  - `event: route` — Phân loại an toàn, nhóm bệnh lý và chiến lược truy hồi.
  - `event: cache` — Trạng thái tra cứu Semantic Cache trên pgvector.
  - `event: gather` — Thu hồi tài liệu lâm sàng từ BGE-M3 (Tool 1) và openFDA/PubMed (Tool 2).
  - `event: check` — Kiểm định an toàn y tế và mức độ đầy đủ của bằng chứng.
  - `event: retry` — Hồi quy tinh chỉnh ngữ cảnh (nếu bằng chứng ban đầu chưa đủ).
  - `event: final` — Toàn bộ câu trả lời, phân tách phần chuyên môn, lưu ý khám và danh sách trích dẫn.
  - `event: done` — Kết thúc luồng suy luận.

### 2. `GET /api/health`
Kiểm tra tính sẵn sàng của hệ thống, trạng thái kết nối Ollama, CSDL PostgreSQL và bộ nhớ GPU VRAM.

### 3. `POST /api/feedback`
Ghi nhận phản hồi đánh giá chất lượng câu trả lời từ người dùng vào tệp `user_feedback.jsonl`.

---

## 🛠️ 4. Phát triển và Biên dịch Giao diện (Frontend)

Nếu thành viên muốn chỉnh sửa giao diện React trong thư mục `web_app/frontend/`:

1. **Cài đặt thư viện:**
   ```bash
   cd web_app/frontend
   npm install
   ```
2. **Chạy server phát triển (HMR):**
   ```bash
   npm run dev
   ```
   *(Truy cập `http://localhost:5173`, tự động proxy sang FastAPI port 8000).*
3. **Biên dịch sản phẩm (Production Build):**
   ```bash
   npm run build
   ```
   *(Tự động cập nhật các tệp tĩnh vào `web_app/frontend/dist/` để FastAPI phục vụ).*

---

## 🧪 5. Kiểm thử Tự động (Automated Testing)

Chạy bộ kiểm thử tự động toàn diện cho Web API:

```bash
.\data_pipeline\.venv\Scripts\python.exe -m pytest tests/test_web_api.py -v
```
