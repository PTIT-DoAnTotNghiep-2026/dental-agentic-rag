-- Kích hoạt extension pgvector cho PostgreSQL
CREATE EXTENSION IF NOT EXISTS vector;

-- Tạo bảng lưu trữ chunks tri thức nha khoa
CREATE TABLE IF NOT EXISTS dental_clinic_knowledge (
    id BIGSERIAL PRIMARY KEY,
    chunk_id VARCHAR(255) UNIQUE NOT NULL,      -- Ví dụ: qd3108-01#003, msd-sau-rang#012 (id dài nhất hiện tại 113 ký tự)
    source VARCHAR(50) NOT NULL,               -- qd3108, msd, vinmec, europepmc...
    title TEXT,                                -- Tiêu đề bài viết
    heading TEXT,                              -- Đường dẫn mục phân cấp
    text TEXT NOT NULL,                        -- Nội dung gốc để LLM đọc và sinh câu trả lời
    embed_text TEXT NOT NULL,                  -- Nội dung có ngữ cảnh [title > heading\ntext], là văn bản được mã hóa
    topics TEXT[] DEFAULT '{}',                -- Mảng nhóm bệnh: {'sau-rang', 'e-buot'}
    metadata JSONB DEFAULT '{}'::jsonb,        -- url, lang, license, chars, doc_id...

    -- Cột Full-text Search tự động sinh từ embed_text cho tìm kiếm lai BM25 / Keyword
    fts_tokens tsvector GENERATED ALWAYS AS (to_tsvector('simple', embed_text)) STORED,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Vector của chunk, mỗi mô hình embedding một dòng. Mỗi nhóm bệnh có một mô hình fine-tune riêng, và vector của các
-- mô hình khác nhau không so sánh được với nhau, nên một chunk (có thể thuộc nhiều nhóm) có nhiều vector.
--   model = 'bge-m3'              mô hình gốc (đào hard negative, mốc so sánh trước fine-tune)
--   model = 'bge-m3-ft-sau-rang'  mô hình fine-tune của nhóm sâu răng, tương tự cho các nhóm khác
-- Nguồn: data/finetune/emb/<mô hình>/chunks.npy, dòng thứ i ứng với chunk_id ở dòng thứ i của chunks.jsonl.
CREATE TABLE IF NOT EXISTS chunk_embeddings (
    chunk_id VARCHAR(255) NOT NULL REFERENCES dental_clinic_knowledge (chunk_id) ON DELETE CASCADE,
    model VARCHAR(100) NOT NULL,
    embedding vector(1024) NOT NULL,           -- 1024 chiều (BAAI/bge-m3), đã chuẩn hóa độ dài 1
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (chunk_id, model)
);

-- 1. Chỉ mục HNSW cho tìm kiếm Vector (Cosine similarity), mỗi mô hình một chỉ mục từng phần (partial index).
-- Truy vấn phải có đúng điều kiện WHERE model = '<tên>' thì chỉ mục mới được dùng. Thêm mô hình mới:
--   CREATE INDEX IF NOT EXISTS idx_chunk_emb_<tên> ON chunk_embeddings
--   USING hnsw (embedding vector_cosine_ops) WHERE model = '<tên mô hình>';
CREATE INDEX IF NOT EXISTS idx_chunk_emb_bge_m3
ON chunk_embeddings
USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3';

-- 2. Chỉ mục GIN cho tìm kiếm từ khóa (Full-Text Search)
CREATE INDEX IF NOT EXISTS idx_dental_knowledge_fts
ON dental_clinic_knowledge
USING gin (fts_tokens);

-- 3. Chỉ mục GIN cho mảng topics (hỗ trợ lọc nhanh WHERE topics && ARRAY['sau-rang'])
CREATE INDEX IF NOT EXISTS idx_dental_knowledge_topics
ON dental_clinic_knowledge
USING gin (topics);

-- 4. Chỉ mục B-Tree cho nguồn dữ liệu (hỗ trợ lọc nhanh theo source)
CREATE INDEX IF NOT EXISTS idx_dental_knowledge_source
ON dental_clinic_knowledge (source);
