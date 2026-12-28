# Multi-agent playground

Google ADK runs two agents in sequence. The planner identifies intent, resolves
follow-ups and saves a validated plan in session state under `plan`. The
synthesizer uses that plan to answer from general knowledge. The only route
is `direct_knowledge`. There is no live Wikipedia lookup.

Both agents use LiteLLM's `deepseek/deepseek-flash`. DeepSeek serves
[V4.1-Flash-1214](https://api-docs.deepseek.com/updates/) through a rolling
alias, so the underlying version can change. Each question normally makes
two paid model requests. ADK can include conversation history in both.

## Run locally

From the repository root, install dependencies with uv and create a local
credentials file on first setup.

```sh
uv sync --locked
cp -n playground/.env.example playground/.env
```

Set `DEEPSEEK_API_KEY` in `playground/.env` or export it in your shell.
Git ignores the local file.

```sh
uv run adk web
```

Open the local URL printed by ADK and select **playground**. Ask both questions
in the same session. Inspect the planner event and the State tab to see
`plan` change on each turn. The synthesizer event contains the final answer.

| Question | Expected answer |
| --- | --- |
| What is the capital city of China? | Beijing |
| Who is the 46th president of the USA? | Joe Biden |

For a terminal session, run `uv run adk run playground`. Type `exit` to quit.

## Test offline

```sh
uv run python -m unittest discover -s tests
```

The test runs the ADK workflow with mocked model responses. It checks execution
order and the plan passed to the synthesizer across two turns without an API key.

## Adding a route

Extend the planner's route schema and instructions, then insert an execution
step between the two agents in `playground/agent.py`. Pass the result to the
synthesizer through ADK state.
