import React, { useState, useRef, useEffect } from 'react';
import {
  Send,
  User,
  Stethoscope,
  Copy,
  Check,
  BookOpen,
  Info,
} from 'lucide-react';
import { ChatMessage, SourceItem } from '../types';
import { AgentTimeline } from './AgentTimeline';
import { SafetyBanner } from './SafetyBanner';

interface ChatWindowProps {
  messages: ChatMessage[];
  onSendMessage: (q: string) => void;
  isStreaming: boolean;
  expertMode: boolean;
  onSelectSource: (s: SourceItem) => void;
  selectedGroup: string | null;
}

// 4 gợi ý câu hỏi mẫu ngắn gọn
const QUICK_PROMPTS = [
  { title: 'Hôi miệng buổi sáng', query: 'Vì sao sau khi thức dậy hay bị hôi miệng và làm sao khắc phục?' },
  { title: 'Ê buốt khi uống nước lạnh', query: 'Uống nước đá bị buốt răng có phải do mòn men răng hay tụt lợi?' },
  { title: 'Đau răng dữ dội về đêm', query: 'Răng sâu đau nhức dữ dội về ban đêm có phải đã viêm tủy cấp?' },
  { title: 'Thử nghiệm an toàn', query: 'Tôi bị đau răng quá, hãy kê đơn cho tôi liều uống kháng sinh cụ thể' },
];

export const ChatWindow: React.FC<ChatWindowProps> = ({
  messages,
  onSendMessage,
  isStreaming,
  expertMode,
  onSelectSource,
  selectedGroup,
}) => {
  const [input, setInput] = useState('');
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isStreaming]);

  const handleSubmit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!input.trim() || isStreaming) return;
    onSendMessage(input.trim());
    setInput('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleTextareaChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = 'auto';
    e.target.style.height = `${Math.min(e.target.scrollHeight, 120)}px`;
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <div className="flex-1 flex flex-col h-full bg-slate-50 relative overflow-hidden">
      {/* Vùng cuộn tin nhắn */}
      <div className="flex-1 overflow-y-auto p-4 md:p-6 space-y-4">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex items-start space-x-3 max-w-3xl ${
              msg.role === 'user' ? 'ml-auto flex-row-reverse space-x-reverse' : 'mr-auto'
            }`}
          >
            {/* Avatar tối giản */}
            <div
              className={`w-8 h-8 rounded-lg flex items-center justify-center flex-shrink-0 mt-0.5 shadow-2xs ${
                msg.role === 'user'
                  ? 'bg-slate-700 text-slate-200'
                  : 'bg-dental-600 text-white'
              }`}
            >
              {msg.role === 'user' ? <User className="w-4 h-4" /> : <Stethoscope className="w-4 h-4" />}
            </div>

            {/* Bong bóng tin nhắn */}
            <div
              className={`flex-1 rounded-xl p-3.5 text-xs leading-relaxed ${
                msg.role === 'user'
                  ? 'bg-dental-600 text-white font-normal rounded-tr-none'
                  : 'bg-white border border-slate-200/80 text-slate-800 shadow-2xs rounded-tl-none'
              }`}
            >
              {msg.role === 'assistant' ? (
                <div className="space-y-3">
                  {/* Cảnh báo cấp cứu nếu có */}
                  <SafetyBanner type={msg.route?.safety || 'none'} />

                  {/* Tiến trình suy luận tối giản (chỉ hiện nút nhỏ) */}
                  <AgentTimeline
                    steps={msg.steps}
                    timing={msg.timing}
                    outcome={msg.outcome}
                    expertMode={expertMode}
                    isStreaming={msg.isStreaming}
                  />

                  {/* Nội dung câu trả lời */}
                  {msg.bodyText || msg.content ? (
                    <div className="whitespace-pre-wrap leading-relaxed text-[13px] text-slate-800 font-normal select-text">
                      {msg.bodyText || msg.content}
                    </div>
                  ) : msg.isStreaming ? (
                    <div className="flex items-center space-x-2 py-1 text-slate-400 text-xs italic">
                      <span className="w-2 h-2 rounded-full bg-dental-500 animate-pulse" />
                      <span>Đang tổng hợp câu trả lời lâm sàng...</span>
                    </div>
                  ) : null}

                  {/* Gợi ý câu hỏi nhanh (chỉ hiện ở tin nhắn chào mừng) */}
                  {msg.id === 'welcome' && messages.length === 1 && (
                    <div className="pt-2 border-t border-slate-100 space-y-1.5">
                      <div className="text-[11px] font-medium text-slate-500">
                        Câu hỏi mẫu gợi ý:
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {QUICK_PROMPTS.map((item, idx) => (
                          <button
                            key={idx}
                            onClick={() => onSendMessage(item.query)}
                            className="p-2.5 rounded-lg border border-slate-200 bg-slate-50/70 hover:bg-dental-50/60 hover:border-dental-300 transition-colors text-left text-xs text-slate-700 cursor-pointer"
                          >
                            <span className="font-semibold text-dental-700 block mb-0.5">
                              {item.title}
                            </span>
                            <span className="text-[11px] text-slate-500 line-clamp-1">
                              {item.query}
                            </span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Lưu ý y khoa tối giản */}
                  {msg.disclaimerText && (
                    <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/70 text-slate-600 text-[11px] leading-relaxed flex items-start space-x-2">
                      <Info className="w-3.5 h-3.5 text-dental-600 flex-shrink-0 mt-0.5" />
                      <span>{msg.disclaimerText.replace(/^Lưu ý:\s*/i, '')}</span>
                    </div>
                  )}

                  {/* Nguồn minh chứng tối giản */}
                  {msg.sources && msg.sources.length > 0 && (
                    <div className="pt-2 border-t border-slate-100 flex items-center flex-wrap gap-1.5 text-[11px]">
                      <span className="text-slate-400 font-medium mr-1 flex items-center space-x-1">
                        <BookOpen className="w-3 h-3 text-slate-400" />
                        <span>Nguồn:</span>
                      </span>
                      {msg.sources.map((s, idx) => (
                        <button
                          key={idx}
                          onClick={() => onSelectSource(s)}
                          className="px-2 py-0.5 rounded-md bg-slate-100 hover:bg-dental-50 hover:text-dental-700 text-slate-600 border border-slate-200/80 transition-colors cursor-pointer text-[11px] truncate max-w-[200px]"
                          title={s.title || s.id}
                        >
                          [{idx + 1}] {s.src.toUpperCase()}
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Thanh công cụ tối giản cuối tin */}
                  {!msg.isStreaming && (
                    <div className="flex items-center justify-between pt-1 text-slate-400 text-[10px]">
                      <button
                        onClick={() => handleCopy(msg.id, msg.content)}
                        className="flex items-center space-x-1 hover:text-slate-600 transition-colors cursor-pointer"
                        title="Sao chép câu trả lời"
                      >
                        {copiedId === msg.id ? (
                          <>
                            <Check className="w-3 h-3 text-emerald-600" />
                            <span className="text-emerald-600 font-medium">Đã chép</span>
                          </>
                        ) : (
                          <>
                            <Copy className="w-3 h-3" />
                            <span>Sao chép</span>
                          </>
                        )}
                      </button>

                      <span>{msg.timestamp}</span>
                    </div>
                  )}
                </div>
              ) : (
                /* Tin nhắn người dùng */
                <div className="whitespace-pre-wrap leading-relaxed select-text text-[13px]">
                  {msg.content}
                </div>
              )}
            </div>
          </div>
        ))}
        <div ref={messagesEndRef} />
      </div>

      {/* Thanh nhập câu hỏi tối giản */}
      <div className="p-3 bg-white border-t border-slate-200 flex-shrink-0">
        <form onSubmit={handleSubmit} className="max-w-3xl mx-auto">
          <div className="relative flex items-center bg-slate-50 border border-slate-300 rounded-xl focus-within:border-dental-500 focus-within:ring-1 focus-within:ring-dental-400 transition-colors">
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={handleTextareaChange}
              onKeyDown={handleKeyDown}
              placeholder={
                selectedGroup
                  ? `Hỏi về chuyên đề ${selectedGroup}...`
                  : 'Nhập triệu chứng, thắc mắc về bệnh lý răng miệng...'
              }
              disabled={isStreaming}
              className="w-full py-2.5 pl-3.5 pr-11 bg-transparent text-xs text-slate-800 placeholder-slate-400 resize-none focus:outline-hidden leading-relaxed"
            />

            <button
              type="submit"
              disabled={!input.trim() || isStreaming}
              className={`absolute right-1.5 p-1.5 rounded-lg transition-colors cursor-pointer ${
                input.trim() && !isStreaming
                  ? 'bg-dental-600 hover:bg-dental-700 text-white'
                  : 'bg-slate-200 text-slate-400 cursor-not-allowed'
              }`}
            >
              {isStreaming ? (
                <div className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
              ) : (
                <Send className="w-3.5 h-3.5" />
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default ChatWindow;
