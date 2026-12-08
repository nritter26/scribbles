import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")


@pytest.fixture
def db_conn():
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL is not configured")

    conn = psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
    )

    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()
