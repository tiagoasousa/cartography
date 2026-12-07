"""Build-only fixture for loading native rules from a mounted folder."""

from dataclasses import replace

from cartography.rules.data.rules import RULES as builtins

RULES = (replace(builtins["mfa-missing"], id="external-smoke"),)
