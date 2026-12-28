from a2a.client.card_resolver import parse_agent_card
from google.adk.a2a.agent import RemoteA2aAgent
from google.adk.agents import BaseAgent
from google.adk.events import Event, EventActions
from google.genai import types


def specialist_request(ctx, agent_name, convert):
    question = ctx.session.state["plan"]["question"]
    part = convert(types.Part(text=question))
    return (part if isinstance(part, list) else [part]), None


async def delegate(ctx, route, card):
    remote = RemoteA2aAgent(
        name=route,
        agent_card=parse_agent_card(card),
        context_builder=specialist_request,
        timeout=45,
    )
    result = ""
    try:
        async for event in remote.run_async(ctx):
            if event.error_code:
                return ""
            if event.is_final_response() and event.content:
                result = "".join(
                    p.text for p in event.content.parts if p.text and not p.thought
                )
    finally:
        await remote.cleanup()
    return result


class Executor(BaseAgent):
    async def _run_async_impl(self, ctx):
        route = ctx.session.state["plan"]["route"]
        result = ""
        if route not in ("direct_knowledge", "clarify"):
            card = ctx.session.state["temp:cards"].get(route)
            if card:
                result = await delegate(ctx, route, card)
            result = result or f"{route} is unavailable."

        yield Event(
            author=self.name,
            actions=EventActions(state_delta={"execution_result": result}),
        )


executor = Executor(name="executor")
