"""PO release gate.

A PO arriving from the CRM API is PENDING and hidden from the supplier until an
employee releases it. Only CRM-approved POs reach the approval list. Lines from
before the gate stay visible; a hold needs a reason; a line added later to a
released PO is released with it; the Communication Hub lists only released POs.

DB-backed with in-memory SQLite (production data untouched).
"""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_po_release_gate.sqlite")

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import AppSetting, Notification, ProcurementRecord, SupplierMaster  # noqa: E402,F401
from app.routers import communication_hub as hub  # noqa: E402
from app.routers import po_approvals as pa  # noqa: E402
from app.routers import portal  # noqa: E402
from app.services import po_release_service as svc  # noqa: E402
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


def _line(db, po, material, *, ref=None, status="APPROVED", release=None, owner="EMP1"):
    r = ProcurementRecord(
        crm_no=f"CRM-{po}-{material}", supplier_po_no=po, po_short_ref=ref, material_name=material,
        supplier_name=ACME, signal="GREEN", po_status=status, qty=10, rate=5,
        shipment_date=datetime(2026, 12, 20), owner_emp_code=owner, release_status=release,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _setup(db):
    s = SupplierMaster(supplier_name=ACME, is_active=True)
    db.add(s)
    db.commit()
    db.refresh(s)
    sup = user_service.create_user(db, email="sup@acme.com", password="x" * 8, role=Role.SUPPLIER, supplier_id=s.id)
    emp = user_service.create_user(db, email="emp1@x.com", password="x" * 8, role=Role.EMPLOYEE, emp_code="EMP1")
    other = user_service.create_user(db, email="emp2@x.com", password="x" * 8, role=Role.EMPLOYEE, emp_code="EMP2")
    return s, sup, emp, other


def _portal_pos(db, sup):
    return {p.supplier_po_no for p in portal.list_pos(user=sup, db=db).items}


def _pending(db, user, status="PENDING"):
    return pa.emp_list(status=status, search=None, db=db, user=user)


class PoReleaseGateTests(unittest.TestCase):
    def test_go_live_keeps_old_pos_and_holds_crm_unapproved(self):
        with _temp_db() as db:
            _, sup, emp, _ = _setup(db)
            _line(db, "001", "DRILL")                           # old, CRM-approved
            late = _line(db, "002", "TAP", status="NOT APPROVED")  # old, not yet approved
            self.assertTrue(svc.ensure_gate_ready(db))
            self.assertFalse(svc.ensure_gate_ready(db))         # once only
            db.refresh(late)
            self.assertEqual(late.release_status, "PENDING")
            self.assertEqual(_portal_pos(db, sup), {"001"})

            # Not in the approval list until the CRM approves it.
            self.assertEqual(_pending(db, emp).items, [])
            late.po_status = "APPROVED"
            db.commit()
            self.assertEqual([g.po_ref for g in _pending(db, emp).items], ["002"])
            self.assertEqual(_portal_pos(db, sup), {"001"})

    def test_release_shows_po_to_supplier_and_notifies(self):
        with _temp_db() as db:
            s, sup, emp, other = _setup(db)
            svc.ensure_gate_ready(db)
            _line(db, "012736", "DRILL", ref="2627-1", release="PENDING")
            _line(db, "012736", "TAP", ref="2627-1", release="PENDING")
            self.assertEqual(_portal_pos(db, sup), set())

            groups = _pending(db, emp).items
            self.assertEqual(len(groups), 1)
            self.assertEqual((groups[0].po_ref, len(groups[0].lines), groups[0].value), ("2627-1", 2, 100.0))
            self.assertEqual(_pending(db, other).items, [])  # not their PO

            # Another employee cannot release it.
            self.assertEqual(pa.emp_release(pa.PoReleaseIn(keys=[groups[0].key]), db=db, user=other).done, [])
            self.assertEqual(_portal_pos(db, sup), set())

            res = pa.emp_release(pa.PoReleaseIn(keys=[groups[0].key]), db=db, user=emp)
            self.assertEqual(res.done, [groups[0].key])
            self.assertEqual(_portal_pos(db, sup), {"012736"})
            note = db.scalar(select(Notification).where(Notification.user_id == sup.id))
            self.assertEqual(note.type, "PO_RELEASED")
            released = _pending(db, emp, "RELEASED").items
            self.assertEqual((len(released), released[0].decided_by), (1, "emp1@x.com"))

    def test_hold_needs_reason_and_can_be_released_later(self):
        with _temp_db() as db:
            _, sup, emp, _ = _setup(db)
            svc.ensure_gate_ready(db)
            _line(db, "003", "DRILL", release="PENDING")
            key = _pending(db, emp).items[0].key
            with self.assertRaises(Exception):
                pa.emp_hold(pa.PoHoldIn(key=key, reason="  "), db=db, user=emp)
            pa.emp_hold(pa.PoHoldIn(key=key, reason="Rate not final"), db=db, user=emp)
            held = _pending(db, emp, "ON_HOLD").items
            self.assertEqual((len(held), held[0].reason), (1, "Rate not final"))
            self.assertEqual(_portal_pos(db, sup), set())
            pa.emp_release(pa.PoReleaseIn(keys=[key]), db=db, user=emp)
            self.assertEqual(_portal_pos(db, sup), {"003"})

    def test_line_added_to_released_po_is_released_with_it(self):
        with _temp_db() as db:
            _, sup, emp, _ = _setup(db)
            svc.ensure_gate_ready(db)
            _line(db, "004", "DRILL", ref="2627-9", release="RELEASED")
            new = _line(db, "005", "TAP", ref="2627-9", release="PENDING")  # same vendor PO, new counter
            self.assertEqual(svc.sync_pending(db)["auto_released"], 1)
            db.refresh(new)
            self.assertEqual(new.release_status, "RELEASED")
            self.assertEqual(_pending(db, emp).items, [])

    def test_hub_lists_only_released_pos(self):
        with _temp_db() as db:
            s, _, _, _ = _setup(db)
            svc.ensure_gate_ready(db)
            _line(db, "006", "DRILL", release="RELEASED")
            _line(db, "007", "TAP", release="PENDING")
            _line(db, "008", "BIT", status="NOT APPROVED")
            pos = {p["supplier_po_no"] for p in hub._pos_for_supplier(db, s.id, ACME)}
            self.assertEqual(pos, {"006"})

    def test_staff_list_shows_only_own_pos_with_created_by(self):
        from app.models.supplier_assignment import SupplierAssignment
        from app.services import staff_scope

        with _temp_db() as db:
            s, _sup, _emp, _other = _setup(db)
            mgr = user_service.create_user(db, email="mgr@x.com", password="x" * 8, role=Role.MANAGER,
                                           emp_code="EMP1", full_name="Ravi Kumar")
            admin = user_service.create_user(db, email="admin@x.com", password="x" * 8, role=Role.ADMIN)
            # ACME is assigned to the manager, yet EMP2's PO must not show for them.
            db.add(SupplierAssignment(supplier_id=s.id, user_id=mgr.id))
            db.commit()
            _line(db, "101", "Bolt", release="PENDING", owner="EMP1")
            _line(db, "102", "Nut", release="PENDING", owner="EMP2")

            def refs(user):
                res = pa.staff_list(status="PENDING", mine=False, search=None, db=db, user=user,
                                    scope=staff_scope.for_user(db, user))
                return {g.po_ref: g.created_by for g in res.items}

            self.assertEqual(refs(mgr), {"101": "Ravi Kumar"})
            self.assertEqual(refs(admin), {"101": "Ravi Kumar", "102": "emp2@x.com"})


if __name__ == "__main__":
    unittest.main()
