import React, { useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  CheckCircle2,
  CircleDashed,
  Search,
  ShieldCheck,
  Cpu,
} from 'lucide-react';
import { AgentStep } from '../types';

interface AgentTimelineProps {
  steps?: AgentStep[];
  timing?: Record<string, number>;
  outcome?: string;
  expertMode: boolean;
  isStreaming?: boolean;
}

export const AgentTimeline: React.FC<AgentTimelineProps> = ({
  steps = [],
  timing = {},
  outcome,
  expertMode,
  isStreaming,
}) => {
  const [isOpen, setIsOpen] = useState(false);

  // Khi đang xử lý và chưa có bước nào
  if (isStreaming && !steps.length) {
    return (
      <div className="flex items-center space-x-2 py-1.5 text-xs text-slate-500">
        <CircleDashed className="w-3.5 h-3.5 text-dental-600 animate-spin" />
        <span>Đang phân loại và đối soát tài liệu lâm sàng...</span>
      </div>
    );
  }

  if (!steps.length) return null;

  const totalTime =
    timing?.total || Object.values(timing).reduce((a, b) => a + b, 0);

  return (
    <div className="mb-2.5 text-xs">
      {/* Nút thu gọn / mở rộng tối giản */}
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-md bg-slate-100 hover:bg-slate-200/70 text-slate-600 transition-colors cursor-pointer text-[11px]"
      >
        {isStreaming ? (
          <CircleDashed className="w-3 h-3 text-dental-600 animate-spin" />
        ) : (
          <CheckCircle2 className="w-3 h-3 text-emerald-600" />
        )}
        <span className="font-medium">
          {isStreaming
            ? 'Đang suy luận...'
            : `Quy trình đối soát (${steps.length} bước${totalTime > 0 ? ` • ${totalTime.toFixed(1)}s` : ''})`}
        </span>
        {isOpen ? (
          <ChevronDown className="w-3 h-3 text-slate-400" />
        ) : (
          <ChevronRight className="w-3 h-3 text-slate-400" />
        )}
      </button>

      {/* Danh sách các bước khi mở rộng */}
      {isOpen && (
        <div className="mt-2 p-2.5 rounded-lg border border-slate-200/80 bg-slate-50/70 space-y-1.5 text-[11px]">
          {steps.map((st, idx) => (
            <div key={idx} className="flex items-start space-x-2 text-slate-700">
              <span className="text-slate-400 font-mono text-[10px] mt-0.5">
                {idx + 1}.
              </span>
              <div className="flex-1">
                <span>{st.title}</span>
                {expertMode && st.data && (
                  <pre className="mt-1 p-2 rounded bg-slate-900 text-emerald-300 font-mono text-[10px] overflow-x-auto max-h-32">
                    {JSON.stringify(st.data, null, 2)}
                  </pre>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default AgentTimeline;
