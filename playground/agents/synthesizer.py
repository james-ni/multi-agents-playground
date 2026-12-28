from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

synthesizer = LlmAgent(
    name="synthesizer",
    model=LiteLlm(model="deepseek/deepseek-flash"),
    instruction="""Answer the question in the current plan using general knowledge.
Be concise and acknowledge uncertainty. Ask for clarification if needed.
Return only the user-facing answer.
Current plan: {plan}""",
)
