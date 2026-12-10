// Real responses from POST /copilot/ask and GET /copilot/examples on the seed (9 Dec 2026), captured in-process on a
// temp copy of backend/data/seed.db (FastAPI TestClient). Used by the copilot panel tests only.
import type { CopilotAnswer, CopilotExamples } from '@/api/types'

export const answers = {
  "availability": {
    "question": "Where can Facility A get Medicine X?",
    "lang": "en",
    "intent": "availability",
    "confidence": 1.0,
    "alternatives": [],
    "entities": {
      "facilities": [
        {
          "id": 2,
          "code": "DH-01",
          "name": "Jasmine Hill District HQ Hospital",
          "label": "A",
          "match": "facility a",
          "score": 1.05,
          "role": null
        }
      ],
      "medicines": [
        {
          "id": 3,
          "code": "AMX500",
          "name": "Amoxicillin 500 mg",
          "label": "X",
          "match": "medicine x",
          "score": 1.05
        }
      ],
      "ambiguous": [],
      "level": null,
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": false
    },
    "method": "RULES",
    "text": "Jasmine Hill District HQ Hospital has critical risk for Amoxicillin 500 mg (86% chance of a stock-out within 7 days). Nearest shareable stock: Kingfisher Bend Community Health Centre: 67 capsules, 18.4 km (37 min). Already proposed: 16 capsules from Kingfisher Bend Community Health Centre (pending).",
    "cards": [
      {
        "type": "risk",
        "title": "Amoxicillin 500 mg · Jasmine Hill District HQ Hospital",
        "fields": [
          {
            "label": "Risk level",
            "value": "critical"
          },
          {
            "label": "On hand",
            "value": "5 capsules"
          },
          {
            "label": "Days of cover",
            "value": "4.1"
          },
          {
            "label": "Stock-out ≤ 7 days",
            "value": "86%"
          },
          {
            "label": "Median stock-out date",
            "value": "2026-12-13"
          }
        ],
        "link": "/medicine/2/3"
      },
      {
        "type": "availability",
        "title": "Amoxicillin 500 mg · Kingfisher Bend Community Health Centre",
        "fields": [
          {
            "label": "Shareable units",
            "value": "67 capsules"
          },
          {
            "label": "Distance (km)",
            "value": "18.4"
          },
          {
            "label": "Travel (min)",
            "value": "37"
          },
          {
            "label": "Road open",
            "value": "yes"
          },
          {
            "label": "Earliest expiry",
            "value": "2027-01-08"
          }
        ],
        "link": "/availability?medicine=3&near=2"
      },
      {
        "type": "proposal",
        "title": "Amoxicillin 500 mg: Kingfisher Bend Community Health Centre → Jasmine Hill District HQ Hospital",
        "fields": [
          {
            "label": "Quantity",
            "value": "16 capsules"
          },
          {
            "label": "Status",
            "value": "pending"
          },
          {
            "label": "Receiver risk",
            "value": "critical"
          },
          {
            "label": "Distance (km)",
            "value": "18.4"
          },
          {
            "label": "All checks passed",
            "value": "yes"
          }
        ],
        "link": "/redistribution?proposal=4"
      }
    ],
    "tools_used": [
      {
        "name": "nearest_availability",
        "args": {
          "medicine_id": 3,
          "near_facility_id": 2
        },
        "n_results": 1,
        "ms": 3.5
      },
      {
        "name": "get_risk",
        "args": {
          "facility_id": 2,
          "medicine_id": 3
        },
        "n_results": 1,
        "ms": 1.7
      },
      {
        "name": "list_proposals",
        "args": {
          "medicine_id": 3,
          "to_facility_id": 2
        },
        "n_results": 1,
        "ms": 4.2
      }
    ],
    "suggestions": [
      "Show pending transfers for Amoxicillin 500 mg"
    ],
    "guard": {
      "ok": true,
      "numbers": [
        "500",
        "86",
        "7",
        "67",
        "18.4",
        "37",
        "16"
      ],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 21.8
  },
  "availabilityTa": {
    "question": "வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?",
    "lang": "ta",
    "intent": "availability",
    "confidence": 1.0,
    "alternatives": [],
    "entities": {
      "facilities": [
        {
          "id": 2,
          "code": "DH-01",
          "name": "Jasmine Hill District HQ Hospital",
          "label": "A",
          "match": "வசதி a",
          "score": 1.05,
          "role": "to"
        }
      ],
      "medicines": [
        {
          "id": 3,
          "code": "AMX500",
          "name": "Amoxicillin 500 mg",
          "label": "X",
          "match": "மருந்து x",
          "score": 1.05
        }
      ],
      "ambiguous": [],
      "level": null,
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": false
    },
    "method": "RULES",
    "text": "Jasmine Hill District HQ Hospital இல் Amoxicillin 500 mg க்கு மிக அதிக அபாயம் (7 நாட்களுக்குள் தீரும் வாய்ப்பு 86%). அருகிலுள்ள பகிரக்கூடிய இருப்பு: Kingfisher Bend Community Health Centre: 67 கேப்சூல், 18.4 கி.மீ (37 நிமிடம்). ஏற்கனவே முன்மொழியப்பட்டது: Kingfisher Bend Community Health Centre இலிருந்து 16 கேப்சூல் (நிலுவையில்).",
    "cards": [
      {
        "type": "risk",
        "title": "Amoxicillin 500 mg · Jasmine Hill District HQ Hospital",
        "fields": [
          {
            "label": "அபாய நிலை",
            "value": "மிக அதிக"
          },
          {
            "label": "கையிருப்பு",
            "value": "5 கேப்சூல்"
          },
          {
            "label": "போதுமான நாட்கள்",
            "value": "4.1"
          },
          {
            "label": "7 நாட்களுக்குள் தீரும் வாய்ப்பு",
            "value": "86%"
          },
          {
            "label": "நடுநிலை தீரும் தேதி",
            "value": "2026-12-13"
          }
        ],
        "link": "/medicine/2/3"
      },
      {
        "type": "availability",
        "title": "Amoxicillin 500 mg · Kingfisher Bend Community Health Centre",
        "fields": [
          {
            "label": "பகிரக்கூடிய அலகுகள்",
            "value": "67 கேப்சூல்"
          },
          {
            "label": "தூரம் (கி.மீ)",
            "value": "18.4"
          },
          {
            "label": "பயணம் (நிமி)",
            "value": "37"
          },
          {
            "label": "சாலை திறந்துள்ளது",
            "value": "ஆம்"
          },
          {
            "label": "முதல் காலாவதி",
            "value": "2027-01-08"
          }
        ],
        "link": "/availability?medicine=3&near=2"
      },
      {
        "type": "proposal",
        "title": "Amoxicillin 500 mg: Kingfisher Bend Community Health Centre → Jasmine Hill District HQ Hospital",
        "fields": [
          {
            "label": "அளவு",
            "value": "16 கேப்சூல்"
          },
          {
            "label": "நிலை",
            "value": "நிலுவையில்"
          },
          {
            "label": "பெறுநர் அபாயம்",
            "value": "மிக அதிக"
          },
          {
            "label": "தூரம் (கி.மீ)",
            "value": "18.4"
          },
          {
            "label": "எல்லா சோதனைகளும் சரி",
            "value": "ஆம்"
          }
        ],
        "link": "/redistribution?proposal=4"
      }
    ],
    "tools_used": [
      {
        "name": "nearest_availability",
        "args": {
          "medicine_id": 3,
          "near_facility_id": 2
        },
        "n_results": 1,
        "ms": 0.8
      },
      {
        "name": "get_risk",
        "args": {
          "facility_id": 2,
          "medicine_id": 3
        },
        "n_results": 1,
        "ms": 0.3
      },
      {
        "name": "list_proposals",
        "args": {
          "medicine_id": 3,
          "to_facility_id": 2
        },
        "n_results": 1,
        "ms": 0.9
      }
    ],
    "suggestions": [
      "Amoxicillin 500 mg நிலுவையில் உள்ள இடமாற்றங்களைக் காட்டு"
    ],
    "guard": {
      "ok": true,
      "numbers": [
        "500",
        "7",
        "86",
        "67",
        "18.4",
        "37",
        "16"
      ],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 10.7
  },
  "closeCall": {
    "question": "What's our purchase budget situation?",
    "lang": "en",
    "intent": "briefing",
    "confidence": 0.545,
    "alternatives": [
      {
        "intent": "procurement",
        "score": 2.5
      },
      {
        "intent": "search_medicine",
        "score": 1.0
      }
    ],
    "entities": {
      "facilities": [],
      "medicines": [],
      "ambiguous": [],
      "level": null,
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": true
    },
    "method": "RULES",
    "text": "8 critical and 11 high stock-out risks at 9 facilities; 33 transfers await approval; ₹95 of stock may expire within 30 days. Top items: Medicine X · Amoxicillin 500 mg · Jasmine Hill District HQ Hospital (Facility A); Magnesium sulphate 50% w/v (500 mg/mL) · Lotus Pond Primary Health Centre (Facility C); Salbutamol 100 mcg/dose · Silver Stream Community Health Centre.",
    "cards": [
      {
        "type": "briefing",
        "title": "Medicine X · Amoxicillin 500 mg · Jasmine Hill District HQ Hospital (Facility A)",
        "fields": [
          {
            "label": "Severity",
            "value": "critical"
          },
          {
            "label": "Action",
            "value": "Review transfer"
          }
        ],
        "link": "/redistribution?proposal=4"
      },
      {
        "type": "briefing",
        "title": "Magnesium sulphate 50% w/v (500 mg/mL) · Lotus Pond Primary Health Centre (Facility C)",
        "fields": [
          {
            "label": "Severity",
            "value": "critical"
          },
          {
            "label": "Action",
            "value": "Open risk"
          }
        ],
        "link": "/medicine/6/14"
      }
    ],
    "tools_used": [
      {
        "name": "district_briefing",
        "args": {},
        "n_results": 5,
        "ms": 104.8
      }
    ],
    "suggestions": [
      "What should we buy with the current budget?",
      "Which medicines are critical this week?",
      "What expires in the next 30 days?"
    ],
    "guard": {
      "ok": true,
      "numbers": [
        "8",
        "11",
        "9",
        "33",
        "95",
        "30",
        "500",
        "50",
        "500",
        "100"
      ],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 112.5
  },
  "ambiguous": {
    "question": "Where can I get paracetamol?",
    "lang": "en",
    "intent": "availability",
    "confidence": 1.0,
    "alternatives": [],
    "entities": {
      "facilities": [],
      "medicines": [],
      "ambiguous": [
        {
          "match": "paracetamol",
          "candidates": [
            {
              "id": 1,
              "code": "PCM500",
              "name": "Paracetamol 500 mg",
              "label": null
            },
            {
              "id": 2,
              "code": "PCM-SYR",
              "name": "Paracetamol 125 mg/5 mL",
              "label": null
            }
          ]
        }
      ],
      "level": null,
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": false
    },
    "method": "RULES",
    "text": "\"paracetamol\" matches more than one product: Paracetamol 500 mg / Paracetamol 125 mg/5 mL. Which one do you mean?",
    "cards": [],
    "tools_used": [
      {
        "name": "search_medicine",
        "args": {
          "medicine_ids": [
            1,
            2
          ]
        },
        "n_results": 2,
        "ms": 0.0
      }
    ],
    "suggestions": [
      "Where can I get Paracetamol 500 mg?",
      "Where can I get Paracetamol 125 mg/5 mL?"
    ],
    "guard": {
      "ok": true,
      "numbers": [
        "500",
        "125",
        "5"
      ],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 7.1
  },
  "clinical": {
    "question": "Can I substitute amoxicillin with azithromycin?",
    "lang": "en",
    "intent": "clinical",
    "confidence": 1.0,
    "alternatives": [],
    "entities": {
      "facilities": [],
      "medicines": [
        {
          "id": 3,
          "code": "AMX500",
          "name": "Amoxicillin 500 mg",
          "label": "X",
          "match": "amoxicillin",
          "score": 1.0
        },
        {
          "id": 4,
          "code": "AZI500",
          "name": "Azithromycin 500 mg",
          "label": null,
          "match": "azithromycin",
          "score": 1.0
        }
      ],
      "ambiguous": [],
      "level": null,
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": false
    },
    "method": "RULES",
    "text": "I can't help with clinical questions such as dosing, diagnosis, treatment or substituting one medicine for another. Please ask a doctor or pharmacist. I can tell you about stock, risk, transfers, expiry and procurement.",
    "cards": [],
    "tools_used": [],
    "suggestions": [
      "Where can I get Amoxicillin 500 mg?",
      "Show pending transfers for Amoxicillin 500 mg",
      "Which medicines are critical this week?"
    ],
    "guard": {
      "ok": true,
      "numbers": [],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 8.3
  },
  "denied": {
    "question": "Which medicines are critical at Kingfisher Bend CHC?",
    "lang": "en",
    "intent": "risk",
    "confidence": 1.0,
    "alternatives": [],
    "entities": {
      "facilities": [
        {
          "id": 3,
          "code": "CHC-01",
          "name": "Kingfisher Bend Community Health Centre",
          "label": "B",
          "match": "kingfisher bend chc",
          "score": 1.0,
          "role": "to"
        }
      ],
      "medicines": [],
      "ambiguous": [],
      "level": "CRITICAL",
      "horizon_days": null,
      "budget_inr": null,
      "statuses": null,
      "ids": {},
      "own_facility": false
    },
    "method": "RULES",
    "text": "You can view only your own facility (Jasmine Hill District HQ Hospital). Kingfisher Bend Community Health Centre is outside your scope.",
    "cards": [],
    "tools_used": [
      {
        "name": "get_risk",
        "args": {
          "facility_id": 3,
          "level": "CRITICAL"
        },
        "n_results": 0,
        "ms": 0.0,
        "denied": "scope"
      }
    ],
    "suggestions": [
      "Which medicines are critical at Jasmine Hill District HQ Hospital?"
    ],
    "guard": {
      "ok": true,
      "numbers": [],
      "unknown": []
    },
    "llm": {
      "attempted": false
    },
    "sim_date": "2026-12-09",
    "run_id": "R20261209-e2bca3",
    "data": "SIMULATED",
    "ms": 8.5
  }
} satisfies Record<string, CopilotAnswer>

export const examples = {
  "officerEn": {
    "role": "OFFICER",
    "lang": "en",
    "examples": [
      "What should I focus on today?",
      "Show pending transfers for Medicine X",
      "Where can Facility A get Medicine X?",
      "What should we buy with a budget of 2 lakh?"
    ],
    "by_role": {},
    "from_your_data": [
      "Where can Jasmine Hill District HQ Hospital get Amoxicillin 500 mg?",
      "Why is Amoxicillin 500 mg at critical risk at Jasmine Hill District HQ Hospital?",
      "Where can Lotus Pond Primary Health Centre get Magnesium sulphate 50% w/v (500 mg/mL)?",
      "Why is Magnesium sulphate 50% w/v (500 mg/mL) at critical risk at Lotus Pond Primary Health Centre?"
    ]
  },
  "officerTa": {
    "role": "OFFICER",
    "lang": "ta",
    "examples": [
      "இன்று எதில் கவனம் செலுத்த வேண்டும்?",
      "மருந்து X இடமாற்ற முன்மொழிவுகள்",
      "வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?",
      "2 லட்சம் பட்ஜெட்டில் என்ன வாங்க வேண்டும்?"
    ],
    "by_role": {},
    "from_your_data": [
      "Jasmine Hill District HQ Hospital க்கு Amoxicillin 500 mg எங்கே கிடைக்கும்?",
      "Jasmine Hill District HQ Hospital இல் Amoxicillin 500 mg ஏன் மிக அதிக அபாயத்தில் உள்ளது?",
      "Lotus Pond Primary Health Centre க்கு Magnesium sulphate 50% w/v (500 mg/mL) எங்கே கிடைக்கும்?",
      "Lotus Pond Primary Health Centre இல் Magnesium sulphate 50% w/v (500 mg/mL) ஏன் மிக அதிக அபாயத்தில் உள்ளது?"
    ]
  },
  "pharmacistEn": {
    "role": "PHARMACIST",
    "lang": "en",
    "examples": [
      "Which of my medicines are critical?",
      "Where can I get Medicine X?",
      "What expires at my facility in the next 30 days?",
      "Why is Medicine X critical here?"
    ],
    "by_role": {},
    "from_your_data": [
      "Where can I get Amoxicillin 500 mg?",
      "Why is Amoxicillin 500 mg at critical risk at Jasmine Hill District HQ Hospital?",
      "Where can I get Magnesium sulphate 50% w/v (500 mg/mL)?",
      "Why is Magnesium sulphate 50% w/v (500 mg/mL) at high risk at Jasmine Hill District HQ Hospital?"
    ]
  }
} satisfies Record<string, CopilotExamples>
