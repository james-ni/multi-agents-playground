import json
import os
from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from google.adk.models.lite_llm import LiteLLMClient
from google.adk.runners import InMemoryRunner
from google.genai import types
from litellm import ModelResponse

from playground.agent import root_agent
from playground.agents.meeting_time_finder import find_meeting_time


class MeetingTimeTest(TestCase):
    def setUp(self):
        clock = patch("playground.agents.meeting_time_finder.datetime", wraps=datetime)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)

    def test_dst_gap_between_us_and_uk_changes_overlap(self):
        for day, start in [("2026-03-06", "14:00"), ("2026-03-09", "13:00")]:
            london, new_york = find_meeting_time(
                "Europe/London", "America/New_York", day
            )["windows"]
            self.assertEqual(london["start"], f"{day}T{start}+00:00")
            self.assertIn("T09:00", new_york["start"])

    def test_date_line(self):
        first, second = find_meeting_time(
            "Pacific/Kiritimati", "Pacific/Honolulu", "2026-01-06"
        )["windows"]
        self.assertEqual(first["start"], "2026-01-06T09:00+14:00")
        self.assertEqual(second["start"], "2026-01-05T09:00-10:00")
        self.assertIn(
            "message",
            find_meeting_time("Pacific/Kiritimati", "Pacific/Honolulu", "2026-01-05"),
        )

    def test_no_overlap_or_weekend(self):
        self.assertIn(
            "message", find_meeting_time("Australia/Melbourne", "Europe/London")
        )
        self.assertIn(
            "message",
            find_meeting_time("Australia/Sydney", "Australia/Melbourne", "2026-01-03"),
        )

    def test_elapsed_minutes_and_weekend_rollover(self):
        self.clock.now.return_value = datetime(2026, 1, 2, 13, 25, 5, tzinfo=UTC)
        self.assertEqual(
            find_meeting_time("UTC", "Europe/London", "today")["windows"][0]["start"],
            "2026-01-02T13:26+00:00",
        )
        self.clock.now.return_value = datetime(2026, 1, 2, 17, tzinfo=UTC)
        self.assertEqual(
            find_meeting_time("UTC", "Europe/London")["windows"][0]["start"],
            "2026-01-05T09:00+00:00",
        )

    def test_invalid_inputs(self):
        self.assertIn("error", find_meeting_time("Invalid/City", "UTC"))
        self.assertIn("error", find_meeting_time("UTC", "Europe/London", "2026-02-30"))


class InternalRouteTest(IsolatedAsyncioTestCase):
    @patch.dict("playground.specialists.SPECIALIST_ENDPOINTS", {}, clear=True)
    async def test_in_process_with_no_remote_agents(self):
        runner = InMemoryRunner(agent=root_agent, app_name="playground")
        session = await runner.session_service.create_session(
            app_name="playground", user_id="test"
        )
        plan = {
            "route": "meeting_time_finder",
            "intent": "meeting",
            "question": "When can Melbourne and Singapore meet?",
        }
        result = "Melbourne 12:00–17:00, Singapore 09:00–14:00"
        responses = [
            ModelResponse(choices=[{"message": {"role": "assistant", "content": text}}])
            for text in (json.dumps(plan), result, result)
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
                        role="user", parts=[types.Part(text="And Singapore?")]
                    ),
                )
            ]
        self.assertEqual(
            [e.author for e in events[-3:]],
            ["meeting_time_finder", "executor", "synthesizer"],
        )
        self.assertIn(
            plan["question"],
            complete.call_args_list[1].kwargs["messages"][0]["content"],
        )
        self.assertEqual(events[-2].actions.state_delta["execution_result"], result)
        self.assertIn(result, complete.call_args.kwargs["messages"][0]["content"])
