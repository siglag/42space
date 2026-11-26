"""The command-line interface: the only layer that parses arguments and prints."""

from space42.cli.app import HANDLERS, main
from space42.cli.parser import build_parser

__all__ = ["HANDLERS", "build_parser", "main"]
