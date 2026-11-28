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

export interface Message {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  tone?: Tone;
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
  [k: string]: unknown;
}
