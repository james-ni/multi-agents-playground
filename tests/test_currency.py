from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from currency_adviser.tools import convert_currency


class CurrencyTest(IsolatedAsyncioTestCase):
    async def test_decimal_conversion(self):
        rate = {"base": "AUD", "quote": "USD", "rate": 0.6543, "date": "2026-12-24"}
        response = httpx.Response(
            200, request=httpx.Request("GET", "https://example.org"), json=rate
        )
        with patch.object(httpx.AsyncClient, "get", return_value=response) as get:
            result = await convert_currency(" aud ", "usd", "12.34")
        get.assert_awaited_once_with("https://api.frankfurter.dev/v2/rate/AUD/USD")
        self.assertEqual(result["converted"], "8.074062")
        self.assertEqual(result["date"], rate["date"])
        self.assertEqual(result["source"], "Frankfurter")

    async def test_invalid_input(self):
        with patch.object(httpx.AsyncClient, "get") as get:
            for args in [
                ("A$", "JPY"),
                ("AUD", "AUD"),
                ("AUD", "USD", "-10"),
                ("AUD", "USD", "NaN"),
            ]:
                self.assertIn("error", await convert_currency(*args))
            get.assert_not_awaited()

    async def test_rate_errors(self):
        with patch.object(
            httpx.AsyncClient,
            "get",
            side_effect=[httpx.Response(422), httpx.ReadTimeout("timeout")],
        ):
            self.assertIn(
                "Unsupported", (await convert_currency("XYZ", "USD"))["error"]
            )
            self.assertIn(
                "unavailable", (await convert_currency("AUD", "USD"))["error"]
            )
