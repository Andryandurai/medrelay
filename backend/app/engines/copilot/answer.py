"""Rules planner: parsed question -> read-only tool calls -> text + cards + follow-up suggestions (EN/TA).

Every number in the text is copied from a tool output field (formatted by the tool), so the numeric guard
(every number must appear in the tool outputs) holds by construction; ask() still verifies it at runtime.
Multi-step plans:
  availability : nearest_availability + get_risk (the need) + list_proposals (is a transfer already proposed?)
  risk (1 pair): get_risk + list_proposals (incoming transfer for that pair)
  explain      : locate the subject (get_risk / list_proposals / expiry_at_risk) -> explain
  briefing     : district_briefing, or for roles without briefing:read a facility summary composed from
                 get_risk + expiry_at_risk + list_proposals
"""

from __future__ import annotations

from typing import Any

from app.engines.copilot import tools as T
from app.engines.copilot.nlu import Catalogue, Parse
from app.engines.copilot.tools import ToolContext
from app.engines.explain.render import fmt_int

# ------------------------------------------------------------------ phrases (EN / TA)

P: dict[str, dict[str, str]] = {
    "en": {
        "clinical": ("I can't help with clinical questions such as dosing, diagnosis, treatment or substituting one "
                     "medicine for another. Please ask a doctor or pharmacist. I can tell you about stock, risk, "
                     "transfers, expiry and procurement."),
        "help": ("I answer questions about medicine stock in the simulated district: stock-out risk, where to get a "
                 "medicine, transfer proposals, expiry, procurement and the daily briefing. Try one of the suggestions."),
        "scope": "You can view only your own facility ({own}). {asked} is outside your scope.",
        "no_permission": "The district briefing is for district roles. Here is a summary of your facility instead.",
        "need_medicine": "Which medicine do you mean? For example:",
        "ambiguous": "\"{text}\" matches more than one product: {options}. Which one do you mean?",
        "no_run": "No engine run is available yet, so there is no risk data.",
        "risk_pair": ("{med} at {fac}: {level} risk. {on_hand} {unit} on hand, about {daily} used per day "
                      "({cover} days of cover); {p7} chance of a stock-out within {w7} days."),
        "risk_pair_date": " Median stock-out date: {date}.",
        "risk_pair_none": "{med} at {fac}: no stock-out risk row in the latest run.",
        "incoming": " A transfer is already in the pipeline: {qty} {unit} from {src} ({status}).",
        "risk_list": "{n} {what}{where}. Most urgent: {top}.",
        "risk_item": "{med} at {fac} ({level}, {p7} in {w7} days)",
        "risk_none": "No {what}{where} in the latest run.",
        "risk_what_default": "critical or high stock-out risks",
        "risk_what_level": "{level} stock-out risks",
        "risk_what_window": "facility-medicine pairs likely (50% or more) to run out within {w} days",
        "counts": " Overall: {c} critical, {h} high, {m} medium.",
        "avail_need": "{fac} has {level} risk for {med} ({p7} chance of a stock-out within {w7} days).",
        "avail_sources": " Nearest shareable stock: {list}.",
        "avail_source": "{fac}: {units} {unit}{dist}",
        "avail_dist": ", {km} km ({min} min)",
        "avail_closed": ", road closed",
        "avail_none": " No facility has shareable stock of {med} right now; the warehouse or a purchase order is the route.",
        "avail_proposed": " Already proposed: {qty} {unit} from {src} ({status}).",
        "avail_not_proposed": " No transfer is proposed yet; you can request one from the Availability page.",
        "avail_header": "Shareable stock of {med}: {list}.",
        "avail_donor_none": " {fac} has no shareable stock of {med} right now.",
        "prop_list": "{n} {status} transfer proposals{filters}. {top}",
        "prop_item": "{qty} {unit} of {med} from {src} to {dst}{lvl}",
        "prop_lvl": " ({level} receiver)",
        "prop_none": "No {status} transfer proposals{filters}.",
        "prop_top": "First: {item}.",
        "expiry_list": ("{n} batches{where} may expire unused within {h} days: {units} units, {value} at risk. "
                        "Largest: {med} at {fac} ({u1} {unit}, expires {date})."),
        "expiry_none": "No batches{where} are expected to expire unused within {h} days.",
        "proc": ("Purchase plan{where} with a budget of {budget}: {n} suggestions need {required}; {funded} is funded "
                 "and {unfunded} is not ({nu} items unfunded)."),
        "proc_top": " Top priority: {qty} {unit} of {med} for {fac} ({value}).",
        "proc_none": "No purchase suggestions{where} in the latest run.",
        "brief": "{headline} Top items: {items}.",
        "fac_summary": ("{fac}: {nr} critical or high stock-out risks, {ne} batches at risk of expiry within {h} days "
                        "({value}), {np} open transfer proposals."),
        "explain_none": "I could not find that item in your scope.",
        "explain_pick": "Which item should I explain? For example:",
        "search": "{n} matching medicines: {list}.",
        "search_item": "{med} ({ved}{cold})",
        "cold": ", cold chain",
        "search_none": "No medicine in the catalogue matches that.",
        "where_at": " at {fac}",
        "where_for": " for {med}",
        "involving": " involving {fac}",
        "status_open": "open",
        "status_PROPOSED": "pending", "status_APPROVED": "approved", "status_DISPATCHED": "dispatched",
        "status_IN_TRANSIT": "in transit", "status_RECEIVED": "received", "status_CLOSED": "closed",
        "status_REJECTED": "rejected",
        "both_products": "\"{text}\" covers more than one product, so each is shown.",
        # suggestions
        "s_where": "Where can {fac} get {med}?", "s_where_me": "Where can I get {med}?",
        "s_why": "Why is {med} at {level} risk at {fac}?", "s_risk_fac": "Which medicines are critical at {fac}?",
        "s_risk_med": "Is {med} at risk at {fac}?", "s_props": "Show pending transfers for {med}",
        "s_expiry": "What expires in the next 30 days?", "s_proc": "What should we buy with the current budget?",
        "s_brief": "What should I focus on today?", "s_crit": "Which medicines are critical this week?",
        # card labels
        "c_level": "Risk level", "c_on_hand": "On hand", "c_cover": "Days of cover", "c_p7": "Stock-out ≤ 7 days",
        "c_date": "Median stock-out date", "c_qty": "Quantity", "c_from": "From", "c_to": "To", "c_status": "Status",
        "c_dist": "Distance (km)", "c_checks": "All checks passed", "c_share": "Shareable units",
        "c_time": "Travel (min)", "c_route": "Road open", "c_cold": "Cold-chain route", "c_exp": "Earliest expiry",
        "c_units_risk": "Units at risk", "c_value": "Value at risk", "c_expires": "Expires", "c_action": "Action",
        "c_budget": "Budget", "c_required": "Required", "c_funded": "Funded", "c_unfunded": "Unfunded",
        "c_items": "Suggestions", "c_priority": "Priority", "c_packs": "Packs", "c_severity": "Severity",
        "c_ved": "VED", "c_form": "Form", "c_code": "Code", "c_group": "Group", "yes": "yes", "no": "no",
        "c_receiver": "Receiver risk",
    },
    "ta": {
        "clinical": ("மருந்தளவு, நோய் கண்டறிதல், சிகிச்சை அல்லது ஒரு மருந்துக்குப் பதிலாக மற்றொன்று போன்ற மருத்துவக் "
                     "கேள்விகளுக்கு என்னால் உதவ முடியாது. மருத்துவர் அல்லது மருந்தாளரிடம் கேளுங்கள். இருப்பு, அபாயம், "
                     "இடமாற்றம், காலாவதி, கொள்முதல் பற்றி நான் சொல்ல முடியும்."),
        "help": ("உருவகப்படுத்தப்பட்ட மாவட்டத்தின் மருந்து இருப்பு பற்றிய கேள்விகளுக்கு பதில் தருகிறேன்: இருப்பு தீரும் அபாயம், "
                 "மருந்து எங்கே கிடைக்கும், இடமாற்ற முன்மொழிவுகள், காலாவதி, கொள்முதல், தினசரி சுருக்கம். பரிந்துரைகளில் "
                 "ஒன்றை முயலுங்கள்."),
        "scope": "உங்கள் சொந்த மையத்தை ({own}) மட்டுமே பார்க்க முடியும். {asked} உங்கள் வரம்புக்கு வெளியே உள்ளது.",
        "no_permission": "மாவட்டச் சுருக்கம் மாவட்டப் பணியாளர்களுக்கு மட்டும். உங்கள் மையத்தின் சுருக்கம் இதோ.",
        "need_medicine": "எந்த மருந்து? உதாரணமாக:",
        "ambiguous": "\"{text}\" ஒன்றுக்கு மேற்பட்ட பொருட்களுடன் பொருந்துகிறது: {options}. எது வேண்டும்?",
        "no_run": "இன்னும் இயந்திர ஓட்டம் இல்லை; அபாயத் தரவு இல்லை.",
        "risk_pair": ("{fac} இல் {med}: {level} அபாயம். கையிருப்பு {on_hand} {unit}, நாளொன்றுக்கு சுமார் {daily} "
                      "({cover} நாட்களுக்குப் போதும்); {w7} நாட்களுக்குள் தீர்ந்துபோகும் வாய்ப்பு {p7}."),
        "risk_pair_date": " நடுநிலை தீரும் தேதி: {date}.",
        "risk_pair_none": "{fac} இல் {med}: சமீபத்திய ஓட்டத்தில் அபாயப் பதிவு இல்லை.",
        "incoming": " ஏற்கனவே இடமாற்றம் நடைமுறையில் உள்ளது: {src} இலிருந்து {qty} {unit} ({status}).",
        "risk_list": "{n} {what}{where}. மிக அவசரமானவை: {top}.",
        "risk_item": "{fac} இல் {med} ({level}, {w7} நாட்களில் {p7})",
        "risk_none": "சமீபத்திய ஓட்டத்தில் {what}{where} இல்லை.",
        "risk_what_default": "மிக அதிக அல்லது அதிக இருப்பு-தீரும் அபாயங்கள்",
        "risk_what_level": "{level} இருப்பு-தீரும் அபாயங்கள்",
        "risk_what_window": "{w} நாட்களுக்குள் தீர வாய்ப்புள்ள (50% அல்லது அதற்கு மேல்) மைய-மருந்து ஜோடிகள்",
        "counts": " மொத்தம்: மிக அதிக {c}, அதிக {h}, நடுத்தர {m}.",
        "avail_need": "{fac} இல் {med} க்கு {level} அபாயம் ({w7} நாட்களுக்குள் தீரும் வாய்ப்பு {p7}).",
        "avail_sources": " அருகிலுள்ள பகிரக்கூடிய இருப்பு: {list}.",
        "avail_source": "{fac}: {units} {unit}{dist}",
        "avail_dist": ", {km} கி.மீ ({min} நிமிடம்)",
        "avail_closed": ", சாலை மூடப்பட்டுள்ளது",
        "avail_none": " இப்போது எந்த மையத்திலும் {med} பகிரக்கூடிய இருப்பு இல்லை; கிடங்கு அல்லது கொள்முதல் ஆணையே வழி.",
        "avail_proposed": " ஏற்கனவே முன்மொழியப்பட்டது: {src} இலிருந்து {qty} {unit} ({status}).",
        "avail_not_proposed": " இன்னும் இடமாற்றம் முன்மொழியப்படவில்லை; கிடைக்கும் இடம் பக்கத்தில் கோரலாம்.",
        "avail_header": "{med} பகிரக்கூடிய இருப்பு: {list}.",
        "avail_donor_none": " {fac} இல் இப்போது {med} பகிரக்கூடிய இருப்பு இல்லை.",
        "prop_list": "{n} {status} இடமாற்ற முன்மொழிவுகள்{filters}. {top}",
        "prop_item": "{src} இலிருந்து {dst} க்கு {med} {qty} {unit}{lvl}",
        "prop_lvl": " (பெறுநர் அபாயம்: {level})",
        "prop_none": "{status} இடமாற்ற முன்மொழிவுகள் இல்லை{filters}.",
        "prop_top": "முதலாவது: {item}.",
        "expiry_list": ("{where} {n} தொகுதிகள் {h} நாட்களுக்குள் பயன்படுத்தப்படாமல் காலாவதியாகலாம்: {units} அலகுகள், "
                        "மதிப்பு {value}. பெரியது: {fac} இல் {med} ({u1} {unit}, காலாவதி {date})."),
        "expiry_none": "{where} {h} நாட்களுக்குள் காலாவதியாகும் அபாயத்தில் தொகுதிகள் இல்லை.",
        "proc": ("{where} {budget} பட்ஜெட்டில் கொள்முதல் திட்டம்: {n} பரிந்துரைகளுக்கு {required} தேவை; {funded} நிதி "
                 "உள்ளது, {unfunded} இல்லை ({nu} பொருட்களுக்கு நிதி இல்லை)."),
        "proc_top": " முதல் முன்னுரிமை: {fac} க்கு {med} {qty} {unit} ({value}).",
        "proc_none": "{where} சமீபத்திய ஓட்டத்தில் கொள்முதல் பரிந்துரைகள் இல்லை.",
        "brief": "{headline} முக்கியமானவை: {items}.",
        "fac_summary": ("{fac}: மிக அதிக/அதிக அபாயங்கள் {nr}, {h} நாட்களுக்குள் காலாவதி அபாயத்தில் {ne} தொகுதிகள் "
                        "({value}), திறந்த இடமாற்ற முன்மொழிவுகள் {np}."),
        "explain_none": "உங்கள் வரம்பில் அதைக் கண்டுபிடிக்க முடியவில்லை.",
        "explain_pick": "எதை விளக்க வேண்டும்? உதாரணமாக:",
        "search": "பொருந்தும் மருந்துகள் {n}: {list}.",
        "search_item": "{med} ({ved}{cold})",
        "cold": ", குளிர் சங்கிலி",
        "search_none": "பட்டியலில் அதற்குப் பொருந்தும் மருந்து இல்லை.",
        "where_at": " {fac} இல்",
        "where_for": " {med} க்கு",
        "involving": " ({fac} தொடர்பானவை)",
        "status_open": "திறந்த",
        "status_PROPOSED": "நிலுவையில்", "status_APPROVED": "ஒப்புதல் பெற்ற", "status_DISPATCHED": "அனுப்பப்பட்ட",
        "status_IN_TRANSIT": "வழியில்", "status_RECEIVED": "பெறப்பட்ட", "status_CLOSED": "முடிந்த",
        "status_REJECTED": "நிராகரிக்கப்பட்ட",
        "both_products": "\"{text}\" ஒன்றுக்கு மேற்பட்ட பொருட்களைக் குறிக்கிறது; ஒவ்வொன்றும் காட்டப்படுகிறது.",
        "s_where": "{fac} க்கு {med} எங்கே கிடைக்கும்?", "s_where_me": "{med} எனக்கு எங்கே கிடைக்கும்?",
        "s_why": "{fac} இல் {med} ஏன் {level} அபாயத்தில் உள்ளது?", "s_risk_fac": "{fac} இல் எந்த மருந்துகள் நெருக்கடியில் உள்ளன?",
        "s_risk_med": "{fac} இல் {med} அபாயத்தில் உள்ளதா?", "s_props": "{med} நிலுவையில் உள்ள இடமாற்றங்களைக் காட்டு",
        "s_expiry": "அடுத்த 30 நாட்களில் எவை காலாவதியாகும்?", "s_proc": "தற்போதைய பட்ஜெட்டில் என்ன வாங்க வேண்டும்?",
        "s_brief": "இன்று எதில் கவனம் செலுத்த வேண்டும்?", "s_crit": "இந்த வாரம் எந்த மருந்துகள் நெருக்கடியில் உள்ளன?",
        "c_level": "அபாய நிலை", "c_on_hand": "கையிருப்பு", "c_cover": "போதுமான நாட்கள்", "c_p7": "7 நாட்களுக்குள் தீரும் வாய்ப்பு",
        "c_date": "நடுநிலை தீரும் தேதி", "c_qty": "அளவு", "c_from": "இருந்து", "c_to": "க்கு", "c_status": "நிலை",
        "c_dist": "தூரம் (கி.மீ)", "c_checks": "எல்லா சோதனைகளும் சரி", "c_share": "பகிரக்கூடிய அலகுகள்",
        "c_time": "பயணம் (நிமி)", "c_route": "சாலை திறந்துள்ளது", "c_cold": "குளிர் சங்கிலி வழி", "c_exp": "முதல் காலாவதி",
        "c_units_risk": "அபாயத்தில் அலகுகள்", "c_value": "அபாய மதிப்பு", "c_expires": "காலாவதி", "c_action": "செயல்",
        "c_budget": "பட்ஜெட்", "c_required": "தேவை", "c_funded": "நிதி உள்ளது", "c_unfunded": "நிதி இல்லை",
        "c_items": "பரிந்துரைகள்", "c_priority": "முன்னுரிமை", "c_packs": "பொதிகள்", "c_severity": "தீவிரம்",
        "c_ved": "VED", "c_form": "வடிவம்", "c_code": "குறியீடு", "c_group": "குழு", "yes": "ஆம்", "no": "இல்லை",
        "c_receiver": "பெறுநர் அபாயம்",
    },
}


def t(lang: str, key: str, **kw: Any) -> str:
    table = P.get(lang, P["en"])
    return (table.get(key) or P["en"][key]).format(**kw)


def num(v: float | int | None) -> str:
    if v is None:
        return "-"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:g}"
    return fmt_int(v)


def field(label: str, value: Any) -> dict[str, Any]:
    return {"label": label, "value": value}


# ------------------------------------------------------------------ answer object


class Answer:
    """One copilot answer being built: text parts, cards and follow-up suggestions for a parsed question."""
    def __init__(self, ctx: ToolContext, p: Parse, cat: Catalogue) -> None:
        self.ctx, self.p, self.cat, self.lang = ctx, p, cat, ctx.lang
        self.parts: list[str] = []
        self.cards: list[dict[str, Any]] = []
        self.suggestions: list[str] = []

    def say(self, key: str, **kw: Any) -> None:
        self.parts.append(t(self.lang, key, **kw))

    def suggest(self, key: str, **kw: Any) -> None:
        s = t(self.lang, key, **kw)
        if s not in self.suggestions and len(self.suggestions) < 4:
            self.suggestions.append(s)

    def text(self) -> str:
        return " ".join(x.strip() for x in self.parts if x.strip())

    def card(self, ctype: str, title: str, fields: list[dict[str, Any]], link: str | None) -> None:
        if len(self.cards) < 6:
            self.cards.append({"type": ctype, "title": title, "fields": fields, "link": link})

    # helpers ---------------------------------------------------------------
    def fname(self, f: dict[str, Any] | None) -> str:
        return f["name"] if f else "-"

    def mname(self, m: dict[str, Any] | None) -> str:
        return m["name"] if m else "-"

    def lvl(self, level: str | None) -> str:
        from app.engines.explain.render import level_word

        return level_word(level, self.lang) if level else "-"

    def status_word(self, status: str) -> str:
        return t(self.lang, f"status_{status}") if f"status_{status}" in P["en"] else status.lower()

    def yn(self, v: bool | None) -> str:
        return "-" if v is None else t(self.lang, "yes" if v else "no")

    def own_fid(self) -> int | None:
        return self.ctx.scope if self.ctx.scope is not None else (
            self.ctx.user.facility_id if self.ctx.user is not None and self.p.own_facility else None)

    def scope_denied(self, out: dict[str, Any]) -> bool:
        if out.get("denied") != "scope":
            return False
        own = self.ctx.fac(self.ctx.scope)
        self.say("scope", own=self.fname(own), asked=self.fname(out.get("requested_facility")))
        if own:
            self.suggest("s_risk_fac", fac=own["name"])
        return True

    # cards -------------------------------------------------------------------
    def risk_card(self, r: dict[str, Any]) -> None:
        f, m = r["facility"], r["medicine"]
        self.card("risk", f"{self.mname(m)} · {self.fname(f)}", [
            field(t(self.lang, "c_level"), self.lvl(r["level"])),
            field(t(self.lang, "c_on_hand"), f"{num(r['on_hand'])} {r['unit_word']}"),
            field(t(self.lang, "c_cover"), num(r["days_of_cover"])),
            field(t(self.lang, "c_p7"), r["p_stockout_7d_pct"]),
            field(t(self.lang, "c_date"), r["stockout_date_p50"] or "-"),
        ], f"/medicine/{f['id']}/{m['id']}")

    def proposal_card(self, x: dict[str, Any]) -> None:
        self.card("proposal", f"{self.mname(x['medicine'])}: {self.fname(x['from_facility'])} → "
                              f"{self.fname(x['to_facility'])}", [
            field(t(self.lang, "c_qty"), f"{num(x['qty'])} {x['unit_word']}"),
            field(t(self.lang, "c_status"), self.status_word(x["status"])),
            field(t(self.lang, "c_receiver"), self.lvl(x["receiver_level"])),
            field(t(self.lang, "c_dist"), num(x["distance_km"])),
            field(t(self.lang, "c_checks"), self.yn(x["all_checks_passed"])),
        ], f"/redistribution?proposal={x['proposal_id']}")


# ------------------------------------------------------------------ handlers


def _single_medicine(a: Answer) -> int | None:
    """The one medicine the question is about, or None after asking a clarifying question."""
    p = a.p
    if p.medicines:
        return p.medicines[0].ids[0]
    if p.ambiguous:
        m = p.ambiguous[0]
        # the candidate names come from a tool call too (never from the parser's own memory)
        out = T.call(a.ctx, "search_medicine", medicine_ids=list(m.ids))
        names = [x["medicine"]["name"] for x in out.get("items", [])]
        a.say("ambiguous", text=m.surface, options=" / ".join(names))
        fac = a.p.facilities[0].ids[0] if a.p.facilities else None
        for n in names:
            if fac is not None:
                a.suggest("s_where", fac=a.cat.facility_ref(fac)["name"], med=n)
            else:
                a.suggest("s_where_me", med=n)
        return None
    return None


def _suggest_from_risks(a: Answer, key: str) -> None:
    """Data-driven clarification: suggestions built from the caller's own most urgent risks."""
    out = T.call(a.ctx, "get_risk", limit=3)
    for r in out.get("items", [])[:3]:
        med, fac = r["medicine"]["name"], r["facility"]["name"]
        if key == "s_why":
            a.suggest("s_why", med=med, fac=fac, level=a.lvl(r["level"]))
        elif a.ctx.scope is not None:
            a.suggest("s_where_me", med=med)
        else:
            a.suggest("s_where", fac=fac, med=med)


def handle_clinical(a: Answer) -> None:
    a.say("clinical")
    for m in a.p.medicines[:1]:
        name = a.cat.medicine_ref(m.ids[0])["name"]
        a.suggest("s_where_me", med=name)
        a.suggest("s_props", med=name)
    a.suggest("s_crit")


def handle_help(a: Answer) -> None:
    a.say("help")
    for k in ("s_crit", "s_brief", "s_expiry", "s_proc"):
        a.suggest(k)


def _where(a: Answer, fid: int | None, mid: int | None = None) -> str:
    s = ""
    if fid is not None:
        s += t(a.lang, "where_at", fac=a.fname(a.ctx.fac(fid)))
    if mid is not None:
        s += t(a.lang, "where_for", med=a.mname(a.ctx.med(mid)))
    return s


def handle_risk(a: Answer) -> None:
    """Stockout-risk answer for the named facility (or the user's own): counts per level and the top risks."""
    p, ctx = a.p, a.ctx
    if ctx.run_id is None:
        a.say("no_run")
        return
    fid = p.facility_ids()[0] if p.facilities else a.own_fid()
    mids = p.medicine_ids()
    if not mids and p.ambiguous:
        mids = list(p.ambiguous[0].ids)
        a.say("both_products", text=p.ambiguous[0].surface)
    if fid is not None and len(mids) >= 1 and (fid == ctx.scope or ctx.scope is None):
        for mid in mids[:2]:
            _risk_pair(a, fid, mid)
        return
    out = T.call(ctx, "get_risk", facility_id=fid, medicine_id=mids[0] if mids else None, level=p.level,
                 horizon_days=p.horizon_days if not p.level else None)
    if a.scope_denied(out):
        return
    eff_fid = ctx.scope if ctx.scope is not None else fid
    if eff_fid is not None and mids:
        _risk_pair(a, eff_fid, mids[0], out)
        return
    if out.get("window_days"):
        what = t(a.lang, "risk_what_window", w=out["window_days"])
    elif p.level:
        what = t(a.lang, "risk_what_level", level=a.lvl(p.level))
    else:
        what = t(a.lang, "risk_what_default")
    where = _where(a, eff_fid, mids[0] if mids else None)
    items = out.get("items", [])
    if not items:
        a.say("risk_none", what=what, where=where)
    else:
        top = "; ".join(t(a.lang, "risk_item", med=r["medicine"]["name"], fac=r["facility"]["name"],
                          level=a.lvl(r["level"]), p7=r["p_stockout_7d_pct"], w7="7") for r in items[:3])
        a.say("risk_list", n=fmt_int(out["total"]), what=what, where=where, top=top)
        for r in items[:5]:
            a.risk_card(r)
        r0 = items[0]
        a.suggest("s_why", med=r0["medicine"]["name"], fac=r0["facility"]["name"], level=a.lvl(r0["level"]))
        if ctx.scope is not None:
            a.suggest("s_where_me", med=r0["medicine"]["name"])
        else:
            a.suggest("s_where", fac=r0["facility"]["name"], med=r0["medicine"]["name"])
    c = out.get("counts") or {}
    if c and (eff_fid is not None or mids):
        a.say("counts", c=fmt_int(c.get("CRITICAL", 0)), h=fmt_int(c.get("HIGH", 0)), m=fmt_int(c.get("MEDIUM", 0)))


def _risk_pair(a: Answer, fid: int, mid: int, out: dict[str, Any] | None = None) -> None:
    ctx = a.ctx
    out = out or T.call(ctx, "get_risk", facility_id=fid, medicine_id=mid)
    if a.scope_denied(out):
        return
    items = out.get("items", [])
    fac, med = ctx.fac(fid), ctx.med(mid)
    if not items:
        a.say("risk_pair_none", med=a.mname(med), fac=a.fname(fac))
        return
    r = items[0]
    a.say("risk_pair", med=a.mname(med), fac=a.fname(fac), level=a.lvl(r["level"]), on_hand=num(r["on_hand"]),
          unit=r["unit_word"], daily=num(r["daily_p50"]), cover=num(r["days_of_cover"]), p7=r["p_stockout_7d_pct"],
          w7="7")
    if r["stockout_date_p50"]:
        a.say("risk_pair_date", date=r["stockout_date_p50"])
    a.risk_card(r)
    props = T.call(ctx, "list_proposals", medicine_id=mid, to_facility_id=fid)
    for x in props.get("items", [])[:1]:
        a.say("incoming", qty=num(x["qty"]), unit=x["unit_word"], src=a.fname(x["from_facility"]),
              status=a.status_word(x["status"]))
        a.proposal_card(x)
    if r["level"] in ("CRITICAL", "HIGH"):
        a.suggest("s_why", med=a.mname(med), fac=a.fname(fac), level=a.lvl(r["level"]))
        if ctx.scope is not None:
            a.suggest("s_where_me", med=a.mname(med))
        else:
            a.suggest("s_where", fac=a.fname(fac), med=a.mname(med))


def _say_need(a: Answer, near: int, mid: int, med: dict[str, Any] | None) -> None:
    """The receiving facility's own stockout risk for the medicine: one sentence and a risk card."""
    ctx = a.ctx
    need = T.call(ctx, "get_risk", facility_id=near, medicine_id=mid)
    for r in need.get("items", [])[:1]:
        a.say("avail_need", fac=a.fname(ctx.fac(near)), level=a.lvl(r["level"]), med=a.mname(med),
              p7=r["p_stockout_7d_pct"], w7="7")
        a.risk_card(r)


def _say_proposal(a: Answer, mid: int, near: int, from_ids: list[int], med: dict[str, Any] | None) -> None:
    """The latest transfer proposal of the medicine to the receiver (from the named donor, if any)."""
    props = T.call(a.ctx, "list_proposals", medicine_id=mid, to_facility_id=near,
                   from_facility_id=from_ids[0] if from_ids else None)
    if props.get("items"):
        x = props["items"][0]
        a.say("avail_proposed", qty=num(x["qty"]), unit=x["unit_word"], src=a.fname(x["from_facility"]),
              status=a.status_word(x["status"]))
        a.proposal_card(x)
    elif not props.get("denied"):
        a.say("avail_not_proposed")


def handle_availability(a: Answer) -> None:
    """Availability answer for one medicine: where it is needed, who can share it and any proposed transfer."""
    p, ctx = a.p, a.ctx
    mid = _single_medicine(a)
    if mid is None:
        if not p.ambiguous:
            a.say("need_medicine")
            _suggest_from_risks(a, "s_where")
        return
    to_ids = [m.ids[0] for m in p.facilities if m.role != "from"]
    from_ids = p.facility_ids("from")
    near = to_ids[0] if to_ids else a.own_fid()
    out = T.call(ctx, "nearest_availability", medicine_id=mid, near_facility_id=near)
    if a.scope_denied(out):
        return
    near = (out.get("near_facility") or {}).get("id")
    med = ctx.med(mid)
    if near is not None:
        _say_need(a, near, mid, med)
    items = out.get("items", [])
    if from_ids:  # "Can B send X to A?": put the named donor first
        items = sorted(items, key=lambda x: x["facility"]["id"] not in from_ids)
    srcs = []
    for x in items[:3]:
        dist = ""
        if x.get("distance_km") is not None:
            dist = t(a.lang, "avail_dist", km=num(x["distance_km"]), min=num(x["travel_minutes"]))
            if x.get("route_available") is False:
                dist += t(a.lang, "avail_closed")
        srcs.append(t(a.lang, "avail_source", fac=x["facility"]["name"], units=num(x["shareable_units"]),
                      unit=out["unit_word"], dist=dist))
        fields = [field(t(a.lang, "c_share"), f"{num(x['shareable_units'])} {out['unit_word']}"),
                  field(t(a.lang, "c_dist"), num(x["distance_km"])), field(t(a.lang, "c_time"), num(x["travel_minutes"])),
                  field(t(a.lang, "c_route"), a.yn(x["route_available"])),
                  field(t(a.lang, "c_exp"), x["earliest_expiry"] or "-")]
        if med and med["cold_chain"]:
            fields.append(field(t(a.lang, "c_cold"), a.yn(x["cold_chain_ok"])))
        link = f"/availability?medicine={mid}" + (f"&near={near}" if near is not None else "")
        a.card("availability", f"{a.mname(med)} · {x['facility']['name']}", fields, link)
    if near is None:
        if srcs:
            a.say("avail_header", med=a.mname(med), list="; ".join(srcs))
        else:
            a.say("avail_none", med=a.mname(med))
        return
    if srcs:
        a.say("avail_sources", list="; ".join(srcs))
    else:
        a.say("avail_none", med=a.mname(med))
    if from_ids and not any(x["facility"]["id"] == from_ids[0] for x in items):
        a.say("avail_donor_none", fac=a.fname(ctx.fac(from_ids[0])), med=a.mname(med))
    _say_proposal(a, mid, near, from_ids, med)
    a.suggest("s_props", med=a.mname(med))


def handle_proposals(a: Answer) -> None:
    p, ctx = a.p, a.ctx
    mid = p.medicine_ids()[0] if p.medicines else None
    frm = p.facility_ids("from")
    to = p.facility_ids("to")
    other = [m.ids[0] for m in p.facilities if m.role is None]
    args: dict[str, Any] = {"medicine_id": mid, "status": list(p.statuses) if p.statuses else None,
                            "proposal_id": p.ids.get("proposal")}
    if frm:
        args["from_facility_id"] = frm[0]
    if to:
        args["to_facility_id"] = to[0]
    if other:
        args["facility_id"] = other[0]
    out = T.call(ctx, "list_proposals", **args)
    if a.scope_denied(out):
        return
    status = (" / ".join(a.status_word(s) for s in p.statuses) if p.statuses else t(a.lang, "status_open"))
    names = []
    if mid is not None:
        names.append(a.mname(ctx.med(mid)))
    fac_any = frm or to or other
    if fac_any:
        names.append(a.fname(ctx.fac(fac_any[0])))
    filt = f" ({', '.join(names)})" if names else ""
    items = out.get("items", [])
    if not items:
        a.say("prop_none", status=status, filters=filt)
        a.suggest("s_crit")
        return
    x = items[0]
    lvl = t(a.lang, "prop_lvl", level=a.lvl(x["receiver_level"])) if x["receiver_level"] else ""
    item = t(a.lang, "prop_item", qty=num(x["qty"]), unit=x["unit_word"], med=a.mname(x["medicine"]),
             src=a.fname(x["from_facility"]), dst=a.fname(x["to_facility"]), lvl=lvl)
    a.say("prop_list", n=fmt_int(out["total"]), status=status, filters=filt, top=t(a.lang, "prop_top", item=item))
    for x in items[:5]:
        a.proposal_card(x)
    a.suggest("s_why", med=a.mname(items[0]["medicine"]), fac=a.fname(items[0]["to_facility"]),
              level=a.lvl(items[0]["receiver_level"] or "HIGH"))


def handle_expiry(a: Answer) -> None:
    p, ctx = a.p, a.ctx
    fid = p.facility_ids()[0] if p.facilities else a.own_fid()
    mid = p.medicine_ids()[0] if p.medicines else None
    out = T.call(ctx, "expiry_at_risk", facility_id=fid, horizon_days=p.horizon_days or 30, medicine_id=mid)
    if a.scope_denied(out):
        return
    eff = ctx.scope if ctx.scope is not None else fid
    where = (t(a.lang, "where_at", fac=a.fname(ctx.fac(eff))) if eff is not None else "")
    items = out.get("items", [])
    if not items:
        a.say("expiry_none", where=where, h=num(out["horizon_days"]))
        a.suggest("s_expiry")
        return
    e = items[0]
    a.say("expiry_list", n=fmt_int(out["total"]), where=where, h=num(out["horizon_days"]),
          units=num(out["units_at_risk"]), value=out["value_at_risk"], med=a.mname(e["medicine"]),
          fac=a.fname(e["facility"]), u1=num(e["units_at_risk"]), unit=e["unit_word"], date=e["expiry_date"])
    for e in items[:5]:
        a.card("expiry", f"{a.mname(e['medicine'])} · {a.fname(e['facility'])}", [
            field(t(a.lang, "c_units_risk"), f"{num(e['units_at_risk'])} {e['unit_word']}"),
            field(t(a.lang, "c_value"), e["value_at_risk"]), field(t(a.lang, "c_expires"), e["expiry_date"]),
            field(t(a.lang, "c_action"), e["action"]),
        ], f"/expiry?medicine_id={e['medicine']['id']}")
    a.suggest("s_props", med=a.mname(items[0]["medicine"]))


def handle_procurement(a: Answer) -> None:
    p, ctx = a.p, a.ctx
    fid = p.facility_ids()[0] if p.facilities else None
    out = T.call(ctx, "procurement_summary", budget_inr=p.budget_inr, facility_id=fid)
    if a.scope_denied(out):
        return
    eff = ctx.scope if ctx.scope is not None else fid
    where = ""
    if eff is not None:
        where = (" " + t(a.lang, "where_for", med=a.fname(ctx.fac(eff))).strip()) if a.lang == "en" else \
            t(a.lang, "where_for", med=a.fname(ctx.fac(eff)))
    if not out.get("total"):
        a.say("proc_none", where=where)
        return
    a.say("proc", where=where, budget=out["budget"], n=fmt_int(out["total"]), required=out["total_required"],
          funded=out["funded"], unfunded=out["unfunded"], nu=fmt_int(out["n_unfunded"]))
    items = out.get("items", [])
    if items:
        x = items[0]
        a.say("proc_top", qty=num(x["qty"]), unit=x["unit_word"], med=a.mname(x["medicine"]),
              fac=a.fname(x["facility"]), value=x["value"])
    a.card("procurement", t(a.lang, "c_items"), [
        field(t(a.lang, "c_budget"), out["budget"]), field(t(a.lang, "c_required"), out["total_required"]),
        field(t(a.lang, "c_funded"), out["funded"]), field(t(a.lang, "c_unfunded"), out["unfunded"]),
        field(t(a.lang, "c_items"), fmt_int(out["total"])),
    ], "/procurement")
    for x in items[:3]:
        a.card("procurement", f"{a.mname(x['medicine'])} · {a.fname(x['facility'])}", [
            field(t(a.lang, "c_qty"), f"{num(x['qty'])} {x['unit_word']}"), field(t(a.lang, "c_packs"), num(x["packs"])),
            field(t(a.lang, "c_value"), x["value"]), field(t(a.lang, "c_priority"), num(x["priority"])),
            field(t(a.lang, "c_funded"), a.yn(x["budget_ok"])),
        ], "/procurement")
    a.suggest("s_expiry")


_ACTION_LINKS = {"OPEN_PROCUREMENT": "/procurement", "OPEN_EXPIRY": "/expiry"}


def handle_briefing(a: Answer) -> None:
    ctx = a.ctx
    out = T.call(ctx, "district_briefing")
    if out.get("denied") == "permission":
        a.say("no_permission")
        _facility_summary(a)
        return
    items = out.get("items", [])
    a.say("brief", headline=out.get("headline") or "", items="; ".join(i["title"] for i in items[:3]) or "-")
    for i in items:
        act = i.get("action") or {}
        if act.get("type") == "OPEN_PROPOSAL" and act.get("id"):
            link = f"/redistribution?proposal={act['id']}"
        elif act.get("type") == "OPEN_RISK" and i.get("facility") and i.get("medicine"):
            link = f"/medicine/{i['facility']['id']}/{i['medicine']['id']}"
        else:
            link = _ACTION_LINKS.get(act.get("type") or "", "/")
        a.card("briefing", i["title"], [field(t(a.lang, "c_severity"), a.lvl(i["severity"])),
                                        field(t(a.lang, "c_action"), act.get("label") or "-")], link)
    a.suggest("s_crit")
    a.suggest("s_expiry")


def _facility_summary(a: Answer) -> None:
    ctx = a.ctx
    fid = ctx.scope
    risks = T.call(ctx, "get_risk", facility_id=fid)
    exp = T.call(ctx, "expiry_at_risk", facility_id=fid, horizon_days=30)
    props = T.call(ctx, "list_proposals", facility_id=fid, status=["PROPOSED"])
    a.say("fac_summary", fac=a.fname(ctx.fac(fid)), nr=fmt_int(risks.get("total", 0)), ne=fmt_int(exp.get("total", 0)),
          h=num(exp.get("horizon_days", 30)), value=exp.get("value_at_risk", "-"), np=fmt_int(props.get("total", 0)))
    for r in risks.get("items", [])[:3]:
        a.risk_card(r)
    for x in props.get("items", [])[:2]:
        a.proposal_card(x)
    for r in risks.get("items", [])[:2]:
        a.suggest("s_where_me", med=r["medicine"]["name"])


def _locate_subject(a: Answer) -> tuple[str, int, str] | None:
    """Find the row to explain from the entities: (subject_type, id, frontend link)."""
    p, ctx = a.p, a.ctx
    mid = _single_medicine(a) if (p.medicines or p.ambiguous) else None
    if mid is None:
        return None
    fid = p.facility_ids()[0] if p.facilities else a.own_fid()
    if p.scores.get("proposals", 0) > 0:
        frm, to = p.facility_ids("from"), p.facility_ids("to")
        if frm or to:
            out = T.call(ctx, "list_proposals", medicine_id=mid, from_facility_id=frm[0] if frm else None,
                         to_facility_id=to[0] if to else None)
        else:
            out = T.call(ctx, "list_proposals", medicine_id=mid, facility_id=fid)
        if not a.scope_denied(out) and out.get("items"):
            x = out["items"][0]
            return "proposal", x["proposal_id"], f"/redistribution?proposal={x['proposal_id']}"
        return None
    if p.scores.get("expiry", 0) > 0:
        out = T.call(ctx, "expiry_at_risk", facility_id=fid, medicine_id=mid, horizon_days=365)
        if not a.scope_denied(out) and out.get("items"):
            return "expiry", out["items"][0]["expiry_id"], f"/expiry?medicine_id={mid}"
        return None
    out = T.call(ctx, "get_risk", facility_id=fid, medicine_id=mid, limit=1)
    if not a.scope_denied(out) and out.get("items"):
        r = out["items"][0]
        return "risk", r["risk_id"], f"/medicine/{r['facility']['id']}/{r['medicine']['id']}"
    return None


def handle_explain(a: Answer) -> None:
    p, ctx = a.p, a.ctx
    subject: tuple[str, int, str] | None = None
    for kind in ("proposal", "risk", "expiry"):
        if kind in p.ids:
            link = f"/redistribution?proposal={p.ids[kind]}" if kind == "proposal" else (
                "/expiry" if kind == "expiry" else "/")
            subject = (kind, p.ids[kind], link)
            break
    if subject is None:
        subject = _locate_subject(a)
        if subject is None:
            if a.parts:  # already answered (scope message or clarifying question)
                return
            a.say("explain_pick")
            _suggest_from_risks(a, "s_why")
            return
    out = T.call(ctx, "explain", subject_type=subject[0], subject_id=subject[1])
    if not out.get("found"):
        a.say("explain_none")
        _suggest_from_risks(a, "s_why")
        return
    a.parts.append(out["text"])
    fields = [field(d["label"], d["value"]) for d in out.get("drivers", []) if d.get("label")][:5]
    a.card(subject[0], out.get("headline") or subject[0], fields, subject[2])
    a.suggest("s_crit")


def handle_search(a: Answer) -> None:
    p, ctx = a.p, a.ctx
    ids = [i for m in p.medicines + p.ambiguous for i in m.ids]
    args: dict[str, Any] = {}
    if ids:
        args["medicine_ids"] = ids
    if "cold" in p.norm or "குளிர்" in p.norm:
        args["cold_chain"] = True
    if "vital" in p.norm or "உயிர் காக்கும்" in p.norm:
        args["ved_class"] = "V"
    if not args:
        args["query"] = p.question
    out = T.call(ctx, "search_medicine", **args)
    items = out.get("items", [])
    if not items:
        a.say("search_none")
        return
    lst = "; ".join(t(a.lang, "search_item", med=x["medicine"]["name"], ved=x["ved"],
                      cold=t(a.lang, "cold") if x["cold_chain"] else "") for x in items[:6])
    a.say("search", n=fmt_int(out["total"]), list=lst)
    for x in items[:4]:
        a.card("risk", x["medicine"]["name"], [
            field(t(a.lang, "c_code"), x["code"]), field(t(a.lang, "c_form"), x["dosage_form"]),
            field(t(a.lang, "c_ved"), x["ved"]), field(t(a.lang, "c_cold"), a.yn(x["cold_chain"])),
            field(t(a.lang, "c_group"), x["therapeutic_group"]),
        ], f"/availability?medicine={x['medicine']['id']}")
    name = items[0]["medicine"]["name"]
    if ctx.scope is not None:
        a.suggest("s_where_me", med=name)
    a.suggest("s_props", med=name)


HANDLERS = {
    "clinical": handle_clinical, "help": handle_help, "risk": handle_risk, "availability": handle_availability,
    "proposals": handle_proposals, "expiry": handle_expiry, "procurement": handle_procurement,
    "briefing": handle_briefing, "explain": handle_explain, "search_medicine": handle_search,
}


LOW_CONFIDENCE = 0.6


def runner_up(p: Parse) -> str | None:
    """Second-best data intent when the decision was close (confidence < LOW_CONFIDENCE)."""
    if p.intent in ("clinical", "help") or p.confidence >= LOW_CONFIDENCE:
        return None
    ranked = sorted(((k, v) for k, v in p.scores.items() if k != p.intent and v > 0), key=lambda kv: -kv[1])
    return ranked[0][0] if ranked else None


def _alternative_question(a: Answer, intent: str) -> str | None:
    """A canonical question for another intent, filled with the entities of this question."""
    p, cat = a.p, a.cat
    med = cat.medicine_ref(p.medicines[0].ids[0])["name"] if p.medicines else None
    fac = cat.facility_ref(p.facilities[0].ids[0])["name"] if p.facilities else None
    if intent == "availability" and med:
        return t(a.lang, "s_where", fac=fac, med=med) if fac else t(a.lang, "s_where_me", med=med)
    if intent == "risk":
        if med and fac:
            return t(a.lang, "s_risk_med", med=med, fac=fac)
        return t(a.lang, "s_risk_fac", fac=fac) if fac else t(a.lang, "s_crit")
    if intent == "proposals" and med:
        return t(a.lang, "s_props", med=med)
    return {"expiry": t(a.lang, "s_expiry"), "procurement": t(a.lang, "s_proc"),
            "briefing": t(a.lang, "s_brief")}.get(intent)


def answer(ctx: ToolContext, p: Parse, cat: Catalogue) -> Answer:
    a = Answer(ctx, p, cat)
    HANDLERS[p.intent](a)
    alt = runner_up(p)
    if alt is not None:  # close call: offer the other reading first ("did you mean ...")
        q = _alternative_question(a, alt)
        if q and q not in a.suggestions:
            a.suggestions = [q, *a.suggestions][:4]
    if not a.suggestions:
        a.suggest("s_crit")
    return a
