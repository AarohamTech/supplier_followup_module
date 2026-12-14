"""PO Approval table: Email Mapped / Supplier Email ID columns.

Read-only view of Email Master (``supplier_emails``): YES with every To address
of the supplier's active mappings, or NO / no addresses. Matched by supplier name
the same way the follow-up mailer finds recipients. In-memory SQLite.
"""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_po_approval_email_mapping.sqlite")

from sqlalchemy import create_engine, event, func, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import ProcurementRecord, SupplierMaster  # noqa: E402
from app.models.supplier_email import SupplierEmail  # noqa: E402
from app.routers import po_approvals as pa  # noqa: E402
from app.services import user_service  # noqa: E402


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        yield db, engine
    finally:
        db.close()
        engine.dispose()


def _supplier(db, name, *mappings):
    """mappings: (to_emails, is_active) tuples."""
    s = SupplierMaster(supplier_name=name, is_active=True)
    db.add(s)
    db.flush()
    for to, active in mappings:
        db.add(SupplierEmail(supplier_id=s.id, supplier_name=name, to_emails=to,
                             cc_emails=["buyer@internal.test"], is_active=active))
    db.commit()
    return s


def _po(db, supplier_name, po):
    db.add(ProcurementRecord(
        crm_no=f"CRM-{po}", supplier_po_no=po, po_short_ref=po, material_name="DRILL",
        supplier_name=supplier_name, signal="GREEN", po_status="APPROVED", qty=1, rate=1,
        shipment_date=datetime(2026, 12, 20), owner_emp_code="EMP1", release_status="PENDING",
    ))
    db.commit()


def _admin(db):
    return user_service.create_user(db, email="admin@x.com", password="x" * 8, role=Role.ADMIN, emp_code="EMP1")


def _rows(db, user):
    res = pa.staff_list(status="PENDING", mine=False, search=None, db=db, user=user, scope=None)
    return {g.po_ref: g for g in res.items}


class PoApprovalEmailMappingTests(unittest.TestCase):
    def test_columns(self):
        with _temp_db() as (db, _):
            _supplier(db, "ONE MAIL", (["a@one.test"], True))
            _supplier(db, "MANY MAILS",
                      (["x@many.test", "y@many.test"], True),
                      (["z@many.test", "X@many.test"], True))  # second active row, one duplicate
            _supplier(db, "NO MAPPING")
            _supplier(db, "ONLY INACTIVE", (["old@gone.test"], False))
            _supplier(db, "MIXED", (["old@mixed.test"], False), (["new@mixed.test"], True))
            for name, po in [("ONE MAIL", "P1"), ("MANY MAILS", "P2"), ("NO MAPPING", "P3"),
                             ("ONLY INACTIVE", "P4"), ("MIXED", "P5"), ("NOT IN MASTER", "P6"),
                             ("  one mail ", "P7")]:
                _po(db, name, po)
            rows = _rows(db, _admin(db))

            self.assertTrue(rows["P1"].email_mapped)
            self.assertEqual(rows["P1"].supplier_emails, ["a@one.test"])

            self.assertTrue(rows["P2"].email_mapped)
            self.assertEqual(rows["P2"].supplier_emails, ["x@many.test", "y@many.test", "z@many.test"])

            for ref in ("P3", "P4", "P6"):
                self.assertFalse(rows[ref].email_mapped, ref)
                self.assertEqual(rows[ref].supplier_emails, [], ref)

            # Inactive rows never contribute addresses.
            self.assertTrue(rows["P5"].email_mapped)
            self.assertEqual(rows["P5"].supplier_emails, ["new@mixed.test"])

            # Name matched case- and space-insensitively, like the follow-up mailer.
            self.assertTrue(rows["P7"].email_mapped)
            self.assertEqual(rows["P7"].supplier_emails, ["a@one.test"])

    def test_read_only_and_no_n_plus_one(self):
        with _temp_db() as (db, engine):
            admin = _admin(db)
            for i in range(3):
                _supplier(db, f"S{i}", ([f"s{i}@x.test"], True))
                _po(db, f"S{i}", f"P{i}")
            _rows(db, admin)  # warm-up: gate go-live and sync writes happen once
            before = db.scalar(select(func.count(SupplierEmail.id)))

            def count_mapping_queries(n_suppliers):
                seen: list[str] = []

                def hook(conn, cursor, statement, *a):
                    if "supplier_emails" in statement:
                        seen.append(statement)

                event.listen(engine, "before_cursor_execute", hook)
                try:
                    rows = _rows(db, admin)
                finally:
                    event.remove(engine, "before_cursor_execute", hook)
                self.assertEqual(len(rows), n_suppliers)
                return len(seen)

            few = count_mapping_queries(3)
            for i in range(3, 10):
                _supplier(db, f"S{i}", ([f"s{i}@x.test"], True))
                _po(db, f"S{i}", f"P{i}")
            _rows(db, admin)
            many = count_mapping_queries(10)
            self.assertEqual(few, 1)
            self.assertEqual(many, 1)
            self.assertEqual(db.scalar(select(func.count(SupplierEmail.id))), before + 7)


if __name__ == "__main__":
    unittest.main()
