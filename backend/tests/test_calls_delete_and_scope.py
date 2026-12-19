"""Calls are personal, and can be deleted (client rule 2026-12-19).

* Everyone, admins included, sees only their own calls, on the Calls page
  (`/api/calls`) and in the phone app (`/api/me/calls`).
* The person who made a call, or an admin, can delete it. Its tasks go with it
  (comments and activity too), and callsync cannot push it back.

Same fixtures as test_me_tasks / test_me_app_calls: Alice and Bob (users), Admin,
an employee (E1) and a supplier.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import unittest  # noqa: E402

from app.models import BridgeCall  # noqa: E402
from app.models.communication_task import CommunicationTask  # noqa: E402
from app.models.task_collaboration import TaskActivityLog, TaskComment  # noqa: E402
from app.schemas.callsync import BridgeCallIn  # noqa: E402
from app.services import callsync_service  # noqa: E402
from tests import test_me_app_calls as calls_base  # noqa: E402


class CallScopeAndDeleteTests(unittest.TestCase):
    _token = calls_base.MeAppCallTests._token
    _h = calls_base.MeAppCallTests._h
    _refs = calls_base.MeAppCallTests._refs
    setUp = calls_base.MeAppCallTests.setUp
    tearDown = calls_base.MeAppCallTests.tearDown

    def _page_refs(self, headers):
        r = self.client.get("/api/calls", params={"limit": 200}, headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    # ── who sees what ────────────────────────────────────────────────────────
    def test_admin_sees_only_own_calls_on_the_calls_page(self):
        body = self._page_refs(self._h("admin@example.com"))
        self.assertEqual(body["items"], [])
        self.assertEqual(body["stats"]["calls"], 0)
        self.assertFalse(body["can_see_all"])

    def test_owner_filter_cannot_reach_someone_elses_calls(self):
        r = self.client.get("/api/calls", params={"owner_user_id": self.bob.id},
                            headers=self._h("admin@example.com"))
        self.assertEqual(r.json()["items"], [])
        r = self.client.get("/api/calls", params={"owner_user_id": self.bob.id},
                            headers=self._h("alice@example.com"))
        self.assertEqual({c["external_ref"] for c in r.json()["items"]}, {"CALL-A", "CALL-A0"})

    def test_admin_cannot_open_someone_elses_call(self):
        for url in (f"/api/calls/{self.c_alice.id}", f"/api/me/calls/{self.c_alice.id}"):
            self.assertEqual(self.client.get(url, headers=self._h("admin@example.com")).status_code, 404)

    def test_phone_app_lists_only_own_calls_for_admin(self):
        self.assertEqual(self._refs(self._h("admin@example.com")), [])

    def test_owners_filter_list_is_empty(self):
        r = self.client.get("/api/calls/owners", headers=self._h("admin@example.com"))
        self.assertEqual(r.json(), [])

    # ── delete ───────────────────────────────────────────────────────────────
    def _task_ids(self, call_id):
        self.db.expire_all()
        return [t.id for t in self.db.query(CommunicationTask).filter_by(bridge_call_id=call_id)]

    def test_owner_deletes_call_and_its_tasks(self):
        tid = self._task_ids(self.c_alice.id)[0]
        self.db.add(TaskComment(task_id=tid, comment="on it", created_by="Alice"))
        self.db.add(TaskActivityLog(task_id=tid, activity_type="CREATED", created_by="Alice"))
        self.db.commit()

        r = self.client.delete(f"/api/calls/{self.c_alice.id}", headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["tasks_deleted"], 1)

        self.assertEqual(self._task_ids(self.c_alice.id), [])
        self.assertEqual(self.db.query(TaskComment).filter_by(task_id=tid).count(), 0)
        self.assertEqual(self.db.query(TaskActivityLog).filter_by(task_id=tid).count(), 0)
        self.assertEqual(self._refs(self._h("alice@example.com")), ["CALL-A0"])
        self.assertEqual(
            self.client.get(f"/api/calls/{self.c_alice.id}", headers=self._h("alice@example.com")).status_code,
            404)
        # The content is gone; only a tombstone is left.
        call = self.db.get(BridgeCall, self.c_alice.id)
        self.assertIsNotNone(call.deleted_at)
        self.assertEqual(call.deleted_by_user_id, self.alice.id)
        self.assertIsNone(call.transcript_text)
        self.assertIsNone(call.summary)
        self.assertIsNone(call.phone_number)

    def test_admin_can_delete_any_call(self):
        r = self.client.delete(f"/api/calls/{self.c_bob.id}", headers=self._h("admin@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._refs(self._h("bob@example.com")), [])

    def test_others_cannot_delete(self):
        r = self.client.delete(f"/api/calls/{self.c_alice.id}", headers=self._h("bob@example.com"))
        self.assertEqual(r.status_code, 404)
        r = self.client.delete(f"/api/calls/{self.c_alice.id}", headers=self._h(username="DESK1"))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self._refs(self._h("alice@example.com")), ["CALL-A", "CALL-A0"])

    def test_employee_deletes_own_call(self):
        r = self.client.delete(f"/api/calls/{self.c_emp.id}", headers=self._h(username="DESK1"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._refs(self._h(username="DESK1")), [])

    def test_phone_app_delete(self):
        r = self.client.delete(f"/api/me/calls/{self.c_alice.id}", headers=self._h("alice@example.com"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._refs(self._h("alice@example.com")), ["CALL-A0"])

    def test_deleting_twice_is_404(self):
        h = self._h("alice@example.com")
        self.assertEqual(self.client.delete(f"/api/calls/{self.c_alice.id}", headers=h).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/calls/{self.c_alice.id}", headers=h).status_code, 404)

    def test_supplier_cannot_delete(self):
        r = self.client.delete(f"/api/calls/{self.c_alice.id}",
                               headers=self._h("shivam@supplier.com"))
        self.assertIn(r.status_code, (401, 403))

    def test_callsync_push_does_not_restore_a_deleted_call(self):
        self.client.delete(f"/api/calls/{self.c_alice.id}", headers=self._h("alice@example.com"))
        payload = BridgeCallIn.model_validate({
            "external_system": "callsync", "external_ref": "CALL-A",
            "owner": {"hconnect_user_id": self.alice.id, "email": "alice@example.com"},
            "call": {"contact_name": "Deshmukh Constructions", "phone_number": "+919800000001"},
            "summary": "Wants revised rates.",
            "tasks": [{"external_ref": "T1", "title": "Send rates"}],
        })
        out = callsync_service.upsert_call(self.db, payload)
        self.db.commit()
        self.assertFalse(out["created"])
        self.assertEqual(out["tasks"], [])
        self.assertEqual(self._refs(self._h("alice@example.com")), ["CALL-A0"])
        self.assertEqual(self._task_ids(self.c_alice.id), [])


if __name__ == "__main__":
    unittest.main()
