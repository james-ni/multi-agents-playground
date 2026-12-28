import asyncio
import json
import os
import socket
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
import httpx
import uvicorn
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from currency_adviser.agent import root_agent as currency
from playground.agent import root_agent
from playground.specialists import SPECIALIST_ENDPOINTS, discover
from weather_adviser.agent import root_agent as weather


class DiscoveryTest(IsolatedAsyncioTestCase):
    async def test_weather_a2a(self):
        await self.check_remote(
            weather, "Will it rain in Sydney tomorrow?", "Bring an umbrella in Sydney."
        )

    async def test_currency_a2a(self):
        await self.check_remote(
            currency, "Convert 500 AUD to JPY", "500 AUD is 52750 JPY."
        )

    async def check_remote(self, adviser, question, advice):
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
        app = to_a2a(adviser, host=host, port=port)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started and not task.done():
                    await asyncio.sleep(0.01)
            runner = InMemoryRunner(agent=root_agent, app_name="playground")
            session = await runner.session_service.create_session(
                app_name="playground", user_id="test"
            )
            plan = {
                "intent": "query",
                "route": adviser.name,
                "question": question,
            }
            responses = [
                ModelResponse(
                    choices=[{"message": {"role": "assistant", "content": text}}]
                )
                for text in (json.dumps(plan), advice, advice)
            ]
            with (
                patch.dict(
                    SPECIALIST_ENDPOINTS,
                    {adviser.name: f"http://{host}:{port}"},
                    clear=True,
                ),
                patch.object(
                    LiteLLMClient, "acompletion", side_effect=responses
                ) as complete,
            ):
                events = [
                    event
                    async for event in runner.run_async(
                        user_id="test",
                        session_id=session.id,
                        new_message=types.Content(
                            role="user", parts=[types.Part(text="And that one?")]
                        ),
                    )
                ]
            self.assertEqual(events[-2].actions.state_delta["execution_result"], advice)
            self.assertIn(
                adviser.description,
                complete.call_args_list[0].kwargs["messages"][0]["content"],
            )
            self.assertIn(question, str(complete.call_args_list[1].kwargs["messages"]))
            self.assertIn(advice, complete.call_args.kwargs["messages"][0]["content"])
        finally:
            server.should_exit = True
            await task

    async def test_isolation_and_refresh(self):
        ctx = SimpleNamespace(state={})
        description = "First description"

        async def get(url):
            endpoint = url.split("/.well-known")[0]
            name = (
                "weather_adviser" if endpoint.endswith(":8001") else "currency_adviser"
            )
            if name == "currency_adviser" and description is None:
                raise httpx.ConnectError("offline")
            return httpx.Response(
                200,
                request=httpx.Request("GET", url),
                json={
                    "name": name,
                    "description": description or "Weather",
                    "supportedInterfaces": [
                        {
                            "url": endpoint,
                            "protocolBinding": "JSONRPC",
                            "protocolVersion": "1.0",
                        }
                    ],
                },
            )

        with patch.object(httpx.AsyncClient, "get", side_effect=get):
            await discover(ctx)
            self.assertEqual(
                ctx.state["temp:cards"]["currency_adviser"]["description"], description
            )
            description = None
            await discover(ctx)
            self.assertIsNone(ctx.state["temp:cards"]["currency_adviser"])
            self.assertTrue(ctx.state["temp:cards"]["weather_adviser"])
            description = "Updated description"
            await discover(ctx)
            self.assertEqual(
                ctx.state["temp:cards"]["currency_adviser"]["description"], description
            )

    async def test_reject_mismatched_cards(self):
        card = {
            "name": "currency_adviser",
            "description": "Wrong endpoint",
            "supportedInterfaces": [
                {"url": "http://127.0.0.1:8001", "protocolBinding": "JSONRPC"}
            ],
        }
        response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.org"), json=card
        )
        ctx = SimpleNamespace(state={})
        with patch.object(httpx.AsyncClient, "get", return_value=response):
            await discover(ctx)
        self.assertFalse(any(ctx.state["temp:cards"].values()))
