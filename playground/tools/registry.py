import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import jsonschema
import yaml
from google.adk.tools.openapi_tool import OpenAPIToolset

from . import accounts


@dataclass(frozen=True)
class ApiGroup:
    description: str
    spec_path: Path
    url_env: str
    local_filters: dict = field(default_factory=dict)
    format_result: Callable | None = None

    async def load(self):
        spec = yaml.safe_load(self.spec_path.read_text())
        url = os.getenv(self.url_env, spec["servers"][0]["url"]).rstrip("/")
        local = bool(
            re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):[0-9]+/api/v1", url)
        )
        if not local and not url.startswith("https://"):
            raise ValueError("Remote APIs require HTTPS")
        spec["servers"] = [{"url": url}]
        toolset = OpenAPIToolset(
            spec_dict=spec,
            preserve_property_names=True,
            allow_private_network_access=local,
            httpx_client_factory=lambda: httpx.AsyncClient(timeout=8, trust_env=False),
        )
        tools = {}
        operations = {}
        for tool in await toolset.get_tools():
            if tool.endpoint.method != "get":
                continue
            if tool.endpoint.base_url != url or tool.name in tools:
                raise ValueError("Unexpected endpoint or ambiguous operation")
            schema = tool._get_declaration().parameters_json_schema
            if schema is None:
                raise ValueError("Missing operation parameter schema")
            schema["additionalProperties"] = False
            schema["properties"].update(self.local_filters.get(tool.name, {}))
            tools[tool.name] = tool
            operations[tool.name] = {
                "description": tool.description,
                "parameters": schema,
            }
        return tools, operations

    async def execute(self, tools, operations, selection):
        if selection.get("clarification"):
            return selection["clarification"]
        operation = selection["operation"]
        params = selection["parameters"]
        jsonschema.validate(params, operations[operation]["parameters"])

        async def call(name, /, **args):
            data = await tools[name].run_async(args=args, tool_context=None)
            if isinstance(data, dict) and "error" in data:
                raise ValueError("API request failed")
            return data

        filters = self.local_filters.get(operation, {})
        data = await call(
            operation, **{k: v for k, v in params.items() if k not in filters}
        )
        if self.format_result:
            return await self.format_result(operation, params, data, call)
        return json.dumps(data, ensure_ascii=False)


API_GROUPS = {
    "accounts": ApiGroup(
        description="Look up Money Pilot financial accounts, opening details and current balances.",
        spec_path=Path(__file__).with_name("accounts.yaml"),
        url_env="ACCOUNT_API_BASE_URL",
        local_filters=accounts.LOCAL_FILTERS,
        format_result=accounts.format_result,
    ),
}
