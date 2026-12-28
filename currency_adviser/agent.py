from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

from .tools import convert_currency

root_agent = LlmAgent(
    name="currency_adviser",
    description="Latest published exchange rates and currency conversions between fiat currencies.",
    model=LiteLlm(model="deepseek/deepseek-flash", thinking={"type": "disabled"}),
    instruction="""Ask for clarification if either currency is missing or ambiguous,
including unqualified dollars. Use convert_currency for each request, passing
three-letter currency codes and a decimal string without separators. Use 1 for
rate inquiries. Only latest published rates are supported. Never guess rates
or calculate conversions yourself. Relay tool errors. Give the returned amount,
currency codes, reference rate, effective date and source. Explain briefly
that the rate is indicative and bank rates and fees can differ.""",
    tools=[convert_currency],
)
