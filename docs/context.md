# HisabAI: Context for Building the Prototype

This file is the single source of truth for business rules, seed data, sample inputs and text copy. Read it together with `docs/system-design.md` (architecture and APIs) and `docs/prompt.md` (build instructions and design). If these files disagree, this file wins for rules and data, and the system design wins for technical details.

---

## 1. What HisabAI is

HisabAI is a voice and photo khata (udhaar ledger) for small Indian shopkeepers, built as a feature of the Paytm merchant app. The shopkeeper never has to type:

- They click a photo of their handwritten udhaar notebook, and AI turns it into a digital khata.
- They speak in Hindi, Tamil or English ("Ramesh ko 300 udhaar likh do", "Ramesh ka kitna baaki hai?", "reminder bhej do"), and AI understands and answers by voice.
- Confirmed reminders can use a clearly labeled demo payment page; no real money moves.
- When a customer pays through Paytm, the khata updates by itself and the Soundbox announces it.
- When the AI is not sure, it asks a one-tap question instead of guessing.
- Supplier bills, udhaar and QR sales together show the shop's cash gap, and a partner lender can offer a working capital loan.

Hackathon track: Credit, "Credit for the merchant and the micro-enterprise".

---

## 2. Glossary

| Term | Meaning |
|---|---|
| Kirana | Small neighbourhood grocery or general store |
| Udhaar | Goods given on credit; the customer pays later |
| Khata | The ledger (notebook) where udhaar is written |
| Baaki | Amount still owed |
| Jama | Money received (a repayment) |
| Soundbox | Paytm's speaker device at the shop counter that announces payments |
| UPI | India's real-time payment system. The payer's name shows up in uppercase, often shortened ("R KUMAR") |
| VPA | UPI ID, like `name@bank` |
| QR sale | A payment the shop received through its Paytm QR code |
| Pay link | A customer-specific payment page sent in a reminder; this prototype's link is simulated |
| Payable | Money the shop owes a supplier |
| KFS | Key Fact Statement: the lender's one-page summary of loan cost, shown before signing |
| NBFC | Non-bank lender regulated by RBI |
| Opt-in | The customer agreed to get WhatsApp reminders |
| IST | Indian Standard Time (Asia/Kolkata). All times use IST |

---

## 3. Business rules

These rules are fixed. Implement them in plain Python, not in prompts.

**Money and balances**

- R1. Money is stored as whole rupees (integers).
- R2. Balance = sum of confirmed UDHAAR - sum of confirmed PAYMENT + sum of ADJUST. Rows with status NEEDS_REVIEW do not count.
- R3. Age of udhaar = days since the oldest udhaar entry that is not yet covered by payments, applying payments to the oldest entries first (FIFO).
- R4. Show amounts in Indian format: ₹1,200, ₹23,400, ₹1,20,000, ₹2.5 lakh in summaries.
- R5. The AI never calculates money. All numbers in replies, cards and messages come from the database.

**Confirmation and "ask, don't guess"**

- R6. Nothing is written to the khata from a photo until the shopkeeper confirms the table.
- R7. Every voice action that writes or sends (add udhaar, record payment, send reminder, approve batch) is read back and needs "haan" or a tap. Pending actions expire after 2 minutes.
- R8. A photo row needs review if confidence < 0.8, amount > ₹10,000, no amount, or the name fits more than one customer.
- R9. A UPI payer name is matched automatically only if it came through a pay link, or the shopkeeper has confirmed that exact (normalized) name before. Otherwise the app asks, then remembers the answer.

**Reminders**

- R10. Only customers with WhatsApp opt-in, not stopped and not paused, get reminders.
- R11. The evening batch includes a customer only if: balance > 0, no reminder sent in the last 7 days, the oldest unpaid udhaar is at least 3 days old, and there is no promise date in the future. Rank by amount x days outstanding. At most 20 per batch.
- R12. The batch is prepared when the shopkeeper taps "Prepare tonight's reminders" or says so. It is never sent without approval. The shopkeeper can send all, review first, remove people, or skip today.
- R13. A reminder requested by voice or tap can skip the 7-day rule, but the app warns first: "{name} ko {days} din pehle reminder gaya tha. Phir bhi bhej doon?"
- R14. No messages between 21:00 and 09:00 IST. At night, offer to schedule for 09:00.
- R15. Every reminder includes the shop name, the amount, a pay link and a STOP line. Tone is always polite. Never threaten or shame.
- R16. Customer replies: PROMISE_TO_PAY saves the promise date and pauses reminders until the day after. ALREADY_PAID or DISPUTE pauses reminders and asks the shopkeeper. STOP turns off reminders for good.

**Privacy**

- R17. The Soundbox never speaks a balance. It only says "₹{amount} mila" and, if matched, "khata update ho gaya".
- R18. Voice replies with balances play only in the merchant app.
- R19. Audio recordings are not stored. Transcripts are stored in the audit log.
- R20. Customer data is used only for this shop's khata and reminders.

**Loan readiness**

- R21. Loan size uses only Paytm-verified data (QR sales, udhaar repaid through Paytm) and supplier bills. Self-written khata numbers are shown for context only.
  Simulated demo pay-link payments are ledger-only and never count as Paytm-verified repayments.
- R22. Label it "Loan readiness (not a credit score)". The offer card always says "The lender decides" and every KFS value is marked "Demo".
- R23. Formula and checklist: see `docs/system-design.md` section 7.7.

**Clock**

- R24. All business logic uses `now_ist()`, which returns `FAKE_NOW` if set. Seed dates are relative to `now_ist()`.

---

## 4. Seed data

The seed builds an established shop that has used HisabAI for about 50 days. "Today" means `now_ist()`. "N days ago" is relative to today.

### 4.1 Merchant

| Field | Value |
|---|---|
| shop_name | Sharma Kirana Store |
| owner_name | Rajesh Sharma |
| city | Lucknow |
| language | hi-IN |
| upi_vpa | sharmakirana@demo |
| auto_thank_you | true |
| khata started | 50 days ago |

### 4.2 Named customers (12)

Phones are fake (`+91 90000 000NN`). For live Cloud API testing, `DEMO_CUSTOMER_PHONE` is the only recipient allowed when `SIMULATED_PAYMENTS=true`; the linked payment page remains simulated.

| # | display_name | name_latin | name_native | greeting_name | aliases | upi_names | opt-in | Ledger history | Balance |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Ramesh doodh wala | Ramesh Kumar | रमेश दूध वाला | Ramesh ji | doodh wala, Ramesh dudh | (none) | yes | UDHAAR 700 (15 days ago), UDHAAR 500 (6 days ago). Never reminded | 1,200 |
| 2 | Ramesh Sharma (2nd floor) | Ramesh Sharma | रमेश शर्मा | Ramesh ji | Ramesh 2nd floor | ramesh sharma | yes | UDHAAR 650 (9 days ago) | 650 |
| 3 | Sunita aunty | Sunita Verma | सुनीता आंटी | Sunita ji | Sunita, Verma aunty | sunita verma | yes | UDHAAR 1,480 (20 days ago), PAYMENT 500 by QR from "SUNITA VERMA" (8 days ago) | 980 |
| 4 | Pappu chai wala | Pradeep Gupta | पप्पू चाय वाला | Pradeep ji | Pappu, Pappu chai | (none) | no | UDHAAR 1,200 (40 days ago), UDHAAR 1,150 (25 days ago) | 2,350 |
| 5 | Arif bhai | Mohammad Arif | आरिफ़ भाई | Arif ji | Arif, Mohd Arif | mohd arif | yes | UDHAAR 860 (11 days ago) | 860 |
| 6 | Kavita madam | Kavita Singh | कविता मैडम | Kavita ji | Kavita | (none) | no | UDHAAR 450 (7 days ago) | 450 |
| 7 | Gupta ji medical | Anil Gupta | गुप्ता जी मेडिकल | Gupta ji | Gupta ji, medical wale | anil gupta | yes | UDHAAR 3,100 (22 days ago). Reminder SENT 3 days ago | 3,100 |
| 8 | Neha didi | Neha Mishra | नेहा दीदी | Neha ji | Neha | (none) | yes | UDHAAR 300 (2 days ago) | 300 |
| 9 | Raju driver | Raju Prasad | राजू ड्राइवर | Raju ji | Raju | (none) | yes | UDHAAR 1,150 (12 days ago). Reminder SENT 6 days ago. Reply "4 din mein de dunga" (6 days ago). promise_date = today + 4 | 1,150 |
| 10 | Shabana ji | Shabana Khan | शबाना जी | Shabana ji | Shabana | shabana khan | yes | UDHAAR 720 (5 days ago) | 720 |
| 11 | Deepak bhaiya | Deepak Yadav | दीपक भैया | Deepak ji | Deepak | (none) | yes | UDHAAR 640 (10 days ago), PAYMENT 200 cash (4 days ago) | 440 |
| 12 | Vikas tuition | Vikas Tiwari | विकास ट्यूशन | Vikas ji | Vikas | vikas tiwari | yes | UDHAAR 900 (28 days ago), PAYMENT 900 by QR from "VIKAS TIWARI" (14 days ago) | 0 |

Named total: ₹12,200 across 11 customers with a balance.

### 4.3 Background customers (30)

Generate 30 more customers with a fixed random seed (42), common North Indian first names plus a nickname ("Sonu", "Monu", "Bablu", "Rinku", "Guddi", "Lalit", "Anita", "Sanjay", and so on; avoid famous people's full names). All have `whatsapp_opt_in = false`.

- 20 of them have one UDHAAR of ₹300, and 10 have one UDHAAR of ₹520, dated 4 to 35 days ago. Total ₹11,200.

So the home screen starts with **₹23,400 owed by 41 customers**.

### 4.4 Past repayments (for loan readiness)

Udhaar repaid in the last 30 days must total **₹14,600**, of which **₹6,200** came through Paytm (QR or pay link):

- Named customers already give ₹1,600 (Sunita 500 QR, Deepak 200 cash, Vikas 900 QR), of which ₹1,400 is QR.
- Add 20 more PAYMENT entries (dated 1 to 29 days ago) on background customers totalling ₹13,000, of which ₹4,800 is QR (with uppercase payer names) and ₹8,200 is cash. Pair each with an extra UDHAAR of the same amount dated 31 to 50 days ago, so background balances stay as in 4.3.

### 4.5 Suppliers and payables

| Supplier | Amount | Due |
|---|---|---|
| Agarwal Traders (FMCG distributor) | ₹12,400 | in 3 days |
| Shree Dairy | ₹8,600 | in 6 days |
| Lucknow Oil Depot | ₹10,000 | in 12 days |

Total due in the next 30 days: **₹31,000**.

### 4.6 QR sales

Daily `QrSale` rows for the last 6 full months plus the current month to date. Weekdays ₹6,000 to ₹9,000, Sundays ₹10,000 to ₹12,000, 8 to 25 transactions a day, about 40% higher in the 10 days before Diwali. Scale the days so **each of the last 3 full months adds up to exactly ₹2,50,000**. Earlier months: ₹2,20,000 to ₹2,40,000.

### 4.7 Expected numbers at the start

| Number | Value |
|---|---|
| Udhaar outstanding | ₹23,400 (41 customers) |
| Repaid in last 30 days | ₹14,600 (₹6,200 through Paytm, 42%) |
| Recovery rate | 14,600 / 38,000 = 0.38 |
| Payables due in 30 days | ₹31,000 |
| Cash gap | 31,000 - 23,400 x 0.38 = about ₹22,000 |
| Monthly sales | ₹2,50,000 |
| Suggested loan | max(22,000 x 1.2, 50,000) = ₹50,000 |
| Readiness | all 4 checks pass, score 100 |
| Tonight's batch | 6 customers, ₹4,850 (Ramesh doodh wala 1,200, Ramesh Sharma 650, Sunita 980, Arif 860, Shabana 720, Deepak 440) |

Write a pytest test that checks these numbers after seeding.

---

## 5. Sample inputs the team prepares by hand

### 5.1 Today's notebook page (write this by hand, then click a photo)

Use a real notebook and a pen. Write it the way a shopkeeper would, mixing Hindi and English. Write the Arif line a bit messily on purpose.

```
        18/12
सुनीता आंटी          200
पप्पू चाय            150
Golu                 90
शबाना जी             300
Arif                 150
नेहा दीदी    जमा     300
```

Expected result after the scan:

| Row | Match | Kind | Amount | Review? |
|---|---|---|---|---|
| सुनीता आंटी | Sunita aunty | UDHAAR | 200 | no |
| पप्पू चाय | Pappu chai wala | UDHAAR | 150 | no |
| Golu | new customer "Golu" | UDHAAR | 90 | no (new customer suggested) |
| शबाना जी | Shabana ji | UDHAAR | 300 | no |
| Arif | Arif bhai | UDHAAR | 150 | yes (messy writing, low confidence) |
| नेहा दीदी जमा | Neha didi | PAYMENT | 300 | no |

Store this result in `fixtures/demo_ai_results.json` as the fallback for any khata photo.

### 5.2 A supplier bill (handwritten or printed)

```
GUPTA NAMKEEN BHANDAR
Aminabad, Lucknow
GSTIN: 09ABCDE0000F1Z0   (made up, never use a real one)
Bill No: 457        Date: 18/12/2026

Namkeen (20 pkt)        1,600
Biscuit (2 carton)      1,850
Rusk (10 pkt)             800
-----------------------------
Total                  4,250
Payment within 15 days
```

Expected: supplier "Gupta Namkeen Bhandar", total ₹4,250, bill date today, due today + 15 days (not assumed). Store as the fallback for any bill photo.

---

## 6. Voice: phrases to support

Use these as few-shot examples for the intent prompt and as test cases. Hindi can come back from speech-to-text in Devanagari or in Latin letters. Handle both.

| Shopkeeper says | Intent JSON |
|---|---|
| Ramesh ko 300 aur likh do | `{"intent":"ADD_UDHAAR","customer_name":"Ramesh","amount":300}` |
| रमेश को तीन सौ उधार लिख दो | `{"intent":"ADD_UDHAAR","customer_name":"रमेश","amount":300}` |
| Ramesh ka kitna udhaar hai? | `{"intent":"ASK_BALANCE","customer_name":"Ramesh"}` |
| Uska kitna baaki hai? | `{"intent":"ASK_BALANCE","customer_name":null}` (use last customer) |
| Reminder bhej do | `{"intent":"SEND_REMINDER","customer_name":null}` (use last customer) |
| Arif ko reminder bhejo | `{"intent":"SEND_REMINDER","customer_name":"Arif"}` |
| Sunita aunty ne 500 diye | `{"intent":"RECORD_PAYMENT","customer_name":"Sunita aunty","amount":500}` |
| Dedh hazaar Gupta ji ke naam likho | `{"intent":"ADD_UDHAAR","customer_name":"Gupta ji","amount":1500}` |
| Kul kitna udhaar hai? | `{"intent":"ASK_SUMMARY","summary_type":"TOTAL_UDHAAR"}` |
| Aaj kitna udhaar wapas aaya? | `{"intent":"ASK_SUMMARY","summary_type":"TODAY_COLLECTION"}` |
| Sabse zyada kiska baaki hai? | `{"intent":"ASK_SUMMARY","summary_type":"TOP_DEBTORS"}` |
| Supplier ko kitna dena hai? | `{"intent":"ASK_SUMMARY","summary_type":"SUPPLIER_DUES"}` |
| Aaj ke reminder taiyaar karo | `{"intent":"PREPARE_BATCH"}` |
| Haan / haan sab bhej do / haan sabko reminder bhej dijiye / sahi hai | `{"intent":"CONFIRM"}` |
| Ramesh ko mat bhejo, baaki bhej do | `{"intent":"CONFIRM","exclude_customer_names":["Ramesh"]}` |
| Nahi / cancel karo | `{"intent":"CANCEL"}` |
| How much does Ramesh owe? | `{"intent":"ASK_BALANCE","customer_name":"Ramesh"}` |
| Add 300 for Ramesh | `{"intent":"ADD_UDHAAR","customer_name":"Ramesh","amount":300}` |
| Send him a reminder | `{"intent":"SEND_REMINDER","customer_name":null}` |
| ரமேஷ்க்கு எவ்வளவு பாக்கி? | `{"intent":"ASK_BALANCE","customer_name":"ரமேஷ்"}` |
| செல்விக்கு 200 ரூபாய் கடன் எழுது | `{"intent":"ADD_UDHAAR","customer_name":"செல்வி","amount":200}` |
| நினைவூட்டல் அனுப்பு | `{"intent":"SEND_REMINDER","customer_name":null}` |
| ஆமாம் / இல்லை | CONFIRM / CANCEL |

Omitted fields are null (or an empty list for `exclude_customer_names`). Number words to handle: sau (100), hazaar (1000), dedh (1.5x), dhai (2.5x), paune (0.75x), sava (1.25x). Ask a Tamil-speaking teammate to check the Tamil lines.

---

## 7. Text copy

Display text is in simple Hinglish (Latin letters) so everyone can read it on screen. Spoken text is in Devanagari so the Hindi voice sounds natural. English versions are for `en-IN`. For `ta-IN`, generate the reply with the LLM from the same facts and check that the numbers did not change (see system design 7.3).

### 7.1 Voice replies

| Key | Display (hi) | Speak (hi) | English |
|---|---|---|---|
| balance | {name} ka ₹{amount} baaki hai, {days} din se. | {name_native} का ₹{amount} बाकी है, {days} दिन से। | {name} owes ₹{amount}, for {days} days. |
| balance_zero | {name} ka koi udhaar baaki nahi hai. | {name_native} का कोई उधार बाकी नहीं है। | {name} has nothing pending. |
| add_readback | {name}, ₹{amount} udhaar. Sahi hai? | {name_native}, ₹{amount} उधार। सही है? | {name}, ₹{amount} on credit. Correct? |
| add_done | Likh diya. Ab {name} ka ₹{balance} baaki hai. | लिख दिया। अब {name_native} का ₹{balance} बाकी है। | Done. {name} now owes ₹{balance}. |
| pay_readback | {name} ne ₹{amount} diye. Sahi hai? | {name_native} ने ₹{amount} दिए। सही है? | {name} paid ₹{amount}. Correct? |
| remind_readback | {name} ko ₹{amount} ka reminder bhej doon? | {name_native} को ₹{amount} का रिमाइंडर भेज दूँ? | Send {name} a reminder for ₹{amount}? |
| remind_done | Reminder app chat mein dikhaya. WhatsApp par nahi bheja. | रिमाइंडर ऐप चैट में दिखाया। व्हाट्सऐप पर नहीं भेजा। | Reminder shown in the in-app chat. Not sent on WhatsApp. |
| remind_sent | Reminder WhatsApp par bhej diya. | रिमाइंडर व्हाट्सऐप पर भेज दिया। | Reminder sent on WhatsApp. |
| remind_recent | {name} ko {days} din pehle reminder gaya tha. Phir bhi bhej doon? | {name_native} को {days} दिन पहले रिमाइंडर गया था। फिर भी भेजूँ? | {name} got a reminder {days} days ago. Send again? |
| remind_no_optin | {name} ne WhatsApp reminder ke liye haan nahi kaha hai. Aap link khud share kar sakte hain. | {name_native} ने व्हाट्सऐप रिमाइंडर के लिए हाँ नहीं कहा है। आप लिंक खुद शेयर कर सकते हैं। | {name} has not agreed to WhatsApp reminders. You can share the link yourself. |
| remind_night | Abhi raat hai. Kal subah 9 baje bhej doon? | अभी रात है। कल सुबह 9 बजे भेज दूँ? | It is late. Send at 9 tomorrow morning? |
| which_one | {a} ya {b}? | {a_native} या {b_native}? | {a} or {b}? |
| total | Kul ₹{total} udhaar baaki hai, {count} logon par. | कुल ₹{total} उधार बाकी है, {count} लोगों पर। | ₹{total} is pending from {count} customers. |
| today | Aaj ₹{amount} wapas aaya, {count} logon se. | आज ₹{amount} वापस आया, {count} लोगों से। | ₹{amount} came back today from {count} customers. |
| top | Sabse zyada baaki: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}. | सबसे ज़्यादा बाकी: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}। | Highest dues: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}. |
| supplier | Agle 30 din mein suppliers ko ₹{total} dena hai. Sabse pehle {supplier} ko ₹{amount}, {when} tak. | अगले 30 दिन में सप्लायर को ₹{total} देना है। सबसे पहले {supplier} को ₹{amount}, {when} तक। | You owe suppliers ₹{total} in the next 30 days. First is {supplier}, ₹{amount} by {when}. |
| batch_ready | Aaj {count} logon ko reminder bhej doon? Kul ₹{total}. | आज {count} लोगों को रिमाइंडर भेज दूँ? कुल ₹{total}। | {count} reminders tonight, ₹{total} total. Shall I send them? |
| batch_done | {count} reminder bhej diye. | {count} रिमाइंडर भेज दिए। | Sent {count} reminders. |
| cancelled | Theek hai, rehne diya. | ठीक है, रहने दिया। | Okay, cancelled. |
| unknown | Maaf kijiye, samajh nahi aaya. Aise boliye: Ramesh ka kitna udhaar hai? | माफ़ कीजिए, समझ नहीं आया। ऐसे बोलिए: रमेश का कितना उधार है? | Sorry, I did not get that. Try: How much does Ramesh owe? |

### 7.2 Soundbox lines (never a balance)

| Case | Display | Speak (hi) |
|---|---|---|
| Matched payment | ₹{amount} mila, khata update ho gaya | ₹{amount} मिला, खाता अपडेट हो गया। |
| Other payment | ₹{amount} mila | ₹{amount} मिला। |

### 7.3 WhatsApp messages

Use `greeting_name`, never the khata nickname ("Ramesh ji", not "Ramesh doodh wala").

**Reminder, Hindi:**
```
नमस्ते {greeting_name}, {shop_name} की तरफ़ से एक छोटा सा याद दिलाना: आपका ₹{amount} बाकी है।
Paytm से यहाँ भुगतान करें: {link}
धन्यवाद!
(रिमाइंडर बंद करने के लिए STOP लिखें)
```

**Reminder, English:**
```
Hello {greeting_name}, a gentle reminder from {shop_name}: ₹{amount} is pending.
Pay on Paytm here: {link}
Thank you!
(Reply STOP to stop reminders)
```

**Reminder, Tamil (check with a Tamil speaker):**
```
வணக்கம் {greeting_name}, {shop_name} கடையிலிருந்து ஒரு சிறிய நினைவூட்டல்: உங்கள் நிலுவைத் தொகை ₹{amount}.
Paytm மூலம் இங்கே செலுத்தலாம்: {link}
நன்றி!
(நினைவூட்டல் வேண்டாம் என்றால் STOP என்று அனுப்பவும்)
```

**Thank you (Hindi):** `धन्यवाद {greeting_name}! ₹{amount} मिल गए। - {shop_name}`

**Thank you (English):** `Thank you {greeting_name}! ₹{amount} received. - {shop_name}`

**After STOP (Hindi):** `ठीक है, अब आपको रिमाइंडर नहीं भेजे जाएँगे। - {shop_name}`

### 7.4 Shopkeeper notes from customer replies

| Reply intent | Note shown to shopkeeper |
|---|---|
| PROMISE_TO_PAY | {name}: {weekday} ({date}) ko denge. Reminder tab tak band. |
| ALREADY_PAID | {name} keh rahe hain unhone de diya. Check karein? |
| DISPUTE | {name} ko amount par shak hai. Check karein? |
| STOP | {name} ne reminder band karwa diye. |

### 7.5 Main UI labels

Simple English with the Hindi words shopkeepers use.

- Home cards: "Udhaar baaki" (₹23,400 from 41 customers), "Supplier dues" (₹31,000 in 30 days, ₹12,400 in 3 days), "Collected today", "Questions for you" (count of open review tasks).
- Primary actions: "Click photo", "Speak" (mic), "Prepare tonight's reminders", "Loan".
- Review card buttons: "Haan", "Nahi", "Normal sale".
- Batch card buttons: "Sabko reminder bhejein", "Pehle list dekh lein", "Aaj rehne dein".
- Pay page: "Pay ₹{amount} to {shop_name}", note "Demo payment. No real money moves."
- Loan card: "Loan readiness (not a credit score)", "Cash gap in next 30 days", "Offer from partner lender (demo)", "The lender decides".

---

## 8. Demo flow and expected state

The presenter does every step by hand. See `docs/details.md` section 13 for the spoken script.

| Step | Presenter action | Expected result |
|---|---|---|
| 1 | Open `/`, press "Reset demo" | Home: ₹23,400 from 41 customers, supplier dues ₹31,000 |
| 2 | Click photo of the notebook page (5.1) | Table of 6 rows, Arif row yellow. Confirm. Outstanding becomes ₹23,990 |
| 3 | Speak "Ramesh ko 300 aur likh do" | Chips: "Ramesh doodh wala / Ramesh Sharma". Pick doodh wala. Read back. Say "haan". Balance ₹1,500 |
| 4 | Speak "Ramesh ka kitna udhaar hai?" | Voice: "₹1,500 baaki hai, 15 din se." |
| 5 | Speak "Reminder bhej do", then "haan" | Reminder sent. Customer phone shows the message with a pay link |
| 6 | On the customer phone, open the link, change amount to 1,000, pay | Soundbox: "₹1,000 mila, khata update ho gaya". Balance ₹500 |
| 7 | Demo controls: QR payment "R KUMAR", ₹500 | Question card: "₹500 R KUMAR se aaya. Kya ye Ramesh doodh wala hai?" Tap Haan. Balance ₹0. "r kumar" saved |
| 8 | Tap "Prepare tonight's reminders", say "haan, sab bhej do" | Batch of 5 (Ramesh Sharma 650, Sunita 1,180, Arif 1,010, Shabana 1,020, Deepak 440), total ₹4,300. Sent |
| 9 | In Sunita aunty's chat, type "Monday ko dunga" | Merchant app note: "Sunita aunty: Monday ({date}) ko dengi. Reminder tab tak band." |
| 10 | Click photo of the supplier bill (5.2) | Payable: Gupta Namkeen Bhandar ₹4,250, due in 15 days |
| 11 | Open Loan | Cash gap shown, readiness 100, offer ₹50,000, "The lender decides" |

---

## 9. Out of scope for the prototype

Real Paytm APIs, real money, a real lender, GST input credit, Account Aggregator, login, multiple merchants, Android or iOS native apps.
