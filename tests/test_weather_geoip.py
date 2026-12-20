import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class _FakeResponse:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self._payload = payload

    async def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, responses: dict, seen_urls: list):
        self._responses = responses
        self._seen_urls = seen_urls

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, **kwargs):
        self._seen_urls.append(url)
        return self._responses[url]


def _load_weather():
    if "langchain_core.tools" not in sys.modules:
        lc = types.ModuleType("langchain_core")
        lct = types.ModuleType("langchain_core.tools")
        lct.tool = lambda fn: fn
        sys.modules["langchain_core"] = lc
        sys.modules["langchain_core.tools"] = lct
    if "aiohttp" not in sys.modules:
        aio = types.ModuleType("aiohttp")
        aio.ClientTimeout = lambda **kw: kw
        aio.ClientSession = object
        sys.modules["aiohttp"] = aio
    if "common" not in sys.modules:
        cmn = types.ModuleType("common")

        class _L:
            debug = info = warning = error = staticmethod(lambda *a, **k: None)

        cmn.logger = _L()
        sys.modules["common"] = cmn
    if "tools" not in sys.modules:
        pkg = types.ModuleType("tools")
        pkg.__path__ = [str(ROOT / "src" / "tools")]
        sys.modules["tools"] = pkg

    if "tools.env_utils" not in sys.modules:
        eu = types.ModuleType("tools.env_utils")
        eu.get_env = lambda name, default=None: default
        eu.get_integration_fields = lambda *a, **k: {}
        sys.modules["tools.env_utils"] = eu

    spec = importlib.util.spec_from_file_location(
        "tools.weather", ROOT / "src" / "tools" / "weather.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tools.weather"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ip2location_fallback_keyless():
    weather = _load_weather()
    weather._location_cache.clear()
    seen = []
    responses = {
        "https://ipapi.co/json/": _FakeResponse(503, {}),
        "https://ipinfo.io/json": _FakeResponse(503, {}),
        "https://ip-api.com/json/": _FakeResponse(503, {}),
        "https://ipwho.is/": _FakeResponse(503, {}),
        "https://api.ip2location.io/": _FakeResponse(
            200,
            {
                "ip": "8.8.8.8",
                "country_code": "US",
                "country_name": "United States of America",
                "region_name": "California",
                "city_name": "Mountain View",
            },
        ),
    }
    with patch.object(weather, "get_env", return_value=None), patch.object(
        weather.aiohttp, "ClientSession", lambda **kw: _FakeSession(responses, seen)
    ):
        city = asyncio.run(weather._get_city_from_ip())
    assert city == "Mountain View"
    assert seen[-1] == "https://api.ip2location.io/"


def test_ip2location_uses_optional_api_key_and_handles_dash():
    weather = _load_weather()
    weather._location_cache.clear()
    seen = []
    keyed_url = "https://api.ip2location.io/?key=my-key"
    responses = {
        "https://ipapi.co/json/": _FakeResponse(503, {}),
        "https://ipinfo.io/json": _FakeResponse(503, {}),
        "https://ip-api.com/json/": _FakeResponse(503, {}),
        "https://ipwho.is/": _FakeResponse(503, {}),
        keyed_url: _FakeResponse(200, {"city_name": "-"}),
    }

    def fake_env(name: str):
        return "my-key" if name == "IP2LOCATION_API_KEY" else None

    with patch.object(weather, "get_env", side_effect=fake_env), patch.object(
        weather.aiohttp, "ClientSession", lambda **kw: _FakeSession(responses, seen)
    ):
        city = asyncio.run(weather._get_city_from_ip())
    assert city is None
    assert seen[-1] == keyed_url
