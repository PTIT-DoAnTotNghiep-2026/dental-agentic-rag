-- =====================================================================
-- init.sql: cơ sở dữ liệu Agentic RAG nha khoa
-- Gồm: kho tri thức + vector, cache Q&A (exact + semantic), nạp đoạn từ Tool 2.
-- Yêu cầu: PostgreSQL >= 14, pgvector >= 0.5 (HNSW).
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------
-- 1. Kho tri thức: đoạn tài liệu (curated) và đoạn nạp từ API ngoài (Tool 2)
-- ---------------------------------------------------------------------
CREATE TABLE dental_clinic_knowledge (
    id           BIGSERIAL PRIMARY KEY,
    chunk_id     VARCHAR(255) UNIQUE NOT NULL,   -- vd: qd3108-01#003, msd-sau-rang#012, pmid-123#a1b2c3d4
    source       VARCHAR(50)  NOT NULL,          -- qd3108, msd, vinmec, tamanh, europepmc, pubmed, openfda...
    lang         VARCHAR(10)  NOT NULL DEFAULT 'vi', -- 'vi' | 'en' (tách riêng tối ưu 2 luồng song song query_vi & query_en)
    title        TEXT,
    heading      TEXT,                           -- Tiêu đề > Mục lớn > Mục con
    text         TEXT NOT NULL,                  -- nội dung gốc để LLM đọc
    embed_text   TEXT NOT NULL,                  -- [title > heading\ntext] dùng để mã hóa vector
    topics       TEXT[] DEFAULT '{}',            -- {'sau-rang','e-buot'}
    metadata     JSONB  DEFAULT '{}'::jsonb,     -- url, license, chars, doc_id...
    fts_tokens   tsvector GENERATED ALWAYS AS (to_tsvector('simple', embed_text)) STORED,
    created_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    -- nguồn gốc và vòng đời
    origin       TEXT NOT NULL DEFAULT 'curated',   -- 'curated' | 'api_ingested'
    status       TEXT NOT NULL DEFAULT 'active',    -- 'active' | 'quarantined' | 'retired'
    ext_id_type  TEXT,                              -- 'pmid' | 'pmcid' | 'doi' | 'openfda_set_id'
    ext_id       TEXT,
    content_hash TEXT,                              -- sha256 hex của text đã chuẩn hóa
    ingested_at  TIMESTAMPTZ,
    ingest_meta  JSONB,                             -- {"api":"pubmed","api_query":"...","check_verdict":"sufficient",
                                                    --  "route_groups":["sau-rang"],"topics_source":"route"}

    CONSTRAINT chk_dck_lang     CHECK (lang IN ('vi', 'en')),
    CONSTRAINT chk_dck_origin   CHECK (origin IN ('curated', 'api_ingested')),
    CONSTRAINT chk_dck_status   CHECK (status IN ('active', 'quarantined', 'retired')),
    CONSTRAINT chk_dck_ext_pair CHECK ((ext_id IS NULL) = (ext_id_type IS NULL)),
    -- đoạn nạp từ API bắt buộc có định danh ngoài, hash, thời điểm nạp và license
    CONSTRAINT chk_dck_ingested_provenance CHECK (
        origin <> 'api_ingested'
        OR (ext_id IS NOT NULL AND content_hash IS NOT NULL
            AND ingested_at IS NOT NULL AND metadata ? 'license')
    )
);
CREATE INDEX idx_dck_fts         ON dental_clinic_knowledge USING gin (fts_tokens);              -- BM25/từ khóa
CREATE INDEX idx_dck_topics      ON dental_clinic_knowledge USING gin (topics);                  -- lọc theo nhóm bệnh
CREATE INDEX idx_dck_lang_source ON dental_clinic_knowledge (lang, source);                      -- phân vùng truy xuất song ngữ
CREATE INDEX idx_dck_source      ON dental_clinic_knowledge (source);
CREATE INDEX idx_dck_ext         ON dental_clinic_knowledge (ext_id_type, ext_id) WHERE ext_id IS NOT NULL;
CREATE INDEX idx_dck_hash        ON dental_clinic_knowledge (content_hash)        WHERE content_hash IS NOT NULL;
CREATE INDEX idx_dck_origin      ON dental_clinic_knowledge (origin)              WHERE origin <> 'curated';

-- ---------------------------------------------------------------------
-- 2. Vector của chunk (mỗi chunk có một vector cho mỗi model)
-- ---------------------------------------------------------------------
CREATE TABLE chunk_embeddings (
    chunk_id   VARCHAR(255) NOT NULL REFERENCES dental_clinic_knowledge (chunk_id) ON DELETE CASCADE,
    model      VARCHAR(100) NOT NULL,            -- 'bge-m3', 'bge-m3-ft-sau-rang', ...
    embedding  vector(1024) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (chunk_id, model)
);
-- HNSW riêng cho từng model (partial index); truy vấn phải có WHERE model = '<tên model>' đúng nguyên văn
CREATE INDEX idx_ce_hnsw_base            ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3';
CREATE INDEX idx_ce_hnsw_sau_rang        ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3-ft-sau-rang';
CREATE INDEX idx_ce_hnsw_viem_loi        ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3-ft-viem-loi';
CREATE INDEX idx_ce_hnsw_viem_quanh_rang ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3-ft-viem-quanh-rang';
CREATE INDEX idx_ce_hnsw_e_buot          ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3-ft-e-buot';
CREATE INDEX idx_ce_hnsw_hoi_mieng       ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WHERE model = 'bge-m3-ft-hoi-mieng';

-- Nhóm bệnh -> model embedding, để DB biết chunk nào còn thiếu vector
CREATE TABLE embedding_model_map (
    topic TEXT NOT NULL,
    model TEXT NOT NULL,
    PRIMARY KEY (topic, model)
);
INSERT INTO embedding_model_map (topic, model) VALUES
    ('sau-rang',        'bge-m3-ft-sau-rang'),
    ('viem-loi',        'bge-m3-ft-viem-loi'),
    ('viem-quanh-rang', 'bge-m3-ft-viem-quanh-rang'),
    ('e-buot',          'bge-m3-ft-e-buot'),
    ('hoi-mieng',       'bge-m3-ft-hoi-mieng');
-- Nếu truy xuất còn dùng cả 'bge-m3' gốc cho chunk thì thêm dòng ('<topic>', 'bge-m3') cho từng topic.

-- Worker nền đọc view này, sinh vector rồi INSERT vào chunk_embeddings
CREATE VIEW v_chunks_missing_embedding AS
SELECT DISTINCT k.chunk_id, m.model
FROM dental_clinic_knowledge k
CROSS JOIN LATERAL unnest(k.topics) AS t(topic)
JOIN embedding_model_map m ON m.topic = t.topic
LEFT JOIN chunk_embeddings e ON e.chunk_id = k.chunk_id AND e.model = m.model
WHERE k.status = 'active'
  AND e.chunk_id IS NULL;

-- ---------------------------------------------------------------------
-- 3. Cache Q&A. Tách khỏi kho tri thức để câu trả lời của LLM không quay lại làm bằng chứng.
-- ---------------------------------------------------------------------
CREATE TABLE qa_entries (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    answer_text      TEXT        NOT NULL,                 -- thân câu trả lời, KHÔNG có [n]
    answer_lang      TEXT        NOT NULL DEFAULT 'vi',
    topics           TEXT[]      NOT NULL DEFAULT '{}',    -- groups từ ROUTE
    tools_used       TEXT[]      NOT NULL DEFAULT '{}',    -- {'tool1','tool2'}
    sources          JSONB       NOT NULL DEFAULT '[]',    -- ảnh chụp danh mục tham khảo để hiển thị
    route_output     JSONB,                                -- JSON ROUTE gốc, để truy vết
    check_verdict    TEXT        NOT NULL,                 -- 'sufficient' | 'partial' | 'insufficient'
    rules_passed     BOOLEAN     NOT NULL,                 -- đạt 100% luật an toàn
    rule_results     JSONB       NOT NULL DEFAULT '{}',    -- chi tiết từng luật
    pipeline_version TEXT        NOT NULL,                 -- vd 'qwen3.5-4b-orch-v1+bge-m3-ft-v1'
    status           TEXT        NOT NULL DEFAULT 'active',-- 'active' | 'stale' | 'retired'
    expires_at       TIMESTAMPTZ,                          -- đặt cho câu trả lời dùng Tool 2
    reviewed_by      TEXT,                                 -- nha sĩ duyệt (nếu có)
    reviewed_at      TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_qae_status  CHECK (status IN ('active', 'stale', 'retired')),
    CONSTRAINT chk_qae_verdict CHECK (check_verdict IN ('sufficient', 'partial', 'insufficient')),
    CONSTRAINT chk_qae_sources_array CHECK (jsonb_typeof(sources) = 'array'),
    -- chỉ cache khi CHECK = sufficient, qua 100% luật, có ít nhất một nguồn
    CONSTRAINT chk_qae_active_quality CHECK (
        status <> 'active'
        OR (check_verdict = 'sufficient' AND rules_passed AND jsonb_array_length(sources) >= 1)
    ),
    -- thân câu trả lời không chứa chỉ mục trích dẫn [1], [2]...
    CONSTRAINT chk_qae_no_citation CHECK (answer_text !~ '\[[0-9]+\]'),
    -- chỉ cache câu hỏi lành tính (khẩn cấp/kê đơn/chẩn đoán dùng kịch bản cố định)
    CONSTRAINT chk_qae_safety_none CHECK (route_output IS NULL OR route_output->>'safety' = 'none')
);
CREATE INDEX idx_qae_status ON qa_entries (status) WHERE status <> 'active';
CREATE INDEX idx_qae_topics ON qa_entries USING gin (topics);

-- Mọi cách hỏi dẫn tới một câu trả lời (1 entry : N câu hỏi)
CREATE TABLE qa_questions (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entry_id         BIGINT       NOT NULL REFERENCES qa_entries (id) ON DELETE CASCADE,
    question_raw     TEXT         NOT NULL,
    question_norm    TEXT         NOT NULL,   -- NFC, chữ thường, gộp khoảng trắng, bỏ dấu câu; GIỮ dấu tiếng Việt
    norm_hash        TEXT         NOT NULL,   -- sha256 hex của question_norm (Mức 1: exact match)
    embedding        vector(1024) NOT NULL,   -- Mức 2: vector của question_norm
    embedding_model  TEXT         NOT NULL DEFAULT 'bge-m3',   -- model GỐC; mọi dòng phải cùng một model
    guard_tokens     TEXT[]       NOT NULL DEFAULT '{}',       -- từ khóa làm đổi bản chất: 'mang-thai','tre-em','amoxicillin'
    is_canonical     BOOLEAN      NOT NULL DEFAULT false,
    is_active        BOOLEAN      NOT NULL DEFAULT true,       -- bản sao của qa_entries.status = 'active' (trigger đồng bộ)
    source           TEXT         NOT NULL DEFAULT 'pipeline', -- 'pipeline' | 'alias_auto' | 'alias_manual'
    sim_to_canonical REAL,                                     -- chỉ có với alias, để kiểm toán
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT chk_qaq_source CHECK (source IN ('pipeline', 'alias_auto', 'alias_manual'))
);
CREATE UNIQUE INDEX uq_qaq_norm_hash ON qa_questions (norm_hash);                    -- exact match + ghi idempotent
CREATE UNIQUE INDEX uq_qaq_canonical ON qa_questions (entry_id) WHERE is_canonical;  -- mỗi entry đúng một câu gốc
CREATE INDEX        idx_qaq_entry    ON qa_questions (entry_id);
-- ANN chỉ trên bản ghi đang hiệu lực; truy vấn phải có "WHERE is_active" đúng nguyên văn
CREATE INDEX idx_qaq_embedding ON qa_questions USING hnsw (embedding vector_cosine_ops) WHERE is_active;

-- Liên kết entry -> chunk nguồn, để vô hiệu hóa khi tài liệu đổi
CREATE TABLE qa_entry_chunks (
    entry_id BIGINT       NOT NULL REFERENCES qa_entries (id) ON DELETE CASCADE,
    chunk_id VARCHAR(255) NOT NULL REFERENCES dental_clinic_knowledge (chunk_id) ON DELETE CASCADE,
    position INT          NOT NULL,   -- thứ tự trong danh mục tham khảo
    PRIMARY KEY (entry_id, chunk_id)
);
CREATE INDEX idx_qaec_chunk ON qa_entry_chunks (chunk_id);

-- Nhật ký tra cache, dữ liệu để hiệu chỉnh ngưỡng cosine (không đếm hit trên chính dòng cache)
CREATE TABLE qa_lookup_log (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asked_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    question_norm    TEXT        NOT NULL,
    decision         TEXT        NOT NULL,
    best_question_id BIGINT REFERENCES qa_questions (id) ON DELETE SET NULL,
    best_similarity  REAL,
    guard_tokens     TEXT[],
    latency_ms       INT,
    feedback         TEXT,       -- gán tay khi hiệu chỉnh ngưỡng
    CONSTRAINT chk_qll_decision CHECK (decision IN
        ('hit_exact', 'hit_semantic', 'miss', 'rejected_guard', 'rejected_threshold')),
    CONSTRAINT chk_qll_feedback CHECK (feedback IS NULL OR feedback IN ('correct', 'wrong_match'))
);
CREATE INDEX idx_qll_asked_at ON qa_lookup_log (asked_at);

-- ---------------------------------------------------------------------
-- 4. Trigger giữ nhất quán
-- ---------------------------------------------------------------------
-- 4.1 Câu hỏi mới thừa hưởng trạng thái của entry
CREATE FUNCTION trg_qaq_set_active() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    SELECT (status = 'active') INTO NEW.is_active FROM qa_entries WHERE id = NEW.entry_id;
    RETURN NEW;
END $$;
CREATE TRIGGER qaq_set_active BEFORE INSERT ON qa_questions
    FOR EACH ROW EXECUTE FUNCTION trg_qaq_set_active();

-- 4.2 Entry đổi trạng thái -> đồng bộ is_active của các câu hỏi
CREATE FUNCTION trg_qae_sync_active() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        UPDATE qa_questions SET is_active = (NEW.status = 'active') WHERE entry_id = NEW.id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER qae_sync_active BEFORE UPDATE ON qa_entries
    FOR EACH ROW EXECUTE FUNCTION trg_qae_sync_active();

-- 4.3 Chunk nguồn bị xóa / sửa nội dung / ngừng hiệu lực -> câu trả lời phụ thuộc thành 'stale'
CREATE FUNCTION trg_dck_stale_dependents() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE'
       OR NEW.status <> 'active'
       OR NEW.text IS DISTINCT FROM OLD.text THEN
        UPDATE qa_entries e SET status = 'stale'
        FROM qa_entry_chunks c
        WHERE c.chunk_id = OLD.chunk_id AND c.entry_id = e.id AND e.status = 'active';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dck_stale_on_delete BEFORE DELETE ON dental_clinic_knowledge
    FOR EACH ROW EXECUTE FUNCTION trg_dck_stale_dependents();
CREATE TRIGGER dck_stale_on_update AFTER UPDATE OF text, status ON dental_clinic_knowledge
    FOR EACH ROW EXECUTE FUNCTION trg_dck_stale_dependents();

-- ---------------------------------------------------------------------
-- 5. Hàm tra cache: exact trước, rồi semantic, trong một lần gọi.
--    p_guard: guard_tokens của câu hỏi mới (ứng dụng tự trích bằng từ điển).
--    Semantic hit chỉ hợp lệ khi tập guard_tokens TRÙNG HẲN (không phân biệt thứ tự) và sim >= p_threshold.
--    p_threshold = 0.95 chỉ là giá trị giữ chỗ; phải hiệu chỉnh bằng qa_lookup_log.
-- ---------------------------------------------------------------------
CREATE FUNCTION qa_cache_lookup(
    p_norm_hash  TEXT,
    p_embedding  vector(1024),
    p_guard      TEXT[],
    p_threshold  REAL DEFAULT 0.95,
    p_k          INT  DEFAULT 5
) RETURNS TABLE (entry_id BIGINT, question_id BIGINT, match_type TEXT, similarity REAL)
LANGUAGE sql STABLE AS $$
    WITH exact AS (
        SELECT q.entry_id, q.id AS question_id, 'exact'::text AS match_type, 1.0::real AS similarity
        FROM qa_questions q
        JOIN qa_entries e ON e.id = q.entry_id
        WHERE q.norm_hash = p_norm_hash
          AND q.is_active
          AND (e.expires_at IS NULL OR e.expires_at > now())
        LIMIT 1
    ), ann AS (
        SELECT q.entry_id, q.id AS question_id,
               (1 - (q.embedding <=> p_embedding))::real AS similarity,
               q.guard_tokens
        FROM qa_questions q
        WHERE q.is_active
        ORDER BY q.embedding <=> p_embedding
        LIMIT p_k
    )
    SELECT x.entry_id, x.question_id, x.match_type, x.similarity FROM exact x
    UNION ALL
    (SELECT a.entry_id, a.question_id, 'semantic'::text, a.similarity
     FROM ann a
     JOIN qa_entries e ON e.id = a.entry_id
     WHERE NOT EXISTS (SELECT 1 FROM exact)
       AND a.similarity >= p_threshold
       AND a.guard_tokens @> p_guard AND a.guard_tokens <@ p_guard
       AND (e.expires_at IS NULL OR e.expires_at > now())
     ORDER BY a.similarity DESC
     LIMIT 1);
$$;
