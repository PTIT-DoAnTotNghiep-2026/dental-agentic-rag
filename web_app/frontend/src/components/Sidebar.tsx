import React from 'react';
import { PlusCircle, Sparkles, BookOpen } from 'lucide-react';
import { SystemHealth } from '../types';

interface SidebarProps {
  selectedGroup: string | null;
  setSelectedGroup: (g: string | null) => void;
  onNewChat: () => void;
  health: SystemHealth | null;
}

// Danh mục 5 chuyên đề nha khoa chuẩn hóa
const CLINICAL_GROUPS = [
  { id: null, name: 'Tự động nhận diện', icon: '✦' },
  { id: 'sau-rang', name: 'Sâu răng', icon: '🦷' },
  { id: 'viem-loi', name: 'Viêm lợi', icon: '🩺' },
  { id: 'viem-quanh-rang', name: 'Viêm quanh răng', icon: '🛡️' },
  { id: 'e-buot', name: 'Ê buốt răng', icon: '❄️' },
  { id: 'hoi-mieng', name: 'Hôi miệng', icon: '🍃' },
];

export const Sidebar: React.FC<SidebarProps> = ({
  selectedGroup,
  setSelectedGroup,
  onNewChat,
}) => {
  return (
    <aside className="w-64 bg-slate-900 text-slate-300 border-r border-slate-800 flex flex-col justify-between p-3.5 flex-shrink-0 hidden lg:flex select-none">
      <div className="space-y-4">
        {/* Nút Đoạn chat mới */}
        <button
          onClick={onNewChat}
          className="w-full flex items-center justify-center space-x-2 py-2.5 px-3.5 bg-dental-600 hover:bg-dental-500 text-white rounded-xl font-medium text-xs transition-colors shadow-xs cursor-pointer"
        >
          <PlusCircle className="w-4 h-4" />
          <span>Đoạn chat mới</span>
        </button>

        {/* Danh sách Chuyên khoa */}
        <div>
          <div className="px-2 mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Chuyên đề
          </div>

          <div className="space-y-1">
            {CLINICAL_GROUPS.map((grp) => {
              const active = selectedGroup === grp.id;
              return (
                <button
                  key={grp.id ?? 'auto'}
                  onClick={() => setSelectedGroup(grp.id)}
                  className={`w-full flex items-center space-x-2.5 px-3 py-2 rounded-lg text-xs font-medium transition-colors text-left cursor-pointer ${
                    active
                      ? 'bg-dental-600/20 text-dental-300 border border-dental-500/40'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/60'
                  }`}
                >
                  <span className="text-sm">{grp.icon}</span>
                  <span className="truncate">{grp.name}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Chân trang tối giản */}
      <div className="pt-3 border-t border-slate-800 text-[11px] text-slate-400 flex items-center space-x-1.5">
        <BookOpen className="w-3.5 h-3.5 flex-shrink-0 text-slate-400" />
        <span className="truncate">Nguồn QĐ 3108 & Cẩm nang MSD</span>
      </div>
    </aside>
  );
};

export default Sidebar;
