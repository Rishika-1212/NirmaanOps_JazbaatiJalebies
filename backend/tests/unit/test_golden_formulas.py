"""Exact numbers the product promises. If one of these changes, a formula changed."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.domain import (
    brief,
    cash,
    curing,
    engineering,
    handshake,
    interlock,
    pricing,
    reliability,
    risk,
    units,
    workforce,
)
from app.domain import inventory as inv
from app.domain.common import ClarificationNeeded, DomainError, dec

M20 = engineering.Spec("s1", "ORG", "o", "M20", 1, "APPROVED", D("403.2"))
SLAB = engineering.Slab(D(200), D(125))
DAY = date(2026, 12, 24)


def test_units():
    assert units.to_base(D(40), "kg", "kg").value == 40
    assert units.to_base(D(40), "kg", "kg", pack_size=D(50)).value == 40
    assert units.to_base(D(10), "bags", "kg", pack_size=D(40)).value == 400
    with pytest.raises(ClarificationNeeded, match="How many kg are in one bag"):
        units.to_base(D(10), "bags", "kg")
    assert units.to_base(D(1), "brass", "m3").value == D("2.8317")
    assert units.to_base(D(1), "brass", "m2").value == D("9.2903")
    assert units.to_base(D(1), "sq ft", "m2").value == D("0.092903")
    with pytest.raises(ClarificationNeeded):
        units.to_base(D(1), "brass", "kg")
    assert units.rebar_weight_kg(units.RebarSpec(D(12), D(12))).value.quantize(D("0.01")) == D(
        "10.65"
    )
    with pytest.raises(TypeError):
        dec(0.1)  # type: ignore[arg-type]


def test_m20_slab():
    e = engineering.expected_cement(SLAB, M20)
    assert (e.volume_m3, e.cement_kg, e.bags) == (D("2.3226"), D("936.5"), D("18.73"))
    assert (e.band_low_kg, e.band_high_kg) == (D("983.3"), D("1030.1"))
    v = engineering.compare(e, D(1450))
    assert v.status == "ABOVE_EXPECTED"
    assert (v.difference_kg, v.difference_pct) == (D("419.9"), D("40.8"))
    assert engineering.compare(e, D(1000)).status == "WITHIN_EXPECTED"
    low = engineering.compare(e, D(800))
    assert low.status == "BELOW_EXPECTED" and low.difference_kg < 0


def test_beam_allowance_and_multi_task_sum():
    beam = engineering.expected_cement(engineering.Slab(D(200), D(125), D(10)), M20)
    assert beam.volume_m3 == D("2.5548")
    one = engineering.expected_cement(SLAB, M20)
    both = engineering.combine([one, one])
    assert both.cement_kg == D("1873.0")
    assert engineering.compare(both, D(1950)).status == "WITHIN_EXPECTED"
    assert engineering.compare(one, D(1950)).status == "ABOVE_EXPECTED"


def test_spec_hierarchy_and_pinning():
    task = engineering.Spec("s2", "TASK", "t", "M25", 1, "APPROVED", D(430))
    draft = engineering.Spec("s3", "TASK", "t", "M25", 2, "DRAFT", D(450))
    old = engineering.Spec("s0", "ORG", "o", "M20", 0, "SUPERSEDED", D(400))
    scopes = {"TASK": "t", "ORG": "o"}
    assert engineering.choose_spec([M20, task, draft], scopes) is task
    assert engineering.choose_spec([M20, task, old], scopes, pinned_id="s0") is old
    with pytest.raises(DomainError):
        engineering.choose_spec([draft], scopes)
    with pytest.raises(DomainError):
        engineering.choose_spec([draft], scopes, pinned_id="s3")


def test_wages():
    w = workforce.wage(D(6), D(800), D(4), D("2.0"), D(500))
    assert (w.labour_cost, w.net_payable) == (D("5600.00"), D("5100.00"))
    assert workforce.wage(D(6), D(800), D(4), D("1.0")).labour_cost == D("5200.00")
    with pytest.raises(DomainError):
        workforce.wage(D(1), D(800), ot_multiplier=D("2.5"))
    with pytest.raises(DomainError):
        workforce.check_skill_counts(10, {"mason": 4, "helper": 5})
    days = {DAY - timedelta(days=i) for i in range(7)}
    assert workforce.fatigue(days, DAY, D(8)).reasons == ("MORE_THAN_6_DAYS_IN_A_ROW",)
    assert workforce.fatigue(days - {DAY - timedelta(days=6)}, DAY, D(12)).reasons == ()
    assert workforce.fatigue({DAY}, DAY, D("12.5")).reasons == ("MORE_THAN_12_HOURS",)
    assert workforce.productivity(D(136), D(100), D(1), 3).flagged
    assert not workforce.productivity(D(135), D(100), D(1), 3).flagged
    assert not workforce.productivity(D(200), D(100), D(1), 2).flagged


def _points(vendor, *rates):
    return [pricing.PricePoint(vendor, D(r), DAY - timedelta(days=i)) for i, r in enumerate(rates)]


def test_price_baseline_order_and_tiers():
    own, other = _points("a", 400, 399, 402, 398, 401), _points("b", 500, 500, 500, 500, 500)
    assert pricing.baseline(own + other, "a", DAY, D(390)).source == "contracted"
    assert pricing.baseline(own + other, "a", DAY).rate == 400
    assert pricing.baseline(own[:2] + other, "a", DAY).source == "all_vendor_30d_median"
    assert pricing.baseline(own[:4], "a", DAY).source == "not enough history"
    old = [pricing.PricePoint("a", D(400), DAY - timedelta(days=31))] * 9
    assert pricing.baseline(old, "a", DAY).rate is None
    assert pricing.check_price(D(420), own, "a", DAY).severity == "INFO"  # exactly 5%, outlier
    assert pricing.check_price(D(421), own, "a", DAY).severity == "REVIEW"
    flat = _points("a", 400, 400, 400, 400, 400)
    assert pricing.check_price(D(410), flat, "a", DAY).severity is None  # MAD is zero
    assert not pricing.isolation_forest_allowed(29) and pricing.isolation_forest_allowed(30)
    assert pricing.ex_gst(D(118), D(18), inclusive=True) == 100


def _bill(id_, total, no="INV-1", days=0, hours=0, sha=None, vendor="v"):
    return pricing.BillFacts(id_, vendor, "s", no, DAY - timedelta(days=days), D(total),
                             datetime(2026, 12, 24, 10, tzinfo=UTC) - timedelta(hours=hours), sha)


def test_duplicate_bills():
    def kinds(bill, *others):
        return [f.kind for f in pricing.find_duplicates(bill, others, D(50000))]

    assert kinds(_bill(1, 100, sha="x"), _bill(2, 9, "B", sha="x", vendor="z")) == ["SAME_FILE"]
    assert kinds(_bill(1, 100, "INV-001/24"), _bill(2, 900, "inv 1/24", 20, 480)) == [
        "SAME_INVOICE"]
    assert kinds(_bill(1, 100, "INV 1/24"), _bill(2, 900, "INV 12/4", 20, 480)) == []
    assert kinds(_bill(1, 10000, "A"), _bill(2, 10100, "B", 3, 72)) == ["SIMILAR_BILL"]
    assert kinds(_bill(1, 10000, "A"), _bill(2, 10102, "B", 3, 72)) == []
    assert kinds(_bill(1, 10000, "A"), _bill(2, 10000, "B", 4, 96)) == []
    assert kinds(_bill(1, 30000, "A"), _bill(2, 25000, "B", 9, 23)) == ["SPLIT_BILL"]
    assert kinds(_bill(1, 30000, "A"), _bill(2, 25000, "B", 9, 25)) == []


def test_gst_split_is_exact():
    s = pricing.split_gst(D("100.01"), "27", "27")
    assert s.cgst + s.sgst == D("100.01") and s.igst == 0
    assert pricing.split_gst(D(100), "24", "27").igst == 100


def test_payroll_dates_follow_settings():
    assert cash.next_payroll_date("WEEKLY", 6, DAY) == date(2026, 12, 26)
    assert cash.next_payroll_date("WEEKLY", 4, DAY) == DAY
    assert cash.next_payroll_date("MONTHLY", 31, date(2027, 2, 1)) == date(2027, 2, 28)
    assert cash.next_payroll_date("MONTHLY", 7, DAY) == date(2027, 1, 7)
    two = cash.payroll_dates("FORTNIGHTLY", 6, DAY, DAY + timedelta(days=30), date(2026, 12, 19))
    assert two == [date(2027, 1, 2), date(2027, 1, 16)]


def test_ra_bill_keeps_gst_apart():
    r = cash.split_ra_bill(D(1000000), D(18), DAY, retention_pct=D(5), tds_pct=D(2))
    assert (r.net_ra, r.output_gst_payable) == (D("930000.00"), D("180000.00"))
    assert r.gst_due_on == date(2027, 1, 20)


def test_runway_ignores_expected_money():
    out = [cash.Outflow("p", "Wages", D(80000), DAY + timedelta(days=2))]
    expected = [cash.Funding("f", D(100000), "EXPECTED", DAY + timedelta(days=1))]
    r = cash.runway(D(50000), expected, out, DAY)
    assert (r.first_shortfall_on, r.shortfall) == (DAY + timedelta(days=2), D(30000))
    assert r.shortfall_if_expected_arrives == 0 and r.expected_not_counted == 100000
    sure = [cash.Funding("f", D(100000), "VERIFIED", DAY + timedelta(days=1))]
    assert cash.runway(D(50000), sure, out, DAY).first_shortfall_on is None


def test_obligation_ranking():
    def item(id_, amount, **kw):
        return cash.Obligation(id_, "VENDOR_BILL", id_, D(amount), DAY, **kw)

    ranked = cash.rank_obligations(
        [item("petty", 1999), item("big", 900000),
         item("cement", 50000, credit_stop=True, blocked_tasks=3, blocked_sites=1)],
        DAY, petty_cash_threshold=D(2000), partial_pay_pct=D(50),
    )
    assert [r.obligation.id for r in ranked] == ["cement", "big"]
    assert ranked[0].suggested_partial == D("25000.00") and ranked[1].suggested_partial is None


def test_curing():
    c = curing.curing(DAY, 7, DAY + timedelta(days=9), approved_extension_days=2, rain_days=5)
    assert c.cure_until == date(2027, 1, 2) and c.complete
    assert c.message == "Curing complete. Formwork removal needs the engineer's approval."
    assert curing.curing(DAY, 7, DAY + timedelta(days=6), rain_days=3).days_left == 1


def test_reliability():
    drop = reliability.Drop(D(100), D(90), DAY, DAY)
    assert reliability.reliability([drop] * 4).status == "not enough history"
    assert reliability.reliability([drop] * 5).fill_pct == D("90.0")
    assert reliability.landed_rate(D(400), D(100), D(80), D(1000), D(600))[0] == D("520.00")


def test_risk_priority():
    def s(kind, severity):
        return risk.Signal(kind, severity, "k")

    assert risk.priority([s("PRICE", "HIGH")]) == "HIGH"
    assert risk.priority([s("PRICE", "INFO"), s("QTY", "INFO")]) == "HIGH"
    assert risk.priority([s("PRICE", "REVIEW")] * 3) == "MEDIUM"
    assert risk.priority([s("PRICE", "INFO")]) == "LOW"


def test_handshake():
    now = datetime(2026, 12, 24, tzinfo=UTC)
    state = handshake.Handshake(b"good", now + handshake.TTL)
    assert handshake.verify(state, b"good", now + timedelta(minutes=10))[1] == "EXPIRED"
    done, result = handshake.verify(state, b"good", now)
    assert result == "OK" and handshake.verify(done, b"good", now)[1] == "ALREADY_USED"
    for expected in ["WRONG_CODE"] * 4 + ["BLOCKED"]:
        state, result = handshake.verify(state, b"bad", now)
        assert result == expected
    assert handshake.verify(state, b"good", now)[1] == "BLOCKED"


def test_brief_is_short_and_traced():
    facts = {"cash_short_on": DAY, "cash_shortfall": D("30000.00"), "high_risk_cases": 2,
             "pending_actions": 4, "low_stock": 3, "tasks_today": 5, "workers_present": 41,
             "attendance_date": DAY, "deliveries_due": 1, "curing_active": 2}
    for language in ("en", "hi", "mr"):
        made = brief.build_brief(facts, language)
        assert len(made.text.split()) <= 110 and "30000.00" in made.text
    assert "0" not in brief.build_brief({"tasks_today": 0}).text
    with pytest.raises(DomainError):
        brief.check_numbers("7 tasks", {"tasks_today": 5})


def test_count_split_must_be_exact():
    inv.check_variance_split(D("-10.5"), {"WASTAGE": D("-4.25"), "UNRECORDED_ISSUE": D("-6.25")})
    with pytest.raises(DomainError):
        inv.check_variance_split(D(-10), {"WASTAGE": D("-9.99")})


def test_interlock_funnel():
    here = interlock.Place(D("18.5204"), D("73.8567"), "west")
    far = interlock.Place(D("19.0760"), D("72.8777"), "mumbai")

    def who(id_, *skills, place=here, booked=()):
        return interlock.Candidate(id_, id_, frozenset(skills), place, frozenset(booked))

    people = [who("a", "mason"), who("b", "mason", "carpenter"), who("c", "helper"),
              who("d", "mason", booked=["FULL"]), who("e", "mason", place=far),
              who("f", "mason", place=interlock.Place(zone="west"), booked=["PM"])]
    need = interlock.MaterialNeed("m", "Cement", D(500), D(800), D(300), D(400), DAY)
    request = interlock.Request(DAY, "AM", {"mason": 2, "carpenter": 1}, here, materials=[need])
    d = interlock.decide(request, people)
    assert d.feasible and set(d.selected) == {"a", "b", "f"}
    funnel = d.assignment_explanation["funnel"]
    assert [(s["stage"], s["after"]) for s in funnel[:3]] == [
        ("skill", 5), ("availability", 4), ("travel", 3)]
    late = interlock.MaterialNeed("m", "Cement", D(500), D(800), D(300), D(400),
                                  DAY + timedelta(days=1))
    tool = interlock.EquipmentNeed("mixer", 1, 1)
    blocked = interlock.decide(
        interlock.Request(DAY, "AM", {"mason": 1}, here, materials=[late], equipment=[tool]), people
    )
    assert [b["check"] for b in blocked.blockers] == ["material", "equipment"]
    assert blocked.blockers[0]["short_by"] == "200"
