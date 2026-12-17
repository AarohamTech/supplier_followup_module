"""Orders page (/api/po-view) access: staff `user`/`manager` can open it and see
only their own POs (owned lines + assigned suppliers); admins see everything;
viewers and portal accounts are refused. Users/managers can request
cancellation of their OWN lines only; the cancel-requests list, owner list
and PDF stay admin-only. In-memory SQLite — production data untouched."""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_orders_access.sqlite")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.deps import get_current_user  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ProcurementRecord, SupplierMaster  # noqa: E402,F401
from app.models.supplier_assignment import SupplierAssignment  # noqa: E402
from app.services import user_service  # noqa: E402


class OrdersAccessTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", future=True, poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        db = self.db

        def line(po, name, owner):
            db.add(ProcurementRecord(crm_no=f"CRM-{po}", material_name="Widget",
                                     supplier_po_no=po, supplier_name=name, owner_emp_code=owner,
                                     # ERP line keys, required to raise a cancel request
                                     ref_trn_no="118262770111000001", cust_material_code=1010000001,
                                     po_trn_no="102262770111000001", po_material_code=1010000002))
        line("PO-E1-A", "ACME TOOLS", "E1")   # owned by E1
        line("PO-E2-A", "ACME TOOLS", "E2")   # same supplier, other owner
        line("PO-E2-B", "BETA PARTS", "E2")   # other owner, other supplier
        line("PO-E3-G", "GAMMA METALS", "E3")  # assigned supplier for the manager
        gamma = SupplierMaster(supplier_name="GAMMA METALS", is_active=True)
        db.add(gamma)
        db.commit()

        def staff(name, role, emp=None):
            return user_service.create_user(db, email=f"{name}@corp.com", password="x" * 8,
                                            role=role, emp_code=emp, username=name)
        self.admin = staff("boss", "admin")
        self.user = staff("asha", "user", "E1")
        self.manager = staff("mohan", "manager", "E9")
        self.viewer = staff("vik", "viewer", "E1")
        db.add(SupplierAssignment(supplier_id=gamma.id, user_id=self.manager.id))
        db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.as_user(self.admin)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def as_user(self, u):
        app.dependency_overrides[get_current_user] = lambda: u

    def lines(self, **params):
        r = self.client.get("/api/po-view/lines", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return sorted(i["supplier_po_no"] for i in r.json()["items"])

    def pos(self):
        r = self.client.get("/api/po-view/pos")
        self.assertEqual(r.status_code, 200, r.text)
        return sorted(i["supplier_po_no"] for i in r.json()["items"])

    # ── who sees what ────────────────────────────────────────────────────
    def test_admin_sees_every_order(self):
        self.assertEqual(self.lines(), ["PO-E1-A", "PO-E2-A", "PO-E2-B", "PO-E3-G"])
        self.assertEqual(self.pos(), ["PO-E1-A", "PO-E2-A", "PO-E2-B", "PO-E3-G"])

    def test_user_sees_only_their_own_orders(self):
        self.as_user(self.user)
        self.assertEqual(self.lines(), ["PO-E1-A"])
        self.assertEqual(self.pos(), ["PO-E1-A"])
        # Searching or filtering can't reach other people's POs.
        self.assertEqual(self.lines(search="PO-E2"), [])
        self.assertEqual(self.lines(owner="E2"), [])

    def test_manager_sees_owned_plus_assigned_suppliers(self):
        self.as_user(self.manager)  # owns nothing, assigned GAMMA METALS
        self.assertEqual(self.lines(), ["PO-E3-G"])

    def test_po_detail_is_scoped(self):
        self.as_user(self.user)
        ok = self.client.get("/api/po-view/pos/PO-E1-A/detail")
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(self.client.get("/api/po-view/pos/PO-E2-A/detail").status_code, 404)

    # ── who is refused ───────────────────────────────────────────────────
    def test_viewer_is_refused(self):
        self.as_user(self.viewer)
        self.assertEqual(self.client.get("/api/po-view/lines").status_code, 403)

    def _status(self, po):
        self.db.expire_all()
        return [r.cancellation_status for r in
                self.db.query(ProcurementRecord).filter_by(supplier_po_no=po).all()]

    def test_user_can_cancel_their_own_line(self):
        self.as_user(self.user)
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E1-A").one().id
        r = self.client.post(f"/api/po-view/lines/{rec_id}/request-cancel", json={"remark": "not needed"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["cancellation_status"], "PENDING")
        self.db.expire_all()
        rec = self.db.get(ProcurementRecord, rec_id)
        self.assertEqual(rec.cancellation_status, "PENDING")
        # Recorded as the employee code (the ERP request's CreatedBy); email only without one.
        self.assertEqual(rec.cancel_requested_by, "E1")
        self.assertEqual(rec.cancel_remark, "not needed")

    def test_user_can_cancel_their_own_whole_po(self):
        self.as_user(self.user)
        r = self.client.post("/api/po-view/pos/PO-E1-A/request-cancel", json={"remark": "x"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._status("PO-E1-A"), ["PENDING"])

    def test_user_cannot_cancel_someone_elses_order(self):
        self.as_user(self.user)
        other = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E2-A").one().id
        r = self.client.post(f"/api/po-view/lines/{other}/request-cancel", json={"remark": "x"})
        self.assertEqual(r.status_code, 404, r.text)
        r = self.client.post("/api/po-view/pos/PO-E2-B/request-cancel", json={"remark": "x"})
        self.assertEqual(r.status_code, 404, r.text)
        self.assertEqual(self._status("PO-E2-A"), [None])
        self.assertEqual(self._status("PO-E2-B"), [None])

    def test_multi_line_request_is_scoped_too(self):
        self.as_user(self.user)
        mine = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E1-A").one().id
        other = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E2-A").one().id
        r = self.client.post("/api/po-view/cancel-requests", json={"line_ids": [mine, other], "remark": "x"})
        self.assertEqual(r.status_code, 404, r.text)
        self.assertEqual(r.json()["detail"]["lines"], [{"LineId": other, "reason": "not found"}])
        self.assertEqual(self._status("PO-E1-A"), [None])  # nothing marked
        r = self.client.post("/api/po-view/cancel-requests", json={"line_ids": [mine], "remark": "x"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertTrue(r.json()["request_id"].startswith("HC-CXL-"))
        self.assertEqual(self._status("PO-E1-A"), ["PENDING"])

    def test_request_detail_and_resend_are_admin_only(self):
        self.as_user(self.user)
        self.assertEqual(self.client.get("/api/po-view/cancel-requests/HC-CXL-X").status_code, 403)
        self.assertEqual(self.client.post("/api/po-view/cancel-requests/HC-CXL-X/resend").status_code, 403)
        self.assertEqual(self.client.get("/api/po-view/cancel-requests/HC-CXL-X/erp-payload").status_code, 403)
        self.assertEqual(self.client.get("/api/po-view/cancel-requests/erp-lines").status_code, 403)

    def test_admin_gets_erp_lines_not_a_request_lookup(self):
        r = self.client.get("/api/po-view/cancel-requests/erp-lines?status=all")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("lines", r.json())
        self.assertEqual(self.client.get("/api/po-view/cancel-requests/erp-lines?status=bogus").status_code, 422)

    def test_manager_can_cancel_assigned_supplier_line(self):
        self.as_user(self.manager)
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E3-G").one().id
        r = self.client.post(f"/api/po-view/lines/{rec_id}/request-cancel", json={"remark": "x"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._status("PO-E3-G"), ["PENDING"])

    def test_viewer_cannot_cancel(self):
        self.as_user(self.viewer)
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E1-A").one().id
        r = self.client.post(f"/api/po-view/lines/{rec_id}/request-cancel", json={"remark": "x"})
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(self._status("PO-E1-A"), [None])

    def test_admin_helpers_stay_admin_only(self):
        self.as_user(self.user)
        for path in ("/api/po-view/line-owners", "/api/po-view/cancel-requests",
                     "/api/po-view/cancel-requests/export"):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_admin_can_still_cancel(self):
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E2-B").one().id
        r = self.client.post(f"/api/po-view/lines/{rec_id}/request-cancel", json={"remark": "dup"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.get("/api/po-view/line-owners").status_code, 200)


if __name__ == "__main__":
    unittest.main()
