"""scripts/generate_heroes.py against a fake API that, like the real one, rate-limits
anonymous callers."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "generate_heroes.py"
KEY = "lxr_test_key"


@pytest.fixture
def gen(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("generate_heroes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_settings", lambda: Settings(
        api_base="https://api.test", api_key=KEY, session_secret="s", trust_proxy=False))
    monkeypatch.setattr(module, "OUT", tmp_path / "heroes.json")
    return module


def _fake_api(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("X-API-Key") != KEY:
            return httpx.Response(429, json={"detail": "Daily rate limit exceeded (10 requests/day)."})
        if request.url.path == "/analyze/info":
            return httpx.Response(200, json={"model_version": "v-test"})
        text = json.loads(request.content)["text"]
        form = next(f for f, a, b in PAIRS_FOR_TEST if text in (a, b))
        lemma = form if any(text == a for _, a, _ in PAIRS_FOR_TEST) else form + "-verb"
        return httpx.Response(200, json={"model_version": "v-test", "sentences": [
            {"tokens": [{"form": form, "lemma": lemma}]}]})
    return handler


PAIRS_FOR_TEST = []


def _use_fake_api(monkeypatch, gen, seen):
    PAIRS_FOR_TEST[:] = gen.PAIRS
    real_client = httpx.Client
    monkeypatch.setattr(gen.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(_fake_api(seen)), **kw))


def test_every_request_carries_the_demo_key(gen, monkeypatch):
    seen = []
    _use_fake_api(monkeypatch, gen, seen)
    assert gen.main() == 0
    assert seen and all(r.headers.get("X-API-Key") == KEY for r in seen)
    assert json.loads(gen.OUT.read_text(encoding="utf-8"))["model_version"] == "v-test"


def test_an_api_error_on_info_is_reported_as_one(gen, monkeypatch):
    def refuse(request):
        return httpx.Response(429, json={"detail": "Daily rate limit exceeded"})
    real_client = httpx.Client
    monkeypatch.setattr(gen.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(refuse), **kw))
    with pytest.raises(httpx.HTTPStatusError):
        gen.main()
    assert not gen.OUT.exists()
