"""Shared PO views: grouped list (all vs scoped), per-PO detail, admin router RBAC."""
import os
os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_po_view.sqlite")

import unittest
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main_mod
from app.database import Base, get_db
from app.models import CommunicationMessage, ProcurementRecord
from app.services import company_service, po_view_service as pv, user_service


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


def _po_line(db, *, crm, po="PO1", supplier="Acme", owner="E1", signal="GREEN"):
    db.add(ProcurementRecord(
        crm_no=crm, material_name=f"M-{crm}", supplier_po_no=po, supplier_name=supplier,
        owner_emp_code=owner, signal=signal,
        # ERP line keys, required to raise a cancel request
        ref_trn_no="118262770111000001", cust_material_code=1010000001,
        po_trn_no="102262770111000001", po_material_code=1010000002,
    ))
    db.commit()


class ServiceTests(unittest.TestCase):
    def test_list_groups_all_vs_scoped(self):
        with _temp_db() as db:
            _po_line(db, crm="C1", po="PO1", owner="E1")
            _po_line(db, crm="C2", po="PO1", owner="E1")   # same PO, groups into one
            _po_line(db, crm="C3", po="PO2", owner="E2")

            all_groups = pv.list_groups(db)
            self.assertEqual({g["supplier_po_no"] for g in all_groups}, {"PO1", "PO2"})
            po1 = [g for g in all_groups if g["supplier_po_no"] == "PO1"][0]
            self.assertEqual(po1["material_count"], 2)

            scoped = pv.list_groups(db, owner_emp_code="E1")
            self.assertEqual({g["supplier_po_no"] for g in scoped}, {"PO1"})

    def test_pagination_and_search(self):
        with _temp_db() as db:
            for i in range(1, 8):  # PO1..PO7, one line each
                _po_line(db, crm=f"C{i}", po=f"PO{i}", supplier="Acme")

            items, total = pv.grouped_pos(db, page=1, size=3)
            self.assertEqual(total, 7)
            self.assertEqual(len(items), 3)
            last, _ = pv.grouped_pos(db, page=3, size=3)
            self.assertEqual(len(last), 1)  # 7 groups → 3 + 3 + 1

            found, ftotal = pv.grouped_pos(db, search="PO5")
            self.assertEqual(ftotal, 1)
            self.assertEqual(found[0]["supplier_po_no"], "PO5")

    def test_po_detail_materials_and_messages(self):
        with _temp_db() as db:
            _po_line(db, crm="C1", po="PO1", supplier="Acme", owner="E1")
            db.add(CommunicationMessage(
                direction="INCOMING", status="RECEIVED", supplier_name="Acme",
                supplier_po_no="PO1", subject="Re: PO1", body="dispatch soon",
            ))
            db.commit()

            detail = pv.po_detail(db, supplier_po_no="PO1", supplier_name="Acme")
            self.assertEqual(len(detail["materials"]), 1)
            self.assertEqual(len(detail["messages"]), 1)
            self.assertEqual(detail["messages"][0]["direction"], "INCOMING")
            self.assertEqual(detail["messages"][0]["subject"], "Re: PO1")

            # owner scoping: E2 doesn't own PO1 -> None (404 upstream)
            self.assertIsNone(pv.po_detail(db, supplier_po_no="PO1", supplier_name="Acme", owner_emp_code="E2"))
            self.assertIsNotNone(pv.po_detail(db, supplier_po_no="PO1", supplier_name="Acme", owner_emp_code="E1"))


    def test_grouped_list_carries_the_vendor_po_ref(self):
        with _temp_db() as db:
            db.add(ProcurementRecord(crm_no="C1", material_name="M1", supplier_po_no="002616",
                                     supplier_name="Liftech", owner_emp_code="E1",
                                     po_short_ref="2627-001703"))
            db.add(ProcurementRecord(crm_no="C2", material_name="M2", supplier_po_no="002616",
                                     supplier_name="Liftech", owner_emp_code="E1",
                                     po_short_ref="2627-001703"))
            db.add(ProcurementRecord(crm_no="C3", material_name="M3", supplier_po_no="008508",
                                     supplier_name="Sew", owner_emp_code="E1"))
            db.commit()

            groups = {g["supplier_po_no"]: g for g in pv.list_groups(db, owner_emp_code="E1")}
            self.assertEqual(groups["002616"]["po_short_ref"], "2627-001703")
            self.assertEqual(groups["002616"]["po_ref_count"], 1)
            self.assertIsNone(groups["008508"]["po_short_ref"])

            # the vendor ref is searchable, since that is the number people know
            found, total = pv.grouped_pos(db, search="2627-0017")
            self.assertEqual(total, 1)
            self.assertEqual(found[0]["supplier_po_no"], "002616")


class CancelRequesterNameTests(unittest.TestCase):
    """Cancel Requests register: the line stores only the requester's emp code
    or email — the page needs the person's name."""

    def test_requester_name_resolved(self):
        from datetime import datetime

        from app.models.po_cancel_request import PoCancelRequest

        with _temp_db() as db:
            # Same emp code on an employee-portal account and a staff account: staff wins.
            user_service.create_user(db, email="emp11@x.com", password="secret123",
                                     full_name="Portal Copy", role="employee", emp_code="1010000011")
            user_service.create_user(db, email="ravi@x.com", password="secret123",
                                     full_name="Ravi Patil", role="user", emp_code="1010000011")
            user_service.create_user(db, email="neha@x.com", password="secret123",
                                     full_name="Neha Joshi", role="admin")
            db.add(PoCancelRequest(request_id="HC-CXL-1", created_by="9999", created_by_name="Old Leaver",
                                   line_ids=[], status="OPEN"))
            now = datetime(2026, 12, 20, 6, 30)

            def line(crm, by, rid=None):
                db.add(ProcurementRecord(crm_no=crm, material_name=f"M-{crm}", supplier_po_no="PO1",
                                         supplier_name="Acme", cancellation_status="PENDING",
                                         cancel_requested_by=by, cancel_requested_at=now,
                                         cancel_request_id=rid))
            line("C1", "1010000011")       # emp code → staff user's name
            line("C2", "NEHA@x.com")       # email, any case
            line("C3", "9999", "HC-CXL-1")  # no such user → name saved on the request
            line("C4", "unknown")          # nothing known → no name, code still shown
            db.commit()

            by_crm = {
                db.get(ProcurementRecord, r["procurement_record_id"]).crm_no: r
                for r in pv.cancel_requests(db)
            }
            self.assertEqual(by_crm["C1"]["cancel_requested_by_name"], "Ravi Patil")
            self.assertEqual(by_crm["C1"]["cancel_requested_by"], "1010000011")
            self.assertEqual(by_crm["C2"]["cancel_requested_by_name"], "Neha Joshi")
            self.assertEqual(by_crm["C3"]["cancel_requested_by_name"], "Old Leaver")
            self.assertIsNone(by_crm["C4"]["cancel_requested_by_name"])
            self.assertEqual(by_crm["C4"]["cancel_requested_by"], "unknown")


class RouterRbacTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        self.db = self.Session()
        company_service.seed_companies(self.db)
        main_mod.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(main_mod.app)

    def tearDown(self):
        main_mod.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def _token(self, email, role):
        user_service.create_user(self.db, email=email, password="secret123", full_name=role, role=role)
        r = self.client.post("/api/auth/login", json={"email": email, "password": "secret123"})
        return r.json()["access_token"]

    def test_admin_sees_all_staff_scoped_viewer_blocked(self):
        admin = self._token("admin@x.com", "admin")
        manager = self._token("mgr@x.com", "manager")
        viewer = self._token("view@x.com", "viewer")
        _po_line(self.db, crm="C1", po="PO1", owner="E1")

        ok = self.client.get("/api/po-view/pos", headers={"Authorization": f"Bearer {admin}"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(any(p["supplier_po_no"] == "PO1" for p in ok.json()["items"]))

        # Staff below admin may open Orders but only see their own POs (this
        # manager owns none and has no assigned suppliers), so they cannot
        # cancel someone else's PO either.
        scoped = self.client.get("/api/po-view/pos", headers={"Authorization": f"Bearer {manager}"})
        self.assertEqual(scoped.status_code, 200, scoped.text)
        self.assertEqual(scoped.json()["items"], [])
        no_cancel = self.client.post(
            "/api/po-view/pos/PO1/request-cancel?supplier_name=Acme",
            headers={"Authorization": f"Bearer {manager}"},
        )
        self.assertEqual(no_cancel.status_code, 404, no_cancel.text)

        blocked = self.client.get("/api/po-view/pos", headers={"Authorization": f"Bearer {viewer}"})
        self.assertEqual(blocked.status_code, 403, blocked.text)

        # cancel sets the whole PO pending
        cancel = self.client.post(
            "/api/po-view/pos/PO1/request-cancel?supplier_name=Acme",
            headers={"Authorization": f"Bearer {admin}"},
        )
        self.assertEqual(cancel.status_code, 200, cancel.text)
        self.assertEqual(cancel.json()["cancellation_status"], "PENDING")


if __name__ == "__main__":
    unittest.main()
