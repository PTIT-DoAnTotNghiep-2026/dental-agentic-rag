import React, { useState, useRef, useEffect } from "react";
import { ChatMessage, ExecutionTrace, ChatSession } from "./types";
import { AgenticTrace } from "./components/AgenticTrace";
import {
  Send,
  Bot,
  User,
  Plus,
  Trash2,
  RefreshCw,
  MessageSquare,
  Sparkles,
  Zap,
  CheckCircle2,
  AlertCircle
} from "lucide-react";

// 5 Nhóm bệnh lý nha khoa chuyên sâu
const DISEASE_GROUPS = [
  { id: "sau-rang", name: "Sâu răng" },
  { id: "viem-loi", name: "Viêm lợi" },
  { id: "viem-quanh-rang", name: "Viêm nha chu" },
  { id: "e-buot", name: "Ê buốt răng" },
  { id: "hoi-mieng", name: "Hôi miệng" },
];

const LOCAL_STORAGE_KEY = "dental_rag_react_sessions";

export default function App() {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [selectedTopic, setSelectedTopic] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isConnected, setIsConnected] = useState<boolean | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Tự động cuộn xuống tin nhắn mới nhất
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  // 1. Kiểm tra trạng thái Backend
  useEffect(() => {
    async function checkHealth() {
      try {
        const res = await fetch("/api/health", { signal: AbortSignal.timeout(2000) });
        setIsConnected(res.ok);
      } catch {
        setIsConnected(false);
      }
    }
    checkHealth();
    const timer = setInterval(checkHealth, 15000);
    return () => clearInterval(timer);
  }, []);

  // 2. Nạp lịch sử phiên trò chuyện từ LocalStorage
  useEffect(() => {
    try {
      const saved = localStorage.getItem(LOCAL_STORAGE_KEY);
      if (saved) {
        const parsed: ChatSession[] = JSON.parse(saved);
        const valid = parsed.filter((s) => s.messages && s.messages.length > 0);
        if (valid.length > 0) {
          setSessions(valid);
          setCurrentSessionId(valid[0].id);
          setMessages(valid[0].messages);
          setSelectedTopic(valid[0].selectedTopic);
          return;
        }
      }
    } catch (e) {
      console.warn("Chưa đọc được LocalStorage:", e);
    }
    const initId = "session_" + Date.now();
    setCurrentSessionId(initId);
    setMessages([]);
    setSelectedTopic(null);
    setSessions([]);
  }, []);

  const saveSessions = (updated: ChatSession[]) => {
    setSessions(updated);
    try {
      localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(updated));
    } catch (e) {
      console.warn("Lỗi lưu LocalStorage:", e);
    }
  };

  // Tạo cuộc trò chuyện mới (chỉ cho phép nếu đoạn chat hiện tại đã có tin nhắn)
  const handleCreateNewChat = () => {
    if (messages.length === 0) {
      return;
    }
    const newId = "session_" + Date.now();
    setCurrentSessionId(newId);
    setMessages([]);
    setSelectedTopic(null);
  };

  // Chọn phiên chat cũ trong lịch sử
  const handleSelectSession = (sessionId: string) => {
    const target = sessions.find((s) => s.id === sessionId);
    if (target) {
      setCurrentSessionId(target.id);
      setMessages(target.messages);
      setSelectedTopic(target.selectedTopic);
    }
  };

  // Xóa 1 phiên chat
  const handleDeleteSession = (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation();
    const updated = sessions.filter((s) => s.id !== sessionId);
    saveSessions(updated);
    if (currentSessionId === sessionId) {
      if (updated.length > 0) {
        setCurrentSessionId(updated[0].id);
        setMessages(updated[0].messages);
        setSelectedTopic(updated[0].selectedTopic);
      } else {
        const freshId = "session_" + Date.now();
        setCurrentSessionId(freshId);
        setMessages([]);
        setSelectedTopic(null);
      }
    }
  };

  // Bấm chọn nhóm bệnh lý (Click lần nữa để hủy chọn)
  const handleToggleTopic = (topicId: string) => {
    setSelectedTopic((prev) => (prev === topicId ? null : topicId));
  };

  // Gửi câu hỏi lên Backend (Hỗ trợ cả SSE Streaming của web_app lẫn JSON)
  const handleSendMessage = async (textToSend?: string) => {
    const query = (textToSend || input).trim();
    if (!query || isLoading) return;

    const timeStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

    const userMessage: ChatMessage = {
      id: "u_" + Date.now(),
      role: "user",
      content: query,
      timestamp: timeStr
    };

    const newMessages = [...messages, userMessage];
    setMessages(newMessages);
    setInput("");
    setIsLoading(true);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: query,
          query: query,
          message: query,
          group_override: selectedTopic || undefined,
          topic_override: selectedTopic || undefined,
          mode: "expert"
        })
      });

      if (!res.ok) {
        throw new Error(`Server returned error: ${res.status}`);
      }

      const contentType = res.headers.get("content-type") || "";

      // TRƯỜNG HỢP 1: Backend trả về SSE Stream (web_app)
      if (contentType.includes("text/event-stream") && res.body) {
        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let finalAnswer = "";
        let finalTrace: ExecutionTrace | undefined = undefined;

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          let currentEvent = "";
          for (const line of lines) {
            if (line.startsWith("event: ")) {
              currentEvent = line.replace("event: ", "").trim();
            } else if (line.startsWith("data: ")) {
              const dataStr = line.replace("data: ", "").trim();
              if (dataStr) {
                try {
                  const parsed = JSON.parse(dataStr);
                  if (currentEvent === "final") {
                    finalAnswer = parsed.answer || parsed.text || parsed.body || "";
                    
                    // Định dạng trace tương thích AgenticTrace
                    const initialChunks = (parsed.sources || []).map((s: any) => ({
                      chunk_id: s.id || "",
                      source: s.src || s.tool || "Nội bộ",
                      title: s.title || "Tài liệu y khoa",
                      heading: "",
                      text: s.text || "",
                      url: s.url || "",
                      topics: s.group ? [s.group] : []
                    }));

                    finalTrace = {
                      question: query,
                      step1_route: parsed.route || {},
                      step2_retrieval: {
                        initial_chunks: initialChunks,
                        retry_chunks: []
                      },
                      step3_check: {
                        verdict: parsed.checks?.[0]?.verdict || "sufficient",
                        aspects: parsed.checks?.[0]?.aspects || []
                      },
                      step4_answer: finalAnswer,
                      is_safe_blocked: parsed.route?.safety !== "none" && !!parsed.route?.safety
                    };
                  }
                } catch (err) {
                  console.warn("Lỗi parse SSE line:", err);
                }
              }
            }
          }
        }

        const botMessage: ChatMessage = {
          id: "b_" + (Date.now() + 1),
          role: "assistant",
          content: finalAnswer || "Đã nhận được phản hồi từ hệ thống.",
          trace: finalTrace,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        };

        const finalMessages = [...newMessages, botMessage];
        setMessages(finalMessages);

        // Cập nhật session hiện tại hoặc tạo mới vào danh sách sessions
        const title = query.length > 25 ? query.slice(0, 25) + "..." : query;
        let sessionFound = false;
        let updatedSessions = sessions.map((s) => {
          if (s.id === currentSessionId) {
            sessionFound = true;
            return {
              ...s,
              title: s.messages.length === 0 ? title : s.title,
              messages: finalMessages,
              selectedTopic
            };
          }
          return s;
        });

        if (!sessionFound) {
          const createdSession: ChatSession = {
            id: currentSessionId,
            title,
            createdAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            selectedTopic,
            messages: finalMessages
          };
          updatedSessions = [createdSession, ...sessions];
        }
        saveSessions(updatedSessions);

      } else {
        // TRƯỜNG HỢP 2: Backend trả về JSON tiêu chuẩn
        const data = await res.json();
        const botMessage: ChatMessage = {
          id: "b_" + (Date.now() + 1),
          role: "assistant",
          content: data.answer || data.content || "Đã nhận được phản hồi từ hệ thống.",
          trace: data.trace,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        };

        const finalMessages = [...newMessages, botMessage];
        setMessages(finalMessages);

        const title = query.length > 25 ? query.slice(0, 25) + "..." : query;
        let sessionFound = false;
        let updatedSessions = sessions.map((s) => {
          if (s.id === currentSessionId) {
            sessionFound = true;
            return {
              ...s,
              title: s.messages.length === 0 ? title : s.title,
              messages: finalMessages,
              selectedTopic
            };
          }
          return s;
        });

        if (!sessionFound) {
          const createdSession: ChatSession = {
            id: currentSessionId,
            title,
            createdAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            selectedTopic,
            messages: finalMessages
          };
          updatedSessions = [createdSession, ...sessions];
        }
        saveSessions(updatedSessions);
      }

    } catch (err: any) {
      const errorMessage: ChatMessage = {
        id: "err_" + Date.now(),
        role: "assistant",
        content: `⚠️ **Không thể kết nối đến Backend Server!**\nChi tiết lỗi: *${err?.message || "Connection refused"}*.\n👉 Hãy chắc chắn Backend đang chạy tại cổng 8000.`,
        timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      };
      const finalMessages = [...newMessages, errorMessage];
      setMessages(finalMessages);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex h-screen bg-[#f8fafc] font-sans text-slate-800 overflow-hidden">
      
      {/* ========================================================= */}
      {/* SIDEBAR BÊN TRÁI: GIỐNG 100% GIAO DIỆN NEXTJS CỦA BẠN     */}
      {/* ========================================================= */}
      <aside className="w-72 bg-white border-r border-slate-200 flex flex-col justify-between hidden md:flex select-none">
        
        {/* Phần đầu: Logo và Tiêu đề */}
        <div className="p-5 border-b border-slate-100">
          <div className="flex items-center gap-3">
            <span className="text-3xl">🦷</span>
            <div>
              <h1 className="font-bold text-slate-900 text-base leading-tight">Dental Agentic RAG</h1>
              <p className="text-xs text-[#2A8575] font-semibold mt-0.5">Tư Vấn Nha Khoa Đa Nguồn</p>
            </div>
          </div>
        </div>

        {/* Thân Sidebar: 5 Nhóm bệnh lý + Lịch sử cuộc trò chuyện */}
        <div className="p-4 flex-1 overflow-y-auto space-y-4">
          
          {/* PHẠM VI 5 NHÓM BỆNH LÝ (BẤM ĐỂ CHỌN CHUYÊN ĐỀ) */}
          <div>
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2.5 px-1 flex items-center justify-between">
              <span>PHẠM VI 5 NHÓM BỆNH LÝ</span>
              {selectedTopic && (
                <button
                  type="button"
                  onClick={() => setSelectedTopic(null)}
                  className="text-[10px] text-teal-600 font-semibold hover:underline cursor-pointer lowercase"
                >
                  (hủy lọc)
                </button>
              )}
            </div>

            <div className="space-y-2">
              {DISEASE_GROUPS.map((group) => {
                const isSelected = selectedTopic === group.id;
                return (
                  <button
                    key={group.id}
                    type="button"
                    onClick={() => handleToggleTopic(group.id)}
                    className={`w-full py-2.5 px-3.5 rounded-xl border text-sm text-left transition flex items-center justify-between cursor-pointer ${
                      isSelected
                        ? "bg-teal-50/80 border-[#2A8575] text-[#2A8575] font-bold shadow-xs"
                        : "bg-white border-slate-200 text-slate-700 hover:border-teal-300 hover:bg-slate-50"
                    }`}
                  >
                    <span>{group.name}</span>
                    {isSelected && <span className="w-2 h-2 rounded-full bg-[#2A8575]" />}
                  </button>
                );
              })}
            </div>
          </div>

          {/* LỊCH SỬ CÁC ĐOẠN CHAT (CHIA THÀNH CÁC DÒNG RIÊNG BIỆT) */}
          <div className="pt-3 border-t border-slate-100 space-y-2.5">
            
            {/* DÒNG 1: NÚT TẠO ĐOẠN CHAT MỚI (RIÊNG 1 DÒNG) */}
            <button
              type="button"
              onClick={handleCreateNewChat}
              disabled={messages.length === 0 || isLoading}
              className={`w-full py-2.5 px-3 rounded-xl border text-xs font-semibold flex items-center justify-center gap-2 transition shadow-xs ${
                messages.length === 0 || isLoading
                  ? "bg-slate-50 border-slate-200 text-slate-300 cursor-not-allowed"
                  : "bg-white hover:bg-teal-50 border-slate-200 hover:border-[#2A8575] text-[#2A8575] cursor-pointer active:scale-98"
              }`}
              title={
                messages.length === 0
                  ? "Đoạn chat hiện tại chưa có câu hỏi nào, hãy hỏi trước khi tạo mới"
                  : "Bắt đầu đoạn chat mới"
              }
            >
              <Plus className="w-4 h-4" />
              <span>Thêm đoạn chat mới</span>
            </button>

            {/* DÒNG 2: TIÊU ĐỀ LỊCH SỬ TRÒ CHUYỆN (RIÊNG 1 DÒNG) */}
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 px-1 pt-1">
              LỊCH SỬ TRÒ CHUYỆN ({sessions.length})
            </div>

            {/* DÒNG 3: DANH SÁCH CÁC PHIÊN CHAT CŨ */}
            <div className="space-y-1 max-h-56 overflow-y-auto pr-1">
              {sessions.length === 0 ? (
                <div className="text-slate-400 text-xs italic py-2 px-1 text-center">
                  Chưa có lịch sử trò chuyện
                </div>
              ) : (
                sessions.map((s) => {
                  const isActive = s.id === currentSessionId;
                  return (
                    <div
                      key={s.id}
                      onClick={() => handleSelectSession(s.id)}
                      className={`group py-2 px-3 rounded-lg text-xs flex items-center justify-between transition cursor-pointer ${
                        isActive
                          ? "bg-slate-100 text-slate-900 font-semibold"
                          : "text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center gap-2 truncate pr-2">
                        <MessageSquare className={`w-3.5 h-3.5 flex-shrink-0 ${isActive ? "text-[#2A8575]" : "text-slate-400"}`} />
                        <span className="truncate">{s.title}</span>
                      </div>

                      <button
                        type="button"
                        onClick={(e) => handleDeleteSession(e, s.id)}
                        className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-rose-600 transition p-0.5"
                        title="Xóa"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </div>

        </div>

      </aside>

      {/* ========================================================= */}
      {/* KHÔNG GIAN CHAT CHÍNH (MAIN CHAT AREA)                    */}
      {/* ========================================================= */}
      <main className="flex-1 flex flex-col h-full bg-white">
        
        {/* Header trên cùng: Giống hệt ảnh của bạn */}
        <header className="h-14 border-b border-slate-200 px-6 flex items-center justify-between bg-white">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-teal-50 border border-teal-200 flex items-center justify-center text-[#2A8575]">
              <Bot className="w-4 h-4" />
            </div>
            <span className="font-semibold text-slate-800 text-sm">Trợ Lý Hỏi Đáp Tri Thức Nha Khoa</span>
            {selectedTopic && (
              <span className="ml-2 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-teal-50 text-[#2A8575] border border-teal-200">
                Ưu tiên: {DISEASE_GROUPS.find((g) => g.id === selectedTopic)?.name}
              </span>
            )}
          </div>

          {/* Đèn xanh trạng thái */}
          <div className="flex items-center gap-1.5 text-xs">
            <span
              className={`w-2 h-2 rounded-full ${
                isConnected === true ? "bg-emerald-500" : isConnected === false ? "bg-rose-500" : "bg-amber-400"
              }`}
            />
            <span className="text-slate-400 text-[11px]">
              {isConnected === true ? "Sẵn sàng" : isConnected === false ? "Mất kết nối" : "Kiểm tra..."}
            </span>
          </div>
        </header>

        {/* VÙNG HIỂN THỊ CÁC TIN NHẮN */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 flex flex-col">
          {messages.length === 0 ? (
            <div className="max-w-xl mx-auto my-auto w-full text-center">
              <span className="text-5xl select-none mb-3 block">🦷</span>
              <h2 className="text-xl font-bold text-slate-800 mb-1">Dental Agentic RAG</h2>
              <p className="text-xs text-slate-500 mb-6 leading-relaxed">
                Hệ thống hỏi đáp nha khoa đa nguồn dựa trên bằng chứng khoa học. Nhập câu hỏi bên dưới để bắt đầu tư vấn.
              </p>
            </div>
          ) : (
            <div className="space-y-6 max-w-3xl mx-auto w-full">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex gap-3.5 ${msg.role === "user" ? "ml-auto flex-row-reverse" : "mr-auto"}`}
                >
                  {/* Avatar */}
                  <div
                    className={`w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0 text-sm font-bold shadow-xs ${
                      msg.role === "user"
                        ? "bg-[#2A8575] text-white"
                        : "bg-teal-50 text-[#2A8575] border border-teal-200"
                    }`}
                  >
                    {msg.role === "user" ? <User className="w-4 h-4" /> : <Bot className="w-4 h-4" />}
                  </div>

                  {/* Khung nội dung tin nhắn */}
                  <div className="flex-1 max-w-[85%]">
                    {msg.role === "user" ? (
                      /* Tin nhắn User: Bong bóng xanh teal */
                      <div className="p-4 rounded-2xl bg-[#2A8575] text-white text-sm leading-relaxed whitespace-pre-wrap shadow-xs">
                        {msg.content}
                      </div>
                    ) : (
                      /* Tin nhắn Bot: Khung trắng viền xám rộng rãi chuẩn ảnh */
                      <div className="p-5 rounded-2xl bg-white border border-slate-200 text-slate-800 text-sm leading-relaxed whitespace-pre-wrap shadow-xs">
                        {msg.content}

                        {/* Vết thực thi Agentic Trace */}
                        {msg.trace && (
                          <div className="mt-3">
                            <AgenticTrace trace={msg.trace} />
                          </div>
                        )}
                      </div>
                    )}

                    <span className="text-[10px] text-slate-400 mt-1 block px-1">
                      {msg.timestamp}
                    </span>
                  </div>
                </div>
              ))}

              {/* Hiệu ứng loading */}
              {isLoading && (
                <div className="flex gap-3 max-w-2xl mr-auto animate-pulse">
                  <div className="w-8 h-8 rounded-full bg-teal-50 border border-teal-200 flex items-center justify-center flex-shrink-0">
                    <RefreshCw className="w-4 h-4 text-[#2A8575] animate-spin" />
                  </div>
                  <div className="p-4 bg-white border border-slate-200 rounded-2xl text-xs text-slate-600 font-medium flex items-center gap-2 shadow-xs">
                    <span>Đang suy luận qua quy trình Agentic RAG...</span>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* KHUNG NHẬP CÂU HỎI Ở ĐÁY: GIỐNG 100% ẢNH CỦA BẠN */}
        <div className="p-4 border-t border-slate-200 bg-white">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSendMessage();
            }}
            className="max-w-3xl mx-auto relative flex items-center"
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Nhập câu hỏi về bệnh lý răng miệng tại đây..."
              disabled={isLoading}
              className="w-full pl-5 pr-14 py-3.5 bg-white border border-slate-200 rounded-2xl text-sm text-slate-800 placeholder:text-slate-400 focus:outline-none focus:border-[#2A8575] focus:ring-2 focus:ring-teal-100 transition disabled:opacity-50 shadow-xs"
            />
            <button
              type="submit"
              disabled={isLoading || !input.trim()}
              className="absolute right-2.5 p-2 rounded-xl bg-[#2A8575] hover:bg-[#236e61] text-white disabled:opacity-40 transition cursor-pointer shadow-xs"
            >
              <Send className="w-4 h-4" />
            </button>
          </form>
          <div className="text-[11px] text-slate-400 text-center mt-2.5">
            Hệ thống hỗ trợ tư vấn nha khoa dựa trên bằng chứng y tế.
          </div>
        </div>

      </main>
    </div>
  );
}
