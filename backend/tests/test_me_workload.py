"""GET /api/me/workload(+/export): every staff login sees the per-user
Workload Report for itself only. The admin Workload Report stays admin-only."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import io  # noqa: E402
import unittest  # noqa: E402

from openpyxl import load_workbook  # noqa: E402

from app.models import ProcurementRecord  # noqa: E402
from tests import test_me_tasks as base  # noqa: E402

PASSWORD = base.PASSWORD


class MeWorkloadTests(unittest.TestCase):
    setUp = base.MeTasksTests.setUp
    tearDown = base.MeTasksTests.tearDown

    def _get(self, path, email=None, **creds):
        if email:
            creds["email"] = email
        r = self.client.post("/api/auth/mobile/login", json={"password": PASSWORD, **creds})
        self.assertEqual(r.status_code, 200, r.text)
        tok = r.json()["access_token"]
        return self.client.get(path, headers={"Authorization": f"Bearer {tok}"})

    def test_staff_user_sees_only_own_report(self):
        self.alice.emp_code = "A1"
        self.db.add_all([
            ProcurementRecord(crm_no="C1", supplier_po_no="PO-A", material_name="Alice item",
                              supplier_name="X", owner_emp_code="A1", signal="RED"),
            ProcurementRecord(crm_no="C2", supplier_po_no="PO-B", material_name="Bob item",
                              supplier_name="X", owner_emp_code="B1", signal="BLACK"),
        ])
        self.db.commit()
        r = self._get("/api/me/workload", "alice@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["user"]["name"], "Alice")
        self.assertEqual([p["material_name"] for p in d["pending_pos"]], ["Alice item"])
        self.assertEqual(d["tasks"]["open"], 1)  # the one open task assigned to Alice

    def test_export_is_own_workbook(self):
        r = self._get("/api/me/workload/export", "bob@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb["Summary"]["B2"].value, "Bob")

    def test_full_report_for_staff_not_employee_or_supplier(self):
        self.assertEqual(self._get("/api/reports/workload", "alice@example.com").status_code, 200)
        # A user may open only their own detail, never another employee's.
        self.assertEqual(
            self._get(f"/api/reports/workload/users/{self.alice.id}", "alice@example.com").status_code, 200)
        self.assertEqual(
            self._get(f"/api/reports/workload/users/{self.bob.id}", "alice@example.com").status_code, 403)
        self.assertEqual(self._get("/api/reports/workload", username="DESK1").status_code, 403)
        self.assertEqual(self._get("/api/reports/workload", "shivam@supplier.com").status_code, 403)

    def test_supplier_refused(self):
        self.assertEqual(self._get("/api/me/workload", "shivam@supplier.com").status_code, 403)
