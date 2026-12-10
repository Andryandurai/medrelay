"""Medicine catalogue (20 items from India's NLEM 2022), suppliers and lead times. SIMULATED costs/rates.

NLEM sections/levels: checked against the text of the CDSCO NLEM 2022 report PDF where its text
was extractable (annexures 2-4); see `NLEM_VERIFIED`. Unit costs, pack sizes, demand rates and
lead times are simulated assumptions, not real prices.
VED by rule: emergency, anti-infective, maternal and insulin = V; other chronic and
supportive = E; symptomatic = D. Editable later via PATCH /medicines/{id}.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sqlalchemy.orm import Session

from app.db.models import LeadTime, Medicine, Supplier

VED_RULE: dict[str, str] = {
    "emergency": "V",
    "anti-infective": "V",
    "maternal": "V",
    "insulin": "V",
    "chronic": "E",
    "supportive": "E",
    "symptomatic": "D",
}


@dataclass(frozen=True)
class MedicineSpec:
    """One simulated catalogue medicine: codes, NLEM section and level, VED category, therapeutic group."""

    code: str
    generic_name: str
    strength: str
    dosage_form: str
    unit: str
    nlem_section: str
    level: str
    category: str  # VED rule category (see VED_RULE)
    group: str  # therapeutic group: fever / diarrhoea / chronic / maternal / general
    cold_chain: bool
    unit_cost: float  # SIMULATED INR per unit
    pack_size: int
    supplier: str  # key into SUPPLIER_SPECS
    rates: tuple[float, float, float]  # simulated base demand, units/day at DH, CHC, PHC
    label: str | None = None  # Scenario 0 "X"/"Y"/"Z"

    @property
    def ved_class(self) -> str:
        return VED_RULE[self.category]


# Scenario 0 daily rates for Facility A, B, C.
S0_RATES: dict[str, dict[str, float]] = {
    "X": {"A": 1.25, "B": 2.0, "C": 1.0},
    "Y": {"A": 2.0, "B": 2.5, "C": 1.0},
    "Z": {"A": 1.0, "B": 1.5, "C": 1.0},
}
# Scenario 0 on-hand stock and special expiries (days from sim today).
S0_STOCK: dict[str, dict[str, int]] = {
    "X": {"A": 5, "B": 100, "C": 20},
    "Y": {"A": 80, "B": 10, "C": 15},
    "Z": {"A": 20, "B": 15, "C": 120},
}
S0_EXPIRY_DAYS: dict[tuple[str, str], int] = {("X", "B"): 30, ("Z", "C"): 45}

_AI = "6 Anti-infective medicines"
MEDICINE_SPECS: tuple[MedicineSpec, ...] = (
    MedicineSpec(
        "PCM500",
        "Paracetamol",
        "500 mg",
        "Tablet",
        "tablet",
        "2.1 Non-opioid analgesics, antipyretics and NSAIDs",
        "P,S,T",
        "symptomatic",
        "fever",
        False,
        0.35,
        10,
        "TGM",
        (14.0, 6.0, 3.0),
    ),
    MedicineSpec(
        "PCM-SYR",
        "Paracetamol",
        "125 mg/5 mL",
        "Oral liquid (syrup, 60 mL)",
        "bottle",
        "2.1 Non-opioid analgesics, antipyretics and NSAIDs",
        "P,S,T",
        "symptomatic",
        "fever",
        False,
        12.0,
        1,
        "TGM",
        (3.0, 1.5, 0.6),
    ),
    MedicineSpec(
        "AMX500",
        "Amoxicillin",
        "500 mg",
        "Capsule",
        "capsule",
        f"6.2.1 {_AI} > Beta-lactam medicines",
        "P,S,T",
        "anti-infective",
        "fever",
        False,
        2.2,
        10,
        "RPS",
        (1.25, 1.6, 0.9),
        "X",
    ),
    MedicineSpec(
        "AZI500",
        "Azithromycin",
        "500 mg",
        "Tablet",
        "tablet",
        f"6.2.14 {_AI} > Other antibacterials",
        "P,S,T",
        "anti-infective",
        "fever",
        False,
        6.5,
        3,
        "RPS",
        (2.5, 1.0, 0.4),
    ),
    MedicineSpec(
        "CTR1G",
        "Ceftriaxone",
        "1 g",
        "Powder for injection (vial)",
        "vial",
        f"6.2.1 {_AI} > Beta-lactam medicines",
        "P,S,T",
        "anti-infective",
        "fever",
        False,
        32.0,
        1,
        "RPS",
        (3.0, 0.8, 0.15),
    ),
    MedicineSpec(
        "CTM480",
        "Co-trimoxazole (sulphamethoxazole + trimethoprim)",
        "400 mg + 80 mg",
        "Tablet",
        "tablet",
        f"6.2.19 {_AI} > Other antibacterials",
        "P,S,T",
        "anti-infective",
        "fever",
        False,
        0.9,
        10,
        "RPS",
        (4.0, 2.0, 1.0),
    ),
    MedicineSpec(
        "ORS",
        "Oral rehydration salts",
        "20.5 g/L (WHO formula)",
        "Powder for solution (sachet)",
        "sachet",
        "17.6.1 Medicines used in diarrhoea",
        "P,S,T",
        "emergency",
        "diarrhoea",
        False,
        4.5,
        1,
        "TGM",
        (6.0, 3.0, 1.5),
    ),
    MedicineSpec(
        "ZNC20",
        "Zinc sulphate",
        "20 mg",
        "Dispersible tablet",
        "tablet",
        "17.6 Medicines used in diarrhoea",
        "P,S,T",
        "supportive",
        "diarrhoea",
        False,
        1.1,
        10,
        "TGM",
        (5.0, 2.5, 1.2),
    ),
    MedicineSpec(
        "MET500",
        "Metformin",
        "500 mg",
        "Tablet",
        "tablet",
        "18.4 Insulins and other antidiabetic agents",
        "P,S,T",
        "chronic",
        "chronic",
        False,
        0.6,
        10,
        "MBG",
        (2.0, 1.8, 0.9),
        "Y",
    ),
    MedicineSpec(
        "AML5",
        "Amlodipine",
        "5 mg",
        "Tablet",
        "tablet",
        "10.3 Antihypertensive medicines",
        "P,S,T",
        "chronic",
        "chronic",
        False,
        0.45,
        10,
        "MBG",
        (1.0, 1.2, 0.7),
        "Z",
    ),
    MedicineSpec(
        "ATV10",
        "Atorvastatin",
        "10 mg",
        "Tablet",
        "tablet",
        "10.6 Hypolipidemic medicines",
        "P,S,T",
        "chronic",
        "chronic",
        False,
        1.4,
        10,
        "MBG",
        (3.0, 1.2, 0.5),
    ),
    MedicineSpec(
        "INS40",
        "Human insulin (soluble)",
        "40 IU/mL (10 mL vial)",
        "Injection",
        "vial",
        "18.4 Insulins and other antidiabetic agents",
        "P,S,T",
        "insulin",
        "chronic",
        True,
        135.0,
        1,
        "FLB",
        (1.2, 0.4, 0.15),
    ),
    MedicineSpec(
        "OXY5",
        "Oxytocin",
        "5 IU/mL",
        "Injection (ampoule)",
        "ampoule",
        "22.1 Oxytocics and abortifacient",
        "P,S,T",
        "maternal",
        "maternal",
        True,
        9.0,
        10,
        "FLB",
        (2.0, 0.6, 0.2),
    ),
    MedicineSpec(
        "MGS50",
        "Magnesium sulphate",
        "50% w/v (500 mg/mL)",
        "Injection (ampoule)",
        "ampoule",
        "5.1 Anticonvulsants/Antiepileptics",
        "P,S,T",
        "maternal",
        "maternal",
        False,
        18.0,
        10,
        "TGM",
        (0.8, 0.25, 0.08),
    ),
    MedicineSpec(
        "FES60",
        "Ferrous salt (elemental iron)",
        "60 mg",
        "Tablet",
        "tablet",
        "8.1 Antianaemia medicines",
        "P,S,T",
        "maternal",
        "maternal",
        False,
        0.25,
        10,
        "MBG",
        (10.0, 5.0, 3.0),
    ),
    MedicineSpec(
        "SAL100",
        "Salbutamol",
        "100 mcg/dose",
        "Inhalation (MDI, 200 doses)",
        "inhaler",
        "24.1 Antiasthmatic medicines",
        "P,S,T",
        "emergency",
        "general",
        False,
        95.0,
        1,
        "TGM",
        (0.8, 0.3, 0.1),
    ),
    MedicineSpec(
        "CTZ10",
        "Cetirizine",
        "10 mg",
        "Tablet",
        "tablet",
        "3 Antiallergics and medicines used in anaphylaxis",
        "P,S,T",
        "symptomatic",
        "general",
        False,
        0.3,
        10,
        "TGM",
        (4.0, 2.0, 1.0),
    ),
    MedicineSpec(
        "IBU400",
        "Ibuprofen",
        "400 mg",
        "Tablet",
        "tablet",
        "2.1.3 Non-opioid analgesics, antipyretics and NSAIDs",
        "P,S,T",
        "symptomatic",
        "general",
        False,
        0.7,
        10,
        "TGM",
        (6.0, 3.0, 1.5),
    ),
    MedicineSpec(
        "OND4",
        "Ondansetron",
        "4 mg",
        "Tablet",
        "tablet",
        "17.2 Antiemetics",
        "P,S,T",
        "symptomatic",
        "diarrhoea",
        False,
        1.6,
        10,
        "TGM",
        (2.0, 0.8, 0.3),
    ),
    MedicineSpec(
        "ALB400",
        "Albendazole",
        "400 mg",
        "Tablet",
        "tablet",
        "6.1.1 Anti-infective medicines > Intestinal anthelminthics",
        "P,S,T",
        "anti-infective",
        "general",
        False,
        3.5,
        1,
        "RPS",
        (3.0, 1.5, 0.8),
    ),
)

SPEC_BY_CODE: dict[str, MedicineSpec] = {m.code: m for m in MEDICINE_SPECS}

# What was checked against the downloaded NLEM 2022 report text (CDSCO PDF): code -> evidence.
# NOT verified against the PDF text (best knowledge of NLEM 2022): CTR1G, ZNC20, AML5, INS40, MGS50, SAL100, CTZ10.
NLEM_VERIFIED: dict[str, str] = {
    "PCM500": "2.1, P,S,T, tablet 500 mg (Annexure 3.3)",
    "PCM-SYR": "2.1, P,S,T, all licensed oral liquid forms (Annexure 3.3)",
    "AMX500": "6.2.1, P,S,T, capsule 500 mg (Annexure 3.3)",
    "AZI500": "item 6.2.14 other antibacterials (Annexure 4.1); level not in extractable text",
    "CTM480": "item 6.2.19 other antibacterials (Annexure 4.1); level not in extractable text",
    "ORS": "item 17.6.1 medicines used in diarrhoea (Annexure 4.1); level not in extractable text",
    "MET500": "18.4.1, P,S,T, tablet 500 mg (Annexure 3.3)",
    "ATV10": "10.6 hypolipidemic, P,S,T (Annexure 3.3)",
    "OXY5": "22.1, level changed S,T -> P,S,T in 2022, injection 5 IU/mL (Annexure 3.1)",
    "IBU400": "item 2.1.3 (Annexure 4.1); level not in extractable text",
    "OND4": "17.2 antiemetics / 7.4 palliative care (Annexure 4.1); level not in extractable text",
    "ALB400": "6.1.1, P,S,T, tablet 400 mg (Annexure 3.3)",
    "FES60": "swapped in: the ferrous salt + folic acid 45 mg + 400 mcg tablet was deleted in NLEM 2022 "
    "(Annexure 2.4 item 15); ferrous salt tablet 60 mg elemental iron retained (Annexure 2.2 item 6)",
}

# key -> (name, reliability, base mean lead days, sd)   (all fictional / SIMULATED)
SUPPLIER_SPECS: dict[str, tuple[str, float, float, float]] = {
    "MBG": ("Meadowbrook Generics (simulated)", 0.92, 14.0, 3.0),
    "RPS": ("Riverstone Pharma Supply (simulated)", 0.85, 21.0, 5.0),
    "TGM": ("Tamarind Grove Medicals (simulated)", 0.90, 18.0, 4.0),
    "FLB": ("Frostline Biologics (simulated)", 0.95, 12.0, 2.0),
}


def build_catalogue(session: Session, rng: np.random.Generator) -> tuple[dict[str, Medicine], dict[str, Supplier]]:
    """Insert suppliers, medicines and one lead-time row per medicine. ABC is set after history."""
    sups: dict[str, Supplier] = {}
    for key, (name, rel, _m, _s) in SUPPLIER_SPECS.items():
        s = Supplier(name=name, reliability=rel)
        session.add(s)
        sups[key] = s
    meds: dict[str, Medicine] = {}
    for spec in MEDICINE_SPECS:
        m = Medicine(
            code=spec.code,
            generic_name=spec.generic_name,
            strength=spec.strength,
            dosage_form=spec.dosage_form,
            unit=spec.unit,
            nlem_section=spec.nlem_section,
            level=spec.level,
            ved_class=spec.ved_class,
            abc_class=None,
            cold_chain=spec.cold_chain,
            unit_cost_inr=spec.unit_cost,
            pack_size=spec.pack_size,
            min_remaining_shelf_days=15,
            therapeutic_group=spec.group,
            scenario_label=spec.label,
        )
        session.add(m)
        meds[spec.code] = m
    session.flush()
    for spec in MEDICINE_SPECS:
        _name, _rel, base_mean, base_sd = SUPPLIER_SPECS[spec.supplier]
        mean = float(min(30.0, max(10.0, round((base_mean + rng.uniform(-4.0, 6.0)) * 2) / 2)))
        sd = float(min(6.0, max(2.0, round((base_sd + rng.uniform(-1.0, 1.0)) * 2) / 2)))
        session.add(
            LeadTime(
                supplier_id=sups[spec.supplier].id,
                medicine_id=meds[spec.code].id,
                mean_lead_days=mean,
                sd_lead_days=sd,
                delay_days=0.0,
            )
        )
    session.flush()
    return meds, sups


def abc_classes(annual_value: dict[int, float]) -> dict[int, str]:
    """ABC by share of annual consumption value: top ~70% = A, next ~20% = B, rest = C."""
    total = sum(annual_value.values()) or 1.0
    out: dict[int, str] = {}
    cum = 0.0
    for mid, val in sorted(annual_value.items(), key=lambda kv: (-kv[1], kv[0])):
        share_before = cum / total
        cum += val
        out[mid] = "A" if share_before < 0.70 else ("B" if share_before < 0.90 else "C")
    return out
