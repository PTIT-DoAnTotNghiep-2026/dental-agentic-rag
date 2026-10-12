"""
Dòng lệnh chung: python -m dental_data <lệnh> ...

    list                            các nhóm bệnh, nguồn dùng cho từng nhóm và nhóm dùng từng nguồn
    crawl <nguồn|all> --topic <id|all>
                                    crawl một nguồn (hoặc mọi nguồn bật cho nhóm) -> data/<nhóm>/<nguồn>.jsonl
    pack <nguồn> / unpack <file.zip>
                                    đóng gói / giải nén dữ liệu của một nguồn ở mọi nhóm (chuyển giữa các máy)
    process --topic <id|all>        làm sạch, gắn nhãn, lọc, chia đoạn -> data/<nhóm>/processed/
    stats                           thống kê mô tả kho đã xử lý của mọi nhóm + vẽ hình
"""
import argparse
import sys

from . import pack
from .pipeline import process, stats
from .sources import PROBLEMS as SOURCE_PROBLEMS
from .sources import REGISTRY, label
from .sources.base import CrawlError, section_problems
from .storage import setup_console
from .topics import TopicConfigError, load_topics, select_topics

TOPIC_HELP = "id nhóm bệnh (vd. hoi-mieng; xem: python -m dental_data list) hoặc all = mọi nhóm"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m dental_data",
                                 description="Thu thập và xử lý dữ liệu nha khoa theo nhóm bệnh (config/topics/) "
                                             "và nguồn (dental_data/sources/, config/sources/).")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="các nhóm bệnh, nguồn dùng cho từng nhóm và nhóm dùng từng nguồn")

    crawl = sub.add_parser("crawl", help="crawl một nguồn hoặc tất cả, cho một nhóm hoặc mọi nhóm")
    csub = crawl.add_subparsers(dest="source", required=True)
    for name, module in REGISTRY.items():
        p = csub.add_parser(name, help=module.HELP)
        p.add_argument("--topic", required=True, help=TOPIC_HELP)
        module.add_arguments(p)
    p = csub.add_parser("all", help="crawl mọi nguồn bật cho nhóm (" + ", ".join(REGISTRY) + ")")
    p.add_argument("--topic", required=True, help=TOPIC_HELP)
    p.add_argument("--fulltext", action="store_true", help="Europe PMC: tải toàn văn bài Open Access")
    p.add_argument("--max", type=int, default=300, help="Europe PMC: số bài mới tối đa mỗi truy vấn (0 = lấy hết)")

    pack.add_arguments(sub)
    p = sub.add_parser("process", help="làm sạch, gắn nhãn nhóm, lọc, chia đoạn -> data/<nhóm>/processed/")
    p.add_argument("--topic", required=True, help=TOPIC_HELP)
    process.add_arguments(p)
    p = sub.add_parser("stats", help="thống kê mô tả kho đã xử lý của mọi nhóm + vẽ hình")
    stats.add_arguments(p)
    return ap


def default_args(module) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    module.add_arguments(p)
    return p.parse_args([])


def chosen_topics(topics, value: str):
    return topics if value == "all" else select_topics(topics, value)


def crawl_source(args, topics) -> int:
    """Một nguồn cho các nhóm đã chọn. Một nhóm không dùng nguồn: lỗi; nhiều nhóm: bỏ qua nhóm đó."""
    module = REGISTRY[args.source]
    if getattr(args, "query", None) and len(topics) != 1:
        raise CrawlError("--query chỉ dùng với --topic <một nhóm>")
    enabled = [t for t in topics if module.NAME in t.sources]
    if len(topics) == 1 and not enabled:
        t = topics[0]
        raise CrawlError(f"nhóm {t.id} chưa dùng nguồn {module.NAME} "
                         f"(thêm mục [{t.id}] vào config/sources/{module.NAME}.toml)")
    if not enabled:
        raise CrawlError(f"không nhóm nào dùng nguồn {module.NAME} "
                         f"(thêm mục [<nhóm>] vào config/sources/{module.NAME}.toml)")
    problems = [p for t in enabled for p in section_problems(t, module)]
    if problems:
        raise CrawlError("\n".join(problems))
    for t in topics:
        if t not in enabled:
            print(f"[skip] {t.id}: config/sources/{module.NAME}.toml chưa có mục [{t.id}]")
            continue
        print(f"\n===== {t.id} / {module.NAME} =====")
        module.run(args, t)
    return 0


def unknown_sections(topic) -> list[str]:
    """File config/sources/<nguồn>.toml mà không có crawler tương ứng (thường do gõ sai tên file)."""
    return [n for n in topic.sources if n not in REGISTRY]


def crawl_all(args, topics) -> int:
    """Mọi nguồn bật cho từng nhóm, tham số mặc định; lỗi ở một nguồn không dừng các nguồn sau."""
    failed = []
    for t in topics:
        if unknown_sections(t):
            print(f"[warn] {t.id}: không có crawler cho config/sources/{', '.join(unknown_sections(t))}.toml "
                  f"(gõ sai tên file?)")
        for name, module in REGISTRY.items():
            if name not in t.sources:
                continue
            print(f"\n===== {t.id} / {name} =====")
            problems = section_problems(t, module)
            if problems:
                print("[error] " + "\n[error] ".join(problems))
                failed.append(f"{t.id}/{name}")
                continue
            sub_args = default_args(module)
            if name == "europepmc":
                sub_args.fulltext, sub_args.max = args.fulltext, args.max
            try:
                module.run(sub_args, t)
            except Exception as e:
                print(f"[error] {t.id}/{name} dừng: {e}")
                failed.append(f"{t.id}/{name}")
    if failed:
        print(f"\n[done] lỗi ở: {', '.join(failed)}")
        return 1
    print("\n[done] đã crawl mọi nguồn")
    return 0


def list_topics(topics) -> int:
    for t in topics:
        enabled = [n for n in REGISTRY if n in t.sources]
        unknown = unknown_sections(t)
        line = f"{t.id:<17}{t.name:<32}{', '.join(enabled) or '(chưa bật nguồn nào)'}"
        if unknown:
            line += f"   [warn] không có crawler cho config/sources/{', '.join(unknown)}.toml (gõ sai tên file?)"
        print(line)
        for name in enabled:
            for problem in section_problems(t, REGISTRY[name]):
                print(f"{'':<17}[warn] {problem}")
    print()
    for name, module in REGISTRY.items():
        users = [t.id for t in topics if name in t.sources]
        hint = f"(chưa nhóm nào dùng; thêm mục [<nhóm>] vào config/sources/{name}.toml)"
        print(f"{name:<17}{'nguồn ' + label(module):<32}{', '.join(users) or hint}")
    return 0


def main(argv=None) -> int:
    setup_console()
    for problem in SOURCE_PROBLEMS:
        print(f"[warn] {problem}", file=sys.stderr)
    args = build_parser().parse_args(argv)
    try:
        topics = load_topics()
        if args.command == "list":
            return list_topics(topics)
        if args.command == "crawl":
            selected = chosen_topics(topics, args.topic)
            if args.source == "all":
                return crawl_all(args, selected)
            return crawl_source(args, selected)
        if args.command == "pack":
            if args.source not in REGISTRY:
                raise CrawlError(f"không có nguồn {args.source} (có: {', '.join(REGISTRY)})")
            out, n = pack.pack(args.source, args.with_raw)
            print(f"[pack] {n} file -> {out}")
        elif args.command == "unpack":
            names = pack.unpack(args.archive)
            print(f"[unpack] {len(names)} file dữ liệu -> data/ (chạy process --topic all để xử lý lại)")
        elif args.command == "process":
            process.run(args, chosen_topics(topics, args.topic), topics)
        elif args.command == "stats":
            stats.run(args, topics)
    except (TopicConfigError, CrawlError, pack.PackError) as e:
        print(f"[lỗi] {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[stop] Ctrl+C")
        return 130
    return 0
