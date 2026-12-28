import httpx


async def get_weather(city: str, country_code: str = "", region: str = "") -> dict:
    """Get local conditions and seven daily forecasts. Use the city name alone
    in city. Supply a two-letter country_code and state/region only when known.
    """
    params = {"name": city, "count": 10}
    if country_code:
        params["countryCode"] = country_code.upper()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search", params=params
            )
            places = response.raise_for_status().json().get("results", [])
            matches = {}
            for place in places:
                state = place.get("admin1", "")
                if region and region.casefold() != state.casefold():
                    continue
                label = ", ".join(
                    filter(None, [place["name"], state, place["country"]])
                )
                matches.setdefault(label, place)
            if not matches:
                return {"error": "Location not found. Ask for a city and country."}

            exact = {
                k: v
                for k, v in matches.items()
                if v["name"].casefold() == city.casefold()
            }
            matches = exact or matches
            if len(matches) > 1:
                return {"choices": list(matches)}

            location, place = next(iter(matches.items()))
            response = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": place["latitude"],
                    "longitude": place["longitude"],
                    "timezone": "auto",
                    "forecast_days": 7,
                    "current": "temperature_2m,precipitation,weather_code,wind_speed_10m",
                    "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max,wind_speed_10m_max,weather_code",
                },
            )
            data = response.raise_for_status().json()
            return {"location": location, "source": "Open-Meteo", **data}
    except httpx.HTTPError, ValueError, KeyError:
        return {"error": "Live weather is unavailable."}
