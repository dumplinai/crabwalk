"""Write PyArrow tables to Parquet files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pyarrow as pa
import pyarrow.parquet as pq

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
OutputFormat = Literal["parquet"]


@dataclass(frozen=True)
class SavedFiles:
    name: str
    parquet: Path


def output_paths(name: str, data_dir: Path | None = None) -> SavedFiles:
    target_dir = data_dir or DATA_DIR
    return SavedFiles(name=name, parquet=target_dir / f"{name}.parquet")


def is_saved(name: str, data_dir: Path | None = None) -> bool:
    path = output_paths(name, data_dir=data_dir).parquet
    tmp = path.with_suffix(".parquet.tmp")
    if tmp.exists():
        return False
    return path.exists() and path.stat().st_size > 0


def canonicalize_batch(table: pa.Table) -> pa.Table:
    """Uppercase column names and drop duplicates (keep first)."""
    if table.num_columns == 0:
        return table
    keep: list[int] = []
    seen: set[str] = set()
    new_names: list[str] = []
    for idx, name in enumerate(table.column_names):
        key = str(name).upper()
        if key in seen:
            continue
        seen.add(key)
        keep.append(idx)
        new_names.append(key)
    if len(keep) == len(table.column_names) and list(table.column_names) == new_names:
        return table
    return table.select(keep).rename_columns(new_names)


def align_batch(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """Cast *table* to *schema* column order and types (missing cols -> null)."""
    columns: list[pa.Array] = []
    for field in schema:
        if field.name in table.column_names:
            col = table.column(field.name)
            if col.type != field.type:
                col = col.cast(field.type, safe=False)
            columns.append(col)
        else:
            columns.append(pa.nulls(table.num_rows, type=field.type))
    return pa.table(columns, schema=schema)


def write_parquet_table(name: str, table: pa.Table, data_dir: Path | None = None) -> SavedFiles:
    paths = output_paths(name, data_dir=data_dir)
    paths.parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = paths.parquet.with_suffix(".parquet.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    pq.write_table(canonicalize_batch(table), tmp_path)
    tmp_path.replace(paths.parquet)
    return paths


def write_parquet_batches(
    name: str, batches: list[pa.Table], data_dir: Path | None = None
) -> SavedFiles:
    """Stream Arrow batches to Parquet without holding the full result in memory."""
    paths = output_paths(name, data_dir=data_dir)
    paths.parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = paths.parquet.with_suffix(".parquet.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    writer: pq.ParquetWriter | None = None
    try:
        for raw in batches:
            table = canonicalize_batch(raw)
            if table.num_rows == 0:
                continue
            if writer is None:
                writer = pq.ParquetWriter(tmp_path, table.schema)
                writer.write_table(table)
            else:
                writer.write_table(align_batch(table, writer.schema))
    finally:
        if writer is not None:
            writer.close()

    if writer is None:
        pq.write_table(pa.table({}), tmp_path)
    tmp_path.replace(paths.parquet)
    return paths


def format_saved_files(paths: SavedFiles) -> str:
    return str(paths.parquet)
