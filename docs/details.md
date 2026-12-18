# HisabAI: Full Idea Details

This is the long version of our one-page submission (`docs/one-pager.md`). It holds everything we will need for the pitch round: the customer, the product, how the AI works, the market, the business case, the regulatory route, risks, the pilot plan, the demo script and answers to likely questions.

Numbers marked **(est.)** are our own estimates. Please check them before quoting them as facts.

---

## 1. Summary

HisabAI lets a kirana owner keep their udhaar book without typing. They photograph the notebook or just speak in their own language. HisabAI keeps the khata, reminds customers on WhatsApp after the shopkeeper approves, and updates the khata by itself when a customer pays through Paytm. Because Paytm also sees the shop's QR sales and supplier bills, it can show the shop's real cash gap and offer a working capital loan of the right size through a partner lender.

- **Track:** Credit. Problem statement: Credit for the merchant and the micro-enterprise.
- **Also touches:** Win the merchant's payment mix (udhaar repayments move to Paytm QR), A reason to open Paytm every week (daily khata use), Conversations, not screens (voice first in Indian languages).

---

## 2. The customer

**Rajesh Sharma, 44, Sharma Kirana Store, Lucknow.** Sells groceries and dairy to about 300 regular families. Around 40 of them buy on udhaar and pay at the end of the week or month. He writes udhaar in a red notebook kept under the counter. He has a Paytm Soundbox and QR. His son once installed a khata app, but Rajesh stopped after a week because typing each entry while customers wait took too long.

**Selvi Murugan, 38, Selvi Stores, Madurai.** Runs a small provision store with her husband. She speaks Tamil, reads a little English, and does not like apps with English menus. Udhaar is written in a notebook in Tamil. She often forgets who paid what when her husband handles the counter.

**The udhaar cycle:**

1. A regular customer buys on credit. The owner writes the name and amount in the notebook.
2. The customer pays back later, sometimes in parts, sometimes in cash, sometimes by UPI.
3. The owner has to remember to cross out or update the entry. UPI payments come in with names like "R KUMAR" that do not match the notebook ("Ramesh doodh wala").
4. Old dues pile up. Asking for money feels awkward, so the owner waits.
5. Meanwhile the owner must pay suppliers on time. When udhaar is stuck, they borrow from family or moneylenders.

---

## 3. The problem

What is broken today:

- **Money is stuck.** Owners do not know their total udhaar, or how old it is.
- **Entries get lost.** Notebooks get wet, pages tear, and two people writing in one book causes mistakes.
- **Reminding is awkward.** Owners do not want to sound rude to neighbours and regulars.
- **UPI payments do not match the notebook.** The owner has to work out who "R KUMAR" is and update the page by hand.
- **Khata apps do not stick.** They need typing. Writing in a notebook is faster than typing on a phone while serving a queue.
- **Lenders cannot see the full picture.** Paytm sees QR sales, but not what customers owe the shop or what the shop owes suppliers. Loans get refused or are sized without knowing the real cash gap.

What we know and what we still need to check:

- Shop credit is a common, informal "buy now, pay later" for a large part of India (OkCredit's own study on trust-based credit at neighbourhood stores).
- Digital payments at small stores keep growing. In one 2026 survey of 10,000 retailers, 80% reported more digital payments than a year ago.
- Khata apps such as Khatabook and OkCredit exist and offer reminders and UPI collection, which shows the need is real. They are typing-first.
- **To validate before the pilot (est. 1 to 2 weeks):** visit 30 shops in two cities and ask: how many customers buy on udhaar, how much is outstanding, how they track it, whether they tried a khata app and why they stopped, and whether they would let an app remind customers if they approve each batch. Collect 200 real khata page photos (with consent) to measure how well the AI reads them.

---

## 4. The product

### 4.1 Features

| Feature | What the shopkeeper does | What happens |
|---|---|---|
| Photo khata | Takes a photo of a notebook page | AI reads the handwriting and shows a table. Unclear entries are highlighted. The shopkeeper confirms. |
| Voice entry | "Ramesh ko 300 udhaar likh do" | App reads it back ("Ramesh doodh wala, ₹300 udhaar. Sahi hai?"). Saved after "haan" or a tap. |
| Talk to your khata | "Ramesh ka kitna udhaar hai?" | App answers by voice: "₹1,200 baaki hai, 15 din se." |
| Reminder by voice | "Reminder bhej do" | App confirms, then sends a WhatsApp reminder with a Paytm payment link. |
| Supplier bills | Takes a photo of a supplier bill | AI reads supplier, amount and due date. HisabAI shows what is due and when. |
| Money picture | Opens the app | "₹23,400 stuck with 41 customers. ₹31,000 due to suppliers by Friday." |
| Evening reminders | Taps "Sabko reminder bhejein" or says "haan" | AI picks who to remind and writes polite messages. Nothing is sent without approval. |
| Auto update | Nothing | When a customer pays on Paytm QR or the link, the khata updates and the Soundbox says "₹300 mila, khata update ho gaya". |
| Ask, don't guess | Answers one-tap questions | "₹500 R KUMAR se aaya. Kya ye Ramesh hai?" The app learns from the answer. |
| Customer replies | Nothing | AI reads replies such as "Monday ko dunga" and pauses reminders until then. |
| Loan readiness | Opens the loan card | Shows cash gap, readiness checklist and a partner lender offer. The lender decides. |
| Books export | Taps export | Clean ledger for a CA or a loan application. |

### 4.2 Main journeys

**Day 1, onboarding (with field staff in the pilot):** install or open HisabAI in the Paytm for Business app, pick language, photograph 3 to 10 notebook pages, confirm the tables, ask regular customers at the counter "WhatsApp pe yaad dila du?" and tick yes for those who agree.

**Daily use:** speak new udhaar entries, ask questions, answer the occasional one-tap question. Payments through Paytm update the khata without any action.

**Every evening:** one card: "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850." The shopkeeper can send all, review first, remove a name, or skip today.

**When the shop needs money:** the loan card shows the cash gap and an offer. The shopkeeper sees the Key Fact Statement and accepts with the lender.

### 4.3 What is automated and what stays manual

| Automated | Stays with the shopkeeper (on purpose) |
|---|---|
| Reading notebook pages and bills | Confirming entries the AI is unsure about |
| Matching Paytm payments to customers | Answering "is this Ramesh?" when unsure |
| Updating the khata when someone pays | Approving each reminder batch |
| Choosing who to remind and writing the message | Removing anyone from a batch |
| Sending approved reminders | The decision to take a loan |
| Reading replies and promise dates | Resolving "I already paid" disputes |
| Supplier due date alerts | |
| Building the books and the loan file | |

The lender, not HisabAI, makes every loan decision.

### 4.4 Languages

Prototype: Hindi, Tamil and English. Sarvam's speech-to-text covers 22 Indian languages plus English, and its voice output covers 10 Indian languages plus English, so a wider rollout is possible without new models.

---

## 5. How the AI works

| AI job | Model (Sarvam) | Why rules cannot do it |
|---|---|---|
| Read handwritten khata pages and bills | Sarvam Vision (Document AI, handwriting mode) | Mixed Hindi, Tamil and English, nicknames, crossed-out lines, messy writing |
| Understand speech | Saaras speech-to-text | Code-mixed speech, accents, numbers said as words ("dedh hazaar") |
| Understand what the shopkeeper wants | Sarvam 105B chat model | Free speech, not fixed commands. "Uska kitna hai?" depends on the last customer mentioned |
| Speak back | Bulbul text-to-speech | Natural voice in the shopkeeper's language |
| Match payments to customers | Fuzzy matching plus learning from answers | "R KUMAR" and "Ramesh doodh wala" share no exact text |
| Read customer replies | Sarvam 105B chat model | "Monday ko dunga", "maine de diya", "agle hafte" need understanding and dates |

**The AI-removal test:** without AI, the shopkeeper has to type every entry, match every UPI name by hand and read every reply. That is exactly what they refuse to do today. The idea does not work without AI.

**Guardrails:**

- The AI never does the maths. Balances, totals, cash gap and loan size are calculated from the database. Spoken answers use those numbers.
- The AI asks instead of guessing when it is not sure.
- Nothing is saved or sent without a confirmation (a tap or "haan"). Automatic updates happen only for payments that are certain (pay links) or already confirmed matches.
- Every AI suggestion and every confirmation is logged. This supports explainability and human oversight, in line with RBI's FREE-AI recommendations for regulated entities.

---

## 6. Market and capture

| Input | Value | Source or basis |
|---|---|---|
| Kirana stores in India | about 1.2 to 1.5 crore | Industry estimates vary (est.) |
| Paytm merchants on subscription plans | 1.64 crore | Paytm Q2 FY27 results coverage |
| Udhaar outstanding per shop | ₹20,000 to ₹30,000 | (est.), to check in shop visits |
| Working capital need per shop | ₹50,000 to ₹2 lakh | (est.) |
| Paytm subscription merchants that are kirana, grocery or general stores selling on credit | about 40%, so 65 lakh | (est.) |

**Addressable market:** 1.2 crore shops x ₹25,000 is roughly ₹30,000 crore stuck in udhaar at any time (est.).

**Capture in 12 to 24 months (est.):**

- 10 lakh active HisabAI shops, about 15% of the 65 lakh Paytm credit-selling shops.
- 15% of them loan-ready and taking a loan, so 1.5 lakh loans of about ₹50,000, which is about ₹750 crore distributed.
- If 30% of these shops' udhaar repayments move to Paytm, that is about ₹750 crore of repayments a month through Paytm QR and links.

---

## 7. Business case for Paytm

**Where the value comes from:**

1. **Loans.** New borrowers who were not eligible before, and better-sized loans for existing ones. Assumption: Paytm earns 2.5% to 3% of the amount disbursed in distribution and collection fees. On ₹750 crore that is about ₹19 to ₹22 crore a year. The lending team should give the real number.
2. **Better risk on the existing merchant loan book.** Knowing receivables and payables should reduce defaults and help repeat loans.
3. **Soundbox retention.** A daily-use khata gives the merchant one more reason to keep the subscription.
4. **More payment volume on Paytm.** Udhaar repayments that used to be cash now come through Paytm.
5. **A product for lenders later.** The same reading and matching engine can be offered to partner lenders through Paytm Intelligence.

**What it costs to run (est., at Sarvam list prices seen in December 2026):**

| Item | Usage per active shop per month | Cost |
|---|---|---|
| Document AI | 8 bill or page photos at ₹0.50 a page | ₹4 |
| Speech-to-text | 40 voice turns of about 8 seconds at ₹0.49 a minute | ₹2.6 |
| Text-to-speech | 40 replies of 70 characters at ₹3 per 1,000 characters | ₹8.4 |
| Chat model | about 100 calls | ₹2 |
| WhatsApp messages | about 25 utility messages | ₹4 (check Meta's rate card) |
| **Total** | | **about ₹20 a month** |

Ways to bring this to about ₹10: cache common spoken replies, speak only when asked (show text by default), use the cheaper Bulbul v4 Flash voice, and host the open-weight Sarvam 105B model on Paytm's own servers. The pilot tracks AI cost per active shop, with a target of ₹15 or less a month.

**Honest view:** the business case rests on lending and retention. The khata itself is free for merchants.

---

## 8. Why Paytm, and the competition

| | Khatabook / OkCredit | Billing apps with photo or voice entry | HisabAI on Paytm |
|---|---|---|---|
| Entry without typing | Mostly typing | Some | Photo and voice, Indian languages |
| Sees the shop's payments | Only payments collected through their own links | No | Yes, Paytm QR and Soundbox at the counter |
| Updates khata when a customer pays | Only through their own links | No | Yes, including QR payments with fuzzy name matching |
| Device at the counter | No | No | Soundbox (1.64 crore subscription merchants) |
| Lending partners | Limited | No | Yes, Paytm already distributes merchant loans |
| Knows supplier dues | No | Billing only | Yes, from bill photos |

Paytm's right to win: the QR code and Soundbox are already at the counter, Paytm already sees the shop's sales, the AI Soundbox already speaks 11 languages, and Paytm already works with lenders. A standalone khata app has none of these.

---

## 9. Regulatory and partner route

**Lending (RBI)**

- Loans are given by RBI-regulated banks and NBFCs. Paytm acts as a lending service provider under the RBI (Digital Lending) Directions, 2025.
- The borrower sees a Key Fact Statement with the all-in cost before signing. The lender decides on every loan.
- Money moves directly between the lender's account and the shop's account. No pass-through or pool account in between. Repayment is by UPI Autopay or e-mandate to the lender.
- HisabAI shows "loan readiness". It does not call it a credit score. Credit scores come only from credit bureaus, which the lender checks with the borrower's consent.

**Udhaar reminders are not loan recovery.** Udhaar is credit between the shop and its own customer. Paytm is not the lender there. We still follow good conduct: polite messages only, opt-in only, no messages at night, at most one batch reminder a week, an easy STOP, and balances are never spoken on the Soundbox speaker.

**Data protection (DPDP Act, 2023 and DPDP Rules, 2025)**

- Clear consent from the shopkeeper, with the notice in their language.
- Customer names, numbers and amounts belong to the shop's khata. HisabAI uses them only to run that shop's khata and reminders, not for Paytm's own marketing or lending to those customers.
- Only shop-level totals go to a lender, and only with the shopkeeper's consent for that purpose.
- Voice recordings are not stored. Only text is kept. The shopkeeper can delete the khata.

**Payment data in India:** RBI requires payment data to be stored only in India. Sarvam's open-weight 105B model can be hosted by Paytm in India. Whether Sarvam's speech and vision APIs process data in India is not stated in their docs, so this needs confirmation or a hosted deployment.

**WhatsApp:** messages go through the WhatsApp Business Platform via a Meta provider. Only customers who agreed get messages. Business-started messages outside a 24-hour reply window must use approved templates. If an SMS fallback is used, it needs TRAI DLT-registered sender IDs and templates.

**Partners needed:** one lending partner (bank or NBFC), Sarvam AI, a WhatsApp Business provider.

**Open questions:**

1. Will the lending partner use khata-derived signals, or only Paytm-verified flows (QR sales and udhaar repaid through Paytm)? Our design works with the second option.
2. Is WhatsApp "coexistence" (the shop's own WhatsApp Business number on the API) available in India? If not, messages go from a verified Paytm business number on behalf of the shop.
3. Where do Sarvam's APIs process data, and can Paytm get an India-hosted deployment?
4. Can a merchant's existing Paytm loan offer engine take HisabAI signals without a new approval from the lender's credit committee?

---

## 10. Risks and how we handle them

| Risk | How we handle it |
|---|---|
| AI misreads handwriting | Confidence highlighting, confirm step, learn from corrections, photo tips on screen |
| Voice errors in a noisy shop | Push to talk, every number read back before saving, tap fallback |
| Owners fear upsetting customers | They approve every batch, can remove anyone, messages are polite and come in the shop's name |
| Customers do not opt in | Ask at the counter, opt-in by scanning the shop QR. The khata and payment matching still help without reminders |
| Owner writes fake udhaar to get a bigger loan | Loan size uses only Paytm-verified data: QR sales, udhaar repaid through Paytm, and supplier bills |
| WhatsApp coexistence not available in India | Send from a verified Paytm business number for the shop, or let the owner share the link from their own WhatsApp |
| AI cost too high | Caching, voice on demand, cheaper models, self-hosting. Cost per shop is a pilot guardrail |
| Privacy worries | No audio stored, consent in local language, India hosting, visible "what the AI did" log |
| Usage drops after the first week | Evening batch and Soundbox give a daily habit. Week-4 usage is a kill criterion |
| Dependence on one AI vendor | All AI calls sit behind one internal module, so models can be swapped |

---

## 11. Pilot plan

**Before the pilot (1 to 2 weeks):** 30 shop visits and 200 real page photos. Go ahead only if at least 80% of rows are read correctly before the confirm step.

**Who:** 10,000 Paytm Soundbox merchants (kirana, grocery, general stores) with at least 3 months of QR history who say they keep a paper khata. Two cities: Lucknow (Hindi) and Madurai (Tamil).

**Design:** random split at shop level. 5,000 get HisabAI. 5,000 get a plain digital khata (typed entries, manual share of the same Paytm payment link). This isolates the value of the AI.

**Timeline (45 days):**

| Days | What happens |
|---|---|
| 1 to 7 | Field staff onboard shops, photograph first pages, collect customer opt-ins |
| 8 to 37 | Normal use. Evening batches run. Loan offers shown to loan-ready shops from day 30 |
| 38 to 45 | Final measurement and readout |

**The one metric:** share of udhaar value (entered in the first 15 days) that is repaid through Paytm within 30 days.

- **Target:** at least 25%, and at least twice the control group.
- **Kill:** below 10%, or fewer than 40% of shops still adding entries in week 4.

**Also tracked:**

- Week-4 active shops (3 or more entries that week): target 50%.
- Reminder batches approved: target 60%.
- Payments matched automatically without a question: target 70%.
- Rows read correctly before confirm: target 80%.
- Customer STOP rate: under 5%.
- AI cost per active shop: ₹15 or less a month.
- Loan-ready shops that accept an offer: at least 5% of all pilot shops.

---

## 12. Roadmap

- **Phase 1 (0 to 3 months):** pilot in two cities, one lender, WhatsApp reminders.
- **Phase 2 (3 to 9 months):** ask questions on the AI Soundbox itself (press a button, ask "aaj kitna udhaar aaya?"), pay suppliers through Paytm with due-date alerts, more languages, optional Account Aggregator bank data to strengthen the loan file.
- **Phase 3 (9 to 24 months):** GST helper for shops on the regular GST scheme (match bill photos with GSTR-2B), invoice financing for supplier bills, and HisabAI's reading and matching engine offered to partner lenders through Paytm Intelligence.

---

## 13. Demo script (about 3.5 minutes)

Everything is done live by hand: we speak into the mic and click real photos. Nothing runs by itself.

1. **Hook (15 s):** hold up a real khata notebook. "Every kirana has one of these. ₹30,000 crore is stuck in notebooks like this."
2. **Money picture (10 s):** the home screen shows "₹23,400 stuck with 41 customers. ₹31,000 due to suppliers, ₹12,400 by Friday."
3. **Photo (30 s):** tap "Click photo" and photograph today's notebook page. The table appears. The "Arif 150" row is yellow because the writing is unclear. Fix it and confirm.
4. **Voice entry (25 s):** tap the mic and say "Ramesh ko 300 aur likh do." The app asks "Ramesh doodh wala ya Ramesh Sharma?" Tap doodh wala. It reads back "Ramesh doodh wala, ₹300 udhaar. Sahi hai?" Say "haan".
5. **Ask and remind (25 s):** "Ramesh ka kitna udhaar hai?" The app answers by voice: "₹1,500 baaki hai, 15 din se." Say "Reminder bhej do." It asks "Ramesh doodh wala ko ₹1,500 ka reminder bhej doon?" Say "haan". A real phone in the room (or the on-screen customer phone) buzzes with the WhatsApp reminder and a payment link.
6. **Payment (20 s):** on that phone, open the link and pay ₹1,000 of the ₹1,500 (demo). The Soundbox says "₹1,000 mila, khata update ho gaya". Ramesh now owes ₹500.
7. **Ask, don't guess (15 s):** from the demo controls, send a QR payment "R KUMAR ₹500". The app asks "₹500 R KUMAR se aaya. Kya ye Ramesh doodh wala hai?" Tap yes. The balance turns zero, and next time "R KUMAR" is matched without asking.
8. **Evening batch (20 s):** tap "Prepare tonight's reminders". The card says "5 logon ko reminder bhej doon?" Say "haan, sabko reminder bhej dijiye".
9. **Reply (15 s):** in Sunita aunty's chat, type "Monday ko dunga". The app shows "Sunita aunty: Monday ({date}) ko dengi. Reminders tab tak band."
10. **Bill and loan (25 s):** click a photo of a supplier bill. "Gupta Namkeen, ₹4,250, 15 din mein." Open the loan card: cash gap, a ₹50,000 working capital offer from a partner lender (demo). "The lender decides. We only used Paytm-verified data."
11. **Close (10 s):** "Shopkeepers will not type. So we let them talk. Paytm turns the notebook into collected cash and a loan-ready shop."

---

## 14. Questions the judges may ask

**Khatabook already does this. Why us?**
They need typing, they do not sit at the counter, and they cannot see Paytm QR payments. We remove typing and update the khata from payments Paytm already processes.

**How accurate is the handwriting reading?**
We measure it on 200 real pages before the pilot (go if 80% of rows are right before confirming). The shopkeeper always confirms, and the AI highlights what it is unsure about.

**Can a shopkeeper fake udhaar to get a bigger loan?**
Loan size uses only Paytm-verified data: QR sales, udhaar repaid through Paytm and supplier bills. Self-written numbers are shown for context only.

**Is messaging customers spam?**
Only customers who agreed get messages, at most one batch reminder a week, never at night, and every batch is approved by the shopkeeper. One reply of STOP ends it.

**What if the AI gets it wrong?**
Nothing is saved or sent without confirmation, unclear cases become one-tap questions, and every action is logged.

**Why Sarvam and not a global model?**
It is built for Indian languages and Indic handwriting, its 105B model is open-weight so Paytm can host it in India, and it fits the RBI rule on keeping payment data in India.

**How does Paytm make money if the khata is free?**
Loan distribution, better risk on the merchant loan book, Soundbox retention and more payment volume.

**Does voice even work in a noisy shop?**
Push to talk, numbers are always read back, and every step has a tap option.

---

## 15. Sources

- Paytm Q2 FY27 results (1.64 crore subscription merchants): https://yourstory.com/2026/10/paytm-sees-10x-rise-in-net-profit-in-q2-of-fy27
- Paytm AI Soundbox launch, 11 languages: https://paytm.com/blog/artificial-intelligence/paytm-launches-indias-first-ai-soundbox-for-payments/
- Paytm's plan to sell AI agents to lenders and insurers: https://www.freepressjournal.in/business/paytm-bets-big-on-ai-plans-to-offer-ai-agents-to-banks-and-insurers-in-india-and-uae
- Kirana stores and digital adoption (15 million stores): https://www.siliconindia.com/news/business/15-million-kirana-stores-in-india-embrace-eb2b-transformation-nid-231882-cid-3.html
- OkCredit features: https://okcredit.in/en/
- Khata and billing apps compared, 2026: https://thekedarai.pages.dev/articles/digital-billing-for-kirana-khatabook-vyapar-okcredit/
- Sarvam models and pricing: https://docs.sarvam.ai/api/getting-started/models
- Sarvam Vision: https://docs.sarvam.ai/api/getting-started/models/sarvam-vision
- Sarvam 30B and 105B open-weight release: https://www.opensourceforu.com/2026/03/sarvam-releases-30b-and-105b-llms-under-apache-2-0/
- WhatsApp coexistence: https://docs.360dialog.com/docs/hub/embedded-signup/whatsapp-coexistence
