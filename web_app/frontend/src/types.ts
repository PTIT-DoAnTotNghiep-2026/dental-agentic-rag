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

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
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
  timestamp: string;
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
