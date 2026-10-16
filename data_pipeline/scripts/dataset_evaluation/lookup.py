import os, re, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, read_jsonl, processed_path
data_dir = sys.argv[1]
chunks = {}
for t in TOPICS:
    for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0]:
        chunks.setdefault(c["id"], c)
vi = {k: c for k, c in chunks.items() if c["lang"] == "vi"}
F = re.I
WAIT = re.compile(r"(?:chờ|đợi)[^.\n]{0,25}30\s*(?:-\s*60\s*)?phút[^.\n]{0,40}(?:đánh|chải) răng|(?:đánh|chải) răng[^.\n]{0,25}sau[^.\n]{0,20}(?:ăn|bữa ăn)[^.\n]{0,15}(?:khoảng |ít nhất )?30\s*(?:-\s*60\s*)?phút|không (?:nên )?(?:đánh|chải) răng ngay sau", F)
IMM = re.compile(r"(?<!không )(?<!không nên )(?<!hoặc )(?:đánh|chải) răng ngay sau (?:khi )?ăn", F)
w = sorted(k for k, c in vi.items() if WAIT.search(c["text"]))
print("WAIT chunks", len(w)); [print("  ", k) for k in w]
im = sorted(k for k, c in vi.items() if IMM.search(c["text"]))
print("IMMEDIATE-pattern chunks", len(im))
for k in im:
    s = [x.strip()[:160] for x in re.split(r"(?<=[.!?])\s+|\n", vi[k]["text"]) if IMM.search(x)]
    print("  ", k, "|", s)
q = [d for d in read_jsonl(os.path.join(data_dir, "sau-rang", "qd3108.jsonl"))[0]]
txt = " ".join(d.get("full_text", "") for d in q)
print("qd3108 mentions 2015:", len(re.findall(r"2015", txt)), "| title sample:", q[0]["title"], "| url:", q[0]["url"])
m = re.search(r".{0,80}3108.{0,120}", txt)
print("ctx:", m.group(0) if m else None)
