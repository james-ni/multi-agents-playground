from google.adk.agents import SequentialAgent

from .agents.executor import executor
from .agents.planner import planner
from .agents.synthesizer import synthesizer

root_agent = SequentialAgent(
    name="playground",
    sub_agents=[planner, executor, synthesizer],
)
