import type { ConversationSummary } from "../types";

const DAY = 86_400_000;

function startOfDay(d: Date) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** Nhóm cuộc trò chuyện theo ngày cập nhật: Hôm nay, Hôm qua, 7 ngày qua, Trước đó. */
export function groupByDay(items: ConversationSummary[]): { label: string; items: ConversationSummary[] }[] {
  const today = startOfDay(new Date());
  const groups: Record<string, ConversationSummary[]> = {};
  const order = ["Hôm nay", "Hôm qua", "7 ngày qua", "Trước đó"];
  for (const c of items) {
    const t = startOfDay(new Date(c.updated_at));
    const label = t >= today ? order[0] : t >= today - DAY ? order[1] : t >= today - 7 * DAY ? order[2] : order[3];
    (groups[label] ||= []).push(c);
  }
  return order.filter((l) => groups[l]).map((label) => ({ label, items: groups[label] }));
}

export function formatDateTime(iso: string | null | undefined) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatSeconds(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined) return "–";
  return seconds < 10 ? `${seconds.toFixed(2)} s` : `${seconds.toFixed(1)} s`;
}

export function formatMs(ms: number | null | undefined) {
  return ms === null || ms === undefined ? "–" : formatSeconds(ms / 1000);
}

/** Tách đoạn "Lưu ý:" cuối câu trả lời để hiển thị nhẹ hơn. */
export function splitNote(text: string): { body: string; note: string | null } {
  const i = text.lastIndexOf("\nLưu ý:");
  if (i === -1) return { body: text, note: null };
  return { body: text.slice(0, i).trim(), note: text.slice(i + 1).trim() };
}
