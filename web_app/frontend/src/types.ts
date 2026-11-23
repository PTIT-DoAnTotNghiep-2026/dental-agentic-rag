export interface SourceItem {
  id: string;
  tool: string;
  group?: string;
  lang?: string;
  src: string;
  title?: string;
  url?: string;
  text?: string;
}

export interface AgentStep {
  name: 'route' | 'cache' | 'gather' | 'check' | 'retry' | 'answer';
  title: string;
  status: 'pending' | 'running' | 'completed' | 'skipped' | 'error';
  data?: any;
  duration?: number;
}

export interface ChunkItem {
  chunk_id: string;
  source: string;
  title?: string;
  heading?: string;
  text: string;
  embed_text?: string;
  topics?: string[];
  url?: string;
  vector_sim?: number;
  bm25_score?: number;
  rrf_score?: number;
}

export interface RouteResult {
  safety?: string;
  scope?: string;
  groups?: string[];
  tools?: string[];
  query_vi?: string;
  query_en?: string;
}

export interface AspectCheck {
  need: string;
  evidence: number[];
}

export interface CheckResult {
  aspects?: AspectCheck[];
  verdict?: "sufficient" | "partial" | "insufficient";
  retry?: {
    tools?: string[];
    query_vi?: string;
    query_en?: string;
  } | null;
}

export interface ExecutionTrace {
  question: string;
  step1_route: RouteResult;
  step2_retrieval: {
    initial_chunks: ChunkItem[];
    retry_chunks: ChunkItem[];
  };
  step3_check: CheckResult;
  step4_answer: string;
  is_safe_blocked: boolean;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  trace?: ExecutionTrace;
  timestamp: string;
  bodyText?: string;
  disclaimerText?: string;
  sources?: SourceItem[];
  steps?: AgentStep[];
  outcome?: string;
  timing?: Record<string, number>;
  route?: any;
  checks?: any[];
  qaStore?: any;
  isStreaming?: boolean;
  error?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
  selectedTopic: string | null;
  messages: ChatMessage[];
}

export interface SystemHealth {
  status: string;
  ollama_connected: boolean;
  ollama_model: string;
  gpu_available: boolean;
  gpu_name?: string;
  vram_used_mb?: number;
  vram_total_mb?: number;
  db_connected: boolean;
}
