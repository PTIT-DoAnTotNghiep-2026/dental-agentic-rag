// Hiển thị trace của một câu trả lời cho admin: route, các vòng tìm kiếm, CHECK, đoạn dùng để trả lời, thời gian.
import { useMemo, useState } from "react";
import type { Passage, Trace } from "../types";
import { formatSeconds } from "../lib/format";
import { ChevronIcon } from "./icons";

export function TraceView({ trace }: { trace: Trace }) {
  const passages = useMemo(() => {
    const map = new Map<string, Passage>();
    for (const p of [...(trace.checked_passages || []), ...(trace.used || [])]) map.set(p.id, p);
    return map;
  }, [trace]);
  const usedIds = new Set((trace.used || []).map((p) => p.id));
  const route = trace.route;

  return (
    <div className="space-y-6 text-sm">
      {route && (
        <Section title="Bước 1: phân loại câu hỏi (route)">
          <Grid
            rows={[
              ["safety", route.safety + (route.rule_override ? " (luật từ khóa)" : "")],
              ["scope", route.scope],
              ["nhóm bệnh", route.groups?.join(", ") || "—"],
              ["công cụ", route.tools?.join(", ") || "—"],
              ["query_vi", route.query_vi],
              ["query_en", route.query_en],
            ]}
          />
          {trace.qa_store && (
            <p className="mt-2 text-muted">
              QA store: <Mono>{String(trace.qa_store.decision)}</Mono>
              {typeof trace.qa_store.similarity === "number" && <>, độ giống {trace.qa_store.similarity.toFixed(3)}</>}
            </p>
          )}
        </Section>
      )}

      {(trace.rounds || []).map((r, i) => {
        const check = trace.checks?.[i];
        return (
          <Section key={r.round} title={i === 0 ? "Bước 2: tìm tài liệu, vòng 1" : `Tìm lại (retry), vòng ${r.round}`}>
            <Grid
              rows={[
                ["công cụ", r.tools.join(", ")],
                ["query_vi", r.query_vi],
                ["query_en", r.query_en],
                ["ứng viên", `${r.candidate_ids.length} đoạn, giữ ${r.passage_ids.length}`],
              ]}
            />
            <ol className="mt-3 space-y-2">
              {r.passage_ids.map((id) => (
                <PassageRow key={id} id={id} p={passages.get(id)} used={usedIds.has(id)} />
              ))}
            </ol>
            {check && (
              <div className="mt-4 rounded-xl bg-mist/60 p-3 shadow-inset">
                <p className="font-medium">
                  CHECK: <Verdict v={check.verdict} />
                  {check.json_valid === false && <span className="ml-2 text-danger">JSON lỗi</span>}
                </p>
                <p className="mt-1 text-muted">
                  Bằng chứng: {check.evidence_ids.length ? <Mono>{check.evidence_ids.join(", ")}</Mono> : "không có"}
                </p>
                {check.aspects?.length > 0 && (
                  <ul className="mt-2 space-y-1">
                    {check.aspects.map((a, k) => (
                      <li key={k} className="flex gap-2">
                        <span className="text-faint">–</span>
                        <span>
                          {a.need || "(không ghi)"}{" "}
                          <span className="text-muted">
                            → {a.evidence?.length ? `đoạn ${a.evidence.join(", ")}` : "chưa có bằng chứng"}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {check.retry && (
                  <p className="mt-2 text-muted">
                    Yêu cầu tìm lại ({check.retry.tools?.join(", ") || "mọi công cụ"}): {check.retry.query_vi}
                  </p>
                )}
              </div>
            )}
          </Section>
        );
      })}

      {(trace.tool2_calls?.length || 0) > 0 && (
        <Section title="Tool 2 (API y khoa)">
          <ul className="space-y-1">
            {trace.tool2_calls!.map((c, i) => (
              <li key={i}>
                Vòng {c.round}: <Mono>{c.tried?.join(" → ") || "—"}</Mono>, {formatSeconds(c.seconds)}
                {c.errors && Object.keys(c.errors).length > 0 && (
                  <span className="text-danger">, lỗi: {Object.keys(c.errors).join(", ")}</span>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {(trace.post_check?.length || 0) > 0 && (
        <Section title="Sửa theo luật sau ANSWER">
          <Mono>{trace.post_check!.join(", ")}</Mono>
        </Section>
      )}

      {trace.timing && <Timing timing={trace.timing} />}

      {(trace.errors?.length || 0) > 0 && (
        <Section title="Lỗi">
          <ul className="space-y-1 text-danger">
            {trace.errors!.map((e, i) => (
              <li key={i}>
                <Mono>{e}</Mono>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <details className="group">
        <summary className="flex cursor-pointer list-none items-center gap-1 text-muted hover:text-ink">
          <ChevronIcon size={16} className="transition-transform group-open:rotate-90" />
          JSON đầy đủ
        </summary>
        <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-sunken p-3 font-mono text-xs leading-relaxed">
          {JSON.stringify(trace, null, 2)}
        </pre>
      </details>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h4 className="mb-2 text-sm font-extrabold">{title}</h4>
      {children}
    </section>
  );
}

function Grid({ rows }: { rows: [string, string | undefined | null][] }) {
  return (
    <dl className="grid grid-cols-[7rem_1fr] gap-x-4 gap-y-1">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words">{v || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Mono({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[12px]">{children}</code>;
}

export function Verdict({ v }: { v: string | null | undefined }) {
  const tone =
    v === "sufficient" ? "text-accent" : v === "partial" ? "text-ink underline decoration-sun decoration-2" : v ? "text-danger" : "text-faint";
  return <span className={`font-medium ${tone}`}>{v || "—"}</span>;
}

function PassageRow({ id, p, used }: { id: string; p?: Passage; used: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`rounded-xl border p-2.5 ${used ? "border-accent/40 bg-accent-soft shadow-raise-1" : "border-line"}`}>
      <button className="flex w-full items-start gap-2 text-left" onClick={() => setOpen((o) => !o)}>
        <ChevronIcon size={16} className={`mt-0.5 shrink-0 text-faint transition-transform ${open ? "rotate-90" : ""}`} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {p?.n !== undefined && <span className="text-faint">[{p.n}]</span>}
            <Mono>{id}</Mono>
            <span className="text-muted">
              {[p?.tool, p?.src, p?.lang].filter(Boolean).join(", ")}
            </span>
            {used && <span className="text-xs font-medium text-accent">dùng để trả lời</span>}
          </span>
          {p?.title && <span className="mt-1 block">{p.title}</span>}
        </span>
      </button>
      {open && (
        <div className="mt-2 pl-6">
          <p className="whitespace-pre-wrap leading-relaxed text-muted">{p?.text || "(không có nội dung)"}</p>
          {p?.url && (
            <a href={p.url} target="_blank" rel="noreferrer" className="mt-1 inline-block text-accent underline">
              Mở nguồn
            </a>
          )}
        </div>
      )}
    </li>
  );
}

const TIMING_ORDER = ["route", "qa_store", "tool1", "embed_load", "tool2", "check", "answer", "total"];

function Timing({ timing }: { timing: Record<string, number> }) {
  const keys = Object.keys(timing).sort(
    (a, b) => (TIMING_ORDER.indexOf(a) + 99) % 99 - ((TIMING_ORDER.indexOf(b) + 99) % 99),
  );
  return (
    <Section title="Thời gian">
      <table className="w-full max-w-xs">
        <tbody>
          {keys.map((k) => (
            <tr key={k} className={k === "total" ? "border-t border-line font-medium" : ""}>
              <td className="py-0.5 text-muted">{k}</td>
              <td className="py-0.5 text-right font-mono text-[12px] tabular-nums">{formatSeconds(timing[k])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}
