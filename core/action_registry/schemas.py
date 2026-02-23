from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class DraftMessageInput:
    content: str
    channel: Optional[str] = None


@dataclass(frozen=True)
class DraftPlanInput:
    title: str
    steps: List[str]


@dataclass(frozen=True)
class SummarizeEventsInput:
    user_id: str
    since_ts: Optional[str] = None
    limit: int = 200


@dataclass(frozen=True)
class LedgerQueryInput:
    user_id: str
    since_ts: Optional[str] = None
    limit: int = 200
    event_type: Optional[str] = None


@dataclass(frozen=True)
class SendMessageInput:
    channel: str
    content: str


@dataclass(frozen=True)
class CreateCalendarEventInput:
    title: str
    start_iso: str
    end_iso: str
    location: Optional[str] = None
    description: Optional[str] = None


@dataclass(frozen=True)
class SendFileInput:
    path: str


@dataclass(frozen=True)
class PostSocialInput:
    platform: str
    content: str
