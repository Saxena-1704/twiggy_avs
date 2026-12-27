from __future__ import annotations

import asyncio
import importlib.util
import uuid
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage

import app.genie.graph as graph_module
from app.core.config import settings

_spec = importlib.util.spec_from_file_location("genie_m6_helpers", Path(__file__).with_name("conftest.py"))
assert _spec is not None and _spec.loader is not None
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)
make_token = _helpers.make_token
post_chat = _helpers.post_chat


def _chat_sync(**kwargs: Any) -> tuple[int, list[tuple[str, dict[str, Any]]]]:
    status, _, frames = asyncio.run(post_chat(**kwargs))
    return status, frames


class ScriptedModel:
    def __init__(self, responses: list[AIMessage]):
        self.responses = list(responses)

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self

    async def astream(self, messages: list[Any]):
        msg = self.responses.pop(0) if self.responses else AIMessage(content="ok")
        yield msg


def _install_model(monkeypatch: Any, responses: list[AIMessage]) -> None:
    monkeypatch.setattr(graph_module, "get_chat_model", lambda **_kwargs: ScriptedModel(responses))


def test_contextless_quantity_edit_empty_cart_asks_clarification(backend, monkeypatch):
    token = make_token()
    backend.add_profile(token, diet="veg", city="Bengaluru")
    status, frames = _chat_sync(token=token, conversation_id=str(uuid.uuid4()), message="Make it two.")
    assert status == 200
    names = [n for n, _ in frames]
    assert "clarification" in names
    assert "preview" not in names
    assert "order" not in names
    clarifications = [p for n, p in frames if n == "clarification"]
    q = str(clarifications[-1].get("question") or "")
    assert "?" in q
    assert "which" in q.lower()
    assert not any(n == "tool_call" and p.get("name") == "add_to_cart" for n, p in frames)
    assert not any(n == "tool_call" and p.get("name") == "place_order" for n, p in frames)


def test_add_to_cart_triggers_preview_without_place_order(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    _install_model(
        monkeypatch,
        [
            AIMessage(content="", tool_calls=[{"name": "add_to_cart", "args": {"dish_id": "D001", "quantity": 2}, "id": "a1"}]),
            AIMessage(content="Added it to your cart."),
        ],
    )
    token = make_token()
    backend.add_profile(token, diet="veg", allergens=[], city="Bengaluru")
    status, frames = _chat_sync(token=token, conversation_id=str(uuid.uuid4()), message="Add 2 spicy paneer biryani")
    assert status == 200
    names = [n for n, _ in frames]
    assert "cart" in names
    assert "preview" in names
    assert "order" not in names
    assert not any(n == "tool_call" and p.get("name") == "place_order" for n, p in frames)
    previews = [p for n, p in frames if n == "preview"]
    assert previews[-1].get("confirmation_id")
    assert backend.orders == {}


def test_high_value_preview_surfaces_ack_requirement(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    _install_model(
        monkeypatch,
        [
            AIMessage(content="", tool_calls=[{"name": "add_to_cart", "args": {"dish_id": "D001", "quantity": 10}, "id": "a1"}]),
            AIMessage(content="Added to cart."),
        ],
    )
    token = make_token()
    backend.add_profile(token, diet="veg", allergens=[], city="Bengaluru")
    status, frames = _chat_sync(token=token, conversation_id=str(uuid.uuid4()), message="Add 10 spicy paneer biryani")
    assert status == 200
    previews = [p for n, p in frames if n == "preview"]
    assert previews
    assert previews[-1].get("requires_high_value_ack") is True
    assert not any(n == "tool_call" and p.get("name") == "place_order" for n, p in frames)
    assert backend.orders == {}


def test_done_usage_reports_unavailable_when_provider_has_no_metadata(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    _install_model(monkeypatch, [AIMessage(content="Here are options.")])
    token = make_token()
    backend.add_profile(token, diet="veg", city="Bengaluru")
    status, frames = _chat_sync(token=token, conversation_id=str(uuid.uuid4()), message="hi")
    assert status == 200
    done = [p for n, p in frames if n == "done"][-1]
    usage = done.get("usage") or {}
    assert usage.get("available") is False
    assert usage.get("prompt_tokens") is None
    assert usage.get("completion_tokens") is None
