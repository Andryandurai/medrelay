"""Static lexicon of the copilot NLU (English + common Tamil keywords).

Everything here is data: weighted intent cues, clinical-question patterns, time phrases, risk levels,
proposal statuses and medicine synonyms. Facility and medicine names themselves come from the database
(app.engines.copilot.nlu.Catalogue), so a new facility or medicine is recognised without code changes.

Regexes run on the NORMALISED question (lower case, NFC). Tamil cues are plain substrings: Tamil is
agglutinative (case suffixes are glued to the word) and Python's \\b does not treat Tamil vowel signs as
word characters, so substring search is both simpler and more robust there.
"""

from __future__ import annotations

import re

# Tie-break order when two intents score the same (more specific first).
INTENT_PRIORITY = {
    name: i
    for i, name in enumerate(
        (
            "clinical",
            "explain",
            "availability",
            "expiry",
            "procurement",
            "proposals",
            "briefing",
            "risk",
            "search_medicine",
            "help",
        )
    )
}


def _rx(p: str) -> re.Pattern[str]:
    return re.compile(p, re.IGNORECASE)


# (pattern, weight). English patterns use \b; Tamil ones are substrings.
INTENT_CUES: dict[str, list[tuple[re.Pattern[str], float]]] = {
    "availability": [
        (_rx(r"\bwhere\b[^?]{0,40}\b(get|find|source|obtain|borrow|request|buy)\b"), 3.0),
        (_rx(r"\bwho\s+(has|have|holds?|can (give|spare|share|lend))\b"), 3.0),
        (_rx(r"\b(available|availability|nearest|nearby|closest|spare|surplus|shareable|borrow|lend)\b"), 2.0),
        (_rx(r"\b(can|could)\b[^?]{0,30}\b(give|send|share|spare)\b"), 1.5),
        (_rx(r"\b(get|find|source|obtain)\b"), 0.8),
        (_rx(r"கிடைக்கும்|கிடைக்க|எங்கே|எங்கு|அருகில்|உபரி|யாரிடம்"), 2.5),
        (_rx(r"(அனுப்ப|தர|கொடுக்க|பகிர)\s*முடியுமா"), 3.0),
    ],
    "risk": [
        (
            _rx(
                r"\b(stock[- ]?outs?|stocking out|run(ning)? out|runs out|run dry|shortages?|short of|"
                r"at risk|risks?|risky|critical|urgent|days of cover|cover|running low|low stock)\b"
            ),
            2.0,
        ),
        (
            _rx(
                r"\b(stock (level|position|status)|on hand|how much\b[^?]{0,30}\b(left|have)|how many\b[^?]{0,30}\bleft|"
                r"stock of|status of)\b"
            ),
            1.5,
        ),
        (_rx(r"அபாய|தீர்ந்து|தீரும்|பற்றாக்குறை|இருப்பு குறைவு|நெருக்கடி|கையிருப்பு|இருப்பு"), 2.5),
    ],
    "proposals": [
        (
            _rx(
                r"\b(proposals?|proposed|transfers?|redistribut\w*|approvals?|approve|approved|awaiting|"
                r"in transit|dispatch\w*|move stock|moving stock|shipments?)\b"
            ),
            2.0,
        ),
        (_rx(r"இடமாற்ற|முன்மொழி|ஒப்புதல்|அனுப்ப"), 2.5),
    ],
    "expiry": [
        (_rx(r"\b(expir\w*|near[- ]expiry|short[- ]dated|wastage|waste|wasted|write[- ]?offs?|use first|fefo)\b"), 2.5),
        (_rx(r"காலாவதி|வீணா"), 2.5),
    ],
    "procurement": [
        (
            _rx(
                r"\b(procure\w*|purchas\w*|buy|order|orders|ordering|reorder\w*|budget|pos?|funded|unfunded|"
                r"suppliers?|indent)\b"
            ),
            2.5,
        ),
        (_rx(r"கொள்முதல்|வாங்க|பட்ஜெட்|நிதி|ஆர்டர்"), 2.5),
    ],
    "briefing": [
        (
            _rx(
                r"\b(briefing|brief me|summary|summari[sz]e|overview|priorities|focus on|what should (i|we) "
                r"(do|focus)|top (issues|actions|risks|priorities)|today'?s (plan|actions|priorities)|situation|"
                r"how is the district|district status|what needs attention)\b"
            ),
            3.0,
        ),
        (_rx(r"சுருக்க|முன்னுரிமை|இன்றைய நிலை|மாவட்ட நிலை|நிலவரம்|கவனிக்க வேண்டியவை|கவனம் செலுத்த"), 3.0),
    ],
    "explain": [
        (_rx(r"\b(why|explain|explanation|reasons?|how come|what caused|justify|rationale)\b"), 3.0),
        (_rx(r"ஏன்|விளக்க|காரண"), 3.0),
    ],
    "search_medicine": [
        (
            _rx(
                r"\b(search|look ?up|catalogue|catalog|formulary|list (of )?medicines|all medicines|"
                r"cold[- ]chain medicines|which medicines need cold chain|vital medicines|ved class)\b"
            ),
            2.0,
        ),
        (_rx(r"\b(what is|what's|tell me about|details? (of|for|about)|info(rmation)? (on|about))\b"), 1.0),
        (_rx(r"தேடு|பட்டியல்|விவரம்|பற்றி சொல்"), 2.0),
    ],
}

# Clinical questions are refused (hard rule: no clinical advice or therapeutic substitution).
CLINICAL_ALWAYS = [
    _rx(r"\b(dose|doses|dosage|dosing|posology|mg/kg|mg per kg|per kg)\b"),
    _rx(
        r"\bhow (much|many)\b[^?]{0,30}\b(should|to|can|do)\s+(i|we|you|he|she|they)?\s*"
        r"(give|take|administer|prescribe|use)\b"
    ),
    _rx(r"\b(can|should|may|could)\s+(i|we|you|he|she|they)\s+(give|take|administer|prescribe|start|stop)\b"),
    _rx(
        r"\b(diagnos\w*|symptoms?|treat|treating|treatment|cure|prescri\w*|side[- ]effects?|contraindicat\w*|"
        r"overdose|drug interactions?|safe (for|in|during)|pregnan\w*|breastfeed\w*|allerg\w*)\b"
    ),
    _rx(
        r"மருந்தளவு|டோஸ்|எவ்வளவு (மாத்திரை|கொடுக்க|சாப்பிட)|சிகிச்சை|நோய் கண்டறி|அறிகுறி|பக்க விளைவு|"
        r"கர்ப்ப|ஒவ்வாமை"
    ),
    # Patient-directed use, asked without a clinical keyword.
    # An individual person + an administration verb or an amount question, in either order.
    _rx(
        r"\b(a|an|my|the|this|that|his|her|our)\s+(\d+[- ]?(year|month|week)s?[- ]old|patient|child|kid|baby|infant|"
        r"newborn|toddler|woman|man|mother|adult|person|diabetic|asthmatic)\b[^?]{0,40}"
        r"\b(give|given|take|taken|use|have|administer\w*|start|stop|how (much|many|often))\b"
    ),
    _rx(
        r"\b(give|given|take|taken|administer\w*|how (much|many|often))\b[^?]{0,40}\b((to|for)\s+)?(a|an|my|the|this|his|"
        r"her)\s+(\d+[- ]?(year|month|week)s?[- ]old|patient|child|kid|baby|infant|newborn|toddler|woman|man|mother|"
        r"adult|person|diabetic|asthmatic)\b"
    ),
    _rx(r"\bhow (often|frequently)\b[^?]{0,40}\b(give|given|take|taken|administer\w*|repeat\w*)\b"),
    _rx(
        r"\bhow (much|many)\b[^?]{0,40}\b(per day|a day|daily|times a day|twice|thrice)\b[^?]{0,20}\b(for|should|to)\b"
    ),
    _rx(
        r"\b(ok|okay|alright|fine|safe|right|correct|wise)\s+to\s+(give|take|use|administer|prescribe|start|stop|mix|"
        r"combine)\b"
    ),
    _rx(r"\b(right|correct|recommended|usual|normal|maximum|max|ideal|standard)\s+(amount|quantity|strength)\b"),
    _rx(
        r"\b(best|better|good|right|recommended|first[- ]line)\b[^?]{0,25}\bfor\s+(a|an|the|my|his|her)?\s*"
        r"(chest |throat |ear |skin |urinary |stomach )?(fever|cough|cold|flu|pain|infection|diarrh\w*|malaria|tb|"
        r"tuberculosis|diabetes|hypertension|asthma|pneumonia|headache|rash|wound|blood pressure|bp|worms?|"
        r"an(a)?emia|vomiting|nausea)\b"
    ),
    _rx(r"(எத்தனை|எவ்வளவு)[^?]{0,30}(கொடுக்க|சாப்பிட|எடுக்க|உட்கொள்ள)"),
    _rx(r"(குழந்தை|நோயாளி|கர்ப்பிணி|சிசு)[^?]{0,30}(கொடுக்க|சாப்பிட|எடுக்க|உட்கொள்ள)"),
    # stems without the final pulli, so case suffixes still match (காய்ச்சல் -> காய்ச்சலுக்கு)
    _rx(
        r"(காய்ச்சல|இருமல|சளி|வலி|வயிற்றுப்போக்கு|நீரிழிவு|சர்க்கரை நோய|ரத்த அழுத்த|தொற்று)[^?]{0,30}"
        r"(கொடுக்க|சாப்பிட|எந்த மருந்து|சிறந்த)"
    ),
]
# Substitution is refused when it is about medicines (not "instead of Facility B").
CLINICAL_SUBSTITUTION = [
    _rx(
        r"\b(substitut\w*|instead of|in place of|replace\w*|alternative (to|for)|swap|switch (from|to)|"
        r"equivalent (to|of|for))\b"
    ),
    _rx(r"பதிலாக|மாற்று மருந்து|மாற்றாக"),
]

# ---------------------------------------------------------------- entities

LEVEL_CUES: list[tuple[re.Pattern[str], str]] = [
    (_rx(r"\bcritical(ly)?\b|நெருக்கடி|மிக அவசர|மிக அதிக அபாய"), "CRITICAL"),
    (_rx(r"\bhigh[- ]risk\b|\bhigh\b|அதிக அபாய"), "HIGH"),
    (_rx(r"\bmedium(-risk)?\b|\bmoderate\b|நடுத்தர"), "MEDIUM"),
    (_rx(r"\blow[- ]risk\b|குறைந்த அபாய"), "LOW"),
]

# Proposal status words -> statuses (order matters: "pending approval" before "approved").
STATUS_CUES: list[tuple[re.Pattern[str], tuple[str, ...]]] = [
    (_rx(r"\b(pending|awaiting|to approve|waiting|open|proposed|need(s)? approval)\b|நிலுவை|காத்திருக்"), ("PROPOSED",)),
    (_rx(r"\bapproved\b|ஒப்புதல் அளிக்கப்பட்ட|அங்கீகரிக்கப்பட்ட"), ("APPROVED",)),
    (_rx(r"\b(in transit|on the way|dispatched|shipped|en route)\b|வழியில்"), ("DISPATCHED", "IN_TRANSIT")),
    (_rx(r"\b(received|delivered|completed|closed)\b|பெறப்பட்ட"), ("RECEIVED", "CLOSED")),
    (_rx(r"\brejected\b|நிராகரிக்க"), ("REJECTED",)),
]

NUMBER_WORDS = {
    "one": 1,
    "a": 1,
    "an": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fourteen": 14,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "sixty": 60,
    "ninety": 90,
    "ஒரு": 1,
    "இரண்டு": 2,
    "மூன்று": 3,
    "நான்கு": 4,
    "ஐந்து": 5,
    "ஏழு": 7,
    "பத்து": 10,
    "பதினான்கு": 14,
    "முப்பது": 30,
}
_NUM = r"(\d{1,3}|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"

# Time phrases -> horizon in days. ("N" = the captured number, "7N" = weeks, "30N" = months)
TIME_CUES: list[tuple[re.Pattern[str], str | int]] = [
    (_rx(r"\b(?:next|coming|within|in|over)\s+(?:the\s+)?(?:next\s+)?" + _NUM + r"\s*(?:days?|d)\b"), "N"),
    (_rx(r"\b(?:next|coming|within|in|over)\s+(?:the\s+)?(?:next\s+)?" + _NUM + r"\s*weeks?\b"), "7N"),
    (_rx(r"\b(?:next|coming|within|in|over)\s+(?:the\s+)?(?:next\s+)?" + _NUM + r"\s*months?\b"), "30N"),
    (_rx(r"\b" + r"(\d{1,3})" + r"\s*(?:days?|d)\b"), "N"),
    (_rx(r"\bfortnight\b|\btwo weeks\b|\b2 weeks\b|இரண்டு வார"), 14),
    (
        _rx(
            r"\b(this|current|next|coming) week\b|\bwithin (a|one) week\b|\bweekly\b|இந்த வார|இவ்வார|அடுத்த வார|"
            r"ஒரு வார"
        ),
        7,
    ),
    (_rx(r"\b(this|current|next|coming) month\b|\bwithin (a|one) month\b|இந்த மாத|அடுத்த மாத|ஒரு மாத"), 30),
    (_rx(r"\b(this|next|coming) quarter\b|\bthree months\b"), 90),
    (_rx(r"\btomorrow\b|நாளை"), 2),
    (_rx(r"\b(today|tonight)\b|இன்று|இன்றைய"), 1),
    (_rx(_NUM + r"\s*நாட்கள|" + _NUM + r"\s*நாளில்|" + _NUM + r"\s*நாள்"), "N"),
]

# Budget: a currency cue before or after an amount (scale words handled by the numeric guard parser).
# Tamil currency words take case suffixes (ரூபாய் -> ரூபாயில் "in rupees"), so the stem ரூபா is matched.
BUDGET_RE = _rx(
    r"(?:₹|\brs\.?|\binr\b|\brupees?\b|\bbudget(?:\s*(?:of|is|=|:))?|ரூ\.?|ரூபா[஀-௿]*|பட்ஜெட்)\s*"
    r"([0-9][0-9,]*(?:\.[0-9]+)?(?:\s*(?:lakhs?|lacs?|crores?|thousand|k|லட்சம்|கோடி|ஆயிரம்))?)"
    r"|([0-9][0-9,]*(?:\.[0-9]+)?(?:\s*(?:lakhs?|lacs?|crores?|thousand|k|லட்சம்|கோடி|ஆயிரம்))?)\s*"
    r"(?:rupees|rs\b|inr\b|₹|ரூபா|budget|பட்ஜெட்)"
)
# An amount in lakh / crore is money on its own ("with 3 lakh", "two lakh", "2 லட்சம்"), also as a number word.
SCALE_MONEY_RE = _rx(
    r"(?:(?<![\w.,])([0-9][0-9,]*(?:\.[0-9]+)?)|(?<![a-z஀-௿])("
    + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
    + r"))\s*-?\s*(lakhs?|lacs?|crores?|லட்சம்|இலட்சம்|கோடி)"
)

ID_CUES: list[tuple[re.Pattern[str], str]] = [
    (_rx(r"\b(?:proposal|transfer)\s*(?:#|no\.?|number|id)?\s*(\d{1,7})\b|முன்மொழிவு\s*(\d{1,7})"), "proposal"),
    (_rx(r"\brisk\s*(?:#|no\.?|number|id)\s*(\d{1,7})\b"), "risk"),
    (_rx(r"\bexpiry\s*(?:#|no\.?|number|id)\s*(\d{1,7})\b"), "expiry"),
    (_rx(r"(?:^|\s)#(\d{1,7})\b"), "proposal"),
]

# Possessive / locative cues only: "show me", "tell me", "can I" are conversational, not "my facility"
# (a warehouse user asking "Show me the critical medicines" means the network, not the warehouse).
OWN_FACILITY_RE = _rx(r"\b(my|our|we|here)\b|எங்கள்|என்னுடைய|எனது|நாங்கள்|என் ")

# Facility labels need a context word ("Facility A"): a bare "a" is the English article.
FAC_LABEL_RES = [
    _rx(r"\b(?:facility|fac\.?|site|centre|center|hospital|clinic)\s*[-#:]?\s*([abc])\b"),
    _rx(r"(?:வசதி|மையம்|மருத்துவமனை)\s*[-]?\s*([abc])(?![a-z])"),
    _rx(r"(?<![a-z])([abc])\s*[-]?\s*(?:வசதி|மையம்)"),
]
MED_LABEL_RES = [
    _rx(r"\b(?:medicine|med|drug|item|product)\s*[-#:]?\s*([xyz])\b"),
    _rx(r"(?:மருந்து)\s*[-]?\s*([xyz])(?![a-z])"),
    _rx(r"(?<![a-z])([xyz])\s*[-]?\s*மருந்து"),
]
# Bare upper-case labels in the ORIGINAL text: X/Y/Z anywhere; A/B/C after a preposition-like word.
# A letter glued by a hyphen ("X-ray", "B-complex") or following a noun that takes a letter designator
# ("vitamin C", "hepatitis B", "class C", "plan B") is not a scenario label.
BARE_MED_LABEL_RE = re.compile(r"(?<![A-Za-z0-9-])([XYZ])(?![A-Za-z0-9-])")
BARE_FAC_LABEL_RE = re.compile(
    r"(?i:\b(?:at|for|to|from|in|of|can|does|is|by|and|with|near))\s+([ABC])(?![A-Za-z0-9-])"
    r"|(?<![A-Za-z0-9-])([BC])(?![A-Za-z0-9'-])"
)
LETTER_NOUNS = {
    "vitamin",
    "vitamins",
    "vit",
    "hepatitis",
    "hep",
    "class",
    "type",
    "grade",
    "category",
    "schedule",
    "plan",
    "group",
    "section",
    "phase",
    "part",
    "option",
    "ved",
    "abc",
    "blood",
    "size",
    "model",
    "version",
    "round",
    "ward",
    "block",
    "wing",
    "bed",
    "room",
    "zone",
    "row",
    "column",
    "annex",
    "annexure",
    "appendix",
    "figure",
    "table",
    "step",
    "level",
    "tier",
    "series",
}

# Role of a facility mention: preposition before it (English) or postposition after it (Tamil).
FROM_BEFORE = {"from", "donor", "by"}
TO_BEFORE = {"to", "for", "at", "into", "receiver", "towards", "in"}
FROM_AFTER_TA = ("இருந்து", "இலிருந்து", "லிருந்து")
TO_AFTER_TA = ("க்கு", "கு", "இல்", "ல்")

# Medicine dosage-form / strength cues used to split ambiguous names (paracetamol tablet vs syrup).
FORM_CUES: dict[str, tuple[str, ...]] = {
    "syrup": ("syrup", "liquid", "oral liquid", "suspension", "bottle", "சிரப்", "திரவ"),
    "tablet": ("tablet", "tablets", "tab", "tabs", "மாத்திரை"),
    "injection": ("injection", "inj", "vial", "ampoule", "ஊசி"),
    "capsule": ("capsule", "capsules", "cap", "caps"),
    "inhaler": ("inhaler", "puffer", "mdi"),
    "sachet": ("sachet", "sachets", "packet"),
}

# Hand-written synonyms by medicine code (English variants + Tamil transliterations).
# Names that apply to several products (e.g. "paracetamol") are added by the catalogue automatically.
MEDICINE_SYNONYMS: dict[str, list[str]] = {
    "PCM500": ["பாராசிட்டமால் மாத்திரை"],
    "PCM-SYR": ["paracetamol syrup", "paracetamol suspension", "pcm syrup", "பாராசிட்டமால் சிரப்"],
    "AMX500": ["amoxycillin", "amoxil", "அமோக்ஸிசிலின்", "அமாக்ஸிசிலின்"],
    "AZI500": ["azithro", "அசித்ரோமைசின்"],
    "CTR1G": ["ceftriaxone injection", "செஃப்ட்ரியாக்சோன்"],
    "CTM480": [
        "cotrimoxazole",
        "co trimoxazole",
        "sulphamethoxazole",
        "sulfamethoxazole",
        "trimethoprim",
        "கோ-டிரைமோக்சசோல்",
    ],
    "ORS": ["oral rehydration", "rehydration salts", "ors sachet", "ஓஆர்எஸ்", "ஓ.ஆர்.எஸ்"],
    "ZNC20": ["zinc", "zinc tablets", "துத்தநாகம்", "ஜிங்க்"],
    "MET500": ["metformin", "மெட்ஃபார்மின்", "மெட்பார்மின்"],
    "AML5": ["amlodipine", "அம்லோடிபைன்"],
    "ATV10": ["atorvastatin", "அடோர்வாஸ்டாடின்"],
    "INS40": ["insulin", "soluble insulin", "human insulin", "இன்சுலின்"],
    "OXY5": ["oxytocin", "ஆக்ஸிடோசின்"],
    "MGS50": ["magnesium", "mgso4", "magnesium sulfate", "மெக்னீசியம்"],
    "FES60": ["iron", "ferrous", "iron tablets", "ferrous sulphate", "இரும்பு"],
    "SAL100": ["salbutamol inhaler", "albuterol", "inhaler", "சல்பியூட்டமால்"],
    "CTZ10": ["cetirizine", "செட்ரிசின்"],
    "IBU400": ["ibuprofen", "இப்யூபுரூஃபன்"],
    "OND4": ["ondansetron", "ஒண்டான்செட்ரான்"],
    "ALB400": ["albendazole", "அல்பெண்டசோல்"],
}
# Tamil names shared by several products (resolved like "paracetamol").
SHARED_TAMIL_NAMES = {"paracetamol": ["பாராசிட்டமால்", "பாரசிட்டமால்"]}

# Facility type words that identify a facility when exactly one facility has that type.
TYPE_ALIASES: dict[str, list[str]] = {
    "WAREHOUSE": ["warehouse", "drug warehouse", "district warehouse", "store", "central store", "கிடங்கு"],
    "DISTRICT_HOSPITAL": [
        "district hospital",
        "district hq hospital",
        "hq hospital",
        "dh",
        "district hq",
        "மாவட்ட மருத்துவமனை",
        "தலைமை மருத்துவமனை",
    ],
}
TYPE_SUFFIXES = (
    "district hq hospital",
    "community health centre",
    "primary health centre",
    "district drug warehouse",
    "health centre",
    "hospital",
    "warehouse",
)
TYPE_SHORT = {"CHC": ["chc"], "PHC": ["phc"], "DISTRICT_HOSPITAL": ["hospital", "dh"], "WAREHOUSE": ["warehouse"]}

# Words never used for fuzzy entity matching (they can still be part of an exact alias).
STOPWORDS = set(
    """
a an the and or of to for from in on at by with is are was were be been am do does did can could should would
will shall may might must have has had i me my we our us you your he she they them it its this that these
those there here where which who whom whose what when why how much many any some all each every no not
yes please show list tell give get find need needs want wants know see check next coming within over days
day week weeks month months today tomorrow stock stocks risk risks critical high medium low medicine
medicines drug drugs facility facilities centre center hospital clinic proposal proposals transfer
transfers pending approved expiry expiring expire expired budget order orders purchase procurement
available availability nearest near nearby why explain summary briefing district units unit run out
running short shortage about status level levels only also just than then so if else but into onto
""".split()
) | {
    # Tamil function/common words (stock, medicine, risk, facility, centre, is, which, ...)
    "இருப்பு",
    "கையிருப்பு",
    "மருந்து",
    "மருந்துகள்",
    "மருந்துகளை",
    "அபாயம்",
    "அபாயத்தில்",
    "வசதி",
    "மையம்",
    "மையத்தில்",
    "உள்ளது",
    "உள்ளன",
    "எந்த",
    "என்ன",
    "எங்கே",
    "இல்",
    "க்கு",
    "இந்த",
    "அடுத்த",
    "நாட்களில்",
}
