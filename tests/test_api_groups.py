import json
import os
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

import httpx
from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from playground.agent import root_agent
from playground.tools.registry import API_GROUPS, ApiGroup


class ApiGroupTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.enterContext(
            patch.dict("playground.specialists.SPECIALIST_ENDPOINTS", {}, clear=True)
        )
        self.enterContext(
            patch.dict(os.environ, DUMMYJSON_API_BASE_URL="http://127.0.0.1:8765/api/v1")
        )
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
        self.assertEqual(request.url.host, "127.0.0.1")
        if request.url.path == "/api/v1/products/999":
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
                "products", "search_products", {"q": "laptop", "limit": 2, "skip": 1},
                "/products/search", {"q": "laptop", "limit": "2", "skip": "1"},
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
                self.assertEqual(self.requests[-1].url.path, "/api/v1" + path)
                self.assertEqual(dict(self.requests[-1].url.params), query)
        self.assertEqual(len(self.requests), 6)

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
            "Find vendors", Path(__file__).with_name("catalog.yaml"), "CATALOG_URL"
        )
        _, operations = await catalog.load()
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

    async def test_rejects_insecure_remote_endpoint(self):
        with (
            patch.dict(os.environ, DUMMYJSON_API_BASE_URL="http://example.org"),
            self.assertRaises(ValueError),
        ):
            await API_GROUPS["products"].load()
        self.assertFalse(self.requests)
