"""Snowflake sync: SQL files -> Arrow batches -> Parquet."""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

import pyarrow as pa

from sf_extract.connection import connect
from sf_extract.storage import (
    DATA_DIR,
    SavedFiles,
    is_saved,
    write_parquet_batches,
    write_parquet_table,
)

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
MAX_PARALLEL_PULLS = 4
ProgressCallback = Callable[[str, int, int | None], None]


def list_queries() -> list[str]:
    return sorted(path.stem for path in SQL_DIR.glob("*.sql"))


def load_query(name: str) -> str:
    path = SQL_DIR / f"{name}.sql"
    if not path.exists():
        available = ", ".join(list_queries()) or "(none)"
        raise FileNotFoundError(f"Query '{name}' not found. Available: {available}")
    sql = path.read_text(encoding="utf-8").strip()
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()
    return sql


def get_row_count(connection, sql: str) -> int:
    wrapped = f"SELECT COUNT(*) FROM ({sql}) AS q"
    cursor = connection.cursor()
    try:
        cursor.execute(wrapped)
        return int(cursor.fetchone()[0])
    finally:
        cursor.close()


def fetch_arrow_batches(connection, sql: str):
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
        yield from cursor.fetch_arrow_batches()
    finally:
        cursor.close()


def _fetch_arrow_with_fallback(connection, sql: str) -> list[pa.Table]:
    batches: list[pa.Table] = []
    try:
        for batch in fetch_arrow_batches(connection, sql):
            batches.append(batch)
        return batches
    except pa.ArrowInvalid:
        cursor = connection.cursor()
        try:
            cursor.execute(sql)
            columns = [column[0] for column in cursor.description]
            rows = cursor.fetchall()
        finally:
            cursor.close()
        import pandas as pd

        frame = pd.DataFrame.from_records(rows, columns=columns)
        return [pa.Table.from_pandas(frame, preserve_index=False)]


def _default_progress(name: str, pulled: int, total: int | None) -> None:
    if total:
        print(f"  {name}: {pulled:,} / {total:,} rows", file=sys.stderr, flush=True)
    else:
        print(f"  {name}: {pulled:,} rows", file=sys.stderr, flush=True)


def pull_query(
    name: str,
    *,
    save: bool = True,
    data_dir: Path | None = None,
    on_progress: ProgressCallback | None = None,
    count_first: bool = True,
) -> tuple[int, SavedFiles | None]:
    """Pull one SQL file from Snowflake using Arrow batches."""
    sql = load_query(name)
    progress = on_progress or _default_progress
    pulled = 0
    total: int | None = None

    connection = connect()
    try:
        if count_first:
            total = get_row_count(connection, sql)
            progress(name, 0, total)

        batches = _fetch_arrow_with_fallback(connection, sql)
        for batch in batches:
            pulled += batch.num_rows
            progress(name, pulled, total)

        saved = None
        if save and batches:
            if len(batches) == 1:
                saved = write_parquet_table(name, batches[0], data_dir=data_dir)
            else:
                saved = write_parquet_batches(name, batches, data_dir=data_dir)
        elif save:
            from sf_extract.storage import output_paths

            saved = output_paths(name, data_dir=data_dir)
    finally:
        connection.close()

    return pulled, saved


def run_query(
    name: str,
    *,
    save: bool = True,
    data_dir: Path | None = None,
    only_missing: bool = False,
    count_first: bool = True,
    on_progress: ProgressCallback | None = None,
) -> tuple[int, SavedFiles | None]:
    if only_missing and save and is_saved(name, data_dir=data_dir):
        from sf_extract.storage import output_paths

        if on_progress:
            on_progress(name, -1, None)
        return -1, output_paths(name, data_dir=data_dir)

    return pull_query(
        name,
        save=save,
        data_dir=data_dir,
        on_progress=on_progress,
        count_first=count_first,
    )


def run_all(
    *,
    save: bool = True,
    data_dir: Path | None = None,
    max_workers: int = MAX_PARALLEL_PULLS,
    only_missing: bool = False,
    count_first: bool = True,
    on_progress: ProgressCallback | None = None,
) -> dict[str, tuple[int, SavedFiles | None]]:
    names = list_queries()
    if not names:
        return {}

    pending = [name for name in names if not (only_missing and save and is_saved(name, data_dir=data_dir))]
    results: dict[str, tuple[int, SavedFiles | None]] = {}

    for name in names:
        if name not in pending:
            from sf_extract.storage import output_paths

            if on_progress:
                on_progress(name, -1, None)
            results[name] = (-1, output_paths(name, data_dir=data_dir))

    if not pending:
        return results

    workers = min(max_workers, len(pending))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(
                pull_query,
                name,
                save=save,
                data_dir=data_dir or DATA_DIR,
                on_progress=on_progress,
                count_first=count_first,
            ): name
            for name in pending
        }
        for future in as_completed(futures):
            name = futures[future]
            results[name] = future.result()

    return results
