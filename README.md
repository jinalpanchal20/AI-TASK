# Maharshi Automation

This app helps a labelling and packaging machinery company answer customers faster and miss no enquiry. It has five parts that share one
database:

1. **Enquiries:** collects each enquiry, finds the customer details, sets a priority and assigns a salesperson.
2. **Follow-ups:** reminds salespeople who to contact, writes the message and tells the manager when a lead is late.
3. **Chatbot:** answers from the machine manuals, shows the source, and opens a ticket when the answer is not there.
4. **Emails:** reads, sorts and answers emails by itself. Sensitive replies wait for a person.
5. **Home:** shows the key numbers and charts.

You can try everything without a Gemini key and without Gmail. No real email is sent until you turn sending on.

## Start in 3 steps

1. Install [Python 3.11 or newer](https://www.python.org/downloads/) and tick **Add to PATH**.
2. Double-click **run_demo.bat**. The first start takes a few minutes. Your browser then opens by itself.
3. On the Home page, click **Load demo data**, then **Simulate incoming email**.

To stop, close the black window. All demo people, companies and machines are invented.

## How it works

```mermaid
flowchart LR
    A[Gmail, website or simulate button] --> B[Save the message]
    B --> C[Gemini or Rules reads and sorts it]
    C --> D{Is the reply safe?}
    D -- Yes --> E[Sent automatically]
    D -- No --> F[Waits for approval]
    C --> G[Enquiry with salesperson and follow-up date]
    H[Chatbot question] --> I{Is the answer in the manuals?}
    I -- Yes --> J[Answer with source]
    I -- No --> K[Ticket for the Service Team]
```

Only email replies can be sent automatically. Replies to website enquiries and follow-up messages always wait for a person.

**Gemini or Rules.** Every result shows who made it. If Gemini is busy, the app tries again twice. If it still fails, simple built-in rules
do the work, so no message is lost.

**What happens to each email**

| Sent automatically | Waits for a person | Never answered |
|---|---|---|
| Acknowledgements | Prices, stock and delivery | No-reply addresses |
| Simple general enquiries | Technical questions and service requests | Automatic emails and newsletters |
| | Complaints and safety risks | Duplicates |
| | Invoices and payments | |
| | Unclear emails, emails not in English, and later emails in a conversation | |

## Six demo tests

Use a fresh start (steps 1 to 3 above).

| # | What to do | What should happen |
|---|---|---|
| 1 | **Emails:** open *Write your own test email* and click **Send this test email to the system** | "Sent automatically (simulated)". The reply is shown below the table |
| 2 | Click the same send button again, without changes | "Duplicate". No second reply |
| 3 | Change the text to `What is the price of a capping machine?` and send it | "Held: Asks about price, stock or delivery". The draft waits for **Approve** |
| 4 | Click **Simulate incoming email** until all 10 have arrived | Two urgent complaints are red and at the top. Both are held |
| 5 | **Chatbot:** ask `What does error code E12 mean?` | An answer from the manual, with "page 5" as the source |
| 6 | **Chatbot:** ask `How do I replace the PLC motherboard?`, then answer its questions | It says it will not guess, asks for your name, contact, machine model and serial number, and creates a ticket. See it on **Tickets** |

## Screenshots

All images come from the running app in Rules mode. `docs/take_screenshots.py` takes them again.

| Home | Enquiries |
|---|---|
| ![Home](docs/screenshots/1-home.png) | ![Enquiries](docs/screenshots/2-enquiries.png) |

| Emails | Email held for approval |
|---|---|
| ![Emails](docs/screenshots/3-emails.png) | ![Email held for approval](docs/screenshots/4-email-held.png) |

| Email answered automatically | Follow-ups |
|---|---|
| ![Email answered automatically](docs/screenshots/5-email-sent-automatically.png) | ![Follow-ups](docs/screenshots/6-follow-ups.png) |

| Chatbot: answer with source | Chatbot: ticket created |
|---|---|
| ![Chatbot answer](docs/screenshots/7-chatbot-answer.png) | ![Chatbot ticket](docs/screenshots/8-chatbot-ticket.png) |

| Tickets |
|---|
| ![Tickets](docs/screenshots/9-tickets.png) |

## Connect Gemini and Gmail

Open the file `.env` (made at the first start), fill in the lines below and start the app again. If a line is missing, copy it from
`.env.example`. Never share this file.

| Setting | Value |
|---|---|
| `GEMINI_API_KEY` | A free key from [Google AI Studio](https://aistudio.google.com/apikey) |
| `GMAIL_USER` and `GMAIL_APP_PASSWORD` | A **separate demo mailbox** and its [App Password](https://myaccount.google.com/apppasswords) |
| `DEMO_ALLOWED_EMAILS` | The only addresses that may receive email, with commas between them. Empty means nobody |
| `SEND_MODE` | `live` sends real email. `dry_run` only simulates it |

- **Use a separate mailbox.** The app reads every unread email in the inbox and marks it as read.
- The app checks Gmail every 30 seconds. Checking starts when the page is first opened in a browser.
- On the Gemini free tier, Google may use the content to improve its products. Do not use real customer data with it.
- Answers in other languages need Gemini. Rules understand only English.

## Requirement checklist

**Done** means it was run and checked. **Not Tested** means it is built, but it was not run against the real service.

| Task | Requirement | Status |
|---|---|---|
| 1. Enquiries | Save, find details, set priority, assign a salesperson, flag missing details | Done |
| | Read details with the real Gemini service | Not Tested (no key) |
| | Google Sheets copy | Not Tested (no account) |
| 2. Follow-ups | Due dates, reminders, manager escalation, message drafts, daily report | Done |
| 3. Chatbot | Answer from the manuals with the source, in English | Done |
| | Unknown question: no guess, collect details, create a ticket, escalate | Done |
| | Natural answers in the user's language with the real Gemini service | Not Tested (no key) |
| 4. Emails | Sort, draft, auto-send, hold, allowed addresses, no duplicates, no reply to automatic emails | Done |
| | Check for email every 30 seconds without clicks | Done with a stand-in mail server |
| | Read and send with a real Gmail account | Not Tested (no account) |
| 5. Home | Key numbers, charts, filters, auto refresh | Done |
| All | Gemini retry, then Rules | Done with a stand-in Gemini server |

## For developers

| Task | Command |
|---|---|
| Run the tests | `.venv\Scripts\python -m pytest` |
| Website form example | http://localhost:8000/form (API description: http://localhost:8000/docs) |
| Delete all data and load the demo again | `.venv\Scripts\python -m data.seed --reset` |
| Take the screenshots again | See the top of `docs/take_screenshots.py` |

| Folder | Content |
|---|---|
| `core/` | Settings, database, `llm.py` (the only file that calls an AI), rules and safety checks |
| `services/` | `intake`, `autoreply` (what may be sent), `inbox`, `drafts`, `mailer`, `followup`, `chatbot`, `kb`, `analytics`, `jobs` |
| `ui/` | One file per page |
| `tests/` | Automated tests |

Other settings, such as Google Sheets, PostgreSQL and follow-up days, are explained in `.env.example`.

## Limits

- There is no login, so the app opens only on this computer. Add a login before sharing it on a network.
- Scanned PDF manuals need text recognition first. Email attachments are listed but not read.
- The safety checks use keywords and Gemini. They lower the risk of a wrong automatic reply but cannot remove it.
