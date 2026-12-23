export type Role = "user" | "admin";

export interface User {
  id: number;
  username: string;
  role: Role;
}

export interface ConversationSummary {
  id: string;
  title: string;
  updated_at: string;
}

export type Tone = "warning" | null;

export interface ReferenceItem {
  label: string;
  title?: string | null;
  url?: string | null;
}

export interface MessageFeedback {
  rating: "helpful" | "inaccurate";
  comment?: string | null;
}

export interface Message {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  tone?: Tone;
  references?: ReferenceItem[];
  feedback?: MessageFeedback | null;
  /** "error": tin báo lỗi tạo ở trình duyệt, không có trong lịch sử. "streaming": câu trả lời đang sinh. */
  status?: "error" | "streaming";
}

export interface ConversationDetail {
  id: string;
  title: string;
  messages: Message[];
  pending: boolean;
}

/** /api/health */
export interface Health {
  status: "ready" | "initializing";
  mock_mode: boolean;
  ollama_connected: boolean;
  db_connected: boolean;
}

/** Bước đang chạy, hiện cho người dùng trong lúc chờ. */
export type Stage = "queued" | "route" | "search" | "check" | "answer";

// ---------------------------------------------------------------- quản trị

export interface AdminConversationRow {
  id: string;
  title: string;
  username: string;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  outcome: string | null;
  latency_ms: number | null;
  has_error: boolean;
  mock: boolean;
  message_count: number;
  helpful_count?: number;
  inaccurate_count?: number;
}

export interface AdminMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  outcome: string | null;
  latency_ms: number | null;
  error: string | null;
  trace: Trace | null;
  feedback?: MessageFeedback | null;
}

export interface AdminConversation {
  id: string;
  title: string;
  username: string;
  created_at: string;
  deleted_at: string | null;
  pending: boolean;
  messages: AdminMessage[];
}

export interface AdminUser {
  id: number;
  username: string;
  role: Role;
  created_at: string;
  conversations: number;
}

export interface Passage {
  n?: number;
  id: string;
  tool: string;
  group?: string | null;
  lang?: string | null;
  src: string;
  title?: string | null;
  url?: string | null;
  meta?: Record<string, unknown> | null;
  text?: string;
}

export interface TraceCheck {
  verdict: string;
  evidence: number[];
  evidence_ids: string[];
  aspects: { need?: string; evidence?: number[] }[];
  retry: { tools?: string[]; query_vi?: string; query_en?: string } | null;
  json_valid?: boolean;
}

export interface TraceRound {
  round: number;
  tools: string[];
  query_vi?: string;
  query_en?: string;
  candidate_ids: string[];
  passage_ids: string[];
}

/** Trace của Pipeline.run (system/dental_rag/pipeline.py) cộng các trường web app thêm vào. */
export interface Trace {
  mock?: boolean;
  truncated?: boolean;
  question?: string;
  outcome?: string;
  route?: {
    safety?: string;
    scope?: string;
    groups?: string[];
    tools?: string[];
    query_vi?: string;
    query_en?: string;
    rule_override?: boolean;
  };
  qa_store?: { decision?: string; similarity?: number | null; [k: string]: unknown };
  /** web app: CSDL hỏi đáp có bật khi trả lời câu này (không có ở trace cũ) */
  qa_store_enabled?: boolean;
  rounds?: TraceRound[];
  checks?: TraceCheck[];
  checked_passages?: Passage[];
  used?: Passage[];
  timing?: Record<string, number>;
  llm_calls?: { task: string; seconds?: number; [k: string]: unknown }[];
  tool2_calls?: { round: number; plan?: string; tried?: string[]; errors?: Record<string, string>; seconds?: number }[];
  errors?: string[];
  groups_not_loaded?: string[][];
  post_check?: string[];
  answer_rules?: Record<string, unknown>;
  context_rewrite?: {
    applied?: boolean;
    original?: string;
    rewritten?: string;
    turns_used?: number;
    seconds?: number;
    error?: string;
  };
  kb_ingest?: {
    inserted?: number;
    skipped?: number;
    chunk_ids?: string[];
    error?: string;
  };
  [k: string]: unknown;
}

export interface KbItem {
  chunk_id: string;
  source: string;
  lang: string;
  title: string | null;
  text: string;
  topics: string[];
  metadata: Record<string, unknown> | null;
  origin: string;
  status: "quarantined" | "active" | "retired";
  ext_id_type: string | null;
  ext_id: string | null;
  ingested_at: string | null;
  ingest_meta: Record<string, unknown> | null;
  created_at: string;
}

export interface KbQueueResponse {
  available: boolean;
  items: KbItem[];
  total: number;
  counts: { quarantined: number; active: number; retired: number };
  missing_embeddings: number;
}

export interface QaLogItem {
  id: number;
  asked_at: string;
  question_norm: string;
  topics: string[];
  route_scope: string | null;
  intent: string | null;
  decision: string;
  best_question_id: number | null;
  best_similarity: number | null;
  guard_tokens: string[] | null;
  latency_ms: number | null;
  note: string | null;
  feedback: "correct" | "wrong_match" | null;
  matched_question: string | null;
}

export interface QaEntryItem {
  id: number;
  status: "active" | "stale" | "retired";
  topics: string[];
  route_scope: string;
  tools_used: string[];
  pipeline_version: string;
  expires_at: string | null;
  created_at: string;
  answer_preview: string;
  canonical_question: string | null;
}

export interface QaCacheStatsResponse {
  available: boolean;
  entries_by_status: { active: number; stale: number; retired: number };
  decisions: Record<string, number>;
  feedback_counts: { correct: number; wrong_match: number; unlabeled: number };
  logs: QaLogItem[];
  total_logs: number;
  entries: QaEntryItem[];
}
