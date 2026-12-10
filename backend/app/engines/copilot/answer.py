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

from app.engines.copilot import tools
from app.engines.copilot.nlu import Catalogue, Parse
from app.engines.copilot.phrases import PHRASES
from app.engines.copilot.tools import ToolContext
from app.engines.explain.render import fmt_int, level_word


def phrase(lang: str, key: str, **kw: Any) -> str:
    """The phrase `key` in `lang` (English when missing), with its placeholders filled."""
    table = PHRASES.get(lang, PHRASES["en"])
    return (table.get(key) or PHRASES["en"][key]).format(**kw)


def num(v: float | int | None) -> str:
    """A number as text: '-' for None, a decimal as needed, otherwise an integer with Indian digit grouping."""
    if v is None:
        return "-"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:g}"
    return fmt_int(v)


def field(label: str, value: Any) -> dict[str, Any]:
    """One label / value row of an answer card."""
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
        self.parts.append(phrase(self.lang, key, **kw))

    def suggest(self, key: str, **kw: Any) -> None:
        s = phrase(self.lang, key, **kw)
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
        return level_word(level, self.lang) if level else "-"

    def status_word(self, status: str) -> str:
        return phrase(self.lang, f"status_{status}") if f"status_{status}" in PHRASES["en"] else status.lower()

    def yn(self, v: bool | None) -> str:
        return "-" if v is None else phrase(self.lang, "yes" if v else "no")

    def own_fid(self) -> int | None:
        return (
            self.ctx.scope
            if self.ctx.scope is not None
            else (self.ctx.user.facility_id if self.ctx.user is not None and self.p.own_facility else None)
        )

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
        self.card(
            "risk",
            f"{self.mname(m)} · {self.fname(f)}",
            [
                field(phrase(self.lang, "c_level"), self.lvl(r["level"])),
                field(phrase(self.lang, "c_on_hand"), f"{num(r['on_hand'])} {r['unit_word']}"),
                field(phrase(self.lang, "c_cover"), num(r["days_of_cover"])),
                field(phrase(self.lang, "c_p7"), r["p_stockout_7d_pct"]),
                field(phrase(self.lang, "c_date"), r["stockout_date_p50"] or "-"),
            ],
            f"/medicine/{f['id']}/{m['id']}",
        )

    def proposal_card(self, x: dict[str, Any]) -> None:
        self.card(
            "proposal",
            f"{self.mname(x['medicine'])}: {self.fname(x['from_facility'])} → {self.fname(x['to_facility'])}",
            [
                field(phrase(self.lang, "c_qty"), f"{num(x['qty'])} {x['unit_word']}"),
                field(phrase(self.lang, "c_status"), self.status_word(x["status"])),
                field(phrase(self.lang, "c_receiver"), self.lvl(x["receiver_level"])),
                field(phrase(self.lang, "c_dist"), num(x["distance_km"])),
                field(phrase(self.lang, "c_checks"), self.yn(x["all_checks_passed"])),
            ],
            f"/redistribution?proposal={x['proposal_id']}",
        )


# ------------------------------------------------------------------ handlers


def _single_medicine(a: Answer) -> int | None:
    """The one medicine the question is about, or None after asking a clarifying question."""
    p = a.p
    if p.medicines:
        return p.medicines[0].ids[0]
    if p.ambiguous:
        m = p.ambiguous[0]
        # the candidate names come from a tool call too (never from the parser's own memory)
        out = tools.call(a.ctx, "search_medicine", medicine_ids=list(m.ids))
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
    out = tools.call(a.ctx, "get_risk", limit=3)
    for r in out.get("items", [])[:3]:
        med, fac = r["medicine"]["name"], r["facility"]["name"]
        if key == "s_why":
            a.suggest("s_why", med=med, fac=fac, level=a.lvl(r["level"]))
        elif a.ctx.scope is not None:
            a.suggest("s_where_me", med=med)
        else:
            a.suggest("s_where", fac=fac, med=med)


def handle_clinical(a: Answer) -> None:
    """Clinical question: the refusal sentence, then supply-only follow-ups for a named medicine."""
    a.say("clinical")
    for m in a.p.medicines[:1]:
        name = a.cat.medicine_ref(m.ids[0])["name"]
        a.suggest("s_where_me", med=name)
        a.suggest("s_props", med=name)
    a.suggest("s_crit")


def handle_help(a: Answer) -> None:
    """Help: what the copilot can answer, with four suggested questions."""
    a.say("help")
    for k in ("s_crit", "s_brief", "s_expiry", "s_proc"):
        a.suggest(k)


def _where(a: Answer, fid: int | None, mid: int | None = None) -> str:
    s = ""
    if fid is not None:
        s += phrase(a.lang, "where_at", fac=a.fname(a.ctx.fac(fid)))
    if mid is not None:
        s += phrase(a.lang, "where_for", med=a.mname(a.ctx.med(mid)))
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
    out = tools.call(
        ctx,
        "get_risk",
        facility_id=fid,
        medicine_id=mids[0] if mids else None,
        level=p.level,
        horizon_days=p.horizon_days if not p.level else None,
    )
    if a.scope_denied(out):
        return
    eff_fid = ctx.scope if ctx.scope is not None else fid
    if eff_fid is not None and mids:
        _risk_pair(a, eff_fid, mids[0], out)
        return
    if out.get("window_days"):
        what = phrase(a.lang, "risk_what_window", w=out["window_days"])
    elif p.level:
        what = phrase(a.lang, "risk_what_level", level=a.lvl(p.level))
    else:
        what = phrase(a.lang, "risk_what_default")
    where = _where(a, eff_fid, mids[0] if mids else None)
    items = out.get("items", [])
    if not items:
        a.say("risk_none", what=what, where=where)
    else:
        top = "; ".join(
            phrase(
                a.lang,
                "risk_item",
                med=r["medicine"]["name"],
                fac=r["facility"]["name"],
                level=a.lvl(r["level"]),
                p7=r["p_stockout_7d_pct"],
                w7="7",
            )
            for r in items[:3]
        )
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
    out = out or tools.call(ctx, "get_risk", facility_id=fid, medicine_id=mid)
    if a.scope_denied(out):
        return
    items = out.get("items", [])
    fac, med = ctx.fac(fid), ctx.med(mid)
    if not items:
        a.say("risk_pair_none", med=a.mname(med), fac=a.fname(fac))
        return
    r = items[0]
    a.say(
        "risk_pair",
        med=a.mname(med),
        fac=a.fname(fac),
        level=a.lvl(r["level"]),
        on_hand=num(r["on_hand"]),
        unit=r["unit_word"],
        daily=num(r["daily_p50"]),
        cover=num(r["days_of_cover"]),
        p7=r["p_stockout_7d_pct"],
        w7="7",
    )
    if r["stockout_date_p50"]:
        a.say("risk_pair_date", date=r["stockout_date_p50"])
    a.risk_card(r)
    props = tools.call(ctx, "list_proposals", medicine_id=mid, to_facility_id=fid)
    for x in props.get("items", [])[:1]:
        a.say(
            "incoming",
            qty=num(x["qty"]),
            unit=x["unit_word"],
            src=a.fname(x["from_facility"]),
            status=a.status_word(x["status"]),
        )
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
    need = tools.call(ctx, "get_risk", facility_id=near, medicine_id=mid)
    for r in need.get("items", [])[:1]:
        a.say(
            "avail_need",
            fac=a.fname(ctx.fac(near)),
            level=a.lvl(r["level"]),
            med=a.mname(med),
            p7=r["p_stockout_7d_pct"],
            w7="7",
        )
        a.risk_card(r)


def _say_proposal(a: Answer, mid: int, near: int, from_ids: list[int]) -> None:
    """The latest transfer proposal of the medicine to the receiver (from the named donor, if any)."""
    props = tools.call(
        a.ctx,
        "list_proposals",
        medicine_id=mid,
        to_facility_id=near,
        from_facility_id=from_ids[0] if from_ids else None,
    )
    if props.get("items"):
        x = props["items"][0]
        a.say(
            "avail_proposed",
            qty=num(x["qty"]),
            unit=x["unit_word"],
            src=a.fname(x["from_facility"]),
            status=a.status_word(x["status"]),
        )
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
    out = tools.call(ctx, "nearest_availability", medicine_id=mid, near_facility_id=near)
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
            dist = phrase(a.lang, "avail_dist", km=num(x["distance_km"]), min=num(x["travel_minutes"]))
            if x.get("route_available") is False:
                dist += phrase(a.lang, "avail_closed")
        srcs.append(
            phrase(
                a.lang,
                "avail_source",
                fac=x["facility"]["name"],
                units=num(x["shareable_units"]),
                unit=out["unit_word"],
                dist=dist,
            )
        )
        fields = [
            field(phrase(a.lang, "c_share"), f"{num(x['shareable_units'])} {out['unit_word']}"),
            field(phrase(a.lang, "c_dist"), num(x["distance_km"])),
            field(phrase(a.lang, "c_time"), num(x["travel_minutes"])),
            field(phrase(a.lang, "c_route"), a.yn(x["route_available"])),
            field(phrase(a.lang, "c_exp"), x["earliest_expiry"] or "-"),
        ]
        if med and med["cold_chain"]:
            fields.append(field(phrase(a.lang, "c_cold"), a.yn(x["cold_chain_ok"])))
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
    _say_proposal(a, mid, near, from_ids)
    a.suggest("s_props", med=a.mname(med))


def handle_proposals(a: Answer) -> None:
    """Transfer-proposals answer for the named medicine and facilities, with proposal cards."""
    p, ctx = a.p, a.ctx
    mid = p.medicine_ids()[0] if p.medicines else None
    frm = p.facility_ids("from")
    to = p.facility_ids("to")
    other = [m.ids[0] for m in p.facilities if m.role is None]
    args: dict[str, Any] = {
        "medicine_id": mid,
        "status": list(p.statuses) if p.statuses else None,
        "proposal_id": p.ids.get("proposal"),
    }
    if frm:
        args["from_facility_id"] = frm[0]
    if to:
        args["to_facility_id"] = to[0]
    if other:
        args["facility_id"] = other[0]
    out = tools.call(ctx, "list_proposals", **args)
    if a.scope_denied(out):
        return
    status = " / ".join(a.status_word(s) for s in p.statuses) if p.statuses else phrase(a.lang, "status_open")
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
    lvl = phrase(a.lang, "prop_lvl", level=a.lvl(x["receiver_level"])) if x["receiver_level"] else ""
    item = phrase(
        a.lang,
        "prop_item",
        qty=num(x["qty"]),
        unit=x["unit_word"],
        med=a.mname(x["medicine"]),
        src=a.fname(x["from_facility"]),
        dst=a.fname(x["to_facility"]),
        lvl=lvl,
    )
    a.say("prop_list", n=fmt_int(out["total"]), status=status, filters=filt, top=phrase(a.lang, "prop_top", item=item))
    for x in items[:5]:
        a.proposal_card(x)
    a.suggest(
        "s_why",
        med=a.mname(items[0]["medicine"]),
        fac=a.fname(items[0]["to_facility"]),
        level=a.lvl(items[0]["receiver_level"] or "HIGH"),
    )


def handle_expiry(a: Answer) -> None:
    """Expiry answer: batches at risk of expiring at the named (or the user's own) facility."""
    p, ctx = a.p, a.ctx
    fid = p.facility_ids()[0] if p.facilities else a.own_fid()
    mid = p.medicine_ids()[0] if p.medicines else None
    out = tools.call(ctx, "expiry_at_risk", facility_id=fid, horizon_days=p.horizon_days or 30, medicine_id=mid)
    if a.scope_denied(out):
        return
    eff = ctx.scope if ctx.scope is not None else fid
    where = phrase(a.lang, "where_at", fac=a.fname(ctx.fac(eff))) if eff is not None else ""
    items = out.get("items", [])
    if not items:
        a.say("expiry_none", where=where, h=num(out["horizon_days"]))
        a.suggest("s_expiry")
        return
    e = items[0]
    a.say(
        "expiry_list",
        n=fmt_int(out["total"]),
        where=where,
        h=num(out["horizon_days"]),
        units=num(out["units_at_risk"]),
        value=out["value_at_risk"],
        med=a.mname(e["medicine"]),
        fac=a.fname(e["facility"]),
        u1=num(e["units_at_risk"]),
        unit=e["unit_word"],
        date=e["expiry_date"],
    )
    for e in items[:5]:
        a.card(
            "expiry",
            f"{a.mname(e['medicine'])} · {a.fname(e['facility'])}",
            [
                field(phrase(a.lang, "c_units_risk"), f"{num(e['units_at_risk'])} {e['unit_word']}"),
                field(phrase(a.lang, "c_value"), e["value_at_risk"]),
                field(phrase(a.lang, "c_expires"), e["expiry_date"]),
                field(phrase(a.lang, "c_action"), e["action"]),
            ],
            f"/expiry?medicine_id={e['medicine']['id']}",
        )
    a.suggest("s_props", med=a.mname(items[0]["medicine"]))


def handle_procurement(a: Answer) -> None:
    """Procurement answer: purchase suggestions against the named (or default) budget."""
    p, ctx = a.p, a.ctx
    fid = p.facility_ids()[0] if p.facilities else None
    out = tools.call(ctx, "procurement_summary", budget_inr=p.budget_inr, facility_id=fid)
    if a.scope_denied(out):
        return
    eff = ctx.scope if ctx.scope is not None else fid
    where = ""
    if eff is not None:
        where = (
            (" " + phrase(a.lang, "where_for", med=a.fname(ctx.fac(eff))).strip())
            if a.lang == "en"
            else phrase(a.lang, "where_for", med=a.fname(ctx.fac(eff)))
        )
    if not out.get("total"):
        a.say("proc_none", where=where)
        return
    a.say(
        "proc",
        where=where,
        budget=out["budget"],
        n=fmt_int(out["total"]),
        required=out["total_required"],
        funded=out["funded"],
        unfunded=out["unfunded"],
        nu=fmt_int(out["n_unfunded"]),
    )
    items = out.get("items", [])
    if items:
        x = items[0]
        a.say(
            "proc_top",
            qty=num(x["qty"]),
            unit=x["unit_word"],
            med=a.mname(x["medicine"]),
            fac=a.fname(x["facility"]),
            value=x["value"],
        )
    a.card(
        "procurement",
        phrase(a.lang, "c_items"),
        [
            field(phrase(a.lang, "c_budget"), out["budget"]),
            field(phrase(a.lang, "c_required"), out["total_required"]),
            field(phrase(a.lang, "c_funded"), out["funded"]),
            field(phrase(a.lang, "c_unfunded"), out["unfunded"]),
            field(phrase(a.lang, "c_items"), fmt_int(out["total"])),
        ],
        "/procurement",
    )
    for x in items[:3]:
        a.card(
            "procurement",
            f"{a.mname(x['medicine'])} · {a.fname(x['facility'])}",
            [
                field(phrase(a.lang, "c_qty"), f"{num(x['qty'])} {x['unit_word']}"),
                field(phrase(a.lang, "c_packs"), num(x["packs"])),
                field(phrase(a.lang, "c_value"), x["value"]),
                field(phrase(a.lang, "c_priority"), num(x["priority"])),
                field(phrase(a.lang, "c_funded"), a.yn(x["budget_ok"])),
            ],
            "/procurement",
        )
    a.suggest("s_expiry")


_ACTION_LINKS = {"OPEN_PROCUREMENT": "/procurement", "OPEN_EXPIRY": "/expiry"}


def handle_briefing(a: Answer) -> None:
    """Briefing answer: the district briefing, or a facility summary for roles without briefing access."""
    ctx = a.ctx
    out = tools.call(ctx, "district_briefing")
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
        a.card(
            "briefing",
            i["title"],
            [
                field(phrase(a.lang, "c_severity"), a.lvl(i["severity"])),
                field(phrase(a.lang, "c_action"), act.get("label") or "-"),
            ],
            link,
        )
    a.suggest("s_crit")
    a.suggest("s_expiry")


def _facility_summary(a: Answer) -> None:
    ctx = a.ctx
    fid = ctx.scope
    risks = tools.call(ctx, "get_risk", facility_id=fid)
    exp = tools.call(ctx, "expiry_at_risk", facility_id=fid, horizon_days=30)
    props = tools.call(ctx, "list_proposals", facility_id=fid, status=["PROPOSED"])
    a.say(
        "fac_summary",
        fac=a.fname(ctx.fac(fid)),
        nr=fmt_int(risks.get("total", 0)),
        ne=fmt_int(exp.get("total", 0)),
        h=num(exp.get("horizon_days", 30)),
        value=exp.get("value_at_risk", "-"),
        np=fmt_int(props.get("total", 0)),
    )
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
            out = tools.call(
                ctx,
                "list_proposals",
                medicine_id=mid,
                from_facility_id=frm[0] if frm else None,
                to_facility_id=to[0] if to else None,
            )
        else:
            out = tools.call(ctx, "list_proposals", medicine_id=mid, facility_id=fid)
        if not a.scope_denied(out) and out.get("items"):
            x = out["items"][0]
            return "proposal", x["proposal_id"], f"/redistribution?proposal={x['proposal_id']}"
        return None
    if p.scores.get("expiry", 0) > 0:
        out = tools.call(ctx, "expiry_at_risk", facility_id=fid, medicine_id=mid, horizon_days=365)
        if not a.scope_denied(out) and out.get("items"):
            return "expiry", out["items"][0]["expiry_id"], f"/expiry?medicine_id={mid}"
        return None
    out = tools.call(ctx, "get_risk", facility_id=fid, medicine_id=mid, limit=1)
    if not a.scope_denied(out) and out.get("items"):
        r = out["items"][0]
        return "risk", r["risk_id"], f"/medicine/{r['facility']['id']}/{r['medicine']['id']}"
    return None


def handle_explain(a: Answer) -> None:
    """Explain answer: locate the subject (proposal, risk or expiry) and return its explanation."""
    p, ctx = a.p, a.ctx
    subject: tuple[str, int, str] | None = None
    for kind in ("proposal", "risk", "expiry"):
        if kind in p.ids:
            link = (
                f"/redistribution?proposal={p.ids[kind]}"
                if kind == "proposal"
                else ("/expiry" if kind == "expiry" else "/")
            )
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
    out = tools.call(ctx, "explain", subject_type=subject[0], subject_id=subject[1])
    if not out.get("found"):
        a.say("explain_none")
        _suggest_from_risks(a, "s_why")
        return
    a.parts.append(out["text"])
    fields = [field(d["label"], d["value"]) for d in out.get("drivers", []) if d.get("label")][:5]
    a.card(subject[0], out.get("headline") or subject[0], fields, subject[2])
    a.suggest("s_crit")


def handle_search(a: Answer) -> None:
    """Medicine search answer: catalogue matches for the medicines named in the question."""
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
    out = tools.call(ctx, "search_medicine", **args)
    items = out.get("items", [])
    if not items:
        a.say("search_none")
        return
    lst = "; ".join(
        phrase(
            a.lang,
            "search_item",
            med=x["medicine"]["name"],
            ved=x["ved"],
            cold=phrase(a.lang, "cold") if x["cold_chain"] else "",
        )
        for x in items[:6]
    )
    a.say("search", n=fmt_int(out["total"]), list=lst)
    for x in items[:4]:
        a.card(
            "risk",
            x["medicine"]["name"],
            [
                field(phrase(a.lang, "c_code"), x["code"]),
                field(phrase(a.lang, "c_form"), x["dosage_form"]),
                field(phrase(a.lang, "c_ved"), x["ved"]),
                field(phrase(a.lang, "c_cold"), a.yn(x["cold_chain"])),
                field(phrase(a.lang, "c_group"), x["therapeutic_group"]),
            ],
            f"/availability?medicine={x['medicine']['id']}",
        )
    name = items[0]["medicine"]["name"]
    if ctx.scope is not None:
        a.suggest("s_where_me", med=name)
    a.suggest("s_props", med=name)


HANDLERS = {
    "clinical": handle_clinical,
    "help": handle_help,
    "risk": handle_risk,
    "availability": handle_availability,
    "proposals": handle_proposals,
    "expiry": handle_expiry,
    "procurement": handle_procurement,
    "briefing": handle_briefing,
    "explain": handle_explain,
    "search_medicine": handle_search,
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
        return phrase(a.lang, "s_where", fac=fac, med=med) if fac else phrase(a.lang, "s_where_me", med=med)
    if intent == "risk":
        if med and fac:
            return phrase(a.lang, "s_risk_med", med=med, fac=fac)
        return phrase(a.lang, "s_risk_fac", fac=fac) if fac else phrase(a.lang, "s_crit")
    if intent == "proposals" and med:
        return phrase(a.lang, "s_props", med=med)
    return {
        "expiry": phrase(a.lang, "s_expiry"),
        "procurement": phrase(a.lang, "s_proc"),
        "briefing": phrase(a.lang, "s_brief"),
    }.get(intent)


def answer(ctx: ToolContext, p: Parse, cat: Catalogue) -> Answer:
    """Build the rules answer: run the handler of the parsed intent; on a close call, suggest the other reading."""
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
