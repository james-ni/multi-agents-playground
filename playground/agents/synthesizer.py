from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

synthesizer = LlmAgent(
    name="synthesizer",
    model=LiteLlm(model="deepseek/deepseek-flash", thinking={"type": "disabled"}),
    instruction="""For direct_knowledge answer from general knowledge.
For clarify, ask the clarification question in the plan.
For any specialist route use only the current adviser result as evidence. Preserve
amounts, rates, locations, dates, local times, advice, sources and qualifications.
Keep time windows exactly as provided without adding comparisons. Pass along
clarification questions or unavailability without guessing or reusing prior results.
Adviser result: {execution_result}
Be concise and acknowledge uncertainty. Ask for clarification if needed.
Return only the user-facing answer.
Current plan: {plan}""",
)
