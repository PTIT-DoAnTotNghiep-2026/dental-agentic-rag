/** @type {import('tailwindcss').Config} */
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

const names = [
  "paper", "surface", "mist", "sunken", "ink", "muted", "faint", "line",
  "accent", "accent-strong", "accent-soft", "on-accent",
  "iris", "sun", "sun-soft", "navy", "on-navy", "danger", "ok",
];

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Be Vietnam Pro"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      colors: Object.fromEntries(names.map((n) => [n, token(n)])),
      // bóng nhuộm navy (không dùng xám đen chung); mỗi mức có viền sáng 1 px phía trên tạo cảm giác mặt phẳng nổi
      boxShadow: {
        "raise-1": "inset 0 1px 0 rgb(var(--hl) / var(--hl-a)), 0 1px 2px rgb(var(--shade) / calc(var(--shade-a) * 1.2)), 0 2px 6px -2px rgb(var(--shade) / var(--shade-a))",
        "raise-2": "inset 0 1px 0 rgb(var(--hl) / var(--hl-a)), 0 2px 4px -1px rgb(var(--shade) / var(--shade-a)), 0 10px 24px -8px rgb(var(--shade) / calc(var(--shade-a) * 1.6))",
        inset: "inset 0 1px 2px rgb(var(--shade) / calc(var(--shade-a) * 0.8))",
        ring: "0 0 0 4px rgb(var(--accent) / 0.15)",
        glow: "inset 0 1px 0 rgb(255 255 255 / 0.22), 0 1px 2px rgb(var(--accent-strong) / 0.3), 0 4px 12px -4px rgb(var(--accent) / 0.55)",
        "glow-lg": "inset 0 1px 0 rgb(255 255 255 / 0.25), 0 2px 4px rgb(var(--accent-strong) / 0.3), 0 10px 22px -6px rgb(var(--accent) / 0.6)",
      },
      // màn hình thấp (laptop phóng to chữ, cửa sổ lùn): thu gọn khoảng trống và thẻ phụ
      screens: {
        short: { raw: "(max-height: 760px)" },
      },
      maxWidth: {
        prose: "68ch",
      },
    },
  },
  plugins: [],
};
