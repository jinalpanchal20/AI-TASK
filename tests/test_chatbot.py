"""Module 3: grounded answers and tickets."""
import pytest
from sqlalchemy import select

from core.db import session_scope
from core.models import Notification, Ticket
from core.schemas import ChatTurn, KBAnswer, Translation
from data.make_manual import build
from services import chatbot, kb


@pytest.fixture(autouse=True)
def manual(tmp_path):
    kb.add_document("manual.pdf", build(tmp_path / "manual.pdf").read_bytes())


def ticket():
    with session_scope() as s:
        return s.scalars(select(Ticket).order_by(Ticket.id.desc())).first()


@pytest.mark.parametrize("question,expected,page", [
    ("What does error code E12 mean?", "label roll is finished", 5), ("How do I clean the label sensor?", "dry soft cloth", 4),
    ("Can it label square bottles?", "not suitable for flat, oval or square", 2), ("Where is the serial number?", "name plate", 6)])
def test_answers_show_the_source(question, expected, page):
    a = kb.answer(question)
    assert expected in a.text and a.hit.source == f"manual.pdf, page {page}"


def test_answer_does_not_mix_two_faults():
    assert "guide rails" not in kb.answer("What does error code E12 mean?").text


@pytest.mark.parametrize("question", [
    "How do I replace the PLC motherboard?", "How do I fix error code E99?", "How do I bypass the safety guard?",
    "What voltage does the machine need?", "How do I replace the label sensor?", "How do I remove the conveyor belt?",
    "How often should I change the gearbox oil?", "What is the capital of France?"])
def test_unknown_answers_are_refused_and_escalated(question):
    assert kb.answer(question) is None
    reply = chatbot.respond({}, question)
    assert "will not guess" in reply and ticket().queue == "Service Team"


QUOTE = "Error code E12 means that the label roll is finished."


@pytest.mark.parametrize("bad", [
    dict(answer="Open the panel and bypass relay K4.", supporting_quote="Open the panel and bypass relay K4."),  # invented quote
    dict(answer="Load a new roll and wait 30 seconds.", supporting_quote=QUOTE),  # invented number
    dict(answer="Load a new roll and tighten the spindle.", supporting_quote=QUOTE),  # invented step
    dict(answer="Load a new roll.", supporting_quote=QUOTE, source_number=9), dict(answer="", supporting_quote=QUOTE),
    dict(answer="Maybe.", supporting_quote=QUOTE, answerable=False)])
def test_ai_answers_without_proof_are_rejected(ai, bad):
    ai(KBAnswer(**{"answerable": True, "source_number": 1, **bad}))
    assert kb.answer("What does error code E12 mean?") is None


def test_good_ai_answer_is_accepted(ai):
    ai(KBAnswer(answerable=True, answer="E12 means the label roll is finished. Load a new one.", source_number=1, supporting_quote=QUOTE))
    assert kb.answer("What does error code E12 mean?").hit.page == 5


def test_complaint_collects_all_details():
    state = {}
    chatbot.respond(state, "My machine has stopped working")
    assert ticket().status == "Awaiting Details"  # exists before the details are complete
    assert "phone number" in chatbot.respond(state, "Ravi Kumar")
    assert "does not look like" in chatbot.respond(state, "later")
    assert "model" in chatbot.respond(state, "9876543210")
    assert "serial" in chatbot.respond(state, "DEMO-LX100")
    assert "MH-0001" in chatbot.respond(state, "LX-2291")
    t = ticket()
    assert (t.ref, t.name, t.contact, t.machine_model, t.serial_number, t.status, t.category, t.queue) == (
        "MH-0001", "Ravi Kumar", "9876543210", "DEMO-LX100", "LX-2291", "Open", "Technical Issue", "Service Team")
    assert t.problem == "My machine has stopped working"


def test_safety_goes_straight_to_the_service_team():
    reply = chatbot.respond({}, "There is smoke and one operator got a shock")
    assert "stop using the machine" in reply and "Source" not in reply
    assert ticket().safety and ticket().queue == "Service Team"
    with session_scope() as s:
        assert s.scalars(select(Notification).where(Notification.kind == "safety")).one()


def test_safety_noticed_while_collecting_details():
    state = {}
    chatbot.respond(state, "I need spare parts")
    assert ticket().queue == "Spare Parts Team"
    chatbot.respond(state, "now there is fire")
    assert ticket().safety and ticket().queue == "Service Team"


def test_spare_parts_ticket_and_cancel():
    state = {}
    assert "Spare Parts Team" in chatbot.respond(state, "I need spare parts for my labeller")
    chatbot.respond(state, "cancel")
    assert state == {} and ticket().category == "Spare Parts" and ticket().status == "Awaiting Details"


def test_chat_is_stored():
    chatbot.chat("s1", "The conveyor is making noise")
    chatbot.chat("s1", "Ravi")
    assert len(chatbot.messages("s1")) == 4 and ticket().name == "Ravi"


def test_bad_uploads():
    for name, data in (("x.pdf", b"not a pdf"), ("x.exe", b"MZ"), ("x.txt", b"  ")):
        with pytest.raises(ValueError):
            kb.add_document(name, data)
    kb.add_document("../../manual.pdf", build().read_bytes())
    assert [d.filename for d, _ in kb.documents()] == ["manual.pdf"]  # replaced, not duplicated


# ---- escalation and other languages

def test_unknown_question_collects_details_and_escalates():
    """No answer in the manuals: say so, ask for name, model and serial number, then hand over the ticket."""
    first = chatbot.chat("e1", "How do I replace the PLC motherboard?")
    assert "will not guess" in first and "Source" not in first and "name" in first
    for answer in ("Ravi Kumar", "ravi@x.example", "DEMO-LX100"):
        chatbot.chat("e1", answer)
    assert "Service Team" in chatbot.chat("e1", "LX-2291")
    t = ticket()
    assert (t.name, t.contact, t.machine_model, t.serial_number, t.status, t.queue) == (
        "Ravi Kumar", "ravi@x.example", "DEMO-LX100", "LX-2291", "Open", "Service Team")
    assert "PLC motherboard" in t.problem


def test_answer_shows_who_made_it(ai):
    chatbot.chat("m1", "What does error code E12 mean?")
    assert chatbot.messages("m1")[-1]["mode"] == "Rules"
    ai(KBAnswer(answerable=True, answer="E12 means the label roll is finished. Load a new one.", source_number=1, supporting_quote=QUOTE))
    chatbot.chat("m2", "What does error code E12 mean?")
    assert chatbot.messages("m2")[-1]["mode"] == "Gemini"


def test_answer_in_the_language_of_the_user(ai):
    ai(ChatTurn(language="Hindi", english="What does error code E12 mean?"),
       KBAnswer(answerable=True, answer="E12 means the label roll is finished. Load a new one.", source_number=1, supporting_quote=QUOTE),
       Translation(text="E12 का मतलब है कि लेबल रोल खत्म हो गया है।\n\n*Source: manual.pdf, page 5*"))
    reply = chatbot.chat("h1", "एरर कोड E12 का क्या मतलब है?")
    assert "लेबल रोल" in reply and "manual.pdf, page 5" in reply


def test_translation_that_changes_a_code_is_not_shown(ai):
    ai(ChatTurn(language="Hindi", english="What does error code E12 mean?"),
       KBAnswer(answerable=True, answer="E12 means the label roll is finished. Load a new one.", source_number=1, supporting_quote=QUOTE),
       Translation(text="E21 का मतलब है...\n\n*Source: manual.pdf, page 5*"))
    assert "E12 means" in chatbot.chat("h2", "एरर कोड E12 का क्या मतलब है?")


def test_unknown_question_in_hindi_is_escalated(ai):
    ai(ChatTurn(language="Hindi", english="How do I replace the PLC motherboard?"), KBAnswer(answerable=False, answer="", source_number=0, supporting_quote=""),
       Translation(text="दस्तावेज़ों में जवाब नहीं मिला। टिकट MH-0001. आपका नाम?"))
    assert "MH-0001" in chatbot.chat("h3", "PLC मदरबोर्ड कैसे बदलें?")
    assert ticket().queue == "Service Team" and "PLC motherboard" in ticket().problem


def test_other_language_without_gemini_is_explained():
    assert "only in English" in chatbot.chat("h4", "मशीन बंद है")
