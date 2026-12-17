"""Phone app (callsync) task routes and badge summary under /api/me.

`GET /api/me/tasks?scope=`, `PATCH /api/me/tasks/{id}`, `POST /api/me/tasks`
and `GET /api/me/summary`, as the Android app calls them. Same fixtures as
test_me_tasks: Alice/Bob (users), Admin, an employee (E1) and a supplier."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import unittest  # noqa: E402
from datetime import date, datetime, timedelta  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.models import BridgeCall, CommitmentRequest, ProcurementRecord  # noqa: E402
from app.models.communication_task import CommunicationTask  # noqa: E402
from app.services import user_service  # noqa: E402
from tests import test_me_tasks as base  # noqa: E402

PASSWORD = base.PASSWORD


class MeAppTaskTests(unittest.TestCase):
    setUp = base.MeTasksTests.setUp
    tearDown = base.MeTasksTests.tearDown
    _token = base.MeTasksTests._token

    def _h(self, email=None, **creds):
        if email:
            creds["email"] = email
        return {"Authorization": f"Bearer {self._token(**creds)}"}

    def _titles(self, headers, scope):
        r = self.client.get("/api/me/tasks", params={"scope": scope, "limit": 1000}, headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsInstance(r.json(), list)  # the app needs a plain JSON array
        return [t["title"] for t in r.json()]

    def _task_id(self, title):
        return self.db.query(CommunicationTask).filter_by(title=title).one().id

    # ── GET scope ────────────────────────────────────────────────────────────
    def test_scope_mine_is_open_involved_tasks(self):
        self.assertEqual(
            set(self._titles(self._h("alice@example.com"), "mine")),
            {"alice assigned", "alice created, overdue", "alice watching"},
        )
        # Admins get their open tasks only under "mine" (done has its own tab).
        self.assertEqual(self._titles(self._h("admin@example.com"), "mine"), ["admin assigned"])

    def test_scope_team(self):
        # Admin: every open task held by someone else or nobody.
        team = set(self._titles(self._h("admin@example.com"), "team"))
        self.assertIn("bob only", team)
        self.assertIn("nobody", team)
        self.assertNotIn("admin assigned", team)
        self.assertFalse({"alice done", "admin done"} & team)
        # Non-admin: only what they handed out or watch, never strangers' tasks.
        self.assertEqual(
            set(self._titles(self._h("alice@example.com"), "team")),
            {"alice created, overdue", "alice watching"},
        )

    def test_scope_done_follows_admin_only_rule(self):
        self.assertEqual(self._titles(self._h("admin@example.com"), "done"), ["admin done"])
        self.assertEqual(self._titles(self._h("alice@example.com"), "done"), [])

    def test_bad_scope_is_422(self):
        r = self.client.get("/api/me/tasks", params={"scope": "everyone"},
                            headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 422)

    def test_no_scope_keeps_old_behaviour(self):
        r = self.client.get("/api/me/tasks", headers=self._h("admin@example.com"))
        self.assertEqual({t["title"] for t in r.json()}, {"admin assigned", "admin done"})

    # ── PATCH ────────────────────────────────────────────────────────────────
    def test_tick_done_and_back(self):
        h = self._h("alice@example.com")
        tid = self._task_id("alice assigned")
        r = self.client.patch(f"/api/me/tasks/{tid}", json={"status": "DONE"}, headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "DONE")
        self.assertEqual(r.json()["progress_percent"], 100)
        self.assertIsNotNone(r.json()["closed_at"])
        self.assertNotIn("alice assigned", self._titles(h, "mine"))
        r = self.client.patch(f"/api/me/tasks/{tid}", json={"status": "TODO"}, headers=h)
        self.assertEqual(r.json()["status"], "TODO")
        self.assertIsNone(r.json()["closed_at"])

    def test_patch_someone_elses_task_is_404(self):
        r = self.client.patch(f"/api/me/tasks/{self._task_id('bob only')}",
                              json={"status": "DONE"}, headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 404)

    def test_patch_unknown_status_is_422(self):
        r = self.client.patch(f"/api/me/tasks/{self._task_id('alice assigned')}",
                              json={"status": "NOPE"}, headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 422)

    def test_patch_only_changes_status(self):
        tid = self._task_id("alice assigned")
        r = self.client.patch(f"/api/me/tasks/{tid}",
                              json={"status": "IN_PROGRESS", "assigned_to_user_id": self.bob.id,
                                    "title": "hijacked"},
                              headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["title"], "alice assigned")
        self.assertEqual(r.json()["assigned_to_user_id"], self.alice.id)

    def test_employee_can_tick_done(self):
        r = self.client.patch(f"/api/me/tasks/{self._task_id('employee assigned')}",
                              json={"status": "DONE"}, headers=self._h(username="DESK1"))
        self.assertEqual(r.status_code, 200, r.text)

    def test_viewer_cannot_write(self):
        viewer = user_service.create_user(
            self.db, email="v@example.com", password=PASSWORD, full_name="Vee", role=Role.VIEWER)
        self.db.add(CommunicationTask(title="viewer task", status="TODO",
                                      assigned_to_user_id=viewer.id, watchers=[]))
        self.db.commit()
        h = self._h("v@example.com")
        self.assertEqual(self._titles(h, "mine"), ["viewer task"])
        r = self.client.patch(f"/api/me/tasks/{self._task_id('viewer task')}",
                              json={"status": "DONE"}, headers=h)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.post("/api/me/tasks", json={"title": "x"}, headers=h).status_code, 403)

    def test_supplier_cannot_write(self):
        h = self._h("shivam@supplier.com")
        self.assertEqual(self.client.post("/api/me/tasks", json={"title": "x"}, headers=h).status_code, 403)

    # ── POST ─────────────────────────────────────────────────────────────────
    def _po(self, owner="E1", po="PO-77", short="77"):
        rec = ProcurementRecord(crm_no="C77", supplier_po_no=po, po_short_ref=short,
                                material_name="Cement", supplier_name="ACME", owner_emp_code=owner)
        self.db.add(rec)
        self.db.commit()
        return rec

    def test_add_plain_task(self):
        h = self._h("alice@example.com")
        r = self.client.post("/api/me/tasks", json={"title": "Call back Ramesh", "due_date": "2026-12-20"},
                             headers=h)
        self.assertEqual(r.status_code, 201, r.text)
        t = r.json()
        self.assertEqual(t["assigned_to_user_id"], self.alice.id)
        self.assertEqual(t["created_by_user_id"], self.alice.id)
        self.assertEqual(t["task_source"], "INTERNAL")
        # 23:59 IST on the day, stored as UTC.
        self.assertEqual(t["due_date"][:16], "2026-12-20T18:29")
        self.assertIn("Call back Ramesh", self._titles(h, "mine"))

    def test_add_task_on_po(self):
        rec = self._po()
        r = self.client.post("/api/me/tasks", json={"title": "Chase", "po_number": "#77"},
                             headers=self._h(username="DESK1"))
        self.assertEqual(r.status_code, 201, r.text)
        t = r.json()
        self.assertEqual((t["supplier_po_no"], t["supplier_name"], t["procurement_record_id"]),
                         ("PO-77", "ACME", rec.id))
        self.assertEqual(t["task_source"], "SUPPLIER")

    def test_employee_cannot_use_someone_elses_po(self):
        self._po(owner="OTHER")
        r = self.client.post("/api/me/tasks", json={"title": "Chase", "po_number": "PO-77"},
                             headers=self._h(username="DESK1"))
        self.assertEqual(r.status_code, 422)
        self.assertIn("not found", r.json()["detail"])

    def test_add_task_from_call(self):
        call = BridgeCall(external_system="callsync", external_ref="CALL-1",
                          owner_user_id=self.alice.id, contact_name="Deshmukh Constructions")
        other = BridgeCall(external_system="callsync", external_ref="CALL-2", owner_user_id=self.bob.id)
        self.db.add_all([call, other])
        self.db.commit()
        h = self._h("alice@example.com")
        r = self.client.post("/api/me/tasks", json={"title": "Send rates", "source_call_id": call.id},
                             headers=h)
        self.assertEqual(r.status_code, 201, r.text)
        t = r.json()
        self.assertEqual(t["task_source"], "CALL")
        self.assertEqual(t["source_call"]["call_id"], call.id)
        # Someone else's call (Alice is a plain user) is not found.
        r = self.client.post("/api/me/tasks", json={"title": "x", "source_call_id": other.id}, headers=h)
        self.assertEqual(r.status_code, 404)

    def test_blank_title_is_422(self):
        r = self.client.post("/api/me/tasks", json={"title": ""}, headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 422)

    # ── Summary ──────────────────────────────────────────────────────────────
    def test_summary_shape_and_task_counts(self):
        r = self.client.get("/api/me/summary", headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(set(d), {"po_approvals", "commitments", "tasks"})
        self.assertEqual(d["tasks"], {"open": 3, "overdue": 1, "due_today": 0})
        # Alice has no emp_code: no POs or date changes wait on her.
        self.assertEqual(d["po_approvals"]["pending"], 0)
        self.assertIsNone(d["po_approvals"]["newest_id"])
        self.assertEqual(d["commitments"]["to_review"], 0)

    def test_summary_due_today(self):
        soon = datetime.utcnow() + timedelta(minutes=5)
        self.db.add(CommunicationTask(title="today", status="TODO", due_date=soon,
                                      assigned_to_user_id=self.bob.id, watchers=[]))
        self.db.commit()
        d = self.client.get("/api/me/summary", headers=self._h("bob@example.com")).json()
        self.assertEqual(d["tasks"]["open"], 2)
        ist = timedelta(hours=5, minutes=30)
        same_day = (soon + ist).date() == (datetime.utcnow() + ist).date()
        self.assertEqual(d["tasks"]["due_today"], 1 if same_day else 0)
        self.assertEqual(d["tasks"]["overdue"], 0)

    def test_summary_pos_and_commitments_for_own_pos(self):
        req = datetime.utcnow() - timedelta(days=3)
        self.db.add_all([
            ProcurementRecord(crm_no="C1", supplier_po_no="PO-1", material_name="A", supplier_name="X",
                              owner_emp_code="E1", release_status="PENDING", release_requested_at=req,
                              qty=2, rate=50),
            ProcurementRecord(crm_no="C2", supplier_po_no="PO-1", material_name="B", supplier_name="X",
                              owner_emp_code="E1", release_status="PENDING", release_requested_at=req,
                              qty=1, rate=100),
            ProcurementRecord(crm_no="C3", supplier_po_no="PO-2", material_name="C", supplier_name="Y",
                              owner_emp_code="E1", release_status="RELEASED"),
            ProcurementRecord(crm_no="C4", supplier_po_no="PO-3", material_name="D", supplier_name="Z",
                              owner_emp_code="OTHER", release_status="PENDING"),
        ])
        self.db.commit()
        rec_id = self.db.query(ProcurementRecord).filter_by(crm_no="C1").one().id
        self.db.add_all([
            CommitmentRequest(procurement_record_id=rec_id, supplier_po_no="PO-1", material_name="A",
                              owner_emp_code="E1", proposed_date=date(2027, 1, 20),
                              previous_date=date(2027, 1, 10), status="PENDING"),
            CommitmentRequest(procurement_record_id=rec_id, supplier_po_no="PO-1", material_name="A",
                              owner_emp_code="E1", proposed_date=date(2027, 1, 5),
                              previous_date=date(2027, 1, 10), status="PENDING"),
            CommitmentRequest(procurement_record_id=rec_id, supplier_po_no="PO-1", material_name="A",
                              owner_emp_code="E1", proposed_date=date(2027, 1, 5), status="APPROVED"),
            CommitmentRequest(procurement_record_id=rec_id, supplier_po_no="PO-9", material_name="Q",
                              owner_emp_code="OTHER", proposed_date=date(2027, 1, 5), status="PENDING"),
        ])
        self.db.commit()
        d = self.client.get("/api/me/summary", headers=self._h(username="DESK1")).json()
        po = d["po_approvals"]
        self.assertEqual(po["pending"], 1)  # PO-1 (two lines) only
        self.assertEqual(po["pending_value"], 200.0)
        self.assertEqual(po["oldest_wait_days"], 3)
        self.assertEqual(po["newest_id"],
                         max(r.id for r in self.db.query(ProcurementRecord).filter_by(supplier_po_no="PO-1")))
        c = d["commitments"]
        self.assertEqual((c["to_review"], c["slipped"]), (2, 1))
        self.assertIsNotNone(c["newest_id"])

    def test_summary_refuses_supplier_and_anon(self):
        self.assertEqual(self.client.get("/api/me/summary").status_code, 401)
        r = self.client.get("/api/me/summary", headers=self._h("shivam@supplier.com"))
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
