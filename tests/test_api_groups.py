import json
import os
import socket
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

import httpx
from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from playground.agent import root_agent
from playground.agents.tool_selector import execute_api
from playground.tools.registry import API_GROUPS, ApiGroup


class ApiGroupTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.mcp = self.enterContext(
            patch("playground.tools.registry.McpToolset", autospec=True)
        ).return_value
        self.enterContext(
            patch.dict("playground.specialists.SPECIALIST_ENDPOINTS", {}, clear=True)
        )
        # ADK resolves and pins the IP before the mock transport sees the request.
        address = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        self.enterContext(patch("socket.getaddrinfo", return_value=[address]))
        client = httpx.AsyncClient
        self.enterContext(
            patch(
                "httpx.AsyncClient",
                side_effect=lambda **kwargs: client(
                    transport=httpx.MockTransport(self.respond), **kwargs
                ),
            )
        )
        self.runner = InMemoryRunner(agent=root_agent, app_name="playground")
        self.session = await self.runner.session_service.create_session(
            app_name="playground", user_id="test"
        )

    def respond(self, request):
        self.requests.append(request)
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.scheme, "https")
        self.assertEqual(request.headers["Host"], "dummyjson.com")
        if request.url.path == "/products/999":
            return httpx.Response(503, json={"error": "PRIVATE_ERROR"})
        return httpx.Response(200, json={"title": "SAMPLE_RESULT"})

    async def turn(self, text, command, route="products"):
        plan = {"intent": "test", "question": text, "route": route}
        if "operation" in command:
            command = {
                "operation": command["operation"],
                "parameters": {k: v for k, v in command.items() if k != "operation"},
            }
        replies = [json.dumps(plan), json.dumps(command), "Synthesized answer"]
        responses = [
            ModelResponse(
                choices=[{"message": {"role": "assistant", "content": value}}]
            )
            for value in replies
        ]
        with patch.object(
            LiteLLMClient, "acompletion", side_effect=responses
        ) as complete:
            events = [
                e
                async for e in self.runner.run_async(
                    user_id="test",
                    session_id=self.session.id,
                    new_message=types.Content(
                        role="user", parts=[types.Part(text=text)]
                    ),
                )
            ]
        self.assertEqual(complete.call_count, len(replies))
        planner, selector, _ = complete.call_args_list
        self.planner_prompt = planner.kwargs["messages"][0]["content"]
        self.selector_prompt = json.dumps(selector.kwargs["messages"])
        self.assertNotIn("SAMPLE_RESULT", self.selector_prompt)
        self.assertIn(text, self.selector_prompt)
        self.assertNotIn("search_products", self.planner_prompt)
        self.assertEqual(events[-1].author, "synthesizer")
        self.assertEqual(events[-2].author, "executor")
        result = events[-2].actions.state_delta["execution_result"]
        instruction = complete.call_args.kwargs["messages"][0]["content"]
        self.assertIn(text, instruction)
        self.assertIn(result, instruction)
        answer = "".join(p.text for p in events[-1].content.parts)
        self.assertIn("Synthesized answer", answer)
        return result

    async def test_reads_reach_synthesizer(self):
        for route, operation, params, path, query in (
            ("products", "list_products", {}, "/products", {"limit": "5"}),
            ("products", "get_product", {"id": 78}, "/products/78", {}),
            (
                "products",
                "search_products",
                {"q": "laptop", "limit": 2, "skip": 1},
                "/products/search",
                {"q": "laptop", "limit": "2", "skip": "1"},
            ),
            ("carts", "list_carts", {}, "/carts", {"limit": "5"}),
            ("carts", "get_cart", {"id": 1}, "/carts/1", {}),
            ("carts", "get_user_carts", {"user_id": 33}, "/carts/user/33", {}),
        ):
            with self.subTest(operation=operation):
                result = await self.turn(
                    f"look up {path}", {"operation": operation, **params}, route
                )
                self.assertEqual(json.loads(result), {"title": "SAMPLE_RESULT"})
                self.assertIn(operation, self.selector_prompt)
                other = "list_carts" if route == "products" else "list_products"
                self.assertNotIn(other, self.selector_prompt)
                self.assertEqual(self.requests[-1].url.path, path)
                self.assertEqual(dict(self.requests[-1].url.params), query)
        self.assertEqual(len(self.requests), 6)
        self.mcp.get_tools.assert_not_awaited()

    def learn_tool(self, name):
        tool = SimpleNamespace(
            name=name,
            description="Find Microsoft Learn content",
            raw_mcp_tool=SimpleNamespace(
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                }
            ),
            run_async=AsyncMock(),
        )
        self.mcp.get_tools.return_value = [tool, SimpleNamespace(name="delete_docs")]
        return tool

    async def test_learn_search(self):
        source = "https://learn.microsoft.com/azure/"
        for operation, response, expected in (
            (
                "microsoft_docs_search",
                {"structuredContent": {"url": source}},
                json.dumps({"url": source}),
            ),
            (
                "microsoft_code_sample_search",
                {"content": [{"type": "text", "text": source}]},
                source,
            ),
        ):
            tool = self.learn_tool(operation)
            tool.run_async.return_value = {**response, "_meta": "PRIVATE"}
            result = await self.turn(
                "Find Azure examples",
                {"operation": operation, "query": "Azure"},
                "microsoft_learn",
            )
            self.assertEqual(result, expected)
            self.assertIn("microsoft_learn", self.planner_prompt)
            self.assertNotIn(operation, self.planner_prompt)
            self.assertIn(operation, self.selector_prompt)
            self.assertNotIn("delete_docs", self.selector_prompt)
            tool.run_async.assert_awaited_once()
            self.assertEqual(
                tool.run_async.call_args.kwargs["args"], {"query": "Azure"}
            )
        self.assertEqual(self.mcp.close.await_count, 2)

    async def test_learn_rejects_invalid_calls_and_clarifies(self):
        tool = self.learn_tool("microsoft_code_sample_search")
        for command in (
            {"operation": "delete_docs", "query": "Azure"},
            {"operation": tool.name},
            {"operation": tool.name, "query": 42},
            {"operation": tool.name, "query": "Azure", "extra": True},
        ):
            result = await self.turn("Find samples", command, "microsoft_learn")
            self.assertIn("Could not complete", result)
        result = await self.turn(
            "Find samples", {"clarification": "Which SDK?"}, "microsoft_learn"
        )
        self.assertEqual(result, "Which SDK?")
        tool.run_async.assert_not_awaited()
        self.assertEqual(self.mcp.close.await_count, 5)

    async def test_learn_failure_is_isolated(self):
        tool = self.learn_tool("microsoft_docs_search")
        tool.run_async.return_value = {
            "isError": True,
            "content": [{"type": "text", "text": "PRIVATE"}],
        }
        result = await self.turn(
            "Find docs", {"operation": tool.name, "query": "Azure"}, "microsoft_learn"
        )
        self.assertIn("Could not complete", result)
        self.assertNotIn("PRIVATE", result)
        self.mcp.get_tools.side_effect = TimeoutError("PRIVATE")
        result = await execute_api(None, API_GROUPS["microsoft_learn"])
        self.assertIn("Could not complete", result)
        self.assertNotIn("PRIVATE", result)
        self.assertEqual(self.mcp.close.await_count, 2)
        result = await self.turn("List products", {"operation": "list_products"})
        self.assertIn("SAMPLE_RESULT", result)

    async def test_rejects_writes_and_invalid_lookups(self):
        for command in (
            {"operation": "delete_product", "id": 7},
            {"operation": "get_cart", "id": 1},
            {"operation": "get_product", "id": -1},
            {"operation": "get_product", "id": "7"},
            {"operation": "get_product"},
            {"operation": "list_products", "id": 7},
            {"operation": "list_products", "limit": 11},
            {"operation": "search_products", "q": ""},
        ):
            self.assertIn("Could not complete", await self.turn("invalid", command))
        self.assertFalse(self.requests)

    async def test_excludes_non_get_operations(self):
        catalog = ApiGroup(
            "Find vendors",
            Path(__file__).with_name("catalog.yaml"),
            "https://example.org",
        )
        async with catalog.load() as (_, operations):
            self.assertEqual(set(operations), {"list_vendors"})

    async def test_clarification(self):
        question = "Which cart ID?"
        self.assertEqual(
            await self.turn("show cart", {"clarification": question}, "carts"), question
        )
        self.assertFalse(self.requests)

    async def test_api_error(self):
        result = await self.turn("product 999", {"operation": "get_product", "id": 999})
        self.assertIn("Could not complete", result)
        self.assertNotIn("PRIVATE_ERROR", result)

    async def test_rejects_http_endpoints(self):
        for url in ("http://example.org", "http://localhost:8765/api/v1"):
            group = replace(API_GROUPS["products"], base_url=url)
            with self.assertRaises(ValueError):
                async with group.load():
                    self.fail("Accepted insecure endpoint")
        self.assertFalse(self.requests)
