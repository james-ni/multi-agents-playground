import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

import httpx
import yaml
from google.adk.tools.openapi_tool import OpenAPIToolset
from pydantic import BaseModel, ConfigDict, PositiveInt


class AccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal[
        "list_accounts",
        "get_account_balances",
        "get_account",
    ]
    id: PositiveInt | None = None
    name: str | None = None


def account_tools():
    spec = yaml.safe_load(Path(__file__).with_name("accounts.yaml").read_text())
    server = spec["servers"][0]
    url = os.getenv("ACCOUNT_API_BASE_URL", server["url"]).rstrip("/")
    local = bool(re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):[0-9]+/api/v1", url))
    if not local and not url.startswith("https://"):
        raise ValueError("Remote Money Pilot requires HTTPS")
    server["url"] = url
    return OpenAPIToolset(
        spec_dict=spec,
        preserve_property_names=True,
        allow_private_network_access=local,
        httpx_client_factory=lambda: httpx.AsyncClient(timeout=8, trust_env=False),
    )


async def call(tools, operation, **args):
    tool = tools.get_tool(operation)
    data = await tool.run_async(args=args, tool_context=None)
    if not isinstance(data, dict) or "error" in data:
        raise ValueError("Money Pilot request failed")
    return data


def amount(cents):
    return f"{Decimal(cents) / 100:,.2f}"


def account_line(account):
    return (
        f"#{account['id']} {account['name']} — opened {account['opening_date']} "
        f"with {account['currency']} {amount(account['opening_balance_cents'])}"
    )


async def handle_request(plan):
    operation = plan.get("operation")
    req = AccountRequest(operation=operation, **(plan.get("parameters") or {}))
    tools = account_tools()
    if req.operation == "list_accounts":
        accounts = (await call(tools, req.operation))["accounts"]
        return "\n\n".join(map(account_line, accounts)) or "No accounts found."
    if req.operation == "get_account_balances":
        rows = (await call(tools, req.operation))["balances"]
        accounts = (await call(tools, "list_accounts"))["accounts"]
        names = {a["id"]: a["name"] for a in accounts}
        lines = []
        for row in rows:
            key = row["account_id"]
            name = names.get(key, "")
            if req.id is not None and req.id != key:
                continue
            if req.name and req.name.casefold() != name.casefold():
                continue
            lines.append(
                f"#{key} {name} — {row['currency']} {amount(row['balance_cents'])}"
            )
        return "\n\n".join(lines) or "No matching balance found."

    if not req.id:
        return "Please provide the account ID."
    account = await call(tools, "get_account", id=req.id)
    if account["id"] != req.id:
        raise ValueError("Account mismatch")
    return account_line(account)


async def execute_account(plan):
    try:
        return await handle_request(plan)
    except httpx.HTTPError, ValueError, KeyError, TypeError:
        return "Could not complete the account lookup. Check the details and Money Pilot connection."
