"""Parsers that turn source formats into the normalized Article model."""

from .html import parse_html
from .docx import parse_docx
from .markdown import parse_markdown

__all__ = ["parse_html", "parse_docx", "parse_markdown"]
