import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set")

pool = ConnectionPool(DATABASE_URL,
                      min_size=1,
                      max_size=5,
                      kwargs={"row_factory": dict_row},
                      open=False
)

def get_conn():
    """Fast API dependency: one pooled connection per request"""
    with pool.connection() as conn:
        yield conn
