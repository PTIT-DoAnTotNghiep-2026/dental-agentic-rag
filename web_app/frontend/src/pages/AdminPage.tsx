import { FormEvent, useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime, formatMs } from "../lib/format";
import { match, navigate } from "../lib/router";
import type {
  AdminConversation,
  AdminConversationRow,
  AdminUser,
  KbItem,
  KbQueueResponse,
  QaCacheStatsResponse,
} from "../types";
import { BackIcon, ChevronIcon } from "../components/icons";
import { TraceView, Verdict } from "../components/TraceView";
import { PageHeader } from "../features/shell/AppShell";

const PAGE = 30;
const DISEASE_TOPICS: { id: string; label: string }[] = [
  { id: "sau-rang", label: "Sâu răng" },
  { id: "viem-loi", label: "Viêm lợi" },
  { id: "viem-quanh-rang", label: "Viêm quanh răng" },
  { id: "e-buot", label: "Ê buốt răng" },
  { id: "hoi-mieng", label: "Hôi miệng" },
];

/** Trang quản trị: /admin (mọi cuộc trò chuyện), /admin/users, /admin/kb, /admin/cache, /admin/c/:id. */
export function AdminPage({ path }: { path: string }) {
  const conversationId = match(path, "/admin/c/");
  if (conversationId) return <ConversationDetail id={conversationId} />;
  if (path === "/admin/users") {
    return (
      <>
        <PageHeader title="Người dùng" subtitle="Tài khoản và số cuộc trò chuyện" />
        <div className="min-h-0 flex-1 overflow-y-auto">
          <UserList />
        </div>
      </>
    );
  }
  if (path === "/admin/kb") {
    return (
      <>
        <PageHeader
          title="Duyệt tri thức (KB Review)"
          subtitle="Đoạn bằng chứng nạp từ Tool 2 chờ duyệt vào kho hoặc ngừng sử dụng"
        />
        <div className="min-h-0 flex-1 overflow-y-auto">
          <KbReviewView />
        </div>
      </>
    );
  }
  if (path === "/admin/cache") {
    return (
      <>
        <PageHeader
          title="Giám sát & Hiệu chỉnh QA Cache"
          subtitle="Thống kê tái sử dụng hỏi đáp, gán nhãn kiểm định ngưỡng và dọn mục hết hạn"
        />
        <div className="min-h-0 flex-1 overflow-y-auto">
          <QaCacheView />
        </div>
      </>
    );
  }
  return (
    <>
      <PageHeader title="Tất cả hội thoại" subtitle="Câu hỏi, câu trả lời và trace của mọi người dùng" />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <ConversationList />
      </div>
    </>
  );
}

// ---------------------------------------------------------------- danh sách

function ConversationList() {
  const [rows, setRows] = useState<AdminConversationRow[]>([]);
  const [total, setTotal] = useState(0);
  const [outcomes, setOutcomes] = useState<string[]>([]);
  const [username, setUsername] = useState("");
  const [outcome, setOutcome] = useState("");
  const [filter, setFilter] = useState({ username: "", outcome: "" });
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api
      .adminConversations({ ...filter, limit: PAGE, offset })
      .then((r) => {
        setRows(r.items);
        setTotal(r.total);
        setOutcomes(r.outcomes);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [filter, offset]);

  function apply(e: FormEvent) {
    e.preventDefault();
    setOffset(0);
    setFilter({ username: username.trim(), outcome });
  }

  return (
    <div className="mx-auto max-w-6xl px-4 pb-8 pt-2 md:px-7">
      <form onSubmit={apply} className="mb-5 flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <label htmlFor="f-user" className="caption block">
            Người dùng
          </label>
          <input
            id="f-user"
            className="field w-44 py-2"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="tên đăng nhập"
          />
        </div>
        <div className="space-y-1">
          <label htmlFor="f-outcome" className="caption block">
            Kết quả
          </label>
          <select
            id="f-outcome"
            className="field w-56 py-2"
            value={outcome}
            onChange={(e) => {
              setOutcome(e.target.value);
              setOffset(0);
              setFilter((f) => ({ ...f, outcome: e.target.value }));
            }}
          >
            <option value="">Tất cả</option>
            <option value="safety:">safety:*</option>
            {outcomes.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
        </div>
        <button className="btn-primary" type="submit">
          Lọc
        </button>
        <p className="ml-auto text-sm text-muted">{loading ? "Đang tải…" : `${total} cuộc trò chuyện`}</p>
      </form>

      {error && <p className="mb-4 text-sm text-danger">{error}</p>}

      <div className="overflow-x-auto rounded-2xl bg-surface/85 shadow-raise-1">
        <table className="w-full min-w-[720px] text-sm">
          <thead>
            <tr className="border-b border-line text-left">
              {["Cập nhật", "Người dùng", "Tiêu đề", "Tin", "Kết quả cuối", "Thời gian", ""].map((h) => (
                <th key={h} className="caption px-4 py-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.id}
                onClick={() => navigate(`/admin/c/${r.id}`)}
                className="cursor-pointer border-b border-line last:border-0 hover:bg-sunken/60"
              >
                <td className="whitespace-nowrap px-4 py-2.5 text-muted tabular-nums">{formatDateTime(r.updated_at)}</td>
                <td className="px-4 py-2.5">{r.username}</td>
                <td className="max-w-[22rem] px-4 py-2.5">
                  <a
                    href={`/admin/c/${r.id}`}
                    onClick={(e) => e.preventDefault()}
                    className="block truncate hover:text-accent"
                    title={r.title}
                  >
                    {r.title}
                  </a>
                  <Flags
                    deleted={!!r.deleted_at}
                    mock={r.mock}
                    error={r.has_error}
                    inaccurate={r.inaccurate_count || 0}
                    helpful={r.helpful_count || 0}
                  />
                </td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{r.message_count}</td>
                <td className="px-4 py-2.5">
                  <Outcome value={r.outcome} />
                </td>
                <td className="whitespace-nowrap px-4 py-2.5 tabular-nums text-muted">{formatMs(r.latency_ms)}</td>
                <td className="px-2 text-faint">
                  <ChevronIcon size={16} />
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-10 text-center text-muted">
                  {loading ? "Đang tải…" : "Chưa có cuộc trò chuyện nào."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {total > PAGE && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm">
          <button className="btn-quiet" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            Trang trước
          </button>
          <span className="text-muted tabular-nums">
            {offset + 1}–{Math.min(offset + PAGE, total)} / {total}
          </span>
          <button className="btn-quiet" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
            Trang sau
          </button>
        </div>
      )}
    </div>
  );
}

function Flags({
  deleted,
  mock,
  error,
  inaccurate = 0,
  helpful = 0,
}: {
  deleted: boolean;
  mock: boolean;
  error: boolean;
  inaccurate?: number;
  helpful?: number;
}) {
  if (!deleted && !mock && !error && !inaccurate && !helpful) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1.5">
      {deleted && <Tag>đã xóa</Tag>}
      {mock && <Tag>mock</Tag>}
      {error && <Tag tone="danger">lỗi</Tag>}
      {inaccurate > 0 && <Tag tone="danger">báo sai ({inaccurate})</Tag>}
      {helpful > 0 && <Tag tone="ok">hữu ích ({helpful})</Tag>}
    </span>
  );
}

const TAG_TONE = {
  neutral: "bg-sunken text-muted",
  danger: "bg-danger/10 text-danger",
  sun: "bg-sun-soft text-ink",
  ok: "bg-ok/15 text-ok",
} as const;

function Tag({ children, tone = "neutral" }: { children: React.ReactNode; tone?: keyof typeof TAG_TONE }) {
  return (
    <span
      className={`rounded-md px-2 py-0.5 text-xs font-bold ${
        TAG_TONE[tone]
      }`}
    >
      {children}
    </span>
  );
}

function Outcome({ value }: { value: string | null }) {
  if (!value) return <span className="text-faint">—</span>;
  if (value.startsWith("safety:")) return <Tag tone="sun">{value}</Tag>;
  if (["sufficient", "partial", "insufficient"].includes(value)) return <Verdict v={value} />;
  return <span className="text-muted">{value}</span>;
}

// ---------------------------------------------------------------- chi tiết

function ConversationDetail({ id }: { id: string }) {
  const [conv, setConv] = useState<AdminConversation | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setConv(null);
    api
      .adminConversation(id)
      .then(setConv)
      .catch((e) => setError(e.message));
  }, [id]);

  const back = (
    <a
      href="/admin"
      onClick={(e) => {
        e.preventDefault();
        navigate("/admin");
      }}
      className="btn-quiet px-2"
      aria-label="Về danh sách"
      title="Về danh sách"
    >
      <BackIcon size={18} />
    </a>
  );

  if (error || !conv)
    return (
      <>
        <PageHeader title="Chi tiết hội thoại" actions={back} />
        <p className={`px-4 md:px-7 ${error ? "text-danger" : "text-muted"}`}>{error ?? "Đang tải…"}</p>
      </>
    );

  // ghép từng câu hỏi với câu trả lời ngay sau nó
  const turns: { q: AdminConversation["messages"][number]; a?: AdminConversation["messages"][number] }[] = [];
  for (const m of conv.messages) {
    if (m.role === "user") turns.push({ q: m });
    else if (turns.length && !turns[turns.length - 1].a) turns[turns.length - 1].a = m;
  }

  return (
    <>
      <PageHeader
        title={conv.title}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <span>{conv.username}</span>
            <span>·</span>
            <span>{formatDateTime(conv.created_at)}</span>
            {conv.deleted_at && <Tag>đã xóa {formatDateTime(conv.deleted_at)}</Tag>}
            {conv.pending && <Tag>đang xử lý</Tag>}
          </span>
        }
        actions={back}
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <ol className="mx-auto max-w-4xl space-y-5 px-4 pb-8 pt-2 md:px-7">
          {turns.map(({ q, a }, i) => (
            <Turn key={q.id} index={i + 1} q={q} a={a} defaultOpen={i === turns.length - 1} />
          ))}
        </ol>
      </div>
    </>
  );
}

function Turn({
  index,
  q,
  a,
  defaultOpen,
}: {
  index: number;
  q: AdminConversation["messages"][number];
  a?: AdminConversation["messages"][number];
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <li className="rounded-2xl bg-surface/85 shadow-raise-1">
      <div className="p-4">
        <p className="caption mb-1">Câu hỏi {index}</p>
        <p className="whitespace-pre-wrap font-medium">{q.content}</p>
        {a ? (
          <>
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <Outcome value={a.outcome} />
              <span className="text-muted tabular-nums">{formatMs(a.latency_ms)}</span>
              {a.trace?.mock && <Tag>mock</Tag>}
              {a.trace?.truncated && <Tag>trace đã rút gọn</Tag>}
              {a.feedback?.rating === "helpful" && <Tag tone="ok">người dùng: hữu ích</Tag>}
              {a.feedback?.rating === "inaccurate" && (
                <Tag tone="danger">
                  người dùng: chưa chính xác{a.feedback.comment ? ` — ${a.feedback.comment}` : ""}
                </Tag>
              )}
            </div>
            <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-muted">{a.content}</p>
            {a.error && (
              <p className="mt-2 rounded-lg bg-danger/10 px-3 py-2 font-mono text-xs text-danger">{a.error}</p>
            )}
          </>
        ) : (
          <p className="mt-3 text-sm text-faint">Chưa có câu trả lời.</p>
        )}
      </div>
      {a?.trace && (
        <div className="border-t border-line">
          <button
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            className="flex w-full items-center gap-1.5 px-4 py-2.5 text-sm font-medium text-muted hover:text-ink"
          >
            <ChevronIcon size={16} className={`transition-transform ${open ? "rotate-90" : ""}`} />
            Trace
          </button>
          {open && (
            <div className="px-4 pb-5">
              <TraceView trace={a.trace} />
            </div>
          )}
        </div>
      )}
    </li>
  );
}

// ---------------------------------------------------------------- người dùng

function UserList() {
  const [users, setUsers] = useState<AdminUser[]>([]);
  useEffect(() => {
    api.adminUsers().then(setUsers).catch(() => undefined);
  }, []);
  return (
    <div className="mx-auto max-w-4xl px-4 pb-8 pt-2 md:px-7">
      <div className="overflow-x-auto rounded-2xl bg-surface/85 shadow-raise-1">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-line text-left">
              {["Tên đăng nhập", "Quyền", "Ngày tạo", "Cuộc trò chuyện"].map((h) => (
                <th key={h} className="caption px-4 py-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id} className="border-b border-line last:border-0">
                <td className="px-4 py-2.5 font-medium">{u.username}</td>
                <td className="px-4 py-2.5">
                  {u.role === "admin" ? <span className="text-accent">admin</span> : <span className="text-muted">user</span>}
                </td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{formatDateTime(u.created_at)}</td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{u.conversations}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- duyệt kho tri thức (KB Review)

function KbReviewView() {
  const [status, setStatus] = useState("quarantined");
  const [origin, setOrigin] = useState("api_ingested");
  const [data, setData] = useState<KbQueueResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [reembedding, setReembedding] = useState(false);

  const load = () => {
    setLoading(true);
    api
      .adminKbQueue({ status, origin, limit: 50, offset: 0 })
      .then((res) => {
        setData(res);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(load, [status, origin]);

  async function handleReview(chunkId: string, action: "approve" | "retire", topics?: string[]) {
    setBusyId(chunkId);
    setNotice(null);
    setError(null);
    try {
      const res = await api.adminKbReview(chunkId, action, topics);
      setNotice(
        action === "approve"
          ? `Đã duyệt đoạn vào kho (${res.embedded ? "đã nhúng vector ngay" : "chờ nhúng vector ở chế độ thật"}).`
          : `Đã ngừng dùng đoạn (đánh dấu stale ${res.stale_qa_count || 0} mục QA phụ thuộc).`,
      );
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Thao tác thất bại");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReembed() {
    setReembedding(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.adminKbReembed();
      setNotice(`Đã nhúng bổ sung ${res.embedded} vector cho các nhóm: ${res.topics.join(", ") || "không có"}.`);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không thể nhúng bổ sung");
    } finally {
      setReembedding(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 pb-8 pt-2 md:px-7">
      {data && !data.available && (
        <p className="rounded-2xl bg-surface/85 p-5 text-sm text-muted shadow-raise-1">
          Database hiện tại chưa có bảng kho tri thức (`dental_clinic_knowledge`). Hãy bật PostgreSQL với `init.sql` đầy
          đủ để sử dụng tính năng duyệt tri thức.
        </p>
      )}
      {data?.available && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatCard label="Chờ duyệt" value={data.counts.quarantined} />
            <StatCard label="Đang dùng" value={data.counts.active} />
            <StatCard label="Đã ngừng" value={data.counts.retired} />
            <StatCard label="Thiếu vector" value={data.missing_embeddings} />
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <label htmlFor="kb-status" className="caption block">
                Trạng thái
              </label>
              <select
                id="kb-status"
                className="field w-44 py-2"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="quarantined">Chờ duyệt</option>
                <option value="active">Đang dùng</option>
                <option value="retired">Đã ngừng</option>
                <option value="all">Tất cả</option>
              </select>
            </div>
            <div className="space-y-1">
              <label htmlFor="kb-origin" className="caption block">
                Nguồn gốc
              </label>
              <select
                id="kb-origin"
                className="field w-44 py-2"
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
              >
                <option value="api_ingested">API Tool 2 nạp vào</option>
                <option value="curated">Kho chuẩn hóa</option>
                <option value="all">Tất cả</option>
              </select>
            </div>
            {data.missing_embeddings > 0 && (
              <button className="btn-primary ml-auto" disabled={reembedding} onClick={handleReembed}>
                {reembedding ? "Đang nhúng…" : `Nhúng ${data.missing_embeddings} đoạn thiếu`}
              </button>
            )}
          </div>

          {notice && <p className="rounded-xl bg-ok/15 px-3.5 py-2 text-sm text-ok">{notice}</p>}
          {error && <p className="rounded-xl bg-danger/10 px-3.5 py-2 text-sm text-danger">{error}</p>}

          <ul className="space-y-3">
            {data.items.map((item) => (
              <KbItemCard key={item.chunk_id} item={item} busy={busyId === item.chunk_id} onReview={handleReview} />
            ))}
            {data.items.length === 0 && (
              <li className="rounded-2xl bg-surface/85 px-4 py-10 text-center text-sm text-muted shadow-raise-1">
                {loading ? "Đang tải…" : "Không có đoạn tri thức nào ở bộ lọc này."}
              </li>
            )}
          </ul>
        </>
      )}
    </div>
  );
}

function KbItemCard({
  item,
  busy,
  onReview,
}: {
  item: KbItem;
  busy: boolean;
  onReview: (chunkId: string, action: "approve" | "retire", topics?: string[]) => void;
}) {
  const [selected, setSelected] = useState<string[]>(item.topics || []);
  const [expanded, setExpanded] = useState(false);

  function toggleTopic(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  return (
    <li className="rounded-2xl bg-surface/85 p-4 shadow-raise-1">
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="font-medium">{item.title || item.chunk_id}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="font-mono">{item.chunk_id}</span>
            <span>·</span>
            <span>{item.source}</span>
            <span>·</span>
            <span>{item.lang}</span>
            {item.ext_id && <span>· {item.ext_id_type}: {item.ext_id}</span>}
          </p>
        </div>
        <Tag tone={item.status === "active" ? "ok" : item.status === "retired" ? "danger" : "sun"}>{item.status}</Tag>
      </div>

      <p className={`mt-2.5 whitespace-pre-wrap text-sm leading-relaxed text-muted ${expanded ? "" : "line-clamp-3"}`}>
        {item.text}
      </p>
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="mt-1 text-xs font-medium text-accent hover:underline"
      >
        {expanded ? "Thu gọn" : "Xem toàn văn"}
      </button>

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <div className="flex flex-wrap gap-1.5">
          {DISEASE_TOPICS.map((t) => {
            const on = selected.includes(t.id);
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => toggleTopic(t.id)}
                className={`rounded-lg px-2.5 py-1 text-xs transition-colors ${
                  on ? "bg-accent text-on-accent font-medium" : "bg-sunken text-muted hover:text-ink"
                }`}
              >
                {t.label}
              </button>
            );
          })}
        </div>
        <div className="ml-auto flex gap-2">
          {item.status !== "active" && (
            <button
              type="button"
              disabled={busy || selected.length === 0}
              onClick={() => onReview(item.chunk_id, "approve", selected)}
              className="btn-primary py-1.5 text-xs"
            >
              Duyệt vào kho
            </button>
          )}
          {item.status !== "retired" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onReview(item.chunk_id, "retire")}
              className="btn-quiet py-1.5 text-xs text-danger"
            >
              Ngừng dùng
            </button>
          )}
        </div>
      </div>
    </li>
  );
}

// ---------------------------------------------------------------- giám sát & hiệu chỉnh QA Cache

function QaCacheView() {
  const [decision, setDecision] = useState("");
  const [feedback, setFeedback] = useState("");
  const [data, setData] = useState<QaCacheStatsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    api
      .adminQaCacheStats({ decision: decision || undefined, feedback: feedback || undefined, limit: 40, offset: 0 })
      .then((res) => {
        setData(res);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(load, [decision, feedback]);

  async function expireNow() {
    setNotice(null);
    setError(null);
    try {
      const r = await api.adminQaExpire();
      setNotice(`Đã đánh dấu hết hạn (stale) ${r.expired} mục QA Cache quá TTL.`);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Lỗi khi dọn hết hạn");
    }
  }

  async function markLog(id: number, val: "correct" | "wrong_match" | null) {
    try {
      await api.adminQaLogFeedback(id, val);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không lưu được nhãn");
    }
  }

  async function setEntryStatus(id: number, st: "stale" | "retired") {
    try {
      await api.adminQaEntryStatus(id, st);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không cập nhật được trạng thái");
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 pb-8 pt-2 md:px-7">
      {data && !data.available && (
        <p className="rounded-2xl bg-surface/85 p-5 text-sm text-muted shadow-raise-1">
          Database hiện tại chưa có bảng QA Cache (`qa_entries` / `qa_lookup_log`).
        </p>
      )}
      {data?.available && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <StatCard label="QA đang dùng" value={data.entries_by_status.active} />
            <StatCard label="QA stale" value={data.entries_by_status.stale} />
            <StatCard label="Đúng khớp" value={data.feedback_counts.correct} />
            <StatCard label="Khớp sai" value={data.feedback_counts.wrong_match} />
            <StatCard label="Chưa gán nhãn" value={data.feedback_counts.unlabeled} />
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <label htmlFor="qa-dec" className="caption block">
                Quyết định tra cứu
              </label>
              <select
                id="qa-dec"
                className="field w-48 py-2"
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
              >
                <option value="">Tất cả</option>
                {Object.keys(data.decisions).map((d) => (
                  <option key={d} value={d}>
                    {d} ({data.decisions[d]})
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label htmlFor="qa-fb" className="caption block">
                Gán nhãn kiểm định
              </label>
              <select
                id="qa-fb"
                className="field w-44 py-2"
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
              >
                <option value="">Tất cả</option>
                <option value="unlabeled">Chưa gán nhãn</option>
                <option value="correct">Đúng khớp</option>
                <option value="wrong_match">Khớp sai</option>
              </select>
            </div>
            <button className="btn-primary ml-auto" onClick={expireNow}>
              Dọn mục hết hạn
            </button>
          </div>

          {notice && <p className="rounded-xl bg-ok/15 px-3.5 py-2 text-sm text-ok">{notice}</p>}
          {error && <p className="rounded-xl bg-danger/10 px-3.5 py-2 text-sm text-danger">{error}</p>}

          <section className="overflow-x-auto rounded-2xl bg-surface/85 shadow-raise-1">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-b border-line text-left">
                  {["Thời điểm", "Câu hỏi", "Quyết định", "Độ giống", "Ý định", "Hiệu chỉnh"].map((h) => (
                    <th key={h} className="caption px-4 py-3">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.logs.map((l) => (
                  <tr key={l.id} className="border-b border-line last:border-0">
                    <td className="whitespace-nowrap px-4 py-2.5 text-xs text-muted tabular-nums">
                      {formatDateTime(l.asked_at)}
                    </td>
                    <td className="max-w-xs px-4 py-2.5">
                      <p className="truncate font-medium" title={l.question_norm}>
                        {l.question_norm}
                      </p>
                      {l.matched_question && (
                        <p className="truncate text-xs text-muted" title={l.matched_question}>
                          ↔ {l.matched_question}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <Tag tone={l.decision.startsWith("hit") ? "ok" : l.decision.startsWith("rejected") ? "sun" : "neutral"}>
                        {l.decision}
                      </Tag>
                    </td>
                    <td className="px-4 py-2.5 tabular-nums text-muted">
                      {l.best_similarity !== null ? l.best_similarity.toFixed(3) : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-muted">{l.intent || "—"}</td>
                    <td className="whitespace-nowrap px-4 py-2.5">
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => markLog(l.id, l.feedback === "correct" ? null : "correct")}
                          className={`rounded-lg px-2 py-1 text-xs ${
                            l.feedback === "correct" ? "bg-ok/20 font-semibold text-ok" : "bg-sunken text-muted hover:text-ink"
                          }`}
                        >
                          Đúng khớp
                        </button>
                        <button
                          type="button"
                          onClick={() => markLog(l.id, l.feedback === "wrong_match" ? null : "wrong_match")}
                          className={`rounded-lg px-2 py-1 text-xs ${
                            l.feedback === "wrong_match"
                              ? "bg-danger/15 font-semibold text-danger"
                              : "bg-sunken text-muted hover:text-ink"
                          }`}
                        >
                          Khớp sai
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {data.logs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-muted">
                      {loading ? "Đang tải…" : "Chưa có nhật ký tra cứu QA Cache."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>

          {data.entries.length > 0 && (
            <section className="space-y-2">
              <h2 className="caption px-1">Các mục QA Cache gần đây</h2>
              <div className="overflow-x-auto rounded-2xl bg-surface/85 shadow-raise-1">
                <table className="w-full min-w-[700px] text-sm">
                  <thead>
                    <tr className="border-b border-line text-left">
                      {["ID", "Câu hỏi gốc", "Nhóm", "Trạng thái", "Phiên bản", "Thao tác"].map((h) => (
                        <th key={h} className="caption px-4 py-3">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.entries.map((e) => (
                      <tr key={e.id} className="border-b border-line last:border-0">
                        <td className="px-4 py-2.5 tabular-nums text-muted">#{e.id}</td>
                        <td className="max-w-sm px-4 py-2.5">
                          <p className="truncate font-medium">{e.canonical_question || "(không có câu gốc)"}</p>
                          <p className="truncate text-xs text-muted">{e.answer_preview}</p>
                        </td>
                        <td className="px-4 py-2.5 text-xs text-muted">{e.topics.join(", ") || "—"}</td>
                        <td className="px-4 py-2.5">
                          <Tag tone={e.status === "active" ? "ok" : e.status === "stale" ? "sun" : "danger"}>
                            {e.status}
                          </Tag>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-muted">{e.pipeline_version}</td>
                        <td className="whitespace-nowrap px-4 py-2.5">
                          {e.status === "active" && (
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                onClick={() => setEntryStatus(e.id, "stale")}
                                className="rounded-lg bg-sunken px-2 py-1 text-xs text-muted hover:text-ink"
                              >
                                Stale
                              </button>
                              <button
                                type="button"
                                onClick={() => setEntryStatus(e.id, "retired")}
                                className="rounded-lg bg-danger/10 px-2 py-1 text-xs text-danger"
                              >
                                Ngừng
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-2xl bg-surface/85 px-4 py-3 shadow-raise-1">
      <p className="caption">{label}</p>
      <p className="mt-1 text-2xl font-light tabular-nums">{value}</p>
    </div>
  );
}
