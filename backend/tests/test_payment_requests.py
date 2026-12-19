"""Payment requests + Account Workload Report, end to end through the API.

Covers the full workflow (submit → verify → GST → approve → partial/full payment),
rejection / reopen, correction / resubmission, duplicate submissions, concurrent
approvals (optimistic version), failed payments, the employee-portal requester
scope, the Excel export, and who may (not) reach each surface.
"""
import io
import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_payment_requests.sqlite")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import PaymentRequestEvent, ProcurementRecord, SupplierAssignment, SupplierMaster  # noqa: E402
from app.services import company_service, user_service  # noqa: E402

GST = "27ABCDE1234F1Z5"


class PaymentRequestTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        company_service.seed_companies(self.db)
        main_mod.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(main_mod.app)

        self.admin_h = self._login("admin@x.com", "admin")
        self.user_h = self._login("buyer@x.com", "user", full_name="Buyer One")
        self.viewer_h = self._login("viewer@x.com", "viewer")
        self.manager_h = self._login("manager@x.com", "manager")
        self.acc1 = user_service.create_user(self.db, email="acc1@x.com", password="secret123",
                                             full_name="Accounts One", role="account")
        self.acc2 = user_service.create_user(self.db, email="acc2@x.com", password="secret123",
                                             full_name="Accounts Two", role="account")
        self.acc1_h = self._token("acc1@x.com")
        self.acc2_h = self._token("acc2@x.com")
        user_service.create_user(self.db, email="desk1@employee.local", password="secret123", full_name="Desk One",
                                 role="employee", emp_code="E1", username="DESK1")
        r = self.client.post("/api/auth/login", json={"username": "DESK1", "password": "secret123"})
        self.emp_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

        shivam = SupplierMaster(supplier_name="SHIVAM ENGINEERS")
        self.db.add(shivam)
        self.db.flush()
        # Non-admin staff only see POs of suppliers assigned to them.
        buyer = user_service.get_by_email(self.db, "buyer@x.com")
        self.db.add(SupplierAssignment(supplier_id=shivam.id, user_id=buyer.id))
        self.db.add_all([
            ProcurementRecord(crm_no="C1", material_name="MS PLATE 10MM", supplier_po_no="101",
                              supplier_name="SHIVAM ENGINEERS", customer_name="ACME LTD", quantity=10, rate=1000,
                              lead_time=7, owner_emp_code="E1"),
            ProcurementRecord(crm_no="C1", material_name="BOLT M12", supplier_po_no="101",
                              supplier_name="SHIVAM ENGINEERS", customer_name="ACME LTD", quantity=100, rate=10,
                              owner_emp_code="E1"),
            ProcurementRecord(crm_no="C2", material_name="PIPE", supplier_po_no="202",
                              supplier_name="OTHER SUPPLIER", customer_name="BETA", quantity=1, rate=5000,
                              owner_emp_code="E9"),
        ])
        self.db.commit()

    def tearDown(self):
        main_mod.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    # ── helpers ──
    def _login(self, email, role, full_name=None):
        user_service.create_user(self.db, email=email, password="secret123", role=role, full_name=full_name)
        return self._token(email)

    def _token(self, email):
        r = self.client.post("/api/auth/login", json={"email": email, "password": "secret123"})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _create(self, h=None, base="/api/payment-requests", **over):
        body = {"supplier_po_no": "101", "supplier_name": "SHIVAM ENGINEERS", "supplier_gst_number": GST,
                "requested_amount": 10000, "submit": True, **over}
        r = self.client.post(base, json=body, headers=h or self.user_h)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def _acc(self, rid, path, body, h=None, expect=200):
        r = self.client.post(f"/api/account-workload/requests/{rid}/{path}", json=body, headers=h or self.acc1_h)
        self.assertEqual(r.status_code, expect, r.text)
        return r.json()

    def _verify_all(self, rid):
        d = None
        for key in ("supplier", "po", "amount", "documents"):
            d = self._acc(rid, f"checks/{key}", {"status": "VERIFIED"})
        d = self._acc(rid, "gst", {"status": "VERIFIED"})
        return self._acc(rid, "verify", {"version": d["version"]})

    # ── access control ──
    def test_who_can_reach_the_account_workload(self):
        self.assertEqual(self.client.get("/api/account-workload/summary", headers=self.acc1_h).status_code, 200)
        self.assertEqual(self.client.get("/api/account-workload/summary", headers=self.admin_h).status_code, 200)
        for h in (self.manager_h, self.user_h, self.viewer_h, self.emp_h):
            self.assertEqual(self.client.get("/api/account-workload/summary", headers=h).status_code, 403)
            self.assertEqual(self.client.get("/api/account-workload/export", headers=h).status_code, 403)
        self.assertEqual(self.client.get("/api/account-workload/summary").status_code, 401)

    def test_account_role_is_user_level_staff(self):
        # `account` has exactly the access of `user` (upstream rule); only the
        # Account Workload is extra. It can't reach admin-only surfaces.
        self.assertEqual(self.client.get("/api/suppliers", headers=self.acc1_h).status_code, 200)
        self.assertEqual(self.client.get("/api/payment-requests", headers=self.acc1_h).status_code, 200)
        self.assertEqual(self.client.get("/api/users", headers=self.acc1_h).status_code, 403)
        self.assertEqual(self.client.get("/api/eportal/payment-requests", headers=self.acc1_h).status_code, 403)
        me = self.client.get("/api/auth/me", headers=self.acc1_h).json()
        self.assertEqual(me["role"], "account")

    def test_admin_can_create_account_users(self):
        r = self.client.post("/api/users", headers=self.admin_h,
                             json={"email": "acc3@x.com", "password": "secret123", "role": "account"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["role"], "account")
        roles = self.client.get("/api/users/meta/roles", headers=self.admin_h).json()["roles"]
        self.assertIn("account", roles)

    def test_viewer_cannot_raise_a_request(self):
        r = self.client.post("/api/payment-requests", headers=self.viewer_h,
                             json={"supplier_po_no": "101", "requested_amount": 5})
        self.assertEqual(r.status_code, 403)

    def test_account_processor_cannot_act_without_role(self):
        pr = self._create()
        for h in (self.manager_h, self.user_h):
            self._acc(pr["id"], "approve", {}, h=h, expect=403)

    # ── full workflow ──
    def test_full_workflow_to_completed_payment(self):
        pr = self._create()
        self.assertEqual(pr["stage"], "NEW")
        self.assertTrue(pr["request_no"].startswith("PR-"))
        # Stored UTC, sent marked as UTC so browsers show local time.
        self.assertTrue(pr["submitted_at"].endswith(("Z", "+00:00")), pr["submitted_at"])
        self.assertEqual(pr["customer_name"], "ACME LTD")
        self.assertIn("MS PLATE 10MM", pr["material_description"])
        self.assertEqual(pr["delivery_days"], 7)
        self.assertEqual(pr["company_name"] is not None, True)
        # Auto-assigned to an Account Department login.
        self.assertIn(pr["assigned_to_user_id"], (self.acc1.id, self.acc2.id))
        rid = pr["id"]

        listed = self.client.get("/api/account-workload/requests", headers=self.acc1_h).json()
        self.assertEqual(listed["total"], 1)

        d = self.client.get(f"/api/account-workload/requests/{rid}", headers=self.acc1_h).json()
        self.assertTrue(d["verification_info"]["po_found"])
        self.assertTrue(d["verification_info"]["supplier_found"])
        self.assertEqual(d["verification_info"]["po"]["po_value"], 11000.0)
        self.assertIn("check", d["allowed_actions"])
        self.assertNotIn("approve", d["allowed_actions"])

        # Not verified until every check + GST is verified by a person.
        self._acc(rid, "checks/supplier", {"status": "VERIFIED"})
        r = self._acc(rid, "verify", {}, expect=400)
        self.assertIn("Still open", r["detail"])
        d = self._acc(rid, "checks/po", {"status": "VERIFIED"})
        self.assertEqual(d["stage"], "IN_VERIFICATION")
        self.assertEqual(d["gst_status"], "PENDING")
        self._acc(rid, "approve", {}, expect=400)  # not verified yet

        d = self._verify_all(rid)
        self.assertEqual(d["stage"], "APPROVAL_PENDING")
        self.assertEqual(d["verification_status"], "VERIFIED")
        self.assertEqual(d["gst_checked_by"], "Accounts One")

        self._acc(rid, "approve", {"approved_amount": 20000, "version": d["version"]}, expect=400)
        d = self._acc(rid, "approve", {"approved_amount": 9000, "remarks": "Less retention", "version": d["version"]})
        self.assertEqual(d["stage"], "APPROVED")
        self.assertEqual(d["requested_amount"], 10000.0)
        self.assertEqual(d["approved_amount"], 9000.0)
        self.assertEqual(d["approved_by"], "Accounts One")
        self.assertEqual(d["payment_status"], "APPROVED")
        self.assertEqual(d["paid_amount"], 0.0)  # approval is not payment

        # Requester sees the update.
        mine = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
        self.assertEqual(mine["approval_status"], "APPROVED")
        self.assertNotIn("verification_info", mine)

        d = self._acc(rid, "payment", {"status": "PAYMENT_INITIATED"})
        self.assertEqual(d["stage"], "PAYMENT_PROCESSING")
        # Partial payment needs reference + date; can't exceed remaining; PAID must be the full rest.
        self._acc(rid, "payment", {"status": "PARTIALLY_PAID", "amount": 4000, "payment_date": "2026-12-01"}, expect=400)
        self._acc(rid, "payment", {"status": "PARTIALLY_PAID", "amount": 99999, "payment_date": "2026-12-01",
                                   "reference": "UTR1"}, expect=400)
        d = self._acc(rid, "payment", {"status": "PARTIALLY_PAID", "amount": 4000, "payment_date": "2026-12-01",
                                       "reference": "UTR1"})
        self.assertEqual(d["payment_status"], "PARTIALLY_PAID")
        self.assertEqual(d["remaining_amount"], 5000.0)
        self._acc(rid, "payment", {"status": "PAID", "amount": 1000, "payment_date": "2026-12-02",
                                   "reference": "UTR2"}, expect=400)
        d = self._acc(rid, "payment", {"status": "PAID", "amount": 5000, "payment_date": "2026-12-02",
                                       "reference": "UTR2"})
        self.assertEqual(d["stage"], "COMPLETED")
        self.assertEqual(d["paid_amount"], 9000.0)
        self.assertEqual(len(d["payments"]), 2)
        self._acc(rid, "payment", {"status": "PAYMENT_INITIATED"}, expect=409)
        self._acc(rid, "reject", {"reason": "late"}, expect=400)

        # Audit history: who did what, from → to.
        actions = [e["action"] for e in d["history"]]
        for a in ("CREATED", "SUBMITTED", "CHECK", "GST", "VERIFIED", "APPROVED", "PAYMENT"):
            self.assertIn(a, actions)
        gst_ev = next(e for e in d["history"] if e["action"] == "GST")
        self.assertEqual((gst_ev["from_status"], gst_ev["to_status"], gst_ev["actor_name"]),
                         ("PENDING", "VERIFIED", "Accounts One"))

        s = self.client.get("/api/account-workload/summary", headers=self.acc1_h).json()
        self.assertEqual(s["cards"]["completed"], 1)
        self.assertEqual(s["cards"]["approved"], 1)
        self.assertEqual(s["amounts"], {"requested": 10000.0, "approved": 9000.0, "paid": 9000.0, "outstanding": 0.0})
        assignee = next(w for w in s["employees"] if w["user_id"] == d["assigned_to_user_id"])
        self.assertEqual((assignee["assigned"], assignee["completed"], assignee["in_progress"]), (1, 1, 0))
        names = {w["name"] for w in s["employees"]}
        self.assertTrue({"Accounts One", "Accounts Two"} <= names)

        # Excel export carries the real row.
        x = self.client.get("/api/account-workload/export", headers=self.acc1_h)
        self.assertEqual(x.status_code, 200, x.text)
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(x.content))
        self.assertEqual(wb.sheetnames, ["Payment Requests", "Payments", "Employee Workload", "Audit History"])
        ws = wb["Payment Requests"]
        header = [c.value for c in ws[1]]
        row = [c.value for c in ws[2]]
        self.assertEqual(row[header.index("Request ID")], pr["request_no"])
        self.assertEqual(row[header.index("Paid Amount")], 9000)
        self.assertEqual(row[header.index("GST Status")], "VERIFIED")
        self.assertEqual(wb["Payments"].max_row, 3)

    def test_reject_requires_reason_and_blocks_payment_until_reopened(self):
        pr = self._create()
        rid = pr["id"]
        self._acc(rid, "reject", {"reason": "   "}, expect=400)
        d = self._acc(rid, "reject", {"reason": "Wrong PO"})
        self.assertEqual((d["stage"], d["rejection_reason"], d["rejected_by"]), ("REJECTED", "Wrong PO", "Accounts One"))
        self._acc(rid, "payment", {"status": "PAYMENT_INITIATED"}, expect=400)
        self._acc(rid, "approve", {}, expect=400)
        self._acc(rid, "checks/po", {"status": "VERIFIED"}, expect=400)
        mine = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
        self.assertEqual(mine["rejection_reason"], "Wrong PO")
        self._acc(rid, "reopen", {}, expect=400)  # needs a reason
        d = self._acc(rid, "reopen", {"remarks": "Supplier sent the right PO"})
        self.assertEqual(d["stage"], "IN_VERIFICATION")
        self.assertIsNone(d["rejection_reason"])
        self.assertIn("REJECTED", [e["action"] for e in d["history"]])  # history kept

    def test_correction_and_resubmission_resets_verification(self):
        pr = self._create()
        rid = pr["id"]
        self._acc(rid, "checks/supplier", {"status": "VERIFIED"})
        self._acc(rid, "gst", {"status": "REJECTED"}, expect=400)  # rejected GST needs remarks
        self._acc(rid, "gst", {"status": "REJECTED", "remarks": "GSTIN belongs to another firm"})
        self._acc(rid, "correction", {"remarks": ""}, expect=400)
        d = self._acc(rid, "correction", {"remarks": "Fix the GST number"})
        self.assertEqual(d["stage"], "CORRECTION_REQUIRED")
        # Requester sees the remarks, edits and resubmits.
        mine = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
        self.assertEqual(mine["correction_remarks"], "Fix the GST number")
        self.assertIn("edit", mine["allowed_actions"])
        bad = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h,
                                json={"supplier_gst_number": "NOT-A-GSTIN", "version": mine["version"]})
        self.assertEqual(bad.status_code, 400)
        up = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h,
                               json={"supplier_gst_number": "27ABCDE1234F1Z6", "version": mine["version"]})
        self.assertEqual(up.status_code, 200, up.text)
        sub = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h,
                               json={"version": up.json()["version"]})
        self.assertEqual(sub.status_code, 200, sub.text)
        out = sub.json()
        self.assertEqual(out["stage"], "NEW")
        self.assertEqual(out["resubmission_count"], 1)
        self.assertEqual(out["gst_status"], "PENDING")
        self.assertTrue(all(c["status"] == "PENDING" for c in out["checks"].values()))
        # Second submit of the same request is refused.
        again = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h, json={})
        self.assertEqual(again.status_code, 409)

    def test_duplicate_open_request_is_refused(self):
        self._create()
        r = self.client.post("/api/payment-requests", headers=self.user_h, json={
            "supplier_po_no": "101", "supplier_name": "SHIVAM ENGINEERS", "supplier_gst_number": GST,
            "requested_amount": 10000, "submit": True})
        self.assertEqual(r.status_code, 409, r.text)
        # A draft is fine (not submitted); a different amount is a different bill.
        self._create(submit=False)
        self._create(requested_amount=2500)

    def test_concurrent_approvals_only_one_wins(self):
        pr = self._create()
        d = self._verify_all(pr["id"])
        v = d["version"]
        first = self._acc(pr["id"], "approve", {"version": v})
        self.assertEqual(first["stage"], "APPROVED")
        # Second employee acted on the same (now stale) version.
        self._acc(pr["id"], "approve", {"version": v}, h=self.acc2_h, expect=409)
        self._acc(pr["id"], "reject", {"reason": "dup", "version": v}, h=self.acc2_h, expect=409)
        approvals = self.db.scalars(select(PaymentRequestEvent).where(
            PaymentRequestEvent.payment_request_id == pr["id"], PaymentRequestEvent.action == "APPROVED")).all()
        self.assertEqual(len(approvals), 1)

    def test_failed_payment_then_retry(self):
        pr = self._create()
        d = self._verify_all(pr["id"])
        self._acc(pr["id"], "approve", {"version": d["version"]})
        self._acc(pr["id"], "payment", {"status": "PAYMENT_INITIATED"})
        self._acc(pr["id"], "payment", {"status": "FAILED"}, expect=400)  # needs a reason
        d = self._acc(pr["id"], "payment", {"status": "FAILED", "remarks": "Bank rejected: IFSC"})
        self.assertEqual((d["payment_status"], d["stage"], d["paid_amount"]), ("FAILED", "PAYMENT_PROCESSING", 0.0))
        d = self._acc(pr["id"], "payment", {"status": "PAID", "amount": 10000, "payment_date": "2026-12-03",
                                            "reference": "UTR9"})
        self.assertEqual(d["stage"], "COMPLETED")

    def test_employee_requester_scope(self):
        opts = self.client.get("/api/eportal/payment-requests/po-options", headers=self.emp_h).json()
        self.assertEqual({o["supplier_po_no"] for o in opts}, {"101"})  # own PO only
        r = self.client.post("/api/eportal/payment-requests", headers=self.emp_h, json={
            "supplier_po_no": "202", "supplier_gst_number": GST, "requested_amount": 100, "submit": True})
        self.assertEqual(r.status_code, 400)  # someone else's PO
        mine = self._create(h=self.emp_h, base="/api/eportal/payment-requests")
        self.assertEqual(mine["requested_by_kind"], "employee")
        # The staff requester can't see it, and vice versa.
        self.assertEqual(self.client.get(f"/api/payment-requests/{mine['id']}", headers=self.user_h).status_code, 404)
        staff_pr = self._create(requested_amount=1)
        self.assertEqual(
            self.client.get(f"/api/eportal/payment-requests/{staff_pr['id']}", headers=self.emp_h).status_code, 404)
        self.assertEqual(self.client.get("/api/eportal/payment-requests", headers=self.emp_h).json()["total"], 1)

    def test_drafts_stay_private_and_deletable(self):
        draft = self._create(submit=False)
        self.assertEqual(draft["stage"], "DRAFT")
        self.assertEqual(self.client.get("/api/account-workload/requests", headers=self.acc1_h).json()["total"], 0)
        self.assertEqual(
            self.client.get(f"/api/account-workload/requests/{draft['id']}", headers=self.acc1_h).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/payment-requests/{draft['id']}", headers=self.user_h).status_code, 200)

    def test_filters_and_assignment(self):
        a = self._create()
        b = self._create(requested_amount=500)
        self._acc(a["id"], "assign", {"assignee_id": self.acc2.id})
        self._acc(b["id"], "assign", {"assignee_id": self.acc1.id})
        self._acc(b["id"], "assign", {"assignee_id": self.admin_h and 999999}, expect=400)
        f = self.client.get(f"/api/account-workload/requests?assigned_to={self.acc2.id}", headers=self.acc1_h).json()
        self.assertEqual([i["id"] for i in f["items"]], [a["id"]])
        f = self.client.get("/api/account-workload/requests?q=SHIVAM&gst_status=PENDING", headers=self.acc1_h).json()
        self.assertEqual(f["total"], 2)
        f = self.client.get("/api/account-workload/requests?po=999", headers=self.acc1_h).json()
        self.assertEqual(f["total"], 0)
        tok1 = self.client.get("/api/account-workload/changes", headers=self.acc1_h).json()["token"]
        self._acc(a["id"], "remarks", {"remarks": "Called supplier"})
        tok2 = self.client.get("/api/account-workload/changes", headers=self.acc1_h).json()["token"]
        self.assertNotEqual(tok1, tok2)


if __name__ == "__main__":
    unittest.main()
