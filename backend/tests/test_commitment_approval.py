"""Commitment-date approval workflow.

Portal dates become PENDING requests; approval writes the official date and
freezes the line; a change needs a reason and goes back to approval; rejects
need a reason; email dates on a frozen line are logged, never applied; the
employee approval list only shows the employee's own POs.

DB-backed with in-memory SQLite (production data untouched).
"""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import date, datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_commitment_approval.sqlite")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402,F401
    CommitmentRequest,
    CommunicationMessage,
    ProcurementRecord,
    SupplierMaster,
    SupplierMaterialCommitment,
    User,
)
from app.routers import commitment_approvals as ca  # noqa: E402
from app.routers import portal  # noqa: E402
from app.schemas.commitment_request import CommitmentApproveIn, CommitmentRejectIn  # noqa: E402
from app.schemas.portal import PortalCommitmentItem, PortalCommitmentSubmit  # noqa: E402
from app.services import commitment_approval_service as svc  # noqa: E402
from app.services import user_service  # noqa: E402

ACME = "ACME TOOLS"


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _setup(db):
    s = SupplierMaster(supplier_name=ACME, is_active=True)
    db.add(s)
    db.commit()
    db.refresh(s)
    sup = user_service.create_user(db, email="sup@acme.com", password="x" * 8, role=Role.SUPPLIER, supplier_id=s.id)
    emp = user_service.create_user(db, email="emp1@x.com", password="x" * 8, role=Role.EMPLOYEE, emp_code="EMP1")
    other = user_service.create_user(db, email="emp2@x.com", password="x" * 8, role=Role.EMPLOYEE, emp_code="EMP2")
    rec = ProcurementRecord(
        crm_no="CRM-1", supplier_po_no="012736", po_short_ref="2627-1", material_name="SC DRILL",
        supplier_name=ACME, signal="GREEN", po_status="APPROVED", qty=10,
        shipment_date=datetime(2026, 12, 15), owner_emp_code="EMP1",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return sup, emp, other, rec


def _submit(db, sup, rec, day, remark=None):
    return portal.submit_commitments(
        "012736",
        PortalCommitmentSubmit(items=[PortalCommitmentItem(
            procurement_record_id=rec.id, commitment_date=day, supplier_remark=remark)]),
        user=sup, db=db,
    )


def _official(db, rec):
    db.refresh(rec)
    d = rec.commitment_date
    return d.date() if isinstance(d, datetime) else d


class CommitmentApprovalTests(unittest.TestCase):
    def test_portal_date_waits_for_approval_then_freezes(self):
        with _temp_db() as db:
            sup, emp, _, rec = _setup(db)
            m = _submit(db, sup, rec, "2026-12-12")[0]
            self.assertEqual((m.approval_state, m.pending_date, m.frozen), ("PENDING", date(2026, 12, 12), False))
            self.assertIsNone(_official(db, rec))  # not applied before approval

            # A second date while one is pending is refused.
            with self.assertRaises(HTTPException) as ctx:
                _submit(db, sup, rec, "2026-12-13")
            self.assertEqual(ctx.exception.status_code, 400)

            req = db.scalar(select(CommitmentRequest))
            res = ca.emp_approve(CommitmentApproveIn(ids=[req.id]), db=db, user=emp)
            self.assertEqual(res.done, [req.id])
            self.assertEqual(_official(db, rec), date(2026, 12, 12))

            m = portal.po_materials("012736", user=sup, db=db)[0]
            self.assertEqual((m.approval_state, m.frozen), ("APPROVED", True))
            self.assertEqual(m.history[0].decided_by, "emp1@x.com")

    def test_change_after_approval_needs_reason_and_reapproval(self):
        with _temp_db() as db:
            sup, emp, _, rec = _setup(db)
            _submit(db, sup, rec, "2026-12-12")
            ca.emp_approve(CommitmentApproveIn(ids=[db.scalar(select(CommitmentRequest)).id]), db=db, user=emp)

            with self.assertRaises(HTTPException):
                _submit(db, sup, rec, "2026-12-18")  # no reason
            m = _submit(db, sup, rec, "2026-12-18", remark="Mill delay")[0]
            self.assertEqual(m.approval_state, "PENDING")
            self.assertEqual(_official(db, rec), date(2026, 12, 12))  # still the frozen date
            change = m.history[-1]
            self.assertEqual((change.iteration, change.kind, change.previous_date, change.moved_days),
                             (2, "CHANGE", date(2026, 12, 12), 6))

    def test_reject_needs_reason_and_supplier_can_resubmit(self):
        with _temp_db() as db:
            sup, emp, _, rec = _setup(db)
            _submit(db, sup, rec, "2026-12-30")
            req = db.scalar(select(CommitmentRequest))
            with self.assertRaises(HTTPException):
                ca.emp_reject(req.id, CommitmentRejectIn(reason="  "), db=db, user=emp)
            ca.emp_reject(req.id, CommitmentRejectIn(reason="Too late for our line"), db=db, user=emp)
            m = portal.po_materials("012736", user=sup, db=db)[0]
            self.assertEqual((m.approval_state, m.last_rejection_reason), ("REJECTED", "Too late for our line"))
            self.assertIsNone(_official(db, rec))
            m = _submit(db, sup, rec, "2026-12-14")[0]
            self.assertEqual((m.approval_state, m.history[-1].iteration), ("PENDING", 2))

    def test_employee_sees_and_decides_only_own_pos(self):
        with _temp_db() as db:
            sup, emp, other, rec = _setup(db)
            _submit(db, sup, rec, "2026-12-12")
            self.assertEqual(len(ca.emp_list(status="PENDING", search=None, db=db, user=emp).items), 1)
            self.assertEqual(ca.emp_list(status="PENDING", search=None, db=db, user=other).items, [])
            req = db.scalar(select(CommitmentRequest))
            res = ca.emp_approve(CommitmentApproveIn(ids=[req.id]), db=db, user=other)
            self.assertEqual(res.done, [])
            self.assertIsNone(_official(db, rec))

    def test_email_date_on_frozen_line_is_logged_not_applied(self):
        with _temp_db() as db:
            sup, emp, _, rec = _setup(db)
            _submit(db, sup, rec, "2026-12-12")
            ca.emp_approve(CommitmentApproveIn(ids=[db.scalar(select(CommitmentRequest)).id]), db=db, user=emp)
            svc.record_email_not_applied(db, rec, supplier_id=None, proposed_date=date(2026, 12, 25),
                                         proposed_qty=None, supplier_status=None, supplier_remark="by mail")
            db.commit()
            self.assertEqual(_official(db, rec), date(2026, 12, 12))
            m = portal.po_materials("012736", user=sup, db=db)[0]
            self.assertEqual((m.history[-1].source, m.history[-1].status), ("EMAIL", "NOT_APPLIED"))
            self.assertEqual(m.approval_state, "APPROVED")


if __name__ == "__main__":
    unittest.main()
