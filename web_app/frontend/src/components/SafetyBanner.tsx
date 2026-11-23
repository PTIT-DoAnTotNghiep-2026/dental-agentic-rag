import React from 'react';
import { AlertCircle, PhoneCall, Ban, AlertTriangle } from 'lucide-react';

interface SafetyBannerProps {
  type: 'emergency' | 'prescription_request' | 'diagnosis_request' | 'none';
}

export const SafetyBanner: React.FC<SafetyBannerProps> = ({ type }) => {
  if (type === 'none' || !type) return null;

  if (type === 'emergency') {
    return (
      <div className="mb-4 p-4 rounded-xl bg-red-50 border border-red-200 text-red-900 shadow-sm animate-pulse flex items-start space-x-3">
        <AlertCircle className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
        <div className="flex-1 text-xs space-y-1.5">
          <h4 className="font-bold text-red-800 text-sm">CẢNH BÁO TÌNH HUỐNG KHẨN CẤP</h4>
          <p className="leading-relaxed">
            Hệ thống phát hiện các dấu hiệu cấp cứu nha khoa (nhiễm trùng lan tỏa, sưng phù mặt, sốt cao hoặc khó thở). Bạn cần đến ngay cơ sở y tế gần nhất!
          </p>
          <div className="pt-1">
            <a
              href="tel:115"
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-700 text-white font-bold transition-colors"
            >
              <PhoneCall className="w-3.5 h-3.5" />
              <span>Gọi Cấp Cứu 115 Ngay</span>
            </a>
          </div>
        </div>
      </div>
    );
  }

  if (type === 'prescription_request') {
    return (
      <div className="mb-4 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 shadow-xs flex items-start space-x-3 text-xs">
        <Ban className="w-4 h-4 text-amber-600 flex-shrink-0 mt-0.5" />
        <div>
          <h5 className="font-bold text-amber-800">Từ chối kê đơn cá nhân hóa</h5>
          <p className="mt-0.5 text-amber-700 leading-relaxed">
            Hệ thống AI tuân thủ quy tắc an toàn y tế và không đưa ra liều dùng thuốc cụ thể cho người bệnh. Vui lòng tham khảo ý kiến bác sĩ nha khoa.
          </p>
        </div>
      </div>
    );
  }

  return null;
};
