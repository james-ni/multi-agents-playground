from a2a.client.card_resolver import parse_agent_card
from google.adk.a2a.agent import RemoteA2aAgent
from google.adk.agents import BaseAgent
from google.adk.events import Event, EventActions
from google.genai import types

from ..specialists import INTERNAL_SPECIALISTS
from ..tools.registry import API_GROUPS
from .tool_selector import execute_api, tool_selector


def specialist_request(ctx, agent_name, convert):
    question = ctx.session.state["plan"]["question"]
    part = convert(types.Part(text=question))
    return (part if isinstance(part, list) else [part]), None


class Executor(BaseAgent):
    async def _run_async_impl(self, ctx):
        plan = ctx.session.state["plan"]
        route = plan["route"]
        agent = INTERNAL_SPECIALISTS.get(route)
        card = ctx.session.state["temp:cards"].get(route)
        if card:
            agent = RemoteA2aAgent(
                name=route,
                agent_card=parse_agent_card(card),
                context_builder=specialist_request,
                timeout=45,
            )

        result = ""
        if route in API_GROUPS:
            result = await execute_api(ctx, API_GROUPS[route])
        elif agent:
            try:
                async for event in agent.run_async(ctx):
                    if event.error_code:
                        result = ""
                        break
                    if event.is_final_response() and event.content:
                        result = (
                            "".join(
                                p.text
                                for p in event.content.parts
                                if p.text and not p.thought
                            )
                            or result
                        )
                    if not card:
                        yield event
            finally:
                if card:
                    await agent.cleanup()
        if route not in ("direct_knowledge", "clarify") and not result:
            result = f"{route} is unavailable."

        yield Event(
            author=self.name,
            actions=EventActions(state_delta={"execution_result": result}),
        )


executor = Executor(
    name="executor", sub_agents=[*INTERNAL_SPECIALISTS.values(), tool_selector]
)
