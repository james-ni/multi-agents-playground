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


class AccountTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.account = {
            "id": 7,
            "name": "PRIVATE_ACCOUNT",
            "currency": "AUD",
            "opening_date": "2026-01-01",
            "opening_balance_cents": 12345,
        }
        self.requests = []
        self.enterContext(
            patch.dict("playground.specialists.SPECIALIST_ENDPOINTS", {}, clear=True)
        )
        self.enterContext(
            patch.dict(os.environ, ACCOUNT_API_BASE_URL="http://127.0.0.1:8765/api/v1")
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
        path = request.url.path
        if path == "/api/v1/catalog":
            self.assertEqual(dict(request.url.params), {"name": "Test", "limit": "2"})
            return httpx.Response(200, json=[{"vendor": "Test"}])
        if path == "/api/v1/products":
            return httpx.Response(503, json={"error": "PRIVATE_ERROR"})
        if path == "/api/v1/accounts/balances":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"account_id": 7, "currency": "AUD", "balance_cents": 987654}
                    ]
                },
            )
        if path == "/api/v1/accounts":
            return httpx.Response(200, json={"accounts": [self.account]})
        self.assertEqual(path, "/api/v1/accounts/7")
        return httpx.Response(200, json=self.account)

    async def turn(self, text, command, route="accounts"):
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
        self.assertNotIn("PRIVATE_ACCOUNT", self.selector_prompt)
        self.assertIn(text, self.selector_prompt)
        self.assertNotIn("get_account_balances", self.planner_prompt)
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
        self.assertIn(
            "PRIVATE_ACCOUNT",
            await self.turn("list accounts", {"operation": "list_accounts"}),
        )
        self.assertIn(
            "123.45",
            await self.turn("get account 7", {"operation": "get_account", "id": 7}),
        )
        self.assertIn(
            "9,876.54",
            await self.turn("balances", {"operation": "get_account_balances"}),
        )

    async def test_rejects_writes_and_invalid_lookups(self):
        for command in (
            {"operation": "create_account", "name": "Savings"},
            {"operation": "update_account", "id": 7},
            {"operation": "delete_account", "id": 7},
            {"operation": "get_account", "id": -1},
            {"operation": "get_account", "id": "7"},
            {"operation": "get_account"},
            {"operation": "list_accounts", "id": 7},
        ):
            self.assertIn("Could not complete", await self.turn("invalid", command))
        self.assertFalse(self.requests)

    async def test_group_isolation_and_default_json(self):
        catalog = ApiGroup(
            "Find vendors and products",
            Path(__file__).with_name("catalog.yaml"),
            "ACCOUNT_API_BASE_URL",
        )
        self.enterContext(patch.dict(API_GROUPS, catalog=catalog))
        await self.turn("list accounts", {"operation": "list_accounts"})
        self.assertIn(catalog.description, self.planner_prompt)
        self.assertNotIn("list_products", self.planner_prompt)
        self.assertNotIn("list_products", self.selector_prompt)
        self.assertIn("get_account_balances", self.selector_prompt)

        result = await self.turn(
            "two vendors",
            {"operation": "list_accounts", "limit": 2, "name": "Test"},
            "catalog",
        )
        self.assertEqual(json.loads(result), [{"vendor": "Test"}])
        self.assertIn("list_products", self.selector_prompt)
        self.assertNotIn("get_account_balances", self.selector_prompt)
        self.assertNotIn("add_vendor", self.selector_prompt)
        for command in (
            {"operation": "add_vendor"},
            {"operation": "get_account", "id": 7},
            {"operation": "list_accounts", "limit": 11},
        ):
            self.assertIn(
                "Could not complete", await self.turn("invalid", command, "catalog")
            )
        self.assertEqual(len(self.requests), 2)
        result = await self.turn("products", {"operation": "list_products"}, "catalog")
        self.assertIn("Could not complete", result)
        self.assertNotIn("PRIVATE_ERROR", result)

    async def test_local_filters_and_clarification(self):
        result = await self.turn(
            "filtered balances", {"operation": "get_account_balances", "name": "other"}
        )
        self.assertEqual(result, "No matching balance found.")
        self.assertIn("Exact account name", self.selector_prompt)
        self.assertFalse(any(request.url.query for request in self.requests))
        question = "Which account ID?"
        self.assertEqual(
            await self.turn("show account", {"clarification": question}), question
        )
        self.assertEqual(len(self.requests), 2)

    async def test_rejects_insecure_remote_endpoint(self):
        with (
            patch.dict(os.environ, ACCOUNT_API_BASE_URL="http://example.org/api/v1"),
            self.assertRaises(ValueError),
        ):
            await API_GROUPS["accounts"].load()
        self.assertFalse(self.requests)

    async def test_mismatched_account_is_not_returned(self):
        self.account["id"] = 8
        result = await self.turn("account 7", {"operation": "get_account", "id": 7})
        self.assertIn("Could not complete", result)
        self.assertNotIn("PRIVATE_ACCOUNT", result)
