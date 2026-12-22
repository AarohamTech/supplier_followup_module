"""Workload Report scoping: a `user` (or `account`) sees only their own
workload — own row in By user, only suppliers/customers of their own POs and
tasks, own totals — and cannot open another employee's data by a direct API
call. Managers and admins keep the whole-company report."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import io  # noqa: E402
import unittest  # noqa: E402

from openpyxl import load_workbook  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.models import ProcurementRecord  # noqa: E402
from app.models.supplier import SupplierMaster  # noqa: E402
from app.services import user_service  # noqa: E402
from tests import test_me_tasks as base  # noqa: E402

PASSWORD = base.PASSWORD


class WorkloadUserScopeTests(unittest.TestCase):
    tearDown = base.MeTasksTests.tearDown

    def setUp(self):
        base.MeTasksTests.setUp(self)
        self.alice.emp_code = "A1"
        self.bob.emp_code = "B1"
        self.manager = user_service.create_user(
            self.db, email="mgr@example.com", password=PASSWORD, full_name="Manny",
            role=Role.MANAGER)
        self.acct = user_service.create_user(
            self.db, email="acct@example.com", password=PASSWORD, full_name="Acct",
            role=Role.ACCOUNT)
        self.sup_a = SupplierMaster(supplier_name="ALPHA LTD")
        self.sup_b = SupplierMaster(supplier_name="BETA LTD")
        self.db.add_all([
            self.sup_a, self.sup_b,
            ProcurementRecord(crm_no="C1", supplier_po_no="PO-A", material_name="Alice item",
                              supplier_name="ALPHA LTD", customer_name="CUST ONE",
                              owner_emp_code="A1", signal="RED"),
            ProcurementRecord(crm_no="C2", supplier_po_no="PO-B", material_name="Bob item",
                              supplier_name="BETA LTD", customer_name="CUST TWO",
                              owner_emp_code="B1", signal="BLACK"),
            ProcurementRecord(crm_no="C3", supplier_po_no="PO-B2", material_name="Bob alpha item",
                              supplier_name="ALPHA LTD", customer_name="CUST ONE",
                              owner_emp_code="B1", signal="BLACK"),
        ])
        self.db.commit()

    def _get(self, path, email):
        r = self.client.post("/api/auth/mobile/login", json={"password": PASSWORD, "email": email})
        self.assertEqual(r.status_code, 200, r.text)
        tok = r.json()["access_token"]
        return self.client.get(path, headers={"Authorization": f"Bearer {tok}"})

    def _report(self, email):
        r = self._get("/api/reports/workload", email)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_user_sees_only_own_rows(self):
        d = self._report("alice@example.com")
        self.assertEqual([u["name"] for u in d["users"]], ["Alice"])
        self.assertEqual([s["supplier_name"] for s in d["suppliers"]], ["ALPHA LTD"])
        alpha = d["suppliers"][0]
        self.assertEqual(alpha["pos"]["total"], 1)  # Bob's ALPHA line is not counted
        self.assertEqual([c["customer_name"] for c in d["customers"]], ["CUST ONE"])
        self.assertEqual(d["customers"][0]["pos"]["black"], 0)
        o = d["overall"]
        self.assertEqual(o["pos"]["total"], 1)
        self.assertEqual(o["pos"]["red"], 1)
        self.assertEqual(o["pos"]["black"], 0)
        self.assertEqual(o["internal_users"], 1)
        self.assertEqual(o["unassigned_open_tasks"], 0)
        self.assertEqual(o["tasks"]["open"], d["users"][0]["tasks"]["open"])

    def test_account_role_is_scoped_like_user(self):
        d = self._report("acct@example.com")
        self.assertEqual([u["name"] for u in d["users"]], ["Acct"])
        self.assertEqual(d["suppliers"], [])
        self.assertEqual(d["customers"], [])
        self.assertEqual(d["overall"]["pos"]["total"], 0)

    def test_manager_and_admin_see_everything(self):
        for email in ("mgr@example.com", "admin@example.com"):
            d = self._report(email)
            names = {u["name"] for u in d["users"]}
            self.assertTrue({"Alice", "Bob", "Manny"} <= names, email)
            self.assertEqual({s["supplier_name"] for s in d["suppliers"]} >= {"ALPHA LTD", "BETA LTD"},
                             True)
            self.assertEqual(d["overall"]["pos"]["total"], 3)
            self.assertEqual(
                self._get(f"/api/reports/workload/users/{self.alice.id}", email).status_code, 200)
            self.assertEqual(
                self._get(f"/api/reports/workload/suppliers/{self.sup_b.id}", email).status_code, 200)

    def test_direct_api_to_other_data_is_refused(self):
        a = "alice@example.com"
        for path in (
            f"/api/reports/workload/users/{self.bob.id}",
            f"/api/reports/workload/users/{self.bob.id}/export",
            f"/api/reports/workload/suppliers/{self.sup_b.id}",
            f"/api/reports/workload/suppliers/{self.sup_b.id}/export",
        ):
            self.assertEqual(self._get(path, a).status_code, 403, path)
        for path in (
            "/api/reports/workload/customer-detail?name=CUST%20TWO",
            "/api/reports/workload/customer-detail/export?name=CUST%20TWO",
            "/api/reports/workload/customer-detail/signal-lines?name=CUST%20TWO&signal=BLACK",
        ):
            self.assertEqual(self._get(path, a).status_code, 404, path)

    def test_own_supplier_and_customer_detail_show_only_own_lines(self):
        a = "alice@example.com"
        r = self._get(f"/api/reports/workload/suppliers/{self.sup_a.id}", a)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([p["material_name"] for p in r.json()["pending_pos"]], ["Alice item"])
        r = self._get("/api/reports/workload/customer-detail?name=CUST%20ONE", a)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([p["material_name"] for p in r.json()["pending_pos"]], ["Alice item"])
        r = self._get("/api/reports/workload/customer-detail/signal-lines?name=CUST%20ONE&signal=BLACK", a)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["rows"], [])  # Bob's BLACK line under CUST ONE stays hidden

    def test_overall_signal_drilldown_is_scoped(self):
        url = "/api/reports/workload/signal-detail?signal=BLACK"
        r = self._get(url, "alice@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["count"], r.json()["pending_pos"]), (0, []))  # Bob's BLACK hidden
        r = self._get("/api/reports/workload/signal-detail?signal=RED", "alice@example.com")
        self.assertEqual([p["material_name"] for p in r.json()["pending_pos"]], ["Alice item"])
        for email in ("mgr@example.com", "admin@example.com"):
            r = self._get(url, email)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["count"], 2, email)
            self.assertEqual(
                self._get("/api/reports/workload/signal-detail/export?signal=BLACK", email).status_code,
                200)
            self.assertEqual(
                self._get("/api/reports/workload/signal-detail/lines?signal=BLACK", email).json()["count"],
                2)

    def test_export_is_scoped(self):
        r = self._get("/api/reports/workload/export", "alice@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        wb = load_workbook(io.BytesIO(r.content))
        users = [row[0] for row in wb["Users"].iter_rows(min_row=2, values_only=True)]
        sups = [row[0] for row in wb["Suppliers"].iter_rows(min_row=2, values_only=True)]
        self.assertEqual(users, ["Alice"])
        self.assertEqual(sups, ["ALPHA LTD"])


if __name__ == "__main__":
    unittest.main()
