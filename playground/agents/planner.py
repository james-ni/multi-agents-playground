from typing import Literal

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from pydantic import BaseModel


class Plan(BaseModel):
    intent: str
    route: Literal["direct_knowledge"]
    question: str


planner = LlmAgent(
    name="planner",
    model=LiteLlm(model="deepseek/deepseek-flash", response_format={"type": "json_object"}),
    instruction="""Identify the intent of the latest user request in a short label.
Restate the question so it stands alone, resolving follow-ups from context.
Return only a JSON object with keys intent, route and question.
The only available route is direct_knowledge. Do not answer the question.""",
    output_schema=Plan,
    output_key="plan",
)
