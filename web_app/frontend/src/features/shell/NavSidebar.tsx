import { ReactNode, useEffect, useRef, useState } from "react";
import { groupByDay } from "../../lib/format";
import { navigate } from "../../lib/router";
import type { ConversationSummary } from "../../types";
import {
  BookIcon,
  BrandMark,
  ChatIcon,
  CloseIcon,
  DatabaseIcon,
  ExitIcon,
  HistoryIcon,
  PanelIcon,
  PlusIcon,
  SearchIcon,
  SidebarIcon,
  TrashIcon,
  UsersIcon,
} from "../../components/icons";
import { useChat } from "../chat/context";

const COLLAPSE_KEY = "nav-collapsed";

function readCollapsed() {
  try {
    return localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

/** Thanh menu bên trái: mở rộng (icon + chữ, có lịch sử) hoặc thu gọn (chỉ icon). Trên điện thoại là ngăn kéo,
 *  luôn ở dạng mở rộng. Admin có thêm nhóm "Quản trị". */
export function NavSidebar({ path }: { path: string }) {
  const { user, conversations, drawerOpen, setDrawerOpen, logout } = useChat();
  const [collapsedPref, setCollapsedPref] = useState(readCollapsed);
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);
  const [focusSearch, setFocusSearch] = useState(false);
  const collapsed = collapsedPref && !drawerOpen;

  function setCollapsed(v: boolean) {
    setCollapsedPref(v);
    try {
      localStorage.setItem(COLLAPSE_KEY, v ? "1" : "0");
    } catch {
      /* không lưu được thì chỉ nhớ trong phiên */
    }
  }

  useEffect(() => {
    if (focusSearch && !collapsed) {
      searchRef.current?.focus();
      setFocusSearch(false);
    }
  }, [focusSearch, collapsed]);

  const go = (to: string) => {
    setDrawerOpen(false);
    navigate(to);
  };

  const q = query.trim().toLowerCase();
  const groups = groupByDay(q ? conversations.filter((c) => c.title.toLowerCase().includes(q)) : conversations);
  const isAdmin = user.role === "admin";

  return (
    <>
      {drawerOpen && (
        <div className="fixed inset-0 z-30 bg-navy/30 backdrop-blur-sm md:hidden" onClick={() => setDrawerOpen(false)} aria-hidden="true" />
      )}
      <aside
        className={`glass fixed inset-y-2 left-2 z-40 flex flex-col rounded-3xl transition-[transform,width] duration-200 md:static md:inset-auto md:translate-x-0 ${
          collapsed ? "w-[76px]" : "w-72"
        } ${drawerOpen ? "translate-x-0" : "-translate-x-[110%]"}`}
        aria-label="Menu chính"
      >
        {/* logo và nút thu gọn */}
        <div className={`flex shrink-0 items-center gap-2.5 pt-4 ${collapsed ? "flex-col px-0" : "px-4"}`}>
          <a
            href="/"
            onClick={(e) => {
              e.preventDefault();
              go("/");
            }}
            className="flex min-w-0 items-center gap-2.5"
            aria-label="Trang chủ"
          >
            <BrandMark size={34} />
            {!collapsed && (
              <span className="truncate text-[19px] font-light tracking-tight">
                Nha khoa <span className="text-gradient font-semibold">AI</span>
              </span>
            )}
          </a>
          <button
            className={`btn-quiet hidden px-2 py-2 md:inline-flex ${collapsed ? "" : "ml-auto"}`}
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Mở rộng menu" : "Thu gọn menu"}
            title={collapsed ? "Mở rộng menu" : "Thu gọn menu"}
          >
            <SidebarIcon size={19} collapsed={collapsed} />
          </button>
          <button className="btn-quiet ml-auto px-2 md:hidden" onClick={() => setDrawerOpen(false)} aria-label="Đóng menu">
            <CloseIcon />
          </button>
        </div>

        {/* tìm kiếm */}
        <div className={`mt-4 shrink-0 ${collapsed ? "px-3" : "px-3"}`}>
          {collapsed ? (
            <NavItem
              collapsed
              icon={<SearchIcon size={19} />}
              label="Tìm cuộc trò chuyện"
              onClick={() => {
                setCollapsed(false);
                setFocusSearch(true);
              }}
            />
          ) : (
            <label className="flex items-center gap-2 rounded-xl bg-surface/70 px-3 py-2 text-faint shadow-[inset_0_0_0_1px_rgb(var(--line))] focus-within:shadow-[inset_0_0_0_1px_rgb(var(--accent)),0_0_0_3px_rgb(var(--accent)/0.12)]">
              <SearchIcon size={17} />
              <span className="sr-only">Tìm cuộc trò chuyện</span>
              <input
                ref={searchRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Tìm cuộc trò chuyện"
                className="min-w-0 flex-1 bg-transparent text-sm text-ink placeholder:text-faint focus:outline-none"
              />
            </label>
          )}
        </div>

        {/* điều hướng chính */}
        <nav className="mt-3 shrink-0 space-y-0.5 px-3" aria-label="Trò chuyện">
          <NavItem
            collapsed={collapsed}
            icon={<PlusIcon size={19} />}
            label="Cuộc trò chuyện mới"
            href="/"
            active={path === "/"}
            onClick={() => go("/")}
          />
          {collapsed && (
            <NavItem
              collapsed
              icon={<HistoryIcon size={19} />}
              label="Lịch sử trò chuyện"
              active={path.startsWith("/c/")}
              onClick={() => setCollapsed(false)}
            />
          )}
        </nav>

        {/* lịch sử (chỉ khi mở rộng) */}
        <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
          {!collapsed && (
            <>
              <div className="mx-1 my-3 h-px bg-line" />
              {groups.length === 0 && (
                <p className="px-2 text-sm leading-relaxed text-faint">
                  {q ? "Không có cuộc trò chuyện phù hợp." : "Câu hỏi của bạn sẽ được lưu ở đây để xem lại."}
                </p>
              )}
              {groups.map((g) => (
                <section key={g.label} className="mt-3 first:mt-0">
                  <h2 className="caption px-3 pb-1">{g.label}</h2>
                  <ul className="space-y-0.5">
                    {g.items.map((c) => (
                      <HistoryItem key={c.id} item={c} active={path === `/c/${c.id}`} onOpen={() => go(`/c/${c.id}`)} />
                    ))}
                  </ul>
                </section>
              ))}
            </>
          )}
        </div>

        {/* quản trị */}
        {isAdmin && (
          <nav className="shrink-0 space-y-0.5 border-t border-line px-3 pb-1 pt-3" aria-label="Quản trị">
            {!collapsed && <p className="caption px-3 pb-1">Quản trị</p>}
            <NavItem
              collapsed={collapsed}
              icon={<PanelIcon size={19} />}
              label="Tất cả hội thoại"
              href="/admin"
              active={path === "/admin" || path.startsWith("/admin/c/")}
              onClick={() => go("/admin")}
            />
            <NavItem
              collapsed={collapsed}
              icon={<UsersIcon size={19} />}
              label="Người dùng"
              href="/admin/users"
              active={path === "/admin/users"}
              onClick={() => go("/admin/users")}
            />
            <NavItem
              collapsed={collapsed}
              icon={<BookIcon size={19} />}
              label="Duyệt tri thức"
              href="/admin/kb"
              active={path === "/admin/kb"}
              onClick={() => go("/admin/kb")}
            />
            <NavItem
              collapsed={collapsed}
              icon={<DatabaseIcon size={19} />}
              label="QA Cache"
              href="/admin/cache"
              active={path === "/admin/cache"}
              onClick={() => go("/admin/cache")}
            />
          </nav>
        )}

        {/* tài khoản */}
        <div className={`shrink-0 p-3 ${collapsed ? "space-y-1" : ""}`}>
          <div
            className={`flex items-center gap-2.5 rounded-2xl ${collapsed ? "flex-col" : "bg-surface/60 p-2 shadow-[inset_0_0_0_1px_rgb(var(--line))]"}`}
          >
            <span
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-semibold uppercase text-white"
              style={{ background: "linear-gradient(135deg, rgb(var(--accent)), rgb(var(--iris)))" }}
              title={collapsed ? user.username : undefined}
            >
              {user.username.slice(0, 1)}
            </span>
            {!collapsed && (
              <span className="min-w-0 flex-1 leading-tight">
                <span className="block truncate text-sm font-medium">{user.username}</span>
                <span className="block text-xs text-faint">{isAdmin ? "Quản trị viên" : "Người dùng"}</span>
              </span>
            )}
            <button className="btn-quiet px-2 py-2" onClick={logout} aria-label="Đăng xuất" title="Đăng xuất">
              <ExitIcon size={18} />
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}

function NavItem(props: {
  icon: ReactNode;
  label: string;
  collapsed: boolean;
  active?: boolean;
  href?: string;
  onClick: () => void;
}) {
  const { icon, label, collapsed, active, href, onClick } = props;
  const cls = `group relative flex items-center gap-3 rounded-xl text-sm transition-colors ${
    collapsed ? "h-11 w-full justify-center" : "px-3 py-2.5"
  } ${
    active
      ? "bg-surface font-medium text-ink shadow-raise-1"
      : "text-muted hover:bg-surface/60 hover:text-ink"
  }`;
  const content = (
    <>
      <span className={active ? "text-accent" : ""}>{icon}</span>
      {collapsed ? (
        <span
          role="tooltip"
          className="pointer-events-none absolute left-full top-1/2 z-50 ml-3 -translate-y-1/2 whitespace-nowrap rounded-lg bg-navy px-2.5 py-1.5 text-xs font-medium text-on-navy opacity-0 shadow-raise-2 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
        >
          {label}
        </span>
      ) : (
        <span className="truncate">{label}</span>
      )}
    </>
  );
  if (href) {
    return (
      <a
        href={href}
        onClick={(e) => {
          e.preventDefault();
          onClick();
        }}
        aria-current={active ? "page" : undefined}
        aria-label={collapsed ? label : undefined}
        className={cls}
      >
        {content}
      </a>
    );
  }
  return (
    <button type="button" onClick={onClick} aria-label={collapsed ? label : undefined} className={`${cls} w-full`}>
      {content}
    </button>
  );
}

function HistoryItem({ item, active, onOpen }: { item: ConversationSummary; active: boolean; onOpen: () => void }) {
  const { remove } = useChat();
  const [confirming, setConfirming] = useState(false);

  return (
    <li className="group relative">
      <a
        href={`/c/${item.id}`}
        onClick={(e) => {
          e.preventDefault();
          setConfirming(false);
          onOpen();
        }}
        aria-current={active ? "page" : undefined}
        title={item.title}
        className={`flex items-center gap-2.5 rounded-xl py-2 pl-3 pr-9 text-sm transition-colors ${
          active ? "bg-surface font-medium text-ink shadow-raise-1" : "text-muted hover:bg-surface/60 hover:text-ink"
        }`}
      >
        <ChatIcon size={16} className={`shrink-0 ${active ? "text-accent" : "text-faint"}`} />
        <span className="truncate">{item.title}</span>
      </a>
      {confirming ? (
        <button
          className="absolute right-1 top-1/2 -translate-y-1/2 rounded-lg bg-danger px-2 py-1 text-xs font-semibold text-white"
          onClick={() => {
            setConfirming(false);
            remove(item.id);
          }}
          onBlur={() => setConfirming(false)}
          autoFocus
        >
          Xóa
        </button>
      ) : (
        <button
          className="absolute right-1 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-faint opacity-0 transition-opacity hover:text-danger focus:opacity-100 group-hover:opacity-100"
          onClick={() => setConfirming(true)}
          aria-label={`Xóa cuộc trò chuyện ${item.title}`}
        >
          <TrashIcon size={16} />
        </button>
      )}
    </li>
  );
}
