import json
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

import httpx
from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from playground.agent import root_agent
from playground.tools.accounts import account_tools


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

    async def turn(self, text, command):
        plan = {
            "intent": "test",
            "question": text,
            "route": "money_pilot",
            "operation": command["operation"],
            "parameters": {k: v for k, v in command.items() if k != "operation"},
        }
        replies = [json.dumps(plan), "Synthesized answer"]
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
        tools = await account_tools().get_tools()
        self.assertEqual(
            {t.name for t in tools},
            {
                "list_accounts",
                "get_account",
                "get_account_balances",
            },
        )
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
        ):
            self.assertIn("Could not complete", await self.turn("invalid", command))
        self.assertFalse(self.requests)
