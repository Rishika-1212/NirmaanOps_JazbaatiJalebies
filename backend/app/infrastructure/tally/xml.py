"""Tally import XML. The file is parsed back and re-added before anyone can download it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from lxml import etree

# Tally replies are outside input: no entities, no network, no oversized documents.
_PARSER = {"resolve_entities": False, "no_network": True, "huge_tree": False, "recover": False}


def _add(parent: Any, tag: str, text: str | None = None, **attrs: str) -> Any:
    node = etree.SubElement(parent, tag, attrs)
    if text is not None:
        node.text = text
    return node


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def _entry(voucher: Any, ledger: str, amount: Decimal, *, party: bool) -> None:
    """In Tally's import format a debit is negative and a credit is positive."""
    node = _add(voucher, "ALLLEDGERENTRIES.LIST")
    _add(node, "LEDGERNAME", ledger)
    _add(node, "ISDEEMEDPOSITIVE", "Yes" if amount < 0 else "No")
    if party:
        _add(node, "ISPARTYLEDGER", "Yes")
    _add(node, "AMOUNT", _money(amount))


class TallyXml:
    def build(self, company: str, vouchers: Sequence[Mapping[str, Any]]) -> bytes:
        root = etree.Element("ENVELOPE")
        header = _add(root, "HEADER")
        _add(header, "TALLYREQUEST", "Import Data")
        data = _add(_add(root, "BODY"), "IMPORTDATA")
        request = _add(data, "REQUESTDESC")
        _add(request, "REPORTNAME", "Vouchers")
        _add(_add(request, "STATICVARIABLES"), "SVCURRENTCOMPANY", company)
        body = _add(data, "REQUESTDATA")
        for v in vouchers:
            # REMOTEID makes Tally update the same voucher if the file is imported twice.
            node = _add(_add(body, "TALLYMESSAGE"), "VOUCHER", REMOTEID=v["remote_id"],
                        VCHTYPE="Purchase", ACTION="Create")
            _add(node, "DATE", v["date"].strftime("%Y%m%d"))
            _add(node, "VOUCHERTYPENAME", "Purchase")
            _add(node, "VOUCHERNUMBER", v["number"])
            _add(node, "REFERENCE", v["number"])
            _add(node, "PARTYLEDGERNAME", v["party"])
            _entry(node, v["party"], v["total"], party=True)
            for ledger, amount in v["debits"].items():
                _entry(node, ledger, -amount, party=False)
        xml: bytes = etree.tostring(root, encoding="UTF-8", xml_declaration=True,
                                    pretty_print=True)
        self.check(xml, vouchers)
        return xml

    @staticmethod
    def check(xml: bytes, vouchers: Sequence[Mapping[str, Any]]) -> None:
        """Parse the file again and confirm every voucher is present once and sums to zero."""
        root = etree.fromstring(xml, etree.XMLParser(**_PARSER))
        found = {}
        for node in root.iter("VOUCHER"):
            amounts = [Decimal(a.text) for a in node.iter("AMOUNT")]
            if sum(amounts, Decimal(0)) != 0:
                raise ValueError("a Tally voucher does not balance")
            found[node.get("REMOTEID")] = max(amounts)
        if found != {v["remote_id"]: v["total"] for v in vouchers}:
            raise ValueError("the Tally file does not match the bills")

    def parse_response(self, content: bytes) -> dict[str, Any]:
        try:
            root = etree.fromstring(content, etree.XMLParser(**_PARSER))
        except etree.XMLSyntaxError:
            raise ValueError("is not a Tally response") from None
        counts = {}
        for tag in ("CREATED", "ALTERED", "IGNORED", "ERRORS", "EXCEPTIONS"):
            node = root if root.tag == tag else root.find(f".//{tag}")
            try:
                counts[tag.lower()] = int(Decimal((node.text or "0").strip())) if (
                    node is not None) else 0
            except InvalidOperation:
                raise ValueError("is not a Tally response") from None
        if root.tag != "RESPONSE" and root.find(".//CREATED") is None:
            raise ValueError("is not a Tally response")
        errors = [(n.text or "").strip()[:500] for n in root.iter("LINEERROR")][:100]
        ok = counts["errors"] == 0 and counts["exceptions"] == 0 and not errors and (
            counts["created"] + counts["altered"] > 0)
        return {"ok": ok, **counts, "line_errors": errors}
