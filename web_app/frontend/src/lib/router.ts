// Bộ định tuyến tối giản theo History API: chỉ có vài đường dẫn (/, /c/:id, /login, /admin, /admin/users, /admin/c/:id).
import { useEffect, useState } from "react";

export function navigate(path: string, replace = false) {
  if (path === window.location.pathname) return;
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function usePath(): string {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  return path;
}

/** Lấy tham số cuối của đường dẫn dạng `<prefix><id>`. */
export function match(path: string, prefix: string): string | null {
  return path.startsWith(prefix) && path.length > prefix.length ? decodeURIComponent(path.slice(prefix.length)) : null;
}
