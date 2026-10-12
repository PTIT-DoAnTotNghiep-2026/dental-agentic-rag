"""HTTP: session có retry, đọc robots.txt, tải trang có delay."""
import time
from urllib import robotparser

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .settings import USER_AGENT


def make_session(retries: int = 4, accept_language: str | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT})
    if accept_language:
        s.headers["Accept-Language"] = accept_language
    retry = Retry(total=retries, backoff_factor=2,
                  status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def load_robots(session: requests.Session, base: str) -> robotparser.RobotFileParser | None:
    """robots.txt của site; None nếu không đọc được (crawler web nên dừng để an toàn)."""
    rp = robotparser.RobotFileParser()
    try:
        r = session.get(base + "/robots.txt", timeout=30)
    except requests.RequestException as e:
        print(f"[robots] lỗi khi tải {base}/robots.txt: {e}")
        return None
    if not r.ok:
        print(f"[robots] {base}/robots.txt trả về {r.status_code}")
        return None
    rp.parse(r.text.splitlines())
    return rp


def polite_get(session: requests.Session, url: str, delay: float,
               robots: robotparser.RobotFileParser | None = None, timeout: int = 60) -> str | None:
    """Tải một trang HTML sau `delay` giây; None nếu robots.txt chặn hoặc status khác 200."""
    if robots is not None and not robots.can_fetch(USER_AGENT, url):
        print(f"[skip] robots.txt không cho phép: {url}")
        return None
    time.sleep(delay)
    r = session.get(url, timeout=timeout)
    if r.status_code != 200:
        print(f"[warn] {r.status_code}: {url}")
        return None
    r.encoding = "utf-8"
    return r.text
