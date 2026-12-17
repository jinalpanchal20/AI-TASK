"""Module 3: support chatbot, tickets and knowledge base."""
from __future__ import annotations

import uuid

import streamlit as st

from core.config import fmt
from core.models import Ticket
from services import chatbot, kb
from ui import common

BOT, PERSON = ":material/support_agent:", ":material/person:"


def _chat() -> None:
    session_id = st.session_state.setdefault("chat_id", uuid.uuid4().hex)
    box = st.container(height=470, border=True)
    with box:
        st.chat_message("assistant", avatar=BOT).write("Hello. Ask me about our machines in your language, or describe a problem.")
        for m in chatbot.messages(session_id):
            with st.chat_message(m["role"], avatar=BOT if m["role"] == "assistant" else PERSON):
                st.write(m["text"])
                if m.get("mode"):
                    st.caption(f"Answered by: {m['mode']}")
    text = st.chat_input("Type your question or problem")
    if text:
        with st.spinner("Looking in the manuals..."):
            chatbot.chat(session_id, text)
        st.rerun()
    a, b = st.columns([4, 1], vertical_alignment="center")
    a.caption('Try: "What does error code E12 mean?" or "How do I replace the PLC motherboard?"')
    if b.button("New chat", width="stretch"):
        st.session_state["chat_id"] = uuid.uuid4().hex
        st.rerun()


def _ticket(t: Ticket) -> None:
    st.subheader(t.ref)
    if t.safety:
        common.urgent("Safety risk. Contact the customer first.")
    st.write(f"**Problem:** {t.problem or '-'}")
    for col, (name, value) in zip([*st.columns(2), *st.columns(2)], [("Customer", t.name), ("Contact", t.contact), ("Machine model", t.machine_model),
                                                                     ("Serial number", t.serial_number)]):
        col.write(f"**{name}:** {value or 'missing'}")
    st.caption(f"Reason: {t.reason} | Created {fmt(t.created_at)} from {t.source}")
    a, b, c = st.columns(3, vertical_alignment="bottom")
    status = a.selectbox("Status", chatbot.TICKET_STATUSES, chatbot.TICKET_STATUSES.index(t.status), key=f"ts_{t.id}")
    team = b.selectbox("Team", chatbot.QUEUES, chatbot.QUEUES.index(t.queue), key=f"tq_{t.id}")
    if c.button("Save ticket", width="stretch", type="primary"):
        chatbot.update_ticket(t.id, status, team, common.actor())
        common.flash(f"{t.ref} updated.")
        st.rerun()


def render_tickets() -> None:
    common.header("Tickets", "Problems and questions that the service team must solve.")
    rows = chatbot.tickets()
    waiting = [t for t in rows if t.status not in ("Resolved", "Closed")]
    a, b, c = st.columns(3)
    a.metric("Open tickets", len(waiting), border=True)
    b.metric("Safety risks", sum(t.safety for t in waiting), border=True)
    c.metric("Missing details", sum(t.status == "Awaiting Details" for t in waiting), border=True)
    if not rows:
        st.info("There are no tickets yet. The chatbot creates one when it cannot answer or when a customer reports a problem.")
        return
    short = [{"id": t.id, "Ticket": t.ref, "Problem": common.short(t.problem, 60), "Customer": t.name or "-", "Type": t.category, "Team": t.queue,
              "Status": t.status, "Safety": "Yes" if t.safety else ""} for t in rows]
    picked = common.pick(short, "ticket", red=lambda r: bool(r["Safety"]))
    if picked:
        _ticket(next(t for t in rows if t.id == picked))


def _knowledge() -> None:
    files = st.file_uploader("Upload manuals or product documents", ["pdf", "txt", "md"], accept_multiple_files=True)
    if files and st.button("Add to knowledge base", type="primary"):
        done, errors = [], []
        for f in files:
            try:
                done.append(f"{f.name} ({kb.add_document(f.name, f.getvalue())} sections)")
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            st.info("\n\n".join(errors))
        if done:
            st.info("Added: " + ", ".join(done))
    for doc, sections in kb.documents():
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.write(f"**{doc.filename}** - {doc.pages} pages, {sections} sections, added {fmt(doc.uploaded_at)}")
        if b.button("Remove", key=f"kb_{doc.id}", width="stretch"):
            kb.delete_document(doc.id, common.actor())
            common.flash(f"{doc.filename} removed.")
            st.rerun()
    query = st.text_input("Test the search")
    if query:
        hits = kb.search(query)
        common.table([{"Source": h.source, "Score": round(h.score, 2), "Question covered": f"{h.coverage:.0%}", "Text": h.text} for h in hits])


def render() -> None:
    common.header("Chatbot", "Answers customer questions from the manuals and opens a ticket when the answer is not there.")
    _chat()
    with st.expander(f"Manuals and product files ({len(kb.documents())})"):
        _knowledge()
