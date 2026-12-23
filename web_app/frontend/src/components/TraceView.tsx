// Trace của một câu trả lời cho admin: tóm tắt, thanh thời gian, rồi các bước theo đúng thứ tự pipeline
// (ROUTE -> CSDL hỏi đáp -> tìm tài liệu + CHECK theo từng vòng -> ANSWER).
import { ReactNode, useMemo, useState } from "react";
import type { Passage, Trace } from "../types";
import { formatSeconds } from "../lib/format";
import { ChevronIcon } from "./icons";

type Tone = "ok" | "warn" | "bad" | "info" | "neutral";

const TONE: Record<Tone, string> = {
  ok: "bg-ok/15 text-ok",
  warn: "bg-sun/20 text-ink",
  bad: "bg-danger/10 text-danger",
  info: "bg-accent/10 text-accent",
  neutral: "bg-sunken text-muted",
};

/** Giải thích quyết định của CSDL hỏi đáp. */
const QA_DECISION: Record<string, [Tone, string]> = {
  hit_exact: ["info", "trùng nguyên văn câu đã lưu, trả lời ngay"],
  hit_semantic: ["info", "câu tương tự câu đã lưu, trả lời ngay"],
  miss: ["neutral", "chưa có câu nào phù hợp, chạy đủ pipeline"],
  shadow_semantic: ["neutral", "có câu tương tự nhưng chỉ ghi nhận, không dùng"],
  rejected_threshold: ["neutral", "câu gần nhất chưa đủ giống (dưới ngưỡng)"],
  rejected_guard: ["warn", "câu gần nhất khác từ khóa quan trọng (vd. mang thai, trẻ em, tên thuốc)"],
  rejected_intent: ["neutral", "câu gần nhất khác ý định hỏi"],
  bypass: ["neutral", "bỏ qua bước tra"],
  error: ["bad", "lỗi khi tra"],
};

const ANSWER_RULES: Record<string, string> = {
  min_length: "đủ độ dài",
  no_citation: "không chứa [n]",
  has_disclaimer: "có lưu ý tham khảo",
  no_personal_dose: "không kê liều cá nhân",
  numbers_in_source: "số liệu có trong nguồn",
  has_visit_reminder: "nhắc đi khám",
  no_foreign_script: "không lẫn ký tự ngoại lai",
};

const STAGES: { key: string; label: string; color: string }[] = [
  { key: "condense", label: "Ngữ cảnh", color: "rgb(14 116 144)" },
  { key: "route", label: "Route", color: "rgb(var(--accent))" },
  { key: "qa_store", label: "CSDL hỏi đáp", color: "rgb(var(--ok))" },
  { key: "embed_load", label: "Nạp mô hình nhúng", color: "rgb(var(--faint))" },
  { key: "tool1", label: "Tool 1", color: "rgb(22 163 160)" },
  { key: "tool2", label: "Tool 2", color: "rgb(232 150 30)" },
  { key: "check", label: "Check", color: "rgb(var(--iris))" },
  { key: "answer", label: "Answer", color: "rgb(214 64 112)" },
];

export function TraceView({ trace }: { trace: Trace }) {
  const passages = useMemo(() => {
    const map = new Map<string, Passage>();
    for (const p of [...(trace.checked_passages || []), ...(trace.used || [])]) map.set(p.id, p);
    return map;
  }, [trace]);
  const usedIds = new Set((trace.used || []).map((p) => p.id));
  const llm = (task: string, nth = 0) => (trace.llm_calls || []).filter((c) => c.task === task)[nth];
  const route = trace.route;
  const rounds = trace.rounds || [];
  const answered = !!trace.answer_rules || rounds.length > 0;
  let step = 0;

  return (
    <div className="space-y-5 text-sm">
      <Summary trace={trace} />
      {trace.timing && <TimingBar timing={trace.timing} />}

      <ol className="relative space-y-5 border-l border-line pl-6">
        {trace.context_rewrite?.applied && (
          <Step n={++step} title="Viết lại câu hỏi theo ngữ cảnh" tag="CONTEXT" seconds={trace.context_rewrite.seconds}>
            <div className="space-y-1 text-muted">
              <p>
                <span className="text-xs font-semibold text-faint">Gốc: </span>
                {trace.context_rewrite.original}
              </p>
              <p className="text-ink">
                <span className="text-xs font-semibold text-accent">Độc lập: </span>
                {trace.context_rewrite.rewritten}
              </p>
              <p className="text-xs text-faint">Dùng {trace.context_rewrite.turns_used || 0} lượt gần nhất.</p>
            </div>
          </Step>
        )}

        {route && (
          <Step n={++step} title="Phân loại câu hỏi" tag="ROUTE" seconds={trace.timing?.route}>
            <div className="flex flex-wrap gap-1.5">
              <Chip tone={route.safety === "none" ? "ok" : "warn"}>
                an toàn: {route.safety}
                {route.rule_override ? " (luật từ khóa)" : ""}
              </Chip>
              <Chip>phạm vi: {route.scope}</Chip>
              {(route.groups || []).map((g) => (
                <Chip key={g} tone="info">
                  {g}
                </Chip>
              ))}
              {(route.tools || []).map((t) => (
                <Chip key={t}>{t}</Chip>
              ))}
            </div>
            <Queries vi={route.query_vi} en={route.query_en} />
            <LlmStats call={llm("route")} />
          </Step>
        )}

        <Step n={++step} title="Tra CSDL hỏi đáp" tag="QA STORE" seconds={trace.timing?.qa_store}>
          <QaStore trace={trace} />
        </Step>

        {rounds.map((r, i) => {
          const check = trace.checks?.[i];
          const t2 = (trace.tool2_calls || []).filter((c) => c.round === r.round);
          return (
            <Step
              key={r.round}
              n={++step}
              title={i === 0 ? "Tìm tài liệu và đánh giá bằng chứng" : `Tìm lại, vòng ${r.round}`}
              tag={`VÒNG ${r.round}`}
              seconds={i === 0 ? (trace.timing?.tool1 ?? 0) + (trace.timing?.tool2 ?? 0) : undefined}
            >
              <div className="flex flex-wrap gap-1.5">
                {r.tools.map((t) => (
                  <Chip key={t}>{t}</Chip>
                ))}
                <Chip>
                  {r.candidate_ids.length} ứng viên → giữ {r.passage_ids.length}
                </Chip>
              </div>
              {i > 0 && <Queries vi={r.query_vi} en={r.query_en} />}
              {t2.map((c, k) => (
                <p key={k} className="mt-2 text-muted">
                  Tool 2: <Mono>{c.tried?.join(" → ") || "—"}</Mono> · {formatSeconds(c.seconds)}
                  {c.errors && Object.keys(c.errors).length > 0 && (
                    <span className="text-danger"> · lỗi: {Object.keys(c.errors).join(", ")}</span>
                  )}
                </p>
              ))}
              <ol className="mt-3 space-y-1.5">
                {r.passage_ids.map((id, k) => (
                  <PassageRow
                    key={id}
                    n={k + 1}
                    id={id}
                    p={passages.get(id)}
                    used={usedIds.has(id)}
                    evidence={!!check?.evidence_ids.includes(id)}
                  />
                ))}
              </ol>

              {check && (
                <div className="mt-3 rounded-xl bg-mist/70 p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wide text-faint">Check</span>
                    <Chip tone={verdictTone(check.verdict)}>{check.verdict}</Chip>
                    {check.json_valid === false && <Chip tone="bad">JSON lỗi</Chip>}
                    <span className="ml-auto text-xs tabular-nums text-faint">
                      {formatSeconds(llm("check", i)?.seconds)}
                    </span>
                  </div>
                  {check.aspects?.length > 0 && (
                    <ul className="mt-2 space-y-1.5">
                      {check.aspects.map((a, k) => (
                        <li key={k} className="flex flex-wrap items-center gap-1.5">
                          <span>{a.need || "(không ghi)"}</span>
                          <span className="text-faint">→</span>
                          {a.evidence?.length ? (
                            a.evidence.map((e) => <NumBadge key={e} n={e} />)
                          ) : (
                            <span className="text-danger">chưa có bằng chứng</span>
                          )}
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
            </Step>
          );
        })}

        {answered && (
          <Step n={++step} title="Viết câu trả lời" tag="ANSWER" seconds={trace.timing?.answer}>
            {trace.answer_rules && (
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(trace.answer_rules).map(([k, v]) => (
                  <Chip key={k} tone={v === true ? "ok" : v === false ? "bad" : "neutral"}>
                    {v === true ? "✓" : v === false ? "✗" : "·"} {ANSWER_RULES[k] || k}
                  </Chip>
                ))}
              </div>
            )}
            {(trace.post_check?.length || 0) > 0 && (
              <p className="mt-2 text-muted">
                Sửa theo luật sau khi viết: <Mono>{trace.post_check!.join(", ")}</Mono>
              </p>
            )}
            <p className="mt-2 text-muted">
              Dùng {trace.used?.length || 0} đoạn làm nguồn tham khảo.
            </p>
            {trace.kb_ingest && (trace.kb_ingest.inserted || 0) > 0 && (
              <p className="mt-1 text-xs text-accent">
                Đã đưa {trace.kb_ingest.inserted} đoạn Tool 2 vào hàng chờ duyệt tri thức (quarantined).
              </p>
            )}
            <LlmStats call={llm("answer")} />
          </Step>
        )}
      </ol>

      {(trace.errors?.length || 0) > 0 && (
        <div className="rounded-xl bg-danger/10 p-3">
          <p className="mb-1 font-semibold text-danger">Lỗi trong lúc chạy</p>
          <ul className="space-y-1">
            {trace.errors!.map((e, i) => (
              <li key={i}>
                <Mono>{e}</Mono>
              </li>
            ))}
          </ul>
        </div>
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

// ---------------------------------------------------------------- tóm tắt

function Summary({ trace }: { trace: Trace }) {
  const outcome = trace.outcome || "";
  const qa = trace.qa_store?.decision as string | undefined;
  const items: [string, ReactNode][] = [
    ["Kết quả", <Chip tone={outcomeTone(outcome)}>{outcome || "—"}</Chip>],
    ["Tổng thời gian", <span className="text-[15px] font-semibold tabular-nums">{formatSeconds(trace.timing?.total)}</span>],
    [
      "Nhóm bệnh",
      <span className="font-medium">{trace.route?.groups?.join(", ") || "—"}</span>,
    ],
    [
      "CSDL hỏi đáp",
      qa ? (
        <Chip tone={(QA_DECISION[qa] || ["neutral"])[0]}>{qa}</Chip>
      ) : (
        <span className="text-muted">{trace.qa_store_enabled ? "không tra" : "không bật"}</span>
      ),
    ],
  ];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {items.map(([k, v]) => (
        <div key={k} className="rounded-xl bg-mist/70 px-3 py-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-faint">{k}</p>
          <div className="mt-1">{v}</div>
        </div>
      ))}
    </div>
  );
}

function TimingBar({ timing }: { timing: Record<string, number> }) {
  const total = timing.total || STAGES.reduce((s, x) => s + (timing[x.key] || 0), 0);
  if (!total) return null;
  const parts = STAGES.filter((s) => (timing[s.key] || 0) > 0);
  const known = parts.reduce((s, x) => s + timing[x.key], 0);
  const other = Math.max(0, total - known);
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-sunken" role="img" aria-label="Phân bổ thời gian">
        {parts.map((s) => (
          <span key={s.key} style={{ width: `${(timing[s.key] / total) * 100}%`, background: s.color }} title={s.label} />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        {parts.map((s) => (
          <li key={s.key} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ background: s.color }} />
            {s.label}
            <span className="tabular-nums text-ink">{formatSeconds(timing[s.key])}</span>
            <span className="tabular-nums text-faint">{Math.round((timing[s.key] / total) * 100)}%</span>
          </li>
        ))}
        {other / total > 0.02 && (
          <li className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-sunken ring-1 ring-line" />
            khác <span className="tabular-nums text-ink">{formatSeconds(other)}</span>
          </li>
        )}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- các bước

function Step(props: { n: number; title: string; tag: string; seconds?: number; children: ReactNode }) {
  return (
    <li className="relative">
      <span className="absolute -left-[37px] top-0 grid h-6 w-6 place-items-center rounded-full bg-surface text-xs font-semibold text-accent shadow-raise-1 ring-1 ring-line">
        {props.n}
      </span>
      <div className="mb-2 flex flex-wrap items-baseline gap-x-2">
        <h4 className="font-semibold">{props.title}</h4>
        <span className="text-[11px] font-semibold tracking-wide text-faint">{props.tag}</span>
        {props.seconds !== undefined && props.seconds > 0 && (
          <span className="ml-auto text-xs tabular-nums text-faint">{formatSeconds(props.seconds)}</span>
        )}
      </div>
      {props.children}
    </li>
  );
}

function QaStore({ trace }: { trace: Trace }) {
  const qa = trace.qa_store as (Trace["qa_store"] & { intent?: string; guard?: string[]; entry_id?: number }) | undefined;
  const save = trace.qa_store_save as { saved?: boolean; entry_id?: number; reason?: string } | undefined;
  if (!qa) {
    return (
      <p className="text-muted">
        {trace.qa_store_enabled
          ? "Không tra: chỉ câu hỏi an toàn (safety = none) mới được tra, sau bước phân loại."
          : "Không bật: web app chưa kết nối được CSDL hỏi đáp hoặc database chưa có lược đồ mới (init.sql mục 3–5)."}
      </p>
    );
  }
  const decision = String(qa.decision);
  const [tone, text] = QA_DECISION[decision] || ["neutral", ""];
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip tone={tone}>{decision}</Chip>
        {typeof qa.similarity === "number" && <Chip>độ giống {qa.similarity.toFixed(3)}</Chip>}
        {qa.intent && <Chip>ý định: {qa.intent}</Chip>}
        {qa.guard?.map((g) => (
          <Chip key={g} tone="warn">
            {g}
          </Chip>
        ))}
      </div>
      {text && <p className="mt-1.5 text-muted">{text}.</p>}
      {save && (
        <p className="mt-1.5 text-muted">
          Sau khi trả lời:{" "}
          {save.saved ? (
            <span className="font-medium text-ok">đã lưu vào CSDL (mục #{save.entry_id})</span>
          ) : (
            <>không lưu ({save.reason || "không đạt điều kiện"})</>
          )}
        </p>
      )}
    </>
  );
}

function Queries({ vi, en }: { vi?: string; en?: string }) {
  if (!vi && !en) return null;
  return (
    <dl className="mt-2 grid grid-cols-[2.5rem_1fr] gap-x-2 gap-y-1">
      {vi && (
        <>
          <dt className="text-xs font-semibold text-faint">VI</dt>
          <dd>{vi}</dd>
        </>
      )}
      {en && (
        <>
          <dt className="text-xs font-semibold text-faint">EN</dt>
          <dd className="text-muted">{en}</dd>
        </>
      )}
    </dl>
  );
}

function LlmStats({ call }: { call?: { seconds?: number; [k: string]: unknown } }) {
  if (!call) return null;
  const n = (k: string) => (typeof call[k] === "number" ? (call[k] as number) : undefined);
  const parts = [
    n("prompt_tokens") !== undefined && `đọc ${n("prompt_tokens")} token`,
    n("new_tokens") !== undefined && `viết ${n("new_tokens")} token`,
    n("ttft_s") !== undefined && `chờ token đầu ${formatSeconds(n("ttft_s"))}`,
    n("tok_per_s") !== undefined && `${n("tok_per_s")} token/s`,
    call.hit_max_tokens === true && "chạm giới hạn độ dài",
  ].filter(Boolean);
  if (!parts.length) return null;
  return <p className="mt-2 text-xs text-faint">LLM: {parts.join(" · ")}</p>;
}

function PassageRow(props: { n: number; id: string; p?: Passage; used: boolean; evidence: boolean }) {
  const { n, id, p, used, evidence } = props;
  const [open, setOpen] = useState(false);
  return (
    <li className={`rounded-xl ${used ? "bg-accent-soft ring-1 ring-accent/30" : "bg-surface/70 ring-1 ring-line"}`}>
      <button className="flex w-full items-start gap-2 p-2.5 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <NumBadge n={p?.n ?? n} strong={evidence} />
        <span className="min-w-0 flex-1">
          <span className="block leading-snug">{p?.title || id}</span>
          <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
            <span className="truncate font-mono text-[11px] text-faint">{id}</span>
            <span>{[p?.src, p?.lang].filter(Boolean).join(" · ")}</span>
            {used && <span className="font-medium text-accent">dùng để trả lời</span>}
          </span>
        </span>
        <ChevronIcon size={16} className={`mt-0.5 shrink-0 text-faint transition-transform ${open ? "rotate-90" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-line/70 px-3 pb-3 pt-2">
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

// ---------------------------------------------------------------- phần nhỏ

function Chip({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ${TONE[tone]}`}>{children}</span>;
}

/** Số thứ tự đoạn; đậm khi CHECK chọn làm bằng chứng. */
function NumBadge({ n, strong }: { n: number; strong?: boolean }) {
  return (
    <span
      className={`grid h-5 min-w-5 shrink-0 place-items-center rounded-md px-1 text-[11px] font-semibold tabular-nums ${
        strong ? "bg-accent text-on-accent" : "bg-sunken text-muted"
      }`}
      title={strong ? "CHECK chọn làm bằng chứng" : undefined}
    >
      {n}
    </span>
  );
}

function verdictTone(v: string | null | undefined): Tone {
  return v === "sufficient" ? "ok" : v === "partial" ? "warn" : v ? "bad" : "neutral";
}

function outcomeTone(o: string): Tone {
  if (o.startsWith("qa_store:")) return "info";
  if (o.startsWith("safety:")) return "warn";
  if (o === "error") return "bad";
  return verdictTone(o);
}

export function Mono({ children }: { children: ReactNode }) {
  return <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[12px]">{children}</code>;
}

export function Verdict({ v }: { v: string | null | undefined }) {
  return <Chip tone={verdictTone(v)}>{v || "—"}</Chip>;
}
