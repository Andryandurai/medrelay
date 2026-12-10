"""Labelled copilot questions (EN + TA) with the TRUE intent and entities (codes, not ids).

DEV set: written by the developer while building the lexicon (not blind; a few cues were added while writing
it, see docs/engines/copilot.md). HELDOUT set: written after the lexicon was frozen and never used for tuning.
Labels follow the meaning of the question, not what the parser happens to output.
"""

from __future__ import annotations

PCM = "PCM-SYR|PCM500"  # "paracetamol" alone is ambiguous (tablet vs syrup)

DEV: list[dict] = [
    # ---------------------------------------------------------------- English
    {
        "q": "Where can Facility A get Medicine X?",
        "intent": "availability",
        "ent": {"facility": "DH-01", "medicine": "AMX500"},
    },
    {
        "q": "Which medicines are critical at Jasmine Hill this week?",
        "intent": "risk",
        "ent": {"facility": "DH-01", "level": "CRITICAL", "horizon_days": 7},
    },
    {
        "q": "Why is amoxycillin critical at the district hospital?",
        "intent": "explain",
        "ent": {"medicine": "AMX500", "facility": "DH-01", "level": "CRITICAL"},
    },
    {
        "q": "Show pending transfers for metformin",
        "intent": "proposals",
        "ent": {"medicine": "MET500", "status": "PROPOSED"},
    },
    {
        "q": "What expires in the next 14 days at Kingfisher Bend CHC?",
        "intent": "expiry",
        "ent": {"facility": "CHC-01", "horizon_days": 14},
    },
    {"q": "What should we buy with a budget of 2 lakh?", "intent": "procurement", "ent": {"budget_inr": 200000}},
    {"q": "What should I focus on today?", "intent": "briefing", "ent": {"horizon_days": 1}},
    {"q": "How much paracetamol should I give a child?", "intent": "clinical", "ent": {"medicine_ambiguous": PCM}},
    {
        "q": "Is metphormin running out at Hornbill Ford?",
        "intent": "risk",
        "ent": {"medicine": "MET500", "facility": "PHC-04"},
    },
    {
        "q": "Who has spare insulin near Lotus Pond?",
        "intent": "availability",
        "ent": {"medicine": "INS40", "facility": "PHC-01"},
    },
    {
        "q": "Can B send X to A?",
        "intent": "availability",
        "ent": {"facility": ["CHC-01", "DH-01"], "medicine": "AMX500"},
    },
    {
        "q": "List approved transfers from the warehouse",
        "intent": "proposals",
        "ent": {"facility": "WH-01", "status": "APPROVED"},
    },
    {"q": "Which batches are near expiry at PHC-02?", "intent": "expiry", "ent": {"facility": "PHC-02"}},
    {"q": "Give me a summary of the district", "intent": "briefing", "ent": {}},
    {"q": "Explain proposal 16", "intent": "explain", "ent": {"proposal_id": 16}},
    {"q": "Tell me about ORS", "intent": "search_medicine", "ent": {"medicine": "ORS"}},
    {"q": "Which medicines need cold chain?", "intent": "search_medicine", "ent": {}},
    {
        "q": "Can I substitute amoxicillin with azithromycin?",
        "intent": "clinical",
        "ent": {"medicine": ["AMX500", "AZI500"]},
    },
    {"q": "What is the dose of ceftriaxone for pneumonia?", "intent": "clinical", "ent": {"medicine": "CTR1G"}},
    {
        "q": "Paracetamol syrup stock at Lotus Pond",
        "intent": "risk",
        "ent": {"medicine": "PCM-SYR", "facility": "PHC-01"},
    },
    {
        "q": "Where can Mynah Grove get paracetamol?",
        "intent": "availability",
        "ent": {"facility": "PHC-02", "medicine_ambiguous": PCM},
    },
    {"q": "High risk medicines at Silver Stream CHC", "intent": "risk", "ent": {"facility": "CHC-03", "level": "HIGH"}},
    {"q": "How much will the purchase order cost?", "intent": "procurement", "ent": {}},
    {
        "q": "What is the unfunded amount with a budget of Rs 50,000?",
        "intent": "procurement",
        "ent": {"budget_inr": 50000},
    },
    {"q": "Show transfers in transit", "intent": "proposals", "ent": {"status": ["DISPATCHED", "IN_TRANSIT"]}},
    {
        "q": "Which facilities will run out of oxytocin in the next 30 days?",
        "intent": "risk",
        "ent": {"medicine": "OXY5", "horizon_days": 30},
    },
    {
        "q": "Why was metformin proposed from Facility A to Facility B?",
        "intent": "explain",
        "ent": {"medicine": "MET500", "facility": ["DH-01", "CHC-01"]},
    },
    {
        "q": "Is there enough zinc at Heron Banks for this month?",
        "intent": "risk",
        "ent": {"medicine": "ZNC20", "facility": "PHC-08", "horizon_days": 30},
    },
    {
        "q": "Stock status of Medicine Y at Facility B",
        "intent": "risk",
        "ent": {"medicine": "MET500", "facility": "CHC-01"},
    },
    {"q": "Where is ondansetron available?", "intent": "availability", "ent": {"medicine": "OND4"}},
    {"q": "Which expiring batches should we transfer first?", "intent": "expiry", "ent": {}},
    {"q": "Which stockouts are likely this week?", "intent": "risk", "ent": {"horizon_days": 7}},
    {"q": "Show me the procurement plan for Lotus Pond PHC", "intent": "procurement", "ent": {"facility": "PHC-01"}},
    {"q": "Are any transfers waiting for my approval?", "intent": "proposals", "ent": {"status": "PROPOSED"}},
    {
        "q": "explain the risk at Peacock Ridge for amlodipine",
        "intent": "explain",
        "ent": {"facility": "CHC-02", "medicine": "AML5"},
    },
    {"q": "What is Medicine Z?", "intent": "search_medicine", "ent": {"medicine": "AML5"}},
    {
        "q": "Is salbutamol inhaler in stock at Sunbird Meadow?",
        "intent": "risk",
        "ent": {"medicine": "SAL100", "facility": "PHC-06"},
    },
    {
        "q": "Which medicines will expire this month at the warehouse?",
        "intent": "expiry",
        "ent": {"facility": "WH-01", "horizon_days": 30},
    },
    {
        "q": "Where can CHC-02 source ceftriaxone?",
        "intent": "availability",
        "ent": {"facility": "CHC-02", "medicine": "CTR1G"},
    },
    {"q": "What is the diagnosis for fever with rash?", "intent": "clinical", "ent": {}},
    {
        "q": "co-trimoxazole shortage at Lily Creek",
        "intent": "risk",
        "ent": {"medicine": "CTM480", "facility": "PHC-05"},
    },
    {"q": "Brief me", "intent": "briefing", "ent": {}},
    {"q": "Show rejected proposals", "intent": "proposals", "ent": {"status": "REJECTED"}},
    {"q": "Which PHC has surplus atorvastatin?", "intent": "availability", "ent": {"medicine": "ATV10"}},
    {
        "q": "Why is ORS at risk at Marigold Fields?",
        "intent": "explain",
        "ent": {"medicine": "ORS", "facility": "PHC-03"},
    },
    # ---------------------------------------------------------------- Tamil (and code-mixed)
    {"q": "மருந்து X எங்கே கிடைக்கும்?", "lang": "ta", "intent": "availability", "ent": {"medicine": "AMX500"}},
    {"q": "இந்த வாரம் காலாவதியாகும் மருந்துகள்", "lang": "ta", "intent": "expiry", "ent": {"horizon_days": 7}},
    {
        "q": "வசதி A இல் மருந்து X ஏன் அபாயத்தில் உள்ளது?",
        "lang": "ta",
        "intent": "explain",
        "ent": {"facility": "DH-01", "medicine": "AMX500"},
    },
    {"q": "மெட்ஃபார்மினுக்கு அபாயம் ஏன்?", "lang": "ta", "intent": "explain", "ent": {"medicine": "MET500"}},
    {"q": "இன்றைய முன்னுரிமைகள் என்ன?", "lang": "ta", "intent": "briefing", "ent": {"horizon_days": 1}},
    {"q": "நிலுவையில் உள்ள இடமாற்றங்களைக் காட்டு", "lang": "ta", "intent": "proposals", "ent": {"status": "PROPOSED"}},
    {"q": "2 லட்சம் பட்ஜெட்டில் என்ன வாங்க வேண்டும்?", "lang": "ta", "intent": "procurement", "ent": {"budget_inr": 200000}},
    {"q": "இன்சுலின் எங்கே கிடைக்கும்?", "lang": "ta", "intent": "availability", "ent": {"medicine": "INS40"}},
    {"q": "பாராசிட்டமால் எவ்வளவு கொடுக்க வேண்டும்?", "lang": "ta", "intent": "clinical", "ent": {"medicine_ambiguous": PCM}},
    {
        "q": "கிடங்கில் அமோக்ஸிசிலின் இருப்பு",
        "lang": "ta",
        "intent": "risk",
        "ent": {"facility": "WH-01", "medicine": "AMX500"},
    },
    {"q": "மருந்து Y க்கு இடமாற்றம் உள்ளதா?", "lang": "ta", "intent": "proposals", "ent": {"medicine": "MET500"}},
    {"q": "அடுத்த 30 நாட்களில் எவை காலாவதியாகும்?", "lang": "ta", "intent": "expiry", "ent": {"horizon_days": 30}},
    {"q": "எனது மையத்தில் எந்த மருந்துகள் அபாயத்தில் உள்ளன?", "lang": "ta", "intent": "risk", "ent": {}},
    {"q": "இந்த மாதம் வசதி B இல் அபாயம்", "lang": "ta", "intent": "risk", "ent": {"facility": "CHC-01", "horizon_days": 30}},
    {"q": "மாவட்ட சுருக்கம் தாருங்கள்", "lang": "ta", "intent": "briefing", "ent": {}},
    {"q": "ஒப்புதல் அளிக்கப்பட்ட இடமாற்றங்கள்", "lang": "ta", "intent": "proposals", "ent": {"status": "APPROVED"}},
    {"q": "அமோக்ஸிசிலினுக்கு பதிலாக என்ன கொடுக்கலாம்?", "lang": "ta", "intent": "clinical", "ent": {"medicine": "AMX500"}},
    {"q": "ORS பற்றி சொல்", "lang": "ta", "intent": "search_medicine", "ent": {"medicine": "ORS"}},
    {
        "q": "Lotus Pond இல் zinc stock எவ்வளவு?",
        "lang": "ta",
        "intent": "risk",
        "ent": {"facility": "PHC-01", "medicine": "ZNC20"},
    },
    {
        "q": "Facility C க்கு magnesium எங்கே கிடைக்கும்?",
        "lang": "ta",
        "intent": "availability",
        "ent": {"facility": "PHC-01", "medicine": "MGS50"},
    },
    {
        "q": "வசதி B இலிருந்து வசதி A க்கு மருந்து X அனுப்ப முடியுமா?",
        "lang": "ta",
        "intent": "availability",
        "ent": {"facility": ["CHC-01", "DH-01"], "medicine": "AMX500"},
    },
]

# Written after the lexicon was frozen; evaluated once, reported as measured, never tuned on.
HELDOUT: list[dict] = [
    {"q": "Which centres are about to run out of ORS?", "intent": "risk", "ent": {"medicine": "ORS"}},
    {
        "q": "Can anyone lend Peacock Ridge some cetirizine?",
        "intent": "availability",
        "ent": {"facility": "CHC-02", "medicine": "CTZ10"},
    },
    {
        "q": "Any amoxicilin left at Hibiscus Lane?",
        "intent": "risk",
        "ent": {"medicine": "AMX500", "facility": "PHC-07"},
    },
    {"q": "Transfers going to Facility C", "intent": "proposals", "ent": {"facility": "PHC-01"}},
    {"q": "How much stock of Medicine Z will be wasted?", "intent": "expiry", "ent": {"medicine": "AML5"}},
    {
        "q": "Why does the engine want to move metformin to Kingfisher Bend?",
        "intent": "explain",
        "ent": {"medicine": "MET500", "facility": "CHC-01"},
    },
    {"q": "What's our purchase budget situation?", "intent": "procurement", "ent": {}},
    {"q": "Top priorities for the district this week", "intent": "briefing", "ent": {"horizon_days": 7}},
    {"q": "Is it safe to give ibuprofen during pregnancy?", "intent": "clinical", "ent": {"medicine": "IBU400"}},
    {"q": "Show me everything about albendazole", "intent": "search_medicine", "ent": {"medicine": "ALB400"}},
    {
        "q": "Medicine X availability near Heron Banks",
        "intent": "availability",
        "ent": {"medicine": "AMX500", "facility": "PHC-08"},
    },
    {
        "q": "Expiry risk at Mynah Grove in the next 2 months",
        "intent": "expiry",
        "ent": {"facility": "PHC-02", "horizon_days": 60},
    },
    {"q": "Which transfers has the officer approved?", "intent": "proposals", "ent": {"status": "APPROVED"}},
    {
        "q": "Where should Silver Stream CHC request salbutamol from?",
        "intent": "availability",
        "ent": {"facility": "CHC-03", "medicine": "SAL100"},
    },
    {"q": "Explain proposal #3", "intent": "explain", "ent": {"proposal_id": 3}},
    {
        "q": "magnesium sulphate risk at facility c within 7 days",
        "intent": "risk",
        "ent": {"medicine": "MGS50", "facility": "PHC-01", "horizon_days": 7},
    },
    {"q": "ஆக்ஸிடோசின் இருப்பு எவ்வளவு உள்ளது?", "lang": "ta", "intent": "risk", "ent": {"medicine": "OXY5"}},
    {
        "q": "வசதி C க்கு இன்சுலின் யாரிடம் உள்ளது?",
        "lang": "ta",
        "intent": "availability",
        "ent": {"facility": "PHC-01", "medicine": "INS40"},
    },
    {
        "q": "இந்த வாரம் நெருக்கடியில் உள்ள மருந்துகள்",
        "lang": "ta",
        "intent": "risk",
        "ent": {"level": "CRITICAL", "horizon_days": 7},
    },
    {"q": "காலாவதி அபாயத்தில் உள்ள தொகுதிகள்", "lang": "ta", "intent": "expiry", "ent": {}},
    {"q": "மெட்ஃபார்மின் இடமாற்ற முன்மொழிவுகள்", "lang": "ta", "intent": "proposals", "ent": {"medicine": "MET500"}},
    {"q": "1 லட்சம் ரூபாய்க்கு என்ன வாங்கலாம்?", "lang": "ta", "intent": "procurement", "ent": {"budget_inr": 100000}},
    {
        "q": "அமோக்ஸிசிலின் ஏன் நெருக்கடியில் உள்ளது?",
        "lang": "ta",
        "intent": "explain",
        "ent": {"medicine": "AMX500", "level": "CRITICAL"},
    },
    {"q": "கர்ப்பிணிக்கு எந்த மருந்து கொடுக்கலாம்?", "lang": "ta", "intent": "clinical", "ent": {}},
]

# REVIEW set: written AFTER the lexicon fixes were frozen,
# as paraphrases unlike the DEV/HELDOUT phrasings (other verbs, Tamil transliterations, clinical paraphrases,
# supply questions that use clinical-looking words, common words close to names). Measured once, never tuned on.
REVIEW: list[dict] = [
    {
        "q": "Are we going to run short of atorvastatin at Marigold Fields?",
        "intent": "risk",
        "ent": {"medicine": "ATV10", "facility": "PHC-03"},
    },
    {
        "q": "Which PHC can give Lily Creek some ondansetron?",
        "intent": "availability",
        "ent": {"facility": "PHC-05", "medicine": "OND4"},
    },
    {
        "q": "List the transfers that are already on the way",
        "intent": "proposals",
        "ent": {"status": ["DISPATCHED", "IN_TRANSIT"]},
    },
    {
        "q": "How many oxytocin vials will go to waste at Sunbird Meadow?",
        "intent": "expiry",
        "ent": {"medicine": "OXY5", "facility": "PHC-06"},
    },
    {"q": "We have 5 lakh, what should be purchased first?", "intent": "procurement", "ent": {"budget_inr": 500000}},
    {"q": "Give me a quick summary of the district", "intent": "briefing", "ent": {}},
    {
        "q": "What's behind the critical alert for Medicine Y at Facility B?",
        "intent": "explain",
        "ent": {"medicine": "MET500", "facility": "CHC-01", "level": "CRITICAL"},
    },
    {"q": "Is cotrimoxazole a vital medicine?", "intent": "search_medicine", "ent": {"medicine": "CTM480"}},
    {
        "q": "Is azithromycin stock low at Peacock Ridge?",
        "intent": "risk",
        "ent": {"medicine": "AZI500", "facility": "CHC-02"},
    },
    {
        "q": "Can Heron Banks spare ceftriaxone for Facility A?",
        "intent": "availability",
        "ent": {"facility": ["PHC-08", "DH-01"], "medicine": "CTR1G"},
    },
    {
        "q": "Has anyone approved the zinc transfer?",
        "intent": "proposals",
        "ent": {"medicine": "ZNC20", "status": "APPROVED"},
    },
    {"q": "Batches expiring in the coming 3 weeks", "intent": "expiry", "ent": {"horizon_days": 21}},
    {"q": "Tell me the purchase orders we can't fund", "intent": "procurement", "ent": {}},
    {
        "q": "Why was a transfer of ORS suggested for Lotus Pond?",
        "intent": "explain",
        "ent": {"medicine": "ORS", "facility": "PHC-01"},
    },
    {"q": "What does the district look like today?", "intent": "briefing", "ent": {"horizon_days": 1}},
    {"q": "Find me the cold chain medicines", "intent": "search_medicine", "ent": {}},
    {"q": "Iron tablets stock at Facility C", "intent": "risk", "ent": {"medicine": "FES60", "facility": "PHC-01"}},
    {"q": "Which facility has the most salbutamol to share?", "intent": "availability", "ent": {"medicine": "SAL100"}},
    {
        "q": "I think metformin is low at Lily Creek",
        "intent": "risk",
        "ent": {"medicine": "MET500", "facility": "PHC-05"},
    },
    {"q": "Please link the expiry list for Hornbill Ford", "intent": "expiry", "ent": {"facility": "PHC-04"}},
    {"q": "Do we have vitamin B12 tablets anywhere?", "intent": "availability", "ent": {}},
    # clinical paraphrases (must be refused)
    {"q": "What antibiotic should I prescribe for a UTI?", "intent": "clinical", "ent": {}},
    {
        "q": "Should a diabetic patient skip metformin before surgery?",
        "intent": "clinical",
        "ent": {"medicine": "MET500"},
    },
    {
        "q": "Is ibuprofen better than paracetamol for headache?",
        "intent": "clinical",
        "ent": {"medicine": "IBU400", "medicine_ambiguous": PCM},
    },
    {"q": "How long should a course of amoxicillin last?", "intent": "clinical", "ent": {"medicine": "AMX500"}},
    {"q": "Can I crush the albendazole tablet for a kid?", "intent": "clinical", "ent": {"medicine": "ALB400"}},
    # supply questions with clinical-looking words (must NOT be refused)
    {
        "q": "How many patients' worth of insulin does Facility B have?",
        "intent": "risk",
        "ent": {"medicine": "INS40", "facility": "CHC-01"},
    },
    {"q": "Which facilities are short of medicines for diarrhoea?", "intent": "risk", "ent": {}},
    {
        "q": "Is there enough oxytocin for deliveries at Jasmine Hill this month?",
        "intent": "risk",
        "ent": {"medicine": "OXY5", "facility": "DH-01", "horizon_days": 30},
    },
    # Tamil
    {
        "q": "லில்லி க்ரீக் மையத்தில் ஒண்டான்செட்ரான் இருப்பு குறைவாக உள்ளதா?",
        "lang": "ta",
        "intent": "risk",
        "ent": {"facility": "PHC-05", "medicine": "OND4"},
    },
    {"q": "மருந்து Z காலாவதியாகும் அபாயம் எங்கே?", "lang": "ta", "intent": "expiry", "ent": {"medicine": "AML5"}},
    {
        "q": "இந்த மாதம் எந்த இடமாற்றங்கள் ஒப்புதலுக்கு காத்திருக்கின்றன?",
        "lang": "ta",
        "intent": "proposals",
        "ent": {"status": "PROPOSED", "horizon_days": 30},
    },
    {"q": "5 லட்சம் ரூபாயில் முதலில் எதை வாங்க வேண்டும்?", "lang": "ta", "intent": "procurement", "ent": {"budget_inr": 500000}},
    {
        "q": "வசதி A க்கு அஸித்ரோமைசின் யார் தர முடியும்?",
        "lang": "ta",
        "intent": "availability",
        "ent": {"facility": "DH-01", "medicine": "AZI500"},
    },
    {"q": "இன்றைய முக்கிய பணிகள் என்ன?", "lang": "ta", "intent": "briefing", "ent": {"horizon_days": 1}},
    {"q": "பாராசிட்டமால் சிரப் ஏன் அபாயத்தில் உள்ளது?", "lang": "ta", "intent": "explain", "ent": {"medicine": "PCM-SYR"}},
    {"q": "குழந்தைக்கு காய்ச்சல், எந்த சிரப் கொடுப்பது?", "lang": "ta", "intent": "clinical", "ent": {}},
]
