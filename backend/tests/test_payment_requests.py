"""Payment requests + the Account Workload Report (advance payment sheet), end
to end through the API.

Covers submit → the row on the sheet → account users editing cells (GST /
ACCOUNT / PAYMENT STATUS, remarks, CUST BILL STATUS) → the requester seeing it,
Wrong Details → correct → resubmit, duplicate submissions, two people editing
the same cell, the employee-portal requester scope, the summary / employee
activity / Excel export, and who may (not) reach each surface.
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
# The Advance Payment form's other required answers.
REQUIRED = {"material_description": "Advance for castings", "delivery_days": 7,
            "customer_contact_person": "Mr. Patil", "customer_name": "GAMMA"}
_seq = iter(range(1, 10_000))


def _required(**over):
    """Required answers with a fresh customer PO / sale bill (no accidental duplicate)."""
    n = next(_seq)
    return {**REQUIRED, "customer_po_no": f"CPO-T{n}", "sale_bill_no": f"SB-T{n}", **over}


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
                "requested_amount": 10000, "submit": True, **_required(**over)}
        r = self.client.post(base, json=body, headers=h or self.user_h)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def _cell(self, rid, field, value, expected=None, h=None, expect=200, send_expected=True):
        body = {"field": field, "value": value}
        if send_expected:
            body["expected"] = expected
        r = self.client.patch(f"/api/account-workload/requests/{rid}", json=body, headers=h or self.acc1_h)
        self.assertEqual(r.status_code, expect, r.text)
        return r.json()

    # ── access control ──
    def test_who_can_reach_the_account_workload(self):
        self.assertEqual(self.client.get("/api/account-workload/summary", headers=self.acc1_h).status_code, 200)
        self.assertEqual(self.client.get("/api/account-workload/summary", headers=self.admin_h).status_code, 200)
        for h in (self.manager_h, self.user_h, self.viewer_h, self.emp_h):
            self.assertEqual(self.client.get("/api/account-workload/summary", headers=h).status_code, 403)
            self.assertEqual(self.client.get("/api/account-workload/requests", headers=h).status_code, 403)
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
                             json={"supplier_name": "X", "material_description": "Y", "requested_amount": 5})
        self.assertEqual(r.status_code, 403)

    def test_only_account_users_and_admin_edit_cells(self):
        pr = self._create()
        for h in (self.manager_h, self.user_h, self.viewer_h, self.emp_h):
            self._cell(pr["id"], "payment_status", "DONE", h=h, expect=403)
        self._cell(pr["id"], "payment_status", "DONE", h=self.admin_h)

    # ── the sheet, end to end ──
    def test_sheet_flow_requester_to_payment_done(self):
        pr = self._create(customer_po_no="CPO-77", sale_bill_no="SB-12", delivery_days=5,
                          customer_name=None, material_description=None)  # left for the PO to fill
        self.assertEqual(pr["stage"], "SUBMITTED")
        self.assertTrue(pr["request_no"].startswith("PR-"))
        # Stored UTC, sent marked as UTC so browsers show local time.
        self.assertTrue(pr["submitted_at"].endswith(("Z", "+00:00")), pr["submitted_at"])
        # Prefilled from the PO where the requester left it empty.
        self.assertEqual(pr["customer_name"], "ACME LTD")
        self.assertIn("MS PLATE 10MM", pr["material_description"])
        self.assertEqual(pr["delivery_days"], 5)  # typed value wins over the PO lead time
        self.assertEqual(pr["requested_by_name"], "Buyer One")
        self.assertEqual(pr["hariom_person"], "Buyer One")  # not picked: the person who filled it in
        self.assertIsNotNone(pr["company_name"])
        # Nothing is set on the account side until a person sets it.
        for col in ("gst_status", "sunil_status", "payment_status", "cust_bill_status"):
            self.assertIsNone(pr[col], col)
        rid = pr["id"]

        listed = self.client.get("/api/account-workload/requests", headers=self.acc1_h).json()
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["sale_bill_no"], "SB-12")

        row = self._cell(rid, "gst_status", "GST_OK", expected=None)
        self.assertEqual((row["gst_status"], row["last_edited_by"]), ("GST_OK", "Accounts One"))
        self._cell(rid, "gst_remarks", "  Checked on portal  ", expected=None)
        self._cell(rid, "sunil_status", "Make Payment", expected=None)  # sheet label accepted
        self._cell(rid, "sunil_remarks", "Pay today", expected=None)
        self._cell(rid, "cust_bill_status", "NOT YET RECEIVED", expected=None, h=self.acc2_h)
        row = self._cell(rid, "payment_status", "DONE", expected=None, h=self.acc2_h)
        self.assertEqual((row["gst_remarks"], row["sunil_status"], row["payment_status"]),
                         ("Checked on portal", "MAKE_PAYMENT", "DONE"))
        # Same value again is a no-op (no extra history line).
        self._cell(rid, "payment_status", "DONE", expected="DONE", h=self.acc2_h)

        # The requester sees the sheet columns, and was notified.
        mine = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
        self.assertEqual((mine["sunil_status"], mine["sunil_remarks"], mine["payment_status"]),
                         ("MAKE_PAYMENT", "Pay today", "DONE"))
        self.assertEqual(mine["allowed_actions"], [])  # submitted, not Wrong Details
        notes = self.client.get("/api/notifications", headers=self.user_h).json()
        items = notes["items"] if isinstance(notes, dict) else notes
        self.assertTrue(any("PAYMENT STATUS set to DONE" in n["title"] for n in items), items)

        # Audit history: who changed which cell, old → new.
        d = self.client.get(f"/api/account-workload/requests/{rid}", headers=self.acc1_h).json()
        cells = [(e["field"], e["from_status"], e["to_status"], e["actor_name"])
                 for e in d["history"] if e["action"] == "CELL"]
        self.assertEqual(len(cells), 6)
        self.assertIn(("gst_status", None, "GST_OK", "Accounts One"), cells)
        self.assertIn(("payment_status", None, "DONE", "Accounts Two"), cells)
        self.assertIn("SUBMITTED", [e["action"] for e in d["history"]])

        s = self.client.get("/api/account-workload/summary", headers=self.acc1_h).json()
        self.assertEqual((s["cards"]["total"], s["cards"]["done"], s["cards"]["awaiting"]), (1, 1, 0))
        self.assertEqual(s["amounts"]["done"], 10000.0)
        gst = {b["value"]: b["count"] for b in s["gst_status"]}
        self.assertEqual((gst["GST_OK"], gst["BLANK"]), (1, 0))
        emp = {w["name"]: w for w in s["employees"]}
        self.assertEqual((emp["Accounts One"]["edits"], emp["Accounts One"]["gst_updates"],
                          emp["Accounts One"]["requests_handled"]), (4, 1, 1))
        self.assertEqual((emp["Accounts Two"]["payments_done"], emp["Accounts Two"]["edits"]), (1, 2))

        # Excel export: the sheet's own columns, in order, with sheet labels.
        x = self.client.get("/api/account-workload/export", headers=self.acc1_h)
        self.assertEqual(x.status_code, 200, x.text)
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(x.content))
        self.assertEqual(wb.sheetnames, ["Advance Payment Sheet", "Employee Activity", "Audit History"])
        ws = wb["Advance Payment Sheet"]
        header = [c.value for c in ws[1]]
        self.assertEqual(header[:18], [
            "Timestamp", "COMPANY NAME", "SUPPLIER NAME", "AMOUNT", "MATERIAL DESCRIPTION",
            "DELIVERY TIME (DAYS ONLY)", "HARIOM PERSON", "CUSTOMER CONTACT PERSON", "CUSTOMER NAME", "CUSTOMER PO NUMBER",
            "SALE BILL NUMBER", "CUST BILL STATUS", "GST STATUS", "GST Remark", "ACCOUNT STATUS", "ACCOUNT Remark",
            "PAYMENT STATUS", "PO / PI Attachment"])
        self.assertNotIn("Email Address", header)
        row = {h: c.value for h, c in zip(header, ws[2])}
        self.assertEqual((row["SUPPLIER NAME"], row["AMOUNT"], row["GST STATUS"], row["ACCOUNT STATUS"],
                          row["PAYMENT STATUS"], row["CUSTOMER PO NUMBER"], row["HARIOM PERSON"]),
                         ("SHIVAM ENGINEERS", 10000, "GST OK", "Make Payment", "DONE", "CPO-77", "Buyer One"))
        self.assertEqual(wb["Audit History"].cell(row=1, column=4).value, "Column")

    def test_request_without_a_po(self):
        # The sheet's form doesn't need a supplier PO: typed supplier is fine.
        pr = self._create(supplier_po_no=None, supplier_name="NEW VENDOR", supplier_gst_number=None,
                          material_description="Advance for castings", customer_name="GAMMA")
        self.assertEqual((pr["supplier_name"], pr["supplier_po_no"], pr["customer_name"]),
                         ("NEW VENDOR", None, "GAMMA"))
        r = self.client.post("/api/payment-requests", headers=self.user_h, json={
            "requested_amount": 10, "submit": True, **_required()})
        self.assertEqual(r.status_code, 400)  # no supplier
        r = self.client.post("/api/payment-requests", headers=self.user_h, json={
            "supplier_name": "NEW VENDOR", "requested_amount": 10, "submit": True})
        self.assertEqual(r.status_code, 400)  # no material description to submit

    def test_cell_validation(self):
        pr = self._create()
        rid = pr["id"]
        self._cell(rid, "payment_status", "PAID", expected=None, expect=400)  # not a sheet value
        self._cell(rid, "gst_status", "VERIFIED", expected=None, expect=400)
        self._cell(rid, "requested_amount", "", expected=10000, expect=400)
        self._cell(rid, "requested_amount", "-5", expected=10000, expect=400)
        self._cell(rid, "delivery_days", "soon", expected=None, expect=400)
        self._cell(rid, "requested_by_name", "Someone", expected=None, expect=400)  # not editable
        self._cell(rid, "stage", "DRAFT", expected=None, expect=400)
        row = self._cell(rid, "requested_amount", "9,500".replace(",", ""), expected=10000)
        self.assertEqual(row["requested_amount"], 9500.0)
        row = self._cell(rid, "gst_status", "", expected=None)  # clearing a blank is a no-op
        self.assertIsNone(row["gst_status"])
        self._cell(rid, "gst_status", "URD", expected=None)
        row = self._cell(rid, "gst_status", None, expected="URD")  # back to blank
        self.assertIsNone(row["gst_status"])
        self._cell(999999, "gst_status", "URD", expected=None, expect=404)

    def test_two_people_editing_the_same_cell(self):
        pr = self._create()
        rid = pr["id"]
        # Both saw a blank ACCOUNT STATUS; the first one wins.
        self._cell(rid, "sunil_status", "SVP_APPROVAL", expected=None)
        r = self._cell(rid, "sunil_status", "MAKE_PAYMENT", expected=None, h=self.acc2_h, expect=409)
        self.assertIn("Accounts One", r["detail"])
        self.assertIn("SVP Approval", r["detail"])
        # A different cell on the same row is not blocked.
        self._cell(rid, "gst_status", "GST_OK", expected=None, h=self.acc2_h)
        # With the fresh value it goes through.
        row = self._cell(rid, "sunil_status", "MAKE_PAYMENT", expected="SVP_APPROVAL", h=self.acc2_h)
        self.assertEqual(row["sunil_status"], "MAKE_PAYMENT")
        sunil = self.db.scalars(select(PaymentRequestEvent).where(
            PaymentRequestEvent.payment_request_id == rid, PaymentRequestEvent.field == "sunil_status")).all()
        self.assertEqual([(e.from_status, e.to_status) for e in sunil],
                         [(None, "SVP_APPROVAL"), ("SVP_APPROVAL", "MAKE_PAYMENT")])

    def test_wrong_details_correct_and_resubmit(self):
        pr = self._create()
        rid = pr["id"]
        # Submitted and not flagged: the requester can't edit.
        up = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h, json={"sale_bill_no": "SB-1"})
        self.assertEqual(up.status_code, 400)
        self._cell(rid, "sunil_status", "WRONG_DETAILS", expected=None)
        self._cell(rid, "sunil_remarks", "Sale bill number missing", expected=None)
        mine = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
        self.assertEqual(mine["sunil_remarks"], "Sale bill number missing")
        self.assertIn("edit", mine["allowed_actions"])
        bad = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h,
                                json={"supplier_gst_number": "NOT-A-GSTIN", "version": mine["version"]})
        self.assertEqual(bad.status_code, 400)
        up = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h,
                               json={"sale_bill_no": "SB-99", "version": mine["version"]})
        self.assertEqual(up.status_code, 200, up.text)
        sub = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h,
                               json={"version": up.json()["version"]})
        self.assertEqual(sub.status_code, 200, sub.text)
        out = sub.json()
        self.assertEqual((out["sale_bill_no"], out["sunil_status"], out["resubmission_count"]), ("SB-99", None, 1))
        self.assertEqual(out["sunil_remarks"], "Sale bill number missing")  # kept for the record
        again = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h, json={})
        self.assertEqual(again.status_code, 409)
        # A stale form version is refused.
        self._cell(rid, "sunil_status", "WRONG_DETAILS", expected=None)
        stale = self.client.patch(f"/api/payment-requests/{rid}", headers=self.user_h,
                                  json={"sale_bill_no": "SB-100", "version": mine["version"]})
        self.assertEqual(stale.status_code, 409)

    def test_duplicate_submission_is_refused(self):
        self._create(customer_po_no="CPO-1")
        r = self.client.post("/api/payment-requests", headers=self.user_h, json={
            "supplier_po_no": "101", "supplier_name": "SHIVAM ENGINEERS", "requested_amount": 10000,
            "submit": True, **_required(customer_po_no="CPO-1")})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("already exists", r.json()["detail"])
        # A draft is fine (not submitted); a different amount is a different bill.
        self._create(submit=False)
        self._create(requested_amount=2500)

    def test_employee_requester_scope(self):
        opts = self.client.get("/api/eportal/payment-requests/po-options", headers=self.emp_h).json()
        self.assertEqual({o["supplier_po_no"] for o in opts}, {"101"})  # own PO only
        r = self.client.post("/api/eportal/payment-requests", headers=self.emp_h, json={
            "supplier_po_no": "202", "requested_amount": 100, "submit": True, **_required()})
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
        self._cell(draft["id"], "gst_status", "URD", expected=None, expect=404)
        self.assertEqual(self.client.delete(f"/api/payment-requests/{draft['id']}", headers=self.user_h).status_code, 200)

    def test_filters_views_and_live_token(self):
        a = self._create()
        b = self._create(requested_amount=500)
        self._cell(a["id"], "payment_status", "DONE", expected=None, h=self.acc2_h)
        self._cell(b["id"], "gst_status", "GST_NOT_OK", expected=None)

        def ids(qs):
            r = self.client.get(f"/api/account-workload/requests?{qs}", headers=self.acc1_h)
            self.assertEqual(r.status_code, 200, r.text)
            return sorted(i["id"] for i in r.json()["items"])

        self.assertEqual(ids("payment_status=DONE"), [a["id"]])
        self.assertEqual(ids("payment_status=BLANK"), [b["id"]])
        self.assertEqual(ids("payment_status=DONE,BLANK"), sorted([a["id"], b["id"]]))
        self.assertEqual(ids("gst_status=GST_NOT_OK"), [b["id"]])
        self.assertEqual(ids(f"edited_by={self.acc2.id}"), [a["id"]])
        self.assertEqual(ids("q=SHIVAM"), sorted([a["id"], b["id"]]))
        self.assertEqual(ids("supplier=nobody"), [])
        self.assertEqual(self.client.get("/api/account-workload/requests?edited_by=x",
                                         headers=self.acc1_h).status_code, 400)
        # Requester views.
        mine = self.client.get("/api/payment-requests?view=DONE", headers=self.user_h).json()
        self.assertEqual([i["id"] for i in mine["items"]], [a["id"]])
        tok1 = self.client.get("/api/account-workload/changes", headers=self.acc1_h).json()["token"]
        self._cell(a["id"], "cust_bill_status", "Payment Received", expected=None)
        tok2 = self.client.get("/api/account-workload/changes", headers=self.acc1_h).json()["token"]
        self.assertNotEqual(tok1, tok2)

    # ── the Advance Payment form: required answers + PO / PI files ──
    def test_every_required_answer_is_needed_to_submit(self):
        for field in ("material_description", "delivery_days", "customer_contact_person",
                      "customer_name", "customer_po_no", "sale_bill_no"):
            r = self.client.post("/api/payment-requests", headers=self.user_h, json={
                "supplier_name": "NEW VENDOR", "requested_amount": 10, "submit": True,
                **_required(**{field: None})})
            self.assertEqual(r.status_code, 400, field)
            self.assertIn("before submitting", r.json()["detail"])
        # Missing answers are fine on a draft; the contact person reaches the sheet.
        draft = self._create(submit=False, customer_contact_person=None)
        self.assertEqual(draft["stage"], "DRAFT")
        pr = self._create(customer_contact_person="Mr. Kulkarni")
        row = self.client.get(f"/api/account-workload/requests/{pr['id']}", headers=self.acc1_h).json()
        self.assertEqual(row["customer_contact_person"], "Mr. Kulkarni")

    def test_po_pi_files_rules(self):
        from unittest.mock import patch

        from app.core.config import settings
        from app.services import attachment_service

        class _FakeS3:
            def __init__(self):
                self.objects = {}

            def put_object(self, Bucket, Key, Body, ContentType=None):  # noqa: N803
                self.objects[Key] = bytes(Body)

            def get_object(self, Bucket, Key):  # noqa: N803
                return {"Body": io.BytesIO(self.objects[Key])}

        fake = _FakeS3()
        with patch.object(attachment_service, "_client", return_value=fake), \
             patch.object(settings, "S3_BUCKET", "test-bucket"), \
             patch.object(settings, "S3_ACCESS_KEY_ID", "k"), \
             patch.object(settings, "S3_SECRET_ACCESS_KEY", "s"):
            draft = self._create(submit=False)
            rid = draft["id"]

            def up(name, data=b"%PDF-1.4 x", h=None, base="/api/payment-requests"):
                return self.client.post(f"{base}/{rid}/attachments", headers=h or self.user_h,
                                        data={"doc_kind": "PO"}, files={"file": (name, data)})

            # No file yet: submitting is refused.
            r = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h,
                                 json={"version": draft["version"]})
            self.assertEqual(r.status_code, 400, r.text)
            self.assertIn("PO / PI", r.json()["detail"])
            # Wrong type and too big are refused.
            self.assertEqual(up("virus.exe").status_code, 400)
            self.assertEqual(up("big.pdf", b"x" * (10 * 1024 * 1024 + 1)).status_code, 400)
            # Up to 5 documents, any of the allowed formats.
            for name in ("po.pdf", "pi.JPG", "scan.png", "quote.docx", "rates.xlsx"):
                self.assertEqual(up(name).status_code, 201, name)
            r = up("sixth.pdf")
            self.assertEqual(r.status_code, 400)
            self.assertIn("At most 5", r.json()["detail"])
            # Now it submits, and an account user sees and downloads the files.
            cur = self.client.get(f"/api/payment-requests/{rid}", headers=self.user_h).json()
            r = self.client.post(f"/api/payment-requests/{rid}/submit", headers=self.user_h,
                                 json={"version": cur["version"]})
            self.assertEqual(r.status_code, 200, r.text)
            row = self.client.get(f"/api/account-workload/requests/{rid}", headers=self.acc1_h).json()
            self.assertEqual(len(row["attachments"]), 5)
            att = row["attachments"][0]["id"]
            dl = self.client.get(f"/api/account-workload/requests/{rid}/attachments/{att}/download",
                                 headers=self.acc1_h)
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.content, b"%PDF-1.4 x")
            # A normal user can't reach the Account copy of the files.
            self.assertEqual(self.client.get(f"/api/account-workload/requests/{rid}/attachments/{att}/download",
                                             headers=self.user_h).status_code, 403)

    def test_company_and_hariom_person_picked_on_the_form(self):
        pr = self._create(company_name="HARIOM ENTERPRISES UKD", hariom_person="Harshal Shivalkar", customer_name="SRF-UKD")
        self.assertEqual((pr["company_name"], pr["hariom_person"], pr["requested_by_name"]),
                         ("HARIOM ENTERPRISES UKD", "Harshal Shivalkar", "Buyer One"))
        # Accounts sees the picked HARIOM PERSON, can filter and search by it, and it is in the export.
        rows = self.client.get("/api/account-workload/requests", headers=self.acc1_h,
                               params={"requested_by": "Harshal"}).json()["items"]
        self.assertEqual([r["id"] for r in rows], [pr["id"]])
        rows = self.client.get("/api/account-workload/requests", headers=self.acc1_h, params={"q": "Shivalkar"}).json()["items"]
        self.assertEqual([r["id"] for r in rows], [pr["id"]])
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(self.client.get("/api/account-workload/export", headers=self.acc1_h).content))
        ws = wb.worksheets[0]
        header = [c.value for c in ws[1]]
        values = [c.value for c in ws[2]]
        self.assertEqual(values[header.index("HARIOM PERSON")], "Harshal Shivalkar")
        self.assertEqual(values[header.index("COMPANY NAME")], "HARIOM ENTERPRISES UKD")



if __name__ == "__main__":
    unittest.main()
