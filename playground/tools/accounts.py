from decimal import Decimal

LOCAL_FILTERS = {
    "get_account_balances": {
        "id": {"type": "integer", "minimum": 1},
        "name": {"type": "string", "minLength": 1, "description": "Exact account name"},
    }
}


def amount(cents):
    return f"{Decimal(cents) / 100:,.2f}"


def account_line(account):
    return (
        f"#{account['id']} {account['name']} — opened {account['opening_date']} "
        f"with {account['currency']} {amount(account['opening_balance_cents'])}"
    )


async def format_result(operation, params, data, call):
    if operation == "list_accounts":
        return "\n\n".join(map(account_line, data["accounts"])) or "No accounts found."
    if operation == "get_account":
        if data["id"] != params["id"]:
            raise ValueError("Account mismatch")
        return account_line(data)

    if operation != "get_account_balances":
        raise ValueError("Unsupported account result")
    accounts = (await call("list_accounts"))["accounts"]
    names = {a["id"]: a["name"] for a in accounts}
    lines = []
    for row in data["balances"]:
        key = row["account_id"]
        name = names.get(key, "")
        if "id" in params and params["id"] != key:
            continue
        if "name" in params and params["name"].casefold() != name.casefold():
            continue
        lines.append(
            f"#{key} {name} — {row['currency']} {amount(row['balance_cents'])}"
        )
    return "\n\n".join(lines) or "No matching balance found."
