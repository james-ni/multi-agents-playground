import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import yaml
from google.adk.tools.mcp_tool.mcp_toolset import (
    McpToolset,
    StreamableHTTPConnectionParams,
)
from google.adk.tools.openapi_tool import OpenAPIToolset


@dataclass(frozen=True)
class ApiGroup:
    description: str
    spec_path: Path
    base_url: str

    @asynccontextmanager
    async def load(self):
        spec = yaml.safe_load(self.spec_path.read_text())
        url = self.base_url.rstrip("/")
        if not url.startswith("https://"):
            raise ValueError("Remote APIs require HTTPS")
        spec["servers"] = [{"url": url}]
        toolset = OpenAPIToolset(
            spec_dict=spec,
            preserve_property_names=True,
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
            tools[tool.name] = tool
            operations[tool.name] = {
                "description": tool.description,
                "parameters": schema,
            }
        yield tools, operations

    async def execute(self, tool, params, context):
        schema = tool._get_declaration().parameters_json_schema
        args = {
            name: prop["default"]
            for name, prop in schema["properties"].items()
            if "default" in prop
        }
        data = await tool.run_async(args=args | params, tool_context=context)
        if isinstance(data, dict) and "error" in data:
            raise ValueError("API request failed")
        return json.dumps(data, ensure_ascii=False)


@dataclass(frozen=True)
class McpGroup:
    description: str
    url: str
    allowed_tools: tuple[str, ...]

    @asynccontextmanager
    async def load(self):
        if not self.url.startswith("https://"):
            raise ValueError("MCP servers require HTTPS")
        toolset = McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url=self.url, timeout=10, sse_read_timeout=20
            ),
        )
        try:
            tools = {}
            operations = {}
            for tool in await toolset.get_tools():
                if tool.name not in self.allowed_tools:
                    continue
                if tool.name in tools:
                    raise ValueError("Ambiguous MCP tool")
                schema = dict(tool.raw_mcp_tool.input_schema)
                schema.setdefault("additionalProperties", False)
                tools[tool.name] = tool
                operations[tool.name] = {
                    "description": tool.description,
                    "parameters": schema,
                }
            yield tools, operations
        finally:
            await toolset.close()

    async def execute(self, tool, params, context):
        result = await tool.run_async(args=params, tool_context=context)
        if result.get("isError") or "error" in result:
            raise ValueError("MCP lookup failed")
        if result.get("structuredContent") is not None:
            return json.dumps(result["structuredContent"], ensure_ascii=False)
        return "\n".join(
            item["text"] for item in result["content"] if item["type"] == "text"
        )


DUMMYJSON_BASE_URL = "https://dummyjson.com"

API_GROUPS = {
    "microsoft_learn": McpGroup(
        description=(
            "Search Microsoft Learn for official Microsoft and Azure documentation "
            "and code samples, or read a Microsoft Learn documentation URL."
        ),
        url="https://learn.microsoft.com/api/mcp",
        allowed_tools=(
            "microsoft_docs_search",
            "microsoft_docs_fetch",
            "microsoft_code_sample_search",
        ),
    ),
    "products": ApiGroup(
        description="List or search DummyJSON products and look up product details by ID.",
        spec_path=Path(__file__).with_name("products.yaml"),
        base_url=DUMMYJSON_BASE_URL,
    ),
    "carts": ApiGroup(
        description="Look up DummyJSON shopping carts, their items and totals by cart or user ID, or list carts.",
        spec_path=Path(__file__).with_name("carts.yaml"),
        base_url=DUMMYJSON_BASE_URL,
    ),
}
