"""Token estimation and hosted context budget enforcement before every model call."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.providers.llm.capabilities import get_gateway_model_capability


def estimate_tokens(text: Any) -> int:
    """Fast conservative token estimator (~3.7 chars/token + framing overhead)."""
    if text is None:
        return 0
    if isinstance(text, str):
        raw = text
    else:
        raw = str(text)
    if not raw:
        return 0
    return max(1, int(math.ceil(len(raw) / 3.7)))


@dataclass(frozen=True)
class ContextBudgetCheck:
    fits: bool
    provider: str
    model: str
    hosted_context_limit: int
    safety_margin_tokens: int
    usable_limit: int
    estimated_total_tokens: int
    breakdown: dict[str, int]


class ContextBudgetManager:
    """Estimates and enforces model-specific hosted context limits cleanly."""

    def __init__(self, *, safety_margin: float | None = None) -> None:
        from research_core.config import PlatformSettings

        agents_cfg = PlatformSettings.from_env().agents
        self.safety_margin = (
            min(max(float(safety_margin), 0.0), 0.5)
            if safety_margin is not None
            else agents_cfg.context_safety_margin
        )

    def check(
        self,
        *,
        provider: str,
        model: str,
        system_prompt: str = "",
        context_text: str = "",
        tools_payload: Any = None,
        evidence_text: str = "",
        conversation_text: str = "",
        output_reserve_tokens: int = 2048,
    ) -> ContextBudgetCheck:
        cap = get_gateway_model_capability(provider, model)
        hosted_limit = cap.context_window
        margin_tok = int(math.ceil(hosted_limit * self.safety_margin))
        usable = max(512, hosted_limit - margin_tok)

        breakdown = {
            "system_prompt": estimate_tokens(system_prompt),
            "context": estimate_tokens(context_text),
            "tools": estimate_tokens(tools_payload) if tools_payload else 0,
            "evidence": estimate_tokens(evidence_text),
            "conversation": estimate_tokens(conversation_text),
            "output_reserve": max(0, int(output_reserve_tokens)),
        }
        total = sum(breakdown.values())
        return ContextBudgetCheck(
            fits=(total <= usable),
            provider=provider,
            model=model,
            hosted_context_limit=hosted_limit,
            safety_margin_tokens=margin_tok,
            usable_limit=usable,
            estimated_total_tokens=total,
            breakdown=breakdown,
        )

    def ensure_fits_or_trim(
        self,
        text: str,
        *,
        provider: str,
        model: str,
        system_prompt: str = "",
        output_reserve_tokens: int = 2048,
        raise_on_overflow: bool = False,
    ) -> str:
        check = self.check(
            provider=provider,
            model=model,
            system_prompt=system_prompt,
            context_text=text,
            output_reserve_tokens=output_reserve_tokens,
        )
        if check.fits:
            return text
        if raise_on_overflow:
            raise ResearchInputValidationError(
                f"Estimated context ({check.estimated_total_tokens} tokens) exceeds usable hosted limit "
                f"({check.usable_limit} tokens) for {provider}:{model}."
            )
        available_ctx_tokens = max(
            256,
            check.usable_limit - check.breakdown["system_prompt"] - check.breakdown["output_reserve"],
        )
        max_chars = int(available_ctx_tokens * 3.5)
        if len(text) <= max_chars:
            return text
        return text[: max(100, max_chars - 60)].rstrip() + "\n\n[Truncated cleanly to stay within hosted context budget]"
