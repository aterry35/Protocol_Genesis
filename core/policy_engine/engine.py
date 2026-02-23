from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from core.action_registry import ActionRegistry, ActionRisk


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_approval: bool
    risk: ActionRisk
    reason: str


class PolicyEngine:
    def __init__(self, registry: Optional[ActionRegistry] = None):
        self.registry = registry or ActionRegistry()

    def evaluate(
        self,
        action_name: str,
        payload: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> PolicyDecision:
        ctx = dict(context or {})

        spec = self.registry.get(action_name)
        # Reuse ActionRegistry validation and errors.
        self.registry.validate(action_name, payload)
        risk = spec.risk

        panic_state = bool(ctx.get("panic_state"))
        explicit_confirm = ctx.get("explicit_user_confirmation") is True

        if panic_state:
            if risk == ActionRisk.GREEN:
                return PolicyDecision(
                    allowed=True,
                    requires_approval=False,
                    risk=risk,
                    reason="panic_state: green action allowed",
                )
            if risk == ActionRisk.YELLOW:
                return PolicyDecision(
                    allowed=True,
                    requires_approval=True,
                    risk=risk,
                    reason="panic_state: yellow action requires approval",
                )
            return PolicyDecision(
                allowed=False,
                requires_approval=False,
                risk=risk,
                reason="panic_state: red action denied",
            )

        if risk == ActionRisk.GREEN:
            return PolicyDecision(
                allowed=True,
                requires_approval=False,
                risk=risk,
                reason="green action allowed",
            )

        if risk == ActionRisk.YELLOW:
            return PolicyDecision(
                allowed=True,
                requires_approval=True,
                risk=risk,
                reason="yellow action requires approval",
            )

        if explicit_confirm:
            return PolicyDecision(
                allowed=True,
                requires_approval=False,
                risk=risk,
                reason="red action allowed with explicit confirmation",
            )
        return PolicyDecision(
            allowed=False,
            requires_approval=True,
            risk=risk,
            reason="red action requires explicit confirmation",
        )
