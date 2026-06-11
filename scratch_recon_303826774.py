"""RECON ONLY — prove the truthful-capacity peg chain for reservation 303826774.

Chain under test (as described):
    res 303826774  -> needs HALB 81105197 (procurement F, lead time 115d)
        supplied by purchase requisitions 5079385958 / 5079385959  (subcontract)
            each requisition has a dependent component requirement for 81106780:
                res 304071394 (PURCHASE_REQUISITION 5079385958)
                res 304071395 (PURCHASE_REQUISITION 5079385959)
            81106780 (in-house, E) is supplied by open work orders that finish 06/17/2026:
                001004594107, 001004606565  -> feed 304071394
                001010015573, 001010015585  -> feed 304071395

Truth rule expectation:
    component 81106780 truly available 06/17/2026 (latest open WO finish)
    -> 81105197 release floored at 06/17, + 115d lead time -> ~2026-10-10
    -> reservation 303826774 truth date ~2026-10-10, NOT SAP's 09/02 fiction.
"""

from datetime import datetime

import pandas as pd

from netting.load import NettingInputs
from netting.pools import build_pools
from netting.walk import net_requirements
from netting.schedule import apply_truth_schedule, build_supply_component_index

SNAP = datetime(2026, 6, 10)  # inventory snapshot = "today"

PK_PARENT = "81105197-SAP_EPR-3100"   # HALB, procurement F, 115d
PK_CHILD = "81106780-SAP_EPR-3100"    # in-house, procurement E, built by work orders
SAP_FICTION = datetime(2026, 9, 2)    # SAP back-scheduled date on the requisition / reservation


def build_inputs() -> NettingInputs:
    requirements = pd.DataFrame(
        [
            # --- Level 0: the reservation we are investigating (parent HALB) ---
            {
                "PART_KEY": PK_PARENT,
                "PLANT": "3100",
                "ORDER_NUMBER": "74025462",
                "PLANNED_ORDER": "",
                "PURCHASE_REQUISITION": "",
                "RESERVATION": "303826774",
                "ITEM_NUMBER_OF_RESERVATION": 1,
                "REQUIREMENTS_DATE": SAP_FICTION,
                "REQUIREMENT_QUANTITY": 2,
                "PRCRT_TYP_CD": "F",
            },
            # --- Level 2: component requirements tied to each requisition ---
            {
                "PART_KEY": PK_CHILD,
                "PLANT": "3100",
                "ORDER_NUMBER": "",
                "PLANNED_ORDER": "",
                "PURCHASE_REQUISITION": "5079385958",  # links to parent supply doc
                "RESERVATION": "304071394",
                "ITEM_NUMBER_OF_RESERVATION": 1,
                "REQUIREMENTS_DATE": datetime(2026, 6, 1),
                "REQUIREMENT_QUANTITY": 2,
                "PRCRT_TYP_CD": "E",
            },
            {
                "PART_KEY": PK_CHILD,
                "PLANT": "3100",
                "ORDER_NUMBER": "",
                "PLANNED_ORDER": "",
                "PURCHASE_REQUISITION": "5079385959",  # links to parent supply doc
                "RESERVATION": "304071395",
                "ITEM_NUMBER_OF_RESERVATION": 1,
                "REQUIREMENTS_DATE": datetime(2026, 6, 1),
                "REQUIREMENT_QUANTITY": 2,
                "PRCRT_TYP_CD": "E",
            },
        ]
    )

    master = pd.DataFrame(
        [
            {
                "PART_KEY": PK_PARENT,
                "PRCRT_TYP_CD": "F",
                "MATERIAL_TYPE": "HALB",
                "PLNT_CD": "3100",
                "DATA_SRC_CD": "SAP_EPR",
                "PLANG_DLVRY_TM": 115,
                "GR_PROC_TIME": 0,
                "FIXD_LTM": 0,
                "PLANR_CD": "001",
            },
            {
                "PART_KEY": PK_CHILD,
                "PRCRT_TYP_CD": "E",
                "MATERIAL_TYPE": "HALB",
                "PLNT_CD": "3100",
                "DATA_SRC_CD": "SAP_EPR",
                "PLANG_DLVRY_TM": 0,
                "GR_PROC_TIME": 0,
                "FIXD_LTM": 30,
                "PLANR_CD": "002",
            },
        ]
    )

    inventory = pd.DataFrame(
        columns=["PART_KEY", "PLNT_CD", "INV_STS_DESCR", "AVAIL_STK_QTY", "TOT_STK_QTY"]
    )
    purchase_orders = pd.DataFrame(
        columns=["PART_KEY", "PURCHASING_DOCUMENT", "SCHEDULED_QUANTITY", "QTY_DELIVERED", "DELIVERY_DATE"]
    )
    planned_orders = pd.DataFrame(
        columns=[
            "PART_KEY", "PLANNED_ORDER", "PLANNED_ORDER_TYPE",
            "TOTAL_ORDER_QUANTITY", "YIELD_QUANTITY", "ORDER_START_DATE", "ORDER_END_DATE",
        ]
    )

    # Open work orders that produce 81106780 — finish 06/17/2026, not yet complete.
    def wo(num, finish):
        return {
            "PART_KEY": PK_CHILD,
            "PRDTN_ORDR_NUM": num,
            "TOT_ORDR_QTY": 1,
            "SCRAP_QTY": 0,
            "STRT_DT": datetime(2026, 5, 1),
            "FNSH_DT": finish,
            "ACTL_RLS_DTM": datetime(2026, 5, 1),  # RELEASED -> open for replenishment
            "ACTL_STRT_DTM": pd.NaT,
            "ACTL_FNSH_DTM": pd.NaT,
            "ACTL_DLVRY_DT": pd.NaT,
            "TECH_CMPLN_DTM": pd.NaT,
            "CONFIRMED_ORDR_FNSH_DT": pd.NaT,
        }

    production_orders = pd.DataFrame(
        [
            wo("001004594107", datetime(2026, 6, 15)),
            wo("001004606565", datetime(2026, 6, 17)),
            wo("001010015573", datetime(2026, 6, 16)),
            wo("001010015585", datetime(2026, 6, 17)),
        ]
    )

    # Purchase requisitions supplying the parent HALB (subcontract). SAP fiction date 09/02.
    def req(num):
        return {
            "PART_KEY": PK_PARENT,
            "PURCHASE_REQ": num,
            "QUANTITY": 1,
            "DELIVERY_DATE_1": SAP_FICTION,
            "DATA_SRC_CD": "SAP_EPR",
            "PLANT": "3100",
        }

    requisitions = pd.DataFrame([req("5079385958"), req("5079385959")])

    return NettingInputs(
        requirements=requirements,
        item_master=master,
        inventory=inventory,
        purchase_orders=purchase_orders,
        production_orders=production_orders,
        planned_orders=planned_orders,
        requisitions=requisitions,
    )


def fmt(d):
    if d is None or (isinstance(d, float) and pd.isna(d)):
        return "None"
    return pd.Timestamp(d).date().isoformat()


def main():
    inputs = build_inputs()
    pools = build_pools(inputs)

    # Show the peg-chain index that links a requisition to its component requirements.
    idx = build_supply_component_index(inputs.requirements)
    print("Snapshot (today):", SNAP.date())
    print("\nSupply-doc -> component requirement rows (peg chain links):")
    for doc in ("5079385958", "5079385959"):
        rows = idx.get(doc, [])
        comps = [inputs.requirements.iloc[i]["RESERVATION"] for i in rows]
        print(f"  requisition {doc} -> component reservations {comps}")

    results = net_requirements(inputs.requirements, pools, now=SNAP, snapshot_date=SNAP)

    print("\n--- Crab walk (SAP-date netting, BEFORE truth pass) ---")
    for r in results:
        row = inputs.requirements.iloc[r.req_idx]
        print(
            f"  res {row['RESERVATION']} {r.part_key.split('-')[0]} "
            f"status={r.line_status} pegs={r.replenishment_number or '-'} "
            f"net_avail(SAP)={fmt(r.net_available_date)}"
        )

    results = apply_truth_schedule(inputs.requirements, results, inputs.item_master, SNAP)

    print("\n--- Truthful capacity schedule (AFTER truth pass) ---")
    for r in results:
        row = inputs.requirements.iloc[r.req_idx]
        print(
            f"  res {row['RESERVATION']} {r.part_key.split('-')[0]} "
            f"lead={r.lead_time_days}d "
            f"SAP_date={fmt(r.net_available_date)} "
            f"TRUTH={fmt(r.constrained_available_date)} "
            f"binding={r.binding_constraint}"
        )

    parent = next(r for r in results if inputs.requirements.iloc[r.req_idx]["RESERVATION"] == "303826774")
    print("\n=== VERDICT for reservation 303826774 (part 81105197) ===")
    print(f"  SAP says available:   {fmt(parent.net_available_date)}")
    print(f"  Component truth:       06/17/2026 (latest open WO finish)")
    print(f"  + lead time:           {parent.lead_time_days} days")
    print(f"  TRUTHFUL available:    {fmt(parent.constrained_available_date)}")
    print(f"  Binding constraint:    {parent.binding_constraint}")


if __name__ == "__main__":
    main()
