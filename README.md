# Multi-agent playground

Three Python 3.15 apps use Google ADK and DeepSeek Flash. The playground
plans each turn, selects at most one specialist, then synthesizes
the answer. The meeting time finder runs inside the playground. The weather and
currency advisers run as separate local services.

## Run locally

From the repository root, install the locked dependencies and create the
credentials file once.

```sh
uv sync --locked
cp -n playground/.env.example playground/.env
```

Set `DEEPSEEK_API_KEY` in the ignored `playground/.env` file. All three
processes share this credential. General questions normally use two paid
model requests. Specialists make additional calls to interpret requests
and explain tool results.

Run each command in a separate terminal from the repository root.
For meeting times and general questions, only the playground command is needed.

```sh
uv run --env-file playground/.env uvicorn weather_adviser.server:app --port 8001
```

```sh
uv run --env-file playground/.env uvicorn currency_adviser.server:app --port 8002
```

```sh
uv run adk web --port 8000
```

Open [ADK Web](http://127.0.0.1:8000) and select **playground** to exercise
routing. For a terminal session, use `uv run adk run playground` instead.

## Try a conversation

Inspect `plan` and `execution_result` in the State tab. Try these questions
in order to see how the planner resolves follow-ups and switches routes.

| Question | Expected behaviour |
| --- | --- |
| When can Melbourne and Singapore meet tomorrow? | Internal agent computes overlapping weekday hours |
| How about Tokyo instead of Singapore? | Keep Melbourne and the date, replacing Singapore |
| How much is 500 AUD in JPY? | Currency conversion with a dated reference rate |
| How about USD instead? | Convert the same 500 AUD to USD |
| Should I bring an umbrella tomorrow in Melbourne, Australia? | Weather advice grounded in a forecast |
| How about Brisbane? | Preserve the umbrella question and date |
| What is the capital of China? | Clear the specialist result and answer Beijing directly |
| What's the weather in Tokyo and how much is 100 AUD in JPY? | Ask which task to do first |

Stop the currency process and request another conversion. The playground
should report the outage while weather and general questions still work.
Restart the currency process and retry in the same session.

## Internal delegation

The planner reads the meeting agent’s description from `INTERNAL_SPECIALISTS`.
The executor runs the ADK child with the current plan in shared session state.
Inspect the `find_meeting_time` tool call and response in ADK Web. This route
needs DeepSeek but has no A2A dependency or additional server.

Python’s `zoneinfo` calculates the overlap of 09:00–17:00 Monday to Friday in
both cities. Dates use the first city's calendar. Without a date, the search
covers today and the next six days, skipping elapsed time. The result shows
both local dates and times. Public holidays, calendars and bookings are excluded.

## Discovery and data sources

On each turn the playground concurrently fetches the [weather card](http://127.0.0.1:8001/.well-known/agent-card.json)
and [currency card](http://127.0.0.1:8002/.well-known/agent-card.json).
It checks each identity and JSON-RPC endpoint against the trusted local
registration. Missing or invalid cards mark only that specialist unavailable.
The planner sees the advertised descriptions and skills. The executor sends
the selected adviser the standalone question and uses its result for synthesis.

To add another remote specialist, serve a compatible card and JSON-RPC endpoint,
register its name and base URL in `playground/specialists.py`, and restart
the playground. Card changes at existing endpoints are picked up next turn.
These unauthenticated services are intended for local use only.

- **Weather** uses [Open-Meteo geocoding](https://open-meteo.com/en/docs/geocoding-api)
  and [forecasts](https://open-meteo.com/en/docs) for current conditions and
  seven days of daily forecasts in local time and metric units.
- **Currency** sends the currency pair to [Frankfurter](https://frankfurter.dev/)
  and multiplies the amount locally with Python Decimal. The latest published
  rate is indicative. Its effective date may precede today, and banks may
  apply different rates or fees. Historical conversions are out of scope.

## Test offline

```sh
uv run python -m unittest discover -s tests
```

Tests mock DeepSeek, Open-Meteo and Frankfurter. A2A integration tests start
temporary loopback HTTP servers. No credentials or running apps are needed.
