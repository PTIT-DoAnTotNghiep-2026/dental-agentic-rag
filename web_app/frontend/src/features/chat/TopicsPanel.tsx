import { useChat } from "./context";

/** Năm nhóm bệnh mà kho tri thức hỗ trợ; bấm vào để hỏi câu mẫu. */
const TOPICS = [
  { name: "Sâu răng", hue: "52 104 240", q: "Dấu hiệu sớm của sâu răng là gì?" },
  { name: "Viêm lợi", hue: "214 64 112", q: "Chảy máu chân răng khi đánh răng có đáng lo không?" },
  { name: "Viêm quanh răng", hue: "124 104 246", q: "Viêm quanh răng có chữa khỏi được không?" },
  { name: "Ê buốt răng", hue: "22 163 160", q: "Uống nước lạnh bị ê buốt răng là do đâu?" },
  { name: "Hôi miệng", hue: "232 150 30", q: "Vì sao sau khi ngủ dậy hay bị hôi miệng?" },
];

/** Bảng bên phải (màn hình rộng): chủ đề hỗ trợ và lưu ý sử dụng. */
export function TopicsPanel() {
  const { send, stage } = useChat();
  return (
    <aside
      className="hidden min-h-0 w-64 shrink-0 flex-col rounded-3xl bg-surface/55 p-4 2xl:w-72 shadow-[inset_0_0_0_1px_rgb(var(--hl)/var(--hl-a)),0_10px_30px_-18px_rgb(var(--shade)/0.35)] xl:flex"
      aria-label="Chủ đề hỗ trợ"
    >
      <h2 className="px-1 text-[17px] font-light tracking-tight">Chủ đề hỗ trợ</h2>
      <p className="mt-1 px-1 text-xs leading-relaxed text-faint">Bấm vào một chủ đề để hỏi câu mẫu.</p>
      <ul className="-mx-1 mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto px-1 py-1">
        {TOPICS.map((t) => (
          <li key={t.name}>
            <button
              onClick={() => send(t.q)}
              disabled={!!stage}
              className="lift flex w-full items-start gap-3 rounded-2xl bg-surface/80 p-3 short:items-center short:py-2 text-left shadow-raise-1 transition-[transform,box-shadow] hover:-translate-y-px hover:shadow-raise-2 disabled:translate-y-0 disabled:opacity-60"
            >
              <span
                className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl short:mt-0 short:h-7 short:w-7"
                style={{ background: `rgb(${t.hue} / 0.12)`, color: `rgb(${t.hue})` }}
                aria-hidden="true"
              >
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: `rgb(${t.hue})` }} />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-medium">{t.name}</span>
                <span className="mt-0.5 block text-xs leading-snug text-muted short:hidden">{t.q}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <p className="shrink-0 px-1 pt-3 text-xs leading-relaxed text-faint short:hidden">
        Câu trả lời dựa trên hướng dẫn của Bộ Y tế và tài liệu y khoa, chỉ để tham khảo, không thay thế việc khám nha
        khoa.
      </p>
    </aside>
  );
}
