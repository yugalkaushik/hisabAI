# HisabAI -- Product Presentation for Paytm PM Team

> Voice and photo khata that turns udhaar data into working capital loans

---

## Slide 1: One Line

**We turn the shopkeeper's invisible udhaar into Paytm's next lending signal.**

HisabAI is a feature inside Paytm for Business. The merchant speaks or photographs their khata. We verify repayments through Paytm QR. That verified data sizes a working capital loan.

---

## Slide 2: Why Now

- Paytm has 15.1M merchant devices but no visibility into their udhaar (what customers owe them)
- Post-RBI action, lending dropped 27.8% -- Paytm needs better data to rebuild safely
- Khata apps (Khatabook, OkCredit) proved demand but failed to monetize -- they have no payment rail
- Sarvam AI makes Indian-language voice and OCR production-ready for the first time

---

## Slide 3: The Loan Problem We Solve

### What Paytm's current lending model sees:

| Data | Available |
|------|-----------|
| QR sales volume | Yes |
| Transaction frequency | Yes |
| Device subscription history | Yes |
| **What customers owe the shop** | **No** |
| **How much the shop collects back** | **No** |
| **Shop's actual cash gap** | **No** |

### What HisabAI adds:

| New Signal | What It Tells the Lender |
|------------|-------------------------|
| Udhaar outstanding (Rs) | How much cash is stuck |
| Recovery rate (%) | How reliably the merchant collects |
| Paytm share of repayments (%) | How much of that collection is verifiable |
| Supplier dues vs expected collections | The real cash gap the loan needs to fill |

**No other product -- inside or outside Paytm -- gives a lender these four signals.**

---

## Slide 4: How the Loan Engine Works

### Step 1: Data Collection (Automatic)

The merchant uses HisabAI for their daily khata. Every voice entry and photo scan builds the data layer. They don't "apply" for a loan -- the data accumulates naturally.

### Step 2: Readiness Score (0 to 100)

Four checks, each worth 25 points:

| Check | Threshold | Why It Matters |
|-------|-----------|----------------|
| QR sales history | 3+ months | Proves steady revenue |
| Khata active | 4+ weeks | Proves engagement, not a one-time user |
| Recovery rate | 30%+ of udhaar recovered in 30 days | Proves customers pay back |
| Paytm share | 20%+ of repayments via Paytm | Proves a verifiable digital trail |

When all 4 pass --> loan offer unlocked.

### Step 3: Loan Sizing (Deterministic, No Black Box)

```
cash_gap        = supplier dues - expected collections
from_cash_gap   = cash_gap x 1.2
from_sales      = monthly QR sales x 0.2
suggested_loan  = max(from_cash_gap, from_sales)
cap             = min(monthly_sales x 0.5, Rs 2,00,000)
final           = clamp(suggested, Rs 25,000, cap)
```

The loan covers what the merchant actually needs (cash gap) or can service (20% of sales), whichever is larger. Capped at half of monthly revenue.

### Step 4: Disbursement

Partner NBFC disburses directly to the merchant's bank account. Paytm is the LSP, not the lender. Full KFS shown before acceptance.

---

## Slide 5: The Verification Loop (Paytm's Moat)

```
Merchant records udhaar (voice/photo)
         |
         v
WhatsApp reminder sent with Paytm pay link
         |
         v
Customer pays via UPI pay link
         |
         v
Paytm sees the payment (QR/pay link)
         |
         v
Payment auto-matched to customer's udhaar balance
         |
         v
Recovery rate updated --> Loan score updated
```

**Why only Paytm can do this:**

- Paytm owns the QR at the counter
- Paytm sees the payer's UPI ID
- Paytm matches payment to the specific customer's udhaar
- No standalone app can verify that the money actually arrived

Khatabook sends a reminder. The customer pays via Google Pay. Khatabook never knows. The merchant marks it manually. That data is self-reported and unverifiable.

HisabAI sends a reminder with a Paytm pay link. The customer pays. Paytm confirms the payment. The khata auto-updates. That data is verified and bankable.

---

## Slide 6: Loan Readiness -- Actionable Guidance

When a merchant is NOT ready, we don't just say "not eligible." We give exact, numbered steps:

| Failing Check | What We Show |
|---------------|-------------|
| Recovery at 18%, need 30% | "Collect Rs 4,200 more in 30 days. Send reminders!" |
| 2 months QR sales | "1 more month of QR sales needed." |
| Paytm share at 12% | "Get Rs 1,600 more via Paytm QR or pay links." |
| Khata active 2 weeks | "Keep using khata for 2 more weeks." |

**Every tip drives Paytm usage:** more QR payments, more pay link usage, more Soundbox engagement.

The merchant improves their score by doing things that benefit Paytm. The incentives are perfectly aligned.

---

## Slide 7: AI-Powered Loan Voice Advisor

The merchant can ask loan questions by voice. The AI reads their real financial data and answers the specific question:

| Merchant Asks | AI Responds With |
|---------------|-----------------|
| "Loan mil sakta hai?" | Yes/no, current score, suggested amount |
| "Kitna loan milega?" | Exact amount and how it was calculated |
| "Main 1 lakh chahta hoon" | Comparison: "Your max is Rs 60,000 because your monthly sales are Rs 1.2L" |
| "Kyun nahi mil raha?" | Only the failed checks with numbers |
| "Score kaise badhega?" | The single most impactful action |
| "EMI kitni hogi?" | "The partner lender sets the EMI, not us" |

This is not a chatbot giving generic answers. It reads the merchant's actual QR sales, recovery rate, udhaar outstanding, and checklist status, then gives a personalized answer.

---

## Slide 8: Score Trend -- Retention Through Progress

The loan screen shows a weekly score trend (bar chart, 8 weeks). The merchant sees their score going up week by week.

**Why this matters for retention:**

- Merchant opens the app to check their score (weekly habit)
- Score goes up only if they use Paytm QR and collect via pay links
- "+12 since last week" feels like progress, keeps them engaged
- By the time they qualify for a loan, they've been an active Paytm user for months

The loan is the reward. The journey to the loan is what drives Paytm usage.

---

## Slide 9: Revenue Model

### Direct

| Stream | How | At Scale |
|--------|-----|----------|
| Loan commission | 2-3% from partner NBFC | Rs 15-22.5 crore (on Rs 750 cr distributed) |
| QR volume increase | Udhaar repayments via Paytm | Millions of new UPI transactions |
| Soundbox retention | Khata makes the device sticky | Protects Rs 90/device/month subscription |

### Indirect

| Stream | How |
|--------|-----|
| Credit data moat | Udhaar recovery rate is a signal no competitor has |
| Lower default rates | Verified data = better underwriting = safer lending |
| Insurance cross-sell | Khata reveals stock value and business risk |
| Supplier B2B payments | Supplier bills create a payables network |

### Unit Economics

- **Acquisition cost per merchant:** ~Rs 0 (software push to existing 15.1M devices)
- **Cost per voice interaction:** ~Rs 0.5 (Sarvam API)
- **Cost per WhatsApp reminder:** ~Rs 0.5
- **Revenue per loan:** Rs 1,000-1,500 (2-3% of Rs 50,000 avg loan)
- **Payback:** Immediate on first loan

---

## Slide 10: Fraud Protection in Lending

**Concern:** "Can merchants game the system with fake entries?"

**Answer:** The loan score uses only Paytm-verified numbers. Self-entered khata data does not affect the score.

| What Can Be Gamed? | Why It's Hard |
|--------------------|---------------|
| Fake customers with self-payments | Paytm sees both payer UPI ID and merchant ID -- self-payment loops are detectable |
| Inflated udhaar amounts | Udhaar entries don't affect the score. Only verified QR sales and Paytm repayments count |
| Fake QR sales | Requires real customers spending real money for 3 months -- economically impractical |

The partner NBFC still runs their own KYC, credit bureau check, and fraud detection. HisabAI adds a new signal -- it doesn't replace the lender's existing underwriting.

---

## Slide 11: Why Not Just Improve Existing Lending?

Paytm's current lending model sees:
- Sales: Rs 1,00,000/month

What it doesn't see:
- Rs 30,000 is stuck in udhaar (30% cash gap)
- Only 40% of that udhaar gets recovered
- Recovery happens mostly in cash, not through Paytm

**You can't get this data without the khata.** The khata is not a nice-to-have -- it's the data collection mechanism. HisabAI gives lending a signal that directly predicts repayment ability: the udhaar recovery rate.

A merchant who recovers 60% of udhaar through Paytm is a fundamentally better lending risk than one with the same sales but 10% recovery. Current models can't tell the difference. HisabAI can.

---

## Slide 12: Competitive Moat

Three things competitors cannot copy quickly:

**1. QR auto-matching**
PhonePe and BharatPe don't own the QR at 15M counters. They can't match a payment to a specific customer's udhaar.

**2. Soundbox distribution**
HisabAI ships as a software update. Competitors need a hardware rollout or a new app install.

**3. Data flywheel**
Every week of khata usage builds loan readiness history. A competitor starting today has zero weeks of data. By the time they build it, our merchants are already getting loans.

---

## Slide 13: Pilot Plan

| | Detail |
|---|--------|
| Duration | 45 days |
| Scale | 10,000 Soundbox merchants with paper khata |
| Cities | 1 Hindi city + 1 Tamil city (Tier 2) |
| Design | A/B: half get HisabAI, half get plain digital khata |

### Success Metrics

| Metric | Target | Kill |
|--------|--------|------|
| Udhaar repaid via Paytm in 30 days | 25%+, 2x control | Below 10% |
| Loan offer acceptance | 5% of users | -- |
| Week 4 retention | 40%+ | Below 40% |

### Resources

2 engineers, 1 PM, 1 part-time designer, 1 risk analyst, 2 field staff per city. Budget: ~Rs 15 lakh.

---

## Slide 14: The Ask

1. **QR + UPI data access** -- merchant-level transaction history for loan readiness
2. **Soundbox integration** -- HisabAI as a feature in Paytm for Business
3. **Lending partner intro** -- connect with Paytm's NBFC partners
4. **Pilot slot** -- 10,000 merchants, 45 days, two cities

### What Paytm Gets

A new data layer no competitor has. Lending revenue from verified khata data. Higher QR volume. Stronger merchant retention. All distributed to 15.1M existing devices at near-zero acquisition cost.

---

## Slide 15: Summary

| | Before HisabAI | After HisabAI |
|---|---|---|
| Udhaar visibility | None | Full -- every entry tracked |
| Repayment verification | Self-reported | Paytm-verified via QR and pay link |
| Lending signal | Sales history only | Sales + recovery rate + cash gap + Paytm share |
| Merchant input effort | 30 seconds typing | 3 seconds voice |
| Acquisition cost | New app install | Software update to existing device |

**One line:** HisabAI turns udhaar from Paytm's blind spot into Paytm's lending advantage.
