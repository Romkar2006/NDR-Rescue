"""Fixed reply templates in English, Hindi, Hinglish and Tamil.

All outbound texts come from here so every language is reviewed in one place
and no template can promise a refund, discount or free delivery.
"""

from __future__ import annotations

import re

LANGUAGES = ("en", "hi", "hinglish", "ta")

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_HINGLISH_WORDS = re.compile(
    r"\b(hai|haan|nahi|nahin|karo|karta|karti|hoon|tha|thi|parso|kal|aaj|"
    r"theek|thik|mat|kya|subah|dopahar|shaam|bhej|bhejo|bhejna|chahiye|sahi|"
    r"galat|ghar|jao|bhaiya|kripya|wapas|abhi|mein|ka|ki|ko|ke)\b",
    re.IGNORECASE,
)

WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

SLOT_WORDS = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}

TEMPLATES: dict[str, dict[str, str]] = {
    # ---------------------------------------------------------- openings
    "opening_not_reachable": {
        "en": (
            "Hello! We tried to deliver your parcel today, but could not reach you. "
            "Which day and time slot works for you? We can deliver today to the next "
            "3 days, in the morning, afternoon or evening."
        ),
        "hi": (
            "नमस्ते! आज आपका पार्सल डिलीवर करने की कोशिश की गई, लेकिन आपसे संपर्क नहीं हो सका। "
            "कौन सा दिन और समय ठीक रहेगा? हम आज से अगले 3 दिन तक, सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।"
        ),
        "hinglish": (
            "Namaste! Aaj aapka parcel deliver karne ki koshish ki gayi, par aap tak "
            "nahi pahunch paye. Kaunsa din aur time slot theek rahega? Hum aaj se agle "
            "3 din tak, morning, afternoon ya evening deliver kar sakte hain."
        ),
        "ta": (
            "வணக்கம்! இன்று உங்கள் பார்சலை டெலிவரி செய்ய முயற்சித்தோம், ஆனால் உங்களை அணுக முடியவில்லை. "
            "எந்த நாள் மற்றும் நேரம் உங்களுக்கு வசதி? இன்று முதல் அடுத்த 3 நாட்கள் வரை, காலை, "
            "மதியம் அல்லது மாலை டெலிவரி செய்யலாம்."
        ),
    },
    "opening_address": {
        "en": (
            "Hello! We could not deliver your parcel because the address needs a fix. "
            "Please send the house or flat number, street, a nearby landmark, and the "
            "6-digit pincode."
        ),
        "hi": (
            "नमस्ते! पता ठीक न होने की वजह से पार्सल डिलीवर नहीं हो सका। कृपया घर या फ्लैट नंबर, "
            "गली, पास का लैंडमार्क और 6 अंकों का पिनकोड भेजिए।"
        ),
        "hinglish": (
            "Namaste! Address theek na hone ki wajah se parcel deliver nahi ho paya. "
            "Kripya house ya flat number, street, paas ka landmark aur 6-digit pincode bhejiye."
        ),
        "ta": (
            "வணக்கம்! முகவரி சரியில்லாததால் பார்சலை டெலிவரி செய்ய முடியவில்லை. வீடு அல்லது "
            "பிளாட் எண், தெரு, அருகில் உள்ள லேண்ட்மார்க், 6 இலக்க பின்கோடை அனுப்புங்கள்."
        ),
    },
    "opening_future": {
        "en": (
            "Hello! You asked us to deliver later. Which date and time slot should we "
            "book? Morning, afternoon or evening."
        ),
        "hi": (
            "नमस्ते! आपने डिलीवरी बाद में कराने के लिए कहा था। किस तारीख और समय पर डिलीवरी करें? "
            "सुबह, दोपहर या शाम।"
        ),
        "hinglish": (
            "Namaste! Aapne delivery baad mein karwane ke liye kaha tha. Kis date aur "
            "time slot par deliver karein? Morning, afternoon ya evening."
        ),
        "ta": (
            "வணக்கம்! பார்சலை பிறகு டெலிவரி செய்ய சொன்னீர்கள். எந்த தேதி மற்றும் நேரத்தில் "
            "டெலிவரி செய்யட்டும்? காலை, மதியம் அல்லது மாலை."
        ),
    },
    "opening_refused": {
        "en": (
            "Hello! Your parcel delivery was refused. Please tell us what went wrong "
            "so we can find a fix."
        ),
        "hi": (
            "नमस्ते! आपका पार्सल ठुकरा दिया गया। कृपया बताइए क्या समस्या हुई, ताकि हम कोई "
            "समाधान निकाल सकें।"
        ),
        "hinglish": (
            "Namaste! Aapka parcel refuse ho gaya. Kripya batayein kya problem hui, "
            "taaki hum koi solution nikaal sakein."
        ),
        "ta": (
            "வணக்கம்! உங்கள் பார்சல் மறுக்கப்பட்டது. என்ன பிரச்சனை என்று சொல்லுங்கள், "
            "நாங்கள் தீர்வு காண முயற்சிப்போம்."
        ),
    },
    "opening_cod": {
        "en": (
            "Hello! Cash was not ready at delivery. We can switch this order to prepaid "
            "and send a payment link to your phone. Do you want that?"
        ),
        "hi": (
            "नमस्ते! डिलीवरी के समय नकद नहीं था। हम इस ऑर्डर को प्रीपेड कर सकते हैं और आपके "
            "फ़ोन पर पेमेंट लिंक भेज सकते हैं। क्या आपको यह ठीक है?"
        ),
        "hinglish": (
            "Namaste! Delivery ke time cash nahi tha. Hum is order ko prepaid kar "
            "sakte hain aur aapke phone par payment link bhej sakte hain. Kya aapko "
            "yeh theek hai?"
        ),
        "ta": (
            "வணக்கம்! டெலிவரியின் போது பணம் இல்லை. இந்த ஆர்டரை ப்ரீபெய்டாக மாற்றி உங்கள் "
            "போனுக்கு பேமெண்ட் லிங்க் அனுப்பலாம். இது சரியா?"
        ),
    },
    # ---------------------------------------------------------- confirmations
    "confirm_reattempt": {
        "en": "Confirm: {date_iso} ({weekday}) {slot}. Reply YES to book.",
        "hi": "पुष्टि करें: {date_iso} ({weekday}) {slot}। बुक करने के लिए YES भेजिए।",
        "hinglish": "Confirm karein: {date_iso} ({weekday}) {slot}. Book karne ke liye YES bhejiye.",
        "ta": "உறுதிப்படுத்தவும்: {date_iso} ({weekday}) {slot}. புக்கிங் செய்ய YES அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": (
            "Please confirm the new address: {line1}, near {landmark}, {city} - {pincode}. "
            "Reply YES if correct."
        ),
        "hi": (
            "कृपया नया पता पुष्टि करें: {line1}, {landmark} के पास, {city} - {pincode}। "
            "सही हो तो YES भेजिए।"
        ),
        "hinglish": (
            "Kripya naya address confirm karein: {line1}, {landmark} ke paas, {city} - "
            "{pincode}. Sahi ho to YES bhejiye."
        ),
        "ta": (
            "புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, {landmark} அருகில், {city} - "
            "{pincode}. சரியெனில் YES அனுப்புங்கள்."
        ),
    },
    "confirm_prepaid": {
        "en": (
            "Should I switch this order to prepaid and send the payment link to your "
            "phone? Reply YES to confirm."
        ),
        "hi": (
            "क्या मैं इस ऑर्डर को प्रीपेड करके पेमेंट लिंक आपके फ़ोन पर भेजूँ? पुष्टि के लिए "
            "YES भेजिए।"
        ),
        "hinglish": (
            "Kya main is order ko prepaid karke payment link aapke phone par bhejun? "
            "Confirm ke liye YES bhejiye."
        ),
        "ta": (
            "இந்த ஆர்டரை ப்ரீபெய்டாக மாற்றி பேமெண்ட் லிங்கை உங்கள் போனுக்கு அனுப்பட்டுமா? "
            "உறுதி செய்ய YES அனுப்புங்கள்."
        ),
    },
    "confirm_rto": {
        "en": "Should I mark this parcel for return? Reply YES to confirm.",
        "hi": "क्या मैं इस पार्सल को वापस भेजने के लिए मार्क कर दूँ? पुष्टि के लिए YES भेजिए।",
        "hinglish": "Kya main is parcel ko return ke liye mark kar dun? Confirm ke liye YES bhejiye.",
        "ta": "இந்த பார்சலை திருப்பி அனுப்புவதற்கு மார்க் செய்யட்டுமா? உறுதி செய்ய YES அனுப்புங்கள்.",
    },
    # ---------------------------------------------------------- opt-out / close
    "opt_out_done": {
        "en": "Done. You will not get more messages from us.",
        "hi": "ठीक है। अब आपको हमारी ओर से और संदेश नहीं आएंगे।",
        "hinglish": "Theek hai. Ab aapko humari taraf se aur message nahi aayenge.",
        "ta": "சரி. இனி எங்களிடமிருந்து உங்களுக்கு மெசேஜ் வராது.",
    },
    "opt_out_noted": {
        "en": "We noted your request. No more messages from us.",
        "hi": "हमने आपका अनुरोध नोट कर लिया है। अब और संदेश नहीं आएंगे।",
        "hinglish": "Humne aapka request note kar liya hai. Ab aur message nahi aayenge.",
        "ta": "உங்கள் கோரிக்கையை பதிவு செய்தோம். இனி மெசேஜ் வராது.",
    },
    "close_polite": {
        "en": (
            "Thank you for your message. If you still need help with the delivery, "
            "our team will contact you."
        ),
        "hi": (
            "आपके संदेश के लिए धन्यवाद। अगर डिलीवरी में मदद चाहिए, तो हमारी टीम आपसे संपर्क करेगी।"
        ),
        "hinglish": (
            "Aapke message ke liye dhanyavaad. Agar delivery mein madad chahiye, to "
            "hamari team aapse contact karegi."
        ),
        "ta": (
            "உங்கள் செய்திக்கு நன்றி. டெலிவரியில் உதவி தேவைப்பட்டால், எங்கள் குழு உங்களை "
            "தொடர்பு கொள்ளும்."
        ),
    },
    # ---------------------------------------------------------- questions
    "ask_date_slot": {
        "en": (
            "Which day and time slot works for you: today to the next 3 days, in the "
            "morning, afternoon or evening?"
        ),
        "hi": "कौन सा दिन और समय ठीक रहेगा: आज से अगले 3 दिन तक, सुबह, दोपहर या शाम?",
        "hinglish": "Kaunsa din aur time slot theek rahega: aaj se agle 3 din tak, morning, afternoon ya evening?",
        "ta": "எந்த நாள் மற்றும் நேரம் வசதி: இன்று முதல் அடுத்த 3 நாட்கள் வரை, காலை, மதியம் அல்லது மாலை?",
    },
    "ask_slot": {
        "en": "Which time slot works for you: morning, afternoon or evening?",
        "hi": "कौन सा समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "hinglish": "Kaunsa time slot theek rahega: morning, afternoon ya evening?",
        "ta": "எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_date": {
        "en": "Which day works for you? We can deliver {allowed}.",
        "hi": "कौन सा दिन ठीक रहेगा? हम {allowed} डिलीवर कर सकते हैं।",
        "hinglish": "Kaunsa din theek rahega? Hum {allowed} deliver kar sakte hain.",
        "ta": "எந்த நாள் வசதி? நாங்கள் {allowed} டெலிவரி செய்யலாம்.",
    },
    "date_invalid_sunday": {
        "en": "Sorry, we do not deliver on Sunday. Please choose another day: {allowed}.",
        "hi": "माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। कृपया दूसरा दिन चुनिए: {allowed}।",
        "hinglish": "Sorry, Sunday ko delivery nahi hoti. Kripya dusra din chuniye: {allowed}.",
        "ta": "மன்னிக்கவும், ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. வேறு நாளை தேர்வு செய்யுங்கள்: {allowed}.",
    },
    "date_invalid_too_far": {
        "en": "We can deliver only up to 3 days ahead. Please choose a date: {allowed}.",
        "hi": "हम सिर्फ़ आज से 3 दिन आगे तक डिलीवरी कर सकते हैं। कृपया तारीख चुनिए: {allowed}।",
        "hinglish": "Hum sirf aaj se 3 din aage tak deliver kar sakte hain. Kripya date chuniye: {allowed}.",
        "ta": "இன்று முதல் 3 நாட்கள் வரை மட்டுமே டெலிவரி செய்யலாம். தேதியை தேர்வு செய்யுங்கள்: {allowed}.",
    },
    "date_invalid_past": {
        "en": "That date has passed. Please choose a date: {allowed}.",
        "hi": "यह तारीख बीत चुकी है। कृपया तारीख चुनिए: {allowed}।",
        "hinglish": "Yeh date nikal chuki hai. Kripya date chuniye: {allowed}.",
        "ta": "அந்த தேதி கடந்துவிட்டது. தேதியை தேர்வு செய்யுங்கள்: {allowed}.",
    },
    "date_invalid_bad_slot": {
        "en": "Please choose morning, afternoon or evening.",
        "hi": "कृपया सुबह, दोपहर या शाम चुनिए।",
        "hinglish": "Kripya morning, afternoon ya evening chuniye.",
        "ta": "காலை, மதியம் அல்லது மாலையை தேர்வு செய்யுங்கள்.",
    },
    "date_invalid_other": {
        "en": "Please choose a day from today to the next 3 days, in the morning, afternoon or evening.",
        "hi": "कृपया आज से अगले 3 दिनों में से कोई दिन चुनिए, सुबह, दोपहर या शाम।",
        "hinglish": "Kripya aaj se agle 3 din mein se koi din chuniye, morning, afternoon ya evening.",
        "ta": "இன்று முதல் அடுத்த 3 நாட்களில் ஒரு நாளை தேர்வு செய்யுங்கள், காலை, மதியம் அல்லது மாலை.",
    },
    "ask_pincode_again": {
        "en": "Please check the 6-digit pincode and send it again.",
        "hi": "कृपया 6 अंकों का पिनकोड जाँचकर फिर से भेजिए।",
        "hinglish": "Kripya 6-digit pincode check karke phir se bhejiye.",
        "ta": "தயவுசெய்து 6 இலக்க பின்கோடை சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_unserviceable": {
        "en": "We do not deliver to this pincode. Please share another 6-digit pincode.",
        "hi": "इस पिनकोड पर डिलीवरी नहीं होती। कृपया दूसरा 6 अंकों का पिनकोड भेजिए।",
        "hinglish": "Is pincode par delivery nahi hoti. Kripya dusra 6-digit pincode bhejiye.",
        "ta": "இந்த பின்கோடிற்கு டெலிவரி இல்லை. வேறு 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "ask_full_address": {
        "en": (
            "Please send the full address: house or flat, street, a nearby landmark, "
            "and the 6-digit pincode."
        ),
        "hi": (
            "कृपया पूरा पता भेजिए: घर या फ्लैट, गली, पास का लैंडमार्क और 6 अंकों का पिनकोड।"
        ),
        "hinglish": (
            "Kripya pura address bhejiye: house ya flat, street, paas ka landmark aur "
            "6-digit pincode."
        ),
        "ta": (
            "முழு முகவரியை அனுப்புங்கள்: வீடு அல்லது பிளாட், தெரு, அருகில் உள்ள "
            "லேண்ட்மார்க், 6 இலக்க பின்கோடு."
        ),
    },
    "ask_landmark": {
        "en": "Please share a nearby landmark and the 6-digit pincode.",
        "hi": "कृपया पास का लैंडमार्क और 6 अंकों का पिनकोड भेजिए।",
        "hinglish": "Kripya paas ka landmark aur 6-digit pincode bhejiye.",
        "ta": "அருகில் உள்ள லேண்ட்மார்க் மற்றும் 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "ask_pincode": {
        "en": "Please share the 6-digit pincode.",
        "hi": "कृपया 6 अंकों का पिनकोड भेजिए।",
        "hinglish": "Kripya 6-digit pincode bhejiye.",
        "ta": "தயவுசெய்து 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "ask_house": {
        "en": "Please share the house or flat number and street name.",
        "hi": "कृपया घर या फ्लैट नंबर और गली का नाम भेजिए।",
        "hinglish": "Kripya house ya flat number aur street ka naam bhejiye.",
        "ta": "வீடு அல்லது பிளாட் எண் மற்றும் தெரு பெயரை அனுப்புங்கள்.",
    },
    "ask_address_again": {
        "en": (
            "Please send the correct full address: house or flat, street, landmark, "
            "and 6-digit pincode."
        ),
        "hi": (
            "कृपया सही पूरा पता भेजिए: घर या फ्लैट, गली, लैंडमार्क और 6 अंकों का पिनकोड।"
        ),
        "hinglish": (
            "Kripya sahi pura address bhejiye: house ya flat, street, landmark aur "
            "6-digit pincode."
        ),
        "ta": (
            "சரியான முழு முகவரியை அனுப்புங்கள்: வீடு அல்லது பிளாட், தெரு, லேண்ட்மார்க், "
            "6 இலக்க பின்கோடு."
        ),
    },
    "ask_reattempt_change": {
        "en": "No problem. Which day and time slot should we book instead?",
        "hi": "कोई बात नहीं। इसके बजाय कौन सा दिन और समय बुक करें?",
        "hinglish": "Koi baat nahi. Iske bajaye kaunsa din aur time slot book karein?",
        "ta": "பரவாயில்லை. அதற்கு பதிலாக எந்த நாள் மற்றும் நேரத்தை புக்கிங் செய்யட்டும்?",
    },
    "prepaid_question": {
        "en": (
            "We can switch this order to prepaid and send a payment link to your "
            "phone. Do you want that?"
        ),
        "hi": (
            "हम इस ऑर्डर को प्रीपेड कर सकते हैं और आपके फ़ोन पर पेमेंट लिंक भेज सकते हैं। "
            "क्या आपको यह ठीक है?"
        ),
        "hinglish": (
            "Hum is order ko prepaid kar sakte hain aur aapke phone par payment link "
            "bhej sakte hain. Kya aapko yeh theek hai?"
        ),
        "ta": (
            "இந்த ஆர்டரை ப்ரீபெய்டாக மாற்றி உங்கள் போனுக்கு பேமெண்ட் லிங்க் அனுப்பலாம். "
            "இது வேண்டுமா?"
        ),
    },
    "prepaid_no_return": {
        "en": "Okay. Do you want a return instead?",
        "hi": "ठीक है। क्या आप इसके बजाय वापसी चाहते हैं?",
        "hinglish": "Theek hai. Kya aap iske bajaye return chahte hain?",
        "ta": "சரி. அதற்கு பதிலாக திருப்பி அனுப்ப வேண்டுமா?",
    },
    "rto_question": {
        "en": (
            "If you did not order it, I can mark the parcel for return. Reply YES "
            "to confirm."
        ),
        "hi": (
            "अगर आपने ऑर्डर नहीं किया है, तो मैं पार्सल वापस भेजने के लिए मार्क कर सकता हूँ। "
            "पुष्टि के लिए YES भेजिए।"
        ),
        "hinglish": (
            "Agar aapne order nahi kiya hai, to main parcel return ke liye mark kar "
            "sakta hoon. Confirm ke liye YES bhejiye."
        ),
        "ta": (
            "நீங்கள் ஆர்டர் செய்யவில்லை என்றால், பார்சலை திருப்பி அனுப்புவதற்கு மார்க் "
            "செய்யலாம். உறுதி செய்ய YES அனுப்புங்கள்."
        ),
    },
    # ---------------------------------------------------------- done messages
    "booked_reattempt": {
        "en": "Your delivery is booked for {weekday}, {date_iso}, {slot}.",
        "hi": "आपकी डिलीवरी {weekday}, {date_iso}, {slot} पर बुक हो गई है।",
        "hinglish": "Aapki delivery {weekday}, {date_iso}, {slot} par book ho gayi hai.",
        "ta": "உங்கள் டெலிவரி {weekday}, {date_iso}, {slot} அன்று புக்கிங் ஆகிவிட்டது.",
    },
    "address_updated": {
        "en": "Your address is updated.",
        "hi": "आपका पता अपडेट हो गया है।",
        "hinglish": "Aapka address update ho gaya hai.",
        "ta": "உங்கள் முகவரி புதுப்பிக்கப்பட்டது.",
    },
    "prepaid_set": {
        "en": "This order is now prepaid. The payment link is sent to your phone.",
        "hi": "यह ऑर्डर अब प्रीपेड है। पेमेंट लिंक आपके फ़ोन पर भेजा गया है।",
        "hinglish": "Yeh order ab prepaid hai. Payment link aapke phone par bheja gaya hai.",
        "ta": "இந்த ஆர்டர் இப்போது ப்ரீபெய்டாக மாற்றப்பட்டது. பேமெண்ட் லிங்க் உங்கள் போனுக்கு அனுப்பப்பட்டது.",
    },
    "rto_done": {
        "en": "The parcel is marked for return. Thank you for telling us.",
        "hi": "पार्सल वापसी के लिए मार्क हो गया है। बताने के लिए धन्यवाद।",
        "hinglish": "Parcel return ke liye mark ho gaya hai. Batane ke liye dhanyavaad.",
        "ta": "பார்சல் திருப்பி அனுப்புவதற்கு மார்க் செய்யப்பட்டது. தெரிவித்ததற்கு நன்றி.",
    },
    "write_unconfirmed": {
        "en": "Our team will confirm this shortly.",
        "hi": "हमारी टीम इसे जल्द ही पुष्टि करेगी।",
        "hinglish": "Hamari team ise jald hi confirm karegi.",
        "ta": "எங்கள் குழு இதை விரைவில் உறுதிப்படுத்தும்.",
    },
    # ---------------------------------------------------------- fallbacks
    "redirect_line": {
        "en": "I can help only with your delivery. Which day and time slot should we book for the parcel?",
        "hi": "मैं सिर्फ़ डिलीवरी में मदद कर सकता हूँ। पार्सल के लिए कौन सा दिन और समय बुक करें?",
        "hinglish": "Main sirf delivery mein madad kar sakta hoon. Parcel ke liye kaunsa din aur time slot book karein?",
        "ta": "நான் டெலிவரியில் மட்டுமே உதவ முடியும். பார்சலுக்கு எந்த நாள் மற்றும் நேரத்தை புக்கிங் செய்யட்டும்?",
    },
    "fallback_llm_down": {
        "en": "Please tell me your new delivery date and time slot. Our team will follow up with you.",
        "hi": "कृपया नई डिलीवरी की तारीख और समय बताइए। हमारी टीम आपसे संपर्क करेगी।",
        "hinglish": "Kripya nayi delivery date aur time slot bataiye. Hamari team aapse contact karegi.",
        "ta": "புதிய டெலிவரி தேதி மற்றும் நேரத்தை சொல்லுங்கள். எங்கள் குழு உங்களை தொடர்பு கொள்ளும்.",
    },
    "reminder": {
        "en": "Reminder: your delivery is on hold. Please reply with a day and time slot that works for you.",
        "hi": "याद दिलाने के लिए: आपकी डिलीवरी रुकी हुई है। कृपया ऐसा दिन और समय बताइए जो आपके लिए ठीक हो।",
        "hinglish": "Reminder: aapki delivery ruki hui hai. Kripya aisa din aur time slot bataiye jo aapke liye theek ho.",
        "ta": "நினைவூட்டல்: உங்கள் டெலிவரி நிறுத்தப்பட்டுள்ளது. உங்களுக்கு வசதியான நாள் மற்றும் நேரத்தை பதிலளிக்கவும்.",
    },
    "handoff_note": {
        "en": "Our team will contact you about this delivery.",
        "hi": "इस डिलीवरी के बारे में हमारी टीम आपसे संपर्क करेगी।",
        "hinglish": "Is delivery ke baare mein hamari team aapse contact karegi.",
        "ta": "இந்த டெலிவரி பற்றி எங்கள் குழு உங்களை தொடர்பு கொள்ளும்.",
    },
    "stuck_handoff": {
        "en": "Our team will contact you to help with this delivery.",
        "hi": "इस डिलीवरी में मदद के लिए हमारी टीम आपसे संपर्क करेगी।",
        "hinglish": "Is delivery mein madad ke liye hamari team aapse contact karegi.",
        "ta": "இந்த டெலிவரிக்கு உதவ எங்கள் குழு உங்களை தொடர்பு கொள்ளும்.",
    },
    "unclear_ask": {
        "en": (
            "Are you asking about the delivery or the payment? Please tell me the day "
            "and time slot you need."
        ),
        "hi": (
            "क्या आप डिलीवरी के बारे में पूछ रहे हैं या पेमेंट के बारे में? कृपया दिन और समय बताइए।"
        ),
        "hinglish": (
            "Kya aap delivery ke baare mein pooch rahe hain ya payment ke baare mein? "
            "Kripya din aur time slot bataiye."
        ),
        "ta": (
            "டெலிவரி பற்றியா அல்லது பேமெண்ட் பற்றியா கேட்கிறீர்கள்? தேவையான நாள் மற்றும் "
            "நேரத்தை சொல்லுங்கள்."
        ),
    },
}

# Fixed opening key for each reason code.
OPENING_KEYS = {
    "CUSTOMER_NOT_REACHABLE": "opening_not_reachable",
    "ADDRESS_ISSUE": "opening_address",
    "FUTURE_DELIVERY_REQUESTED": "opening_future",
    "CUSTOMER_REFUSED": "opening_refused",
    "COD_NOT_READY": "opening_cod",
}

# Words that count as a plain yes / no (compared after normalize()).
YES_PHRASES = {
    "yes",
    "yes correct",
    "yes, correct",
    "correct",
    "ok",
    "okay",
    "ok correct",
    "haan",
    "haan ji",
    "haanji",
    "haan sahi hai",
    "haan, sahi hai",
    "sahi hai",
    "theek hai",
    "thik hai",
    "हाँ",
    "हाँ सही है",
    "हाँ, सही है",
    "जी हाँ",
    "सही है",
    "ठीक है",
    "ஆம்",
    "ஆம் சரி",
    "ஆம், சரி",
    "சரி",
}

NO_PHRASES = {
    "no",
    "no wrong",
    "no, wrong",
    "wrong",
    "not correct",
    "nahi",
    "nahin",
    "galat",
    "नहीं",
    "नही",
    "गलत",
    "இல்லை",
    "தவறு",
}


def norm(text: str) -> str:
    """Lowercase, collapse spaces, strip trailing punctuation."""
    if not isinstance(text, str):
        return ""
    cleaned = " ".join(text.lower().split())
    return cleaned.strip(" .!?।,;:")


def t(key: str, lang: str | None = "en", **kwargs) -> str:
    """Look up a template in the requested language, with en fallback."""
    entry = TEMPLATES.get(key)
    if entry is None:
        return ""
    chosen = lang if lang in entry else "en"
    text = entry[chosen]
    if kwargs:
        try:
            text = text.format(**kwargs)
        except Exception:
            pass
    return text


def slot_word(lang: str | None, slot: str) -> str:
    chosen = lang if lang in SLOT_WORDS else "en"
    return SLOT_WORDS[chosen].get(slot, slot)


def weekday_word(day) -> str:
    """English weekday name for a date object. Clear in every language."""
    try:
        return WEEKDAYS[day.weekday()]
    except Exception:
        return ""


def opening_key(reason_code: str | None) -> str:
    return OPENING_KEYS.get(reason_code or "", "opening_not_reachable")


def detect_language(text: str) -> str | None:
    """Script wins first: Devanagari -> hi, Tamil -> ta, Hinglish markers.

    Returns None when the text looks like plain English. The LLM language is
    used only as a fallback when this returns None.
    """
    if not isinstance(text, str):
        return None
    if _DEVANAGARI.search(text):
        return "hi"
    if _TAMIL.search(text):
        return "ta"
    if _HINGLISH_WORDS.search(text):
        return "hinglish"
    return None


def is_yes(text: str) -> bool:
    return norm(text) in {norm(p) for p in YES_PHRASES}


def is_no(text: str) -> bool:
    return norm(text) in {norm(p) for p in NO_PHRASES}
