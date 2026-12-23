import { KeyboardEvent, useLayoutEffect, useRef, useState } from "react";
import { SendIcon } from "../../components/icons";
import { useChat } from "./context";

/** Ô nhập câu hỏi. Enter để gửi, Shift + Enter để xuống dòng. */
export function Composer() {
  const { send, stage, loadError } = useChat();
  const blocked = !!stage || !!loadError;
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  function submit() {
    if (blocked || !value.trim()) return;
    send(value);
    setValue("");
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <div className="shrink-0 px-3 pb-3 pt-3 md:px-5 md:pb-4">
      <div className="mx-auto w-full max-w-prose">
        <div className="flex items-end gap-2 rounded-2xl bg-surface/90 p-2 pl-5 shadow-raise-2 ring-1 ring-line transition-[box-shadow] focus-within:shadow-[0_0_0_4px_rgb(var(--accent)/0.12),0_10px_24px_-8px_rgb(var(--shade)/0.15)] focus-within:ring-accent/60">
          <label htmlFor="question" className="sr-only">
            Câu hỏi
          </label>
          <textarea
            id="question"
            ref={ref}
            rows={1}
            value={value}
            maxLength={2000}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={onKey}
            placeholder="Mô tả triệu chứng hoặc đặt câu hỏi…"
            className="max-h-[200px] min-h-[24px] flex-1 resize-none self-center bg-transparent py-1.5 text-[15px] leading-relaxed placeholder:text-faint focus:outline-none"
          />
          <button
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-on-accent shadow-glow transition-[transform,box-shadow,opacity] hover:-translate-y-px hover:shadow-glow-lg disabled:translate-y-0 disabled:opacity-40 disabled:shadow-none"
            style={{ background: "linear-gradient(135deg, rgb(var(--accent)), rgb(var(--iris)))" }}
            onClick={submit}
            disabled={blocked || !value.trim()}
            aria-label="Gửi câu hỏi"
          >
            <SendIcon size={18} />
          </button>
        </div>
        <p className="mt-2 px-2 text-center text-[11.5px] leading-relaxed text-faint short:mt-1.5">
          Trợ lý AI hỗ trợ hỏi tiếp theo ngữ cảnh trong cùng cuộc trò chuyện. Thông tin chỉ mang tính tham khảo, không
          thay thế việc thăm khám nha khoa trực tiếp.
        </p>
      </div>
    </div>
  );
}
