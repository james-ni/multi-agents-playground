import asyncio

import httpx
from a2a.client.card_resolver import parse_agent_card
from google.protobuf.json_format import ParseError

from .agents.meeting_time_finder import meeting_time_finder

INTERNAL_SPECIALISTS = {
    meeting_time_finder.name: meeting_time_finder,
}

SPECIALIST_ENDPOINTS = {
    "weather_adviser": "http://127.0.0.1:8001",
    "currency_adviser": "http://127.0.0.1:8002",
}


async def fetch_card(client, name, endpoint):
    try:
        response = await client.get(f"{endpoint}/.well-known/agent-card.json")
        data = response.raise_for_status().json()
        card = parse_agent_card(data)
    except httpx.HTTPError, ValueError, ParseError:
        return None
    if (
        card.name != name
        or not card.description.strip()
        or not card.supported_interfaces
    ):
        return None
    if any(
        interface.url.rstrip("/") != endpoint or interface.protocol_binding != "JSONRPC"
        for interface in card.supported_interfaces
    ):
        return None
    return data


async def discover(callback_context):
    async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
        cards = await asyncio.gather(
            *(
                fetch_card(client, name, url)
                for name, url in SPECIALIST_ENDPOINTS.items()
            )
        )
    callback_context.state["temp:cards"] = dict(zip(SPECIALIST_ENDPOINTS, cards))
