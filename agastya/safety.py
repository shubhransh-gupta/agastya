from __future__ import annotations

import re
from typing import Iterable, Tuple

from .models import ActionType, AgentAction, SafetyAssessment

_DESTRUCTIVE_TEXT_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\brm\s+-[a-zA-Z]*[rf]", re.I), "Destructive file deletion command (rm -rf)"),
    (re.compile(r"\bsudo\b", re.I), "Elevated privilege command (sudo)"),
    (re.compile(r"\bmkfs\b|\bdd\s+if=", re.I), "Disk formatting/raw write command"),
    (re.compile(r"\b(shutdown|reboot|halt)\b", re.I), "System power state command"),
    (re.compile(r"\bcurl\b.*\|\s*(sh|bash|zsh)", re.I), "Piping remote script directly to shell"),
)

_SENSITIVE_REASON_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(pay|payment|checkout|purchase|buy now|place order|transfer money|wire)\b", re.I),
     "Financial transaction or payment action"),
    (re.compile(r"\b(delete|erase|permanently remove|empty trash|close account)\b", re.I),
     "Permanent deletion or account removal"),
    (re.compile(r"\b(send email|send message|post tweet|publish)\b", re.I),
     "External communication or publishing action"),
    (re.compile(r"\b(cancel subscription|unsubscribe|revoke access|share publicly)\b", re.I),
     "Subscription cancellation or external sharing action"),
    (re.compile(r"\b(bank account|credit card|routing number|ssn|password reset)\b", re.I),
     "Sensitive financial or credential action"),
)


def assess_action_safety(action: AgentAction, active_app: str = "") -> SafetyAssessment:
    """Evaluate whether an AgentAction requires explicit user confirmation."""
    if action.type in (ActionType.WAIT, ActionType.DONE, ActionType.ASK_USER, ActionType.MOVE):
        return SafetyAssessment(requires_confirmation=False, risk_level="low")

    text_to_check = f"{action.text or ''} {action.reason or ''}".strip()

    for pattern, description in _DESTRUCTIVE_TEXT_PATTERNS:
        if action.text and pattern.search(action.text):
            return SafetyAssessment(
                requires_confirmation=True,
                risk_level="high",
                reason=description,
            )

    for pattern, description in _SENSITIVE_REASON_PATTERNS:
        if pattern.search(text_to_check):
            return SafetyAssessment(
                requires_confirmation=True,
                risk_level="high",
                reason=description,
            )

    if action.type == ActionType.HOTKEY:
        normalized_keys = {k.lower().strip() for k in action.keys}
        if {"cmd", "backspace"}.issubset(normalized_keys) and active_app.lower() in {"finder", "mail"}:
            return SafetyAssessment(
                requires_confirmation=True,
                risk_level="medium",
                reason=f"Delete shortcut in {active_app}",
            )

    return SafetyAssessment(requires_confirmation=False, risk_level="low")


def contains_blocked_pattern(text: str, patterns: Iterable[re.Pattern[str]]) -> bool:
    return any(p.search(text) for p in patterns)
