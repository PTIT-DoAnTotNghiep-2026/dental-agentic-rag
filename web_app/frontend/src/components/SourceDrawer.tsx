import React, { useState } from 'react';
import { X, ExternalLink, BookOpen, FileText, Copy, Check } from 'lucide-react';
import { SourceItem } from '../types';

interface SourceDrawerProps {
  source: SourceItem | null;
  onClose: () => void;
}

export const SourceDrawer: React.FC<SourceDrawerProps> = ({ source, onClose }) => {
  const [copied, setCopied] = useState(false);

  if (!source) return null;

  const handleCopy = () => {
    if (source.text) {
      navigator.clipboard.writeText(source.text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const getSourceBadge = (src: string) => {
    const s = src.toLowerCase();
    if (s.includes('qd3108')) return { label: 'QĐ 3108/BYT (Việt Nam)', color: 'bg-rose-50 text-rose-800 border-rose-200' };
    if (s.includes('msd')) return { label: 'Cẩm nang MSD Manuals', color: 'bg-blue-50 text-blue-800 border-blue-200' };
    if (s.includes('vinmec')) return { label: 'BV ĐKQT Vinmec', color: 'bg-emerald-50 text-emerald-800 border-emerald-200' };
    if (s.includes('tamanh')) return { label: 'BV Đa khoa Tâm Anh', color: 'bg-indigo-50 text-indigo-800 border-indigo-200' };
    if (s.includes('europepmc')) return { label: 'Europe PMC (Quốc tế)', color: 'bg-purple-50 text-purple-800 border-purple-200' };
    if (s.includes('pubmed')) return { label: 'PubMed / NLM', color: 'bg-cyan-50 text-cyan-800 border-cyan-200' };
    return { label: src.toUpperCase(), color: 'bg-slate-100 text-slate-800 border-slate-200' };
  };

  const badge = getSourceBadge(source.src);

  return (
    <div className="fixed inset-0 z-50 overflow-hidden flex justify-end">
      {/* Lớp nền mờ */}
      <div
        className="fixed inset-0 bg-slate-950/40 backdrop-blur-xs transition-opacity"
        onClick={onClose}
      />

      {/* Bảng trượt chi tiết tài liệu (Slide-over panel) */}
      <div className="relative w-full max-w-lg bg-white h-full shadow-2xl flex flex-col z-10 animate-in slide-in-from-right duration-200 border-l border-slate-200">
        {/* Tiêu đề Drawer */}
        <div className="p-4 border-b border-slate-200 flex items-center justify-between bg-slate-50/80">
          <div className="flex items-center space-x-2.5">
            <div className="p-1.5 rounded-lg bg-dental-100 text-dental-700">
              <BookOpen className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-bold text-slate-900 text-sm">Minh chứng Nguồn Lâm sàng</h3>
              <p className="text-[11px] text-slate-500">Đoạn trích được truy hồi bởi mô hình BGE-M3</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 transition-colors cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Nội dung chi tiết */}
        <div className="p-5 flex-1 overflow-y-auto space-y-4 text-xs leading-relaxed">
          <div>
            <span className={`inline-block px-2.5 py-1 rounded-md font-semibold border text-[11px] mb-2 ${badge.color}`}>
              {badge.label}
            </span>
            <h4 className="font-bold text-slate-900 text-sm leading-snug">
              {source.title || 'Tài liệu hướng dẫn chẩn đoán và điều trị nha khoa'}
            </h4>
          </div>

          <div className="space-y-1.5 bg-slate-50 p-3 rounded-xl border border-slate-200 text-slate-600 font-mono text-[11px]">
            <div className="flex justify-between">
              <span className="text-slate-400 font-sans">Định danh đoạn:</span>
              <span className="font-semibold text-slate-700">{source.id}</span>
            </div>
            {source.group && (
              <div className="flex justify-between">
                <span className="text-slate-400 font-sans">Chuyên đề nha khoa:</span>
                <span className="font-semibold text-dental-700">{source.group}</span>
              </div>
            )}
            {source.lang && (
              <div className="flex justify-between">
                <span className="text-slate-400 font-sans">Ngôn ngữ nguồn:</span>
                <span className="uppercase font-semibold text-slate-700">{source.lang}</span>
              </div>
            )}
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">
                Nội dung đoạn trích nguyên văn
              </label>
              <button
                onClick={handleCopy}
                className="flex items-center space-x-1 text-[11px] text-dental-700 hover:text-dental-800 font-medium cursor-pointer"
              >
                {copied ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
                <span>{copied ? 'Đã chép' : 'Sao chép đoạn'}</span>
              </button>
            </div>
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-slate-800 font-normal leading-relaxed whitespace-pre-wrap select-text">
              {source.text || 'Nội dung đoạn văn trích xuất từ cơ sở tri thức y khoa lâm sàng.'}
            </div>
          </div>

          {source.url && (
            <div className="pt-2">
              <a
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                className="w-full inline-flex items-center justify-center space-x-2 py-2.5 px-4 rounded-xl bg-dental-50 hover:bg-dental-100 border border-dental-200 text-dental-800 font-medium transition-colors"
              >
                <span>Xem tài liệu gốc trực tuyến</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default SourceDrawer;
