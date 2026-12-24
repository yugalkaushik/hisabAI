# HisabAI -- Pitch Deck

> Voice and photo khata that turns udhaar data into working capital loans for kirana merchants

**Team MegaByte** -- Yugal Kaushik, Laeba Firdous
December 2026

---

## Slide 1: The Problem

### Rs 30,000 crore stuck in udhaar. No one can see it.

| Stat | Number | Source |
|------|--------|--------|
| Kirana stores in India | 1.3 crore (13 million) | JPMorganChase Aug 2025 |
| Money stuck per shop in udhaar | Rs 20,000 to 30,000 | Industry estimates |
| MSME credit gap (formal) | Rs 25 lakh crore ($333B) | RBI Expert Committee, World Bank |

Shopkeepers still use paper notebooks. Digital khata apps failed because **typing while serving customers is too slow**. Lenders cannot see cash flows. 90% of MSMEs depend on informal lending at 30-60% annual interest.

---

## Slide 2: The Solution

### Speak it. Snap it. Get paid. Get a loan.

HisabAI is a voice and photo khata inside Paytm for Business. No typing. AI does the work.

| Feature | What it does |
|---------|-------------|
| **Voice Entry** | "Ramesh ko 300 likh do" -- 3 seconds vs 30 seconds of typing. Hindi, Hinglish, Tamil, English. |
| **Photo Scan** | One photo of a khata page adds 5-10 entries. Reads handwriting in Devanagari and Latin script. |
| **WhatsApp Reminders** | Polite reminder with Paytm pay link. Customer taps to pay. Payment auto-matches to the khata. |
| **Working Capital Loan** | Verified udhaar data + QR sales + supplier bills = right-sized loan from partner lender. |

Powered by Sarvam AI (voice, vision, language).

---

## Slide 3: How It Works

```
Shopkeeper speaks or snaps a photo
        |
        v
  Sarvam AI (STT / OCR)
        |
        v
  AI parses intent and extracts names, amounts
        |
        v
  Khata updated (confirmed by shopkeeper)
        |
        v
  WhatsApp reminder sent with Paytm pay link
        |
        v
  Customer pays via UPI --> Payment auto-matched
        |
        v
  Verified data builds loan readiness score
```

**Key insight:** The shopkeeper never types. Voice and camera are the only inputs. Every payment that comes through Paytm is automatically verified and matched to the right customer.

---

## Slide 4: The Loan Engine

### How we decide loan readiness

The loan engine is **deterministic** (no AI, no black box). It uses only Paytm-verified numbers:

**4-point checklist (each worth 25 points):**

| Check | Threshold | Why |
|-------|-----------|-----|
| QR sales history | At least 3 months of Paytm QR sales | Proves the shop has steady revenue |
| Khata active | At least 4 weeks of khata usage | Proves the merchant is engaged |
| Recovery rate | At least 30% of udhaar recovered in 30 days | Proves customers pay back |
| Paytm share | At least 20% of repayments via Paytm | Proves digital trail exists |

**Score = sum of partial progress across all 4 checks (0 to 100)**

When all 4 checks pass --> Loan offer unlocked.

### Loan sizing formula

```
from_cash_gap   = (supplier dues - expected collections) x 1.2
from_sales      = monthly QR sales x 0.2
suggested_loan  = max(from_cash_gap, from_sales)
cap             = min(monthly_sales x 0.5, Rs 2,00,000)
final_amount    = clamp(suggested_loan, Rs 25,000, cap)
```

The loan is sized by what the merchant actually needs (cash gap) or can service (sales), whichever is larger, capped at half of monthly revenue.

---

## Slide 5: Loan Flow (User Journey)

```
1. Merchant opens Loan tab
   --> Sees score (0-100), trend chart, checklist

2. If NOT ready:
   --> Actionable guidance with exact numbers:
       "Recovery rate 18%, need 30%. Collect Rs 4,200 more in 30 days."
       "2 months of QR sales. 1 more month needed."

3. If READY (score = 100):
   --> Sees suggested loan amount with breakdown
   --> Taps "Continue" --> Key Fact Statement (lender terms)
   --> Taps "Accept" --> Loan disbursed to bank account by partner NBFC

4. Voice Q&A (anytime):
   --> "Mujhe loan mil sakta hai?" --> AI answers with real data
   --> "1 lakh chahiye" --> AI explains why cap is different
   --> "Score kaise badhega?" --> AI gives the single most impactful tip
```

The AI voice advisor (Sarvam AI) reads the merchant's actual financial data and answers the specific question asked -- not a template.

---

## Slide 6: AI Brain (Sarvam AI)

### Three AI capabilities, one API

| Capability | Sarvam API | Used for |
|-----------|-----------|----------|
| **Speech-to-Text** | `stt` | Voice khata entry, loan Q&A |
| **Text-to-Speech** | `tts` | Reading back confirmations, loan answers |
| **Vision (Document AI)** | `document_parse` | Photo scan of handwritten khata pages |
| **Chat (LLM)** | `chat_text` | Intent parsing, loan advisor Q&A |

### Why Sarvam?

- Built for Indian languages (Hindi, Tamil, Telugu, Kannada, Bengali, etc.)
- Handles Hinglish and code-switching natively
- Reads Devanagari handwriting
- India-hosted infrastructure

### Loan AI: Question-Type Routing

The loan voice advisor does not give a generic answer. It routes by question type:

| Merchant asks | AI responds with |
|---------------|-----------------|
| "Loan mil sakta hai?" | Yes/no, current score, suggested amount if ready |
| "Kitna loan milega?" | Exact suggested amount and how it was calculated |
| "1 lakh chahiye" | Comparison of requested vs maximum, explains why cap is lower |
| "Kyun nahi mil raha?" | Only the FAILED checklist items, with numbers |
| "Score kaise badhega?" | The single most impactful action to take |
| "EMI kitni hogi?" | Explains that the partner lender sets the EMI |

---

## Slide 7: Market Size

| Layer | Size | Basis |
|-------|------|-------|
| **TAM** (all kiranas) | 13 million stores, Rs 25L cr credit gap | RBI, SIDBI, World Bank |
| **SAM** (Paytm merchants with udhaar) | 10-12 million (70-80% of 15.1M Paytm merchants) | Paytm FY26, NSSO surveys |
| **SOM** (12-24 month target) | 10 lakh shops, 1.5 lakh loans, Rs 750 crore distributed | 7% of Paytm base, 15% loan conversion |

### Why now?

- 79% of monthly UPI QR transactions come from Tier 2 and 3 cities (2024)
- Paytm's merchant device base grew from 12.4M (FY25) to 15.1M (FY26)
- Post-RBI action, Paytm needs better data to rebuild lending safely
- Sarvam AI makes Indian-language voice and OCR production-ready for the first time

---

## Slide 8: Why This Must Be Inside Paytm

| Capability | Paytm has it | Standalone app |
|-----------|-------------|---------------|
| QR code at the counter (All-in-One QR) | Yes | No |
| Soundbox announcing payments in 11 languages | Yes | No |
| UPI payer name for auto-matching | Yes | No |
| Existing merchant loan infrastructure | Yes | No |
| 15.1 million merchant relationships | Yes | No |
| WhatsApp Business API at scale | Can deploy | Can deploy |

**A standalone khata app can send reminders, but it cannot verify that the payment actually happened.** That verification is what makes the loan possible.

The key insight: Paytm sees both sides -- the udhaar (what customers owe) and the repayment (QR/pay-link payment). No one else can close this loop.

---

## Slide 9: Competition

### Digital Khata Apps

| App | Voice | Photo Scan | Auto Payment Match | Lending |
|-----|-------|-----------|-------------------|---------|
| **Khatabook** (5 cr registered) | No | No | No | Yes (underwriting unclear) |
| **OkCredit** (2.4 cr registered) | No | No | Claims UPI posting | No |
| **VoiceKhata** | Yes (Hindi) | No | No | No |
| **BharatPe Udhaar Khata** (2026) | No | No | No | Separate merchant loans |
| **Paytm Business Khata** (today) | No | No | No | Separate lending product |
| **HisabAI** | **Yes (4 languages)** | **Yes (handwriting)** | **Yes (Paytm QR)** | **Yes (from khata data)** |

### What no one has built

1. Voice-first + photo scan + auto matching + lending **combined in one product**
2. Loan sized from **verified udhaar data** (not just sales history)
3. QR payment **auto-matching** to customer udhaar (only possible inside Paytm)

---

## Slide 10: Revenue Model

### Direct revenue

| Stream | How | Estimated value (at scale) |
|--------|-----|---------------------------|
| Loan commission | 2-3% from partner lender | Rs 15-22.5 crore (on Rs 750 cr distributed) |
| Increased QR volume | Customers pay udhaar via Paytm pay link | More transactions on Paytm rails |
| Soundbox retention | HisabAI makes the device indispensable | Subscription at ~Rs 90/device/month |

### Indirect revenue

| Stream | How |
|--------|-----|
| **Data moat** | Udhaar + supplier data = data Paytm does not have today. Improves all merchant credit scoring. |
| **Merchant stickiness** | Shopkeeper's entire business runs through Paytm. Switching cost increases. |
| **Insurance cross-sell** | Khata data reveals stock value and business risk. |
| **Supplier ecosystem** | Supplier bills create a payables network -- future B2B payments opportunity. |

---

## Slide 11: Pilot Plan

**Duration:** 45 days
**Scale:** 10,000 Soundbox merchants who keep a paper khata
**Cities:** One Hindi city + one Tamil city (Tier 2)
**Design:** A/B test -- half get HisabAI, half get a plain digital khata (control)

### Success metrics

| Metric | Target | Kill threshold |
|--------|--------|---------------|
| Udhaar repaid through Paytm within 30 days | At least 25%, and 2x control | Below 10% |
| Shops accepting a loan offer | 5% of HisabAI users | -- |
| Week 4 retention | At least 40% still using it | Below 40% |

### Resources needed

| Resource | Quantity |
|----------|---------|
| Engineers | 2 |
| Product Manager | 1 |
| Designer (part-time) | 1 |
| Risk Analyst | 1 |
| Field staff per city | 2 |
| Budget (AI, WhatsApp, onboarding) | ~Rs 15 lakh |

---

## Slide 12: Team

**Team MegaByte**

| Member | Role |
|--------|------|
| **Yugal Kaushik** | Engineering |
| **Laeba Firdous** | Engineering |

---

## Slide 13: The Ask

### What we need from Paytm

1. **QR + UPI data access** -- anonymous, merchant-level transaction history for loan readiness scoring
2. **Soundbox integration** -- HisabAI as a feature inside the Paytm for Business app
3. **Lending partner intro** -- connect us with Paytm's NBFC partners for loan disbursement
4. **Pilot slot** -- 10,000 merchants, 45 days, two Tier 2 cities

### What Paytm gets

- A new data layer (udhaar + supplier) that no competitor has
- Lending revenue from verified khata data
- Higher QR volume from udhaar repayments
- Stronger merchant retention on Soundbox

### The bottom line

> 1.3 crore kirana stores have Rs 30,000 crore stuck in udhaar. HisabAI turns that invisible money into visible, verified data -- and that data into working capital loans. Only Paytm can close this loop.

---

## Appendix: Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.11, FastAPI, SQLModel, SQLite |
| Frontend | Jinja2 templates, HTMX, Alpine.js, Tailwind CSS |
| AI (voice, vision, language) | Sarvam AI APIs (STT, TTS, Document AI, Chat) |
| Payments | Paytm QR, UPI pay links |
| Notifications | WhatsApp Business API |
| Hosting | Single server, designed for Paytm cloud deployment |

---

## Appendix: Sources

- RBI Expert Committee on MSMEs
- SIDBI: Understanding Indian MSME Sector, May 2025
- World Bank: From Credit Gaps to Growth (Oct 2026)
- JPMorganChase: Powering India's Growth (Aug 2025)
- Paytm FY25 Annual Report; FY26 earnings
- Worldline India Digital Payment Report H1 2025
- Cornell Business Centers: India's Digital Pull Revolution (2026)
