"""Create users, 30 demo enquiries and the demo manual. Start again with: python -m data.seed --reset

All people and companies are invented and use the reserved .example domain, so no email can reach a real person.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core import rules
from core.audit import audit
from core.config import settings, setup_logging, utcnow
from core.db import init_db, reset_db, session_scope
from core.models import Notification, RawMessage, User
from core.schemas import CONTACT_FIELDS
from data.make_manual import PATH, build
from services import followup, intake, kb

MARKER = "demo-data-loaded"
USERS = [("Priya Shah", "priya@maharshi-demo.example", "sales"), ("Arjun Mehta", "arjun@maharshi-demo.example", "sales"),
         ("Neha Joshi", "neha@maharshi-demo.example", "sales"), ("Vikram Rao (Manager)", "manager@maharshi-demo.example", "manager")]

# name, company, country, mobile, machine type, message, days ago, scenario
ROWS: list[tuple[str, str, str, str, str, str, float, str]] = [
    ("Rahul Verma", "Himalaya Spring Waters", "India", "+91 90000 00001", "Wrap around labelling machine", "Please send a quotation for our 500 ml water line.", 58, "won"),
    ("Fatima Noor", "Dhaka Pharma", "Bangladesh", "+880 1700 000002", "Vial labelling machine", "Need a quotation for a vial labelling machine.", 55, "lost"),
    ("John Mwangi", "Rift Valley Foods", "Kenya", "+254 700 000003", "Automatic filling machine", "Looking for a liquid filling machine for cooking oil. Please quote.", 52, "won"),
    ("Sara Ahmed", "Desert Rose Cosmetics", "United Arab Emirates", "+971 50 000 0004", "Front and back labelling machine", "We need price details for shampoo bottle labelling.", 49, "lost"),
    ("Kiran Patel", "Patel Agro Oils", "India", "+91 90000 00005", "Shrink sleeve machine", "We want to buy a sleeve machine, budget approved.", 46, "won"),
    ("Thabo Nkosi", "Cape Beverages", "South Africa", "+27 60 000 0006", "Capping machine", "Please send a proposal for screw capping.", 42, "noresp"),
    ("Maria Silva", "Porto Alimentos Foods", "Portugal", "", "Pouch packing machine", "Interested in a pouch packing machine for dry fruit.", 39, "lost"),
    ("Sanjay Gupta", "Shree Chemicals", "India", "+91 90000 00008", "Induction sealing machine", "Share the price for an induction sealer.", 36, "won"),
    ("Ahmed Hassan", "Nile Dairy Foods", "Egypt", "+20 100 000 0009", "Sticker labelling machine", "Request for quotation, 2 machines.", 33, "negotiation"),
    ("Linh Tran", "Saigon Herbal Pharma", "Vietnam", "+84 90 000 0010", "Cartoning machine", "We need a cartoning machine for tablet strips.", 30, "noresp"),
    ("Deepak Yadav", "Yadav Namkeen Foods", "India", "+91 90000 00011", "", "Please share your catalogue.", 28, "notint"),
    ("Suresh Babu", "Coastal Edible Oils", "India", "+91 90000 00012", "Automatic filling machine", "Need a quote for a 12 head filling line.", 26, "negotiation"),
    ("Grace Banda", "Lusaka Breweries", "Zambia", "", "BOPP labelling machine", "What is the cost of a BOPP labelling machine?", 23, "interested"),
    ("Farhan Malik", "Muscat Waters", "Oman", "+968 9000 0014", "Shrink sleeve machine", "Please send the best offer for a sleeve applicator.", 21, "won"),
    ("Meera Iyer", "Nilgiri Tea Exports", "India", "+91 90000 00015", "Sticker labelling machine", "Labelling machine for tea jars. Please send a quotation.", 19, "noresp"),
    ("Peter Schmidt", "Rhein Kosmetik GmbH", "Germany", "+49 150 0000016", "Top labelling machine", "Please provide pricing for top labelling of cartons.", 17, "interested"),
    ("Abdul Karim", "Karim Spices Traders", "Bangladesh", "+880 1700 000017", "Pouch packing machine", "Sachet packing for spices, need a quotation.", 15, "lost"),
    ("Ramesh Kumar", "Kumar Pharma", "India", "+91 90000 00018", "Ampoule labelling machine", "Our labelling machine has a fault, the label is skewed. Please arrange a service visit.", 13, "contacted"),
    ("Aisha Bello", "Lagos Juices Beverages", "Nigeria", "+234 800 000 0019", "Wrap around labelling machine", "We are ready to buy one wrap around labeller.", 11, "negotiation"),
    ("Nuwan Silva", "Kandy Tea Company", "Sri Lanka", "", "Inkjet coding machine", "Please send the price of a date coding machine.", 10, "contacted"),
    ("Pradeep Singh", "Punjab Distillers", "India", "+91 90000 00021", "Sticker labelling machine", "We need spare parts: timing belt and sensor for the labeller.", 9, "interested"),
    ("Hari Thapa", "Everest Noodles Foods", "Nepal", "+977 980 0000022", "Flow wrap packing machine", "Need details and quotation for noodle packing.", 8, "contacted"),
    ("Lucy Chen", "Straits Healthcare", "Singapore", "+65 8000 0023", "Vial labelling machine", "Please quote for vial labelling with inspection.", 7, "interested"),
    ("Vijay Desai", "Desai Agro", "India", "+91 90000 00024", "Automatic filling machine", "Pesticide bottle filling line required, please send a proposal.", 6, "new"),
    ("Yusuf Kaya", "Izmir Olive Oils", "Turkey", "", "Front and back labelling machine", "Need a quotation for flat olive oil bottles.", 5, "new"),
    ("Anil Reddy", "Deccan Breweries", "India", "+91 90000 00026", "Wet glue labelling machine", "Production stopped because of a labelling machine breakdown.", 4, "new"),
    ("Emma Wilson", "Kiwi Honey Exports", "New Zealand", "+64 20 000 0027", "", "Can you send a brochure and general information?", 3, "new"),
    ("Manoj Tiwari", "Ganga Pharma", "India", "+91 90000 00028", "Capping machine", "Please send a quotation for ROPP capping.", 2, "contacted"),
    ("Salim Juma", "Zanzibar Spices Exports", "Tanzania", "+255 700 000029", "Pouch packing machine", "Urgent requirement for a spice pouch packing machine.", 1, "new"),
    ("Kavita Rane", "Konkan Cashew Foods", "India", "", "Sticker labelling machine", "Looking for a semi automatic labelling machine for jars.", 0.2, "new"),
]
REPLIES = {
    "negotiation": "Thank you for the offer. Can you give a better discount and easier payment terms?",
    "interested": "Thank you. Please share more details and arrange a call this week.",
    "notint": "We are not interested at the moment, thank you.",
    "won": "We confirm the order. Purchase order attached.",
    "lost": "We have gone with another supplier for this project.",
}


def _enquiry(s: Session, row: tuple[str, str, str, str, str, str, float, str], index: int, now: datetime) -> None:
    name, company, country, mobile, machine, message, days, scenario = row
    at = now - timedelta(days=days)
    domain = company.lower().replace(" ", "") + ".example"
    data = {"name": name, "company": company, "country": country, "mobile": mobile, "machine_type": machine,
            "email": f"{name.split()[0].lower()}@{domain}", "message": message}
    subject = f"Website enquiry{': ' + machine if machine else ''}"
    raw = RawMessage(source="web_form", sender_email=data["email"], sender_name=name, subject=subject, body=message, payload=data,
                     received_at=at, saved_at=at, status="processed", attempts=1,
                     content_hash=intake.content_hash(data["email"], subject, message))
    s.add(raw)
    s.flush()
    fields: dict[str, Optional[str]] = {k: data[k] or None for k in CONTACT_FIELDS}
    # Classified with the same rules as live messages, from the message text only
    analysis = rules.analyse_message(subject, message, data["email"], name).model_copy(update=fields)
    enq = intake.create_enquiry(s, raw, analysis, "Demo data")

    def contact(after_hours: float) -> None:
        template = rules.followup_draft(name, subject, machine or None, enq.category, enq.lead_category, enq.attempts, message)
        followup.record_outbound(s, enq, template.draft_subject, template.draft_body, simulated=True,
                                 at=min(at + timedelta(hours=after_hours), now))

    if scenario == "new":
        return
    contact(2 + (index * 7) % 30)  # first response between 2 and 31 hours
    if scenario == "noresp":
        contact(24 * 4)
        contact(24 * 7)
    elif scenario in REPLIES:
        reply = REPLIES[scenario]
        followup.record_inbound(s, enq, f"Re: {subject}", reply, at + timedelta(days=days * 0.4), None,
                                rules.analyse_reply(reply, name, subject))
        if scenario in ("won", "lost"):
            enq.deal_status, enq.suggested_deal_status = scenario.capitalize(), None
        elif index % 2:
            contact(24 * days * 0.8)


def _team(s: Session) -> None:
    """Every enquiry needs an owner, so the demo team exists from the first start."""
    if not s.scalar(select(func.count(User.id))):
        s.add_all(User(name=n, email=e, role=r) for n, e, r in USERS)
        s.flush()


def is_loaded() -> bool:
    with session_scope() as s:
        return bool(s.scalar(select(Notification.id).where(Notification.dedupe_key == MARKER)))


def seed(reset: bool = False) -> None:
    """Load the demo data once per database. The app, API and scheduler may all call this at the same time."""
    init_db()
    if reset:
        reset_db()
    now = utcnow()
    try:
        with session_scope() as s:
            if s.scalar(select(Notification.id).where(Notification.dedupe_key == MARKER)):
                return
            # The unique key makes a second process wait here and then fail, instead of loading everything twice.
            s.add(Notification(kind="system", message="Demo data loaded", dedupe_key=MARKER))
            s.flush()
            _team(s)
            for i, row in enumerate(ROWS):
                _enquiry(s, row, i, now)
            audit(s, "demo_data_loaded", "", f"{len(ROWS)} enquiries")
    except IntegrityError:
        return
    if not PATH.exists():
        build()
    kb.add_document(PATH.name, PATH.read_bytes())


def bootstrap() -> None:
    """Start-up step shared by the app, the API and the scheduler."""
    init_db()
    if settings.demo_data:
        seed()
        return
    try:
        with session_scope() as s:
            if not s.scalar(select(func.count(User.id))):
                s.add(Notification(kind="system", message="Team created", dedupe_key="team-created"))  # blocks a second process
                s.flush()
                _team(s)
    except IntegrityError:
        pass


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="DELETE all data first, then load the demo data")
    seed(parser.parse_args().reset)
    print("Demo data is ready.")
