"""Tool-budget guard and streaming duplication regression tests for Genie."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

import app.genie.graph as graph_module
from app.core.config import settings

_spec = importlib.util.spec_from_file_location("genie_budget_helpers", Path(__file__).with_name("conftest.py"))
assert _spec is not None and _spec.loader is not None
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)
make_token = _helpers.make_token
post_chat = _helpers.post_chat


def _chat_sync(**kwargs: Any) -> tuple[int, list[tuple[str, dict[str, Any]]]]:
    status, _, frames = asyncio.run(post_chat(**kwargs))
    return status, frames


class ScriptedModel:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = list(responses)
        self.seen: list[list[Any]] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    async def astream(self, messages: list[Any]) -> Any:
        self.seen.append(messages)
        msg = self.responses.pop(0) if self.responses else AIMessage(content="Here are your options.")
        if msg.content and not msg.tool_calls:
            for chunk in str(msg.content).split(" "):
                yield AIMessageChunk(content=chunk + " ")
        else:
            yield msg


def _install_model(monkeypatch: Any, responses: list[AIMessage]) -> list[list[Any]]:
    model = ScriptedModel(responses)
    monkeypatch.setattr(graph_module, "get_chat_model", lambda **_kwargs: model)
    return model.seen


def test_get_menu_cap_prevents_attempt_exhaustion(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    responses = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "search_restaurants",
                    "args": {"city": "Bengaluru", "cuisine": "Biryani", "open_only": True},
                    "id": "s1",
                }
            ],
        )
    ]
    for idx in range(1, 6):
        responses.append(
            AIMessage(
                content="",
                tool_calls=[{"name": "get_menu", "args": {"restaurant_id": f"R{idx:03d}"}, "id": f"m{idx}"}],
            )
        )
    responses.append(
        AIMessage(
            content="I found Biryani-friendly restaurants in Bengaluru. Which menu would you like to explore?",
        )
    )
    seen = _install_model(monkeypatch, responses)
    token = make_token()
    backend.add_profile(token, diet="veg", allergens=["gluten"], city="Bengaluru")

    status, frames = _chat_sync(
        token=token,
        conversation_id=str(uuid.uuid4()),
        message="I want to eat Biryani",
    )
    assert status == 200
    menu_calls = [
        data for event, data in frames
        if event == "tool_call" and data.get("name") == "get_menu"
    ]
    assert len(menu_calls) <= graph_module.MAX_GET_MENU_CALLS_PER_TURN
    text = "".join(
        data.get("delta", "") for event, data in frames if event == "token"
    )
    assert "I wasn't able to complete that in the allowed steps" not in text
    assert "Biryani-friendly restaurants" in text
    assert text.count("Biryani-friendly restaurants") == 1
    assert len(seen) <= graph_module.MAX_TOOL_ITERATIONS + 2
    assert backend.orders == {}
    assert any(
        isinstance(msg, ToolMessage)
        and "menu_inspection_limit" in str(msg.content)
        for batch in seen
        for msg in batch
    )


def test_no_duplicate_tokens_on_tool_agent_answers(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    answer = "Here are some safe vegetarian options in Bengaluru."
    _install_model(monkeypatch, [AIMessage(content=answer)])
    token = make_token()
    backend.add_profile(token, diet="veg", city="Bengaluru")

    status, frames = _chat_sync(
        token=token,
        conversation_id=str(uuid.uuid4()),
        message="find restaurants",
    )
    assert status == 200
    text = "".join(
        data.get("delta", "") for event, data in frames if event == "token"
    )
    assert text.strip() == answer


def test_graceful_exhaustion_uses_final_tool_free_answer(backend, monkeypatch):
    monkeypatch.setattr(settings, "GENIE_LLM_PROVIDER", "openrouter")
    responses = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "search_restaurants",
                    "args": {"city": "Bengaluru", "open_only": True},
                    "id": "s1",
                }
            ],
        )
    ]
    for idx in range(1, graph_module.MAX_TOOL_ITERATIONS):
        responses.append(
            AIMessage(
                content="",
                tool_calls=[{"name": "get_menu", "args": {"restaurant_id": f"R{idx:03d}"}, "id": f"m{idx}"}],
            )
        )
    responses.append(
        AIMessage(content="Here are safe Bengaluru options from what I found. Which would you like?")
    )
    seen = _install_model(monkeypatch, responses)
    token = make_token()
    backend.add_profile(token, diet="veg", city="Bengaluru")

    status, frames = _chat_sync(
        token=token,
        conversation_id=str(uuid.uuid4()),
        message="I want to eat Biryani",
    )
    assert status == 200
    text = "".join(data.get("delta", "") for event, data in frames if event == "token")
    assert text == "Here are safe Bengaluru options from what I found. Which would you like?"
    assert len(seen) <= graph_module.MAX_TOOL_ITERATIONS + 1
    assert backend.orders == {}


def test_prompt_includes_tool_budget_guidance():
    from app.genie.prompt import SYSTEM_PROMPT

    assert "Tool budget:" in SYSTEM_PROMPT
    assert "Menu inspection limit:" in SYSTEM_PROMPT
    assert "Category vs specific item:" in SYSTEM_PROMPT
    assert "parallel tool calls" in SYSTEM_PROMPT
