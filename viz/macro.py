"""Monthly macro aggregates for supply recovery / availability."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .data import DEFAULT_LINES, DEFAULT_ORDERS, _parquet_columns

DETAIL_COLS = [
    "ORDER_NUMBER",
    "RESERVATION",
    "ITEM_NUMBER_OF_RESERVATION",
    "MATERIAL",
    "REQUIREMENTS_DATE",
    "REQUIREMENT_QUANTITY",
    "SHORTAGE_QTY",
    "NET_AVAILABLE_DATE",
    "CONSTRAINED_AVAILABLE_DATE",
    "REPLENISHMENT_DATE",
    "LINE_STATUS",
    "REPLENISHMENT_NUMBER",
    "REPLENISHMENT_SOURCE",
    "BINDING_CONSTRAINT",
    "PLANR_CD",
]


def _month_key(series: pd.Series) -> pd.Series:
    dt = pd.to_datetime(series, errors="coerce")
    return dt.dt.strftime("%Y-%m")


def _iso(val) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _format_doc_id(val) -> str:
    """Strip Snowflake decimal padding from document/reservation IDs."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    if not s:
        return ""
    try:
        f = float(s)
        if f == int(f):
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return s.rstrip("0").rstrip(".") if "." in s else s


def _days_delta(later, earlier) -> int | None:
    if later is None or earlier is None:
        return None
    try:
        d1 = pd.to_datetime(later)
        d2 = pd.to_datetime(earlier)
        if pd.isna(d1) or pd.isna(d2):
            return None
        return int((d1 - d2).days)
    except Exception:
        return None


CACHE_DIR = Path(__file__).resolve().parent / "cache"
_compute_lock = threading.Lock()


class MacroAggregator:
    def __init__(self, lines_path: Path | None = None, orders_path: Path | None = None):
        self.lines_path = lines_path or DEFAULT_LINES
        self.orders_path = orders_path or DEFAULT_ORDERS
        self._cache: dict[tuple, dict] = {}

    def _disk_cache_path(
        self,
        material: str | None,
        planner: str | None,
        start: str | None,
        end: str | None,
    ) -> Path | None:
        if material or planner or start or end or not self.lines_path.exists():
            return None
        mtime = int(self.lines_path.stat().st_mtime)
        return CACHE_DIR / f"monthly_all_{mtime}.json"

    def _read_disk_cache(self, path: Path | None) -> dict | None:
        if path is None or not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def _write_disk_cache(self, path: Path | None, payload: dict) -> None:
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _read_frame(
        self,
        *,
        material: str | None = None,
        planner: str | None = None,
    ) -> pd.DataFrame:
        if not self.lines_path.exists():
            raise FileNotFoundError(f"Missing {self.lines_path}")

        available = set(_parquet_columns(str(self.lines_path)))
        base_cols = [
            c
            for c in (
                "MATERIAL",
                "REQUIREMENTS_DATE",
                "REQUIREMENT_QUANTITY",
                "SHORTAGE_QTY",
                "NET_AVAILABLE_DATE",
                "CONSTRAINED_AVAILABLE_DATE",
                "LINE_STATUS",
                "PLANR_CD",
            )
            if c in available
        ]
        cols = list(base_cols)
        if material:
            detail_cols = [c for c in DETAIL_COLS if c in available]
            cols = list(dict.fromkeys(base_cols + detail_cols))

        filters = None
        if material and "MATERIAL" in available:
            filters = [("MATERIAL", "==", str(material))]

        df = pd.read_parquet(self.lines_path, columns=cols, filters=filters)

        if planner and "PLANR_CD" in df.columns:
            df = df[df["PLANR_CD"].astype(str) == str(planner)]

        return df

    def monthly_recovery(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        planner: str | None = None,
        material: str | None = None,
        detail_limit: int = 500,
    ) -> dict[str, Any]:
        cache_key = (str(self.lines_path), start, end, planner or "", material or "")
        disk_path = self._disk_cache_path(material, planner, start, end)

        with _compute_lock:
            if cache_key in self._cache:
                return self._cache[cache_key]

            cached = self._read_disk_cache(disk_path)
            if cached is not None:
                self._cache[cache_key] = cached
                return cached

            payload = self._compute_monthly_recovery(
                start=start,
                end=end,
                planner=planner,
                material=material,
                detail_limit=detail_limit,
            )
            self._cache[cache_key] = payload
            self._write_disk_cache(disk_path, payload)
            return payload

    def _compute_monthly_recovery(
        self,
        *,
        start: str | None,
        end: str | None,
        planner: str | None,
        material: str | None,
        detail_limit: int,
    ) -> dict[str, Any]:
        df = self._read_frame(material=material, planner=planner)
        has_truth = "CONSTRAINED_AVAILABLE_DATE" in df.columns
        truth_col = "CONSTRAINED_AVAILABLE_DATE" if has_truth else "NET_AVAILABLE_DATE"

        if material and df.empty:
            return self._empty_payload(has_truth, material=material)

        df["qty"] = pd.to_numeric(df["REQUIREMENT_QUANTITY"], errors="coerce").fillna(0)
        df["shortage"] = pd.to_numeric(df.get("SHORTAGE_QTY"), errors="coerce").fillna(0)
        df["recovered_qty"] = (df["qty"] - df["shortage"]).clip(lower=0)

        df["need_month"] = _month_key(df["REQUIREMENTS_DATE"])
        df["sap_month"] = _month_key(df["NET_AVAILABLE_DATE"])
        df["truth_month"] = _month_key(df[truth_col])

        for col in ("need_month", "sap_month", "truth_month"):
            df.loc[df[col].isna() | (df[col] == "NaT"), col] = None

        all_months = pd.concat(
            [df["need_month"].dropna(), df["sap_month"].dropna(), df["truth_month"].dropna()]
        )
        if all_months.empty:
            return self._empty_payload(has_truth, material=material)

        month_start = start or str(all_months.min())
        month_end = end or str(all_months.max())
        month_index = pd.period_range(month_start, month_end, freq="M").strftime("%Y-%m").tolist()

        demand = df.groupby("need_month", dropna=True)["qty"].sum().reindex(month_index, fill_value=0)
        sap_recovery = (
            df[df["sap_month"].notna()]
            .groupby("sap_month")["recovered_qty"]
            .sum()
            .reindex(month_index, fill_value=0)
        )
        truth_recovery = (
            df[df["truth_month"].notna()]
            .groupby("truth_month")["recovered_qty"]
            .sum()
            .reindex(month_index, fill_value=0)
        )

        cum_demand = demand.cumsum()
        cum_sap = sap_recovery.cumsum()
        cum_truth = truth_recovery.cumsum()
        backlog_sap = (cum_demand - cum_sap).clip(lower=0)
        backlog_truth = (cum_demand - cum_truth).clip(lower=0)

        covered = df["shortage"] <= 1e-9
        on_time_sap = df[covered & df["sap_month"].notna() & (df["sap_month"] <= df["need_month"])]
        late_sap = df[covered & df["sap_month"].notna() & (df["sap_month"] > df["need_month"])]
        on_time_truth = df[covered & df["truth_month"].notna() & (df["truth_month"] <= df["need_month"])]
        late_truth = df[covered & df["truth_month"].notna() & (df["truth_month"] > df["need_month"])]
        shortage_lines = df[~covered]

        by_status = (
            df.groupby("LINE_STATUS", dropna=False)
            .agg(lines=("qty", "count"), qty=("qty", "sum"))
            .reset_index()
            .sort_values("qty", ascending=False)
        )

        details: list[dict] = []
        if material:
            detail_df = df.sort_values(
                ["REQUIREMENTS_DATE", "ORDER_NUMBER", "RESERVATION"],
                na_position="last",
            ).head(detail_limit)
            for _, row in detail_df.iterrows():
                sap = _iso(row.get("NET_AVAILABLE_DATE"))
                truth = _iso(row.get("CONSTRAINED_AVAILABLE_DATE"))
                need = _iso(row.get("REQUIREMENTS_DATE"))
                details.append(
                    {
                        "order_number": str(row.get("ORDER_NUMBER") or ""),
                        "reservation": _format_doc_id(row.get("RESERVATION")),
                        "item": row.get("ITEM_NUMBER_OF_RESERVATION"),
                        "material": str(row.get("MATERIAL") or material),
                        "requirements_date": need,
                        "requirement_quantity": round(float(row.get("REQUIREMENT_QUANTITY") or 0), 2),
                        "shortage_qty": round(float(row.get("SHORTAGE_QTY") or 0), 2),
                        "net_available_date": sap,
                        "constrained_available_date": truth,
                        "replenishment_date": _iso(row.get("REPLENISHMENT_DATE")),
                        "line_status": row.get("LINE_STATUS"),
                        "replenishment_number": row.get("REPLENISHMENT_NUMBER"),
                        "replenishment_source": row.get("REPLENISHMENT_SOURCE"),
                        "binding_constraint": row.get("BINDING_CONSTRAINT"),
                        "truth_slip_days": _days_delta(truth, sap),
                        "late_vs_need_days": _days_delta(truth or sap, need),
                    }
                )

        payload = {
            "has_truth_schedule": has_truth,
            "truth_column": truth_col,
            "filter_material": material or None,
            "month_start": month_index[0] if month_index else None,
            "month_end": month_index[-1] if month_index else None,
            "months": month_index,
            "demand_qty": [round(float(v), 1) for v in demand],
            "sap_recovery_qty": [round(float(v), 1) for v in sap_recovery],
            "truth_recovery_qty": [round(float(v), 1) for v in truth_recovery],
            "cum_demand_qty": [round(float(v), 1) for v in cum_demand],
            "cum_sap_recovery_qty": [round(float(v), 1) for v in cum_sap],
            "cum_truth_recovery_qty": [round(float(v), 1) for v in cum_truth],
            "backlog_sap_qty": [round(float(v), 1) for v in backlog_sap],
            "backlog_truth_qty": [round(float(v), 1) for v in backlog_truth],
            "slip_qty": [round(float(s) - float(t), 1) for s, t in zip(sap_recovery, truth_recovery)],
            "summary": {
                "total_demand_qty": round(float(df["qty"].sum()), 1),
                "total_recovered_qty": round(float(df["recovered_qty"].sum()), 1),
                "total_shortage_qty": round(float(df["shortage"].sum()), 1),
                "lines_total": int(len(df)),
                "lines_shortage": int(len(shortage_lines)),
                "lines_on_time_sap": int(len(on_time_sap)),
                "lines_late_sap": int(len(late_sap)),
                "lines_on_time_truth": int(len(on_time_truth)),
                "lines_late_truth": int(len(late_truth)),
                "pct_on_time_sap": round(100 * len(on_time_sap) / max(len(covered), 1), 1),
                "pct_on_time_truth": round(100 * len(on_time_truth) / max(len(covered), 1), 1),
            },
            "by_status": [
                {"status": row["LINE_STATUS"], "lines": int(row["lines"]), "qty": round(float(row["qty"]), 1)}
                for _, row in by_status.iterrows()
            ],
            "details": details,
            "detail_total": int(len(df)) if material else 0,
            "planners": self._planner_list() if not planner and not material else [],
        }
        return payload

    def monthly_orders(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        material: str | None = None,
    ) -> dict[str, Any]:
        if material or not self.orders_path.exists():
            return {"months": [], "sap_ctb_orders": [], "truth_ctb_orders": [], "has_truth_schedule": False}

        available = set(_parquet_columns(str(self.orders_path)))
        cols = [c for c in ("ORDER_NUMBER", "CTB_DATE", "CONSTRAINED_CTB_DATE", "SHORTAGE_STATUS") if c in available]
        df = pd.read_parquet(self.orders_path, columns=cols)

        has_truth = "CONSTRAINED_CTB_DATE" in df.columns
        df["sap_month"] = _month_key(df["CTB_DATE"])
        truth_col = "CONSTRAINED_CTB_DATE" if has_truth else "CTB_DATE"
        df["truth_month"] = _month_key(df[truth_col])

        all_months = pd.concat([df["sap_month"].dropna(), df["truth_month"].dropna()])
        if all_months.empty:
            return {"months": [], "sap_ctb_orders": [], "truth_ctb_orders": [], "has_truth_schedule": has_truth}

        month_start = start or str(all_months.min())
        month_end = end or str(all_months.max())
        months = pd.period_range(month_start, month_end, freq="M").strftime("%Y-%m").tolist()

        sap_counts = df.groupby("sap_month")["ORDER_NUMBER"].nunique().reindex(months, fill_value=0)
        truth_counts = df.groupby("truth_month")["ORDER_NUMBER"].nunique().reindex(months, fill_value=0)

        return {
            "has_truth_schedule": has_truth,
            "months": months,
            "sap_ctb_orders": [int(v) for v in sap_counts],
            "truth_ctb_orders": [int(v) for v in truth_counts],
        }

    def _planner_list(self) -> list[str]:
        if not self.lines_path.exists() or "PLANR_CD" not in _parquet_columns(str(self.lines_path)):
            return []
        df = pd.read_parquet(self.lines_path, columns=["PLANR_CD"])
        vals = sorted({str(v).strip() for v in df["PLANR_CD"].dropna() if str(v).strip()})
        return vals[:200]

    def _empty_payload(self, has_truth: bool, material: str | None = None) -> dict[str, Any]:
        return {
            "has_truth_schedule": has_truth,
            "filter_material": material,
            "months": [],
            "demand_qty": [],
            "sap_recovery_qty": [],
            "truth_recovery_qty": [],
            "summary": {},
            "by_status": [],
            "details": [],
            "detail_total": 0,
            "planners": [],
        }
