"""Parquet query layer for the netting visualization frontend."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_LINES = Path(__file__).resolve().parents[1] / "netting" / "output" / "requirements_netting.parquet"
DEFAULT_ORDERS = Path(__file__).resolve().parents[1] / "netting" / "output" / "order_verdicts.parquet"

LINE_COLS = [
    "ORDER_NUMBER",
    "RESERVATION",
    "ITEM_NUMBER_OF_RESERVATION",
    "MATERIAL",
    "PART_KEY",
    "REQUIREMENTS_DATE",
    "REQUIREMENT_QUANTITY",
    "REQUIREMENT_TYPE",
    "PLANNED_ORDER",
    "PURCHASE_REQUISITION",
    "PEGGED_REQUIREMENT",
    "LINE_STATUS",
    "REPLENISHMENT_NUMBER",
    "REPLENISHMENT_SOURCE",
    "REPLENISHMENT_DATE",
    "NET_AVAILABLE_DATE",
    "CONSTRAINED_AVAILABLE_DATE",
    "CONSTRAINED_REPLENISHMENT_DATE",
    "LEAD_TIME_DAYS",
    "CAPACITY_WEEK",
    "BINDING_CONSTRAINT",
    "PLANR_CD",
    "PLANG_DLVRY_TM",
    "GR_PROC_TIME",
    "FIXD_LTM",
    "PEGGED_REPLENISHMENT_QTY",
    "SHORTAGE_QTY",
    "DISCONNECT",
    "NET_DISCONNECT",
    "UNPLANNED_DISCONNECT",
]

ORDER_COLS = [
    "ORDER_NUMBER",
    "SHORTAGE_STATUS",
    "CTB_DATE",
    "CONSTRAINED_CTB_DATE",
    "LIMITING_PART_KEY",
    "LIMITING_REPLENISHMENT",
]

_SUPPLY_LINK_COLS = ("ORDER_NUMBER", "PLANNED_ORDER", "PURCHASE_REQUISITION")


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


def _iso(val) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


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


@lru_cache(maxsize=1)
def _parquet_columns(path: str) -> tuple[str, ...]:
    import pyarrow.parquet as pq

    return tuple(pq.read_schema(path).names)


@lru_cache(maxsize=1)
def _parquet_row_count(path: str) -> int:
    import pyarrow.parquet as pq

    return pq.read_metadata(path).num_rows


def _read_lines(
    path: Path,
    columns: list[str] | None = None,
    *,
    order_number: str | None = None,
    material: str | None = None,
) -> pd.DataFrame:
    available = set(_parquet_columns(str(path)))
    want = columns or LINE_COLS
    cols = [c for c in want if c in available]
    filters = None
    if order_number and "ORDER_NUMBER" in available:
        filters = [("ORDER_NUMBER", "==", str(order_number))]
    df = pd.read_parquet(path, columns=cols, filters=filters)
    if material and "MATERIAL" in df.columns:
        df = df[df["MATERIAL"].astype(str) == str(material)]
    for c in LINE_COLS:
        if c not in df.columns:
            df[c] = None
    return df


@lru_cache(maxsize=1)
def _load_orders(path: str) -> pd.DataFrame:
    available = set(_parquet_columns(path))
    cols = [c for c in ORDER_COLS if c in available]
    df = pd.read_parquet(path, columns=cols)
    for c in ORDER_COLS:
        if c not in df.columns:
            df[c] = None
    return df


class NettingStore:
    def __init__(self, lines_path: Path | None = None, orders_path: Path | None = None):
        self.lines_path = lines_path or DEFAULT_LINES
        self.orders_path = orders_path or DEFAULT_ORDERS
        self._supply_index: dict[str, list[dict]] | None = None

    def _read_order_lines(self, order_id: str, material: str | None = None) -> pd.DataFrame:
        if not self.lines_path.exists():
            raise FileNotFoundError(f"Missing {self.lines_path}")
        return _read_lines(self.lines_path, order_number=order_id, material=material)

    def _ensure_supply_index(self) -> dict[str, list[dict]]:
        if self._supply_index is None:
            if not self.lines_path.exists():
                raise FileNotFoundError(f"Missing {self.lines_path}")
            link_cols = [c for c in _SUPPLY_LINK_COLS if c in _parquet_columns(str(self.lines_path))]
            df = pd.read_parquet(
                self.lines_path,
                columns=[
                    c
                    for c in (
                        "RESERVATION",
                        "ITEM_NUMBER_OF_RESERVATION",
                        "MATERIAL",
                        "LINE_STATUS",
                        "NET_AVAILABLE_DATE",
                        "CONSTRAINED_AVAILABLE_DATE",
                        *link_cols,
                    )
                    if c in _parquet_columns(str(self.lines_path))
                ],
            )
            index: dict[str, list[dict]] = {}
            for _, row in df.iterrows():
                child = {
                    "reservation": _format_doc_id(row.get("RESERVATION")),
                    "item": row.get("ITEM_NUMBER_OF_RESERVATION"),
                    "material": str(row.get("MATERIAL") or ""),
                    "line_status": row.get("LINE_STATUS"),
                    "net_available_date": _iso(row.get("NET_AVAILABLE_DATE")),
                    "constrained_available_date": _iso(row.get("CONSTRAINED_AVAILABLE_DATE")),
                }
                for col in link_cols:
                    doc = row.get(col)
                    if doc is None or (isinstance(doc, float) and pd.isna(doc)):
                        continue
                    doc_s = str(doc).strip()
                    if doc_s:
                        index.setdefault(doc_s, []).append(child)
            self._supply_index = index
        return self._supply_index

    def meta(self) -> dict[str, Any]:
        if not self.lines_path.exists():
            raise FileNotFoundError(f"Missing {self.lines_path}")
        available = set(_parquet_columns(str(self.lines_path)))
        has_truth = "CONSTRAINED_AVAILABLE_DATE" in available
        orders = _load_orders(str(self.orders_path)) if self.orders_path.exists() else pd.DataFrame()
        return {
            "line_count": _parquet_row_count(str(self.lines_path)),
            "order_count": len(orders),
            "has_truth_schedule": has_truth,
            "lines_path": str(self.lines_path),
            "orders_path": str(self.orders_path),
        }

    def search_orders(self, q: str, limit: int = 25) -> list[dict]:
        if not self.orders_path.exists():
            return []
        orders = _load_orders(str(self.orders_path))
        q = q.strip()
        if not q:
            return []
        mask = orders["ORDER_NUMBER"].astype(str).str.contains(q, na=False)
        hits = orders[mask].head(limit)
        return [self._order_row(r) for _, r in hits.iterrows()]

    def order_verdict(self, order_id: str) -> dict | None:
        if not self.orders_path.exists():
            return None
        orders = _load_orders(str(self.orders_path))
        hit = orders[orders["ORDER_NUMBER"].astype(str) == str(order_id)]
        if hit.empty:
            return None
        return self._order_row(hit.iloc[0])

    def order_lines(self, order_id: str, material: str | None = None) -> list[dict]:
        subset = self._read_order_lines(order_id, material=material).sort_values(
            ["REQUIREMENTS_DATE", "MATERIAL", "RESERVATION"],
            na_position="last",
        )
        return [self._line_row(r) for _, r in subset.iterrows()]

    def material_lines(self, material: str, limit: int = 200) -> list[dict]:
        if not self.lines_path.exists():
            raise FileNotFoundError(f"Missing {self.lines_path}")
        df = _read_lines(self.lines_path, material=material)
        subset = df[df["MATERIAL"].astype(str) == str(material)].head(limit)
        subset = subset.sort_values(["ORDER_NUMBER", "REQUIREMENTS_DATE"], na_position="last")
        return [self._line_row(r) for _, r in subset.iterrows()]

    def peg_chain(self, order_id: str, material: str | None = None) -> dict:
        lines = self.order_lines(order_id, material=material)
        index = self._ensure_supply_index()
        nodes: dict[str, dict] = {}
        edges: list[dict] = []

        def node_id(kind: str, key: str) -> str:
            return f"{kind}:{key}"

        order_nid = node_id("order", order_id)
        nodes[order_nid] = {"id": order_nid, "kind": "order", "label": f"CI {order_id}"}

        for line in lines:
            req_nid = node_id(
                "req",
                f"{line['reservation']}-{line['item']}",
            )
            mat = line["material"]
            nodes[req_nid] = {
                "id": req_nid,
                "kind": "requirement",
                "label": f"{mat} res {line['reservation']}",
                "material": mat,
                "status": line["line_status"],
                "binding": line.get("binding_constraint"),
                "need_date": line["requirements_date"],
                "sap_date": line["net_available_date"],
                "truth_date": line.get("constrained_available_date"),
            }
            edges.append({"from": order_nid, "to": req_nid, "kind": "demand"})

            for doc in line.get("replenishment_docs") or []:
                sup_nid = node_id("supply", doc)
                if sup_nid not in nodes:
                    nodes[sup_nid] = {
                        "id": sup_nid,
                        "kind": "supply",
                        "label": doc,
                        "source": line.get("replenishment_source"),
                    }
                edges.append({"from": sup_nid, "to": req_nid, "kind": "pegs"})

                for child in index.get(doc, []):
                    child_nid = node_id(
                        "req",
                        f"{child.get('reservation')}-{child.get('item')}",
                    )
                    child_mat = str(child.get("material") or "")
                    if child_nid not in nodes:
                        nodes[child_nid] = {
                            "id": child_nid,
                            "kind": "component",
                            "label": f"{child_mat} res {child.get('reservation')}",
                            "material": child_mat,
                            "status": child.get("line_status"),
                            "sap_date": child.get("net_available_date"),
                            "truth_date": child.get("constrained_available_date"),
                        }
                    edges.append({"from": child_nid, "to": sup_nid, "kind": "feeds"})

        return {
            "nodes": list(nodes.values()),
            "edges": edges,
        }

    def timeline(self, order_id: str) -> list[dict]:
        lines = self.order_lines(order_id)
        bars = []
        for line in lines:
            bars.append(
                {
                    "material": line["material"],
                    "reservation": line["reservation"],
                    "need": line["requirements_date"],
                    "sap": line["net_available_date"],
                    "truth": line.get("constrained_available_date"),
                    "binding": line.get("binding_constraint"),
                    "slip_days": _days_delta(
                        line.get("constrained_available_date"),
                        line["net_available_date"],
                    ),
                }
            )
        return bars

    def _order_row(self, row) -> dict:
        ctb = _iso(row.get("CTB_DATE"))
        constrained = _iso(row.get("CONSTRAINED_CTB_DATE"))
        return {
            "order_number": str(row.get("ORDER_NUMBER") or ""),
            "shortage_status": row.get("SHORTAGE_STATUS"),
            "ctb_date": ctb,
            "constrained_ctb_date": constrained,
            "truth_slip_days": _days_delta(constrained, ctb),
            "limiting_part_key": row.get("LIMITING_PART_KEY"),
            "limiting_replenishment": row.get("LIMITING_REPLENISHMENT"),
        }

    def _line_row(self, row) -> dict:
        repl = str(row.get("REPLENISHMENT_NUMBER") or "").strip()
        docs = [d.strip() for d in repl.split(",") if d.strip()] if repl else []
        sap = _iso(row.get("NET_AVAILABLE_DATE"))
        truth = _iso(row.get("CONSTRAINED_AVAILABLE_DATE"))
        need = _iso(row.get("REQUIREMENTS_DATE"))
        return {
            "order_number": str(row.get("ORDER_NUMBER") or ""),
            "reservation": _format_doc_id(row.get("RESERVATION")),
            "item": row.get("ITEM_NUMBER_OF_RESERVATION"),
            "material": str(row.get("MATERIAL") or ""),
            "part_key": row.get("PART_KEY"),
            "requirements_date": need,
            "requirement_quantity": float(row.get("REQUIREMENT_QUANTITY") or 0),
            "planned_order": row.get("PLANNED_ORDER"),
            "purchase_requisition": row.get("PURCHASE_REQUISITION"),
            "pegged_requirement": row.get("PEGGED_REQUIREMENT"),
            "line_status": row.get("LINE_STATUS"),
            "replenishment_number": repl,
            "replenishment_docs": docs,
            "replenishment_source": row.get("REPLENISHMENT_SOURCE"),
            "replenishment_date": _iso(row.get("REPLENISHMENT_DATE")),
            "net_available_date": sap,
            "constrained_available_date": truth,
            "lead_time_days": row.get("LEAD_TIME_DAYS"),
            "binding_constraint": row.get("BINDING_CONSTRAINT"),
            "planr_cd": row.get("PLANR_CD"),
            "plang_dlvry_tm": row.get("PLANG_DLVRY_TM"),
            "gr_proc_time": row.get("GR_PROC_TIME"),
            "fixd_ltm": row.get("FIXD_LTM"),
            "truth_slip_days": _days_delta(truth, sap),
            "late_vs_need_days": _days_delta(truth or sap, need),
        }
