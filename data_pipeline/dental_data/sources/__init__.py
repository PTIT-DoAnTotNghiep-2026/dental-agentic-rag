"""
Các nguồn dữ liệu, tự tìm: mọi module trong thư mục này là một nguồn, trừ base.py và file có tên bắt đầu bằng "_" (vd.
_template.py là file mẫu). Thêm nguồn mới = thêm một file, không phải đăng ký ở đâu khác. Mỗi nguồn tự khai báo mọi
thông tin về mình, để các phần dùng chung (xử lý, thống kê, test) không phải ghi tên nguồn:

    NAME                      tên nguồn = tên file (dấu _ thành -) = tên file cấu hình config/sources/<NAME>.toml
                              = tên file kết quả data/<nhóm>/<NAME>.jsonl
    HELP                      mô tả một dòng cho CLI
    CONFIG_KEY                khóa danh sách chính trong mỗi mục [<nhóm>] của config/sources/<NAME>.toml
                              (vd. "articles", "pages", "queries")
    GROUP                     loại nguồn, xem GROUPS (dùng khi thống kê / vẽ hình)
    add_arguments(parser)     tham số dòng lệnh riêng của nguồn
    run(args, topic) -> Path  crawl cho một nhóm, ghi kết quả, trả về đường dẫn

Tùy chọn:
    LABEL                     tên hiển thị trên hình và báo cáo (mặc định NAME)
    OPTIONS                   {khóa: giá trị mặc định}: tùy chọn đặt được trong config/sources/<NAME>.toml, ở cấp
                              gốc (mọi nhóm) hoặc trong mục [<nhóm>] (riêng nhóm đó); đọc bằng base.config_option.
                              Khóa khác CONFIG_KEY và OPTIONS bị báo lỗi.
    clean_text(text) -> str   làm sạch riêng của nguồn ở bước process (bỏ trích dẫn, dòng rác...), chạy sau phần
                              chuẩn hóa chung
"""
import importlib
import pkgutil

REQUIRED = ("NAME", "HELP", "CONFIG_KEY", "GROUP", "add_arguments", "run")
# Loại nguồn -> tên nhóm trên hình thống kê. "article": bài báo khoa học, tách tiếp thành toàn văn / chỉ abstract.
GROUPS = {"vi": "Tiếng Việt", "en-web": "Tiếng Anh phổ thông", "article": "Bài báo"}
# Nguồn có sẵn, theo thứ tự ưu tiên khi khử trùng lặp đoạn ở bước xử lý: nguồn tiếng Việt, chính thống đứng trước
BUILTIN_ORDER = ("qd3108", "msd", "nidcr", "medlineplus", "europepmc")


def discover(package: str, path: list[str], problems: list[str]) -> dict:
    """{NAME: module} của mọi module nguồn trong gói; nguồn có sẵn theo BUILTIN_ORDER, nguồn khác theo tên.

    Module hỏng (lỗi cú pháp / import, thiếu thuộc tính, NAME khác tên file, GROUP sai) bị bỏ qua và ghi vào `problems`,
    để một file nguồn viết sai không làm hỏng các lệnh khác.
    """
    found = {}
    for info in pkgutil.iter_modules(path):
        if info.name == "base" or info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception as e:
            problems.append(f"bỏ qua nguồn {info.name}.py: {type(e).__name__}: {e}")
            continue
        missing = [a for a in REQUIRED if not hasattr(module, a)]
        if missing:
            problems.append(f"bỏ qua nguồn {info.name}.py thiếu: {', '.join(missing)} (làm theo file mẫu sources/_template.py)")
            continue
        expected = info.name.replace("_", "-")
        if module.NAME != expected:
            problems.append(f"bỏ qua nguồn {info.name}.py: NAME = {module.NAME!r} phải là {expected!r} (tên file, dấu _ "
                            f"thành -)")
            continue
        if module.GROUP not in GROUPS:
            problems.append(f"bỏ qua nguồn {info.name}.py: GROUP = {module.GROUP!r} phải là một trong "
                            f"{', '.join(GROUPS)}")
            continue
        found[module.NAME] = module
    order = [n for n in BUILTIN_ORDER if n in found] + sorted(n for n in found if n not in BUILTIN_ORDER)
    return {n: found[n] for n in order}


def label(module) -> str:
    return getattr(module, "LABEL", module.NAME)


PROBLEMS: list[str] = []  # lỗi của các module nguồn bị bỏ qua, CLI in ra dạng [warn]
REGISTRY = discover(__name__, __path__, PROBLEMS)
