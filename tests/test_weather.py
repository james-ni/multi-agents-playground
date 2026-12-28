from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from weather_adviser.tools import get_weather


class WeatherTest(IsolatedAsyncioTestCase):
    async def test_forecast(self):
        place = {
            "name": "Sydney",
            "country": "Australia",
            "latitude": -33,
            "longitude": 151,
        }
        request = httpx.Request("GET", "https://example.org")
        with patch.object(
            httpx.AsyncClient,
            "get",
            side_effect=[
                httpx.Response(200, request=request, json={"results": [place]}),
                httpx.Response(
                    200, request=request, json={"current": {"temperature_2m": 20}}
                ),
            ],
        ) as get:
            result = await get_weather("Sydney", "AU")
        self.assertEqual(result["current"]["temperature_2m"], 20)
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["forecast_days"], 7)
        self.assertEqual(params["latitude"], -33)

    async def test_ambiguous_city(self):
        places = [
            {"name": "Melbourne", "country": country}
            for country in ("Australia", "United States")
        ]
        response = httpx.Response(
            200,
            request=httpx.Request("GET", "https://example.org"),
            json={"results": places},
        )
        with patch.object(httpx.AsyncClient, "get", return_value=response) as get:
            result = await get_weather("Melbourne")
        self.assertEqual(len(result["choices"]), 2)
        get.assert_awaited_once()

    async def test_timeout(self):
        with patch.object(
            httpx.AsyncClient, "get", side_effect=httpx.ReadTimeout("timeout")
        ):
            self.assertIn("unavailable", (await get_weather("Sydney"))["error"])
