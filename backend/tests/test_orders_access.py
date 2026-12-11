"""Orders page (/api/po-view) access: staff `user`/`manager` can open it and see
only their own POs (owned lines + assigned suppliers); admins see everything;
viewers and portal accounts are refused; cancelling and the admin-only
helpers stay admin-only. In-memory SQLite — production data untouched."""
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
                                     supplier_po_no=po, supplier_name=name, owner_emp_code=owner))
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

    def test_cancel_and_admin_helpers_stay_admin_only(self):
        self.as_user(self.user)
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E1-A").one().id
        for method, path in (
            ("POST", f"/api/po-view/lines/{rec_id}/request-cancel"),
            ("POST", "/api/po-view/pos/PO-E1-A/request-cancel"),
            ("GET", "/api/po-view/line-owners"),
            ("GET", "/api/po-view/cancel-requests"),
            ("GET", "/api/po-view/cancel-requests/export"),
        ):
            r = self.client.request(method, path, json={"remark": "x"} if method == "POST" else None)
            self.assertEqual(r.status_code, 403, f"{method} {path}: {r.status_code}")
        # The line was not touched.
        self.db.expire_all()
        rec = self.db.get(ProcurementRecord, rec_id)
        self.assertIsNone(rec.cancellation_status)

    def test_admin_can_still_cancel(self):
        rec_id = self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-E2-B").one().id
        r = self.client.post(f"/api/po-view/lines/{rec_id}/request-cancel", json={"remark": "dup"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.get("/api/po-view/line-owners").status_code, 200)


if __name__ == "__main__":
    unittest.main()
