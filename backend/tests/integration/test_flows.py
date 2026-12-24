"""End-to-end flows through the HTTP API."""

import hashlib
import hmac
import io
import json
import uuid

import pytest
from openpyxl import Workbook
from PIL import Image, ImageDraw

from app.application import jobs
from tests.integration.conftest import API, days, today


def run(world, job, *args):
    """Run a background job against the same application."""
    app = world.client.app.state.application
    return world.client.portal.call(lambda: getattr(jobs, job)(app, world.org_id, *args))


def picture(seed: int) -> bytes:
    image = Image.new("RGB", (256, 256), "white")
    draw = ImageDraw.Draw(image)
    for i in range(12):
        x, y = (seed * 37 + i * 53) % 200, (seed * 91 + i * 29) % 200
        draw.rectangle([x, y, x + 60, y + 40], fill=(i * 20, seed * 40 % 255, 120))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def upload(world, content, who="owner", mime="image/png", kind="PHOTO"):
    made = world.ok("POST", "/media/uploads", {"kind": kind, "mime": mime, "size": len(content)},
                    who=who)
    put = world.client.put(made["upload_url"], content=content, headers=made["headers"])
    assert put.status_code == 204, put.text
    return made["media_id"]


def test_buy_receive_bill_approve_export(world):
    site, cement, vendor = world.site(), world.cement(), world.vendor()
    world.add_user("store", "STOREKEEPER", site)
    world.add_user("accounts", "ACCOUNTANT")
    po = world.ok("POST", "/purchase-orders", {
        "site_id": site, "vendor_id": vendor, "eta": days(1),
        "lines": [{"material_id": cement, "qty": "100", "unit": "bag", "rate": "400"}]})
    assert po["lines"][0]["qty"] == "5000.000" and po["lines"][0]["rate"] == "8.00"
    assert "rate" not in world.ok("GET", f"/purchase-orders/{po['id']}", who="store")["lines"][0]

    receipt = world.ok("POST", "/receipts", {
        "site_id": site, "po_id": po["id"],
        "lines": [{"material_id": cement, "qty": "100", "unit": "bags"}]}, who="store")
    assert world.stock(site, cement) == ("5000", "0", "0")
    world.fails("SELF_APPROVAL_NOT_ALLOWED", "POST", f"/receipts/{receipt['id']}/verify",
                who="store")
    world.ok("POST", f"/receipts/{receipt['id']}/verify")
    assert world.stock(site, cement) == ("5000", "5000", "0")
    assert world.ok("GET", f"/purchase-orders/{po['id']}")["status"] == "RECEIVED"

    bill = {"site_id": site, "vendor_id": vendor, "po_id": po["id"], "invoice_no": "INV-1",
            "invoice_date": days(0), "gst_amount": "7200.00",
            "lines": [{"material_id": cement, "qty": "100", "unit": "bag", "rate": "400"}]}
    world.fails("FORBIDDEN", "POST", "/bills", bill, who="store")
    made = world.ok("POST", "/bills", bill, who="accounts")
    assert (made["subtotal"], made["cgst"], made["sgst"], made["total"]) == (
        "40000.00", "3600.00", "3600.00", "47200.00")
    again = world.ok("POST", "/bills", {**bill, "invoice_no": "inv 1"}, who="accounts")
    detail = world.ok("GET", f"/bills/{again['id']}")
    assert {x["type"] for x in detail["signals"]} == {"SAME_INVOICE", "BILLED_OVER_RECEIVED"}
    case = next(c for c in world.ok("GET", "/risk-cases")["items"] if again["id"] in
                c["correlation_key"])
    assert case["priority"] == "HIGH"
    world.ok("POST", f"/bills/{again['id']}/reject", {"note": "Entered twice"})

    world.fails("SELF_APPROVAL_NOT_ALLOWED", "POST", f"/bills/{made['id']}/approve", {},
                who="accounts")
    world.ok("POST", f"/bills/{made['id']}/approve", {})
    due = world.ok("GET", "/payment-obligations")["items"]
    assert [(d["amount"], d["due_on"]) for d in due] == [("47200.00", days(30))]

    failed = world.fails("TALLY_CHECKS_FAILED", "POST", "/tally/exports",
                         {"bill_ids": [made["id"]]})
    assert {d["field"] for d in failed["details"]} == {
        "company_and_ledgers_mapped", "vendor_ledgers_mapped"}
    world.ok("PUT", "/settings/tally-map", {
        "company_name": "Org & Sons", "company_state_code": "27", "purchase_ledger": "Purchases",
        "input_cgst_ledger": "Input CGST", "input_sgst_ledger": "Input SGST",
        "input_igst_ledger": "Input IGST", "round_off_ledger": "Round Off",
        "vendor_ledgers": {vendor: "Shah Traders"}})
    export = world.ok("POST", "/tally/exports", {"bill_ids": [made["id"]]})
    world.fails("EXPORT_NOT_READY", "GET", f"/tally/exports/{export['id']}/file")
    run(world, "build_tally_xml", uuid.UUID(export["id"]))
    run(world, "build_tally_xml", uuid.UUID(export["id"]))
    xml = world.call("GET", f"/tally/exports/{export['id']}/file").text
    assert f'REMOTEID="nirmaanops-{made["id"]}"' in xml and "Org &amp; Sons" in xml
    assert "<AMOUNT>-40000.00</AMOUNT>" in xml and "<AMOUNT>47200.00</AMOUNT>" in xml
    world.fails("TALLY_CHECKS_FAILED", "POST", "/tally/exports", {"bill_ids": [made["id"]]})
    answer = b"<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><ERRORS>0</ERRORS></RESPONSE>"
    done = world.client.post(
        f"{API}/tally/exports/{export['id']}/response", files={"file": ("r.xml", answer)},
        headers={"Authorization": f"Bearer {world.token('owner')}", "Idempotency-Key": "k" * 10})
    assert done.json()["status"] == "IMPORTED", done.text
    score = world.ok("GET", f"/vendors/{vendor}/reliability")
    assert score["status"] == "not enough history"
    assert score["landed_rates"][0]["landed_rate"] == "8.00"
    world.healthy()


def test_single_owner_may_approve_and_it_is_recorded(world):
    site, cement, vendor = world.site(), world.cement(), world.vendor()
    made = world.ok("POST", "/bills", {
        "site_id": site, "vendor_id": vendor, "invoice_no": "1", "invoice_date": days(0),
        "gst_amount": "0", "lines": [{"material_id": cement, "qty": "1", "unit": "kg",
                                      "rate": "8"}]})
    assert world.ok("POST", f"/bills/{made['id']}/approve", {})["sod_override"] is True
    world.healthy()


def test_price_signal_after_history(world):
    site, cement, vendor = world.site(), world.cement(), world.vendor()

    def bill(number, rate):
        return world.ok("POST", "/bills", {
            "site_id": site, "vendor_id": vendor, "invoice_no": number, "invoice_date": days(0),
            "gst_amount": "0", "lines": [{"material_id": cement, "qty": number, "unit": "kg",
                                          "rate": rate}]})

    for n in ("100", "200", "300", "400", "500"):
        made = bill(n, "8.00")
        assert made["lines"][0]["price_check"]["source"] == "not enough history"
        world.ok("POST", f"/bills/{made['id']}/approve", {})
    high = bill("700", "8.80")
    assert high["lines"][0]["price_check"]["severity"] == "REVIEW"
    assert high["lines"][0]["price_check"]["deviation_pct"] == "10.0"
    assert run(world, "detect_price", uuid.UUID(high["id"])) == "CHECKED"
    assert len(world.ok("GET", f"/bills/{high['id']}")["signals"]) == 1  # no repeat
    assert run(world, "refresh_baselines") == 1


def test_missing_pack_size_is_asked_not_guessed(world):
    site = world.site()
    cement = world.ok("POST", "/materials", {"name": "Cement", "unit": "kg",
                                             "category": "CEMENT"})["id"]
    line = {"material_id": cement, "qty": "40", "unit": "bag"}
    error = world.fails("PACK_SIZE_MISSING", "POST", "/receipts",
                        {"site_id": site, "lines": [line]})
    assert error["speak_key"] == "error.domain.pack_size_missing"
    world.ok("POST", "/receipts", {"site_id": site, "lines": [{**line, "unit": "kg"}]})
    assert world.stock(site, cement)[0] == "40"


def test_photo_evidence_and_reuse(world):
    site, cement = world.site(), world.cement()
    world.add_user("store", "STOREKEEPER", site)
    first = upload(world, picture(1), "store")
    body = {"site_id": site, "lines": [{"material_id": cement, "qty": "100", "unit": "kg"}]}
    world.fails("UPLOAD_NOT_READY", "POST", "/receipts", {**body, "media_ids": [first]},
                who="store")
    world.ok("POST", f"/media/{first}/complete", who="store")
    done = world.ok("POST", "/receipts", {**body, "media_ids": [first]}, who="store")
    assert done["status"] == "VERIFIED" and world.stock(site, cement) == ("100", "100", "0")

    second = world.ok("POST", "/receipts", body, who="store")
    copy = upload(world, picture(1), "store")
    world.ok("POST", f"/media/{copy}/complete", who="store")
    link = world.ok("POST", "/evidence-links", {
        "media_id": copy, "entity_type": "receipt", "entity_id": second["id"]}, who="store")
    assert run(world, "match_evidence", uuid.UUID(link["id"])) == "CHECKED"
    assert [x["type"] for x in world.ok("GET", "/risk-signals")["items"]] == ["REPEATED_PHOTO"]

    another = upload(world, picture(1), "store")
    world.ok("POST", f"/media/{another}/complete", who="store")
    direct = world.ok("POST", "/receipts", {**body, "media_ids": [another]}, who="store")
    assert direct["status"] == "UNVERIFIED"
    world.sql("delete from stock_ledger where ref_id=:r", r=direct["id"])
    world.sql("update stock_balances set book = book - 100 where org_id=:o", o=world.org_id)

    third = upload(world, picture(5), "store")
    world.ok("POST", f"/media/{third}/complete", who="store")
    link = world.ok("POST", "/evidence-links", {
        "media_id": third, "entity_type": "receipt", "entity_id": second["id"]}, who="store")
    assert run(world, "match_evidence", uuid.UUID(link["id"])) == "VERIFIED"
    assert world.stock(site, cement) == ("200", "200", "0")

    url = world.ok("GET", f"/media/{first}/url")["url"]
    assert world.client.get(url).content == picture(1)
    assert world.client.get(url[:-2] + "xx").status_code == 404


def test_upload_that_lies_about_its_type_is_refused(world):
    media = upload(world, b"<html><script>alert(1)</script></html>")
    world.fails("VALIDATION_ERROR", "POST", f"/media/{media}/complete")
    world.fails("UPLOAD_NOT_FOUND", "POST", f"/media/{media}/complete")


def test_transfer_with_handshake(world):
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    a, b, cement = world.site("A", project), world.site("B", project), world.cement()
    world.add_user("sender", "STOREKEEPER", a)
    world.add_user("receiver", "STOREKEEPER", b)
    world.opening(a, cement, "500")
    move = world.ok("POST", "/transfers", {
        "from_site_id": a, "to_site_id": b, "material_id": cement, "qty": "4", "unit": "bag"},
        who="sender")
    assert world.stock(a, cement) == ("300", "300", "0")
    assert world.stock(b, cement) == ("0", "0", "200")
    shake = world.ok("POST", "/handshakes", {"purpose": "TRANSFER", "ref_id": move["id"]},
                     who="sender")
    assert shake["otp"] not in str(world.sql("select response_json from idempotency_keys"))
    path = f"/handshakes/{shake['id']}/verify"
    wrong = f"{(int(shake['otp']) + 1) % 10**6:06d}"
    world.fails("NOT_FOUND", "POST", path, {"code": shake["otp"]}, who="sender")
    assert world.ok("GET", f"/handshakes/{shake['id']}", who="sender")["status"] == "PENDING"
    world.fails("HANDSHAKE_WRONG_CODE", "POST", path, {"code": wrong}, who="receiver")
    receive = f"/transfers/{move['id']}/receive"
    world.fails("HANDSHAKE_NOT_VERIFIED", "POST", receive,
                {"qty": "150", "handshake_id": shake["id"]}, who="receiver")
    world.ok("POST", path, {"code": shake["otp"]}, who="receiver")
    world.fails("HANDSHAKE_ALREADY_USED", "POST", path, {"code": shake["otp"]}, who="receiver")
    assert world.sql("select attempts from handshakes where id=:i", i=shake["id"])[0][0] == 1
    world.ok("POST", receive, {"qty": "150", "handshake_id": shake["id"]}, who="receiver")
    assert world.stock(b, cement) == ("150", "150", "50")
    world.healthy()
    world.fails("MORE_THAN_SENT", "POST", receive, {"qty": "51"}, who="receiver")
    assert world.ok("POST", receive, {"qty": "50"}, who="receiver")["status"] == "RECEIVED"
    assert world.stock(b, cement) == ("200", "150", "0")
    world.healthy()


def test_handshake_blocks_after_five_wrong_codes(world):
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    a, b, cement = world.site("A", project), world.site("B", project), world.cement()
    world.add_user("receiver", "STOREKEEPER", b)
    world.opening(a, cement, "500")
    move = world.ok("POST", "/transfers", {"from_site_id": a, "to_site_id": b, "qty": "10",
                                           "material_id": cement, "unit": "kg"})
    shake = world.ok("POST", "/handshakes", {"purpose": "TRANSFER", "ref_id": move["id"]})
    path, wrong = f"/handshakes/{shake['id']}/verify", f"{(int(shake['otp']) + 1) % 10**6:06d}"
    world.fails("SAME_PERSON", "POST", path, {"code": shake["otp"]})
    codes = [world.call("POST", path, {"code": wrong}, who="receiver").json()["error"]["code"]
             for _ in range(5)]
    assert codes == ["HANDSHAKE_WRONG_CODE"] * 4 + ["HANDSHAKE_BLOCKED"]
    world.fails("HANDSHAKE_BLOCKED", "POST", path, {"code": shake["otp"]}, who="receiver")


def test_count_split_reversal_and_negative_stock(world):
    site, cement = world.site(), world.cement()
    world.opening(site, cement, "1000")
    issue = world.ok("POST", "/inventory/issues", {
        "site_id": site, "material_id": cement, "qty": "300", "unit": "kg"})
    world.fails("NEGATIVE_STOCK", "POST", "/inventory/issues", {
        "site_id": site, "material_id": cement, "qty": "701", "unit": "kg"})
    count = world.ok("POST", "/stock-counts", {"site_id": site, "material_id": cement,
                                               "counted": "690.5", "unit": "kg"})
    path = f"/stock-counts/{count['id']}/approve"
    world.fails("SPLIT_MISMATCH", "POST", path, {"split": {"WASTAGE": "-9"}}, who="checker")
    world.ok("POST", path, {"split": {"WASTAGE": "-4.5", "UNEXPLAINED": "-5"}}, who="checker")
    assert world.stock(site, cement) == ("690.500", "690.500", "0")
    back = f"/inventory/events/{issue['event_id']}/reverse"
    world.ok("POST", back, {"reason": "Wrong site"})
    world.fails("ALREADY_REVERSED", "POST", back, {"reason": "Again"})
    assert world.stock(site, cement) == ("990.500", "990.500", "0")
    world.healthy()


def test_cement_variance_for_shared_issue(world):
    site, cement = world.site(), world.cement()
    world.opening(site, cement, "5000")
    spec = world.ok("POST", "/specs", {"scope_type": "ORG", "grade": "M20",
                                       "cement_kg_per_m3": "403.2"})
    slab = {"area_sqft": "200", "thickness_mm": "125"}
    one, two = world.task(site, "Slab 1", **slab), world.task(site, "Slab 2", **slab)
    world.fails("NO_APPROVED_SPEC", "GET", f"/engineering/variance?task_id={one}")
    world.ok("POST", f"/specs/{spec['id']}/approve")
    world.ok("POST", "/inventory/issues", {"site_id": site, "material_id": cement,
                                           "qty": "1450", "unit": "kg", "task_ids": [one]})
    v = world.ok("GET", f"/engineering/variance?task_id={one}")
    assert (v["expected_kg"], v["expected_bags"], v["band_low_kg"], v["band_high_kg"]) == (
        "936.5", "18.73", "983.3", "1030.1")
    assert (v["difference_kg"], v["difference_pct"]) == ("419.9", "40.8")
    world.ok("POST", "/inventory/issues", {"site_id": site, "material_id": cement, "qty": "500",
                                           "unit": "kg", "task_ids": [one, two]})
    v = world.ok("GET", f"/engineering/variance?task_id={two}")
    assert v["actual_kg"] == "1950.000" and v["status"] == "WITHIN_EXPECTED"
    assert sorted(v["task_ids"]) == sorted([one, two])


def test_curing_pins_its_spec(world):
    site = world.site()
    task = world.task(site)
    first = world.ok("POST", "/specs", {"scope_type": "ORG", "grade": "M20",
                                        "cement_kg_per_m3": "400", "curing_days": 7})
    world.ok("POST", f"/specs/{first['id']}/approve")
    row = world.ok("POST", "/curing", {"task_id": task, "pour_date": days(-7)})
    assert row["message"] == "Curing complete. Formwork removal needs the engineer's approval."
    later = world.ok("POST", "/specs", {"scope_type": "ORG", "grade": "M20",
                                        "cement_kg_per_m3": "400", "curing_days": 14})
    world.ok("POST", f"/specs/{later['id']}/approve")
    assert world.ok("GET", "/curing")["items"][0]["cure_until"] == days(0)
    more = world.ok("POST", f"/curing/{row['id']}/extend", {"extra_days": 3, "reason": "Cold"})
    wet = world.ok("POST", f"/curing/{row['id']}/rain", {"rain_days": 5})
    assert more["cure_until"] == wet["cure_until"] == days(3) and not wet["complete"]


def test_attendance_wages_and_payroll(world):
    site = world.site()
    world.add_user("boss", "SUPERVISOR", site)
    asha, ravi = world.worker("Asha", site, "mason"), world.worker("Ravi", site, "helper")
    entries = [{"worker_id": asha, "ot_hours": "2"}, {"worker_id": ravi, "shift": "AM",
                                                       "hours": "4"}]
    world.fails("SKILL_COUNT_MISMATCH", "POST", "/attendance", {
        "site_id": site, "entries": entries, "by_skill": {"mason": 1}}, who="boss")
    marked = world.ok("POST", "/attendance", {"site_id": site, "entries": entries}, who="boss")
    assert marked["marked"] == 2 and "daily_rate" not in json.dumps(marked)
    world.fails("ALREADY_MARKED", "POST", "/attendance", {
        "site_id": site, "entries": [{"worker_id": ravi, "shift": "FULL"}]}, who="boss")
    world.fails("FORBIDDEN", "GET", f"/payroll/summary?from_date={days(0)}&to_date={days(0)}",
                who="boss")
    assert "daily_rate" not in json.dumps(world.ok("GET", "/workers", who="boss"))
    world.ok("POST", "/payroll/advances", {"worker_id": asha, "amount": "500",
                                           "given_on": days(-1)})
    pay = world.ok("GET", f"/payroll/summary?from_date={days(-6)}&to_date={days(0)}")
    assert (pay["labour_cost"], pay["advance_recovery"], pay["net_payable"]) == (
        "1600.00", "500.00", "1100.00")
    close = {"from_date": days(-6), "to_date": days(0), "due_on": days(1)}
    world.ok("POST", "/payroll/close", close)
    world.fails("PERIOD_CLOSED", "POST", "/payroll/close", close)
    world.fails("PERIOD_CLOSED", "POST", "/attendance", {"site_id": site, "entries": entries})
    assert world.sql("select recovered from worker_advances where org_id=:o",
                     o=world.org_id)[0][0] == 500


def test_fatigue_signal(world):
    site = world.site()
    worker = world.worker("Asha", site, "mason")
    for n in range(-6, 1):
        world.ok("POST", "/attendance", {"site_id": site, "on_date": days(n),
                                         "entries": [{"worker_id": worker}]})
    found = world.ok("GET", "/risk-signals")["items"]
    assert [f["type"] for f in found] == ["FATIGUE"] and found[0]["facts"]["days_in_a_row"] == 7


def test_assignment_funnel_and_double_booking(world):
    site = world.site(lat="18.5204", lng="73.8567")
    asha, ravi = world.worker("Asha", site, "mason"), world.worker("Ravi", site, "helper")
    task = world.task(site, gang={"mason": 1})
    query = f"/assignments/recommend?task_id={task}&on_date={days(1)}&shift="
    found = world.ok("GET", query + "AM")
    assert found["feasible"] and found["worker_ids"] == [asha]
    assert found["assignment_explanation"]["funnel"][0]["eliminated"][0]["name"] == "Ravi"
    book = {"task_id": task, "worker_ids": [asha], "on_date": days(1), "shift": "AM"}
    made = world.ok("POST", "/assignments", book)
    world.fails("WORKER_NOT_AVAILABLE", "POST", "/assignments", {**book, "shift": "FULL"})
    world.fails("WORKER_NOT_AVAILABLE", "POST", "/assignments", {**book, "worker_ids": [ravi]})
    assert world.ok("GET", query + "FULL")["feasible"] is False
    world.ok("POST", "/assignments", {**book, "shift": "PM"})
    world.ok("POST", f"/assignments/{made['assignments'][0]['id']}/cancel")
    world.ok("POST", "/assignments", book)


def test_cash_runway_and_ra_bill(world):
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    world.ok("PATCH", "/settings/assumptions", {"opening_cash": "50000"})
    ra = world.ok("POST", "/funding-tranches", {
        "project_id": project, "kind": "RA_BILL", "gross_ex_gst": "100000", "tds_pct": "2",
        "expected_on": days(5)})
    assert (ra["amount"], ra["breakdown"]["net_ra"]) == ("116000.00", "98000.00")
    assert [o["type"] for o in world.ok("GET", "/payment-obligations")["items"]] == ["OUTPUT_GST"]
    due = world.ok("POST", "/payment-obligations", {"label": "Rent", "amount": "60000",
                                                    "due_on": days(2)})
    run_ = world.ok("GET", "/cash-runway?days=10")
    assert (run_["first_shortfall_on"], run_["shortfall"]) == (days(2), "10000.00")
    world.fails("OVERPAID", "POST", f"/payment-obligations/{due['id']}/payments",
                {"amount": "60001", "paid_on": days(0)})
    world.ok("POST", f"/payment-obligations/{due['id']}/payments", {"amount": "60000",
                                                                    "paid_on": days(0)})
    world.ok("POST", f"/funding-tranches/{ra['id']}/status", {"status": "RECEIVED"})
    assert world.ok("GET", "/cash-runway?days=10")["opening"] == "106000.00"


def test_typed_message_to_confirmed_receipt(world):
    site, cement = world.site("Baner Tower"), world.cement()
    world.add_user("store", "STOREKEEPER", site)
    talk = world.ok("POST", "/conversations", {"channel": "voice"}, who="store")["id"]
    path = f"/conversations/{talk}/turns"
    assert world.ok("POST", path, {"text": "hello"}, who="store")["pending_action"] is None
    for text in ("40 bags cement received", "40 बोरी सीमेंट आया", "४० गोणी सिमेंट आले"):
        turn = world.ok("POST", path, {"text": text}, who="store")
        assert turn["pending_action"]["command"] == "receipt.create", text
    draft = turn["pending_action"]["id"]
    assert world.sql("select count(*) from receipts where org_id=:o", o=world.org_id)[0][0] == 0
    confirm = f"/pending-actions/{draft}/confirm"
    world.fails("NOT_FOUND", "POST", confirm)  # another user's draft
    saved = world.call("POST", confirm, who="store", key="confirm-1")
    replay = world.call("POST", confirm, who="store", key="confirm-1")
    assert saved.status_code == replay.status_code == 201 and saved.json() == replay.json()
    assert replay.headers["Idempotent-Replayed"] == "true"
    world.fails("ACTION_ALREADY_HANDLED", "POST", confirm, who="store")
    assert world.stock(site, cement)[0] == "2000"
    audit = world.ok("GET", "/audit-events?entity_type=receipt")["items"]
    assert (audit[0]["trigger_src"], audit[0]["pending_action_id"]) == ("voice", draft)


def test_expired_draft_cannot_be_confirmed(world):
    site, cement = world.site(), world.cement()
    draft = world.ok("POST", "/pending-actions", {
        "draft_command": "receipt.create", "channel": "voice", "draft_payload": {
            "site_id": site, "lines": [{"material_id": cement, "qty": "1", "unit": "kg"}]}})
    world.fails("VALIDATION_ERROR", "POST", "/pending-actions", {
        "draft_command": "bill.approve", "channel": "voice", "draft_payload": {}})
    world.sql("update pending_actions set expires_at=now()-interval '1 second' where id=:i",
              i=draft["id"])
    world.fails("ACTION_EXPIRED", "POST", f"/pending-actions/{draft['id']}/confirm")
    assert run(world, "expire_actions") == 1


def test_offline_sync_is_safe_to_repeat(world):
    site, cement = world.site(), world.cement()

    def draft(id_, qty, minutes=0):
        return {"client_draft_id": id_, "command": "stock.issue",
                "occurred_at": f"{days(-1)}T10:{minutes:02d}:00+05:30",
                "payload": {"site_id": site, "material_id": cement, "qty": qty, "unit": "kg"}}

    world.opening(site, cement, "100")
    batch = {"drafts": [draft("draft-two", "60", 5), draft("draft-one", "60", 1),
                        {**draft("draft-bad", "1", 9), "command": "bill.approve"}]}
    first = world.ok("POST", "/sync/drafts", batch)["results"]
    assert [(r["client_draft_id"], r["status"]) for r in first] == [
        ("draft-one", "SAVED"), ("draft-two", "REJECTED"), ("draft-bad", "REJECTED")]
    again = world.ok("POST", "/sync/drafts", batch)["results"]
    assert again[0]["status"] == "REPLAYED" and world.stock(site, cement)[0] == "40"


def test_whatsapp_webhook_and_simulator(world):
    site, cement = world.site(), world.cement()
    world.add_user("store", "STOREKEEPER", site)
    ok = world.client.get(f"{API}/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.text == "42"
    assert world.client.get(f"{API}/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "no"}).status_code == 403

    def send(id_, text, phone=None, secret="app-secret"):
        raw = json.dumps({"entry": [{"changes": [{"value": {"messages": [{
            "id": id_, "from": (phone or world.phones["store"]).lstrip("+"), "type": "text",
            "text": {"body": text}}]}}]}]}).encode()
        sign = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return world.client.post(f"{API}/webhooks/whatsapp", content=raw,
                                 headers={"X-Hub-Signature-256": f"sha256={sign}"}).status_code

    assert send("m0", "40 bags cement received", secret="wrong") == 401
    assert [send("m1", "40 bags cement received") for _ in range(2)] == [200, 200]
    assert send("m9", "hi", phone="+911234567890") == 200
    replies = world.sql("select id, body from whatsapp_outbound where org_id=:o", o=world.org_id)
    assert len(replies) == 1 and "Reply YES" in replies[0][1]
    assert send("m2", "Haan") == 200
    assert world.stock(site, cement)[0] == "2000"
    assert run(world, "send_whatsapp", replies[0][0]) == "NOT_CONFIGURED"
    assert run(world, "send_whatsapp", replies[0][0]) == "SKIPPED"
    sim = world.client.post(f"{API}/webhooks/whatsapp/simulate",
                            json={"phone": world.phones["store"], "text": "hello"})
    assert sim.status_code == 202


def workbook(**sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def send_file(world, content, name="site.xlsx"):
    return world.client.post(f"{API}/imports", files={"file": (name, content)}, headers={
        "Authorization": f"Bearer {world.token('owner')}", "Idempotency-Key": str(uuid.uuid4())})


BASE = {
    "tasks": [["external_key", "site_key", "name", "planned_start", "duration_days", "gang",
               "materials", "depends_on"],
              ["t2", "s1", "Plaster", today(), 3, "gavandi:2, mazdoor:3", None, "t1"],
              ["t1", "s1", "Slab", today(), 2.5, "मिस्त्री:1", "cem:500", None]],
    "projects": [["external_key", "name"], ["p1", "Tower"]],
    "sites": [["external_key", "project_key", "name", "lat", "lng"],
              ["s1", "p1", "Baner", 18.5, 73.75]],
    "materials": [["external_key", "name", "unit", "category", "pack_size"],
                  ["cem", "Cement", "kg", "CEMENT", 50], ["sand", "Sand", "m3", "SAND", None]],
    "vendors": [["external_key", "name", "phone"], ["v1", "Shah", "+919800000009"]],
    "workers": [["external_key", "site_key", "name", "skills", "daily_rate"],
                ["w1", "s1", "Asha", "Raj Mistri, helper", 850.5]],
    "opening_stock": [["site_key", "material_key", "qty", "unit"], ["s1", "cem", 100, "bag"],
                      ["s1", "sand", 2, "brass"]],
}


def test_import_and_day_two_update(world):
    preview = send_file(world, workbook(**BASE)).json()
    report = preview["report"]
    assert report["ok"], report
    assert report["counts"]["tasks"] == {"create": 2, "update": 0}
    assert {(a["sheet"], a["field"]) for a in report["assumed_defaults"]} >= {
        ("materials", "gst_pct"), ("vendors", "credit_days")}
    assert world.ok("GET", "/sites")["items"] == []
    world.ok("POST", f"/imports/{preview['id']}/commit")
    world.fails("ALREADY_IMPORTED", "POST", f"/imports/{preview['id']}/commit")
    worker = world.ok("GET", "/workers")["items"][0]
    assert (worker["skills"], worker["daily_rate"]) == (["helper", "mason"], "850.50")
    levels = {b["book"] for b in world.ok("GET", "/inventory/balances")["items"]}
    assert levels == {"5000.000", "5.663"}
    kinds = {e["event_type"] for e in world.ok("GET", "/inventory/ledger")["items"]}
    assert kinds == {"OPENING"}

    day2 = {**BASE, "workers": [BASE["workers"][0], ["w1", "s1", "Asha", "Raj Mistri, helper", 900],
                                ["w2", "s1", "Ravi", "beldar", 600]]}
    second = send_file(world, workbook(**day2)).json()
    assert second["report"]["counts"] == {"workers": {"create": 1, "update": 1}}, second["report"]
    world.ok("POST", f"/imports/{second['id']}/commit")
    rates = {w["name"]: w["daily_rate"] for w in world.ok("GET", "/workers")["items"]}
    assert rates == {"Asha": "900.00", "Ravi": "600.00"}
    world.healthy()


def test_import_reports_every_problem_and_saves_nothing(world):
    bad = {**BASE,
           "vendors": [["external_key", "name"], ["v1", '=HYPERLINK("http://x")'], ["v1", "B"]],
           "workers": [["external_key", "site_key", "name", "skills", "daily_rate"],
                       ["w1", "s9", "A", "mason", 1], ["w2", "s1", "B", "juggler", 1]],
           "materials": [["external_key", "name", "unit", "category"],
                         ["cem", "Cement", "kg", "CEMENT"], ["sand", "Sand", "m3", "SAND"]],
           "tasks": [["external_key", "site_key", "name", "planned_start", "duration_days",
                      "depends_on"], ["t1", "s1", "A", today(), 1, "t2"],
                     ["t2", "s1", "B", today(), 1, "t1"]]}
    preview = send_file(world, workbook(**bad)).json()
    issues = " | ".join(e["issue"] for e in preview["report"]["errors"])
    for part in ("text starting with =", "is repeated", '"s9" is not in', 'unknown skill "juggler"',
                 "How many kg are in one bag", "wait for each other"):
        assert part in issues, part
    assert preview["report"]["questions"][0]["field"] == "pack_size"
    world.fails("IMPORT_HAS_ERRORS", "POST", f"/imports/{preview['id']}/commit")
    assert world.ok("GET", "/projects")["items"] == []


@pytest.mark.parametrize("name,content", [("a.xlsx", b"junk"), ("a.exe", b"MZ"), ("a.json", b"[]")])
def test_import_refuses_unreadable_files(world, name, content):
    assert send_file(world, content, name).status_code == 422


def test_import_json_and_template(world):
    data = {"projects": [{"external_key": "p", "name": "P"}],
            "sites": [{"external_key": "s", "project_key": "p", "name": "S"}],
            "workers": [{"external_key": "w", "site_key": "s", "name": "W", "daily_rate": 700.10,
                         "skills": ["mason", "helper"]}]}
    made = send_file(world, json.dumps(data).encode(), "a.json").json()
    world.ok("POST", f"/imports/{made['id']}/commit")
    assert world.ok("GET", "/workers")["items"][0]["daily_rate"] == "700.10"
    assert world.call("GET", "/imports/template").content[:2] == b"PK"


def test_overview_pages(world):
    site, cement = world.site(), world.cement()
    world.add_user("boss", "SUPERVISOR", site)
    world.task(site, materials={cement: "100"})
    board = world.ok("GET", "/dashboard/summary")
    assert board["low_stock"][0]["short_by"] == "100" and "cash" in board["facts"]
    field = world.ok("GET", "/dashboard/summary", who="boss")
    assert "cash" not in field["facts"] and "high_risk_cases" not in field["facts"]
    assert run(world, "build_brief") == 3
    brief = world.ok("GET", "/briefs/today")
    assert len(brief["text"].split()) <= 110 and "1 materials are short" in brief["text"]
    assert world.ok("GET", "/guide/checklist")["done"] >= 3
    assert "items" in world.ok("GET", "/feed/threads", who="boss")
    world.fails("FORBIDDEN", "GET", "/audit-events", who="boss")


def test_pagination(world):
    for n in range(5):
        world.ok("POST", "/projects", {"name": f"P{n}"})
    seen, cursor = [], ""
    while True:
        page = world.ok("GET", f"/projects?limit=2{cursor}")
        seen += [p["name"] for p in page["items"]]
        if not page["next_cursor"]:
            break
        cursor = f"&cursor={page['next_cursor']}"
    assert seen == ["P4", "P3", "P2", "P1", "P0"]
    world.fails("VALIDATION_ERROR", "GET", "/projects?limit=201")
    world.fails("VALIDATION_ERROR", "GET", "/projects?cursor=junk")


def test_ripple_simulate_and_apply(world):
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    a, b, cement = world.site("A", project), world.site("B", project), world.cement()
    world.opening(b, cement, "900")
    world.worker("Asha", a, "mason")
    task = world.task(a, gang={"mason": 1}, materials={cement: "500"}, deadline=days(3),
                      delay_cost_per_day="5000")
    twist = {"mutations": [{"type": "site_status", "site_id": a, "to_date": days(1)}]}
    made = world.ok("POST", "/ripple/simulate", twist)
    options = {o["option"]: o for o in made["result"]["options"]}
    assert made["result"]["recommended"] == "REBALANCE"
    assert options["AS_IS"]["affected_tasks"] == [] or options["AS_IS"]["late_days"] > 0
    world.fails("VALIDATION_ERROR", "POST", "/ripple/simulate", {
        "mutations": [{"type": "funding_expense", "amount": 1.5}]})
    world.fails("UNKNOWN_MUTATION", "POST", "/ripple/simulate", {"mutations": [{"type": "x"}]})
    done = world.ok("POST", f"/ripple/{made['id']}/apply", {"option": "REBALANCE"})
    draft = done["pending_action_ids"][0]
    world.ok("POST", f"/pending-actions/{draft}/confirm")
    assert world.stock(a, cement)[2] == "500"
    world.fails("ALREADY_APPLIED", "POST", f"/ripple/{made['id']}/apply", {"option": "HOLD"})

    stale = world.ok("POST", "/ripple/simulate", twist)
    world.ok("PATCH", f"/tasks/{task}", {"delay_cost_per_day": "6000"})
    world.fails("PLAN_CHANGED", "POST", f"/ripple/{stale['id']}/apply", {"option": "HOLD"})
    old = world.ok("POST", "/ripple/simulate", twist)
    world.sql("update ripple_runs set expires_at=now() where id=:i", i=old["id"])
    world.fails("PLAN_EXPIRED", "POST", f"/ripple/{old['id']}/apply", {"option": "HOLD"})
    parsed = world.ok("POST", "/ripple/parse-twist", {"text": "Site A closed for 2 days rain"})
    assert parsed["needs_clarification"] or parsed["mutations"][0]["type"] == "site_status"


def test_outbox_relay_announces_ids_only(world):
    world.site()
    sent, queued = [], []

    async def publish(org_id, event):
        sent.append(event)

    app = world.client.app.state.application
    first = world.client.portal.call(lambda: jobs.relay_outbox(
        app, world.org_id, publish, lambda *a: queued.append(a)))
    assert first == len(sent) == 2
    assert set(sent[0]) == {"event_type", "resource_type", "resource_id", "site_id"}
    again = world.client.portal.call(lambda: jobs.relay_outbox(
        app, world.org_id, publish, lambda *a: queued.append(a)))
    assert again == 0


def test_housekeeping_jobs(world):
    world.ok("POST", "/media/uploads", {"kind": "PHOTO", "mime": "image/png", "size": 10})
    world.sql("update media_assets set expires_at=now()-interval '2 hours'")
    assert run(world, "purge_uploads") == 1
    world.sql("update idempotency_keys set expires_at=now() where org_id=:o", o=world.org_id)
    assert run(world, "purge_expired") >= 1
    assert run(world, "verify_balances") is True
    assert run(world, "correlate_risk") == 0
    assert run(world, "extract_document", uuid.uuid4()) == "SKIPPED"
    site = world.site()
    task = world.task(site)
    assert run(world, "check_engineering", uuid.UUID(task)) == "CHECKED"
    assert run(world, "check_productivity", uuid.UUID(task)) == "CHECKED"
