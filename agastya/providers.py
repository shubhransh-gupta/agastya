from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional

import httpx

from .config import AgastyaConfig
from .models import ActionType, AgentAction, ScreenState

SYSTEM_PROMPT = """You are Agastya, an ultra-fast macOS desktop assistant.
You observe the user's current screen (screenshot + active app/window) and execute their goal with minimal latency.

Respond with ONLY valid JSON (no markdown fences, no extra prose): either a single action object OR a JSON array of 1 to 4 deterministic consecutive actions to execute before re-observing the screen.

Action schema:
{
  "type": "click" | "double_click" | "right_click" | "move" | "type" | "hotkey" | "scroll" | "open_app" | "wait" | "ask_user" | "done",
  "x": 0.5,
  "y": 0.5,
  "normalized": true,
  "text": "text to type, app name for open_app, or message for ask_user/done",
  "submit": false,
  "keys": ["cmd", "l"],
  "dx": 0,
  "dy": 0,
  "seconds": 0.3,
  "reason": "brief explanation"
}

Speed & Accuracy Rules:
- Batch deterministic sequences when safe (e.g. [{"type":"open_app","text":"Google Chrome"},{"type":"hotkey","keys":["cmd","l"]},{"type":"type","text":"https://linkedin.com","submit":true}]).
- Set "submit": true on "type" when you want to press Return immediately after typing (e.g. URLs, search boxes).
- Coordinates x and y MUST be normalized floats between 0.0 and 1.0 (0.0,0.0 is top-left; 1.0,1.0 is bottom-right).
- Prefer "open_app" or "hotkey" over hunting for Dock icons.
- Use "ask_user" if login/credentials or clarification is needed.
- Use "done" as soon as the user's goal is visibly complete on screen.
"""


class ProviderError(RuntimeError):
    """Raised when an LLM provider request fails or returns an invalid response."""


def _strip_fences(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\[{].*?[\]}])\s*```", text, re.DOTALL)
    if fence_match:
        return fence_match.group(1)
    match = re.search(r"([\[{].*[\]}])", text, re.DOTALL)
    return match.group(1) if match else text


def extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parse a JSON object from raw model output, stripping markdown fences if present."""
    text = _strip_fences(raw_text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Model did not return valid JSON: {raw_text[:240]}") from exc
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        return parsed[0]
    if not isinstance(parsed, dict):
        raise ProviderError(f"Expected JSON object from model, got {type(parsed).__name__}")
    return parsed


def extract_action_batch(raw_text: str) -> List[AgentAction]:
    """Parse either a single action object or a batch array of actions from model output."""
    text = _strip_fences(raw_text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Model did not return valid JSON: {raw_text[:240]}") from exc

    if isinstance(parsed, dict):
        return [AgentAction.from_dict(parsed)]
    if isinstance(parsed, list):
        actions = [AgentAction.from_dict(item) for item in parsed if isinstance(item, dict)]
        if actions:
            return actions[:4]
    raise ProviderError(f"Expected JSON object or action array, got {type(parsed).__name__}")


def build_user_prompt(goal: str, screen: ScreenState, history: List[AgentAction]) -> str:
    hist_lines = []
    for idx, act in enumerate(history[-8:], start=1):
        hist_lines.append(f"{idx}. {act.type.value} ({act.reason or act.text or ''})")
    history_block = "\n".join(hist_lines) if hist_lines else "None yet."
    return (
        f"User Goal: {goal}\n"
        f"Active App: {screen.active_app or 'Unknown'}\n"
        f"Active Window: {screen.active_window or 'Unknown'}\n"
        f"Screen Resolution: {screen.width}x{screen.height}\n"
        f"Recent Actions:\n{history_block}\n\n"
        "Respond with JSON action or short action batch."
    )


class ModelClient:
    """Model-agnostic vision+text client with persistent HTTP connection pooling."""

    def __init__(self, config: AgastyaConfig, timeout: float = 45.0) -> None:
        self.config = config
        self.timeout = timeout
        self._http: Optional[httpx.AsyncClient] = None

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=self.timeout)
        return self._http

    async def aclose(self) -> None:
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        json: Dict[str, Any],
        max_attempts: int = 4,
    ) -> Dict[str, Any]:
        last_err = ""
        for attempt in range(max_attempts):
            try:
                resp = await client.post(url, headers=headers, json=json)
            except (httpx.RequestError, httpx.TimeoutException) as exc:
                last_err = f"Network/timeout error: {exc}"
                if attempt == max_attempts - 1:
                    raise ProviderError(last_err) from exc
                await asyncio.sleep(1.0 * (2 ** attempt))
                continue
            if resp.status_code < 400:
                return resp.json()
            last_err = f"API error {resp.status_code}: {resp.text[:300]}"
            if resp.status_code not in {429, 502, 503, 504} or attempt == max_attempts - 1:
                raise ProviderError(last_err)
            await asyncio.sleep(1.0 * (2 ** attempt))
        raise ProviderError(last_err)

    async def plan_next_actions(
        self,
        goal: str,
        screen: ScreenState,
        history: List[AgentAction],
    ) -> List[AgentAction]:
        provider = self.config.provider.lower()
        model = self.config.resolved_model()
        api_key = self.config.resolved_api_key()
        base_url = self.config.resolved_base_url()
        prompt = build_user_prompt(goal, screen, history)

        if provider == "demo":
            return self._plan_demo_actions(goal, history)
        if provider == "gemini":
            raw = await self._call_gemini(model, api_key, base_url, prompt, screen)
        elif provider == "anthropic":
            raw = await self._call_anthropic(model, api_key, base_url, prompt, screen)
        else:
            raw = await self._call_openai_compatible(model, api_key, base_url, prompt, screen)

        return extract_action_batch(raw)

    def _plan_demo_actions(self, goal: str, history: List[AgentAction]) -> List[AgentAction]:
        """Deterministic offline scripted model (zero API key, zero network)."""
        if history:
            return [
                AgentAction(
                    type=ActionType.DONE,
                    text=f"Demo completed goal: {goal}",
                    reason="Scripted offline demo finished",
                )
            ]
        lower = goal.lower()
        if "scroll" in lower:
            return [
                AgentAction(type=ActionType.SCROLL, x=0.5, y=0.5, dy=-240, reason="Demo scroll down"),
                AgentAction(type=ActionType.DONE, text="Demo scrolled down", reason="Scripted demo complete"),
            ]
        return [
            AgentAction(type=ActionType.MOVE, x=0.5, y=0.5, reason="Demo center move"),
            AgentAction(type=ActionType.DONE, text=f"Demo simulated: {goal}", reason="Scripted demo complete"),
        ]

    async def ping(self) -> tuple[bool, str]:
        """Send a minimal text-only request to verify live provider connectivity."""
        provider = self.config.provider.lower()
        if provider == "demo":
            return True, "demo provider ready (offline)"
        model = self.config.resolved_model()
        api_key = self.config.resolved_api_key()
        base_url = self.config.resolved_base_url()
        try:
            if provider == "gemini":
                if not api_key:
                    return False, "Missing GEMINI_API_KEY"
                url = f"{base_url}/models/{model}:generateContent?key={api_key}"
                body = await self._post_with_retry(
                    self._get_http(),
                    url,
                    json={"contents": [{"parts": [{"text": "Reply with OK"}]}]},
                    max_attempts=1,
                )
                return bool(body.get("candidates")), "Gemini reachable"
            if provider == "anthropic":
                if not api_key:
                    return False, "Missing ANTHROPIC_API_KEY"
                url = f"{base_url}/messages"
                body = await self._post_with_retry(
                    self._get_http(),
                    url,
                    headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                    json={"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "OK"}]},
                    max_attempts=1,
                )
                return bool(body.get("content")), "Anthropic reachable"
            if provider not in {"ollama", "lmstudio"} and not api_key:
                return False, f"Missing API key for {provider}"
            url = f"{base_url}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            body = await self._post_with_retry(
                self._get_http(),
                url,
                headers=headers,
                json={"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "OK"}]},
                max_attempts=1,
            )
            return bool(body.get("choices")), f"{provider} reachable"
        except Exception as exc:
            return False, str(exc)

    async def plan_next_action(
        self,
        goal: str,
        screen: ScreenState,
        history: List[AgentAction],
    ) -> AgentAction:
        actions = await self.plan_next_actions(goal, screen, history)
        return actions[0]

    async def _call_gemini(
        self,
        model: str,
        api_key: str,
        base_url: str,
        prompt: str,
        screen: ScreenState,
    ) -> str:
        if not api_key:
            raise ProviderError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini provider.")
        url = f"{base_url}/models/{model}:generateContent?key={api_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {
                            "inlineData": {
                                "mimeType": screen.mime_type,
                                "data": screen.image_base64,
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        body = await self._post_with_retry(self._get_http(), url, json=payload)
        try:
            return body["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise ProviderError(f"Unexpected Gemini response format: {body}") from exc

    async def _call_anthropic(
        self,
        model: str,
        api_key: str,
        base_url: str,
        prompt: str,
        screen: ScreenState,
    ) -> str:
        if not api_key:
            raise ProviderError("Missing ANTHROPIC_API_KEY for Anthropic provider.")
        url = f"{base_url}/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": model,
            "max_tokens": 512,
            "system": SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": screen.mime_type,
                                "data": screen.image_base64,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        body = await self._post_with_retry(self._get_http(), url, headers=headers, json=payload)
        try:
            return body["content"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise ProviderError(f"Unexpected Anthropic response format: {body}") from exc

    async def _call_openai_compatible(
        self,
        model: str,
        api_key: str,
        base_url: str,
        prompt: str,
        screen: ScreenState,
    ) -> str:
        if not base_url:
            raise ProviderError(f"No base_url configured for provider '{self.config.provider}'.")
        if self.config.provider.lower() not in {"ollama", "lmstudio"} and not api_key:
            raise ProviderError(f"Missing API key for provider '{self.config.provider}'.")

        url = f"{base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload: Dict[str, Any] = {
            "model": model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{screen.mime_type};base64,{screen.image_base64}",
                            },
                        },
                    ],
                },
            ],
        }
        body = await self._post_with_retry(self._get_http(), url, headers=headers, json=payload)
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise ProviderError(f"Unexpected OpenAI-compatible response: {body}") from exc
