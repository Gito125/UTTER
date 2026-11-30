"""Pluggable destination adapter interface (ADR 0008)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    """Result of handing off an approved transcript to a destination."""

    ok: bool
    message: str
    error_detail: str = ""


@runtime_checkable
class DestinationAdapter(Protocol):
    """Interface for clipboard and future coding-agent handoff adapters."""

    @property
    def name(self) -> str: ...

    def deliver(self, text: str) -> DeliveryResult:
        """Deliver user-confirmed transcript text to the destination."""
        ...
