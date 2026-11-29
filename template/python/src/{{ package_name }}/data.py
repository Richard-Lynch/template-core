"""Analytics: SQL over Polars frames with DuckDB, results back as Polars via Arrow (D20).

Seeded by template-core: yours.
"""

import duckdb
import polars as pl


def query(sql: str, /, **frames: pl.DataFrame) -> pl.DataFrame:
    """Run ``sql`` in an in-memory DuckDB where each keyword frame is a table of that name.

    Args:
        sql: The query; refer to each frame by its keyword name.
        **frames: Polars frames to expose as tables.

    Returns:
        The result as a Polars frame.
    """
    with duckdb.connect() as connection:
        for name, frame in frames.items():
            connection.register(name, frame)
        return connection.sql(sql).pl()
