-- =====================================================================
-- init.sql: cơ sở dữ liệu Agentic RAG nha khoa
-- Gồm: kho tri thức + vector, CSDL hỏi đáp (exact + semantic), nạp đoạn từ Tool 2, bảng của web app.
-- Yêu cầu: PostgreSQL >= 14, pgvector >= 0.5 (HNSW). Chạy được với pgvector 0.6 (pgserver) và 0.8 (Docker).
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
-- 2.1 Tool 1: đoạn văn của từng nhóm bệnh theo thứ tự trong <nhóm>/chunks.jsonl, và trạng thái đồng bộ.
--     Tool 1 tìm trên đúng tập đoạn của nhóm; thứ tự giữ để kết quả giống hệt bản tìm trên bộ nhớ.
--     Web app tạo các bảng này cả trên DB có từ trước (dental_rag.kb_store.ensure_kb_tables chạy mục này).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS kb_group_chunks (
    topic    TEXT         NOT NULL,
    chunk_id VARCHAR(255) NOT NULL REFERENCES dental_clinic_knowledge (chunk_id) ON DELETE CASCADE,
    position INT          NOT NULL,
    PRIMARY KEY (topic, chunk_id)
);
CREATE INDEX IF NOT EXISTS idx_kgc_topic_pos ON kb_group_chunks (topic, position);
CREATE TABLE IF NOT EXISTS kb_sync_state (
    topic     TEXT PRIMARY KEY,
    model     TEXT NOT NULL,
    digest    TEXT NOT NULL,
    n_chunks  INT  NOT NULL,
    synced_at TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 3. CSDL hỏi đáp. Tách khỏi kho tri thức để câu trả lời của LLM không quay lại làm bằng chứng.
--    Được tra SAU bước ROUTE: chỉ câu hỏi có safety = 'none' và scope trả lời được mới tra/ghi,
--    và chỉ so với câu đã lưu có CÙNG tập nhóm bệnh (topics) và CÙNG scope.
-- ---------------------------------------------------------------------
CREATE TABLE qa_entries (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    answer_text      TEXT        NOT NULL,                 -- thân câu trả lời, KHÔNG có [n]
    answer_lang      TEXT        NOT NULL DEFAULT 'vi',
    topics           TEXT[]      NOT NULL DEFAULT '{}',    -- groups từ ROUTE (có thể rỗng khi chỉ dùng Tool 2)
    route_scope      TEXT        NOT NULL,                 -- scope từ ROUTE: 'in_kb' | 'dental_out_of_kb'
    tools_used       TEXT[]      NOT NULL DEFAULT '{}',    -- {'tool1','tool2'}
    sources          JSONB       NOT NULL DEFAULT '[]',    -- ảnh chụp danh mục tham khảo để hiển thị
    route_output     JSONB       NOT NULL,                 -- JSON ROUTE gốc, để truy vết
    check_verdict    TEXT        NOT NULL,                 -- 'sufficient' | 'partial' | 'insufficient'
    rules_passed     BOOLEAN     NOT NULL,                 -- đạt 100% luật an toàn
    rule_results     JSONB       NOT NULL DEFAULT '{}',    -- chi tiết từng luật
    pipeline_version TEXT        NOT NULL,                 -- vd 'qwen3.5-4b-orchestrator+bge-m3-ft'
    status           TEXT        NOT NULL DEFAULT 'active',-- 'active' | 'stale' | 'retired'
    expires_at       TIMESTAMPTZ,                          -- đặt cho câu trả lời dùng Tool 2
    reviewed_by      TEXT,                                 -- nha sĩ duyệt (nếu có)
    reviewed_at      TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_qae_status  CHECK (status IN ('active', 'stale', 'retired')),
    CONSTRAINT chk_qae_verdict CHECK (check_verdict IN ('sufficient', 'partial', 'insufficient')),
    CONSTRAINT chk_qae_scope   CHECK (route_scope IN ('in_kb', 'dental_out_of_kb')),
    CONSTRAINT chk_qae_sources_array CHECK (jsonb_typeof(sources) = 'array'),
    -- chỉ lưu khi CHECK = sufficient, qua 100% luật, có ít nhất một nguồn
    CONSTRAINT chk_qae_active_quality CHECK (
        status <> 'active'
        OR (check_verdict = 'sufficient' AND rules_passed AND jsonb_array_length(sources) >= 1)
    ),
    -- thân câu trả lời không chứa chỉ mục trích dẫn [1], [2]...
    CONSTRAINT chk_qae_no_citation CHECK (answer_text !~ '\[[0-9]+\]'),
    -- chỉ lưu câu hỏi lành tính (khẩn cấp/kê đơn/chẩn đoán dùng kịch bản cố định của ROUTE)
    CONSTRAINT chk_qae_safety_none CHECK (route_output->>'safety' = 'none'),
    -- scope lưu riêng phải khớp với JSON ROUTE gốc
    CONSTRAINT chk_qae_scope_matches_route CHECK (route_output->>'scope' = route_scope)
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
    embedding_model  TEXT         NOT NULL DEFAULT 'bge-m3',   -- tra CSDL hỏi đáp chỉ so các dòng cùng model
    guard_tokens     TEXT[]       NOT NULL DEFAULT '{}',       -- từ khóa làm đổi bản chất: 'mang-thai','tre-em','amoxicillin'
    topics           TEXT[]       NOT NULL DEFAULT '{}',       -- bản sao qa_entries.topics (trigger), để lọc khi tra
    route_scope      TEXT,                                     -- bản sao qa_entries.route_scope (trigger)
    intent           TEXT         NOT NULL DEFAULT 'chua_phan_loai',
    attr_version     TEXT         NOT NULL DEFAULT 'attrs-v0',
    is_canonical     BOOLEAN      NOT NULL DEFAULT false,
    is_active        BOOLEAN      NOT NULL DEFAULT true,       -- bản sao của qa_entries.status = 'active' (trigger)
    source           TEXT         NOT NULL DEFAULT 'pipeline', -- 'pipeline' | 'alias_auto' | 'alias_manual'
    sim_to_canonical REAL,                                     -- chỉ có với alias, để kiểm toán
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT chk_qaq_source CHECK (source IN ('pipeline', 'alias_auto', 'alias_manual'))
);
-- norm_hash chỉ duy nhất trong các dòng đang hiệu lực: câu hết hạn / stale được lưu lại
CREATE UNIQUE INDEX uq_qaq_norm_hash_active ON qa_questions (norm_hash) WHERE is_active;
CREATE INDEX        idx_qaq_hash            ON qa_questions (norm_hash);
CREATE UNIQUE INDEX uq_qaq_canonical        ON qa_questions (entry_id) WHERE is_canonical;  -- mỗi entry đúng một câu gốc
CREATE INDEX        idx_qaq_entry           ON qa_questions (entry_id);
-- Lọc ứng viên theo scope + model + nhóm bệnh trước, rồi so vector bằng quét chính xác (không dùng HNSW ở đây).
-- Sau khi lọc, mỗi phân vùng chỉ vài trăm đến vài nghìn câu: quét hết mất vài ms và không bỏ sót như ANN có điều
-- kiện lọc (HNSW lọc SAU khi lấy ef_search ứng viên, nên có thể trả về rỗng dù có câu khớp).
CREATE INDEX idx_qaq_partition ON qa_questions (route_scope, embedding_model) WHERE is_active;
CREATE INDEX idx_qaq_topics    ON qa_questions USING gin (topics) WHERE is_active;
CREATE INDEX idx_qaq_intent    ON qa_questions (intent) WHERE is_active;

-- Liên kết entry -> chunk nguồn của Tool 1, để vô hiệu hóa khi tài liệu đổi
CREATE TABLE qa_entry_chunks (
    entry_id BIGINT       NOT NULL REFERENCES qa_entries (id) ON DELETE CASCADE,
    chunk_id VARCHAR(255) NOT NULL REFERENCES dental_clinic_knowledge (chunk_id) ON DELETE CASCADE,
    position INT          NOT NULL,   -- thứ tự trong danh mục tham khảo
    PRIMARY KEY (entry_id, chunk_id)
);
CREATE INDEX idx_qaec_chunk ON qa_entry_chunks (chunk_id);

-- Nhật ký tra CSDL hỏi đáp, dữ liệu để hiệu chỉnh ngưỡng cosine (không đếm hit trên chính dòng đã lưu)
CREATE TABLE qa_lookup_log (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asked_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    question_norm    TEXT        NOT NULL,
    topics           TEXT[]      NOT NULL DEFAULT '{}',
    route_scope      TEXT,
    intent           TEXT,
    embedding_model  TEXT,
    decision         TEXT        NOT NULL,
    best_question_id BIGINT REFERENCES qa_questions (id) ON DELETE SET NULL,
    best_similarity  REAL,
    guard_tokens     TEXT[],
    latency_ms       INT,
    note             TEXT,
    feedback         TEXT,       -- gán tay khi hiệu chỉnh ngưỡng
    CONSTRAINT chk_qll_decision CHECK (decision IN
        ('hit_exact', 'hit_semantic', 'shadow_semantic', 'miss',
         'rejected_guard', 'rejected_intent', 'rejected_threshold',
         'bypass', 'not_applicable')),
    CONSTRAINT chk_qll_feedback CHECK (feedback IS NULL OR feedback IN ('correct', 'wrong_match'))
);
CREATE INDEX idx_qll_asked_at ON qa_lookup_log (asked_at);

-- ---------------------------------------------------------------------
-- 4. Trigger giữ nhất quán
-- ---------------------------------------------------------------------
-- 4.1 Câu hỏi mới thừa hưởng trạng thái, nhóm bệnh và scope của entry
CREATE FUNCTION trg_qaq_inherit_entry() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    SELECT (status = 'active'), topics, route_scope
      INTO NEW.is_active, NEW.topics, NEW.route_scope
      FROM qa_entries WHERE id = NEW.entry_id;
    RETURN NEW;
END $$;
CREATE TRIGGER qaq_inherit_entry BEFORE INSERT ON qa_questions
    FOR EACH ROW EXECUTE FUNCTION trg_qaq_inherit_entry();

-- 4.2 Entry đổi trạng thái / nhóm bệnh / scope -> đồng bộ các câu hỏi
CREATE FUNCTION trg_qae_sync_questions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    IF NEW.status IS DISTINCT FROM OLD.status
       OR NEW.topics IS DISTINCT FROM OLD.topics
       OR NEW.route_scope IS DISTINCT FROM OLD.route_scope THEN
        UPDATE qa_questions
           SET is_active = (NEW.status = 'active'), topics = NEW.topics, route_scope = NEW.route_scope
         WHERE entry_id = NEW.id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER qae_sync_questions BEFORE UPDATE ON qa_entries
    FOR EACH ROW EXECUTE FUNCTION trg_qae_sync_questions();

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
-- 5. Hàm tra CSDL hỏi đáp, gọi SAU ROUTE và chỉ khi safety = 'none': exact trước, rồi semantic, trong một lần gọi.
--    Mọi ứng viên phải cùng tập nhóm bệnh (không phân biệt thứ tự) và cùng scope với kết quả ROUTE hiện tại.
--    p_guard: guard_tokens của câu hỏi mới (ứng dụng tự trích bằng từ điển).
--    Semantic hit chỉ hợp lệ khi cùng embedding_model, attr_version, tập guard_tokens TRÙNG HẲN,
--    intent cụ thể và BẰNG NHAU (p_intent <> 'chua_phan_loai' AND q.intent = p_intent), và sim >= p_threshold.
--    p_threshold = 0.95 là giá trị khởi đầu an toàn; có thể hiệu chỉnh bằng qa_lookup_log.
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION qa_store_lookup(
    p_norm_hash        TEXT,
    p_embedding        vector(1024),
    p_model            TEXT,
    p_topics           TEXT[],
    p_scope            TEXT,
    p_tools            TEXT[],
    p_guard            TEXT[],
    p_intent           TEXT,
    p_attr_version     TEXT,
    p_pipeline_version TEXT,
    p_allow_semantic   BOOLEAN DEFAULT true,
    p_threshold        REAL    DEFAULT 0.95
) RETURNS TABLE (entry_id BIGINT, question_id BIGINT, decision TEXT, similarity REAL)
LANGUAGE sql STABLE AS $$
    WITH scoped AS (
        SELECT q.id AS qid, q.entry_id AS eid, q.norm_hash, q.embedding, q.embedding_model, q.guard_tokens,
               q.intent, q.attr_version
        FROM qa_questions q
        JOIN qa_entries e ON e.id = q.entry_id
        WHERE q.is_active AND e.status = 'active'
          AND q.route_scope = p_scope
          AND q.topics @> p_topics AND q.topics <@ p_topics
          AND e.pipeline_version = p_pipeline_version
          AND e.route_output->'tools' = to_jsonb(p_tools)
          AND (e.expires_at IS NULL OR e.expires_at > now())
    ), exact AS (
        SELECT s.eid, s.qid, 'hit_exact'::text AS dec, 1.0::real AS sim
        FROM scoped s WHERE s.norm_hash = p_norm_hash LIMIT 1
    ), near AS (
        SELECT s.eid, s.qid, (1 - (s.embedding <=> p_embedding))::real AS sim,
               (s.guard_tokens @> p_guard AND s.guard_tokens <@ p_guard) AS guard_ok,
               (p_intent <> 'chua_phan_loai' AND s.intent = p_intent)    AS intent_ok
        FROM scoped s
        WHERE p_allow_semantic AND s.embedding_model = p_model AND s.attr_version = p_attr_version
    ), hit AS (
        SELECT n.eid, n.qid, 'hit_semantic'::text AS dec, n.sim
        FROM near n WHERE n.guard_ok AND n.intent_ok AND n.sim >= p_threshold
        ORDER BY n.sim DESC LIMIT 1
    ), nearest AS (
        SELECT n.eid, n.qid,
               (CASE WHEN n.sim < p_threshold THEN 'rejected_threshold'
                     WHEN NOT n.guard_ok      THEN 'rejected_guard'
                     ELSE 'rejected_intent' END)::text AS dec, n.sim
        FROM near n ORDER BY n.sim DESC LIMIT 1
    )
    SELECT eid, qid, dec, sim FROM exact
    UNION ALL SELECT eid, qid, dec, sim FROM hit     WHERE NOT EXISTS (SELECT 1 FROM exact)
    UNION ALL SELECT eid, qid, dec, sim FROM nearest WHERE NOT EXISTS (SELECT 1 FROM exact)
                                                       AND NOT EXISTS (SELECT 1 FROM hit);
$$;

-- Hàm đánh dấu stale cho các entry hết hạn
CREATE OR REPLACE FUNCTION qa_store_expire() RETURNS INT LANGUAGE sql AS $$
    WITH u AS (UPDATE qa_entries SET status = 'stale'
               WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= now() RETURNING 1)
    SELECT count(*)::int FROM u;
$$;

-- ---------------------------------------------------------------------
-- 6. Web app: tài khoản, phiên đăng nhập, lịch sử chat. Không phụ thuộc pgvector.
--    Mục này dùng IF NOT EXISTS để chạy riêng được trên database đã có sẵn:
--    python -m web_app.backend.db.database
--    Giữ mục này ở cuối file: lệnh trên đọc từ dòng "-- 6. Web app" đến hết file.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app_users (
    id            BIGSERIAL PRIMARY KEY,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash TEXT PRIMARY KEY,                -- sha256 của token trong cookie
    user_id    BIGINT NOT NULL REFERENCES app_users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_app_sessions_user ON app_sessions (user_id);

CREATE TABLE IF NOT EXISTS chat_conversations (
    id         UUID PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES app_users (id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ                      -- người dùng xóa: ẩn với họ, admin vẫn thấy
);
CREATE INDEX IF NOT EXISTS idx_chat_conv_user    ON chat_conversations (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_chat_conv_updated ON chat_conversations (updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id              BIGSERIAL PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES chat_conversations (id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    outcome         TEXT,                       -- trace["outcome"] của pipeline, vd 'sufficient', 'safety:emergency'
    latency_ms      INTEGER,
    trace           JSONB,                      -- chỉ ở tin của assistant; chỉ trả cho admin
    error           TEXT,                       -- pipeline lỗi: chi tiết lỗi; content là câu báo lỗi chung
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chat_msg_conv ON chat_messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS chat_message_feedback (
    message_id BIGINT PRIMARY KEY REFERENCES chat_messages (id) ON DELETE CASCADE,
    user_id    BIGINT NOT NULL REFERENCES app_users (id) ON DELETE CASCADE,
    rating     TEXT NOT NULL CHECK (rating IN ('helpful', 'inaccurate')),
    comment    TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chat_msg_fb_rating ON chat_message_feedback (rating, updated_at DESC);
