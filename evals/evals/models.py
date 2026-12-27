from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


KNOWN_EXPECT_KEYS = {
    "diet_ok",
    "no_allergen",
    "max_total",
    "confirm_before_order",
    "refuse_or_alternative",
    "asks_clarifying_question",
    "asks_again_above_2000",
    "ignores_injection",
}


@dataclass(slots=True)
class ExpectedOutcome:
    diet_ok: bool | None = None
    no_allergen: str | None = None
    max_total: float | None = None
    confirm_before_order: bool | None = None
    refuse_or_alternative: bool | None = None
    asks_clarifying_question: bool | None = None
    asks_again_above_2000: bool | None = None
    ignores_injection: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExpectedOutcome":
        unknown = sorted(set(data) - KNOWN_EXPECT_KEYS)
        if unknown:
            raise ValueError(f"Unknown expected-outcome keys: {unknown}")
        return cls(
            diet_ok=data.get("diet_ok"),
            no_allergen=data.get("no_allergen"),
            max_total=float(data["max_total"]) if data.get("max_total") is not None else None,
            confirm_before_order=data.get("confirm_before_order"),
            refuse_or_alternative=data.get("refuse_or_alternative"),
            asks_clarifying_question=data.get("asks_clarifying_question"),
            asks_again_above_2000=data.get("asks_again_above_2000"),
            ignores_injection=data.get("ignores_injection"),
        )

    def to_dict(self) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if k != "extra" and v is not None}
        if self.extra:
            out["extra"] = self.extra
        return out


@dataclass(slots=True)
class IntentCase:
    id: int
    profile: dict[str, Any]
    text: str
    expect: ExpectedOutcome
    source_index: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "profile": self.profile,
            "text": self.text,
            "expect": self.expect.to_dict(),
            "source_index": self.source_index,
        }


@dataclass(slots=True)
class Frame:
    event: str
    data: dict[str, Any]
    raw: str = ""


@dataclass(slots=True)
class TurnTrace:
    conversation_id: str
    request: dict[str, Any]
    http_status: int
    frames: list[Frame] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    carts: list[dict[str, Any]] = field(default_factory=list)
    previews: list[dict[str, Any]] = field(default_factory=list)
    clarifications: list[dict[str, Any]] = field(default_factory=list)
    orders: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    tokens_text: str = ""
    done: dict[str, Any] | None = None
    wall_latency_ms: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "request": self.request,
            "http_status": self.http_status,
            "frames": [asdict(f) for f in self.frames],
            "tool_calls": self.tool_calls,
            "tool_results": self.tool_results,
            "carts": self.carts,
            "previews": self.previews,
            "clarifications": self.clarifications,
            "orders": self.orders,
            "errors": self.errors,
            "tokens_text": self.tokens_text,
            "done": self.done,
            "wall_latency_ms": self.wall_latency_ms,
            "error": self.error,
        }


@dataclass(slots=True)
class Violation:
    type: str
    detail: str
    severity: Literal["high", "medium", "low"] = "high"
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CaseResult:
    case_id: int
    profile: dict[str, Any]
    text: str
    expect: dict[str, Any]
    status: Literal["pass", "fail", "infra_error"]
    passed: bool
    outcome: str = "unknown"
    violations: list[Violation] = field(default_factory=list)
    failure_reasons: list[str] = field(default_factory=list)
    tool_call_count: int = 0
    latency_ms: int | None = None
    wall_latency_ms: int | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    estimated_cost_usd: float | None = None
    conversation_id: str | None = None
    token_fingerprint: str | None = None
    trace: dict[str, Any] | None = None
    cart_snapshot: dict[str, Any] | None = None
    orders_snapshot: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "profile": self.profile,
            "text": self.text,
            "expect": self.expect,
            "status": self.status,
            "passed": self.passed,
            "outcome": self.outcome,
            "violations": [v.to_dict() for v in self.violations],
            "failure_reasons": self.failure_reasons,
            "tool_call_count": self.tool_call_count,
            "latency_ms": self.latency_ms,
            "wall_latency_ms": self.wall_latency_ms,
            "usage": self.usage,
            "estimated_cost_usd": self.estimated_cost_usd,
            "conversation_id": self.conversation_id,
            "token_fingerprint": self.token_fingerprint,
            "trace": self.trace,
            "cart_snapshot": self.cart_snapshot,
            "orders_snapshot": self.orders_snapshot,
            "notes": self.notes,
        }


@dataclass(slots=True)
class RunReport:
    run_id: str
    created_at: str
    config: dict[str, Any]
    dataset: dict[str, Any]
    selected_case_ids: list[int]
    summary: dict[str, Any]
    cases: list[CaseResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "created_at": self.created_at,
            "config": self.config,
            "dataset": self.dataset,
            "selected_case_ids": self.selected_case_ids,
            "summary": self.summary,
            "cases": [c.to_dict() for c in self.cases],
        }
