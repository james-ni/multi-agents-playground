import json
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from playground.agent import root_agent


class WorkflowTest(IsolatedAsyncioTestCase):
    @patch.dict("playground.specialists.SPECIALIST_ENDPOINTS", {}, clear=True)
    async def test_plan_is_replaced_each_turn(self):
        runner = InMemoryRunner(agent=root_agent, app_name="playground")
        session = await runner.session_service.create_session(
            app_name="playground",
            user_id="test",
            state={"execution_result": "old forecast"},
        )
        for question, answer in [
            ("What is the capital city of China?", "Beijing"),
            ("Who is the 46th president of the USA?", "Joe Biden"),
        ]:
            plan = {
                "intent": "factual_question",
                "route": "direct_knowledge",
                "question": question,
            }
            responses = [
                ModelResponse(
                    choices=[{"message": {"role": "assistant", "content": text}}],
                    usage={
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                )
                for text in (json.dumps(plan), answer)
            ]
            with patch.object(
                LiteLLMClient, "acompletion", side_effect=responses
            ) as complete:
                events = [
                    event
                    async for event in runner.run_async(
                        user_id="test",
                        session_id=session.id,
                        new_message=types.Content(
                            role="user", parts=[types.Part(text=question)]
                        ),
                    )
                ]

            self.assertEqual(
                [e.author for e in events[-3:]], ["planner", "executor", "synthesizer"]
            )
            self.assertEqual(events[-3].actions.state_delta["plan"], plan)
            self.assertEqual(events[-2].actions.state_delta["execution_result"], "")
            self.assertEqual(events[-1].content.parts[0].text, answer)
            planner, synthesizer = complete.call_args_list
            for call in (planner, synthesizer):
                self.assertEqual(call.kwargs["model"], "deepseek/deepseek-flash")
            self.assertEqual(planner.kwargs["response_format"], {"type": "json_object"})
            self.assertIn(question, synthesizer.kwargs["messages"][0]["content"])
