import { ReactNode, useEffect, useState } from "react";
import { api } from "../../lib/api";
import type { Health } from "../../types";
import { MenuIcon } from "../../components/icons";
import { useChat } from "../chat/context";
import { NavSidebar } from "./NavSidebar";

const HEALTH_POLL_MS = 30_000;

/** Khung chung sau khi đăng nhập: menu bên trái, nội dung trong khung kính bo góc bên phải. */
export function AppShell({ path, children }: { path: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex h-full max-w-[1920px] gap-3 md:p-3">
      <NavSidebar path={path} />
      <main className="glass flex min-w-0 flex-1 flex-col overflow-hidden md:rounded-3xl">{children}</main>
    </div>
  );
}

/** Tiêu đề của từng trang trong khung chính: nút mở menu (điện thoại), tiêu đề, dòng phụ, thao tác bên phải. */
export function PageHeader(props: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  const { setDrawerOpen } = useChat();
  return (
    <header className="flex shrink-0 items-center gap-3 px-4 pb-3 pt-4 md:px-7 md:pt-6 short:pb-2 short:pt-3">
      <button className="btn-quiet -ml-1 px-2 md:hidden" onClick={() => setDrawerOpen(true)} aria-label="Mở menu">
        <MenuIcon />
      </button>
      <div className="min-w-0 flex-1">
        <h1 className="truncate text-[22px] font-light tracking-tight md:text-[26px] short:md:text-[22px]">{props.title}</h1>
        {props.subtitle && <div className="mt-0.5 text-[13px] text-muted">{props.subtitle}</div>}
      </div>
      {props.actions && <div className="flex shrink-0 items-center gap-1">{props.actions}</div>}
    </header>
  );
}

/** Chấm trạng thái hệ thống, hỏi /api/health định kỳ. */
export function SystemStatus() {
  const [health, setHealth] = useState<Health | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .health()
        .then((h) => alive && setHealth(h))
        .catch(() => alive && setHealth(null));
    load();
    const t = window.setInterval(load, HEALTH_POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  const [tone, label] =
    health === undefined
      ? ["bg-faint", "Đang kiểm tra hệ thống…"]
      : health === null
        ? ["bg-danger", "Không kết nối được máy chủ"]
        : health.status !== "ready"
          ? ["bg-sun", "Hệ thống đang khởi động"]
          : health.mock_mode
            ? ["bg-sun", "Đang chạy chế độ mô phỏng"]
            : ["bg-ok", "Đã kết nối hệ thống tra cứu"];
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`h-1.5 w-1.5 rounded-full ${tone} shadow-[0_0_0_3px_rgb(var(--surface)/0.8)]`} aria-hidden="true" />
      {label}
    </span>
  );
}
