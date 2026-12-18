# HisabAI: Prototype System Design

This document describes how to build the hackathon prototype of HisabAI. It is written to be read by an AI coding agent as well as by people. Read `docs/context.md` for the business rules, seed data and text copy. Read `docs/prompt.md` for the build instructions and the UI design system.

Facts about Sarvam APIs in this file were checked against docs.sarvam.ai on 18 December 2026. Model ids change often, so every model id is a config value, not a constant in code.

---

## 1. Goal and scope

Build a standalone web prototype, in Python, that shows the full HisabAI journey live in front of judges:

1. Shopkeeper photographs a handwritten khata page. The app turns it into a digital khata and asks about the entries it is unsure of.
2. Shopkeeper speaks: "Ramesh ko 300 udhaar likh do". The app reads it back, the shopkeeper confirms, the entry is saved.
3. Shopkeeper asks: "Ramesh ka kitna udhaar hai?". The app answers by voice. Shopkeeper says "reminder bhej do". The app confirms and sends a WhatsApp reminder with a payment link.
4. Shopkeeper photographs a supplier bill. The app records what the shop owes and by when.
5. Every evening the app prepares a batch of reminders. The shopkeeper approves the batch with one tap or one word.
6. A customer pays through the link or the shop QR. The khata updates by itself and the Soundbox says "₹300 mila, khata update ho gaya".
7. A payment from an unknown UPI name ("R KUMAR") triggers a one-tap question: "Is this Ramesh doodh wala?".
8. A customer replies "Monday ko dunga". The app saves the promise date and pauses reminders until then.
9. The loan screen shows the shop's cash gap and a working capital offer from a partner lender (demo values).

Out of scope for the prototype: real Paytm QR or settlement APIs, a real lender, real money, GST features, Account Aggregator, login and multi-tenant security. One merchant is enough.

---

## 2. Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser: demo stage"]
    SB["Soundbox panel"]
    MA["Merchant app (iframe /app)"]
    CP["Customer phone (iframe /customer/{id}/chat)"]
  end

  subgraph Server["FastAPI app (single process)"]
    R["Routers: pages, api, webhooks, events"]
    S["Services: khata, voice, scan, matching, reminders, replies, loan"]
    AI["AI layer: sarvam_client.py"]
    WA["whatsapp.py"]
    BUS["In-process event bus"]
    DB[("SQLite via SQLModel")]
  end

  SARVAM["Sarvam AI APIs: speech-to-text, text-to-speech, chat, Document AI"]
  META["WhatsApp Cloud API (optional)"]

  MA -- "HTMX / fetch" --> R
  CP -- "HTMX / fetch" --> R
  R --> S --> DB
  S --> AI --> SARVAM
  S --> WA --> META
  META -- "webhook" --> R
  S --> BUS -- "SSE /events" --> SB & MA & CP
```

Key ideas:

- **One Python process** serves the HTML pages, the JSON API, the WhatsApp webhook and a Server-Sent Events stream. Run uvicorn with one worker so the in-memory event bus works.
- **The demo stage** (`/`) shows three panels side by side: Soundbox (left), merchant phone (center), customer phone (right). The two phones are iframes of real mobile pages, so `/app` can also be opened on a real phone.
- **AI never does arithmetic.** Balances, totals, cash gap and loan size are computed in Python from the database. The AI only reads (handwriting, voice, replies) and understands intent. Spoken replies are built from database values.
- **The presenter drives everything by hand.** Voice comes from the real microphone, photos come from the real camera, and every step starts with a tap or a spoken command. Nothing sends or runs on a timer by itself during the demo. The only audio that plays automatically is the voice reply to the shopkeeper's own voice turn and the Soundbox line when a payment arrives.
- **Scan fixtures are opt-in.** Scans use Sarvam when a key is set and `DEMO_MODE=false`. If the AI is unavailable, recorded scan results are used only when `SAMPLE_DATA=true`; with sample data off, the scan reports an error instead of showing invented rows.

---

## 3. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.11 or newer | Team requirement |
| Web framework | FastAPI + Uvicorn | Async, simple, good for file uploads and SSE |
| Templates | Jinja2 | Server-rendered pages, no frontend build step |
| Interactivity | HTMX 2 + Alpine.js 3 (CDN) | Partial page updates and small UI state without a JS framework |
| Styling | Tailwind CSS via CDN (Play CDN) plus one `app.css` for custom tokens | Fast to build a modern look, no Node needed |
| Icons | Lucide (CDN) | Clean line icons |
| Charts | Chart.js (CDN), or plain CSS bars | Only 2 small charts needed |
| Database | SQLite + SQLModel | Zero setup, typed models |
| HTTP client | httpx | WhatsApp Cloud API and raw Sarvam REST if needed |
| Sarvam | `sarvamai` Python SDK (`pip install -U sarvamai`) | Official SDK for STT, TTS, chat, Document AI |
| Fuzzy matching | rapidfuzz | Match UPI payer names to khata names |
| Images | Pillow | Fix rotation, resize photos before upload |
| Realtime | sse-starlette | Push events to the three panels |
| Config | pydantic-settings + python-dotenv | Read `.env` |
| Time zones | zoneinfo + `tzdata` package | `tzdata` is required on Windows. All times in Asia/Kolkata |
| Tests | pytest | Unit tests for money, matching, reminder rules, date parsing |

`requirements.txt`:

```
fastapi
uvicorn[standard]
jinja2
python-multipart
sqlmodel
httpx
sarvamai
rapidfuzz
pillow
sse-starlette
pydantic-settings
python-dotenv
tzdata
pytest
```

---

## 4. Project structure

```
hisabai/
  app/
    main.py              # FastAPI app, mounts static, includes routers, startup seed
    config.py            # Settings from .env
    db.py                # engine, session, init_db()
    models.py            # SQLModel tables (section 6)
    schemas.py           # Pydantic request/response models and AI JSON schemas
    seed.py              # Demo data (see context.md, "Seed data")
    events.py            # In-process pub/sub for SSE
    money.py             # INR formatting (₹1,20,000 style), rounding helpers
    routers/
      pages.py           # HTML pages: stage, merchant app screens, pay page, customer chat
      khata.py           # customers, entries, balances
      scan.py            # khata page and supplier bill scans
      voice.py           # voice turns and confirmations
      reminders.py       # batches, single reminders
      payments.py        # simulated QR payments, pay link payments
      review.py          # "ask, don't guess" tasks
      loan.py            # loan readiness
      books.py           # CSV export
      webhooks.py        # WhatsApp webhook (GET verify, POST messages/statuses)
      demo.py            # reset demo data, demo controls
      sse.py             # GET /events
    services/
      sarvam_client.py   # ONLY place that talks to Sarvam. Has demo fallbacks.
      vision.py          # photo -> Document AI -> text -> structured rows
      stt.py             # audio -> transcript
      tts.py             # text -> audio (with local cache)
      llm.py             # chat completions with JSON schema output
      intents.py         # voice intent parsing, conversation state, reply text
      matching.py        # payment -> customer matching
      reminders.py       # selection rules, batch build, sending
      replies.py         # classify customer replies, promise dates
      loan.py            # readiness and cash gap math
      whatsapp.py        # WhatsApp Cloud API client + simulated channel
      audit.py           # write AuditEvent rows
    templates/
      base.html
      stage.html
      app/               # merchant screens (home, khata, customer, scan, bills, reminders, review, loan, settings)
      customer/chat.html # simulated WhatsApp chat
      pay.html           # demo payment page
      partials/          # HTMX fragments (cards, rows, toasts, action cards)
    static/
      css/app.css
      js/recorder.js     # MediaRecorder push-to-talk
      js/camera.js       # camera capture, preview, client-side resize
      js/stage.js        # SSE listener, Soundbox audio playback
      img/
      audio/cache/       # cached TTS wav files
  fixtures/
    khata_page_1.jpg     # photo of a real handwritten page (team provides)
    supplier_bill_1.jpg  # photo of a supplier bill (team provides)
    demo_ai_results.json # recorded AI outputs for DEMO_MODE
  tests/
  .env.example
  requirements.txt
  README.md
```

---

## 5. Configuration (`.env`)

```
# Sarvam
SARVAM_API_KEY=
SARVAM_STT_MODEL=saaras:v4
SARVAM_STT_MODE=transcribe
SARVAM_TTS_MODEL=bulbul:v3
SARVAM_TTS_SPEAKER=shubh
SARVAM_LLM_FAST=sarvam-105b-conversations   # voice turns, reasoning off, low latency
SARVAM_LLM_SMART=sarvam-105b                # optional, for hard extraction cases only
SARVAM_DOC_LANGUAGE=hi-IN
SCAN_TIMEOUT_SECONDS=60             # max wait for Document AI before failure or sample fixture

# WhatsApp Cloud API. Live delivery requires all three values and a public HTTPS BASE_URL.
WHATSAPP_TOKEN=
WHATSAPP_PHONE_NUMBER_ID=
WHATSAPP_VERIFY_TOKEN=hisabai-verify
WHATSAPP_API_VERSION=v23.0
WHATSAPP_TEMPLATE_NAME=            # approved utility template with four body variables
WHATSAPP_TEMPLATE_LANG=hi

# App
BASE_URL=http://localhost:8000     # public URL (cloudflared or ngrok) if a real phone must open pay links
DEMO_MODE=false                    # true = never call external APIs, use fixtures
SAMPLE_DATA=false                  # true = allow seeded demo data and fixture scan results
AUTO_BATCH=false                   # true = also prepare the reminder batch at 19:00 IST by itself
FAKE_NOW=                          # optional ISO time, e.g. 2026-12-19T18:30:00+05:30, so rehearsals at night are not blocked by quiet hours
DEMO_CUSTOMER_PHONE=               # test recipient only (91XXXXXXXXXX); live demo delivery is restricted to this number
TIMEZONE=Asia/Kolkata
QUIET_HOURS_START=21
QUIET_HOURS_END=9
```

---

## 6. Data model

All money is stored as **integer rupees** (`int`). All timestamps are timezone-aware in Asia/Kolkata. Every table has `id: int` (primary key) and `created_at`.

| Table | Fields | Notes |
|---|---|---|
| `Merchant` | shop_name, owner_name, phone, city, language (`hi-IN`/`ta-IN`/`en-IN`), upi_vpa, auto_thank_you (bool) | One row in the prototype |
| `Customer` | merchant_id, display_name (as written in khata, e.g. "Ramesh doodh wala"), name_latin (real name in Latin script, e.g. "Ramesh Kumar"), name_native (display name in Devanagari or Tamil script, used for speech), greeting_name (polite name used in messages, e.g. "Ramesh ji"), aliases (JSON list), upi_names (JSON list, normalized), phone, language, whatsapp_opt_in (bool), opt_in_at, reminders_paused (bool), paused_reason, promise_date (date, nullable), stopped (bool) | `upi_names` grows when the shopkeeper confirms a match |
| `LedgerEntry` | merchant_id, customer_id, kind (`UDHAAR` money given on credit, `PAYMENT` money received, `ADJUST`), amount, entry_date, source (`PHOTO`,`VOICE`,`MANUAL`,`QR`,`PAY_LINK`,`DEMO_LINK`), status (`CONFIRMED`,`NEEDS_REVIEW`), confidence (float), raw_text, scan_id (nullable), payment_id (nullable) | Balance = sum(UDHAAR) - sum(PAYMENT) + sum(ADJUST), confirmed rows only |
| `Scan` | merchant_id, kind (`KHATA`,`BILL`), image_path, image_sha256, status (`PENDING`,`PROCESSING`,`READY`,`FAILED`,`CONFIRMED`), doc_job_id, ocr_text, extracted_json, error | Cache results by image_sha256 |
| `Supplier` | merchant_id, name, gstin (nullable), phone (nullable) | |
| `Payable` | merchant_id, supplier_id, bill_number, bill_date, amount, due_date, due_date_assumed (bool), status (`OPEN`,`PAID`), scan_id | Due date defaults to bill_date + 15 days if missing, marked assumed |
| `Payment` | merchant_id, channel (`QR`,`PAY_LINK`,`DEMO_LINK`), payer_name, payer_vpa, amount, paid_at, matched_customer_id (nullable), match_score (float), status (`MATCHED`,`NEEDS_REVIEW`,`UNMATCHED`), pay_link_id (nullable) | `UNMATCHED` means a normal sale, not udhaar |
| `PayLink` | merchant_id, customer_id, token (random 22 chars), amount, status (`OPEN`,`PAID`,`EXPIRED`), reminder_id | Opened at `/pay/{token}` |
| `ReminderBatch` | merchant_id, prepared_at, status (`PENDING_APPROVAL`,`APPROVED`,`SKIPPED`), total_amount, count | |
| `Reminder` | merchant_id, customer_id, batch_id (nullable), amount, language, message_text, channel (`WHATSAPP`,`SIMULATED`), status (`DRAFT`,`APPROVED`,`SCHEDULED`,`SENT`,`DELIVERED`,`READ`,`FAILED`,`SKIPPED`), scheduled_for, sent_at, wa_message_id, pay_link_id, requested_by (`BATCH`,`VOICE`,`TAP`) | |
| `CustomerMessage` | merchant_id, customer_id, direction (`IN`,`OUT`), text, wa_message_id, intent (nullable), promise_date (nullable), handled (bool) | Feeds the chat panel |
| `ReviewTask` | merchant_id, kind (`ENTRY_CONFIRM`,`PAYMENT_MATCH`,`NAME_PICK`,`REPLY_DISPUTE`), question_text, options (JSON list of {label, value}), payload (JSON), status (`OPEN`,`ANSWERED`), answer | The "ask, don't guess" queue |
| `PendingAction` | merchant_id, kind (`ADD_UDHAAR`,`RECORD_PAYMENT`,`SEND_REMINDER`,`APPROVE_BATCH`), params (JSON), readback_text, expires_at, status (`WAITING`,`DONE`,`CANCELLED`,`EXPIRED`) | Created by voice, executed only after "haan" or a tap |
| `QrSale` | merchant_id, sale_date, amount, txn_count | Seeded daily totals for 6 months; used for loan readiness |
| `AuditEvent` | merchant_id, actor (`AI`,`SHOPKEEPER`,`CUSTOMER`,`SYSTEM`), action, details (JSON) | Every AI suggestion and every confirmation |

---

## 7. Core flows

### 7.0 Capture: microphone and camera

Both are manual. The app waits for the user.

**Microphone (push to talk), `static/js/recorder.js`:**

- A large mic button. Tap once to start, tap again to stop (also support press and hold). Show a live level meter and a timer while recording. Auto-stop at 25 seconds (Sarvam's sync limit is 30).
- Record with `MediaRecorder`. Use `audio/webm;codecs=opus` where supported (Chrome, Edge, Android) and fall back to `audio/mp4` (Safari). Sarvam accepts both.
- After stopping, upload to `POST /api/voice/turn`. Show the transcript as soon as it comes back, then the reply and the action card. Never act on audio the user did not record.
- Ask for mic permission on the first tap, with a short explanation. If permission is denied, show a text box ("Type instead").
- Browsers allow the mic only on `http://localhost` or HTTPS. To use a phone, open the app through a `cloudflared` or ngrok HTTPS URL.

**Camera ("Click photo"), `static/js/camera.js`:**

- On phones: `<input type="file" accept="image/*" capture="environment">` opens the native camera directly.
- On laptops: a camera sheet uses `navigator.mediaDevices.getUserMedia({video: {facingMode: "environment"}})` with a live preview, a Capture button, Switch camera and Retake.
- Always offer "Upload from gallery" as well.
- Show the photo before sending, with Retake and Use photo buttons.
- Before upload, draw the image on a canvas, scale the longest side to 2000 px and export JPEG at quality 0.85. The server still fixes EXIF rotation with Pillow.
- The camera also needs localhost or HTTPS.

### 7.1 Khata page scan

```mermaid
sequenceDiagram
  participant M as Merchant app
  participant API as FastAPI
  participant V as vision.py
  participant S as Sarvam Document AI
  participant L as Sarvam chat (FAST)
  M->>API: POST /api/scan/khata (image)
  API->>API: fix rotation, resize to max 2000px, sha256
  API-->>M: scan_id (status PROCESSING)
  API->>V: background task
  V->>S: doc_ai.parse(file, language, output_format="md", content_type="handwritten")
  loop until done (poll every 1.5 s, timeout SCAN_TIMEOUT_SECONDS = 60 s)
    V->>S: doc_ai.get_status(job_id)
  end
  V->>S: doc_ai.get_results(job_id)
  V->>L: OCR markdown + existing customer names -> JSON rows (schema 8.2)
  V->>API: save rows, mark low-confidence rows NEEDS_REVIEW
  API-->>M: SSE scan.ready -> show editable table
  M->>API: POST /api/scan/{id}/confirm (edited rows)
  API->>API: create or match customers, create LedgerEntry rows
```

Rules:

- Keep the stage wait short: structure the OCR text with the FAST model (reasoning off). Also try `client.doc_ai.extract` with the rows schema in one step, and keep it if it is faster and as accurate.
- If the scan has not finished within `SCAN_TIMEOUT_SECONDS` (60 s), use a fixture only when `SAMPLE_DATA=true`; with sample data off, report the scan failure instead.
- If the same image hash was scanned before, reuse the stored result (instant re-demo).
- A row goes to review (highlighted yellow, plus a `ReviewTask`) if any of these is true: confidence < 0.8, amount > ₹10,000, no amount found, or the name matches two existing customers.
- Name matching to existing customers: rapidfuzz `token_set_ratio` on `name_latin` and `aliases`, threshold 85. Between 60 and 85, ask the shopkeeper (`NAME_PICK`). Below 60, propose a new customer.
- Nothing is written to the ledger until the shopkeeper confirms the table.

### 7.2 Supplier bill scan

Same pipeline as 7.1 with `kind=BILL` and the bill schema (8.3). Creates or matches a `Supplier`, then a `Payable`. If there is no due date on the bill, set `bill_date + 15 days` and `due_date_assumed=true`, and show "Due date assumed. Change?" on the card.

### 7.3 Voice turn (push to talk)

```mermaid
sequenceDiagram
  participant M as Merchant app
  participant API as /api/voice/turn
  participant STT as Sarvam STT
  participant LLM as Sarvam chat (FAST)
  participant TTS as Sarvam TTS
  M->>API: audio (webm/opus, max 25 s) or text
  API->>STT: transcribe(file, model, mode, language_code)
  STT-->>API: transcript
  API->>LLM: transcript + context (last customer, pending action) -> intent JSON (schema 8.1)
  API->>API: resolve customer, read DB, build reply text from DB values
  API->>TTS: convert(reply_text, language_code, model, speaker)
  API-->>M: {transcript, reply_text, audio_b64, action_card}
```

Intent handling:

| Intent | Behaviour |
|---|---|
| `ASK_BALANCE` | Reply with balance and age from DB: "Ramesh doodh wala ka ₹1,200 baaki hai, 15 din se." Set `last_customer_id`. |
| `ADD_UDHAAR` | Create `PendingAction`. Read back: "Ramesh doodh wala, ₹300 udhaar. Sahi hai?" Show action card with Haan / Nahi. |
| `RECORD_PAYMENT` | Same as above with kind PAYMENT ("Ramesh ne ₹500 diye"). |
| `SEND_REMINDER` | Customer from slot, else `last_customer_id`. Check rules (section 7.5). Read back: "Ramesh doodh wala ko ₹1,200 ka reminder bhej doon?" On "haan", send now. |
| `PREPARE_BATCH` | Same as tapping "Prepare tonight's reminders". Speak the batch card: "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850." A following CONFIRM (with optional `exclude_customer_names`) approves it. |
| `ASK_SUMMARY` | `TOTAL_UDHAAR`, `TODAY_COLLECTION`, `TOP_DEBTORS`, `SUPPLIER_DUES`. All numbers from DB. |
| `CONFIRM` / `CANCEL` | Execute or cancel the latest `WAITING` pending action (expires after 2 minutes). |
| `UNKNOWN` | "Maaf kijiye, samajh nahi aaya. Aise boliye: Ramesh ka kitna udhaar hai?" |

Conversation state per merchant (in memory is fine): `last_customer_id`, `last_customer_at`, `last_intent`, `pending_action_id`.

Customer resolution: match the spoken name against `display_name`, `name_latin`, `aliases` and `name_native` with rapidfuzz. If exactly one customer scores 80 or more, use it. If several do and one of them is `last_customer_id` mentioned in the last 5 minutes, use that one. Otherwise ask with chips, "Ramesh doodh wala ya Ramesh Sharma?", and keep the intent waiting until the shopkeeper picks.

All business logic uses one clock function `now_ist()` that returns `FAKE_NOW` when it is set.

Reply text is built from templates (see `docs/context.md`, "Voice replies") for `hi-IN` and `en-IN`. For `ta-IN`, ask the FAST model to write the reply from a facts object, then check that every number in the facts appears unchanged in the output. If the check fails, fall back to the English template.

Never play balances on the Soundbox. Voice replies play only in the merchant app.

### 7.4 Payment matching (QR or pay link)

Inputs: `payer_name`, `payer_vpa`, `amount`, `channel`, optional `pay_link_id`.

The rule is "ask once, then remember". A UPI name is matched automatically only if it came through a pay link or the shopkeeper has confirmed that exact name before. Fuzzy scoring is used only to pick the best options for the question.

1. If `channel=PAY_LINK` or `DEMO_LINK`, the customer is known from the link. Auto-match.
2. Normalize the payer name: lowercase, collapse spaces, remove honorifics (ji, bhai, bhaiya, sir, shri, smt).
3. If the normalized name is in exactly one customer's `upi_names`, auto-match. (`upi_names` are stored normalized.)
4. Else, score candidates (customers with balance > 0):
   - `name_score` = max rapidfuzz `token_set_ratio` / 100 between the payer name and the customer's `name_latin` and `aliases`. If the payer name's first token is a single letter equal to the first letter of the customer's first name ("R KUMAR" vs "Ramesh Kumar"), use at least 0.7.
   - `amount_score` = 1.0 if amount equals the balance or the last reminder amount, 0.6 if amount < balance, else 0.
   - `score = 0.75 * name_score + 0.25 * amount_score`.
5. If the best score >= 0.55: create a `PAYMENT_MATCH` review task: "₹500 R KUMAR se aaya. Kya ye Ramesh doodh wala hai?" Options: the top two customers by score, plus "Normal sale". The payment is saved with status `NEEDS_REVIEW` and does not change any balance until answered.
6. Otherwise: `UNMATCHED` (normal sale).
7. When matched (auto or confirmed): add a `PAYMENT` ledger entry, add the normalized payer name to `customer.upi_names`, mark open pay links as paid if the amount covers them, cancel unsent reminders for that customer if the balance is now zero, emit `khata.updated`.
8. Always emit `soundbox.say` with "₹{amount} mila" (plus "khata update ho gaya" if matched). Never the balance.
9. If matched and `merchant.auto_thank_you` and the customer opted in, send a short thank-you message.

### 7.5 Reminders

**Selection rules (deterministic, in `services/reminders.py`):**

- Balance > 0.
- `whatsapp_opt_in = true` and `stopped = false` and `reminders_paused = false`.
- No reminder sent in the last 7 days.
- If `promise_date` is set, skip until the day after `promise_date`.
- The oldest unpaid udhaar is at least 3 days old.
- Rank by `amount * days_outstanding`, take at most 20.

**Evening batch:** in the prototype the batch is built only when the shopkeeper taps "Prepare tonight's reminders" (or says "aaj ke reminder taiyaar karo"). An optional 19:00 IST scheduler exists behind `AUTO_BATCH=true` and is off by default. Build a `ReminderBatch` with `Reminder` drafts and create a `PayLink` per reminder. Emit `batch.ready`. The merchant app shows a card: "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850." with three buttons: "Sabko reminder bhejein", "Pehle list dekh lein", "Aaj rehne dein". The shopkeeper can also say "haan, sabko reminder bhej dijiye" or "Ramesh ko mat bhejo".

**Single reminder by voice or tap:** skips the 7-day rule but warns: "2 din pehle reminder gaya tha. Phir bhi bhej doon?" Opt-in is still required. If it is quiet hours (21:00 to 09:00), offer to schedule for 09:00.

**Sending:** this prototype has no real payment-provider integration. Simulated pay links are opt-in (`SIMULATED_PAYMENTS=true`) and are clearly labeled; a click updates the local ledger but moves no real money. Live Cloud API delivery is therefore restricted to the configured test recipient (`DEMO_CUSTOMER_PHONE`) and requires the token, phone-number ID, approved template name, and public HTTPS `BASE_URL`. Other recipients remain in the local preview. Failed API calls remain `FAILED` and are not reported as sent.

### 7.6 Customer replies

Source: WhatsApp webhook, or the reply box in the simulated customer phone. Classify with the FAST model using schema 8.4. Pass today's date and weekday in IST so "Monday ko dunga" resolves to a date.

| Intent | Action |
|---|---|
| `PROMISE_TO_PAY` | Save `promise_date` (must be today to today + 60 days). Tell the shopkeeper: "Ramesh: Monday ({date}) ko denge". |
| `ALREADY_PAID` | Pause reminders, create `REPLY_DISPUTE` review task: "Ramesh keh rahe hain unhone de diya. Check karein?" |
| `DISPUTE` | Same as above. |
| `STOP` | Set `stopped=true`, `whatsapp_opt_in=false`. Confirm to the customer once. |
| `OTHER` | Show to the shopkeeper as a message. |

### 7.7 Loan readiness (deterministic, `services/loan.py`)

Inputs from DB, all in rupees:

- `monthly_sales` = average of the last 3 full months of `QrSale`.
- `udhaar_outstanding` = sum of positive customer balances.
- `repaid_30d` = sum of `PAYMENT` entries in the last 30 days.
- `repaid_via_paytm_30d` = the part of `repaid_30d` with source `QR` or `PAY_LINK`. Demo-link payments are excluded.
- `recovery_rate` = `repaid_30d / (repaid_30d + udhaar_outstanding)`.
- `payables_due_30d` = sum of open payables due in the next 30 days.
- `expected_collections_30d` = `udhaar_outstanding * recovery_rate`.
- `cash_gap` = `max(0, payables_due_30d - expected_collections_30d)`.

Suggested line:

```
raw = max(cash_gap * 1.2, monthly_sales * 0.2)
cap = min(monthly_sales * 0.5, 200000)
suggested = clamp(round_down_to(raw, 5000), 25000, cap)
```

Readiness checklist (all must pass for "Loan-ready"):

1. At least 3 months of Paytm QR sales.
2. Khata active for at least 4 weeks.
3. `recovery_rate` >= 0.30.
4. At least 20% of repaid udhaar came through Paytm (the verified signal).

Show a readiness score from 0 to 100 (25 points per checklist item, partial credit allowed) labelled "Loan readiness (not a credit score)". Loan sizing uses only Paytm-verified numbers (QR sales, udhaar repaid through Paytm) and supplier bills. Self-written khata numbers are shown for context only. The offer card says "Partner lender (demo)", shows amount, 6-month tenure, "Rate shown by lender" and a demo Key Fact Statement table with every value marked "Demo".

### 7.8 Soundbox panel

A device-style card on the stage. It listens for `soundbox.say` events, shows the amount on its small screen and plays the TTS audio. Browsers block autoplay until a user gesture, so the stage shows a one-time "Start demo" button, and the iframes use `allow="microphone; camera; autoplay"`. Lines: "₹300 mila" or "₹300 mila, khata update ho gaya". It never says a name with a balance.

---

## 8. AI layer

All Sarvam calls live in `services/sarvam_client.py`. Each public function has a `demo_*` fallback that returns fixture data. Log latency for each call.

### Sarvam API facts (checked 18 Dec 2026)

- SDK: `pip install -U sarvamai`, then `from sarvamai import SarvamAI` and `client = SarvamAI(api_subscription_key=settings.SARVAM_API_KEY)`. An async client `AsyncSarvamAI` has the same methods.
- REST base URL `https://api.sarvam.ai`, header `api-subscription-key: <key>`.
- **Speech to text:** `client.speech_to_text.transcribe(file=..., model="saaras:v4", mode="transcribe", language_code=...)`. `language_code` is a BCP-47 code such as `hi-IN`, `ta-IN`, `en-IN`, or `unknown` for auto-detect. Accepts WebM, WAV, MP3, OGG, MP4 and more. **Max 30 seconds per call**, so the recorder stops at 25 seconds. Response has `transcript` and `language_code`. Other modes: `translate`, `verbatim`, `translit`, `codemix`.
- **Text to speech:** `client.text_to_speech.convert(text=..., language_code="hi-IN", model="bulbul:v3", speaker="shubh")`. Max 2,500 characters. Response has `audios`, a list of base64 strings (WAV by default). Join and decode them. Supported languages: bn, en, gu, hi, kn, ml, mr, od, pa, ta, te (all `-IN`). `bulbul:v4-flash` is newer and cheaper but uses different speaker names (format `<name>_<lang>_<style>`), so keep model and speaker in config. Set `enable_preprocessing=True` so numbers and ₹ are read naturally.
- **Chat:** `client.chat.completions_v2(model=..., messages=[...], response_format={"type": "json_schema", "json_schema": {...}}, max_tokens=...)`. REST: `POST /v2/chat/completions` (OpenAI-compatible). Models: `sarvam-105b` (hybrid reasoning) and `sarvam-105b-conversations` (reasoning off, faster). Sarvam-M and Sarvam-30B are deprecated. Always set `max_tokens`. These models are text only. If `completions_v2` rejects these model ids or `json_schema`, call `client.chat.completions(...)` (v1, `POST /v1/chat/completions`, which serves both ids) with the same messages; if `json_schema` is not accepted there, use `{"type": "json_object"}` and validate with Pydantic. Run one real call of each API before the demo.
- **Document AI (Sarvam Vision):** async jobs only. `client.doc_ai.parse(file=[(filename, fileobj, mime)], language="hi-IN", output_format="md", content_type="handwritten")` returns a `job_id`. Poll `client.doc_ai.get_status(job_id=...)` until `completed` (or `partially_completed`, `failed`, `rejected`), then `client.doc_ai.get_results(...)`. Use `output_format="md"`, not `"markdown"`. Do not pass `model="sarvam-vision"` (the parse default `sarvam-vision-v1` is correct). Accepts JPG, PNG, PDF. Max 20 pages per parse request. On REST, Document AI accepts only the `api-subscription-key` header (no Bearer). `client.doc_ai.extract(file=..., schema=json.dumps(schema))` can return JSON directly; try it as an alternative to "parse + LLM" and keep whichever is more accurate on real pages.
- Errors: 402 means credits are used up (retrying will not help), 429 means rate limited (respect `Retry-After`).
- New accounts get ₹100 of free credits. Cache TTS audio by hash of (text, language, speaker) in `static/audio/cache/` to save credits during rehearsals.

The SDK may change. Before coding, check the installed version (`pip show sarvamai`) and the docs at docs.sarvam.ai (append `.md` to any docs URL for plain text). If an SDK method name differs, keep the same function signatures in `sarvam_client.py` and adapt inside.

### 8.1 Voice intent schema (FAST model, JSON schema output)

```json
{
  "type": "object",
  "properties": {
    "intent": {"type": "string", "enum": ["ADD_UDHAAR", "RECORD_PAYMENT", "ASK_BALANCE", "SEND_REMINDER", "PREPARE_BATCH", "ASK_SUMMARY", "CONFIRM", "CANCEL", "UNKNOWN"]},
    "customer_name": {"type": ["string", "null"]},
    "amount": {"type": ["integer", "null"]},
    "summary_type": {"type": ["string", "null"], "enum": ["TOTAL_UDHAAR", "TODAY_COLLECTION", "TOP_DEBTORS", "SUPPLIER_DUES", null]},
    "exclude_customer_names": {"type": "array", "items": {"type": "string"}}
  },
  "required": ["intent", "customer_name", "amount", "summary_type", "exclude_customer_names"],
  "additionalProperties": false
}
```

System prompt outline: you turn a shopkeeper's words (Hindi, Hinglish, Tamil or English) into one intent. Numbers may be spoken as words ("teen sau" = 300, "dedh hazaar" = 1500). "haan", "ha", "sahi hai", "bhej do", "aamaam" mean CONFIRM. "nahi", "mat", "cancel", "illa" mean CANCEL. Never invent a customer name. Include the list of existing customer display names and the last customer mentioned. Few-shot examples are in `docs/context.md`.

Validate the output: amount must be 1 to 1,00,000. If the LLM fails or times out (6 s), use a simple keyword fallback for CONFIRM and CANCEL.

### 8.2 Khata rows schema (FAST model by default)

```json
{
  "type": "object",
  "properties": {
    "rows": {"type": "array", "items": {
      "type": "object",
      "properties": {
        "name": {"type": "string"},
        "amount": {"type": "integer"},
        "kind": {"type": "string", "enum": ["UDHAAR", "PAYMENT", "UNCLEAR"]},
        "date": {"type": ["string", "null"], "description": "YYYY-MM-DD if written"},
        "raw": {"type": "string"},
        "confidence": {"type": "number"}
      },
      "required": ["name", "amount", "kind", "date", "raw", "confidence"],
      "additionalProperties": false
    }},
    "page_total": {"type": ["integer", "null"]}
  },
  "required": ["rows", "page_total"],
  "additionalProperties": false
}
```

Prompt notes: khata pages mix Hindi and English, use nicknames ("Pappu", "doodh wala", "2nd floor"), write "jama" or "mila" for money received and "baaki", "udhaar" or just a number for credit given. Return what is written, do not correct names. If `page_total` is written and does not equal the sum of rows, mark low confidence on all rows.

### 8.3 Supplier bill schema (FAST model by default)

Fields: `supplier_name`, `supplier_gstin` (nullable), `bill_number` (nullable), `bill_date` (nullable), `total_amount` (integer), `due_date` (nullable), `items` (optional list of `{name, qty, amount}`), `confidence`.

### 8.4 Customer reply schema (FAST model)

Fields: `intent` (`PROMISE_TO_PAY`, `ALREADY_PAID`, `DISPUTE`, `STOP`, `OTHER`), `promise_date` (YYYY-MM-DD or null), `note_for_shopkeeper` (one short line in the shopkeeper's language).

---

## 9. WhatsApp

  **Real mode** (requires `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TEMPLATE_NAME`, and a public HTTPS `BASE_URL`):

- Send: `POST https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_NUMBER_ID}/messages` with `Authorization: Bearer {WHATSAPP_TOKEN}`.
  - Reminders always use the approved utility template, including outside the 24-hour customer-service window. Its four body variables must match this order: greeting, shop name, amount, payment URL; include the STOP opt-out line in the approved template.
- Webhook: `GET /webhooks/whatsapp` echoes `hub.challenge` when `hub.verify_token` matches. `POST /webhooks/whatsapp` reads `entry[].changes[].value.messages[]` (incoming replies, `from`, `text.body`) and `statuses[]` (sent, delivered, read).
  - A public HTTPS URL is needed for pay links on a real phone. Use a deployed HTTPS URL or a secure tunnel and set `BASE_URL`.
- Demo setup: the Meta developer test number can message a few verified phones. Before the demo, the teammate's phone sends "hi" to the test number so free text works for 24 hours.

**Simulated mode** (default): messages appear in the customer phone panel. The panel has a reply box, so judges can type "Monday ko dunga" and watch the merchant app react.

Production note (not in prototype): the shop's own WhatsApp Business number would be connected through a Meta tech provider ("coexistence"). Confirm availability in India.

---

## 10. HTTP routes

Pages (HTML):

| Route | Purpose |
|---|---|
| `GET /` | Demo stage with three panels and a demo controls drawer |
| `GET /app` | Merchant home |
| `GET /app/khata`, `GET /app/khata/{customer_id}` | Customer list, customer detail |
| `GET /app/scan` | Scan khata page or bill |
| `GET /app/bills` | Supplier dues |
| `GET /app/reminders` | Tonight's batch and history |
| `GET /app/review` | Questions from the AI ("ask, don't guess") |
| `GET /app/loan` | Loan readiness and offer |
| `GET /app/settings` | Language, quiet hours, auto thank-you, opt-ins |
| `GET /customer/{customer_id}/chat` | Simulated WhatsApp chat |
| `GET /pay/{token}` | Demo payment page ("Demo payment. No real money moves."). Amount is pre-filled and can be lowered for a part payment |

API (JSON or HTMX partials):

| Route | Purpose |
|---|---|
| `POST /api/scan/khata`, `POST /api/scan/bill` | Upload photo, returns `scan_id` |
| `GET /api/scan/{scan_id}` | Status and extracted rows |
| `POST /api/scan/{scan_id}/confirm` | Save confirmed rows |
| `POST /api/voice/turn` | Audio (multipart) or `text` field. Returns transcript, reply text, audio, action card |
| `POST /api/voice/confirm` | `{pending_action_id, answer: "yes" or "no"}` |
| `POST /api/reminders/prepare` | Build tonight's batch now |
| `POST /api/reminders/batch/{id}/approve` | `{exclude_customer_ids: []}` |
| `POST /api/reminders/batch/{id}/skip` | Skip tonight |
| `POST /api/reminders/send` | `{customer_id, force: bool}` single reminder |
| `POST /api/payments/simulate` | `{payer_name, payer_vpa, amount}` QR payment |
| `POST /pay/{token}` | Pay link payment (demo) |
| `POST /api/review/{task_id}/answer` | `{value}` |
| `POST /api/customer/{customer_id}/reply` | Simulated WhatsApp reply |
| `GET /api/loan/readiness` | Readiness numbers |
| `GET /api/books/export.csv` | Ledger export |
| `POST /api/demo/reset` | Re-seed demo data |
| `GET /events` | SSE stream |
| `GET/POST /webhooks/whatsapp` | WhatsApp webhook |

---

## 11. Realtime events (SSE)

`GET /events` streams JSON events: `{type, data}`.

| Event | Who listens | Effect |
|---|---|---|
| `scan.ready` | Merchant app | Show the extracted table |
| `khata.updated` | Merchant app | Refresh balances and home cards |
| `review.created` | Merchant app | Show question card and badge |
| `batch.ready` | Merchant app | Show tonight's batch card |
| `reminder.sent` | Customer phone, merchant app | New chat bubble, status tick |
| `customer.reply` | Merchant app | Show reply and AI note |
| `soundbox.say` | Soundbox panel | Show amount, play audio URL |

Implementation: `events.py` keeps a list of `asyncio.Queue`s. `publish(type, data)` puts to every queue. The SSE endpoint yields from its own queue. Panels reload the relevant HTMX partial when an event arrives (`htmx.trigger(document.body, "khata-updated")`).

---

## 12. Demo mode and resilience

- Normal mode (default): real microphone, real camera, real Sarvam calls. Nothing is scripted.
- Scan fixtures are returned only when `SAMPLE_DATA=true` and live AI is disabled or fails. With `SAMPLE_DATA=false`, a missing key or failed scan is shown as an error instead of being replaced with sample rows.
- Backup for voice only: a small "Type instead" link under the mic opens a text box. Hidden "backup phrases" chips (behind a long-press on the mic sheet title) can send a ready phrase as text if the mic fails on stage. They are never shown by default. If TTS fails, use the browser `speechSynthesis` with a `hi-IN` voice.
- Any AI timeout shows a friendly toast and the manual path (type the amount, pick from a list). The demo must never get stuck.
- `POST /api/demo/reset` restores the starting state in under a second, so the demo can be repeated.

---

## 13. Privacy and safety in the prototype

- Voice audio is not stored. Only the transcript is saved in `AuditEvent`.
- Customer phone numbers in seed data are fake.
- Balances are never spoken on the Soundbox.
- Reminders go only to opted-in customers, never between 21:00 and 09:00, at most one per week from the batch.
- Every AI suggestion and every shopkeeper confirmation is written to `AuditEvent`. The settings screen shows the last 50 events ("What the AI did").
- The pay page says "Demo payment. No real money moves." Do not use Paytm's logo or trademarked assets. Use the HisabAI wordmark with Paytm-like colours.

---

## 14. Tests (pytest)

- `money.py`: `format_inr(120000) == "₹1,20,000"`.
- Balance math with mixed UDHAAR, PAYMENT, ADJUST and NEEDS_REVIEW rows.
- Matching: "R KUMAR" ₹500 against "Ramesh doodh wala" (upi_names empty) gives a review task; after confirming, the same payment auto-matches.
- Reminder selection: opt-in, 7-day rule, promise date, quiet hours, STOP.
- Reply parsing: with today fixed to Friday 18 Dec 2026, "Monday ko dunga" gives 2026-12-21 (use a stub LLM in tests).
- Loan readiness: the seeded merchant is loan-ready with the expected suggested amount.

---

## 15. Known limits

- Handwriting accuracy depends on the photo. Always keep the confirm step.
- Document AI is asynchronous and can take several seconds. Show progress, cache by image hash, and wait up to `SCAN_TIMEOUT_SECONDS` (60 s). Use fixtures only when sample data is enabled.
- The sync speech API takes at most 30 seconds of audio.
- WhatsApp free text needs an open 24-hour window, otherwise an approved template is required.
- Sarvam's docs do not state where API data is processed. For production, payment data must stay in India (RBI), so this needs confirmation or self-hosting of the open-weight models.
