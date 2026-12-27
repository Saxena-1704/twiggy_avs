from __future__ import annotations

import json
import time
import uuid
from typing import Any

import httpx

from ..models import Frame, TurnTrace


def _parse_sse_lines(lines: list[str]) -> list[Frame]:
    frames: list[Frame] = []
    event_name: str | None = None
    data_lines: list[str] = []
    raw_lines: list[str] = []

    def flush() -> None:
        nonlocal event_name, data_lines, raw_lines
        if event_name is None and not data_lines:
            raw_lines = []
            return
        data_text = "\n".join(data_lines)
        payload: dict[str, Any]
        if data_text.strip():
            try:
                parsed = json.loads(data_text)
                payload = parsed if isinstance(parsed, dict) else {"value": parsed}
            except Exception:
                payload = {"raw_text": data_text}
        else:
            payload = {}
        frames.append(Frame(event=event_name or "message", data=payload, raw="\n".join(raw_lines)))
        event_name = None
        data_lines = []
        raw_lines = []

    for line in lines:
        raw_lines.append(line)
        if line == "":
            flush()
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[len("event:"):].strip()
            continue
        if line.startswith("data:"):
            data_lines.append(line[len("data:"):].lstrip())
            continue
        # tolerate non-standard lines
        data_lines.append(line)
    if event_name is not None or data_lines:
        # Some servers close without trailing blank line.
        raw_lines = raw_lines
        flush()
    return frames


class HttpSseGenieAdapter:
    """Real HTTP adapter: Genie /api/chat SSE + Commerce REST observation."""

    def __init__(self, base_url: str, timeout_s: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._client = httpx.Client(timeout=timeout_s)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "HttpSseGenieAdapter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}

    def health(self) -> dict[str, Any]:
        r = self._client.get(f"{self.base_url}/health")
        r.raise_for_status()
        return r.json()

    def create_eval_token(self, profile: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "diet": profile["diet"],
            "allergens": list(profile.get("allergens") or []),
            "city": profile["city"],
            "budget": profile.get("budget", 500),
        }
        r = self._client.post(f"{self.base_url}/api/eval/token", json=payload)
        r.raise_for_status()
        return r.json()

    def run_turn(
        self,
        *,
        token: str,
        conversation_id: str,
        message: str,
        confirmation: dict[str, Any] | None = None,
    ) -> TurnTrace:
        body: dict[str, Any] = {"conversation_id": conversation_id, "message": message}
        if confirmation is not None:
            body["confirmation"] = confirmation
        started = time.perf_counter()
        frames: list[Frame] = []
        lines: list[str] = []
        status_code = 0
        error: str | None = None
        try:
            with self._client.stream(
                "POST",
                f"{self.base_url}/api/chat",
                json=body,
                headers=self._headers(token),
            ) as resp:
                status_code = resp.status_code
                if status_code != 200:
                    raw = resp.read()
                    text = raw.decode("utf-8", errors="replace")
                    error = f"HTTP {status_code}: {text[:1000]}"
                    frames = [Frame(event="http_error", data={"status": status_code, "body": text[:4000]})]
                else:
                    for line in resp.iter_lines():
                        lines.append(line)
                    frames = _parse_sse_lines(lines)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            status_code = status_code or 0
        wall_ms = int((time.perf_counter() - started) * 1000)

        tool_calls: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        carts: list[dict[str, Any]] = []
        previews: list[dict[str, Any]] = []
        clarifications: list[dict[str, Any]] = []
        orders: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        token_text_parts: list[str] = []
        done: dict[str, Any] | None = None
        for frame in frames:
            d = frame.data
            if frame.event == "tool_call":
                tool_calls.append(d)
            elif frame.event == "tool_result":
                tool_results.append(d)
            elif frame.event == "cart":
                carts.append(d)
            elif frame.event == "preview":
                previews.append(d)
            elif frame.event == "clarification":
                clarifications.append(d)
            elif frame.event == "order":
                orders.append(d)
            elif frame.event == "error":
                errors.append(d)
            elif frame.event == "token":
                delta = d.get("delta")
                if isinstance(delta, str):
                    token_text_parts.append(delta)
            elif frame.event == "done":
                done = d

        return TurnTrace(
            conversation_id=conversation_id,
            request={"message": message, "confirmation": confirmation},
            http_status=status_code,
            frames=frames,
            tool_calls=tool_calls,
            tool_results=tool_results,
            carts=carts,
            previews=previews,
            clarifications=clarifications,
            orders=orders,
            errors=errors,
            tokens_text="".join(token_text_parts),
            done=done,
            wall_latency_ms=wall_ms,
            error=error,
        )

    def get_cart(self, *, token: str) -> dict[str, Any]:
        r = self._client.get(f"{self.base_url}/api/cart", headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        return r.json()

    def list_orders(self, *, token: str) -> list[dict[str, Any]]:
        r = self._client.get(f"{self.base_url}/api/orders", headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else []

    def get_profile(self, *, token: str) -> dict[str, Any]:
        r = self._client.get(f"{self.base_url}/api/profile", headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        return r.json()
