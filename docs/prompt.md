# Prompt: Build the HisabAI Prototype

Copy everything below this line into your AI coding agent. Keep `docs/context.md` and `docs/system-design.md` in the same repo so the agent can read them.

---

## Your role

You are a senior full-stack engineer and product designer. Build a working, standalone web prototype of **HisabAI** in Python for a one-day hackathon demo in front of Paytm judges. It must look like a polished fintech product, run on a Windows laptop with a few commands, and work live with a real microphone and a real camera.

## Read these first

1. `docs/context.md`: business rules, seed data, sample inputs, voice phrases and all text copy. **Rules and data come from here.**
2. `docs/system-design.md`: architecture, data model, flows, Sarvam API details, routes, events. **Technical decisions come from here.**
3. `docs/details.md` section 13: the live demo script you are building for.

Do not invent rules, numbers or copy that conflict with these files. If something is missing, choose the simplest option and write it down in `README.md` under "Assumptions".

## What HisabAI does (one paragraph)

A voice and photo khata (udhaar ledger) for small Indian shopkeepers inside the Paytm merchant app. The shopkeeper clicks a photo of the handwritten notebook or speaks in Hindi, Tamil or English. Sarvam AI reads the handwriting, understands speech and answers by voice. WhatsApp reminders with a payment link go out only after the shopkeeper confirms. When a customer pays, the khata updates by itself and the Soundbox announces it. When unsure, the AI asks a one-tap question instead of guessing. Supplier bills, udhaar and QR sales together show the cash gap, and a partner lender offers a working capital loan (demo).

## Hard requirements

1. **Stack:** Python 3.11+, FastAPI, Uvicorn, Jinja2, HTMX 2, Alpine.js 3, Tailwind CSS (Play CDN), Lucide icons, SQLite with SQLModel, httpx, `sarvamai`, rapidfuzz, Pillow, sse-starlette, pydantic-settings, tzdata, pytest. No Node, no frontend build step, no React.
2. **Manual control.** The presenter does everything by hand. Voice comes from the real microphone (push to talk), photos from the real camera. Nothing sends or runs on a timer by itself. The evening batch runs only when the user taps "Prepare tonight's reminders" or asks by voice. Only two kinds of audio play automatically, because the user caused them: the voice reply right after the shopkeeper's own voice turn, and the Soundbox line when a payment arrives. Browsers block audio until the first click, so `/` shows a one-time "Start demo" button that unlocks audio, and the iframes use `allow="microphone; camera; autoplay"`.
3. **Real AI by default.** Use Sarvam's real APIs when `SARVAM_API_KEY` is set and `DEMO_MODE=false`. Use fixtures only when `SAMPLE_DATA=true` and live AI is disabled or fails. With `SAMPLE_DATA=false`, show a friendly failure and manual path instead of fabricated results.
4. **AI never does maths.** Balances, totals, ages, cash gap and loan size come from Python and the database. Spoken and written replies are filled from templates with database values.
5. **Confirm before writing or sending.** Follow rules R6 to R9 and R12 to R16 in `docs/context.md` exactly.
6. **Privacy rules.** The Soundbox never speaks a balance. No audio is stored. Every AI suggestion and every confirmation goes into the audit log.
7. **Brand safety.** Do not use Paytm's logo or any trademarked artwork. Use the HisabAI wordmark with Paytm-like colours. The pay page must say "Demo payment. No real money moves."
8. **Writing style in the UI and docs:** simple English, short sentences, Indian number format (₹1,20,000). Do not use em dashes or en dashes anywhere.
9. **Windows friendly.** Paths with `pathlib`, `tzdata` installed, and run commands for PowerShell in the README.

## Build order

Work in this order. After each milestone, run the app and the tests, and fix problems before moving on.

1. **Foundation.** Project structure from system design section 4. Config, DB models (section 6), `now_ist()` clock with `FAKE_NOW`, seed data exactly as `docs/context.md` section 4. Pytest that checks the numbers in `docs/context.md` section 4.7.
2. **Khata core.** Balances, FIFO age, customer list and detail screens, home screen cards with real seeded numbers.
3. **Demo stage.** `/` with three panels (Soundbox, merchant phone iframe, customer phone iframe), SSE `/events`, demo controls drawer, "Reset demo".
4. **Payments and matching.** Simulated QR payment form, matching rules (system design 7.4, rule R9), review tasks with one-tap answers, Soundbox announcement with TTS.
5. **Reminders.** Pay links, pay page with editable amount (part payment), single reminder, evening batch with approve, review and skip, simulated customer chat with reply box.
6. **Voice.** `recorder.js` push to talk, `/api/voice/turn`, intent parsing with JSON schema, customer resolution with "which one?" chips, pending actions with read-back, TTS replies, "Type instead" fallback.
7. **Camera and scans.** `camera.js`, khata page scan with Sarvam Document AI, editable confirm table with yellow low-confidence cells, new customer suggestion, supplier bill scan and payables.
8. **Customer replies.** Classification and promise dates, shopkeeper notes (copy in `docs/context.md` 7.4).
9. **Loan readiness.** Section 7.7 maths, checklist, readiness ring, cash gap card, offer card, demo KFS table.
10. **WhatsApp real mode** (only if time allows). Cloud API send, webhook verify and receive, delivery ticks. The simulated chat stays the default.
11. **Polish.** Animations, empty states, loading skeletons, error toasts, README, final test run, and a full rehearsal of the demo flow in `docs/context.md` section 8.

## Sarvam AI usage (summary, details in system design section 8)

- Client: `from sarvamai import SarvamAI`, `SarvamAI(api_subscription_key=...)`. Put every call in `app/services/sarvam_client.py`.
- Speech to text: `client.speech_to_text.transcribe(file=..., model="saaras:v4", mode="transcribe", language_code=...)`. Max 30 s per call, so stop recording at 25 s.
- Text to speech: `client.text_to_speech.convert(text=..., language_code="hi-IN", model="bulbul:v3", speaker="shubh", enable_preprocessing=True)`. Decode base64 from `audios`. Cache the audio files by hash.
- Chat: `client.chat.completions_v2(model="sarvam-105b-conversations" or "sarvam-105b", messages=[...], response_format={"type": "json_schema", ...}, max_tokens=...)`. If `completions_v2` rejects these model ids or `json_schema`, use `client.chat.completions(...)` (v1) with the same messages, or `{"type": "json_object"}` plus Pydantic validation.
- Document AI: `client.doc_ai.parse(file=[(name, fileobj, mime)], language="hi-IN", output_format="md", content_type="handwritten")`, then poll `get_status`, then `get_results`. It is asynchronous, so show progress, cache by image hash, and wait up to `SCAN_TIMEOUT_SECONDS` (60 s). Structure the text with the fast model.
- Model ids and speaker come from `.env`. Check `pip show sarvamai` and docs.sarvam.ai if a method name differs, and adapt inside `sarvam_client.py` only.

## Design direction

### Mood

A clean, modern Indian fintech app that feels trustworthy and friendly, in the style of today's best fintech and wallet app shots on Dribbble. Think of the patterns you see when searching Dribbble for "fintech app", "wallet app", "banking dashboard bento", "voice assistant app" and "merchant POS app": soft bento cards, big bold numbers, lots of white space, one strong gradient hero card, rounded corners, crisp line icons and small, smooth animations. Paytm's identity shows through its two blues: deep navy and bright sky blue.

### Colour tokens (put them in `static/css/app.css` as CSS variables and in the Tailwind config)

| Token | Value | Use |
|---|---|---|
| `--brand-navy` | `#002E6E` | Wordmark "Hisab", headings on light, nav active |
| `--brand-sky` | `#00BAF2` | Primary buttons, mic button, links, "AI" in wordmark |
| `--brand-sky-600` | `#0096D6` | Button hover and pressed |
| `--brand-sky-50` | `#E8F8FE` | Tinted backgrounds, selected chips |
| `--ink-900` | `#0B1B33` | Main text |
| `--ink-600` | `#4A5B76` | Secondary text |
| `--ink-400` | `#8A97AD` | Muted text, placeholders |
| `--canvas` | `#F3F7FC` | App background |
| `--surface` | `#FFFFFF` | Cards, sheets |
| `--line` | `#E3EAF4` | Borders, dividers |
| `--success` / `--success-50` | `#12B76A` / `#E7F8EF` | Paid, matched, sent |
| `--warning` / `--warning-50` | `#F5A524` / `#FFF6E5` | Needs review, assumed due date |
| `--danger` / `--danger-50` | `#E5484D` / `#FDECEC` | Errors, overdue over 30 days |
| Hero gradient | `linear-gradient(135deg, #002E6E 0%, #0057B8 55%, #00BAF2 100%)` | Main balance card, loan card header |
| Stage backdrop | `#071A3A` with a faint dot grid | Behind the three devices on `/` |

### Type

- Latin UI: **Plus Jakarta Sans** (Google Fonts), weights 400, 500, 600, 700, 800.
- Indian scripts: **Noto Sans Devanagari** and **Noto Sans Tamil** as fallbacks in the same font stack.
- All amounts use `font-variant-numeric: tabular-nums`. Hero amount 36 to 40 px, weight 800. Card titles 15 px, weight 600. Body 14 to 15 px. Small labels 12 px, weight 500, uppercase letter-spacing only for tiny section labels.
- Wordmark: "Hisab" in navy plus "AI" in sky blue, Plus Jakarta Sans 800. On dark backgrounds, "Hisab" is white.

### Shape, depth and spacing

- 4 px spacing grid. Card padding 16 to 20 px. Gap between cards 12 px.
- Radius: cards 20 px, sheets 28 px (top corners), buttons 14 px, chips and badges fully rounded, phone frame 48 px.
- Shadows: cards `0 1px 2px rgba(16,24,40,.04), 0 8px 24px rgba(0,46,110,.08)`. Floating mic button `0 10px 30px rgba(0,186,242,.45)`.
- Borders: 1 px `--line` on cards that sit on white.

### Components

- **Hero balance card** (gradient): "Udhaar baaki", ₹23,400 large, "41 customers" and a small sparkline of the last 30 days of repayments. A count-up animation when the number changes.
- **Bento stat tiles** (2 x 2): Supplier dues, Collected today, Questions for you (with a badge), Loan readiness (mini progress ring).
- **List rows**: avatar circle with initials (colour picked from a fixed palette by name hash), name and nickname, amount on the right, chips under the name ("15 din", "Reminder 3 din pehle", "Promise: Mon", "No WhatsApp", "Needs review").
- **Mic button**: round, 64 px, sky gradient, in the centre of the bottom nav. While recording it shows a pulsing ring, a timer and a live level meter. The voice sheet shows: transcript, the reply in large text, the voice reply (plays once automatically, with a replay button), and the action card.
- **Action card** (confirm): the read-back sentence in large text, two big buttons "Haan" (sky, filled) and "Nahi" (outline). For "which one?", one chip per customer.
- **Review card** ("ask, don't guess"): warning tint, a small "AI is not sure" label, the question, and big one-tap answers.
- **Camera sheet**: full-screen dark preview with a frame guide ("Fit the page inside"), a large white shutter button, Switch camera, Upload from gallery, then a preview with Retake and Use photo. While the AI reads, show the photo with a scanning shimmer and "Padh raha hai..." (reading).
- **Scan result table**: editable cells, yellow cells for low confidence, a "New customer" tag, and a sticky "Confirm and save" button.
- **Batch card**: "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850." Avatar stack of the 6 customers, and the three buttons "Sabko reminder bhejein", "Pehle list dekh lein", "Aaj rehne dein". "Pehle list dekh lein" opens a checklist with toggles.
- **Loan screen**: gradient header with the readiness ring (score out of 100), "Loan readiness (not a credit score)", a cash gap card with a simple bar comparing "Due to suppliers" and "Expected collections", a 6-month QR sales bar chart, the 4-item checklist with green ticks, and the offer card ("Offer from partner lender (demo)", ₹50,000, 6 months, "Rate shown by lender", "The lender decides") with a "View KFS (demo)" sheet.
- **Bottom nav** (merchant app): Home, Khata, Mic (centre), Reminders, Loan. Active item in navy with a small sky dot.
- **Toasts**: top of the phone screen, rounded, auto-hide after 3 s.
- **Skeleton loaders** for lists and cards while loading.

### The demo stage (`/`)

- Full-screen dark navy backdrop with a faint dot grid and a soft sky glow behind the centre phone.
- Top bar: HisabAI wordmark (white plus sky), the label "Prototype for Paytm Build for India AI Hackathon", and buttons "Reset demo" and "Demo controls".
- On first load, a centred "Start demo" button covers the stage. One click unlocks audio for the Soundbox and the phones, then it disappears.
- Three devices in a row, each with a small caption underneath:
  - Left: **Soundbox** drawn in CSS. A rounded dark speaker with a grille pattern, a small LED screen showing the last amount ("₹1,000"), and a glowing sky ring that animates while it speaks. Caption: "Soundbox at the counter".
  - Centre: **Merchant phone**, an iframe of `/app` in a 390 x 844 phone frame with a notch. Caption: "Shopkeeper (Paytm for Business)".
  - Right: **Customer phone**, an iframe of `/customer/{id}/chat` in a smaller frame, with a dropdown above it to switch customers. It shows a WhatsApp-like chat (light beige background, green outgoing and white incoming bubbles, ticks). Caption: "Customer's WhatsApp".
- **Demo controls drawer** (slides in from the right): "Simulate QR payment" (payer name, amount, Send), "Prepare tonight's reminders", fake time on or off, a mode badge (Live AI or Fixtures), and "Reset demo".
- When the window is narrower than 1200 px, show only the merchant phone and put the Soundbox and customer views behind tabs.

### Motion

- 150 to 250 ms ease-out for sheets, cards and toasts.
- When a balance changes, flash the row with `--brand-sky-50` and count the number up or down.
- Soundbox ring pulses while audio plays.
- Respect `prefers-reduced-motion`.

### Accessibility

- Text contrast at least WCAG AA. Tap targets at least 44 px. Visible focus rings in sky blue.
- `aria-live="polite"` on the voice reply and on toasts.
- Every icon button has a label.

## Screens to build (merchant app, mobile first)

1. **Home**: hero card, bento tiles, open questions preview, today's activity feed (payments, reminders, replies), primary buttons "Click photo" and "Speak".
2. **Khata**: search, filter chips (All, Overdue 30+ days, Needs review, No WhatsApp), customer rows.
3. **Customer detail**: balance, age, entry timeline (with source icons: photo, voice, QR, link, cash), WhatsApp opt-in toggle, "Send reminder" button, chat history preview.
4. **Scan**: choose "Khata page" or "Supplier bill", camera sheet, reading state, result table, confirm.
5. **Bills**: payables by due date, "assumed" tag where needed, total due in 30 days.
6. **Reminders**: tonight's batch card, history with statuses (sent, delivered, read, paid), replies with AI notes.
7. **Questions**: all open review tasks.
8. **Loan**: as described above.
9. **Settings**: language (Hindi, Tamil, English), quiet hours, auto thank-you toggle, "What the AI did" audit log (last 50 events).
10. **Pay page** `/pay/{token}` (customer side): shop name, amount (editable down for a part payment), a big "Pay ₹{amount}" button, success screen with a tick animation, "Demo payment. No real money moves."
11. **Customer chat** `/customer/{id}/chat`: WhatsApp-like thread and a reply box.

## Code quality

- Type hints everywhere, small functions, business rules in `services/`, no logic in templates beyond display.
- Timeouts: speech-to-text 15 s, chat 8 s (fast model) and 25 s (smart model), Document AI: wait at most `SCAN_TIMEOUT_SECONDS` (60 s). Use a fixture after a failure only when `SAMPLE_DATA=true`; otherwise show the error and manual path. Retry once on 429 using `Retry-After`. Treat 402 (credits used up) as a clear error when sample data is off.
- Secrets only in `.env`. Commit `.env.example`. Never log keys.
- Log each AI call with latency and model id.
- Tests from system design section 14, plus the seed numbers test. All tests must pass.

## Deliverables

- The full app in the structure from system design section 4.
- `fixtures/demo_ai_results.json` with fallback results for the sample khata page, the sample bill and the voice phrases in `docs/context.md` section 6.
- `README.md` with:
  - Setup on Windows (PowerShell): `python -m venv .venv`, `.venv\Scripts\Activate.ps1`, `pip install -r requirements.txt`, copy `.env.example` to `.env`, `uvicorn app.main:app --reload --port 8000`.
  - How to get a Sarvam API key and what each `.env` value does.
  - How to open the app on a phone with `cloudflared tunnel --url http://localhost:8000` (the camera and microphone need HTTPS on a phone).
  - How to run the demo step by step (copy of `docs/context.md` section 8) and how to reset.
  - Assumptions you made.

## Definition of done

- [ ] `pytest` passes, including the seed numbers in `docs/context.md` section 4.7.
- [ ] The full demo flow in `docs/context.md` section 8 works end to end with real Sarvam calls, with the real microphone and camera.
- [ ] The same flow works with `DEMO_MODE=true` and no internet.
- [ ] Nothing happens on its own: no automatic batches or sends. Audio plays only as the reply to the shopkeeper's voice turn or as the Soundbox line for a payment.
- [ ] The Soundbox never says a balance.
- [ ] The UI looks like a polished fintech app on a 1440 px laptop screen and on a real phone.
- [ ] No em dashes or en dashes in any UI text, docs or code comments.
