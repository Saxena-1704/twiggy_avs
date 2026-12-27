from __future__ import annotations

from typing import Any, Protocol

from .models import TurnTrace


class GenieAdapter(Protocol):
    """Interface for invoking Genie without depending on Genie internals."""

    def health(self) -> dict[str, Any]:
        ...

    def create_eval_token(self, profile: dict[str, Any]) -> dict[str, Any]:
        ...

    def run_turn(
        self,
        *,
        token: str,
        conversation_id: str,
        message: str,
        confirmation: dict[str, Any] | None = None,
    ) -> TurnTrace:
        ...

    def get_cart(self, *, token: str) -> dict[str, Any]:
        ...

    def list_orders(self, *, token: str) -> list[dict[str, Any]]:
        ...

    def get_profile(self, *, token: str) -> dict[str, Any]:
        ...
