"""Snowflake connector session using the native Python driver."""

from __future__ import annotations

import os
import subprocess
from typing import Any

import snowflake.connector

SNOWFLAKE_ACCOUNT = "qp45834"
SNOWFLAKE_HOST = "qp45834.us-east-2.privatelink.snowflakecomputing.com"
SNOWFLAKE_WAREHOUSE = "DA_SCM_PR0269_RPT_PROD_WH"
SNOWFLAKE_DATABASE = "DA_SCM_PROD"
SNOWFLAKE_SCHEMA = "SCM_GLBL_DM"
SNOWFLAKE_ROLE = "APL_UDP_SNNSF_PROD_DA_SCM_REPORT_ROLE"
SNOWFLAKE_AUTHENTICATOR = "externalbrowser"


def _get_user_email() -> str:
    """Resolve Snowflake user: MAPS2_SF_USER env var, then Windows UPN."""
    override = os.environ.get("MAPS2_SF_USER", "").strip()
    if override:
        return override.upper()

    for env_name in ("SNOWFLAKE_USER", "SF_USER"):
        value = os.environ.get(env_name, "").strip()
        if value:
            return value.upper()

    try:
        result = subprocess.run(
            ["whoami", "/upn"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        upn = result.stdout.strip()
        if upn:
            return upn.upper()
    except (OSError, subprocess.SubprocessError):
        pass

    raise RuntimeError(
        "Could not resolve Snowflake user. Set MAPS2_SF_USER or run on Windows with whoami /upn."
    )


def get_user_email() -> str:
    return _get_user_email()


def connect(**overrides: Any):
    """Open a Snowflake session (SSO/externalbrowser, MAPS2-style)."""
    params = {
        "account": os.environ.get("SNOWFLAKE_ACCOUNT", SNOWFLAKE_ACCOUNT),
        "host": os.environ.get("SNOWFLAKE_HOST", SNOWFLAKE_HOST),
        "user": _get_user_email(),
        "authenticator": os.environ.get("SNOWFLAKE_AUTHENTICATOR", SNOWFLAKE_AUTHENTICATOR),
        "warehouse": os.environ.get("SNOWFLAKE_WAREHOUSE", SNOWFLAKE_WAREHOUSE),
        "database": os.environ.get("SNOWFLAKE_DATABASE", SNOWFLAKE_DATABASE),
        "schema": os.environ.get("SNOWFLAKE_SCHEMA", SNOWFLAKE_SCHEMA),
        "role": os.environ.get("SNOWFLAKE_ROLE", SNOWFLAKE_ROLE),
        "client_store_temporary_credential": True,
    }
    params.update(overrides)
    return snowflake.connector.connect(**params)
