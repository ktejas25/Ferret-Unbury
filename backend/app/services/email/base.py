"""Shared types and provider interface for Ferret-Unbury transactional emails."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict


class EmailDeliveryError(Exception):
    """Raised when an email provider fails or configuration is invalid."""


@dataclass(frozen=True)
class EmailPayload:
    """Normalized transactional email payload independent of transport provider."""

    to_email: str
    from_address: str
    subject: str
    plain_text: str
    html_body: str


class BaseEmailProvider(ABC):
    """Abstract email provider contract enabling pluggable providers without modifying auth code."""

    name: str

    @abstractmethod
    def send(self, payload: EmailPayload) -> None:
        """Dispatch the normalized email payload or raise EmailDeliveryError."""

    @abstractmethod
    def check_connectivity(self) -> Dict[str, Any]:
        """Verify provider credentials/connectivity without sending an end-user email."""
