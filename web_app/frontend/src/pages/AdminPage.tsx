import { FormEvent, useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime, formatMs } from "../lib/format";
import { match, navigate } from "../lib/router";
import type { AdminConversation, AdminConversationRow, AdminUser } from "../types";
import { BackIcon, ChevronIcon } from "../components/icons";
import { TraceView, Verdict } from "../components/TraceView";
import { PageHeader } from "../features/shell/AppShell";

const PAGE = 30;

/** Trang quản trị: /admin (mọi cuộc trò chuyện), /admin/users, /admin/c/:id. Điều hướng nằm ở menu bên trái. */
export function AdminPage({ path }: { path: string }) {
  const conversationId = match(path, "/admin/c/");
  if (conversationId) return <ConversationDetail id={conversationId} />;
  const users = path === "/admin/users";
  return (
    <>
      <PageHeader
        title={users ? "Người dùng" : "Tất cả hội thoại"}
        subtitle={users ? "Tài khoản và số cuộc trò chuyện" : "Câu hỏi, câu trả lời và trace của mọi người dùng"}
      />
      <div className="min-h-0 flex-1 overflow-y-auto">{users ? <UserList /> : <ConversationList />}</div>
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
                  <Flags deleted={!!r.deleted_at} mock={r.mock} error={r.has_error} />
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

function Flags({ deleted, mock, error }: { deleted: boolean; mock: boolean; error: boolean }) {
  if (!deleted && !mock && !error) return null;
  return (
    <span className="mt-1 flex gap-1.5">
      {deleted && <Tag>đã xóa</Tag>}
      {mock && <Tag>mock</Tag>}
      {error && <Tag tone="danger">lỗi</Tag>}
    </span>
  );
}

const TAG_TONE = {
  neutral: "bg-sunken text-muted",
  danger: "bg-danger/10 text-danger",
  sun: "bg-sun-soft text-ink",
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
