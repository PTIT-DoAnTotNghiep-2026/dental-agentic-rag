import React from 'react';
import { Stethoscope, PlusCircle, Sliders } from 'lucide-react';
import { SystemHealth } from '../types';

interface NavbarProps {
  health: SystemHealth | null;
  expertMode: boolean;
  setExpertMode: (val: boolean) => void;
  onNewChat?: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({ health, expertMode, setExpertMode, onNewChat }) => {
  const isReady = health?.status === 'ready' || health?.ollama_connected;

  return (
    <header className="h-14 border-b border-slate-200 bg-white/95 backdrop-blur-xs px-4 md:px-6 flex items-center justify-between flex-shrink-0 z-20">
      {/* Tiêu đề & Logo thương hiệu tối giản */}
      <div className="flex items-center space-x-3">
        <div className="w-8 h-8 rounded-lg bg-dental-600 flex items-center justify-center text-white shadow-xs">
          <Stethoscope className="w-4 h-4 text-white" />
        </div>

        <div className="flex items-center space-x-2">
          <span className="font-bold text-slate-800 text-sm md:text-base tracking-tight">
            Trợ lý Nha khoa AI
          </span>
          <span className="text-[10px] font-semibold text-dental-700 bg-dental-50 border border-dental-200/80 px-1.5 py-0.5 rounded-md">
            Lâm sàng
          </span>
        </div>

        {/* Trạng thái hệ thống tối giản */}
        <div className="hidden sm:flex items-center space-x-1.5 pl-2 text-xs text-slate-500">
          <span className={`w-2 h-2 rounded-full ${isReady ? 'bg-emerald-500' : 'bg-amber-400'}`} />
          <span className="text-[11px] text-slate-500">
            {isReady ? 'Sẵn sàng' : 'Đang nạp'}
          </span>
        </div>
      </div>

      {/* Hành động bên phải */}
      <div className="flex items-center space-x-2">
        {/* Nút bật/tắt chi tiết chuyên gia tối giản */}
        <button
          onClick={() => setExpertMode(!expertMode)}
          className={`flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
            expertMode
              ? 'bg-dental-50 text-dental-700 border border-dental-200'
              : 'text-slate-500 hover:text-slate-700 hover:bg-slate-100'
          }`}
          title="Bật/tắt xem chi tiết luồng suy luận"
        >
          <Sliders className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">Chi tiết kỹ thuật</span>
        </button>

        {/* Nút ca mới nhanh cho mobile */}
        {onNewChat && (
          <button
            onClick={onNewChat}
            className="lg:hidden flex items-center space-x-1 px-2.5 py-1.5 rounded-lg bg-dental-600 text-white text-xs font-medium hover:bg-dental-700 transition-colors cursor-pointer"
          >
            <PlusCircle className="w-3.5 h-3.5" />
            <span>Mới</span>
          </button>
        )}
      </div>
    </header>
  );
};

export default Navbar;
