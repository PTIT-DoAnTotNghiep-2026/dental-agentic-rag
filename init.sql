-- Kích hoạt extension pgvector cho PostgreSQL
CREATE EXTENSION IF NOT EXISTS vector;

-- Tạo bảng lưu trữ chunks tri thức nha khoa
CREATE TABLE IF NOT EXISTS dental_clinic_knowledge (
    id BIGSERIAL PRIMARY KEY,
    chunk_id VARCHAR(100) UNIQUE NOT NULL,      -- Ví dụ: qd3108-01#003, msd-sau-rang#012
    source VARCHAR(50) NOT NULL,               -- qd3108, msd, vinmec, europepmc...
    title TEXT,                                -- Tiêu đề bài viết
    heading TEXT,                              -- Đường dẫn mục phân cấp
    text TEXT NOT NULL,                        -- Nội dung gốc để LLM đọc và sinh câu trả lời
    embed_text TEXT NOT NULL,                  -- Nội dung có ngữ cảnh [title > heading\ntext]
    topics TEXT[] DEFAULT '{}',                -- Mảng nhóm bệnh: {'sau-rang', 'e-buot'}
    metadata JSONB DEFAULT '{}'::jsonb,        -- url, lang, license, chars, doc_id...
    
    -- Cột vector 1024 chiều (chuẩn mô hình BAAI/bge-m3)
    embedding vector(1024),
    
    -- Cột Full-text Search tự động sinh từ embed_text cho tìm kiếm lai BM25 / Keyword
    fts_tokens tsvector GENERATED ALWAYS AS (to_tsvector('simple', embed_text)) STORED,
    
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 1. Chỉ mục HNSW cho tìm kiếm Vector (Cosine similarity)
CREATE INDEX IF NOT EXISTS idx_dental_knowledge_embedding 
ON dental_clinic_knowledge 
USING hnsw (embedding vector_cosine_ops);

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
