import { FormEvent, useState } from "react";
import { api } from "../lib/api";
import { navigate } from "../lib/router";
import type { User } from "../types";
import { BrandMark, EyeIcon, EyeOffIcon } from "../components/icons";

type Mode = "login" | "register";

const COPY: Record<Mode, { title: string; submit: string; busy: string }> = {
  login: { title: "Đăng nhập tài khoản", submit: "Đăng nhập", busy: "Đang đăng nhập…" },
  register: { title: "Tạo tài khoản mới", submit: "Tạo tài khoản", busy: "Đang tạo tài khoản…" },
};

export function LoginPage({ onAuthenticated }: { onAuthenticated: (u: User) => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const copy = COPY[mode];

  function switchMode(m: Mode) {
    setMode(m);
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const user = mode === "login" ? await api.login(username, password) : await api.register(username, password);
      onAuthenticated(user);
      navigate("/", true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không kết nối được máy chủ. Thử lại sau ít phút.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative min-h-full overflow-hidden">
      <Backdrop />

      <header className="relative z-10 flex items-center gap-2.5 px-6 pt-6 md:px-10 md:pt-8">
        <BrandMark size={34} />
        <span className="text-[19px] font-light tracking-tight">
          Nha khoa <span className="text-gradient font-semibold">AI</span>
        </span>
      </header>

      <div className="relative z-10 mx-auto flex min-h-[calc(100vh-5rem)] max-w-6xl items-center justify-center gap-16 px-5 py-10 lg:justify-between lg:px-10">
        <Showcase />

        <main className="glass w-full max-w-[410px] rounded-3xl p-7 sm:p-8">
          <h1 className="text-[19px] font-semibold tracking-tight">{copy.title}</h1>

          <div className="mt-5 flex gap-6 text-sm" role="tablist" aria-label="Chọn thao tác">
            {(
              [
                ["login", "Đăng nhập"],
                ["register", "Tạo tài khoản"],
              ] as const
            ).map(([m, label]) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={mode === m}
                onClick={() => switchMode(m)}
                className={`relative pb-2 transition-colors ${mode === m ? "font-semibold text-ink" : "text-muted hover:text-ink"}`}
              >
                {label}
                <span
                  className={`absolute bottom-0 left-1/2 h-[3px] -translate-x-1/2 rounded-full transition-all ${
                    mode === m ? "w-7" : "w-0"
                  }`}
                  style={{ background: "linear-gradient(90deg, rgb(var(--accent)), rgb(var(--iris)))" }}
                />
              </button>
            ))}
          </div>

          <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
            <Field
              id="username"
              label="Tên đăng nhập hoặc email"
              hint={mode === "register" ? "3–64 ký tự: chữ thường không dấu, số hoặc . _ - + @ (có thể dùng email)." : undefined}
              value={username}
              onChange={setUsername}
              autoComplete="username"
            />
            <Field
              id="password"
              label="Mật khẩu"
              type="password"
              hint={mode === "register" ? "Ít nhất 8 ký tự." : undefined}
              value={password}
              onChange={setPassword}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />

            {error && (
              <p role="alert" className="rounded-xl bg-danger/10 px-3.5 py-2.5 text-sm font-medium text-danger">
                {error}
              </p>
            )}

            <button type="submit" className="btn-primary mt-2 w-full py-3 text-[15px]" disabled={busy || !username || !password}>
              {busy ? copy.busy : copy.submit}
            </button>
          </form>

          <p className="mt-5 text-center text-sm text-muted">
            {mode === "login" ? (
              <>
                Chưa có tài khoản?{" "}
                <button type="button" className="font-medium text-accent hover:underline" onClick={() => switchMode("register")}>
                  Đăng ký
                </button>
              </>
            ) : (
              <>
                Đã có tài khoản?{" "}
                <button type="button" className="font-medium text-accent hover:underline" onClick={() => switchMode("login")}>
                  Đăng nhập
                </button>
              </>
            )}
          </p>
          <p className="mt-6 text-center text-xs leading-relaxed text-faint">
            Thông tin chỉ để tham khảo, không thay thế việc khám trực tiếp với nha sĩ.
          </p>
        </main>
      </div>
    </div>
  );
}

function Field(props: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  type?: "text" | "password";
  hint?: string;
  autoComplete?: string;
}) {
  const { id, label, value, onChange, type = "text", hint, autoComplete } = props;
  const [shown, setShown] = useState(false);
  const isPassword = type === "password";
  return (
    <div>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={isPassword && !shown ? "password" : "text"}
          placeholder={label}
          className={`w-full rounded-xl border border-transparent bg-sunken/70 px-4 py-3 text-[15px] text-ink transition-[box-shadow,border-color,background-color] placeholder:text-faint focus:border-accent/60 focus:bg-surface focus:shadow-ring focus:outline-none ${
            isPassword ? "pr-11" : ""
          }`}
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hint ? `${id}-hint` : undefined}
          required
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setShown((s) => !s)}
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-faint hover:text-ink"
            aria-label={shown ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
            title={shown ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
          >
            {shown ? <EyeIcon size={18} /> : <EyeOffIcon size={18} />}
          </button>
        )}
      </div>
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 px-1 text-xs text-faint">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Đoạn hội thoại minh họa, mờ dần lên trên như đang cuộn. */
const BUBBLES: { text: string; me?: boolean }[] = [
  { text: "Chào bạn, mình có thể giúp gì?" },
  { text: "Răng mình hay ê buốt khi uống nước lạnh.", me: true },
  { text: "Mình sẽ đối chiếu hướng dẫn của Bộ Y tế nhé." },
  { text: "Ê buốt thường do mòn men hoặc tụt lợi để lộ ngà răng…" },
];

/** Nửa trái (màn hình rộng): tên thương hiệu cỡ lớn và bong bóng hội thoại nổi. */
function Showcase() {
  return (
    <section className="relative hidden flex-1 lg:block" aria-hidden="true">
      <ul className="absolute -top-32 left-[40%] w-[22rem] space-y-2">
        {BUBBLES.map((b, i) => (
          <li
            key={b.text}
            className={`w-fit max-w-full rounded-xl px-3 py-1.5 text-[12.5px] shadow-raise-1 ${
              b.me ? "ml-auto text-white" : "bg-surface/90 text-ink"
            }`}
            style={{
              opacity: 0.35 + (i / (BUBBLES.length - 1)) * 0.65,
              filter: i === 0 ? "blur(0.6px)" : undefined,
              background: b.me ? "linear-gradient(110deg, rgb(var(--accent)), rgb(var(--iris)))" : undefined,
            }}
          >
            {b.text}
          </li>
        ))}
      </ul>
      <p className="mt-24 text-xs font-medium uppercase tracking-[0.5em] text-faint">Trợ lý</p>
      <p className="text-gradient -ml-1 text-[88px] font-semibold leading-none tracking-tight">Nha khoa</p>
      <p className="mt-3 max-w-sm text-[15px] leading-relaxed text-muted">
        Hỏi về sâu răng, viêm lợi, viêm quanh răng, ê buốt và hôi miệng. Câu trả lời được đối chiếu với tài liệu y khoa
        trước khi gửi tới bạn.
      </p>
    </section>
  );
}

/** Nền: xanh rất nhạt với các dải sóng chuyển sắc trời -> tím chạy ngang màn hình. */
function Backdrop() {
  return (
    <div className="pointer-events-none absolute inset-0" aria-hidden="true">
      <div
        className="absolute inset-0"
        style={{
          background:
            "radial-gradient(70rem 40rem at 15% 10%, rgb(var(--accent) / 0.10), transparent 60%), radial-gradient(60rem 40rem at 90% 90%, rgb(var(--iris) / 0.16), transparent 60%)",
        }}
      />
      <svg className="absolute inset-x-0 bottom-0 h-[78%] w-full" viewBox="0 0 1440 700" preserveAspectRatio="none">
        <defs>
          <linearGradient id="wave-a" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="rgb(var(--accent))" stopOpacity="0.05" />
            <stop offset="0.55" stopColor="rgb(var(--iris))" stopOpacity="0.28" />
            <stop offset="1" stopColor="rgb(var(--accent))" stopOpacity="0.12" />
          </linearGradient>
          <linearGradient id="wave-b" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="rgb(var(--surface))" stopOpacity="0.7" />
            <stop offset="0.6" stopColor="rgb(var(--surface))" stopOpacity="0.2" />
            <stop offset="1" stopColor="rgb(var(--surface))" stopOpacity="0.5" />
          </linearGradient>
          <linearGradient id="wave-c" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="rgb(var(--accent))" stopOpacity="0.16" />
            <stop offset="1" stopColor="rgb(var(--iris))" stopOpacity="0.22" />
          </linearGradient>
          <filter id="wave-blur" x="-10%" y="-10%" width="120%" height="120%">
            <feGaussianBlur stdDeviation="6" />
          </filter>
        </defs>
        <path d="M0 330C240 250 420 420 720 360S1180 160 1440 230V700H0Z" fill="url(#wave-a)" filter="url(#wave-blur)" />
        <path d="M0 400C260 330 470 470 760 420S1200 270 1440 330V700H0Z" fill="url(#wave-b)" />
        <path d="M0 470C300 420 520 540 820 500S1220 380 1440 430V700H0Z" fill="url(#wave-c)" />
        <path d="M0 560C320 520 560 610 860 580S1260 500 1440 540V700H0Z" fill="url(#wave-b)" />
        <path
          d="M0 400C260 330 470 470 760 420S1200 270 1440 330"
          fill="none"
          stroke="rgb(var(--surface))"
          strokeOpacity="0.9"
          strokeWidth="1.5"
        />
      </svg>
    </div>
  );
}
