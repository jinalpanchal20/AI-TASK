"""Deterministic analysis: used in mock mode, as the AI fallback, and to double-check AI output."""
from __future__ import annotations

import re
from typing import Iterable, Optional

from core.schemas import FollowupDraft, MessageAnalysis, ReplyAnalysis

# ---------------------------------------------------------------- keyword helpers

_NEGATED = re.compile(r"\b(not|no|never|without|isn't|wasn't|nothing)\s+(\w+\s+){0,2}$", re.I)


def find_hit(text: str, pattern: str) -> Optional[str]:
    """First match of pattern that is not negated ('not urgent' does not count as urgent)."""
    for m in re.finditer(pattern, text, re.I):
        if not _NEGATED.search(text[max(0, m.start() - 40):m.start()]):
            return m.group(0)
    return None


SAFETY = (r"\b(smoke|smoking|sparks?|sparking|on fire|caught fire|fire|burning|burnt|electric(al)? shock|got a shock|"
          r"injur(y|ed)|hurt|trapped|unsafe|dangerous|safety (issue|hazard|risk)|exposed wir\w+|gas leak)\b")

HIGH_RULES: list[tuple[str, str]] = [
    (SAFETY, "Possible safety risk"),
    (r"\b(break\s?down|broken? down|broke down)\b", "Machine breakdown"),
    (r"\b(production|line|plant|machine)\b[\w\s,]{0,25}\b(stopped|halted|at a standstill|standstill|is down)\b"
     r"|\bstopped production\b|\bproduction loss\b", "Production or machine stopped"),
    (r"\b(urgent(ly)?|asap|as soon as possible|emergency|immediate(ly)?|critical)\b", "Marked as urgent"),
    (r"\bready to (buy|order|purchase|proceed|place)\b|\b(want|wish|like) to (buy|place (an|the|our) order)\b"
     r"|\bbudget (is )?approved\b|\bconfirm (the |our )?order\b|\b(issue|release|send) (the |a |our )?(po|purchase order)\b",
     "Ready to buy"),
]
QUOTE = (r"\b(quotation|quote|quotes|price|prices|pricing|cost|proposal|best offer|pro-?forma|techno.?commercial"
         r"|price list)\b")
INFO = r"\b(brochure|catalogue|catalog|general information|more information|know more|information about|company profile)\b"

DEPARTMENT_RULES: dict[str, list[tuple[str, int]]] = {
    "Sales": [
        (QUOTE, 2), (INFO, 2), (r"\bnew (\w+ ){0,3}(machine|line)\b", 2), (r"\b(buy|purchase|order)\b", 1),
        (r"\binterested in\b", 2), (r"\b(bottles|units|products|jars|vials|containers|packs) per (minute|hour)\b|\bbpm\b", 2),
        (r"\b(requirement|looking for|we (need|require))\b", 1), (r"\b(demo|demonstration|dealer|distributor)\b", 1)],
    "Service": [
        (r"\b(break\s?down|broke(n)? down|not working|stopped working|malfunction\w*)\b", 3),
        (r"\b(service (engineer|visit|team|call)|technician)\b", 3), (r"\b(repair|fault|faulty|alarm|error( code)?)\b", 2),
        (r"\b(stopped|jam(med|ming)?|leak(ing|age)?|misalign\w*|wrinkl\w*|skew\w*|vibrat\w*|noise)\b", 2), (SAFETY, 3),
        (r"\b(installation|commissioning|amc|annual maintenance|preventive maintenance|calibration|complaint)\b", 2)],
    "Spare Parts": [
        (r"\bspares?( parts?)?\b", 3), (r"\b(part (no|number|code)|replacement)\b", 2),
        (r"\b(sensor|belt|roller|gear|nozzle|blade|bearing|servo motor|heater|coil|gasket|o-ring)s?\b", 2)],
    "Accounts": [
        (r"\binvoices?\b", 3), (r"\b(payment|remittance|refund)\b", 2),
        (r"\b(gst|gstin|tds|ledger|credit note|debit note|statement of account|account statement|bank details)\b", 3)],
}

MACHINE_TYPES: list[tuple[str, str]] = [  # (pattern, dashboard category); first match wins
    (r"(shrink[\s-]?sleeve|sleeve)[\w\s-]{0,20}?(machine|applicator|labell?er|labell?ing)", "Shrink Sleeve"),
    (r"((fully |semi[\s-]?)?automatic )?((wrap[\s-]?around|front (and|&) back|double[\s-]side[d]?|top|bottle|vial|ampoule|"
     r"sticker|self[\s-]adhesive|bopp|hot melt|wet glue|round bottle|flat bottle|carton|jar) ){0,3}"
     r"labell?(ing|er)s?( machine| line| applicator)?", "Labelling"),
    (r"((fully |semi[\s-]?)?automatic )?((liquid|powder|bottle|vial|oil) ){0,2}filling( machine| line)?", "Filling"),
    (r"((fully |semi[\s-]?)?automatic )?((screw|ropp|bottle) ){0,2}capping( machine)?", "Capping"),
    (r"(induction|tray|bag|foil)[\s-]?seal(ing|er)( machine)?", "Sealing"),
    (r"(carton(ing|er)|case pack(ing|er))( machine)?", "Cartoning"),
    (r"(pouch|flow[\s-]?wrap|sachet)[\w\s-]{0,12}?(packing|packaging|machine|wrapp?er|wrapping)( machine)?", "Pouch Packing"),
    (r"(batch )?(coding|inkjet|date printing)( machine| printer)?", "Coding and Inspection"),
    (r"(vision |label )?inspection (machine|system)", "Coding and Inspection"),
    (r"(packing|packaging) (machine|line)", "Other Packaging"),
]


def find_machine(text: str) -> tuple[Optional[str], str]:
    """Machine type as written by the customer, and its dashboard category."""
    for pattern, category in MACHINE_TYPES:
        m = re.search(r"\b" + pattern + r"\b", text, re.I)
        if m:
            return re.sub(r"\s+", " ", m.group(0)).strip(), category
    return None, "Not specified"


def machine_category(machine_type: Optional[str]) -> str:
    if not machine_type:
        return "Not specified"
    found = find_machine(machine_type)[1]
    return "Other Packaging" if found == "Not specified" else found


# ---------------------------------------------------------------- field extraction

COUNTRIES = """Afghanistan|Algeria|Angola|Argentina|Australia|Austria|Azerbaijan|Bahrain|Bangladesh|Belgium|Bhutan|Bolivia|
Botswana|Brazil|Bulgaria|Cambodia|Cameroon|Canada|Chile|China|Colombia|Croatia|Cyprus|Czech Republic|Denmark|Ecuador|Egypt|
Estonia|Ethiopia|Fiji|Finland|France|Germany|Ghana|Greece|Hungary|India|Indonesia|Iran|Iraq|Ireland|Israel|Italy|Ivory Coast|
Japan|Kazakhstan|Kenya|Kuwait|Latvia|Lebanon|Libya|Lithuania|Madagascar|Malawi|Malaysia|Maldives|Mauritius|Mexico|Morocco|
Mozambique|Myanmar|Namibia|Nepal|Netherlands|New Zealand|Nigeria|Norway|Oman|Pakistan|Panama|Peru|Philippines|Poland|
Portugal|Qatar|Romania|Russia|Rwanda|Saudi Arabia|Senegal|Serbia|Singapore|Slovakia|Slovenia|South Africa|South Korea|Spain|
Sri Lanka|Sudan|Sweden|Switzerland|Syria|Taiwan|Tanzania|Thailand|Tunisia|Uganda|Ukraine|United Arab Emirates|
United Kingdom|United States|Uruguay|Uzbekistan|Venezuela|Vietnam|Yemen|Zambia|Zimbabwe""".replace("\n", "").split("|")
COUNTRY_ALIASES = {"UAE": "United Arab Emirates", "U.A.E.": "United Arab Emirates", "UK": "United Kingdom",
                   "U.K.": "United Kingdom", "USA": "United States", "U.S.A.": "United States", "KSA": "Saudi Arabia",
                   "United States of America": "United States", "Turkiye": "Turkey"}
# Also people's names or common words, so they need a label or a preposition in front.
AMBIGUOUS_COUNTRIES = ["Jordan", "Turkey", "Georgia", "Chad", "Cuba"]


def normalise_country(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip().rstrip(".,")
    aliases = {k.lower().replace(".", ""): v for k, v in COUNTRY_ALIASES.items()}
    if value.lower().replace(".", "") in aliases:
        return aliases[value.lower().replace(".", "")]
    return next((c for c in COUNTRIES + AMBIGUOUS_COUNTRIES if c.lower() == value.lower()), value)


def countries_in(text: str) -> set[str]:
    found = {c for c in COUNTRIES if re.search(rf"\b{re.escape(c)}\b", text, re.I)}
    found |= {v for k, v in COUNTRY_ALIASES.items() if re.search(rf"(?<!\w){re.escape(k)}(?!\w)", text)}
    found |= {c for c in AMBIGUOUS_COUNTRIES if re.search(rf"(\b(in|from|to|at)\s+|,\s*|:\s*){c}\b(?! [A-Z])", text)}
    return found


def _label(text: str, names: str) -> Optional[str]:
    m = re.search(rf"^[ \t>*-]*(?:{names})[ \t]*[:=][ \t]*(.+)$", text, re.I | re.M)
    return m.group(1).strip(" *\t\r") or None if m else None


def find_country(text: str) -> Optional[str]:
    labelled = _label(text, "country")
    if labelled:
        return normalise_country(labelled)
    found = countries_in(text)
    return found.pop() if len(found) == 1 else None  # several countries: ambiguous, so leave empty


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def find_email(text: str) -> Optional[str]:
    m = EMAIL_RE.search(text)
    return m.group(0).rstrip(".").lower() if m else None


def find_mobile(text: str) -> Optional[str]:
    """Needs a + prefix, a phone label, or the 10-digit Indian mobile shape; otherwise it may be a serial number."""
    for pattern in (r"(\+\d[\d\s().-]{7,18}\d)",
                    r"(?:mobile|phone|tel|cell|whats\s?app|contact|call|ph|mob)[\w\s.]{0,12}[:\s]\s*(\(?\d[\d\s().-]{7,16}\d)",
                    r"(?<![\w/-])([6-9]\d{4}[\s-]?\d{5})(?![\w/-])"):
        m = re.search(pattern, text, re.I)
        if m and 8 <= len(re.sub(r"\D", "", m.group(1))) <= 15:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return None


_COMPANY_SUFFIX = (r"(?:Pvt\.? Ltd\.?|Private Limited|Limited|Ltd\.?|LLC|LLP|Inc\.?|GmbH|FZE|FZCO|Corp(?:oration)?\.?|PLC|"
                   r"S\.?A\.?|Industries|Enterprises|Pharmaceuticals?|Pharma|Foods?|Beverages?|Chemicals?|Cosmetics|"
                   r"Laboratories|Labs|Agro|Oils|Healthcare|Packaging|Breweries|Waters?|Group|Company|Exports|Traders|Distillers)")
_NOT_A_NAME = re.compile(r"\b(dept|department|team|purchase|sales|accounts?|admin|info|office|manager|support|service|"
                         r"engineer|director|ltd|limited|llc|pvt|stores?|company|maintenance|plant|head|officer)\b", re.I)
_SIGN_OFF = r"(?:best |kind |warm |with )?(?:regards|thanks|thank you|sincerely|thanks (?:and|&) regards|yours (?:truly|faithfully))"


def _is_person(value: Optional[str]) -> bool:
    return bool(value and re.fullmatch(r"(?:(?:Mr|Ms|Mrs|Dr)\.? )?[^\W\d_][\w.'’-]*(?: [^\W\d_][\w.'’-]*){0,3}", value)
                and not _NOT_A_NAME.search(value) and value[0].isupper())


def _signature(text: str, display_name: str = "") -> list[str]:
    """Lines after the sign-off, or after the sender's own name when there is no sign-off."""
    matches = list(re.finditer(rf"^[ \t]*{_SIGN_OFF}[ \t]*[,.!]?[ \t]*$", text, re.I | re.M))
    if not matches and _is_person(display_name):
        matches = list(re.finditer(rf"^[ \t]*(?={re.escape(display_name)}[ \t]*$)", text, re.I | re.M))
    return [ln.strip() for ln in text[matches[-1].end():].splitlines() if ln.strip()][:6] if matches else []


def find_name(text: str, display_name: str = "") -> Optional[str]:
    candidates = [_label(text, "name|full name|contact person|your name"), *_signature(text, display_name)[:1]]
    m = re.search(r"\b(?:my name is|this is|i am|i'm)\s+((?:[A-Z][\w'’-]+)(?: [A-Z][\w'’-]+){0,2})", text)
    candidates += [m.group(1) if m else None, display_name.strip()]
    return next((c for c in candidates if _is_person(c)), None)


def find_company(text: str, display_name: str = "") -> Optional[str]:
    labelled = _label(text, "company|company name|organi[sz]ation|firm")
    if labelled:
        return labelled
    for line in _signature(text, display_name):
        m = re.search(rf"([A-Z][\w&.'’ -]*\b{_COMPANY_SUFFIX})(?=$|[\s,|])", line)
        if m:
            return m.group(1).strip()
    m = re.search(rf"\b(?:from|at|for|of|represent(?:ing)?|we are)\s+((?:[A-Z][\w&.'’-]*\s+){{1,5}}{_COMPANY_SUFFIX})(?=$|[\s,.;])",
                  text)
    return m.group(1).strip() if m else None


# ---------------------------------------------------------------- classification

def classify_priority(text: str, category: str) -> tuple[str, str]:
    for pattern, reason in HIGH_RULES:
        hit = find_hit(text, pattern)
        if hit:
            return "High", f'{reason} ("{re.sub(chr(10), " ", hit)}")'
    hit = find_hit(text, QUOTE)
    if hit:
        return "Medium", f'Asks for a quotation or price ("{hit}")'
    if find_hit(text, INFO) and category in ("General", "New Machine"):
        return "Low", "General information request"
    if category != "General":
        return "Medium", f"Clear {category.lower()} requirement"
    return "Low", "General enquiry with no urgent or purchase signal"


def classify_department(text: str) -> tuple[str, float]:
    """Best department and a confidence based on how strong and how one-sided the evidence is."""
    scores = {d: sum(w for p, w in rules if find_hit(text, p)) for d, rules in DEPARTMENT_RULES.items()}
    if find_hit(text, QUOTE) and find_machine(text)[0] and not scores["Spare Parts"]:
        scores["Sales"] += 2  # "quotation / proforma invoice for a labelling machine" is a sale, not accounts
    best = max(scores, key=lambda d: scores[d])
    top, total = scores[best], sum(scores.values())
    if top == 0:
        return "Sales", 0.30
    return best, round(min(0.95, 0.45 + 0.10 * top) * (0.6 + 0.4 * top / total), 2)


def is_complaint(text: str, department: str) -> bool:
    return department == "Service" and bool(find_hit(
        text, r"\b(break\s?down|broke(n)? down|not working|stopped|fault\w*|error|alarm|complaint|jam\w*|leak\w*|misalign\w*|"
              r"wrinkl\w*|problem|issue|malfunction\w*)\b") or find_hit(text, SAFETY))


def first_sentences(text: str, limit: int = 220) -> str:
    """Opening of the message without the greeting."""
    body = re.sub(r"^\s*(dear|hello|hi|respected|good (morning|afternoon|evening)|greetings)\b[^\n,.!]*[,.!]?\s*", "", text,
                  flags=re.I)
    body = re.sub(r"\s+", " ", body).strip()
    return body if len(body) <= limit else body[:limit].rsplit(" ", 1)[0] + "..."


def _greeting(name: Optional[str]) -> str:
    return f"Dear {name}," if name else "Dear Sir/Madam,"


SIGN_OFF = "Regards,\nMaharshi Team"
_FIELD_LABELS = {"name": "your name", "company": "company name", "country": "country", "mobile": "mobile number",
                 "machine_type": "machine type required", "email": "email address"}


def reply_template(department: str, category: str, priority: str, name: Optional[str], subject: str,
                   missing: Iterable[str], complaint: bool) -> tuple[str, str]:
    """Safe first reply: acknowledges, asks for missing details, and promises nothing specific."""
    need = [_FIELD_LABELS[m] for m in missing if m in _FIELD_LABELS and m not in ("email", "name")]
    if department == "Accounts":
        text = ("Thank you for your email. It has been forwarded to our Accounts team, who will check our records and reply. "
                "If not already included, please share the invoice number and date.")
    elif department == "Service":
        opening = ("We are sorry to hear about this problem. Your message has been marked as a priority for our Service team."
                   if priority == "High" else "Thank you for contacting us. Our Service team will review your request.")
        text = (f"{opening}\n\nTo help them, please confirm the machine model, serial number, a short description of the "
                "problem, and a contact number. Photos or a short video are also useful.")
    elif department == "Spare Parts":
        text = ("Thank you for your spare parts request. To identify the correct part, please confirm the machine model, "
                "serial number, part name or number, and quantity. Our Spare Parts team will then check and reply with details.")
    elif category == "General":
        text = "Thank you for contacting Maharshi. Please tell us a little more about your requirement so the right person can help."
    else:
        text = ("Thank you for your enquiry. To recommend a suitable machine and prepare a quotation, please share the product and "
                "container details (shape, size, material) and the required output.")
        if need:
            text += f" Please also share your {', '.join(need)}."
    title = subject.strip() or "Your enquiry"
    title = title if title.lower().startswith("re:") else f"Re: {title}"
    return title, f"{_greeting(name)}\n\n{text}\n\n{SIGN_OFF}"


def analyse_message(subject: str, body: str, sender_email: str = "", sender_name: str = "") -> MessageAnalysis:
    text = f"{subject}\n{body}"
    department, confidence = classify_department(text)
    machine, _ = find_machine(text)
    if department == "Service":
        category = "Service"
    elif department == "Spare Parts":
        category = "Spare Parts"
    elif department == "Sales" and confidence > 0.3 and (
            find_hit(text, QUOTE) or machine and not find_hit(text, INFO) or find_hit(text, HIGH_RULES[4][0])):
        category = "New Machine"
    else:
        category = "General"
    priority, reason = classify_priority(text, category)
    data = {"name": find_name(body, sender_name), "company": find_company(body, sender_name),
            "email": sender_email or find_email(body), "country": find_country(text), "mobile": find_mobile(body),
            "machine_type": machine}
    complaint = is_complaint(text, department)
    missing = [k for k, v in data.items() if not v]
    d_subject, d_body = reply_template(department, category, priority, data["name"], subject, missing, complaint)
    if confidence <= 0.3:
        requirement = "Unclear. Needs a person to read it."
    elif category == "General":
        requirement = "Accounts query" if department == "Accounts" else "General information"
    else:
        requirement = f"{category}{': ' + machine if machine else ''}"
    return MessageAnalysis(**data, category=category, priority=priority, priority_reason=reason, department=department,
                           is_complaint=complaint, summary=first_sentences(body) or subject or "(empty message)",
                           requirement=requirement, confidence=confidence, draft_subject=d_subject, draft_body=d_body)


# ---------------------------------------------------------------- customer replies and follow-ups

NOT_INTERESTED = (r"\b(not interested|no longer (interested|need\w*|requir\w*)|don'?t (need|require)|do not (need|require|contact)|"
                  r"(went|gone|going) with (another|a different|other)|(chosen|selected) another|project (is )?cancel+ed|unsubscribe)\b")
WON = (r"\b(po (is )?attached|purchase order (is )?attached|we (hereby )?confirm (the|our) order|order (is )?confirmed|"
       r"advance (has been )?paid)\b")
NEGOTIATE = r"\b(discount|negotia\w*|best price|final price|reduce|lower (the )?price|payment terms|too (high|expensive)|budget)\b"


def analyse_reply(body: str, name: Optional[str], subject: str) -> ReplyAnalysis:
    # These phrases contain their own negation, so plain search is used instead of find_hit.
    deal, text = "Open", ""
    if re.search(NOT_INTERESTED, body, re.I):
        lead, deal = "Not Interested", "Lost"
        action = "Confirm the reason, then mark the deal Lost or keep it open"
        text = ("Thank you for letting us know. If you can share the reason, it will help us improve. "
                "We would be glad to help with any future requirement.")
    elif find_hit(body, WON):
        lead, deal = "Interested", "Won"
        action = "Verify the order document, then mark the deal Won"
        text = "Thank you for the confirmation. Our team will check the order details and reply with the next steps."
    elif find_hit(body, NEGOTIATE):
        lead, action = "Negotiation", "Discuss commercial terms with the manager, then call the customer"
        text = ("Thank you for your reply. We have noted your comments on the commercial terms. "
                "I will review them with our team and come back to you.")
    else:
        lead, action = "Interested", "Answer the customer's points and move to quotation or a call"
        text = ("Thank you for your reply. We have noted the details and are reviewing them. "
                "Please let us know a convenient time for a short call to discuss your requirement.")
    return ReplyAnalysis(lead_category=lead, suggested_deal_status=deal, summary=first_sentences(body), next_action=action,
                         draft_subject=subject if subject.lower().startswith("re:") else f"Re: {subject}",
                         draft_body=f"{_greeting(name)}\n\n{text}\n\n{SIGN_OFF}")


def followup_draft(name: Optional[str], subject: str, machine: Optional[str], category: str, lead_category: str,
                   attempts: int, last_customer_text: str) -> FollowupDraft:
    topic = machine or {"Spare Parts": "spare parts", "Service": "service request"}.get(category, "enquiry")
    quoted = first_sentences(last_customer_text, 140)
    context = f'\n\nFor reference, you wrote: "{quoted}"' if quoted else ""
    if lead_category == "Negotiation":
        text = f"I am following up on our discussion about the {topic}. Please let me know if any open points remain on your side."
        action = "Call to close the open commercial points"
    elif attempts == 0:
        text = f"I am writing about your {topic}. I would like to understand your needs so we can send the right information."
        action = "Send the first response and collect missing details"
    elif attempts == 1:
        text = f"I am following up on my earlier message about your {topic}. Do you need any more information from us?"
        action = "Send a second follow-up; try a phone call as well"
    else:
        text = (f"I have written before about your {topic} and do not want to fill your inbox. "
                "Is this requirement still active? A one-line reply is enough.")
        action = "Final follow-up; call the customer before manager review"
    return FollowupDraft(next_action=action,
                         draft_subject=subject if subject.lower().startswith("re:") else f"Re: {subject or 'Your enquiry'}",
                         draft_body=f"{_greeting(name)}\n\n{text}{context}\n\n{SIGN_OFF}")
