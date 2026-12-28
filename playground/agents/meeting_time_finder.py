from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm


def find_meeting_time(
    timezone_a: str, timezone_b: str, date: str | None = None
) -> dict:
    """Find shared weekday 09:00–17:00 hours for two IANA zones.
    Use YYYY-MM-DD, today or tomorrow in the first zone. Omit date for the next seven days.
    """
    try:
        a, b = ZoneInfo(timezone_a), ZoneInfo(timezone_b)
    except ZoneInfoNotFoundError, ValueError:
        return {"error": "Unknown time zone. Please clarify the locations."}

    now = datetime.now(UTC)
    today = now.astimezone(a).date()
    if date in (None, "today", "tomorrow"):
        first = today + timedelta(days=int(date == "tomorrow"))
    else:
        try:
            first = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            return {"error": "Please provide a valid date in YYYY-MM-DD format."}

    for offset in range(1 if date else 7):
        day = first + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        start = datetime.combine(day, time(9), a).astimezone(UTC)
        end = datetime.combine(day, time(17), a).astimezone(UTC)
        # A's workday can fall on a different calendar date in B.
        other = start.astimezone(b).date()
        if other.weekday() >= 5:
            continue
        start = max(start, datetime.combine(other, time(9), b).astimezone(UTC), now)
        end = min(end, datetime.combine(other, time(17), b).astimezone(UTC))
        if start.second or start.microsecond:
            start = (start + timedelta(minutes=1)).replace(second=0, microsecond=0)
        if start < end:
            return {
                "windows": [
                    {
                        "timezone": zone.key,
                        "start": start.astimezone(zone).isoformat(timespec="minutes"),
                        "end": end.astimezone(zone).isoformat(timespec="minutes"),
                    }
                    for zone in (a, b)
                ]
            }
    return {
        "message": "No remaining shared working hours on that date."
        if date
        else "No shared working hours in the next seven calendar days."
    }


def instructions(ctx):
    return f"""Find meeting windows for the standalone request below. Map both cities
to IANA time zones in the order given. Ask for clarification if either is unclear.
Always use find_meeting_time to calculate the overlap. Pass today and tomorrow
literally. For other relative dates use the first city's calendar, based on
{datetime.now(UTC).isoformat()} UTC. Omit date if none was requested.
Return only the date and start and end times for each city or the tool's
message. Omit comparisons, durations, and additional time conversions. Working hours are 09:00–17:00 weekdays in both cities. Do not book.
Request: {ctx.state["plan"]["question"]}"""


meeting_time_finder = LlmAgent(
    name="meeting_time_finder",
    description="Find meeting times and overlapping weekday working hours between two locations.",
    model=LiteLlm(model="deepseek/deepseek-flash", thinking={"type": "disabled"}),
    instruction=instructions,
    tools=[find_meeting_time],
)
