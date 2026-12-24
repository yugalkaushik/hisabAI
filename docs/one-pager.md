# HisabAI

## 1. Team and Theme

**Team:** MegaByte · **Members:** Yugal Kaushik, Laeba Firdous
**Theme:** Credit, grow the book and the segments Problem statement: *Credit for the merchant and the micro-enterprise.*

## 2. Customer and Problem

Owners of small kirana and general stores in Tier 2 to 4 towns sell on udhaar to regular customers and write it in a paper notebook. Khata apps exist, but many owners give up because typing each entry while serving customers is slower than writing. So money stays stuck, entries get missed and asking for payment feels awkward. Lenders never see this side of the business, so loans are hard to get or the wrong size.

## 3. The Idea

HisabAI is a voice and photo khata inside the Paytm for Business app. The shopkeeper clicks a photo of the notebook or just speaks ("Ramesh ko 300 udhaar likh do", "reminder bhej do"). It sends WhatsApp reminders with a Paytm payment link after the shopkeeper confirms, and updates itself when the customer pays. Udhaar, supplier bills and QR sales together show the shop's cash gap, which a partner lender uses to offer a right-sized working capital loan.

AI is the core. Sarvam models read handwriting in Indian languages, understand the shopkeeper's voice and answer back, and match UPI names like "R KUMAR" to khata names, asking when unsure. Without AI the shopkeeper must type, which is why they left khata apps.

## 4. Market and Capture

- **Segment:** about 1.2 to 1.5 crore kirana stores in India. Paytm has 1.64 crore merchants on subscription plans.
- **Market:** about ₹30,000 crore stuck in udhaar at any time (our estimate, at ₹20,000 to ₹30,000 per shop).
- **Capture (12 to 24 months):** 10 lakh shops using HisabAI and 1.5 lakh loans of about ₹50,000, around ₹750 crore distributed.

## 5. Why Paytm

Paytm owns the QR code and Soundbox at the counter, so it can match payments to the khata automatically. A standalone khata app cannot. The AI Soundbox already speaks 11 languages, and Paytm already distributes merchant loans. HisabAI adds data Paytm lacks today: what customers owe the shop and what the shop owes suppliers.

## 6. Regulatory and Partner Route

- Loans from RBI-regulated banks and NBFCs under the RBI Digital Lending Directions, with Paytm as lending service provider. The lender decides, a Key Fact Statement is shown, and money moves directly between lender and shop.
- DPDP Act: shopkeeper consent, and customer data is used only for that shop's khata. WhatsApp reminders go only to customers who opted in. We store text, not voice.
- **Open questions:** Will lenders use khata data or only Paytm-verified flows? Does Sarvam's speech API keep data in India?

## 7. First Pilot

45 days, 10,000 Soundbox merchants who keep a paper khata, in one Hindi and one Tamil city. Half get HisabAI, half a plain digital khata.

- **Metric:** share of udhaar value repaid through Paytm within 30 days.
- **Target:** at least 25% and twice the control group, with 5% of shops accepting a loan offer. We stop if it is under 10%, or if under 40% of shops still use it in week 4.

## 8. What We Need

2 engineers, 1 PM, a part-time designer, 1 risk analyst and 2 field staff per city. About ₹15 lakh for AI and WhatsApp usage, onboarding and incentives. Soundbox merchant list, QR settlement data and UPI payer names, with consent. Partners: Sarvam AI, a WhatsApp Business provider and one lending partner.
