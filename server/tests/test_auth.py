import asyncio
import types
import unittest
from unittest.mock import patch

from fastapi import FastAPI

from core import auth


class _Client:
    """Minimal ASGI driver (avoids an httpx dependency for TestClient)."""

    def __init__(self, app):
        self.app = app

    def _request(self, method, url, headers=None):
        path, _, query = url.partition("?")
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "root_path": "",
            "headers": [
                (k.lower().encode(), v.encode()) for k, v in (headers or {}).items()
            ],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        sent = []

        async def run():
            request_sent = False
            done = asyncio.Event()

            async def receive():
                nonlocal request_sent
                if not request_sent:
                    request_sent = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await done.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                sent.append(message)
                if message["type"] == "http.response.body" and not message.get(
                    "more_body", False
                ):
                    done.set()

            await asyncio.wait_for(self.app(scope, receive, send), timeout=10)

        asyncio.run(run())
        start = next(m for m in sent if m["type"] == "http.response.start")
        return types.SimpleNamespace(status_code=start["status"])

    def get(self, url, headers=None):
        return self._request("GET", url, headers)

    def put(self, url, headers=None):
        return self._request("PUT", url, headers)


def _make_client() -> _Client:
    app = FastAPI()
    app.add_middleware(auth.APIKeyMiddleware)

    @app.get("/api/buses")
    async def public_read():
        return {"ok": True}

    @app.put("/api/developer-settings")
    async def protected_write():
        return {"ok": True}

    return _Client(app)


def _settings(api_key=None, allow_insecure_dev=False):
    return types.SimpleNamespace(
        API_SECRET_KEY=api_key,
        ALLOW_INSECURE_DEV=allow_insecure_dev,
    )


class APIKeyMiddlewareTests(unittest.TestCase):
    def test_missing_key_fails_closed(self) -> None:
        with patch.object(auth, "settings", _settings()):
            client = _make_client()
            self.assertEqual(client.get("/api/buses").status_code, 200)
            self.assertEqual(client.put("/api/developer-settings").status_code, 503)

    def test_missing_key_allowed_with_dev_flag(self) -> None:
        with patch.object(auth, "settings", _settings(allow_insecure_dev=True)):
            client = _make_client()
            self.assertEqual(client.put("/api/developer-settings").status_code, 200)

    def test_developer_settings_write_requires_header_key(self) -> None:
        with patch.object(auth, "settings", _settings(api_key="secret")):
            client = _make_client()
            self.assertEqual(client.put("/api/developer-settings").status_code, 401)
            self.assertEqual(
                client.put("/api/developer-settings?api_key=secret").status_code, 401
            )
            self.assertEqual(
                client.put(
                    "/api/developer-settings", headers={"X-API-Key": "wrong"}
                ).status_code,
                403,
            )
            self.assertEqual(
                client.put(
                    "/api/developer-settings", headers={"X-API-Key": "secret"}
                ).status_code,
                200,
            )


if __name__ == "__main__":
    unittest.main()
