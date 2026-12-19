"""Phone app (callsync) calls under /api/me: list, detail and link-po.

Same fixtures as test_me_tasks: Alice/Bob (users), Admin, an employee (E1)
and a supplier."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import unittest  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

from app.core.roles import Role  # noqa: E402
from app.models import BridgeCall, ProcurementRecord  # noqa: E402
from app.models.communication_task import CommunicationTask  # noqa: E402
from app.schemas.callsync import BridgeCallIn  # noqa: E402
from app.services import callsync_service, user_service  # noqa: E402
from tests import test_me_tasks as base  # noqa: E402

PASSWORD = base.PASSWORD


class MeAppCallTests(unittest.TestCase):
    _token = base.MeTasksTests._token
    tearDown = base.MeTasksTests.tearDown

    def setUp(self):
        base.MeTasksTests.setUp(self)
        now = datetime.utcnow()
        self.c_alice = BridgeCall(
            external_system="callsync", external_ref="CALL-A", owner_user_id=self.alice.id,
            owner_name="Alice", contact_name="Deshmukh Constructions", phone_number="+919800000001",
            direction="incoming", started_at=now - timedelta(hours=1), duration_sec=184.6,
            summary="Wants revised rates.", contact_mood="neutral", escalation_risk="low",
            transcript_language="mr", transcript_text="नमस्कार…")
        self.c_alice_old = BridgeCall(external_system="callsync", external_ref="CALL-A0",
                                      owner_user_id=self.alice.id, started_at=now - timedelta(days=2))
        self.c_bob = BridgeCall(external_system="callsync", external_ref="CALL-B",
                                owner_user_id=self.bob.id, started_at=now)
        self.c_emp = BridgeCall(external_system="callsync", external_ref="CALL-E",
                                owner_user_id=self.emp.id, started_at=now)
        self.db.add_all([self.c_alice, self.c_alice_old, self.c_bob, self.c_emp])
        self.db.commit()
        self.db.add(CommunicationTask(title="Send rates", status="TODO", task_source="CALL",
                                      bridge_call_id=self.c_alice.id, external_ref="T1",
                                      assigned_to_user_id=self.alice.id, watchers=[]))
        self.db.add_all([
            ProcurementRecord(crm_no="C1", supplier_po_no="PO-77", po_short_ref="77",
                              material_name="Cement", supplier_name="ACME", owner_emp_code="E1"),
            ProcurementRecord(crm_no="C2", supplier_po_no="PO-88", material_name="Steel",
                              supplier_name="IRONCO", owner_emp_code="OTHER"),
        ])
        self.db.commit()

    def _h(self, email=None, **creds):
        if email:
            creds["email"] = email
        return {"Authorization": f"Bearer {self._token(**creds)}"}

    def _refs(self, headers, **params):
        r = self.client.get("/api/me/calls", params={"limit": 200, **params}, headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsInstance(r.json(), list)  # the app needs a plain JSON array
        return [c["external_ref"] for c in r.json()]

    # ── list ─────────────────────────────────────────────────────────────────
    def test_list_own_calls_newest_first(self):
        self.assertEqual(self._refs(self._h("alice@example.com")), ["CALL-A", "CALL-A0"])
        self.assertEqual(self._refs(self._h(username="DESK1")), ["CALL-E"])

    def test_admin_sees_only_own_calls(self):
        # Client rule 2026-12-19: nobody sees other people's calls.
        self.assertEqual(self._refs(self._h("admin@example.com")), [])

    def test_list_item_shape(self):
        r = self.client.get("/api/me/calls", headers=self._h("alice@example.com"))
        c = r.json()[0]
        self.assertEqual(c["call_id"], self.c_alice.id)
        self.assertEqual(c["id"], self.c_alice.id)
        self.assertEqual(c["duration_sec"], 185)  # the app reads an int
        self.assertEqual(c["task_count"], 1)
        self.assertEqual(c["summary_points"], [])
        self.assertIsNone(c["po_number"])
        self.assertIsNone(c["date_change"])
        self.assertEqual(c["status"], "ready")
        self.assertTrue(c["started_at"].endswith("Z"))
        self.assertNotIn("transcript", c)  # the list never carries transcripts

    def test_list_search_and_limit(self):
        h = self._h("alice@example.com")
        self.assertEqual(self._refs(h, q="deshmukh"), ["CALL-A"])
        self.assertEqual(len(self._refs(h, limit=1)), 1)

    def test_supplier_and_anon_refused(self):
        self.assertEqual(self.client.get("/api/me/calls").status_code, 401)
        r = self.client.get("/api/me/calls", headers=self._h("shivam@supplier.com"))
        self.assertEqual(r.status_code, 403)

    # ── detail ───────────────────────────────────────────────────────────────
    def test_detail_has_transcript_and_tasks(self):
        r = self.client.get(f"/api/me/calls/{self.c_alice.id}", headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["transcript"]["text"], "नमस्कार…")
        self.assertEqual(d["transcript"]["turns"], [])
        self.assertEqual([t["title"] for t in d["tasks"]], ["Send rates"])
        # Tasks use the same shape as /api/me/tasks.
        self.assertEqual(d["tasks"][0]["source_call"]["call_id"], self.c_alice.id)
        self.assertIn("progress_percent", d["tasks"][0])

    def test_someone_elses_call_is_404(self):
        r = self.client.get(f"/api/me/calls/{self.c_bob.id}", headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 404)
        r = self.client.get("/api/me/calls/999999", headers=self._h("admin@example.com"))
        self.assertEqual(r.status_code, 404)

    # ── link-po ──────────────────────────────────────────────────────────────
    def _link(self, call, po, headers):
        return self.client.post(f"/api/me/calls/{call.id}/link-po", json={"po_number": po}, headers=headers)

    def test_link_and_unlink(self):
        h = self._h("alice@example.com")
        r = self._link(self.c_alice, "#77", h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["po_number"], r.json()["supplier_name"]), ("PO-77", "ACME"))
        listed = self.client.get("/api/me/calls", headers=h).json()[0]
        self.assertEqual(listed["po_number"], "PO-77")
        self.db.refresh(self.c_alice)
        self.assertEqual(self.c_alice.po_linked_by_user_id, self.alice.id)
        r = self._link(self.c_alice, "", h)
        self.assertIsNone(r.json()["po_number"])
        self.assertIsNone(r.json()["supplier_name"])

    def test_unknown_po_is_422(self):
        r = self._link(self.c_alice, "PO-NOPE", self._h("alice@example.com"))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], "PO PO-NOPE was not found among your POs. "
                                             "Check the number, or clear it to remove the link.")

    def test_employee_only_own_pos(self):
        h = self._h(username="DESK1")
        self.assertEqual(self._link(self.c_emp, "PO-88", h).status_code, 422)
        self.assertEqual(self._link(self.c_emp, "PO-77", h).status_code, 200)

    def test_cannot_link_someone_elses_call(self):
        self.assertEqual(self._link(self.c_bob, "PO-77", self._h("alice@example.com")).status_code, 404)

    def test_viewer_cannot_link(self):
        viewer = user_service.create_user(
            self.db, email="v@example.com", password=PASSWORD, full_name="Vee", role=Role.VIEWER)
        call = BridgeCall(external_system="callsync", external_ref="CALL-V", owner_user_id=viewer.id)
        self.db.add(call)
        self.db.commit()
        h = self._h("v@example.com")
        self.assertEqual(self._refs(h), ["CALL-V"])
        self.assertEqual(self._link(call, "PO-77", h).status_code, 403)

    def test_callsync_resend_keeps_the_link(self):
        self._link(self.c_alice, "PO-77", self._h("alice@example.com"))
        callsync_service.upsert_call(self.db, BridgeCallIn(
            external_system="callsync", external_ref="CALL-A",
            owner={"hconnect_user_id": self.alice.id}, summary="Updated summary"))
        self.db.commit()
        d = self.client.get(f"/api/me/calls/{self.c_alice.id}", headers=self._h("alice@example.com")).json()
        self.assertEqual(d["summary"], "Updated summary")
        self.assertEqual(d["po_number"], "PO-77")


if __name__ == "__main__":
    unittest.main()
