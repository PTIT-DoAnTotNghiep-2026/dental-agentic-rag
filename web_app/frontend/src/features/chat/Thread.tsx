import { FormEvent, useLayoutEffect, useRef, useState } from "react";
import { splitNote } from "../../lib/format";
import type { Message, ReferenceItem, Stage } from "../../types";
import { AlertIcon, BookIcon, BrandMark, ChevronIcon, ThumbDownIcon, ThumbUpIcon } from "../../components/icons";
import { useChat } from "./context";

const STAGE_LABEL: Record<Stage, string> = {
  queued: "Đang chờ đến lượt",
  route: "Đang đọc câu hỏi",
  search: "Đang tra cứu tài liệu",
  check: "Đang đối chiếu bằng chứng",
  answer: "Đang soạn câu trả lời",
};

const SAMPLES = [
  "Vì sao sau khi ngủ dậy hay bị hôi miệng?",
  "Uống nước lạnh bị ê buốt răng là do đâu?",
  "Bao lâu nên lấy cao răng một lần?",
];

/** Vùng giữa: lời chào khi chưa hỏi gì, hoặc cuộc trò chuyện. */
export function Conversation() {
  const { conversationId, messages } = useChat();
  return !conversationId && messages.length === 0 ? <Welcome /> : <Thread />;
}

function Welcome() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto px-6 py-10 text-center">
      <span className="drop-shadow-[0_10px_18px_rgb(var(--iris)/0.35)]">
        <BrandMark size={44} />
      </span>
      <h2 className="mt-5 max-w-md text-[26px] font-light leading-snug tracking-tight md:text-[32px]">
        Răng miệng của bạn đang có điều gì <span className="text-gradient font-normal">băn khoăn?</span>
      </h2>
      <p className="mt-3 max-w-md text-sm leading-relaxed text-muted">
        Hỏi về sâu răng, viêm lợi, viêm quanh răng, ê buốt hoặc hôi miệng.
      </p>
    </div>
  );
}

/** Câu hỏi mẫu, hiện ngay trên ô nhập khi chưa hỏi gì. */
export function Samples() {
  const { send } = useChat();
  return (
    <ul className="flex flex-wrap justify-center gap-2 px-4 pb-1">
      {SAMPLES.map((q) => (
        <li key={q}>
          <button
            onClick={() => send(q)}
            className="lift flex items-center gap-2 rounded-xl bg-surface/85 px-3.5 py-2 text-left text-[13px] text-ink shadow-raise-1 transition-[transform,box-shadow,color] hover:-translate-y-px hover:text-accent hover:shadow-raise-2"
          >
            <BrandMark size={16} />
            {q}
          </button>
        </li>
      ))}
    </ul>
  );
}

function Thread() {
  const { messages, stage, loadError } = useChat();
  const end = useRef<HTMLDivElement>(null);
  const last = messages[messages.length - 1];
  const streaming = last?.status === "streaming";
  // cuộn theo cả lúc câu trả lời đang dài ra
  useLayoutEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages.length, stage, streaming ? last.content.length : 0]);

  return (
    <div className="flex-1 overflow-y-auto" aria-live="polite">
      <div className="mx-auto w-full max-w-prose space-y-7 px-5 py-8">
        {loadError && <p className="text-sm text-muted">{loadError}</p>}
        {messages.map((m) => (m.role === "user" ? <Question key={m.id} text={m.content} /> : <Answer key={m.id} m={m} />))}
        {stage && !streaming && <Waiting stage={stage} />}
        <div ref={end} />
      </div>
    </div>
  );
}

function Question({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p
        className="max-w-[85%] whitespace-pre-wrap rounded-3xl rounded-br-md px-4 py-2.5 text-[15px] leading-relaxed text-on-accent shadow-glow"
        style={{ background: "linear-gradient(110deg, rgb(var(--accent)), rgb(var(--iris)))" }}
      >
        {text}
      </p>
    </div>
  );
}

/** Câu trả lời có ba dạng: thường, cần lưu ý (bị chặn vì an toàn), lỗi. */
function Answer({ m }: { m: Message }) {
  const variant = m.status === "error" ? "error" : m.tone === "warning" ? "caution" : "default";
  if (variant === "error") {
    return (
      <p className="flex items-start gap-2 pl-11 text-sm font-medium text-danger">
        <AlertIcon size={18} className="mt-0.5 shrink-0" />
        {m.content}
      </p>
    );
  }
  const { body, note } = splitNote(m.content);
  return (
    <div className="flex gap-3">
      <span className="mt-0.5 shrink-0 drop-shadow-[0_3px_6px_rgb(var(--iris)/0.3)]">
        <BrandMark size={30} />
      </span>
      <article
        className={`min-w-0 flex-1 rounded-2xl px-4 py-3 ${
          variant === "caution"
            ? "border-l-4 border-sun bg-sun-soft"
            : "bg-surface/85 shadow-raise-1"
        }`}
      >
        {variant === "caution" && (
          <p className="mb-1.5 flex items-center gap-1.5 text-sm font-semibold">
            <AlertIcon size={17} />
            Cần lưu ý
          </p>
        )}
        <div className="space-y-3 text-[15px] leading-[1.75]">
          {body.split(/\n{2,}/).map((p, i, all) => (
            <p key={i} className="whitespace-pre-wrap">
              {p}
              {m.status === "streaming" && i === all.length - 1 && !note && <Caret />}
            </p>
          ))}
        </div>
        {note && (
          <p className="mt-4 rounded-xl bg-mist px-3.5 py-2.5 text-[13px] leading-relaxed text-muted">
            {note}
            {m.status === "streaming" && <Caret />}
          </p>
        )}
        {m.status !== "streaming" && (m.references?.length || 0) > 0 && <References items={m.references!} />}
        {m.status !== "streaming" && typeof m.id === "number" && <FeedbackBar messageId={m.id} feedback={m.feedback} />}
      </article>
    </div>
  );
}

function References({ items }: { items: ReferenceItem[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-3 border-t border-line/70 pt-2.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 text-xs font-medium text-muted hover:text-accent"
      >
        <BookIcon size={14} />
        Nguồn tham khảo ({items.length})
        <ChevronIcon size={14} className={`transition-transform ${open ? "rotate-90" : ""}`} />
      </button>
      {open && (
        <ul className="mt-2 space-y-1.5 text-xs">
          {items.map((r, i) => (
            <li key={`${r.label}-${r.title || i}`} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 rounded-lg bg-mist/70 px-2.5 py-1.5">
              <span className="font-semibold text-ink">{r.label}</span>
              {r.title && <span className="text-muted">· {r.title}</span>}
              {r.url && (
                <a
                  href={r.url}
                  target="_blank"
                  rel="noreferrer"
                  className="ml-auto font-medium text-accent hover:underline"
                >
                  Xem nguồn
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FeedbackBar({ messageId, feedback }: { messageId: number; feedback?: Message["feedback"] }) {
  const { setFeedback, clearFeedback } = useChat();
  const [showComment, setShowComment] = useState(false);
  const [comment, setComment] = useState(feedback?.comment || "");
  const [busy, setBusy] = useState(false);

  async function pick(rating: "helpful" | "inaccurate") {
    if (busy) return;
    setBusy(true);
    try {
      if (feedback?.rating === rating && !showComment) {
        await clearFeedback(messageId);
        setShowComment(false);
      } else {
        await setFeedback(messageId, rating, rating === "inaccurate" ? comment : undefined);
        setShowComment(rating === "inaccurate");
      }
    } catch {
      /* giữ trạng thái cũ nếu lỗi mạng */
    } finally {
      setBusy(false);
    }
  }

  async function submitComment(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await setFeedback(messageId, "inaccurate", comment);
      setShowComment(false);
    } catch {
      /* giữ nguyên ô nhập */
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-2.5 pt-1">
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-faint">
        <button
          type="button"
          disabled={busy}
          onClick={() => pick("helpful")}
          className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 transition-colors ${
            feedback?.rating === "helpful"
              ? "bg-ok/15 font-medium text-ok"
              : "hover:bg-sunken hover:text-ink"
          }`}
          aria-pressed={feedback?.rating === "helpful"}
        >
          <ThumbUpIcon size={14} />
          Hữu ích
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => pick("inaccurate")}
          className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 transition-colors ${
            feedback?.rating === "inaccurate"
              ? "bg-danger/10 font-medium text-danger"
              : "hover:bg-sunken hover:text-ink"
          }`}
          aria-pressed={feedback?.rating === "inaccurate"}
        >
          <ThumbDownIcon size={14} />
          Chưa chính xác
        </button>
        {feedback && !showComment && (
          <span className="text-[11.5px] text-muted">
            Cảm ơn bạn đã phản hồi{feedback.comment ? `: “${feedback.comment}”` : "."}
          </span>
        )}
      </div>
      {showComment && (
        <form onSubmit={submitComment} className="mt-2 flex gap-2">
          <input
            type="text"
            maxLength={500}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Ghi chú ngắn phần chưa chính xác (không bắt buộc)…"
            className="field flex-1 py-1.5 text-xs"
          />
          <button type="submit" disabled={busy} className="btn-primary py-1.5 text-xs">
            Gửi
          </button>
        </form>
      )}
    </div>
  );
}

/** Con trỏ nhấp nháy ở cuối câu trả lời đang sinh. */
function Caret() {
  return (
    <span
      className="caret ml-0.5 inline-block h-[1.05em] w-[2px] translate-y-[0.15em] rounded-full bg-accent"
      aria-hidden="true"
    />
  );
}

function Waiting({ stage }: { stage: Stage }) {
  return (
    <div className="flex items-center gap-3" role="status">
      <BrandMark size={30} />
      <span className="flex items-center gap-3 rounded-2xl bg-surface/85 px-4 py-2.5 text-sm text-muted shadow-raise-1">
        <span className="flex gap-1" aria-hidden="true">
          <span className="dot h-1.5 w-1.5 rounded-full bg-accent" />
          <span className="dot h-1.5 w-1.5 rounded-full bg-accent" />
          <span className="dot h-1.5 w-1.5 rounded-full bg-iris" />
        </span>
        {STAGE_LABEL[stage]}
      </span>
    </div>
  );
}
