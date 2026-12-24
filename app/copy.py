"""All user-facing text (docs/context.md section 7).

Display text for Hindi is simple Hinglish in Latin letters. Spoken Hindi is Devanagari so the
voice sounds natural. Amount placeholders receive already grouped digits ("1,200"), the
templates add the rupee sign themselves.
"""

from app.money import group_inr

# ---------- 7.1 Voice replies: key -> {display_hi, speak_hi, en} ----------

VOICE: dict[str, dict[str, str]] = {
    "balance": {
        "display_hi": "{name} ka ₹{amount} baaki hai, {days} din se.",
        "speak_hi": "{name_native} का ₹{amount} बाकी है, {days} दिन से।",
        "en": "{name} owes ₹{amount}, for {days} days.",
    },
    "balance_zero": {
        "display_hi": "{name} ka koi udhaar baaki nahi hai.",
        "speak_hi": "{name_native} का कोई उधार बाकी नहीं है।",
        "en": "{name} has nothing pending.",
    },
    "add_readback": {
        "display_hi": "{name}, ₹{amount} udhaar. Sahi hai?",
        "speak_hi": "{name_native}, ₹{amount} उधार। सही है?",
        "en": "{name}, ₹{amount} on credit. Correct?",
    },
    "add_done": {
        "display_hi": "Likh diya. Ab {name} ka ₹{balance} baaki hai.",
        "speak_hi": "लिख दिया। अब {name_native} का ₹{balance} बाकी है।",
        "en": "Done. {name} now owes ₹{balance}.",
    },
    "pay_readback": {
        "display_hi": "{name} ne ₹{amount} diye. Sahi hai?",
        "speak_hi": "{name_native} ने ₹{amount} दिए। सही है?",
        "en": "{name} paid ₹{amount}. Correct?",
    },
    "pay_done": {
        "display_hi": "Jama kar liya. Ab {name} ka ₹{balance} baaki hai.",
        "speak_hi": "जमा कर लिया। अब {name_native} का ₹{balance} बाकी है।",
        "en": "Saved. {name} now owes ₹{balance}.",
    },
    "remind_readback": {
        "display_hi": "{name} ko ₹{amount} ka reminder bhej doon?",
        "speak_hi": "{name_native} को ₹{amount} का रिमाइंडर भेज दूँ?",
        "en": "Send {name} a reminder for ₹{amount}?",
    },
    "remind_done": {
        "display_hi": "Reminder app chat mein dikhaya. WhatsApp par nahi bheja.",
        "speak_hi": "रिमाइंडर ऐप चैट में दिखाया। व्हाट्सऐप पर नहीं भेजा।",
        "en": "Reminder shown in the in-app chat. Not sent on WhatsApp.",
    },
    "remind_sent": {
        "display_hi": "Reminder WhatsApp par bhej diya.",
        "speak_hi": "रिमाइंडर व्हाट्सऐप पर भेज दिया।",
        "en": "Reminder sent on WhatsApp.",
    },
    "remind_delivery_unavailable": {
        "display_hi": "WhatsApp API setup adhura hai. Reminder nahi bheja.",
        "speak_hi": "व्हाट्सऐप API सेटअप अधूरा है। रिमाइंडर नहीं भेजा।",
        "en": "WhatsApp API setup is incomplete. No reminder was sent.",
    },
    "remind_delivery_failed": {
        "display_hi": "{name} ko WhatsApp reminder nahi gaya. Setup ya number check karke dobara try karein.",
        "speak_hi": "{name_native} को व्हाट्सऐप रिमाइंडर नहीं गया। सेटअप या नंबर जाँचकर फिर कोशिश करें।",
        "en": "The WhatsApp reminder to {name} was not confirmed. Check the setup or number before retrying.",
    },
    "remind_recent": {
        "display_hi": "{name} ko {days} din pehle reminder gaya tha. Phir bhi bhej doon?",
        "speak_hi": "{name_native} को {days} दिन पहले रिमाइंडर गया था। फिर भी भेजूँ?",
        "en": "{name} got a reminder {days} days ago. Send again?",
    },
    "remind_no_optin": {
        "display_hi": "{name} ne WhatsApp reminder ke liye haan nahi kaha hai. Aap link khud share kar sakte hain.",
        "speak_hi": "{name_native} ने व्हाट्सऐप रिमाइंडर के लिए हाँ नहीं कहा है। आप लिंक खुद शेयर कर सकते हैं।",
        "en": "{name} has not agreed to WhatsApp reminders. You can share the link yourself.",
    },
    "remind_night": {
        "display_hi": "Abhi raat hai. Kal subah 9 baje bhej doon?",
        "speak_hi": "अभी रात है। कल सुबह 9 बजे भेज दूँ?",
        "en": "It is late. Send at 9 tomorrow morning?",
    },
    "remind_scheduled_status": {
        "display_hi": "Schedule hua. Abhi nahi bheja.",
        "speak_hi": "शेड्यूल हुआ। अभी नहीं भेजा।",
        "en": "Scheduled. Not sent yet.",
    },
    "remind_recent_today": {
        "display_hi": "{name} ko aaj hi reminder gaya tha. Phir bhi bhej doon?",
        "speak_hi": "{name_native} को आज ही रिमाइंडर गया था। फिर भी भेजूँ?",
        "en": "{name} got a reminder today. Send again?",
    },
    "remind_promise": {
        "display_hi": "{name} ne {date} tak dene ko kaha hai. Phir bhi bhej doon?",
        "speak_hi": "{name_native} ने {date} तक देने को कहा है। फिर भी भेजूँ?",
        "en": "{name} promised to pay by {date}. Send anyway?",
    },
    "remind_stopped": {
        "display_hi": "{name} ne reminder band karwa diye hain.",
        "speak_hi": "{name_native} ने रिमाइंडर बंद करवा दिए हैं।",
        "en": "{name} has stopped reminders.",
    },
    "remind_paused": {
        "display_hi": "{name} ke reminder abhi ruke hue hain.",
        "speak_hi": "{name_native} के रिमाइंडर अभी रुके हुए हैं।",
        "en": "Reminders for {name} are paused.",
    },
    "remind_scheduled": {
        "display_hi": "{name} ka reminder kal subah 9 baje ke liye schedule kiya. Abhi nahi bheja.",
        "speak_hi": "{name_native} का रिमाइंडर कल सुबह 9 बजे के लिए शेड्यूल किया। अभी नहीं भेजा।",
        "en": "{name}'s reminder is scheduled for 9 tomorrow morning. It has not been sent yet.",
    },
    "remind_already_scheduled": {
        "display_hi": "{name} ka reminder kal subah 9 baje ke liye schedule hai. Abhi nahi bheja.",
        "speak_hi": "{name_native} का रिमाइंडर कल सुबह 9 बजे के लिए शेड्यूल है। अभी नहीं भेजा।",
        "en": "{name}'s reminder is scheduled for 9 tomorrow morning. It has not been sent yet.",
    },
    "no_customer": {
        "display_hi": "{name} naam ka koi customer nahi mila.",
        "speak_hi": "{name_native} नाम का कोई कस्टमर नहीं मिला।",
        "en": "I could not find a customer called {name}.",
    },
    "new_customer": {
        "display_hi": "{name} naam ka koi customer nahi mila. Naya customer bana dun?",
        "speak_hi": "{name_native} नाम का कोई कस्टमर नहीं मिला। नया कस्टमर बना दूँ?",
        "en": "I could not find a customer called {name}. Shall I add them as a new customer?",
    },
    "ask_customer": {
        "display_hi": "Kis customer ka? Naam boliye.",
        "speak_hi": "किस कस्टमर का? नाम बोलिए।",
        "en": "Which customer? Please say the name.",
    },
    "ask_amount": {
        "display_hi": "{name} ke liye kitne rupaye?",
        "speak_hi": "{name_native} के लिए कितने रुपये?",
        "en": "How much for {name}?",
    },
    "nothing_pending": {
        "display_hi": "Abhi haan karne ke liye kuch nahi hai.",
        "speak_hi": "अभी हाँ करने के लिए कुछ नहीं है।",
        "en": "There is nothing to confirm right now.",
    },
    "expired": {
        "display_hi": "Ye baat purani ho gayi. Phir se boliye.",
        "speak_hi": "ये बात पुरानी हो गई। फिर से बोलिए।",
        "en": "That request timed out. Please say it again.",
    },
    "batch_left_out": {
        "display_hi": "{names} ko nahi bheja.",
        "speak_hi": "{names_native} को नहीं भेजा।",
        "en": "Left out: {names}.",
    },
    "which_one": {
        "display_hi": "{a} ya {b}?",
        "speak_hi": "{a_native} या {b_native}?",
        "en": "{a} or {b}?",
    },
    "total": {
        "display_hi": "Kul ₹{total} udhaar baaki hai, {count} logon par.",
        "speak_hi": "कुल ₹{total} उधार बाकी है, {count} लोगों पर।",
        "en": "₹{total} is pending from {count} customers.",
    },
    "today": {
        "display_hi": "Aaj ₹{amount} wapas aaya, {count} logon se.",
        "speak_hi": "आज ₹{amount} वापस आया, {count} लोगों से।",
        "en": "₹{amount} came back today from {count} customers.",
    },
    "top": {
        "display_hi": "Sabse zyada baaki: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}.",
        "speak_hi": "सबसे ज़्यादा बाकी: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}।",
        "en": "Highest dues: {n1} ₹{a1}, {n2} ₹{a2}, {n3} ₹{a3}.",
    },
    "supplier": {
        "display_hi": "Agle 30 din mein suppliers ko ₹{total} dena hai. Sabse pehle {supplier} ko ₹{amount}, {when} tak.",
        "speak_hi": "अगले 30 दिन में सप्लायर को ₹{total} देना है। सबसे पहले {supplier} को ₹{amount}, {when} तक।",
        "en": "You owe suppliers ₹{total} in the next 30 days. First is {supplier}, ₹{amount} by {when}.",
    },
    "batch_ready": {
        "display_hi": "Aaj {count} logon ko reminder bhej doon? Kul ₹{total}.",
        "speak_hi": "आज {count} लोगों को रिमाइंडर भेज दूँ? कुल ₹{total}।",
        "en": "{count} reminders tonight, ₹{total} total. Shall I send them?",
    },
    "batch_empty": {
        "display_hi": "Aaj kisi ko reminder bhejne ki zaroorat nahi hai.",
        "speak_hi": "आज किसी को रिमाइंडर भेजने की ज़रूरत नहीं है।",
        "en": "No one needs a reminder tonight.",
    },
    "batch_done": {
        "display_hi": "{count} reminder bhej diye.",
        "speak_hi": "{count} रिमाइंडर भेज दिए।",
        "en": "Sent {count} reminders.",
    },
    "batch_done_simulated": {
        "display_hi": "{count} reminder app chat mein dikhaye. WhatsApp par nahi bheje.",
        "speak_hi": "{count} रिमाइंडर ऐप चैट में दिखाए। व्हाट्सऐप पर नहीं भेजे।",
        "en": "Showed {count} reminders in the in-app chat. None were sent on WhatsApp.",
    },
    "batch_partial": {
        "display_hi": "{sent} reminder WhatsApp par gaye, {scheduled} schedule hue, {failed} nahi gaye.",
        "speak_hi": "{sent} रिमाइंडर व्हाट्सऐप पर गए, {scheduled} शेड्यूल हुए, {failed} नहीं गए।",
        "en": "{sent} reminders sent, {scheduled} scheduled, and {failed} not sent.",
    },
    "batch_partial_simulated": {
        "display_hi": "{sent} reminder app chat mein dikhaye, {scheduled} schedule hue, {failed} nahi gaye.",
        "speak_hi": "{sent} रिमाइंडर ऐप चैट में दिखाए, {scheduled} शेड्यूल हुए, {failed} नहीं गए।",
        "en": "{sent} reminders shown in the in-app chat, {scheduled} scheduled, and {failed} not delivered.",
    },
    "batch_delivery_failed": {
        "display_hi": "Koi reminder WhatsApp par nahi gaya. API setup ya customer number check karein.",
        "speak_hi": "कोई रिमाइंडर व्हाट्सऐप पर नहीं गया। API सेटअप या ग्राहक का नंबर जाँचें।",
        "en": "No WhatsApp reminders were sent. Check the API setup or customer numbers.",
    },
    "batch_scheduled": {
        "display_hi": "{count} reminder kal subah 9 baje jayenge.",
        "speak_hi": "{count} रिमाइंडर कल सुबह 9 बजे जाएँगे।",
        "en": "{count} reminders will go at 9 tomorrow morning.",
    },
    "batch_skipped": {
        "display_hi": "Theek hai, aaj reminder nahi bhejenge.",
        "speak_hi": "ठीक है, आज रिमाइंडर नहीं भेजेंगे।",
        "en": "Okay, no reminders tonight.",
    },
    "cancelled": {
        "display_hi": "Theek hai, rehne diya.",
        "speak_hi": "ठीक है, रहने दिया।",
        "en": "Okay, cancelled.",
    },
    "loan_ready": {
        "display_hi": "Loan ready! Score {score}, ₹{amount} tak mil sakta hai.",
        "speak_hi": "लोन रेडी! स्कोर {score}, ₹{amount} तक मिल सकता है।",
        "en": "Loan ready! Score {score}, up to ₹{amount} available.",
    },
    "loan_not_ready": {
        "display_hi": "Abhi loan nahi mil sakta. Score {score}. {reasons}",
        "speak_hi": "अभी लोन नहीं मिल सकता। स्कोर {score}। {reasons_speak}",
        "en": "Not loan-ready yet. Score {score}. {reasons}",
    },
    "unknown": {
        "display_hi": "Maaf kijiye, samajh nahi aaya. Aise boliye: Ramesh ka kitna udhaar hai?",
        "speak_hi": "माफ़ कीजिए, समझ नहीं आया। ऐसे बोलिए: रमेश का कितना उधार है?",
        "en": "Sorry, I did not get that. Try: How much does Ramesh owe?",
    },
}

# ---------- 7.2 Soundbox lines (never a balance, rule R17) ----------

SOUNDBOX = {
    "matched": {"display": "₹{amount} mila, khata update ho gaya", "speak_hi": "₹{amount} मिला, खाता अपडेट हो गया।"},
    "other": {"display": "₹{amount} mila", "speak_hi": "₹{amount} मिला।"},
}

# ---------- 7.3 WhatsApp messages ----------

REMINDER = {
    "hi-IN": (
        "नमस्ते {greeting_name}, {shop_name} की तरफ़ से एक छोटा सा याद दिलाना: आपका ₹{amount} बाकी है।\n"
        "Paytm से यहाँ भुगतान करें: {link}\n"
        "धन्यवाद!\n"
        "(रिमाइंडर बंद करने के लिए STOP लिखें)"
    ),
    "en-IN": (
        "Hello {greeting_name}, a gentle reminder from {shop_name}: ₹{amount} is pending.\n"
        "Pay on Paytm here: {link}\n"
        "Thank you!\n"
        "(Reply STOP to stop reminders)"
    ),
    "ta-IN": (
        "வணக்கம் {greeting_name}, {shop_name} கடையிலிருந்து ஒரு சிறிய நினைவூட்டல்: உங்கள் நிலுவைத் தொகை ₹{amount}.\n"
        "Paytm மூலம் இங்கே செலுத்தலாம்: {link}\n"
        "நன்றி!\n"
        "(நினைவூட்டல் வேண்டாம் என்றால் STOP என்று அனுப்பவும்)"
    ),
}

THANK_YOU = {
    "hi-IN": "धन्यवाद {greeting_name}! ₹{amount} मिल गए। - {shop_name}",
    "en-IN": "Thank you {greeting_name}! ₹{amount} received. - {shop_name}",
}

AFTER_STOP = {
    "hi-IN": "ठीक है, अब आपको रिमाइंडर नहीं भेजे जाएँगे। - {shop_name}",
    "en-IN": "Okay, you will not get any more reminders. - {shop_name}",
}

# ---------- 7.4 Shopkeeper notes from customer replies ----------

REPLY_NOTES = {
    "PROMISE_TO_PAY": "{name}: {weekday} ({date}) ko denge. Reminder tab tak band.",
    "ALREADY_PAID": "{name} keh rahe hain unhone de diya. Check karein?",
    "DISPUTE": "{name} ko amount par shak hai. Check karein?",
    "STOP": "{name} ne reminder band karwa diye.",
}


def _pick(table: dict[str, str], language: str) -> str:
    return table.get(language) or table["hi-IN"]


def reminder_text(language: str, greeting_name: str, shop_name: str, amount: int, link: str) -> str:
    return _pick(REMINDER, language).format(
        greeting_name=greeting_name, shop_name=shop_name, amount=group_inr(amount), link=link
    )


def thank_you_text(language: str, greeting_name: str, shop_name: str, amount: int) -> str:
    return _pick(THANK_YOU, language).format(
        greeting_name=greeting_name, shop_name=shop_name, amount=group_inr(amount)
    )


def after_stop_text(language: str, shop_name: str) -> str:
    return _pick(AFTER_STOP, language).format(shop_name=shop_name)


def display(key: str, **values: object) -> str:
    """The Hinglish display line for a voice reply key, with values filled in."""
    return VOICE[key]["display_hi"].format(**values)


def reply(key: str, language: str = "hi-IN", **values: object) -> tuple[str, str]:
    """(display text, spoken text) for a voice reply in the shopkeeper's language.

    Hindi shows Hinglish and speaks Devanagari (with the *_native names). English uses the same
    sentence for both. Tamil replies are written from facts elsewhere (services/voice.py).
    """
    line = VOICE[key]
    if language == "en-IN":
        text = line["en"].format(**values)
        return text, text
    return line["display_hi"].format(**values), line["speak_hi"].format(**values)
