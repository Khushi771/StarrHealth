from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from fastapi import FastAPI, HTTPException, Request

from app.api.health import health


class HealthTests(IsolatedAsyncioTestCase):
    def setUp(self):
        app = FastAPI()
        app.state.pool = AsyncMock()
        self.fetch = app.state.pool.fetchval
        self.request = Request({"type": "http", "app": app})

    async def test_connected(self):
        self.fetch.return_value = "0.8.0"
        result = await health(self.request)
        self.assertEqual(result["status"], "healthy")
        self.assertEqual(result["pgvector"], "0.8.0")

    async def test_missing_extension(self):
        self.fetch.return_value = None
        with self.assertRaises(HTTPException) as error:
            await health(self.request)
        self.assertEqual(error.exception.status_code, 503)

    async def test_connection_failure_hides_details(self):
        self.fetch.side_effect = ConnectionError("private details")
        with self.assertRaises(HTTPException) as error:
            await health(self.request)
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail, "Database unavailable")
