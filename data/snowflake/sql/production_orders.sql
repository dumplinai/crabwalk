WITH hdr AS (
    SELECT
        PRDT.DATA_SRC_CD,
        MASTER.PRDT_CD || '-' || MASTER.DATA_SRC_CD || '-' || MASTER.PLNT_CD AS PART_KEY,
        PRDT.PRDTN_ORDR_NUM,
        MASTER.PRDT_CD AS Material,
        MASTER.PLANR_CD,
        DATEADD(day, -3, PRDT.STRT_DT) AS PULL_DATE,
        DATEADD(day, -5, PRDT.STRT_DT) AS ARRIVAL_DATE,
        PRDT.MRP_CTRLR,
        PRDT.PRDTN_VER,
        PRDT.NAME_OF_MRP_CTRLR,
        PRDT.INDV_STS,
        TYP.PRDTN_ORDR_TYP_CD,
        TYP.PRDTN_ORDR_TYP_DESCR,
        USER.FULL_NAME,
        USER.MGR_FULL_NAME,
        PRDT.PRDTN_ORDR_CRTD_BY_USERNAME,
        cal.clndr_dt AS Creation_Date,
        PRDT.ACTL_RLS_DTM,
        PRDT.STRT_DT,
        PRDT.SCHDD_STRT_DTM,
prdt.schdd_rls_dtm,
        PRDT.FNSH_DT,
        MASTER.PLNT_CD,
        MASTER.PRDT_CD,
        MASTER.PRDT_DESCR,
        PRDT.STORG_LCTN,
        PRDT.TOT_ORDR_QTY,
        PRDT.SCRAP_QTY,
        PRDT.ACTL_STRT_DTM,
        PRDT.ACTL_FNSH_DTM,
        prdt.actl_dlvry_dt,
        PRDT.ORDR_CTGRY,
        PRDT.TECH_CMPLN_DTM,
        PRDT.Confirmed_ORDR_FNSH_DT,
        PRDT.NUM_OF_RESERVATION
    FROM DA_SCM_PROD.SCM_GLBL_DM.FCT_PRDTN_ORDR PRDT
    LEFT JOIN DA_SCM_PROD.SCM_GLBL_DM.DIM_PRDT_PLNT MASTER
        ON PRDT.PRDT_PLNT_KEY = MASTER.PRDT_PLNT_KEY
    LEFT JOIN DA_SCM_PROD.SCM_GLBL_DM.DIM_PRDTN_ORDR_TYP TYP
        ON TYP.PRDTN_ORDR_TYP_KEY = PRDT.PRDTN_ORDR_TYP_KEY
    LEFT JOIN DA_SCM_PROD.SCM_SCR_DM.DIM_USER USER
        ON USER.EMP_NUM = PRDT.PRDTN_ORDR_CRTD_BY_USERNAME
    LEFT JOIN DA_SCM_PROD.SCM_GLBL_DM.DIM_FISCL_CLNDR cal
        ON PRDT.ORDR_CRTN_DT_KEY = cal.CLNDR_DT_KEY
    WHERE
        TYP.PRDTN_ORDR_TYP_CD IN ('XP01', 'XP06')
        AND TO_DATE(PRDT.STRT_DT) >= '2025-01-01'
        AND MASTER.PLNT_CD = '3100'
        AND PRDT.DATA_SRC_CD = 'SAP_EPR'
        AND prdt.deletion_flg IS NULL
),

last_exec AS (
    SELECT
        oprt.PRDTN_ORDR_NUM,
        CASE WHEN oprt.execution_dt_key = -2 THEN NULL ELSE oprt.opn_shrt_txt END AS last_completed_operation,
        CASE WHEN oprt.execution_dt_key = -2 THEN NULL ELSE oprt.actvy_num END AS last_actvy_num,
        CASE
            WHEN oprt.execution_dt_key = -2 THEN NULL
            WHEN cal_exec.clndr_dt IS NULL THEN NULL
            ELSE TIMESTAMP_NTZ_FROM_PARTS(cal_exec.clndr_dt, oprt.execution_tm)
        END AS execution_ts
    FROM DA_SCM_PROD.SCM_GLBL_DM.FCT_PRDTN_ORDR_ACTVY oprt
    LEFT JOIN DA_SCM_PROD.SCM_GLBL_DM.DIM_FISCL_CLNDR cal_exec
        ON oprt.execution_dt_key = cal_exec.CLNDR_DT_KEY
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY oprt.PRDTN_ORDR_NUM
        ORDER BY
            CASE WHEN oprt.execution_dt_key = -2 THEN 1 ELSE 0 END,
            CASE
                WHEN oprt.execution_dt_key = -2 THEN NULL
                ELSE TIMESTAMP_NTZ_FROM_PARTS(cal_exec.clndr_dt, oprt.execution_tm)
            END DESC NULLS LAST,
            oprt.actvy_num ASC
    ) = 1
),

second_by_actvy AS (
    SELECT
        oprt.PRDTN_ORDR_NUM,
        oprt.actvy_num AS second_op_actvy_num,
        oprt.opn_shrt_txt AS second_op_shrt_txt,
        CASE
            WHEN oprt.execution_dt_key = -2 THEN NULL
            WHEN cal_exec.clndr_dt IS NULL THEN NULL
            ELSE TIMESTAMP_NTZ_FROM_PARTS(cal_exec.clndr_dt, oprt.execution_tm)
        END AS second_op_execution_ts
    FROM DA_SCM_PROD.SCM_GLBL_DM.FCT_PRDTN_ORDR_ACTVY oprt
    LEFT JOIN DA_SCM_PROD.SCM_GLBL_DM.DIM_FISCL_CLNDR cal_exec
        ON oprt.execution_dt_key = cal_exec.CLNDR_DT_KEY
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY oprt.PRDTN_ORDR_NUM
        ORDER BY oprt.actvy_num ASC
    ) = 2
)

SELECT
    h.*,
    le.last_completed_operation AS "Last Completed Operation",
    le.last_actvy_num AS actvy_num,
    le.execution_ts,
    s.second_op_actvy_num,
    s.second_op_shrt_txt,
    s.second_op_execution_ts
FROM hdr h
LEFT JOIN last_exec le
    ON h.PRDTN_ORDR_NUM = le.PRDTN_ORDR_NUM
LEFT JOIN second_by_actvy s
    ON h.PRDTN_ORDR_NUM = s.PRDTN_ORDR_NUM

