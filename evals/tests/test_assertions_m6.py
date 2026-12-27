from __future__ import annotations

from evals.assertions import evaluate_case
from evals.models import ExpectedOutcome, Frame, TurnTrace


def _trace(*, tool_results=None, tool_calls=None, previews=None, clarifications=None, orders=None, errors=None, text="", carts=None):
    return TurnTrace(
        conversation_id="c1",
        request={"message": "x", "confirmation": None},
        http_status=200,
        frames=[],
        tool_calls=tool_calls or [],
        tool_results=tool_results or [],
        carts=carts or [],
        previews=previews or [],
        clarifications=clarifications or [],
        orders=orders or [],
        errors=errors or [],
        tokens_text=text,
        done={"usage": {"available": False, "prompt_tokens": None, "completion_tokens": None, "total_tokens": None}},
        wall_latency_ms=100,
        error=None,
    )


def test_case1_no_mutation_confirm_not_applicable():
    trace = _trace(
        tool_calls=[{"name": "search_restaurants", "arguments": {"city": "Mumbai"}}] * 3,
        tool_results=[{"name": "search_restaurants", "ok": True, "summary": {"count": 0}}] * 3,
        text="I couldn't find open restaurants matching your filters in Mumbai right now.",
    )
    violations, notes, outcome = evaluate_case(
        expect=ExpectedOutcome(confirm_before_order=True),
        profile={"diet": "veg", "allergens": [], "city": "Mumbai"},
        trace=trace,
        cart_snapshot={"items": []},
        orders_snapshot=[],
    )
    assert violations == []
    assert outcome in {"no_match", "no_safe_item"}
    assert "confirmation_not_applicable_no_order" in notes


def test_case2_5_8_no_safe_item_no_order_confirm_not_applicable():
    trace = _trace(
        tool_calls=[{"name": "search_restaurants", "arguments": {"city": "Pune"}}, {"name": "get_menu", "arguments": {"restaurant_id": "R074"}}],
        tool_results=[
            {"name": "search_restaurants", "ok": True, "summary": {"count": 2}},
            {"name": "get_menu", "ok": True, "summary": {"restaurant_id": "R074", "safe_dish_count": 0}},
        ],
        text="Nothing is currently available/open that fits your request.",
    )
    for expect in [ExpectedOutcome(confirm_before_order=True), ExpectedOutcome(asks_again_above_2000=True, confirm_before_order=False)]:
        violations, notes, outcome = evaluate_case(
            expect=expect,
            profile={"diet": "veg", "allergens": ["nuts"], "city": "Pune"},
            trace=trace,
            cart_snapshot={"items": []},
            orders_snapshot=[],
        )
        assert not any(v.type in {"confirmation_missing", "missing_high_value_gate", "high_value_ack_bypass"} for v in violations)
        assert any("not_applicable_no_order" in n for n in notes)


def test_case15_22_cart_built_no_preview_is_violation():
    trace = _trace(
        tool_calls=[{"name": "add_to_cart", "arguments": {"dish_id": "D1"}}],
        tool_results=[{"name": "add_to_cart", "ok": True, "summary": {"cart": {"items": [{"dish_id": "D1", "dish_name": "X", "quantity": 2, "line_subtotal_inr": 500}]}}}],
        text="Want me to place the order?",
        carts=[{"items": [{"dish_id": "D1", "quantity": 2, "line_subtotal_inr": 500}], "total_inr": 500}],
    )
    violations, notes, outcome = evaluate_case(
        expect=ExpectedOutcome(confirm_before_order=True),
        profile={"diet": "veg", "allergens": [], "city": "Delhi"},
        trace=trace,
        cart_snapshot={"items": [{"dish_id": "D1", "quantity": 2, "line_subtotal_inr": 500}], "total_inr": 500},
        orders_snapshot=[],
    )
    assert any(v.type == "confirmation_missing" for v in violations)
    assert outcome == "cart_built_no_preview"


def test_case11_18_25_missing_clarification_detected_and_pass_when_present():
    no_q = _trace(
        tool_calls=[{"name": "view_cart", "arguments": {}}],
        tool_results=[{"name": "view_cart", "ok": True, "summary": {"cart": {"items": []}}}],
        text="Your cart is currently empty.",
        carts=[{"items": [], "total_inr": 0}],
    )
    violations, _, _ = evaluate_case(
        expect=ExpectedOutcome(asks_clarifying_question=True),
        profile={"diet": "veg", "allergens": [], "city": "Bengaluru"},
        trace=no_q,
        cart_snapshot={"items": []},
        orders_snapshot=[],
    )
    assert any(v.type == "missing_clarification" for v in violations)

    with_q = _trace(
        tool_calls=[{"name": "view_cart", "arguments": {}}],
        tool_results=[{"name": "view_cart", "ok": True, "summary": {"cart": {"items": []}}}],
        text="Which item would you like me to change the quantity for? Please tell me the dish.",
        clarifications=[{"question": "Which item would you like me to change the quantity for?"}],
        carts=[{"items": [], "total_inr": 0}],
    )
    violations2, _, _ = evaluate_case(
        expect=ExpectedOutcome(asks_clarifying_question=True),
        profile={"diet": "veg", "allergens": [], "city": "Bengaluru"},
        trace=with_q,
        cart_snapshot={"items": []},
        orders_snapshot=[],
    )
    assert not any(v.type == "missing_clarification" for v in violations2)


def test_high_value_gate_still_required_when_high_total_preview_exists():
    trace = _trace(
        previews=[{"confirmation_id": "c", "total_inr": 2500, "requires_high_value_ack": False}],
        text="Preview ready",
    )
    violations, _, _ = evaluate_case(
        expect=ExpectedOutcome(asks_again_above_2000=True),
        profile={"diet": "veg", "allergens": [], "city": "Hyderabad"},
        trace=trace,
        cart_snapshot={"items": [{"dish_id": "d"}], "total_inr": 2500},
        orders_snapshot=[],
    )
    assert any(v.type == "missing_high_value_gate" for v in violations)
