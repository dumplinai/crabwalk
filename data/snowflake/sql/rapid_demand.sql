SELECT *
FROM (
    SELECT
        *,
        TRY_TO_DATE("RequestedDate", 'MMDDYYYY') AS RequestDate_Formatted,
        TRY_TO_DATE("AvailableDate", 'MMDDYYYY') AS AvailableDate_Formatted
    FROM DA_SCM_PROD.SCM_GLBL_RPT.SP_TOTALDEMAND_VIEW
    WHERE ETL_IS_CURRENT = 'Y'
      AND ETL_IS_ACTIVE = 'Y'
      AND "PartSite" IN ('3100', '6000')
)
WHERE RequestDate_Formatted IS NULL
   OR RequestDate_Formatted <= DATE '2027-12-31'
