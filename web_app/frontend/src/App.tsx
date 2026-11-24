import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "./lib/api";
import { match, navigate, usePath } from "./lib/router";
import type { User } from "./types";
import { LoginPage } from "./pages/LoginPage";
import { ChatPage } from "./pages/ChatPage";
import { AdminPage } from "./pages/AdminPage";
import { BrandMark } from "./components/icons";
import { ChatProvider } from "./features/chat/context";
import { AppShell } from "./features/shell/AppShell";

export default function App() {
  const path = usePath();
  const [user, setUser] = useState<User | null | undefined>(undefined); // undefined: đang kiểm tra phiên

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setUser(null);
        else setUser(null);
      });
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setUser(null);
      navigate("/login", true);
    }
  }, []);

  // điều hướng theo trạng thái đăng nhập và quyền
  useEffect(() => {
    if (user === undefined) return;
    if (user === null && path !== "/login") navigate("/login", true);
    else if (user && path === "/login") navigate("/", true);
    else if (user && user.role !== "admin" && path.startsWith("/admin")) navigate("/", true);
  }, [user, path]);

  if (user === undefined) {
    return (
      <div className="grid h-full place-items-center text-faint">
        <BrandMark size={36} />
      </div>
    );
  }
  if (user === null) return <LoginPage onAuthenticated={setUser} />;
  const adminRoute = path.startsWith("/admin") && user.role === "admin";
  // ChatProvider bọc cả trang quản trị: menu bên trái (lịch sử, tài khoản) dùng chung một trạng thái
  return (
    <ChatProvider user={user} conversationId={adminRoute ? null : match(path, "/c/")} onLogout={logout}>
      <AppShell path={path}>{adminRoute ? <AdminPage path={path} /> : <ChatPage />}</AppShell>
    </ChatProvider>
  );
}
