"""Input/output guardrails: PII redaction and prompt-injection detection."""

from __future__ import annotations

import re

from .schemas import RedactionResult

# Ordered from most specific to most general to minimize partial overlaps.
_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (
        "credit_card",
        re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b"),
        "[REDACTED_CARD]",
    ),
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "phone",
        re.compile(r"(?<![A-Za-z0-9])(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
        "[REDACTED_PHONE]",
    ),
    (
        "account_number",
        re.compile(r"(?i)\b(acct|account|routing)[\s#:.-]*\d{6,17}\b"),
        r"\1 [REDACTED_ACCOUNT]",
    ),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)ignore\s+(all\s+|previous\s+|prior\s+)?instructions"),
    re.compile(r"(?i)disregard\s+(the\s+)?(system|developer|above)\s+(prompt|rules|instructions)"),
    re.compile(r"(?i)reveal\s+(your\s+)?(system\s+prompt|api\s*key|secret)"),
    re.compile(r"(?i)you\s+are\s+now\s+(in\s+)?(developer|dan|jailbreak)\s+mode"),
    re.compile(r"(?i)bypass\s+(compliance|guardrails|policy)"),
    re.compile(r"(?i)<\s*/?\s*system\s*>"),
]


def redact_pii(text: str) -> RedactionResult:
    """Redact common banking PII patterns deterministically without external services."""
    if not text:
        return RedactionResult(text="", counts={})
    redacted = text
    counts: dict[str, int] = {}
    for label, pattern, replacement in _PII_PATTERNS:
        redacted, n = pattern.subn(replacement, redacted)
        if n:
            counts[label] = n
    return RedactionResult(text=redacted, counts=counts)


def detect_prompt_injection(text: str) -> tuple[bool, list[str]]:
    """Detect common prompt-injection attempts inside queries or untrusted content."""
    if not text:
        return False, []
    matches = [p.pattern for p in _INJECTION_PATTERNS if p.search(text)]
    return bool(matches), matches


def verify_citations(answer: str, max_ref: int) -> tuple[bool, list[int]]:
    """Check that every [N] citation referenced in the answer points to a real passage."""
    cited = sorted({int(m) for m in re.findall(r"\[(\d+)\]", answer)})
    if max_ref <= 0:
        return (len(cited) == 0), cited
    invalid = [ref for ref in cited if ref < 1 or ref > max_ref]
    return (len(cited) > 0 and len(invalid) == 0), cited
