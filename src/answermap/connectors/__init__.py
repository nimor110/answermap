"""Connectors: each one turns an external source into a list of Articles.

The core never imports a specific connector. New sources (OneDrive,
SharePoint, Semrush, Search Console API, ...) are added here as new modules
implementing the `Connector` protocol.
"""

from .base import Connector
from .crawler import WebCrawler
from .local_folder import LocalFolder

__all__ = ["Connector", "WebCrawler", "LocalFolder"]
