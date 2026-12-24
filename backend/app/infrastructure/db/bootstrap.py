"""Create the schema and a first owner, for local work and demos.

    python -m app.infrastructure.db.bootstrap --org "Shree Builders" \
        --owner-name "Asha Patil" --owner-phone +919800000001

Reads ``ADMIN_DATABASE_URL`` (a role that may create tables) and ``JWT_SECRET``. Prints the
owner's one-time enrolment code. Running it again keeps existing data and issues a new code if
the owner has not enrolled yet.
"""

from __future__ import annotations

import argparse
import os
import re
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import sqlalchemy as sa

from app.infrastructure.auth.security import HmacCodes
from app.infrastructure.db import schema as s


def sync_url(url: str) -> str:
    return re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+psycopg://", url)


def create_schema(conn: sa.Connection, app_role: str) -> None:
    env = (os.environ.get("APP_ENV") or os.environ.get("ENVIRONMENT") or "").strip().lower()
    if env == "production":
        raise RuntimeError(
            "bootstrap.create_schema is disabled in production; run 'alembic upgrade head' instead."
        )
    s.metadata.create_all(conn)
    for statement in s.security_statements(app_role):
        conn.exec_driver_sql(statement)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("--owner-name", required=True)
    parser.add_argument("--owner-phone", required=True)
    parser.add_argument("--app-role", default="nirmaan_app",
                        help="existing login role used by DATABASE_URL")
    args = parser.parse_args()
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", args.owner_phone):
        parser.error("--owner-phone must look like +919800000001")
    codes = HmacCodes(os.environ["JWT_SECRET"])
    now = datetime.now(UTC)
    engine = sa.create_engine(sync_url(os.environ["ADMIN_DATABASE_URL"]))
    with engine.begin() as conn:
        create_schema(conn, args.app_role)
        found = conn.execute(sa.text("SELECT user_id, org_id FROM auth_lookup(:p)"),
                             {"p": args.owner_phone}).one_or_none()
        org_id = found.org_id if found else uuid4()
        # Tables force row-level security even for their owner.
        conn.execute(sa.text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})
        if found:
            user_id = found.user_id
            status = conn.scalar(sa.select(s.users.c.status).where(s.users.c.id == user_id))
            if status != "INVITED":
                print("This owner has already enrolled. Nothing to do.")
                return
        else:
            user_id = uuid4()
            conn.execute(s.orgs.insert().values(id=org_id, name=args.org))
            conn.execute(s.users.insert().values(
                id=user_id, org_id=org_id, full_name=args.owner_name, phone=args.owner_phone,
                role="OWNER", status="INVITED",
            ))
        enrolment_id = uuid4()
        code = codes.enrolment(org_id, enrolment_id)
        conn.execute(s.enrolments.insert().values(
            id=enrolment_id, org_id=org_id, user_id=user_id, code_hash=codes.digest(code),
            expires_at=now + timedelta(hours=24),
        ))
    print("Send this to POST /api/v1/auth/enrol as enrol_code, with a 12+ character secret.")
    print(code)


if __name__ == "__main__":
    main()
