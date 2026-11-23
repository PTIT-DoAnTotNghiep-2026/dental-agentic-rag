import React, { useState } from "react";
import { ExecutionTrace } from "../types";
import {
  ShieldAlert,
  ShieldCheck,
  Cpu,
  Database,
  CheckCircle2,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  BookOpen
} from "lucide-react";

interface AgenticTraceProps {
  trace: ExecutionTrace;
}

export const AgenticTrace: React.FC<AgenticTraceProps> = ({ trace }) => {
  const [isOpen, setIsOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<"chunks" | "router" | "check">("router");

  const route = trace.step1_route || {};
  const retrieval = trace.step2_retrieval || { initial_chunks: [], retry_chunks: [] };
  const check = trace.step3_check || {};

  const allChunks = [...(retrieval.initial_chunks || []), ...(retrieval.retry_chunks || [])];

  return (
    <div className="mt-3 border border-slate-200 rounded-xl bg-white shadow-xs overflow-hidden text-xs">
      {/* Toggle Bar */}
      <button
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className="w-full px-3.5 py-2.5 bg-slate-50 hover:bg-slate-100 flex items-center justify-between text-slate-700 font-medium transition cursor-pointer"
      >
        <div className="flex items-center gap-2 flex-wrap">
          <Cpu className="w-4 h-4 text-teal-600" />
          <span className="font-semibold text-slate-800">Vết thực thi Agentic (Trace quy trình suy luận)</span>
          {route.safety === "none" || !route.safety ? (
            <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 text-[11px] font-semibold flex items-center gap-1">
              <ShieldCheck className="w-3 h-3" /> An toàn
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-700 text-[11px] font-semibold flex items-center gap-1">
              <ShieldAlert className="w-3 h-3" /> {route.safety}
            </span>
          )}
          <span className="text-slate-300">|</span>
          <span className="text-slate-500">
            {allChunks.length} tài liệu trích dẫn
          </span>
        </div>
        {isOpen ? <ChevronUp className="w-4 h-4 text-slate-400" /> : <ChevronDown className="w-4 h-4 text-slate-400" />}
      </button>

      {/* Expanded Content */}
      {isOpen && (
        <div className="p-4 border-t border-slate-200 bg-white">
          {/* Navigation Tabs */}
          <div className="flex gap-2 border-b border-slate-200 pb-2 mb-3">
            <button
              type="button"
              onClick={() => setActiveTab("router")}
              className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                activeTab === "router"
                  ? "bg-teal-600 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              1. Router LLM & Phân loại
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("chunks")}
              className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                activeTab === "chunks"
                  ? "bg-teal-600 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              2. Tài liệu trích dẫn ({allChunks.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("check")}
              className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                activeTab === "check"
                  ? "bg-teal-600 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              3. Thẩm định bằng chứng (Fact-Check)
            </button>
          </div>

          {/* TAB 1: ROUTER */}
          {activeTab === "router" && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="p-3 bg-slate-50 rounded-xl border border-slate-200">
                <div className="font-semibold text-slate-800 mb-2 flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4 text-teal-600" />
                  Đánh giá An toàn & Phạm vi
                </div>
                <div className="space-y-1.5 text-slate-600">
                  <p>
                    <span className="font-medium text-slate-700">Safety:</span>{" "}
                    <code className="bg-white px-1.5 py-0.5 rounded border border-slate-200 text-slate-800">
                      {route.safety || "none"}
                    </code>
                  </p>
                  <p>
                    <span className="font-medium text-slate-700">Scope:</span>{" "}
                    <code className="bg-white px-1.5 py-0.5 rounded border border-slate-200 text-slate-800">
                      {route.scope || "in_kb"}
                    </code>
                  </p>
                  <p>
                    <span className="font-medium text-slate-700">Nhóm bệnh (Topics):</span>{" "}
                    {(route.groups || []).map((g) => (
                      <span key={g} className="mr-1 px-2 py-0.5 rounded bg-teal-100 text-teal-800 font-semibold">
                        {g}
                      </span>
                    ))}
                  </p>
                  <p>
                    <span className="font-medium text-slate-700">Công cụ (Tools):</span>{" "}
                    {(route.tools || []).map((t) => (
                      <span key={t} className="mr-1 px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 font-semibold">
                        {t}
                      </span>
                    ))}
                  </p>
                </div>
              </div>

              <div className="p-3 bg-slate-50 rounded-xl border border-slate-200">
                <div className="font-semibold text-slate-800 mb-2 flex items-center gap-1.5">
                  <BookOpen className="w-4 h-4 text-teal-600" />
                  Tách Ngôn Ngữ Truy Vấn
                </div>
                <div className="space-y-1.5 text-slate-600">
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400">Query Tiếng Việt:</span>
                    <p className="p-1.5 bg-white rounded border border-slate-200 text-slate-800 mt-0.5">
                      {route.query_vi || trace.question}
                    </p>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400">Query Tiếng Anh:</span>
                    <p className="p-1.5 bg-white rounded border border-slate-200 text-slate-800 mt-0.5 italic">
                      {route.query_en || "N/A"}
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: CHUNKS / TÀI LIỆU */}
          {activeTab === "chunks" && (
            <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
              {allChunks.length === 0 ? (
                <p className="text-slate-400 italic text-center py-4">Không có đoạn trích dẫn nào được sử dụng.</p>
              ) : (
                allChunks.map((chunk, idx) => (
                  <div key={idx} className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="flex items-center justify-between font-semibold text-slate-800 mb-1">
                      <div className="flex items-center gap-2">
                        <span className="w-5 h-5 rounded-full bg-teal-100 text-teal-800 flex items-center justify-center text-[10px] font-bold">
                          {idx + 1}
                        </span>
                        <span className="truncate max-w-[280px] sm:max-w-md">{chunk.title || chunk.heading || "Đoạn tài liệu"}</span>
                      </div>
                      <span className="px-2 py-0.5 rounded bg-slate-200 text-slate-700 text-[10px] font-mono">
                        {chunk.source || "Nội bộ"}
                      </span>
                    </div>
                    <p className="text-slate-600 line-clamp-3 mb-1.5 text-[11px] leading-relaxed bg-white p-2 rounded border border-slate-100">
                      {chunk.text}
                    </p>
                    {chunk.url && (
                      <a
                        href={chunk.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-teal-600 hover:text-teal-700 hover:underline flex items-center gap-1 text-[11px] font-medium"
                      >
                        <ExternalLink className="w-3 h-3" />
                        Xem nguồn tài liệu gốc
                      </a>
                    )}
                  </div>
                ))
              )}
            </div>
          )}

          {/* TAB 3: CHECK / FACT-CHECK */}
          {activeTab === "check" && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 p-3 bg-slate-50 rounded-xl border border-slate-200">
                {check.verdict === "sufficient" ? (
                  <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0" />
                ) : (
                  <AlertTriangle className="w-5 h-5 text-amber-500 flex-shrink-0" />
                )}
                <div>
                  <div className="font-semibold text-slate-800">
                    Kết luận thẩm định:{" "}
                    <span
                      className={`font-bold ${
                        check.verdict === "sufficient"
                          ? "text-emerald-700"
                          : check.verdict === "partial"
                          ? "text-amber-700"
                          : "text-rose-700"
                      }`}
                    >
                      {check.verdict?.toUpperCase() || "INSUFFICIENT"}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    {check.verdict === "sufficient"
                      ? "Bằng chứng y khoa đầy đủ để trả lời chính xác."
                      : "Bằng chứng chưa đầy đủ hoặc cần lưu ý thêm."}
                  </p>
                </div>
              </div>

              {/* Danh sách các khía cạnh kiểm tra */}
              {check.aspects && check.aspects.length > 0 && (
                <div className="space-y-1.5">
                  <span className="text-[10px] uppercase font-bold text-slate-400">Các khía cạnh lâm sàng đã đối chiếu:</span>
                  {check.aspects.map((asp: any, i: number) => (
                    <div key={i} className="p-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 flex items-center justify-between">
                      <span>{asp.need || JSON.stringify(asp)}</span>
                      {asp.evidence && (
                        <span className="px-1.5 py-0.5 bg-teal-100 text-teal-800 rounded text-[10px] font-mono">
                          Evidence: [{asp.evidence.join(", ")}]
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
