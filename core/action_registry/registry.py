from __future__ import annotations

from dataclasses import MISSING, dataclass, fields, is_dataclass
from typing import Any, Dict, List, Optional, Type, Union, get_args, get_origin, get_type_hints

from .action_types import ActionRisk
from .schemas import (
    CreateCalendarEventInput,
    DraftMessageInput,
    DraftPlanInput,
    LedgerQueryInput,
    PostSocialInput,
    SendFileInput,
    SendMessageInput,
    SummarizeEventsInput,
)


@dataclass(frozen=True)
class ActionSpec:
    name: str
    risk: ActionRisk
    description: str
    input_type: Type[Any]
    version: int = 1


class UnknownActionError(KeyError):
    pass


class ValidationError(ValueError):
    pass


class ActionRegistry:
    def __init__(self, *, register_builtins: bool = True):
        self._specs: Dict[str, ActionSpec] = {}
        if register_builtins:
            self._register_builtins()

    def register(self, spec: ActionSpec) -> None:
        if not isinstance(spec, ActionSpec):
            raise ValidationError("spec must be an ActionSpec instance.")
        if not spec.name or not isinstance(spec.name, str):
            raise ValidationError("ActionSpec.name must be a non-empty string.")
        if not isinstance(spec.risk, ActionRisk):
            raise ValidationError(f"ActionSpec.risk must be ActionRisk for {spec.name}.")
        if not is_dataclass(spec.input_type):
            raise ValidationError(f"ActionSpec.input_type must be a dataclass type for {spec.name}.")
        if spec.name in self._specs:
            raise ValidationError(f"Action already registered: {spec.name}")
        self._specs[spec.name] = spec

    def get(self, name: str) -> ActionSpec:
        spec = self._specs.get(name)
        if spec is None:
            raise UnknownActionError(f"Unknown action: {name}")
        return spec

    def validate(self, name: str, payload_dict: Dict[str, Any]) -> Any:
        if not isinstance(payload_dict, dict):
            raise ValidationError(f"Payload for action `{name}` must be a dict.")
        spec = self.get(name)
        return self._validate_dataclass(spec.input_type, payload_dict, action_name=name)

    def _register_builtins(self) -> None:
        self.register(
            ActionSpec(
                name="draft_message",
                risk=ActionRisk.GREEN,
                description="Create a message draft without sending it.",
                input_type=DraftMessageInput,
            )
        )
        self.register(
            ActionSpec(
                name="draft_plan",
                risk=ActionRisk.GREEN,
                description="Draft a plan/checklist for user review.",
                input_type=DraftPlanInput,
            )
        )
        self.register(
            ActionSpec(
                name="summarize_events",
                risk=ActionRisk.GREEN,
                description="Summarize event ledger entries for a user.",
                input_type=SummarizeEventsInput,
            )
        )
        self.register(
            ActionSpec(
                name="ledger_query",
                risk=ActionRisk.YELLOW,
                description="Query event ledger records (read-only preparatory action).",
                input_type=LedgerQueryInput,
            )
        )
        self.register(
            ActionSpec(
                name="send_message",
                risk=ActionRisk.RED,
                description="Send a real message to an external channel.",
                input_type=SendMessageInput,
            )
        )
        self.register(
            ActionSpec(
                name="create_calendar_event",
                risk=ActionRisk.RED,
                description="Create a calendar event.",
                input_type=CreateCalendarEventInput,
            )
        )
        self.register(
            ActionSpec(
                name="send_file",
                risk=ActionRisk.RED,
                description="Send a file attachment.",
                input_type=SendFileInput,
            )
        )
        self.register(
            ActionSpec(
                name="post_social",
                risk=ActionRisk.RED,
                description="Publish a social post.",
                input_type=PostSocialInput,
            )
        )

    def _validate_dataclass(self, cls: Type[Any], payload: Dict[str, Any], *, action_name: str) -> Any:
        if not is_dataclass(cls):
            raise ValidationError(f"Action `{action_name}` input type is not a dataclass.")
        type_hints = get_type_hints(cls)
        allowed_fields = {field.name for field in fields(cls)}
        extras = sorted(set(payload.keys()) - allowed_fields)
        if extras:
            raise ValidationError(
                f"Action `{action_name}` payload contains unexpected field(s): {', '.join(extras)}"
            )

        values: Dict[str, Any] = {}
        for field in fields(cls):
            field_name = field.name
            if field_name not in payload:
                if field.default is not MISSING:
                    values[field_name] = field.default
                    continue
                if getattr(field, "default_factory", MISSING) is not MISSING:  # type: ignore[attr-defined]
                    values[field_name] = field.default_factory()  # type: ignore[misc]
                    continue
                raise ValidationError(
                    f"Action `{action_name}` missing required field `{field_name}`."
                )
            values[field_name] = self._validate_value_type(
                payload[field_name],
                type_hints.get(field_name, field.type),
                action_name=action_name,
                field_name=field_name,
            )
        try:
            return cls(**values)
        except TypeError as error:
            raise ValidationError(f"Action `{action_name}` payload validation failed: {error}") from error

    def _validate_value_type(
        self,
        value: Any,
        annotation: Any,
        *,
        action_name: str,
        field_name: str,
    ) -> Any:
        origin = get_origin(annotation)
        args = get_args(annotation)

        if annotation is Any:
            return value

        if origin is Union:
            non_none = [arg for arg in args if arg is not type(None)]
            allows_none = len(non_none) != len(args)
            if value is None:
                if allows_none:
                    return None
                raise ValidationError(
                    f"Action `{action_name}` field `{field_name}` does not allow null."
                )
            last_error: Optional[Exception] = None
            for option in non_none:
                try:
                    return self._validate_value_type(
                        value, option, action_name=action_name, field_name=field_name
                    )
                except ValidationError as error:
                    last_error = error
                    continue
            raise ValidationError(
                f"Action `{action_name}` field `{field_name}` has invalid type."
            ) from last_error

        if origin in (list, List):
            if not isinstance(value, list):
                raise ValidationError(
                    f"Action `{action_name}` field `{field_name}` must be a list."
                )
            item_type = args[0] if args else Any
            return [
                self._validate_value_type(
                    item,
                    item_type,
                    action_name=action_name,
                    field_name=f"{field_name}[{idx}]",
                )
                for idx, item in enumerate(value)
            ]

        if annotation in (str, int, bool, float):
            if not isinstance(value, annotation):
                expected = getattr(annotation, "__name__", str(annotation))
                actual = type(value).__name__
                raise ValidationError(
                    f"Action `{action_name}` field `{field_name}` must be {expected}, got {actual}."
                )
            return value

        if is_dataclass(annotation):
            if not isinstance(value, dict):
                raise ValidationError(
                    f"Action `{action_name}` field `{field_name}` must be an object."
                )
            return self._validate_dataclass(annotation, value, action_name=action_name)

        # Fallback strict isinstance for other concrete types.
        if isinstance(annotation, type):
            if not isinstance(value, annotation):
                raise ValidationError(
                    f"Action `{action_name}` field `{field_name}` has invalid type."
                )
            return value

        return value
