import React, { useState, useEffect, useRef } from 'react';
import { Navbar } from './components/Navbar';
import { Sidebar } from './components/Sidebar';
import { ChatWindow } from './components/ChatWindow';
import { SourceDrawer } from './components/SourceDrawer';
import { ChatMessage, SourceItem, AgentStep, SystemHealth } from './types';

const INITIAL_WELCOME_MESSAGE: ChatMessage = {
  id: 'welcome',
  role: 'assistant',
  content: `Xin chào! Tôi là **Trợ lý Nha khoa AI (Dental Agentic RAG)**, được tinh chỉnh chuyên sâu để hỗ trợ tra cứu kiến thức nha khoa lâm sàng chính xác, có dẫn chứng nguồn gốc minh bạch.\n\nBạn có thể đặt câu hỏi về các bệnh lý răng miệng phổ biến, hướng dẫn sơ cứu khẩn cấp, hoặc chọn câu hỏi mẫu bên dưới để bắt đầu!`,
  bodyText: `Xin chào! Tôi là **Trợ lý Nha khoa AI (Dental Agentic RAG)**, được tinh chỉnh chuyên sâu để hỗ trợ tra cứu kiến thức nha khoa lâm sàng chính xác, có dẫn chứng nguồn gốc minh bạch.\n\nBạn có thể đặt câu hỏi về các bệnh lý răng miệng phổ biến, hướng dẫn sơ cứu khẩn cấp, hoặc chọn câu hỏi mẫu bên dưới để bắt đầu!`,
  timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
  isStreaming: false,
};

export const App: React.FC = () => {
  const [messages, setMessages] = useState<ChatMessage[]>([INITIAL_WELCOME_MESSAGE]);
  const [selectedGroup, setSelectedGroup] = useState<string | null>(null);
  const [expertMode, setExpertMode] = useState<boolean>(true);
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [selectedSource, setSelectedSource] = useState<SourceItem | null>(null);
  const [health, setHealth] = useState<SystemHealth | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);

  // Poll health status
  useEffect(() => {
    const fetchHealth = async () => {
      try {
        const res = await fetch('/api/health');
        if (res.ok) {
          const data: SystemHealth = await res.json();
          setHealth(data);
        }
      } catch (err) {
        console.warn('Health check unavailable:', err);
      }
    };

    fetchHealth();
    const interval = setInterval(fetchHealth, 15000);
    return () => clearInterval(interval);
  }, []);

  const handleNewChat = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    setMessages([
      {
        ...INITIAL_WELCOME_MESSAGE,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      },
    ]);
    setIsStreaming(false);
  };

  const handleSendMessage = async (queryText: string) => {
    if (!queryText.trim() || isStreaming) return;

    const userMsgId = 'u_' + Date.now();
    const assistantMsgId = 'a_' + Date.now();
    const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    const newUserMsg: ChatMessage = {
      id: userMsgId,
      role: 'user',
      content: queryText,
      timestamp: timeStr,
    };

    const initialAssistantMsg: ChatMessage = {
      id: assistantMsgId,
      role: 'assistant',
      content: '',
      timestamp: timeStr,
      isStreaming: true,
      steps: [],
      sources: [],
    };

    setMessages((prev) => [...prev, newUserMsg, initialAssistantMsg]);
    setIsStreaming(true);

    const abortController = new AbortController();
    abortControllerRef.current = abortController;

    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          query: queryText,
          topic_override: selectedGroup,
          mode: expertMode ? 'expert' : 'standard',
        }),
        signal: abortController.signal,
      });

      if (!response.ok) {
        throw new Error(`Máy chủ phản hồi mã lỗi HTTP ${response.status}`);
      }

      const reader = response.body?.getReader();
      if (!reader) {
        throw new Error('Trình duyệt không hỗ trợ ReadableStream');
      }

      const decoder = new TextDecoder('utf-8');
      let buffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        let currentEventType = '';

        for (let i = 0; i < lines.length; i++) {
          const line = lines[i].trim();
          if (line.startsWith('event:')) {
            currentEventType = line.replace('event:', '').trim();
          } else if (line.startsWith('data:')) {
            const dataStr = line.replace('data:', '').trim();
            if (!dataStr) continue;

            try {
              const parsed = JSON.parse(dataStr);
              handleSseEvent(currentEventType, parsed, assistantMsgId);
            } catch (err) {
              console.error('Lỗi phân tích JSON từ SSE:', err, dataStr);
            }
          }
        }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') {
        console.log('Yêu cầu đã bị hủy');
      } else {
        console.error('Lỗi khi gửi tin nhắn:', err);
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId
              ? {
                  ...msg,
                  content:
                    '⚠️ **Không thể kết nối đến máy chủ hoặc pipeline:** ' +
                    (err.message || 'Lỗi không xác định'),
                  isStreaming: false,
                }
              : msg
          )
        );
      }
    } finally {
      setIsStreaming(false);
      abortControllerRef.current = null;
    }
  };

  const handleSseEvent = (eventType: string, data: any, assistantId: string) => {
    setMessages((prev) =>
      prev.map((msg) => {
        if (msg.id !== assistantId) return msg;

        const currentSteps: AgentStep[] = msg.steps ? [...msg.steps] : [];

        switch (eventType) {
          case 'queued':
            return {
              ...msg,
              steps: [
                ...currentSteps,
                {
                  name: 'route',
                  title: 'Hàng đợi pipeline',
                  status: 'running',
                  data,
                },
              ],
            };

          case 'route': {
            const newStep: AgentStep = {
              name: 'route',
              title: `Phân loại điều phối: Nhóm [${data.groups?.join(', ') || 'Chung'}] (${data.strategy || 'gather'})`,
              status: 'completed',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps.filter((s) => s.name !== 'route'), newStep],
              route: data,
            };
          }

          case 'cache': {
            const hit = data.hit;
            const newStep: AgentStep = {
              name: 'cache',
              title: hit
                ? `Semantic Cache: HIT (${(data.score * 100).toFixed(1)}% tương đồng)`
                : 'Semantic Cache: MISS (Không trùng lặp câu hỏi cũ)',
              status: 'completed',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps, newStep],
              qaStore: hit ? { hit: true, score: data.score } : { hit: false },
            };
          }

          case 'gather': {
            const count = data.passages?.length ?? data.passages_count ?? 0;
            const round = data.round || 1;
            const newStep: AgentStep = {
              name: 'gather',
              title: `Truy hồi tài liệu (Vòng ${round}): Thu hồi ${count} đoạn trích`,
              status: 'completed',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps, newStep],
            };
          }

          case 'check': {
            const verdict = data.verdict || data.status || 'PASS';
            const round = data.round || 1;
            const isPass = verdict === 'sufficient' || verdict === 'partial' || verdict === 'PASS';
            const newStep: AgentStep = {
              name: 'check',
              title: `Kiểm tra an toàn lâm sàng (Vòng ${round}): ${verdict.toUpperCase()}`,
              status: isPass ? 'completed' : 'error',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps, newStep],
              checks: [...(msg.checks || []), data],
            };
          }

          case 'retry': {
            const attempt = data.attempt || 1;
            const newStep: AgentStep = {
              name: 'retry',
              title: `Hồi quy & Tinh chỉnh câu trả lời (Lần ${attempt})`,
              status: 'running',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps, newStep],
            };
          }

          case 'answer': {
            const newStep: AgentStep = {
              name: 'answer',
              title: `Tổng hợp câu trả lời lâm sàng (${data.chars || 0} ký tự)`,
              status: 'completed',
              data,
            };
            return {
              ...msg,
              steps: [...currentSteps, newStep],
            };
          }

          case 'done': {
            const text = data.text || '';
            return {
              ...msg,
              content: text || msg.content,
              bodyText: text || msg.bodyText,
              isStreaming: false,
              outcome: data.outcome || msg.outcome,
              timing: data.timing || msg.timing,
              steps: currentSteps.map((s) => (s.status === 'running' ? { ...s, status: 'completed' } : s)),
            };
          }

          case 'final': {
            const rawText = data.text || data.answer || data.body || '';
            const body = data.body || rawText;
            const disclaimer = data.disclaimer || '';
            const sources: SourceItem[] = (data.sources || []).map((s: any, idx: number) => ({
              id: s.id || `s_${idx}`,
              tool: s.tool || 'gather',
              group: s.group,
              lang: s.lang,
              src: s.src || 'Tài liệu nha khoa',
              title: s.title || `Trích dẫn #${idx + 1}`,
              url: s.url,
              text: s.text || '',
            }));

            return {
              ...msg,
              content: rawText || msg.content,
              bodyText: body || msg.bodyText || rawText,
              disclaimerText: disclaimer || msg.disclaimerText,
              sources: sources.length > 0 ? sources : msg.sources,
              outcome: data.outcome || msg.outcome || (data.cached ? 'CACHE_HIT' : 'SUCCESS'),
              timing: data.timing || msg.timing || {},
              isStreaming: false,
            };
          }

          case 'error':
            return {
              ...msg,
              isStreaming: false,
              content: `⚠️ **Lỗi thực thi:** ${data.message || data.error || 'Không xác định'}`,
              error: data.message || data.error,
            };

          default:
            return msg;
        }
      })
    );
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-50 font-sans text-slate-800 antialiased">
      {/* Sidebar for Desktop */}
      <Sidebar
        selectedGroup={selectedGroup}
        setSelectedGroup={setSelectedGroup}
        onNewChat={handleNewChat}
        health={health}
      />

      {/* Main Content Area */}
      <div className="flex flex-col flex-1 h-full min-w-0 overflow-hidden">
        <Navbar
          health={health}
          expertMode={expertMode}
          setExpertMode={setExpertMode}
          onNewChat={handleNewChat}
        />

        <main className="flex-1 overflow-hidden relative">
          <ChatWindow
            messages={messages}
            onSendMessage={handleSendMessage}
            isStreaming={isStreaming}
            expertMode={expertMode}
            onSelectSource={(s) => setSelectedSource(s)}
            selectedGroup={selectedGroup}
          />
        </main>
      </div>

      {/* Source Detail Drawer */}
      <SourceDrawer
        source={selectedSource}
        onClose={() => setSelectedSource(null)}
      />
    </div>
  );
};

export default App;
