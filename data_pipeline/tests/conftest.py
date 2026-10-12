"""
Hai loại test:
- Test bộ máy (gắn nhãn, lọc, chia đoạn, CLI...) dùng bản chụp cấu hình cố định trong tests/fixtures/ (topics/,
  sources/), nên thay đổi cấu hình thật không ảnh hưởng tới test của phần dùng chung. Không sửa bản chụp khi đổi cấu hình
  thật.
- Test cấu hình thật (tests/test_topics.py, phần "cấu hình thật") kiểm tra config/sources/*.toml (khóa, kiểu giá trị) và
  config/topics/*.toml (tham số [process], câu mẫu [examples] của từng nhóm).
"""
from pathlib import Path

import pytest

from dental_data.topics import load_topics

FIXTURE_TOPICS = Path(__file__).parent / "fixtures" / "topics"


@pytest.fixture(scope="session")
def topics():
    return load_topics(FIXTURE_TOPICS)


@pytest.fixture(scope="session")
def by_id(topics):
    return {t.id: t for t in topics}
