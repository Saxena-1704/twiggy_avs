"""Regression tests for discovery-first Genie behavior."""

from __future__ import annotations

import json
import uuid
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from langchain_core.messages import ToolMessage

from app.genie.llm import DeterministicStubLLM
import app.genie.main as main_module
from app.core.config import settings


def _model(**constraints):
    return DeterministicStubLLM(
        constraints=constraints,
        profile={"diet": "veg", "city": "Bengaluru"},
    )


def test_category_request_does_not_add_first_dish():
    model = _model(dish_tokens=["dosa"], explicit_selection=False)
    first = model._decide([])
    assert first.tool_calls[0]["name"] == "search_restaurants"

    search_result = ToolMessage(
        name="search_restaurants",
        tool_call_id="search-1",
        content=json.dumps(
            {
                "ok": True,
                "restaurants": [
                    {"id": "R001", "name": "Dosa House", "cuisine": "South Indian", "rating": 4.5, "eta_minutes": 24}
                ],
            }
        ),
    )
    answer = model._decide([search_result])
    assert not answer.tool_calls
    assert "Dosa House" in answer.content
    assert "which restaurant" in answer.content.lower()


def test_explicit_selection_can_add_after_menu_discovery():
    model = DeterministicStubLLM(
        constraints={"dish_tokens": ["mysore", "masala", "dosa"], "explicit_selection": True},
        profile={"diet": "veg", "city": "Bengaluru"},
    )
    menu_result = ToolMessage(
        name="get_menu",
        tool_call_id="menu-1",
        content=json.dumps(
            {
                "ok": True,
                "dishes": [
                    {
                        "id": "D0001",
                        "name": "Mysore Masala Dosa",
                        "veg_type": "veg",
                        "allowed_for_user": True,
                        "violations": [],
                        "allergens": [],
                        "allergens_complete": True,
                        "price_inr": 343,
                        "spice_level": 4,
                        "eta": {"eta_minutes": 24},
                    }
                ],
            }
        ),
    )
    answer = model._decide([menu_result])
    assert answer.tool_calls[0]["name"] == "add_to_cart"
    assert answer.tool_calls[0]["args"]["dish_id"] == "D0001"


def test_checkpoint_failure_is_returned_as_clean_sse(monkeypatch):
    class BrokenGraph:
        async def aget_state(self, _config):
            raise ExceptionGroup("unhandled errors in a TaskGroup (1 sub-exception)", [
                ConnectionError("database connection refused"),
            ])

    async def owner_ok(*_args):
        return True

    monkeypatch.setattr(main_module, "_checkpoint_owner_ok", owner_ok)
    monkeypatch.setattr(main_module, "get_graph", lambda: BrokenGraph())

    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "scope": "eval mcp user",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
            "iat": datetime.now(timezone.utc),
            "jti": str(uuid.uuid4()),
            "tv": 1,
            "typ": "access",
            "iss": "twiggy-genie",
        },
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALG,
    )

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main_module.app), base_url="http://testserver"
        ) as client:
            return await client.post(
                "/api/chat",
                json={"conversation_id": str(uuid.uuid4()), "message": "hello"},
                headers={"Authorization": f"Bearer {token}"},
            )

    response = asyncio.run(request())
    status_code = response.status_code
    frames = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) == 2:
            frames.append((lines[0][len("event: "):], json.loads(lines[1][len("data: "): ])))
    assert status_code == 200
    assert frames[0] == (
        "error",
        {
            "code": "mcp_transport_error",
            "message": "Genie could not connect to the commerce tools. Please try again.",
        },
    )
    assert frames[-1][0] == "done"
