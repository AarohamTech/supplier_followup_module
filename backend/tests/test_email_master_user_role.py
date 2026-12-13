"""Email Master: the `user` role has the same access as admin (client request
2026-12-13) — add, edit, delete, change log and supplier portal logins.
Viewers stay read-only; portal accounts are refused; supplier-login actions
can never touch a staff account."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_email_master_user_role.sqlite")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models.supplier import SupplierMaster  # noqa: E402
from app.models.supplier_assignment import SupplierAssignment  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import company_service, supplier_account_service as svc, user_service  # noqa: E402

PW = "secret123"


class EmailMasterUserRoleTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                    poolclass=StaticPool, future=True)
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        company_service.seed_companies(self.db)
        main_mod.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(main_mod.app)
        self.patch = patch.object(svc, "send_credentials_email", return_value=False)
        self.patch.start()
        for role in ("admin", "manager", "user", "viewer"):
            user_service.create_user(self.db, email=f"{role}@x.com", password=PW, role=role)
        self.sup = SupplierMaster(supplier_name="ALFA TOOLINGS")
        self.other = SupplierMaster(supplier_name="BETA STEELS")  # not assigned to anyone
        self.db.add_all([self.sup, self.other])
        self.db.commit()
        # Non-admins work on the suppliers assigned to them (Supplier Assignments).
        for role in ("manager", "user"):
            u = self.db.query(User).filter_by(email=f"{role}@x.com").one()
            self.db.add(SupplierAssignment(user_id=u.id, supplier_id=self.sup.id))
        self.db.commit()

    def tearDown(self):
        self.patch.stop()
        main_mod.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def _h(self, role):
        r = self.client.post("/api/auth/login", json={"email": f"{role}@x.com", "password": PW})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _full_cycle(self, role):
        h = self._h(role)
        c = self.client
        r = c.post("/api/supplier-emails", headers=h,
                   json={"supplier_id": self.sup.id, "to_emails": [f"{role}.sales@alfatoolings.com"]})
        self.assertEqual(r.status_code, 201, f"{role} add: {r.text}")
        eid = r.json()["id"]
        r = c.put(f"/api/supplier-emails/{eid}", headers=h,
                  json={"supplier_id": self.sup.id, "to_emails": [f"{role}.sales@alfatoolings.com"],
                        "cc_emails": ["cc@alfatoolings.com"]})
        self.assertEqual(r.status_code, 200, f"{role} edit: {r.text}")
        self.assertEqual(c.get("/api/supplier-emails/audit", headers=h).status_code, 200, f"{role} audit")
        logins = c.get(f"/api/supplier-accounts?supplier_id={self.sup.id}", headers=h)
        self.assertEqual(logins.status_code, 200, f"{role} logins")
        login_id = logins.json()[0]["id"]
        self.assertEqual(c.post(f"/api/supplier-accounts/{login_id}/deactivate", headers=h).status_code, 200)
        self.assertEqual(c.post(f"/api/supplier-accounts/{login_id}/activate", headers=h).status_code, 200)
        self.assertEqual(c.post(f"/api/supplier-accounts/{login_id}/reset-password", headers=h).status_code, 200)
        self.assertEqual(c.delete(f"/api/supplier-emails/{eid}", headers=h).status_code, 204, f"{role} delete")

    def test_user_role_has_full_access(self):
        self._full_cycle("user")

    def test_manager_and_admin_still_have_full_access(self):
        self._full_cycle("manager")
        self._full_cycle("admin")

    def test_user_cannot_change_unassigned_supplier(self):
        a = self._h("admin")
        r = self.client.post("/api/supplier-emails", headers=a,
                             json={"supplier_id": self.other.id, "to_emails": ["sales@betasteels.com"]})
        self.assertEqual(r.status_code, 201, r.text)
        eid = r.json()["id"]
        login_id = self.client.get(f"/api/supplier-accounts?supplier_id={self.other.id}", headers=a).json()[0]["id"]
        h = self._h("user")
        c = self.client
        self.assertEqual(c.put(f"/api/supplier-emails/{eid}", headers=h,
                               json={"supplier_id": self.other.id, "to_emails": ["x@betasteels.com"]}).status_code, 404)
        self.assertEqual(c.delete(f"/api/supplier-emails/{eid}", headers=h).status_code, 404)
        self.assertEqual(c.post(f"/api/supplier-accounts/{login_id}/reset-password", headers=h).status_code, 404)
        self.assertEqual(c.get(f"/api/supplier-accounts?supplier_id={self.other.id}", headers=h).json(), [])
        self.assertNotIn("BETA STEELS", [x["supplier_name"] for x in c.get("/api/supplier-emails/audit", headers=h).json()])
        self.assertIn("BETA STEELS", [x["supplier_name"] for x in c.get("/api/supplier-emails/audit", headers=a).json()])

    def test_viewer_is_read_only(self):
        h = self._h("viewer")
        c = self.client
        self.assertEqual(c.get("/api/supplier-emails", headers=h).status_code, 200)
        self.assertEqual(c.post("/api/supplier-emails", headers=h,
                                json={"supplier_id": self.sup.id, "to_emails": ["v@alfatoolings.com"]}).status_code, 403)
        self.assertEqual(c.get("/api/supplier-emails/audit", headers=h).status_code, 403)
        self.assertEqual(c.get("/api/supplier-accounts", headers=h).status_code, 403)

    def test_user_cannot_touch_staff_accounts_via_supplier_logins(self):
        h = self._h("user")
        admin = self.db.query(User).filter_by(email="admin@x.com").one()
        for action in ("reset-password", "deactivate"):
            self.assertEqual(
                self.client.post(f"/api/supplier-accounts/{admin.id}/{action}", headers=h).status_code, 404)
        self.db.refresh(admin)
        self.assertTrue(admin.is_active)

    def test_supplier_portal_account_refused(self):
        self.client.post("/api/supplier-emails", headers=self._h("admin"),
                         json={"supplier_id": self.sup.id, "to_emails": ["portal@alfatoolings.com"]})
        sup_login = self.db.query(User).filter(User.supplier_id.is_not(None)).first()
        user_service.set_password(self.db, sup_login, PW) if hasattr(user_service, "set_password") else None
        from app.core.deps import get_current_user
        main_mod.app.dependency_overrides[get_current_user] = lambda: sup_login
        try:
            self.assertEqual(self.client.get("/api/supplier-accounts").status_code, 403)
            self.assertEqual(self.client.get("/api/supplier-emails/audit").status_code, 403)
        finally:
            main_mod.app.dependency_overrides.pop(get_current_user, None)


if __name__ == "__main__":
    unittest.main()
