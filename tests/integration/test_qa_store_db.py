"""
Integration tests for PostgreSQL pgvector Q&A store against live DB (dental_postgres on port 5433).
Directly imports from data_pipeline/tests/test_qa_store_db.py
"""
import sys
from pathlib import Path

DATA_PIPELINE_TESTS = Path(__file__).resolve().parents[2] / "data_pipeline" / "tests"
if str(DATA_PIPELINE_TESTS) not in sys.path:
    sys.path.insert(0, str(DATA_PIPELINE_TESTS))

from test_qa_store_db import *
