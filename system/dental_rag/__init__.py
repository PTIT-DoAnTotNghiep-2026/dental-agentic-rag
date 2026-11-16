"""Hệ thống hỏi đáp Agentic RAG nha khoa: ROUTE -> Tool 1 / Tool 2 -> CHECK -> ANSWER.

Các module:
    config     Cấu hình của hệ thống: tài khoản Hugging Face, nhóm bệnh, tham số tìm kiếm, JSON schema của ROUTE / CHECK, luật an toàn và các câu trả lời cố định.
    common     Hàm dùng chung: ghi log, đọc JSONL, chuẩn hóa vector, thống kê độ trễ, cắt đoạn văn, GPU và thông tin máy.
    assets     Tải dữ liệu và mô hình từ Hugging Face vào thư mục làm việc.
    embedding  Mô hình nhúng bge-m3 và vector chunk lưu trên đĩa.
    search     BM25, tìm vector chính xác và gộp danh sách bằng Reciprocal Rank Fusion.
    llm        LLM điều phối: chạy bằng transformers hoặc Ollama, đọc JSON đầu ra, system prompt của 3 chế độ.
    rules      Luật kiểm tra đầu ra của LLM điều phối, dùng cho cả luồng xử lý và phần chấm điểm.
    tool2      Tool 2: API y khoa mở theo chuỗi nguồn.
    retriever  Tool 1: tìm kiếm lai (vector + BM25, gộp RRF) trên kho của từng nhóm bệnh, tách theo ngôn ngữ.
    pipeline   Luồng xử lý một câu hỏi: ROUTE -> (CSDL hỏi đáp) -> Tool 1 / Tool 2 -> CHECK (+ truy vấn lại) -> ANSWER.
    qa_store   CSDL hỏi đáp trên PostgreSQL + pgvector (tra sau ROUTE).
"""
