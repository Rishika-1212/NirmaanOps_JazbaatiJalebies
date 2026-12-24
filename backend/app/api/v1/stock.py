"""Purchase orders, receipts, stock entries, transfers, counts and handovers."""

from fastapi import APIRouter

from app.api.deps import read, write
from app.application import buying, people, stock

router = APIRouter(tags=["stock"])

read(router, "/purchase-orders", buying.purchase_orders)
write(router, "POST", "/purchase-orders", "po.create", 201)
read(router, "/purchase-orders/{po_id}", buying.po_detail)
write(router, "POST", "/purchase-orders/{po_id}/eta", "po.set_eta")
write(router, "POST", "/purchase-orders/{po_id}/cancel", "po.cancel")

read(router, "/receipts", buying.receipts)
write(router, "POST", "/receipts", "receipt.create", 201)
read(router, "/receipts/{receipt_id}", buying.receipt_detail)
write(router, "POST", "/receipts/{receipt_id}/verify", "receipt.verify")

read(router, "/inventory/balances", stock.balances)
read(router, "/inventory/ledger", stock.ledger)
write(router, "POST", "/inventory/issues", "stock.issue", 201)
write(router, "POST", "/inventory/returns", "stock.return", 201)
write(router, "POST", "/inventory/wastage", "stock.wastage", 201)
write(router, "POST", "/inventory/vendor-returns", "stock.vendor_return", 201)
write(router, "POST", "/inventory/events/{event_id}/reverse", "stock.reverse", 201)

read(router, "/transfers", stock.transfers)
write(router, "POST", "/transfers", "transfer.create", 201)
write(router, "POST", "/transfers/{transfer_id}/receive", "transfer.receive")

read(router, "/stock-counts", stock.counts)
write(router, "POST", "/stock-counts", "count.create", 201)
write(router, "POST", "/stock-counts/{count_id}/approve", "count.approve")
write(router, "POST", "/stock-counts/{count_id}/reject", "count.reject")

write(router, "POST", "/handshakes", "handshake.create", 201)
read(router, "/handshakes/{handshake_id}", people.handshake_status)
write(router, "POST", "/handshakes/{handshake_id}/verify", "handshake.verify")
