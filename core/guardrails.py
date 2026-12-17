"""Checks applied to AI output before anyone sees it."""
from __future__ import annotations

import re
from typing import Optional

from core import rules
from core.schemas import MessageAnalysis

_RISKY: list[tuple[str, str]] = [
    ("price", r"(?:(?:₹|\$|€|£|\b(?:rs|inr|usd|eur|gbp|aed)\b\.?)\s?\d[\d,.]*\s?(?:lakhs?|crores?|k|million)?)"
              r"|\b\d[\d,.]*\s?(?:rupees|dollars|euros|usd|inr|eur|aed|lakhs?|crores?)\b|\b\d+(?:\.\d+)?\s?%"),
    ("delivery or response time", r"\b(?:\d+|one|two|three|four|five|six|seven|ten|few|couple of)\s*(?:-|to)?\s*\d*\s*"
                                  r"(?:working |business )?(?:hours?|days?|weeks?|months?)\b"
                                  r"|\b(?:by|on|before) (?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
                                  r"|\b(?:today|tomorrow|tonight|next week|this week)\b"
                                  r"|\b\d{1,2}(?:st|nd|rd|th)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"),
    ("technical advice", r"\b(?:replace|adjust|reset|restart|tighten|loosen|lubricate|bypass|recalibrate|disconnect|"
                         r"re-?align|switch off|turn off|power off|open the (?:panel|cover|guard))\b"),
]


def draft_problem(draft: str, source: str) -> Optional[str]:
    """Return why a draft is unsafe: a price, date or technical instruction that the source text does not contain."""
    flat = re.sub(r"\s+", " ", source).lower()
    for label, pattern in _RISKY:
        for m in re.finditer(pattern, draft, re.I):
            if re.sub(r"\s+", " ", m.group(0)).strip().lower() not in flat:
                return f'unsupported {label}: "{m.group(0).strip()}"'
    return None


def safe_draft(ai: tuple[str, str], source: str, template: tuple[str, str]) -> tuple[str, str, str]:
    """(subject, body, note). Falls back to the safe template when the AI draft makes unsupported claims."""
    problem = draft_problem(f"{ai[0]}\n{ai[1]}", source)
    if problem:
        return template[0], template[1], f"AI draft replaced with a safe template ({problem})."
    return ai[0], ai[1], ""


def _grounded(value: str, text: str) -> bool:
    """Every meaningful word of the value must occur in the text."""
    words = re.findall(r"[^\W_]+", value.lower())
    source = set(re.findall(r"[^\W_]+", text.lower()))
    return bool(words) and all(w in source for w in words)


def ground_fields(a: MessageAnalysis, text: str, sender_email: str, sender_name: str) -> MessageAnalysis:
    """Remove any extracted contact value that the message does not contain. Missing is better than guessed."""
    haystack = f"{text}\n{sender_name}\n{sender_email}"
    digits = re.sub(r"\D", "", text)
    update: dict[str, Optional[str]] = {}
    for key in ("name", "company", "machine_type"):
        value = getattr(a, key)
        update[key] = value if value and _grounded(value, haystack) else None
    update["email"] = sender_email or (a.email.lower() if a.email and a.email.lower() in text.lower() else None)
    mobile = re.sub(r"\D", "", a.mobile or "")
    update["mobile"] = a.mobile if len(mobile) >= 8 and mobile in digits else None
    country = rules.normalise_country(a.country)
    update["country"] = country if country and (country in rules.countries_in(text) or _grounded(country, text)) else None
    return a.model_copy(update=update)


def enforce_priority(a: MessageAnalysis, text: str) -> MessageAnalysis:
    """The AI may not downgrade a message that the urgent-keyword rules classify as High."""
    level, reason = rules.classify_priority(text, a.category)
    if level == "High" and a.priority != "High":
        return a.model_copy(update={"priority": "High", "priority_reason": f"{reason} - raised by safety rule"})
    return a
