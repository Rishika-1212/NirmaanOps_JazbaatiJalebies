"""All 57 tables: 53 core tables plus the 4 extensions in docs/adr/0001_extension_tables.md.

Conventions
* UUID primary keys, timestamptz in UTC, and plain ``date`` for business days (Asia/Kolkata).
* Text columns with CHECK constraints instead of PostgreSQL enums.
* ``choice()`` lists the allowed values; ``ref()`` declares a link to another tenant table.
* Links between tenant tables are composite: (org_id, x_id) -> (org_id, id). Foreign-key checks
  bypass row-level security, so a plain key would let one tenant point at another's row.
* Ledger tables are append-only. Mistakes are corrected by a new row whose ``reverses_id``
  names the original and whose quantity is negated.

Row-level security, triggers, views and grants live in the Alembic migration.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

QTY = Numeric(14, 3)
MONEY = Numeric(14, 2)
RATE = Numeric(14, 4)
FACTOR = Numeric(18, 8)

LANGUAGES = ("en", "hi", "mr")
SHIFT_SLOTS = ("AM", "PM", "FULL")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )
    type_annotation_map = {
        uuid.UUID: UUID(as_uuid=True),
        str: Text,
        bool: Boolean,
        datetime: DateTime(timezone=True),
        date: Date,
        dict[str, Any]: JSONB,
    }


# --------------------------------------------------------------------------- column helpers
def ref(table: str, *, nullable: bool = False) -> Any:
    """Link to another tenant table; _link_tenant_tables() adds the key and its index."""
    return mapped_column(UUID(as_uuid=True), nullable=nullable, info={"ref": table})


def choice(*values: str, default: str | None = None, nullable: bool = False) -> Any:
    """Text limited to the given values; _add_choice_checks() adds the CHECK.

    The CHECK goes on the table because Alembic does not see constraints held by a column.
    """
    return mapped_column(Text, nullable=nullable, server_default=default, info={"choices": values})


def now() -> Any:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def json_object(*, nullable: bool = False) -> Any:
    return mapped_column(JSONB, nullable=nullable, server_default=None if nullable else text("'{}'::jsonb"))


def flag(default: bool = False) -> Any:
    return mapped_column(Boolean, nullable=False, server_default=text(str(default).lower()))


def approved_has_approver() -> CheckConstraint:
    return CheckConstraint(
        "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
        name="approved_has_approver",
    )


def signed_quantity(column: str) -> CheckConstraint:
    """Originals are zero or more; reversals are zero or less."""
    return CheckConstraint(
        f"CASE WHEN reverses_id IS NULL THEN {column} >= 0 ELSE {column} <= 0 END",
        name=f"{column}_sign",
    )


def no_double_booking(name: str, resource: str) -> ExcludeConstraint:
    """AM and PM may be split between sites; FULL overlaps both."""
    slot = (
        "(CASE shift_slot WHEN 'AM' THEN int4range(0, 1) "
        "WHEN 'PM' THEN int4range(1, 2) ELSE int4range(0, 2) END)"
    )
    return ExcludeConstraint(
        (text("org_id"), "="),
        (text(resource), "="),
        (text("work_date"), "="),
        (text(slot), "&&"),
        name=name,
        using="gist",
        where=text("status <> 'CANCELLED'"),
    )


# --------------------------------------------------------------------------- mixins
class Row:
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = now()


class Tenant(Row):
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))


class Editable(Tenant):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Importable(Editable):
    """Master data that spreadsheets can create and later update through external_key."""

    external_key: Mapped[str | None]
    data_source_flags: Mapped[dict[str, Any]] = json_object()


class Ledger(Tenant):
    """Append-only: the forbid_mutation() trigger rejects UPDATE, DELETE and TRUNCATE."""

    __ledger__ = True


class Reversible(Ledger):
    @declared_attr
    def reverses_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            UUID(as_uuid=True),
            nullable=True,
            unique=True,
            info={"ref": cls.__tablename__, "indexed": True},  # type: ignore[attr-defined]
        )


# =========================================================================== 1. Tenancy (5)
class Organization(Row, Base):
    __tablename__ = "organizations"
    __table_args__ = (CheckConstraint("payroll_day BETWEEN 1 AND 31", name="payroll_day_range"),)

    name: Mapped[str]
    status: Mapped[str] = choice("ACTIVE", "SUSPENDED", default="ACTIVE")
    timezone: Mapped[str] = mapped_column(server_default="Asia/Kolkata")
    # A key of contracts/config/industry_templates.json, so new templates need no migration.
    industry_template: Mapped[str]
    payroll_cycle: Mapped[str] = choice("WEEKLY", "FORTNIGHTLY", "MONTHLY", default="WEEKLY")
    # Weekday 1-7 (Monday first) for weekly and fortnightly cycles, day of month for monthly.
    payroll_day: Mapped[int] = mapped_column(SmallInteger, server_default=text("6"))
    is_sandbox: Mapped[bool] = flag()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Role(Row, Base):
    """Global and read-only for the application."""

    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    rank: Mapped[int] = mapped_column(SmallInteger)


class User(Editable, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(r"phone ~ '^\+[0-9]{8,15}$'", name="phone_e164"),
        Index(
            "uq_users_email", text("lower(email)"), unique=True, postgresql_where=text("email IS NOT NULL")
        ),
    )

    full_name: Mapped[str]
    # Unique across organisations: sign-in and WhatsApp find the tenant from the phone number.
    phone: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str | None]
    google_sub: Mapped[str | None] = mapped_column(unique=True)
    credential_hash: Mapped[str | None]
    preferred_lang: Mapped[str] = choice(*LANGUAGES, default="hi")
    is_active: Mapped[bool] = flag(True)


class UserSiteRole(Tenant, Base):
    __tablename__ = "user_site_roles"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", "role_id", "site_id", postgresql_nulls_not_distinct=True),
    )

    user_id: Mapped[uuid.UUID] = ref("users")
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id"))
    # NULL means every site of the organisation.
    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)


class AuthSession(Tenant, Base):
    __tablename__ = "auth_sessions"

    user_id: Mapped[uuid.UUID] = ref("users")
    refresh_token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    user_agent: Mapped[str | None]


# =========================================================================== 2. Projects (7)
class Project(Importable, Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("org_id", "code"),)

    code: Mapped[str]
    name: Mapped[str]
    client_name: Mapped[str | None]
    start_date: Mapped[date | None]
    target_end_date: Mapped[date | None]
    status: Mapped[str] = choice("PLANNED", "ACTIVE", "ON_HOLD", "COMPLETED", default="ACTIVE")


class Site(Importable, Base):
    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("org_id", "code"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
    )

    project_id: Mapped[uuid.UUID] = ref("projects")
    code: Mapped[str]
    name: Mapped[str]
    address: Mapped[str | None]
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    geofence_radius_m: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = choice("PLANNED", "ACTIVE", "ON_HOLD", "COMPLETED", default="ACTIVE")


class SpecVersion(Editable, Base):
    """A concrete or work specification. Engineers approve it; code never assumes its values."""

    __tablename__ = "spec_versions"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "project_id", "grade_code", "version_no", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint("version_no > 0", name="version_no_positive"),
        CheckConstraint("min_curing_days >= 0", name="min_curing_days_not_negative"),
        approved_has_approver(),
    )

    project_id: Mapped[uuid.UUID | None] = ref("projects", nullable=True)
    grade_code: Mapped[str]
    version_no: Mapped[int] = mapped_column(Integer)
    mix_type: Mapped[str] = choice("NOMINAL", "DESIGN")
    min_curing_days: Mapped[int | None] = mapped_column(SmallInteger)
    source_reference: Mapped[str | None]
    status: Mapped[str] = choice("DRAFT", "APPROVED", "SUPERSEDED", default="DRAFT")
    approved_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    approved_at: Mapped[datetime | None]


class SpecMaterialCoefficient(Tenant, Base):
    __tablename__ = "spec_material_coefficients"
    __table_args__ = (
        UniqueConstraint("org_id", "spec_version_id", "material_id"),
        CheckConstraint("qty_per_unit > 0", name="qty_per_unit_positive"),
        CheckConstraint("wastage_factor >= 1", name="wastage_factor_at_least_one"),
    )

    spec_version_id: Mapped[uuid.UUID] = ref("spec_versions")
    material_id: Mapped[uuid.UUID] = ref("materials")
    # Material (in its base unit) per one output unit of work.
    output_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    qty_per_unit: Mapped[Decimal] = mapped_column(FACTOR)
    wastage_factor: Mapped[Decimal] = mapped_column(FACTOR, server_default=text("1"))


class TaskBoq(Importable, Base):
    """BOQ line. Remaining quantity is never stored; read v_task_remaining_qty."""

    __tablename__ = "tasks_boq"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "code"),
        CheckConstraint("planned_qty >= 0", name="planned_qty_not_negative"),
        CheckConstraint("planned_end >= planned_start", name="dates_in_order"),
        Index("ix_tasks_boq_schedule", "org_id", "site_id", "planned_start"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    spec_version_id: Mapped[uuid.UUID | None] = ref("spec_versions", nullable=True)
    code: Mapped[str]
    description: Mapped[str]
    element_type: Mapped[str]
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    planned_qty: Mapped[Decimal] = mapped_column(QTY)
    contract_rate: Mapped[Decimal | None] = mapped_column(RATE)
    planned_start: Mapped[date | None]
    planned_end: Mapped[date | None]
    status: Mapped[str] = choice(
        "PLANNED", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED", default="PLANNED"
    )


class ProgressLog(Reversible, Base):
    __tablename__ = "progress_logs"
    __table_args__ = (
        signed_quantity("output_qty"),
        Index("ix_progress_logs_day", "org_id", "site_id", "log_date"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    task_id: Mapped[uuid.UUID] = ref("tasks_boq")
    log_date: Mapped[date]
    output_qty: Mapped[Decimal] = mapped_column(QTY)
    source: Mapped[str] = choice("VOICE", "WHATSAPP", "WEB", "IMPORT")
    note: Mapped[str | None]
    logged_by: Mapped[uuid.UUID] = ref("users")


class CuringRecord(Reversible, Base):
    __tablename__ = "curing_records"
    __table_args__ = (Index("ix_curing_records_day", "org_id", "task_id", "curing_date"),)

    site_id: Mapped[uuid.UUID] = ref("sites")
    task_id: Mapped[uuid.UUID] = ref("tasks_boq")
    curing_date: Mapped[date]
    method: Mapped[str] = choice("PONDING", "SPRINKLING", "WET_COVER", "COMPOUND", "OTHER")
    was_cured: Mapped[bool]
    note: Mapped[str | None]
    logged_by: Mapped[uuid.UUID] = ref("users")


# =========================================================================== 3. Procurement (12)
class Unit(Row, Base):
    """Global and read-only for the application."""

    __tablename__ = "units"

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    dimension: Mapped[str] = choice("COUNT", "MASS", "VOLUME", "AREA", "LENGTH", "TIME", "PACKAGE")


class Material(Importable, Base):
    __tablename__ = "materials"
    __table_args__ = (
        UniqueConstraint("org_id", "code"),
        CheckConstraint("reorder_level_base >= 0", name="reorder_level_not_negative"),
    )

    code: Mapped[str]
    name: Mapped[str]
    category: Mapped[str]
    base_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    hsn_code: Mapped[str | None]
    reorder_level_base: Mapped[Decimal | None] = mapped_column(QTY)
    is_active: Mapped[bool] = flag(True)


class UnitConversion(Editable, Base):
    """1 from_unit = factor x to_unit. A NULL material applies to all materials."""

    __tablename__ = "unit_conversions"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "material_id", "from_unit_id", "to_unit_id", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint("factor > 0", name="factor_positive"),
        CheckConstraint("from_unit_id <> to_unit_id", name="units_differ"),
    )

    material_id: Mapped[uuid.UUID | None] = ref("materials", nullable=True)
    from_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    to_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    factor: Mapped[Decimal] = mapped_column(FACTOR)


class Vendor(Importable, Base):
    __tablename__ = "vendors"
    __table_args__ = (
        UniqueConstraint("org_id", "name"),
        CheckConstraint("payment_terms_days >= 0", name="payment_terms_not_negative"),
    )

    name: Mapped[str]
    phone: Mapped[str | None]
    gstin: Mapped[str | None]
    payment_terms_days: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    is_active: Mapped[bool] = flag(True)


class VendorRateCard(Editable, Base):
    __tablename__ = "vendor_rate_cards"
    __table_args__ = (
        UniqueConstraint("org_id", "vendor_id", "material_id", "unit_id", "valid_from"),
        CheckConstraint("rate >= 0", name="rate_not_negative"),
        CheckConstraint("valid_to >= valid_from", name="dates_in_order"),
    )

    vendor_id: Mapped[uuid.UUID] = ref("vendors")
    material_id: Mapped[uuid.UUID] = ref("materials")
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    rate: Mapped[Decimal] = mapped_column(RATE)
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]


class PurchaseOrder(Importable, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "po_no"),
        approved_has_approver(),
        Index("ix_purchase_orders_expected", "org_id", "site_id", "expected_on"),
    )

    vendor_id: Mapped[uuid.UUID] = ref("vendors")
    site_id: Mapped[uuid.UUID] = ref("sites")
    po_no: Mapped[str]
    ordered_on: Mapped[date]
    expected_on: Mapped[date | None]
    status: Mapped[str] = choice(
        "DRAFT", "APPROVED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED", default="DRAFT"
    )
    approved_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    approved_at: Mapped[datetime | None]


class PurchaseOrderLine(Editable, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "purchase_order_id", "line_no"),
        CheckConstraint("ordered_qty > 0", name="ordered_qty_positive"),
        CheckConstraint("rate >= 0", name="rate_not_negative"),
    )

    purchase_order_id: Mapped[uuid.UUID] = ref("purchase_orders")
    line_no: Mapped[int] = mapped_column(Integer)
    material_id: Mapped[uuid.UUID] = ref("materials")
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    ordered_qty: Mapped[Decimal] = mapped_column(QTY)
    rate: Mapped[Decimal] = mapped_column(RATE)


class Receipt(Reversible, Base):
    __tablename__ = "receipts"
    __table_args__ = (Index("ix_receipts_day", "org_id", "site_id", "received_on"),)

    site_id: Mapped[uuid.UUID] = ref("sites")
    vendor_id: Mapped[uuid.UUID] = ref("vendors")
    purchase_order_id: Mapped[uuid.UUID | None] = ref("purchase_orders", nullable=True)
    challan_no: Mapped[str | None]
    received_on: Mapped[date]
    received_by: Mapped[uuid.UUID] = ref("users")
    note: Mapped[str | None]


class ReceiptLine(Ledger, Base):
    __tablename__ = "receipt_lines"
    __table_args__ = (UniqueConstraint("org_id", "receipt_id", "line_no"),)

    receipt_id: Mapped[uuid.UUID] = ref("receipts")
    line_no: Mapped[int] = mapped_column(Integer)
    purchase_order_line_id: Mapped[uuid.UUID | None] = ref("purchase_order_lines", nullable=True)
    material_id: Mapped[uuid.UUID] = ref("materials")
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    # Negative on the lines of a reversing receipt.
    received_qty: Mapped[Decimal] = mapped_column(QTY)
    rejected_qty: Mapped[Decimal] = mapped_column(QTY, server_default=text("0"))
    accepted_qty_base: Mapped[Decimal] = mapped_column(QTY)
    note: Mapped[str | None]


class VendorBill(Editable, Base):
    __tablename__ = "vendor_bills"
    __table_args__ = (
        UniqueConstraint("org_id", "vendor_id", "invoice_no"),
        CheckConstraint(
            "subtotal >= 0 AND tax_amount >= 0 AND total_amount >= 0", name="amounts_not_negative"
        ),
        approved_has_approver(),
        Index("ix_vendor_bills_due", "org_id", "status", "due_on"),
    )

    vendor_id: Mapped[uuid.UUID] = ref("vendors")
    purchase_order_id: Mapped[uuid.UUID | None] = ref("purchase_orders", nullable=True)
    invoice_no: Mapped[str]
    invoice_date: Mapped[date]
    due_on: Mapped[date | None]
    subtotal: Mapped[Decimal] = mapped_column(MONEY)
    tax_amount: Mapped[Decimal] = mapped_column(MONEY, server_default=text("0"))
    total_amount: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = choice(
        "RECEIVED", "MATCHED", "DISPUTED", "APPROVED", "PAID", "CANCELLED", default="RECEIVED"
    )
    approved_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    approved_at: Mapped[datetime | None]


class VendorBillLine(Editable, Base):
    __tablename__ = "vendor_bill_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "vendor_bill_id", "line_no"),
        CheckConstraint("billed_qty >= 0 AND rate >= 0 AND amount >= 0", name="values_not_negative"),
    )

    vendor_bill_id: Mapped[uuid.UUID] = ref("vendor_bills")
    line_no: Mapped[int] = mapped_column(Integer)
    purchase_order_line_id: Mapped[uuid.UUID | None] = ref("purchase_order_lines", nullable=True)
    material_id: Mapped[uuid.UUID | None] = ref("materials", nullable=True)
    description: Mapped[str | None]
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    billed_qty: Mapped[Decimal] = mapped_column(QTY)
    rate: Mapped[Decimal] = mapped_column(RATE)
    tax_rate: Mapped[Decimal | None] = mapped_column(RATE)
    amount: Mapped[Decimal] = mapped_column(MONEY)


class VendorPriceBaseline(Ledger, Base):
    __tablename__ = "vendor_price_baselines"
    __table_args__ = (
        CheckConstraint("baseline_rate >= 0", name="baseline_rate_not_negative"),
        CheckConstraint("sample_count > 0", name="sample_count_positive"),
        CheckConstraint("window_end >= window_start", name="dates_in_order"),
    )

    material_id: Mapped[uuid.UUID] = ref("materials")
    vendor_id: Mapped[uuid.UUID | None] = ref("vendors", nullable=True)
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id"))
    baseline_rate: Mapped[Decimal] = mapped_column(RATE)
    sample_count: Mapped[int] = mapped_column(Integer)
    window_start: Mapped[date]
    window_end: Mapped[date]


# =========================================================================== 4. Inventory (4)
class InventoryEvent(Reversible, Base):
    """The stock ledger: stock is the sum of qty_delta_base."""

    __tablename__ = "inventory_events"
    __table_args__ = (
        CheckConstraint("qty_delta_base <> 0", name="qty_delta_not_zero"),
        CheckConstraint(
            "(event_type = 'REVERSAL') = (reverses_id IS NOT NULL)", name="reversal_has_original"
        ),
        CheckConstraint(
            "CASE WHEN event_type IN ('OPENING', 'RECEIPT', 'TRANSFER_IN') THEN qty_delta_base > 0 "
            "WHEN event_type IN ('CONSUMPTION', 'WASTAGE', 'TRANSFER_OUT') THEN qty_delta_base < 0 "
            "ELSE true END",
            name="qty_delta_direction",
        ),
        Index("ix_inventory_events_stock", "org_id", "site_id", "material_id", "event_date"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    material_id: Mapped[uuid.UUID] = ref("materials")
    event_type: Mapped[str] = choice(
        "OPENING",
        "RECEIPT",
        "CONSUMPTION",
        "WASTAGE",
        "TRANSFER_OUT",
        "TRANSFER_IN",
        "ADJUSTMENT",
        "REVERSAL",
    )
    qty_delta_base: Mapped[Decimal] = mapped_column(QTY)
    event_date: Mapped[date]
    receipt_line_id: Mapped[uuid.UUID | None] = ref("receipt_lines", nullable=True)
    transfer_id: Mapped[uuid.UUID | None] = ref("stock_transfers", nullable=True)
    stock_count_id: Mapped[uuid.UUID | None] = ref("stock_counts", nullable=True)
    task_id: Mapped[uuid.UUID | None] = ref("tasks_boq", nullable=True)
    note: Mapped[str | None]
    logged_by: Mapped[uuid.UUID] = ref("users")


class StockTransfer(Editable, Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (
        CheckConstraint("from_site_id <> to_site_id", name="sites_differ"),
        CheckConstraint("qty_base > 0", name="qty_positive"),
    )

    from_site_id: Mapped[uuid.UUID] = ref("sites")
    to_site_id: Mapped[uuid.UUID] = ref("sites")
    material_id: Mapped[uuid.UUID] = ref("materials")
    qty_base: Mapped[Decimal] = mapped_column(QTY)
    status: Mapped[str] = choice("REQUESTED", "DISPATCHED", "RECEIVED", "CANCELLED", default="REQUESTED")
    requested_by: Mapped[uuid.UUID] = ref("users")
    dispatched_at: Mapped[datetime | None]
    received_at: Mapped[datetime | None]


class StockCount(Ledger, Base):
    __tablename__ = "stock_counts"
    __table_args__ = (CheckConstraint("counted_qty_base >= 0", name="counted_qty_not_negative"),)

    site_id: Mapped[uuid.UUID] = ref("sites")
    material_id: Mapped[uuid.UUID] = ref("materials")
    counted_on: Mapped[date]
    counted_qty_base: Mapped[Decimal] = mapped_column(QTY)
    book_qty_base: Mapped[Decimal] = mapped_column(QTY)
    counted_by: Mapped[uuid.UUID] = ref("users")
    note: Mapped[str | None]


class StockBalance(Tenant, Base):
    """Lockable running balance, updated in the same transaction as its inventory event.

    The CHECK is what stops two concurrent issues from taking stock below zero.
    """

    __tablename__ = "stock_balances"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "material_id"),
        CheckConstraint("book_qty_base >= 0", name="book_qty_not_negative"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    material_id: Mapped[uuid.UUID] = ref("materials")
    book_qty_base: Mapped[Decimal] = mapped_column(QTY, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


# =========================================================================== 5. Evidence and AI (6)
class MediaEvidence(Ledger, Base):
    __tablename__ = "media_evidence"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        # Not unique: the same photo sent twice is itself a risk signal.
        Index("ix_media_evidence_sha256", "org_id", "sha256"),
    )

    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    kind: Mapped[str] = choice("AUDIO", "PHOTO", "VIDEO", "DOCUMENT")
    storage_key: Mapped[str] = mapped_column(unique=True)
    mime_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str]
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    captured_at: Mapped[datetime | None]
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    uploaded_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)


class AiExtraction(Ledger, Base):
    __tablename__ = "ai_extractions"
    __table_args__ = (
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        Index("ix_ai_extractions_input", "org_id", "input_hash"),
    )

    media_id: Mapped[uuid.UUID | None] = ref("media_evidence", nullable=True)
    turn_id: Mapped[uuid.UUID | None] = ref("conversation_turns", nullable=True)
    task: Mapped[str]
    mode: Mapped[str] = choice("LIVE", "REPLAY")
    model_id: Mapped[str]
    prompt_version: Mapped[str]
    input_hash: Mapped[str]
    output: Mapped[dict[str, Any]] = json_object()
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    latency_ms: Mapped[int | None] = mapped_column(Integer)


class EvidenceLink(Ledger, Base):
    __tablename__ = "evidence_links"
    __table_args__ = (
        UniqueConstraint("org_id", "media_id", "entity_type", "entity_id"),
        Index("ix_evidence_links_entity", "org_id", "entity_type", "entity_id"),
    )

    media_id: Mapped[uuid.UUID] = ref("media_evidence")
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]


class ConversationSession(Editable, Base):
    __tablename__ = "conversation_sessions"

    user_id: Mapped[uuid.UUID] = ref("users")
    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    channel: Mapped[str] = choice("WEB", "WHATSAPP")
    lang: Mapped[str] = choice(*LANGUAGES)
    status: Mapped[str] = choice("ACTIVE", "CLOSED", default="ACTIVE")
    last_activity_at: Mapped[datetime] = now()


class ConversationTurn(Ledger, Base):
    __tablename__ = "conversation_turns"
    __table_args__ = (UniqueConstraint("org_id", "session_id", "turn_no"),)

    session_id: Mapped[uuid.UUID] = ref("conversation_sessions")
    turn_no: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = choice("USER", "ASSISTANT")
    body: Mapped[str]
    lang: Mapped[str | None] = choice(*LANGUAGES, nullable=True)
    intent: Mapped[str | None]
    media_id: Mapped[uuid.UUID | None] = ref("media_evidence", nullable=True)


class PendingAction(Editable, Base):
    """What the assistant understood and is waiting to have clarified or confirmed."""

    __tablename__ = "pending_actions"
    __table_args__ = (
        Index(
            "one_active_action",
            "org_id",
            "session_id",
            unique=True,
            postgresql_where=text("status IN ('AWAITING_CLARIFICATION', 'AWAITING_CONFIRMATION')"),
        ),
        Index(
            "ix_pending_actions_expiry",
            "expires_at",
            postgresql_where=text("status IN ('AWAITING_CLARIFICATION', 'AWAITING_CONFIRMATION')"),
        ),
    )

    session_id: Mapped[uuid.UUID] = ref("conversation_sessions")
    user_id: Mapped[uuid.UUID] = ref("users")
    action_type: Mapped[str]
    payload: Mapped[dict[str, Any]] = json_object()
    status: Mapped[str] = choice(
        "AWAITING_CLARIFICATION",
        "AWAITING_CONFIRMATION",
        "EXECUTED",
        "CANCELLED",
        "EXPIRED",
        "FAILED",
    )
    expires_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None] = json_object(nullable=True)


# =========================================================================== 6. Risk and audit (5)
SEVERITIES = ("INFO", "WARN", "CRITICAL")


class RiskSignal(Ledger, Base):
    __tablename__ = "risk_signals"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 1", name="score_range"),
        Index("ix_risk_signals_recent", "org_id", "site_id", "created_at"),
    )

    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    signal_type: Mapped[str]
    severity: Mapped[str] = choice(*SEVERITIES)
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    entity_type: Mapped[str | None]
    entity_id: Mapped[uuid.UUID | None]
    details: Mapped[dict[str, Any]] = json_object()


class RiskCase(Editable, Base):
    __tablename__ = "risk_cases"
    __table_args__ = (
        Index(
            "one_open_case",
            "org_id",
            "case_key",
            unique=True,
            postgresql_where=text("status IN ('OPEN', 'IN_REVIEW')"),
        ),
    )

    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    # Identifies the problem (for example rule + site + material), so repeats join one case.
    case_key: Mapped[str]
    title: Mapped[str]
    severity: Mapped[str] = choice(*SEVERITIES)
    status: Mapped[str] = choice("OPEN", "IN_REVIEW", "RESOLVED", "DISMISSED", default="OPEN")
    estimated_impact: Mapped[Decimal | None] = mapped_column(MONEY)
    assigned_to: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    resolved_at: Mapped[datetime | None]
    resolution_note: Mapped[str | None]


class RiskCaseSignal(Ledger, Base):
    __tablename__ = "risk_case_signals"
    __table_args__ = (UniqueConstraint("org_id", "risk_case_id", "risk_signal_id"),)

    risk_case_id: Mapped[uuid.UUID] = ref("risk_cases")
    risk_signal_id: Mapped[uuid.UUID] = ref("risk_signals")


class Approval(Ledger, Base):
    """One decision by one person. A changed mind is a new row."""

    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_entity", "org_id", "entity_type", "entity_id"),)

    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    decision: Mapped[str] = choice("APPROVED", "REJECTED")
    decided_by: Mapped[uuid.UUID] = ref("users")
    risk_case_id: Mapped[uuid.UUID | None] = ref("risk_cases", nullable=True)
    note: Mapped[str | None]


class ChangeEvent(Ledger, Base):
    """Audit trail of changes to editable rows."""

    __tablename__ = "change_events"
    __table_args__ = (
        CheckConstraint("actor_type <> 'USER' OR actor_user_id IS NOT NULL", name="user_actor_named"),
        Index("ix_change_events_entity", "org_id", "entity_type", "entity_id", "created_at"),
    )

    actor_type: Mapped[str] = choice("USER", "SYSTEM", "IMPORT")
    actor_user_id: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    action: Mapped[str] = choice("CREATE", "UPDATE", "DELETE")
    before: Mapped[dict[str, Any] | None] = json_object(nullable=True)
    after: Mapped[dict[str, Any] | None] = json_object(nullable=True)
    request_id: Mapped[str | None]


# =========================================================================== 7. Workforce and funding (8)
class Worker(Importable, Base):
    __tablename__ = "workers"
    __table_args__ = (
        CheckConstraint("daily_wage >= 0", name="daily_wage_not_negative"),
        Index("ix_workers_skill", "org_id", "skill_code", "status"),
    )

    full_name: Mapped[str]
    # A key of contracts/config/skill_synonyms.json.
    skill_code: Mapped[str]
    phone: Mapped[str | None]
    daily_wage: Mapped[Decimal] = mapped_column(MONEY)
    home_site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    joined_on: Mapped[date | None]
    status: Mapped[str] = choice("ACTIVE", "INACTIVE", default="ACTIVE")


class SiteAssignment(Editable, Base):
    __tablename__ = "site_assignments"
    __table_args__ = (
        CheckConstraint(
            "day_fraction = CASE shift_slot WHEN 'FULL' THEN 1 ELSE 0.5 END", name="day_fraction_matches_slot"
        ),
        no_double_booking("no_worker_double_booking", "worker_id"),
        Index("ix_site_assignments_day", "org_id", "site_id", "work_date"),
    )

    worker_id: Mapped[uuid.UUID] = ref("workers")
    site_id: Mapped[uuid.UUID] = ref("sites")
    task_id: Mapped[uuid.UUID | None] = ref("tasks_boq", nullable=True)
    work_date: Mapped[date]
    shift_slot: Mapped[str] = choice(*SHIFT_SLOTS, default="FULL")
    day_fraction: Mapped[Decimal] = mapped_column(Numeric(2, 1), server_default=text("1"))
    status: Mapped[str] = choice("PLANNED", "CONFIRMED", "CANCELLED", default="PLANNED")
    assigned_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)


class AttendanceLog(Reversible, Base):
    """A named worker, or an anonymous head count for a gang."""

    __tablename__ = "attendance_logs"
    __table_args__ = (
        CheckConstraint("worker_id IS NULL OR head_count = 1", name="named_worker_counts_once"),
        CheckConstraint("head_count > 0", name="head_count_positive"),
        Index("ix_attendance_logs_day", "org_id", "site_id", "work_date"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    worker_id: Mapped[uuid.UUID | None] = ref("workers", nullable=True)
    skill_code: Mapped[str]
    head_count: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    work_date: Mapped[date]
    shift_slot: Mapped[str] = choice(*SHIFT_SLOTS, default="FULL")
    status: Mapped[str] = choice("PRESENT", "ABSENT")
    source: Mapped[str] = choice("VOICE", "WHATSAPP", "WEB", "IMPORT")
    logged_by: Mapped[uuid.UUID] = ref("users")


class FundingTranche(Importable, Base):
    __tablename__ = "funding_tranches"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("status <> 'RECEIVED' OR received_on IS NOT NULL", name="received_has_date"),
    )

    project_id: Mapped[uuid.UUID] = ref("projects")
    name: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(MONEY)
    expected_on: Mapped[date]
    received_on: Mapped[date | None]
    status: Mapped[str] = choice("EXPECTED", "DELAYED", "RECEIVED", "CANCELLED", default="EXPECTED")


class PaymentObligation(Editable, Base):
    __tablename__ = "payment_obligations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        approved_has_approver(),
        Index("ix_payment_obligations_due", "org_id", "status", "due_on"),
    )

    project_id: Mapped[uuid.UUID | None] = ref("projects", nullable=True)
    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    obligation_type: Mapped[str] = choice("WAGES", "VENDOR_BILL", "RENTAL", "OTHER")
    vendor_bill_id: Mapped[uuid.UUID | None] = ref("vendor_bills", nullable=True)
    funding_tranche_id: Mapped[uuid.UUID | None] = ref("funding_tranches", nullable=True)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    due_on: Mapped[date]
    status: Mapped[str] = choice("PENDING", "APPROVED", "PAID", "CANCELLED", default="PENDING")
    approved_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    approved_at: Mapped[datetime | None]
    paid_on: Mapped[date | None]


class RipplePreview(Editable, Base):
    """A what-if result. Previews can be stacked through parent_preview_id."""

    __tablename__ = "ripple_previews"
    __table_args__ = (CheckConstraint("parent_preview_id <> id", name="parent_differs"),)

    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    trigger_type: Mapped[str] = choice(
        "WORKER_ABSENCE",
        "MATERIAL_SHORTAGE",
        "DELIVERY_DELAY",
        "EQUIPMENT_BREAKDOWN",
        "FUNDING_DELAY",
        "SCHEDULE_CHANGE",
        "COMPOSABLE",
    )
    priority_mode: Mapped[str] = choice("BALANCED", "COST", "SCHEDULE", default="BALANCED")
    parent_preview_id: Mapped[uuid.UUID | None] = ref("ripple_previews", nullable=True)
    scenario: Mapped[dict[str, Any]] = json_object()
    result: Mapped[dict[str, Any]] = json_object()
    cost_delta: Mapped[Decimal | None] = mapped_column(MONEY)
    delay_days: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    status: Mapped[str] = choice("PREVIEW", "APPLIED", "DISCARDED", "EXPIRED", default="PREVIEW")
    requested_by: Mapped[uuid.UUID] = ref("users")
    expires_at: Mapped[datetime | None]


class DailyBrief(Editable, Base):
    __tablename__ = "daily_briefs"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "brief_date", "lang", postgresql_nulls_not_distinct=True),
    )

    # NULL is the brief for the whole organisation.
    site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    brief_date: Mapped[date]
    lang: Mapped[str] = choice(*LANGUAGES)
    content: Mapped[dict[str, Any]] = json_object()
    narration: Mapped[str | None]


class DeliveryHandshake(Ledger, Base):
    __tablename__ = "delivery_handshakes"
    __table_args__ = (UniqueConstraint("org_id", "purchase_order_id", "vehicle_no", "step", "occurred_at"),)

    purchase_order_id: Mapped[uuid.UUID] = ref("purchase_orders")
    site_id: Mapped[uuid.UUID] = ref("sites")
    receipt_id: Mapped[uuid.UUID | None] = ref("receipts", nullable=True)
    step: Mapped[str] = choice("DISPATCHED", "ARRIVED", "ACCEPTED", "REJECTED")
    occurred_at: Mapped[datetime]
    vehicle_no: Mapped[str | None]
    media_id: Mapped[uuid.UUID | None] = ref("media_evidence", nullable=True)
    confirmed_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)


# =========================================================================== 8. Integrations (6)
class TallyExport(Editable, Base):
    __tablename__ = "tally_exports"
    __table_args__ = (CheckConstraint("period_end >= period_start", name="dates_in_order"),)

    period_start: Mapped[date]
    period_end: Mapped[date]
    status: Mapped[str] = choice("QUEUED", "RUNNING", "READY", "FAILED", default="QUEUED")
    storage_key: Mapped[str | None]
    error: Mapped[str | None]
    requested_by: Mapped[uuid.UUID] = ref("users")


class TallyExportItem(Editable, Base):
    __tablename__ = "tally_export_items"
    __table_args__ = (UniqueConstraint("org_id", "tally_export_id", "entity_type", "entity_id"),)

    tally_export_id: Mapped[uuid.UUID] = ref("tally_exports")
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    voucher_type: Mapped[str]
    voucher_no: Mapped[str | None]
    amount: Mapped[Decimal] = mapped_column(MONEY)


class WhatsappMessage(Editable, Base):
    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        # Meta redelivers webhooks; this makes handling one twice impossible.
        UniqueConstraint("wa_message_id", "direction"),
    )

    # NULL for an outbound message until Meta returns its ID.
    wa_message_id: Mapped[str | None]
    direction: Mapped[str] = choice("INBOUND", "OUTBOUND")
    user_id: Mapped[uuid.UUID | None] = ref("users", nullable=True)
    phone: Mapped[str]
    message_type: Mapped[str]
    body: Mapped[str | None]
    media_id: Mapped[uuid.UUID | None] = ref("media_evidence", nullable=True)
    status: Mapped[str] = choice("RECEIVED", "QUEUED", "SENT", "DELIVERED", "READ", "FAILED")
    payload: Mapped[dict[str, Any]] = json_object()


class ImportBatch(Editable, Base):
    __tablename__ = "import_batches"

    source_type: Mapped[str] = choice("CSV", "JSON", "XLSX")
    file_name: Mapped[str]
    sha256: Mapped[str]
    status: Mapped[str] = choice("PENDING", "VALIDATED", "APPLIED", "FAILED", default="PENDING")
    row_counts: Mapped[dict[str, Any]] = json_object()
    errors: Mapped[dict[str, Any]] = json_object()
    imported_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)


class IdempotencyKey(Tenant, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("org_id", "scope", "key"),
        Index("ix_idempotency_keys_expiry", "expires_at"),
    )

    scope: Mapped[str]
    key: Mapped[str]
    request_hash: Mapped[str]
    response_status: Mapped[int | None] = mapped_column(SmallInteger)
    response_body: Mapped[dict[str, Any] | None] = json_object(nullable=True)
    expires_at: Mapped[datetime]


class OutboxEvent(Tenant, Base):
    """Written with the business change; app/outbox.py turns each row into a Celery task."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_unpublished",
            "available_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )

    # Doubles as the Celery task name.
    event_type: Mapped[str]
    queue: Mapped[str] = choice("interactive", "documents", "rules", "exports")
    aggregate_type: Mapped[str]
    aggregate_id: Mapped[uuid.UUID]
    payload: Mapped[dict[str, Any]] = json_object()
    available_at: Mapped[datetime] = now()
    published_at: Mapped[datetime | None]


# =========================================================================== 9. Extensions (4)
class UserPreference(Editable, Base):
    __tablename__ = "user_preferences"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id"),
        CheckConstraint("vad_silence_ms BETWEEN 200 AND 5000", name="vad_silence_range"),
        CheckConstraint("voice_speed BETWEEN 0.5 AND 2", name="voice_speed_range"),
    )

    user_id: Mapped[uuid.UUID] = ref("users")
    theme: Mapped[str] = choice("SYSTEM", "LIGHT", "DARK", default="SYSTEM")
    # An accent key of contracts/design-tokens.json.
    accent: Mapped[str] = mapped_column(server_default="primary_coral")
    auto_speak_replies: Mapped[bool] = flag(True)
    hands_free_followup: Mapped[bool] = flag()
    vad_silence_ms: Mapped[int] = mapped_column(Integer, server_default=text("900"))
    voice_speed: Mapped[Decimal] = mapped_column(Numeric(3, 2), server_default=text("1.0"))
    preferred_voice_lang: Mapped[str] = choice(*LANGUAGES, default="hi")
    high_contrast_field_mode: Mapped[bool] = flag()


class SiteEquipment(Importable, Base):
    __tablename__ = "site_equipment"
    __table_args__ = (CheckConstraint("daily_rental_alt_cost >= 0", name="rental_cost_not_negative"),)

    name: Mapped[str]
    equipment_type: Mapped[str]
    home_site_id: Mapped[uuid.UUID | None] = ref("sites", nullable=True)
    is_shared: Mapped[bool] = flag()
    status: Mapped[str] = choice(
        "AVAILABLE", "IN_USE", "BREAKDOWN", "MAINTENANCE", "RETIRED", default="AVAILABLE"
    )
    # What renting a replacement would cost per day; used when weighing scenarios.
    daily_rental_alt_cost: Mapped[Decimal | None] = mapped_column(MONEY)
    operator_worker_id: Mapped[uuid.UUID | None] = ref("workers", nullable=True)


class EquipmentAssignment(Editable, Base):
    __tablename__ = "equipment_assignments"
    __table_args__ = (
        no_double_booking("no_equipment_double_booking", "equipment_id"),
        Index("ix_equipment_assignments_day", "org_id", "site_id", "work_date"),
    )

    equipment_id: Mapped[uuid.UUID] = ref("site_equipment")
    site_id: Mapped[uuid.UUID] = ref("sites")
    task_id: Mapped[uuid.UUID | None] = ref("tasks_boq", nullable=True)
    work_date: Mapped[date]
    shift_slot: Mapped[str] = choice(*SHIFT_SLOTS, default="FULL")
    status: Mapped[str] = choice("PLANNED", "CONFIRMED", "CANCELLED", default="PLANNED")
    assigned_by: Mapped[uuid.UUID | None] = ref("users", nullable=True)


class SiteExpense(Reversible, Base):
    __tablename__ = "site_expenses"
    __table_args__ = (
        signed_quantity("amount"),
        Index("ix_site_expenses_day", "org_id", "site_id", "expense_date"),
    )

    site_id: Mapped[uuid.UUID] = ref("sites")
    expense_date: Mapped[date]
    category: Mapped[str] = choice("DIESEL", "FREIGHT", "WATER", "MEDICAL_MISC", "OTHER")
    amount: Mapped[Decimal] = mapped_column(MONEY)
    petty_cash_flag: Mapped[bool] = flag()
    paid_to: Mapped[str | None]
    vendor_id: Mapped[uuid.UUID | None] = ref("vendors", nullable=True)
    media_id: Mapped[uuid.UUID | None] = ref("media_evidence", nullable=True)
    note: Mapped[str | None]
    logged_by: Mapped[uuid.UUID] = ref("users")


# --------------------------------------------------------------------------- finishing touches
def _link_tenant_tables(metadata: MetaData) -> None:
    """Turns ref() markers into composite foreign keys, with the indexes they need."""
    tables = metadata.tables
    links = [(table, column) for table in tables.values() for column in table.columns if "ref" in column.info]
    for name in sorted({column.info["ref"] for _, column in links}):
        parent = tables[name]
        parent.append_constraint(UniqueConstraint(parent.c.org_id, parent.c.id))
    for table, column in links:
        parent = tables[column.info["ref"]]
        table.append_constraint(
            ForeignKeyConstraint(
                [table.c.org_id, column],
                [parent.c.org_id, parent.c.id],
                name=f"fk_{table.name}_{column.name}",
            )
        )
        if not column.info.get("indexed"):
            Index(f"ix_{table.name}_{column.name}", table.c.org_id, column)
    for table in tables.values():
        if "external_key" in table.c:
            Index(
                f"uq_{table.name}_external_key",
                table.c.org_id,
                table.c.external_key,
                unique=True,
                postgresql_where=text("external_key IS NOT NULL"),
            )


def _add_choice_checks(metadata: MetaData) -> None:
    for table in metadata.tables.values():
        for column in table.columns:
            if "choices" in column.info:
                allowed = ", ".join(f"'{value}'" for value in column.info["choices"])
                table.append_constraint(
                    CheckConstraint(f"{column.name} IN ({allowed})", name=f"{column.name}_valid")
                )


_add_choice_checks(Base.metadata)
_link_tenant_tables(Base.metadata)

GLOBAL_TABLES = frozenset({"roles", "units"})
LEDGER_TABLES = frozenset(
    mapper.local_table.name  # type: ignore[attr-defined]
    for mapper in Base.registry.mappers
    if getattr(mapper.class_, "__ledger__", False)
)
