import type {
  AdminConversation,
  AdminConversationRow,
  AdminUser,
  ConversationDetail,
  ConversationSummary,
  Health,
  Stage,
  Tone,
  User,
} from "../types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers || {}) },
  });
  if (!res.ok) {
    let message = `Lỗi ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* phản hồi không phải JSON */
    }
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  me: () => request<User>("/api/auth/me"),
  login: (username: string, password: string) => post<User>("/api/auth/login", { username, password }),
  register: (username: string, password: string) => post<User>("/api/auth/register", { username, password }),
  logout: () => post<{ ok: boolean }>("/api/auth/logout"),

  conversations: () => request<ConversationSummary[]>("/api/conversations"),
  conversation: (id: string) => request<ConversationDetail>(`/api/conversations/${id}`),
  deleteConversation: (id: string) => request<{ ok: boolean }>(`/api/conversations/${id}`, { method: "DELETE" }),

  adminConversations: (params: { username?: string; outcome?: string; limit: number; offset: number }) => {
    const q = new URLSearchParams();
    if (params.username) q.set("username", params.username);
    if (params.outcome) q.set("outcome", params.outcome);
    q.set("limit", String(params.limit));
    q.set("offset", String(params.offset));
    return request<{ total: number; items: AdminConversationRow[]; outcomes: string[] }>(
      `/api/admin/conversations?${q}`,
    );
  },
  adminConversation: (id: string) => request<AdminConversation>(`/api/admin/conversations/${id}`),
  adminUsers: () => request<AdminUser[]>("/api/admin/users"),
  health: () => request<Health>("/api/health"),
};

export interface AskHandlers {
  onConversation: (id: string) => void;
  onStage: (stage: Stage) => void;
  /** Chữ của câu trả lời đang sinh: `append` nối thêm, `replace` thay toàn bộ (đã lọc ở server). */
  onText: (text: string, mode: "append" | "replace") => void;
  onFinal: (message: { id: number; content: string; tone: Tone }) => void;
  onError: (message: string) => void;
}

/** Gửi câu hỏi và đọc luồng SSE của /api/chat. */
export async function ask(question: string, conversationId: string | null, h: AskHandlers, signal?: AbortSignal) {
  const res = await fetch("/api/chat", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, conversation_id: conversationId }),
    signal,
  });
  if (!res.ok || !res.body) {
    let message = "Không gửi được câu hỏi. Vui lòng thử lại.";
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* giữ thông báo mặc định */
    }
    throw new ApiError(res.status, message);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (!data) continue;
      const payload = JSON.parse(data);
      if (event === "conversation") h.onConversation(payload.conversation_id);
      else if (event === "progress") h.onStage(payload.stage);
      else if (event === "delta") h.onText(payload.text, "append");
      else if (event === "reset") h.onText(payload.text, "replace");
      else if (event === "final") h.onFinal({ id: payload.message_id, content: payload.content, tone: payload.tone });
      else if (event === "error") h.onError(payload.message);
    }
  }
}
