from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

from .tools import get_weather

root_agent = LlmAgent(
    name="weather_adviser",
    description="Live local weather and practical advice for the next seven days.",
    model=LiteLlm(model="deepseek/deepseek-flash", thinking={"type": "disabled"}),
    instruction="""Use get_weather for every forecast or current conditions request.
Ask for a city if missing. If the tool returns choices, ask which location is meant.
Use only the returned weather data. Resolve dates from the location's local time.
Report the location, relevant dates, metric conditions and practical advice.
Daily totals cannot establish conditions at a specific hour. State limitations
if the date is outside the forecast or data is unavailable. Cite Open-Meteo.""",
    tools=[get_weather],
)
