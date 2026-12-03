from __future__ import annotations

from typing import Iterator, Protocol

from ..models import Article


class Connector(Protocol):
    """A source of articles."""

    name: str

    def describe(self) -> dict:
        """Settings used for this run (stored with the run for traceability)."""
        ...

    def articles(self) -> Iterator[Article]:
        """Yield parsed articles."""
        ...
