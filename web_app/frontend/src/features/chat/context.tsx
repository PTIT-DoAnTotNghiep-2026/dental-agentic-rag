// Trạng thái và hành động của màn hình chat. Các phần (Sidebar, Thread, Composer...) đọc từ context này thay vì
// nhận props qua nhiều tầng.
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, ask } from "../../lib/api";
import { navigate } from "../../lib/router";
import type { ConversationSummary, Message, MessageFeedback, Stage, User } from "../../types";

const POLL_MS = 3000;
const STREAM_ID = "streaming";

interface ChatState {
  user: User;
  conversationId: string | null;
  conversations: ConversationSummary[];
  messages: Message[];
  /** Bước đang chạy; null khi không chờ câu trả lời. */
  stage: Stage | null;
  loadError: string | null;
  drawerOpen: boolean;
}

interface ChatActions {
  send: (question: string) => void;
  remove: (id: string) => void;
  setDrawerOpen: (open: boolean) => void;
  setFeedback: (messageId: number, rating: MessageFeedback["rating"], comment?: string) => Promise<void>;
  clearFeedback: (messageId: number) => Promise<void>;
  logout: () => void;
}

const ChatContext = createContext<(ChatState & ChatActions) | null>(null);

export function useChat() {
  const ctx = useContext(ChatContext);
  if (!ctx) throw new Error("useChat phải nằm trong ChatProvider");
  return ctx;
}

export function ChatProvider(props: {
  user: User;
  conversationId: string | null;
  onLogout: () => void;
  children: ReactNode;
}) {
  const { user, conversationId, onLogout, children } = props;
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [stage, setStage] = useState<Stage | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const streamingFor = useRef<string | null>(null); // cuộc trò chuyện đang nhận SSE: không tải đè
  const abortRef = useRef<AbortController | null>(null);

  const refreshList = useCallback(() => {
    api.conversations().then(setConversations).catch(() => undefined);
  }, []);

  useEffect(refreshList, [refreshList]);
  useEffect(() => () => abortRef.current?.abort(), []);

  // tải cuộc trò chuyện khi đổi đường dẫn; câu trả lời còn đang chạy ở server thì hỏi lại định kỳ
  useEffect(() => {
    setDrawerOpen(false);
    if (conversationId && conversationId === streamingFor.current) return;
    abortRef.current?.abort();
    streamingFor.current = null;
    setLoadError(null);
    if (!conversationId) {
      setMessages([]);
      setStage(null);
      return;
    }
    let cancelled = false;
    let timer: number | undefined;
    const load = () =>
      api
        .conversation(conversationId)
        .then((c) => {
          if (cancelled) return;
          setMessages(c.messages);
          setStage(c.pending ? "search" : null);
          if (c.pending) timer = window.setTimeout(load, POLL_MS);
        })
        .catch((e) => {
          if (cancelled) return;
          setMessages([]);
          setStage(null);
          setLoadError(
            e instanceof ApiError && e.status === 404 ? "Không tìm thấy cuộc trò chuyện này." : e.message,
          );
        });
    load();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [conversationId]);

  const send = useCallback(
    async (question: string) => {
      const text = question.trim();
      if (!text || stage) return;
      const controller = new AbortController();
      abortRef.current = controller;
      const tempId = `local-${Date.now()}`;
      setMessages((m) => [...m, { id: tempId, role: "user", content: text }]);
      setStage("route");
      let created = false;
      const fail = (message: string) =>
        setMessages((m) => [
          ...m.filter((x) => x.id !== STREAM_ID),
          { id: `err-${Date.now()}`, role: "assistant", content: message, status: "error" },
        ]);
      try {
        await ask(
          text,
          conversationId,
          {
            onConversation: (id) => {
              created = true;
              streamingFor.current = id;
              if (id !== conversationId) navigate(`/c/${id}`, true);
              refreshList();
            },
            onStage: setStage,
            // câu trả lời đang sinh là một tin tạm (id STREAM_ID), được thay bằng bản cuối khi có final
            onText: (text, mode) =>
              setMessages((m) => {
                const last = m[m.length - 1];
                if (last?.id === STREAM_ID)
                  return [...m.slice(0, -1), { ...last, content: mode === "append" ? last.content + text : text }];
                return [...m, { id: STREAM_ID, role: "assistant", content: text, status: "streaming" }];
              }),
            onFinal: (msg) =>
              setMessages((m) => [
                ...m.filter((x) => x.id !== STREAM_ID),
                { id: msg.id, role: "assistant", content: msg.content, tone: msg.tone, references: msg.references },
              ]),
            onError: fail,
          },
          controller.signal,
        );
      } catch (e) {
        if (controller.signal.aborted) return;
        if (!created) setMessages((m) => m.filter((x) => x.id !== tempId)); // câu hỏi chưa được lưu
        fail(e instanceof Error ? e.message : "Không gửi được câu hỏi.");
      } finally {
        if (!controller.signal.aborted) {
          setStage(null);
          refreshList();
        }
        streamingFor.current = null;
      }
    },
    [conversationId, stage, refreshList],
  );

  const remove = useCallback(
    async (id: string) => {
      await api.deleteConversation(id).catch(() => undefined);
      if (id === conversationId) navigate("/");
      refreshList();
    },
    [conversationId, refreshList],
  );

  const setFeedback = useCallback(async (messageId: number, rating: MessageFeedback["rating"], comment?: string) => {
    const res = await api.setFeedback(messageId, rating, comment);
    setMessages((prev) =>
      prev.map((m) => (m.id === messageId ? { ...m, feedback: { rating: res.rating, comment: res.comment } } : m)),
    );
  }, []);

  const clearFeedback = useCallback(async (messageId: number) => {
    await api.clearFeedback(messageId);
    setMessages((prev) => prev.map((m) => (m.id === messageId ? { ...m, feedback: null } : m)));
  }, []);

  const value = useMemo(
    () => ({
      user,
      conversationId,
      conversations,
      messages,
      stage,
      loadError,
      drawerOpen,
      send,
      remove,
      setDrawerOpen,
      setFeedback,
      clearFeedback,
      logout: onLogout,
    }),
    [
      user,
      conversationId,
      conversations,
      messages,
      stage,
      loadError,
      drawerOpen,
      send,
      remove,
      setFeedback,
      clearFeedback,
      onLogout,
    ],
  );

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}
