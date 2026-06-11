"""CLI entry point for Snowflake SQL extraction."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sf_extract.queries import MAX_PARALLEL_PULLS, list_queries, run_all, run_query
from sf_extract.storage import DATA_DIR, format_saved_files


def _format_result(name: str, row_count: int, saved) -> str:
    if row_count < 0:
        return f"{name}: skipped (already exists)"
    if saved is not None:
        return f"{name}: {row_count:,} rows -> {format_saved_files(saved)}"
    return f"{name}: {row_count:,} rows"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pull Snowflake SQL files via Arrow batches into snowflake/data/<name>.parquet."
    )
    parser.add_argument("query", nargs="?", help="Pull one query by name. Omit to pull all in parallel.")
    parser.add_argument("--list", action="store_true", help="List available query names.")
    parser.add_argument("--no-save", action="store_true", help="Pull without writing Parquet.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument(
        "--workers",
        type=int,
        default=MAX_PARALLEL_PULLS,
        help=f"Parallel pulls (default: {MAX_PARALLEL_PULLS}).",
    )
    parser.add_argument("--only-missing", action="store_true", help="Skip queries that already have Parquet files.")
    parser.add_argument("--no-count", action="store_true", help="Skip COUNT(*) before pull.")
    parser.add_argument("-q", "--quiet", action="store_true", help="Hide progress messages.")

    args = parser.parse_args(argv)

    if args.list:
        for name in list_queries():
            print(name)
        return 0

    save = not args.no_save
    count_first = not args.no_count
    show_progress = not args.quiet

    def on_progress(name: str, pulled: int, total: int | None) -> None:
        if not show_progress:
            return
        if pulled < 0:
            print(f"  {name}: skipped (already exists)", file=sys.stderr, flush=True)
            return
        if total is not None:
            print(f"  {name}: {pulled:,} / {total:,} rows", file=sys.stderr, flush=True)
        else:
            print(f"  {name}: {pulled:,} rows", file=sys.stderr, flush=True)

    started = time.perf_counter()

    if args.query:
        row_count, saved = run_query(
            args.query,
            save=save,
            data_dir=args.data_dir,
            only_missing=args.only_missing,
            count_first=count_first,
            on_progress=on_progress,
        )
        print(_format_result(args.query, row_count, saved))
        print(f"Done in {time.perf_counter() - started:.1f}s")
        return 0

    if show_progress:
        print(f"Pulling {len(list_queries())} queries ({args.workers} workers)...", file=sys.stderr)

    results = run_all(
        save=save,
        data_dir=args.data_dir,
        max_workers=args.workers,
        only_missing=args.only_missing,
        count_first=count_first,
        on_progress=on_progress,
    )
    if not results:
        print("No SQL files found in snowflake/sql.", file=sys.stderr)
        return 1

    total_rows = 0
    for name in sorted(results):
        row_count, saved = results[name]
        if row_count > 0:
            total_rows += row_count
        print(_format_result(name, row_count, saved))

    print(f"Total: {total_rows:,} rows in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
