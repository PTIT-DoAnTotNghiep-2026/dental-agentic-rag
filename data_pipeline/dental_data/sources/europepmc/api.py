"""REST API Europe PMC (https://europepmc.org/RestfulWebService): tìm kiếm phân trang bằng cursorMark, tải toàn văn JATS.
Không cần API key; nghỉ `delay` giây giữa các request, tự thử lại khi gặp 429 / 5xx (make_session)."""
import time

import requests

from ...http import make_session

API = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PAGE_SIZE = 100  # tối đa của resultType=core là 1000, nhưng trang lớn dễ timeout


class EuropePMC:
    def __init__(self, delay: float):
        self.s = make_session(retries=5)
        self.delay = delay

    def get(self, path: str, **params) -> requests.Response:
        time.sleep(self.delay)
        return self.s.get(f"{API}/{path}", params=params, timeout=90)

    def search(self, query: str, sort: str = ""):
        """Sinh các bản ghi 'core' (có abstract, MeSH, license) theo thứ tự `sort` ("" = mặc định của Europe PMC), phân
        trang bằng cursorMark đến khi hết kết quả; bên gọi tự dừng khi đủ. Bản ghi đầu tiên là {"_hitCount": n}."""
        cursor, first = "*", True
        extra = {"sort": sort} if sort else {}
        while True:
            r = self.get("search", query=query, format="json", resultType="core", pageSize=PAGE_SIZE,
                         cursorMark=cursor, **extra)
            r.raise_for_status()
            j = r.json()
            if first:
                yield {"_hitCount": j.get("hitCount", 0)}
                first = False
            results = j.get("resultList", {}).get("result", [])
            yield from results
            nxt = j.get("nextCursorMark")
            if not results or not nxt or nxt == cursor:
                return
            cursor = nxt

    def fulltext(self, pmcid: str) -> bytes | None:
        """XML JATS toàn văn; None nếu bài không có toàn văn trên Europe PMC (404)."""
        r = self.get(f"{pmcid}/fullTextXML")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.content
