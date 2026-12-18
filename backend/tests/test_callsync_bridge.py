"""PUT /api/bridge/calls/{ref}: Call Recording Sync pushing calls and their tasks.

Follows the acceptance checklist in HCONNECT_HANDOFF.md §5: create, resend
without duplicates, tasks assigned to the caller, no tasks, no owner, no
sentiment, Marathi text, the secret, a missing field, a person's status change
surviving a resend, and a task dropped from a later push surviving too. Plus the
Calls page read API's visibility rule and `source_call` on /api/me/tasks.
"""
from __future__ import annotations

import copy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_callsync.sqlite")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.deps import get_current_user  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import BridgeCall, CommunicationTask, User  # noqa: E402
from app.routers import bridge_calls, calls, me_tasks  # noqa: E402

SECRET = "test-callsync-secret"

BODY = {
    "external_system": "callsync",
    "external_ref": "CALL-1234",
    "owner": {"hconnect_user_id": None, "username": "", "email": "aniruddha@example.com",
              "display_name": "Aniruddha"},
    "call": {"contact_name": "Deshmukh Constructions", "phone_number": "+919800000000",
             "direction": "incoming", "started_at": "2026-12-14T05:00:00Z", "duration_sec": 38.5,
             "received_at": "2026-12-14T05:01:12+00:00"},
    "summary": "Customer reported 20 bags of cement delivered wet and asked for a replacement.",
    "contact_mood": "frustrated",
    "complaint": True,
    "escalation_risk": "medium",
    "mood_reason": "Customer said work has stopped.",
    "sentiment": {"label": "neutral", "score": -0.139, "negative_share": 0.123, "trend": "improved"},
    "transcript": {"language": "mr", "text": "हॅलो साहेब ते काल जो माल आला त्यातल्या वीस बॅग ओल्या होत्या", "truncated": False},
    "tasks": [
        {"external_ref": "CALL-1234-T1", "title": "Send person to inspect wet cement",
         "description": "Inspect at the site tomorrow morning.", "priority": "HIGH",
         "due_date": "2026-12-15", "evidence": "मी उद्या आमचा माणूस पाठवतो बघायला",
         "confidence": 0.9, "review_suggested": False},
        {"external_ref": "CALL-1234-T2", "title": "Replace 20 damaged cement bags",
         "description": "Replace the 20 bags that arrived wet.", "priority": "HIGH",
         "due_date": "2026-12-15", "evidence": "वीस बॅग बदलून देतो",
         "confidence": 0.5, "review_suggested": True},
    ],
    "generated_by": {"model": "claude-sonnet-5-5"},
    "some_future_field": {"ignored": True},
}


class CallsyncTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

        db = self.Session()
        self.owner = User(email="aniruddha@example.com", full_name="Aniruddha K",
                          hashed_password="x", role="user", is_active=True)
        self.other = User(email="other@example.com", full_name="Other Person",
                          hashed_password="x", role="user", is_active=True)
        self.manager = User(email="boss@example.com", full_name="Boss",
                            hashed_password="x", role="manager", is_active=True)
        db.add_all([self.owner, self.other, self.manager])
        db.commit()
        db.close()

        app = FastAPI()
        app.include_router(bridge_calls.router)
        app.include_router(calls.router)
        app.include_router(me_tasks.router)

        def _db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        self.as_user = self.owner
        app.dependency_overrides[get_current_user] = lambda: self.as_user
        self.client = TestClient(app)
        self._settings = patch.object(bridge_calls.settings, "CALLSYNC_WEBHOOK_SECRET", SECRET)
        self._settings.start()
        # The company lookup opens its own session on the app engine; no
        # company here, so make it a no-op.
        self._pinned = patch.object(bridge_calls, "_pinned_company_code", lambda uid: None)
        self._pinned.start()

    def tearDown(self):
        self._settings.stop()
        self._pinned.stop()
        self.engine.dispose()

    def body(self, **over):
        b = copy.deepcopy(BODY)
        b["owner"]["hconnect_user_id"] = self.owner.id
        b.update(over)
        return b

    def put(self, body, ref="CALL-1234", secret=SECRET):
        headers = {"X-Webhook-Secret": secret} if secret else {}
        return self.client.put(f"/api/bridge/calls/{ref}", json=body, headers=headers)

    def tasks(self):
        with self.Session() as db:
            return list(db.scalars(select(CommunicationTask).order_by(CommunicationTask.external_ref)))

    # ── §5 acceptance checklist ─────────────────────────────────────────────
    def test_create_returns_call_and_two_tasks(self):
        r = self.put(self.body())
        self.assertEqual(r.status_code, 200, r.text)
        out = r.json()
        self.assertTrue(out["created"])
        self.assertFalse(out["unmapped_owner"])
        self.assertEqual([t["external_ref"] for t in out["tasks"]], ["CALL-1234-T1", "CALL-1234-T2"])
        self.assertTrue(all(t["created"] for t in out["tasks"]))

    def test_resend_is_idempotent(self):
        first = self.put(self.body()).json()
        second = self.put(self.body()).json()
        self.assertFalse(second["created"])
        self.assertEqual(first["call_id"], second["call_id"])
        self.assertEqual([t["task_id"] for t in first["tasks"]], [t["task_id"] for t in second["tasks"]])
        self.assertFalse(any(t["created"] for t in second["tasks"]))
        self.assertEqual(len(self.tasks()), 2)
        with self.Session() as db:
            self.assertEqual(db.query(BridgeCall).count(), 1)

    def test_tasks_assigned_to_caller_by_ai_as_todo_and_in_my_tasks(self):
        self.put(self.body())
        for t in self.tasks():
            self.assertEqual(t.assigned_to_user_id, self.owner.id)
            self.assertEqual(t.assigned_by, "Call assistant (AI)")
            self.assertEqual(t.status, "TODO")
            self.assertEqual(t.task_source, "CALL")
        mine = self.client.get("/api/me/tasks").json()
        self.assertEqual(len(mine), 2)
        self.assertEqual(mine[0]["task_source"], "CALL")
        self.assertEqual(mine[0]["source_call"]["contact_name"], "Deshmukh Constructions")
        self.assertTrue(mine[0]["source_call"]["complaint"])
        flagged = [t for t in mine if t["ai_review_suggested"]]
        self.assertEqual([t["external_ref"] for t in flagged], ["CALL-1234-T2"])

    def test_no_tasks_stores_the_call(self):
        r = self.put(self.body(tasks=[]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["tasks"], [])
        self.assertEqual(self.tasks(), [])

    def test_null_owner_leaves_tasks_unassigned(self):
        r = self.put(self.body(owner=None))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["unmapped_owner"])
        self.assertTrue(all(t.assigned_to_user_id is None for t in self.tasks()))

    def test_later_push_without_owner_keeps_the_owner(self):
        self.put(self.body())
        r = self.put(self.body(owner=None))
        self.assertTrue(r.json()["unmapped_owner"])
        mine = self.client.get("/api/calls").json()
        self.assertEqual(len(mine["items"]), 1)
        self.assertTrue(all(t.assigned_to_user_id == self.owner.id for t in self.tasks()))

    def test_null_sentiment_accepted(self):
        self.assertEqual(self.put(self.body(sentiment=None)).status_code, 200)

    def test_marathi_text_round_trips(self):
        call_id = self.put(self.body()).json()["call_id"]
        self.as_user = self.manager
        detail = self.client.get(f"/api/calls/{call_id}").json()
        self.assertEqual(detail["transcript"]["text"], BODY["transcript"]["text"])
        self.assertEqual(detail["tasks"][0]["ai_evidence"], BODY["tasks"][0]["evidence"])

    def test_wrong_or_missing_secret_is_401(self):
        self.assertEqual(self.put(self.body(), secret="nope").status_code, 401)
        self.assertEqual(self.put(self.body(), secret=None).status_code, 401)

    def test_no_secret_configured_is_503(self):
        with patch.object(bridge_calls.settings, "CALLSYNC_WEBHOOK_SECRET", None):
            self.assertEqual(self.put(self.body()).status_code, 503)

    def test_missing_field_is_422_naming_it(self):
        b = self.body()
        del b["tasks"][0]["title"]
        r = self.put(b)
        self.assertEqual(r.status_code, 422)
        self.assertIn("title", r.text)

    def test_url_and_body_ref_must_match(self):
        r = self.put(self.body(), ref="CALL-9999")
        self.assertEqual(r.status_code, 422)
        self.assertIn("external_ref", r.text)

    def test_person_status_survives_resend(self):
        self.put(self.body())
        with self.Session() as db:
            t = db.scalars(select(CommunicationTask).where(CommunicationTask.external_ref == "CALL-1234-T1")).one()
            t.status = "IN_PROGRESS"
            t.progress_percent = 40
            db.commit()
        changed = self.body()
        changed["tasks"][0]["title"] = "A new AI title"
        self.put(changed)
        t1 = self.tasks()[0]
        self.assertEqual(t1.status, "IN_PROGRESS")
        self.assertEqual(t1.progress_percent, 40)
        # Being worked on: the AI may no longer rewrite it.
        self.assertEqual(t1.title, "Send person to inspect wet cement")

    def test_untouched_todo_task_is_refreshed_but_edited_one_is_not(self):
        self.put(self.body())
        with self.Session() as db:
            t2 = db.scalars(select(CommunicationTask).where(CommunicationTask.external_ref == "CALL-1234-T2")).one()
            t2.title = "Edited by a person"
            db.commit()
        changed = self.body()
        changed["tasks"][0]["title"] = "Refreshed T1"
        changed["tasks"][1]["title"] = "Refreshed T2"
        self.put(changed)
        t1, t2 = self.tasks()
        self.assertEqual(t1.title, "Refreshed T1")
        self.assertEqual(t2.title, "Edited by a person")

    def test_task_missing_from_later_push_is_kept(self):
        self.put(self.body())
        later = self.body()
        later["tasks"] = later["tasks"][:1]
        self.put(later)
        self.assertEqual(len(self.tasks()), 2)
        # ...and a third push that brings it back still matches the same row.
        third = self.put(self.body()).json()
        self.assertFalse(any(t["created"] for t in third["tasks"]))

    # ── Calls page read API ─────────────────────────────────────────────────
    def test_people_see_only_their_own_calls_managers_see_all(self):
        self.put(self.body())
        b = self.body(external_ref="CALL-2")
        b["owner"]["hconnect_user_id"] = self.other.id
        b["owner"]["email"] = "other@example.com"
        b["tasks"] = []
        self.put(b, ref="CALL-2")

        mine = self.client.get("/api/calls").json()
        self.assertEqual([c["external_ref"] for c in mine["items"]], ["CALL-1234"])
        self.assertFalse(mine["can_see_all"])

        other_id = self.client.get("/api/calls").json()["items"][0]["id"]
        self.as_user = self.other
        self.assertEqual(self.client.get(f"/api/calls/{other_id}").status_code, 404)

        self.as_user = self.manager
        all_calls = self.client.get("/api/calls").json()
        self.assertEqual(all_calls["stats"]["calls"], 2)
        self.assertEqual(all_calls["stats"]["tasks"], 2)
        self.assertEqual(all_calls["tabs"]["has_tasks"], 1)
        self.assertEqual(all_calls["tabs"]["complaints"], 2)
        only_other = self.client.get(f"/api/calls?owner_user_id={self.other.id}").json()
        self.assertEqual([c["external_ref"] for c in only_other["items"]], ["CALL-2"])
        with_tasks = self.client.get("/api/calls?view=has_tasks").json()
        self.assertEqual([c["external_ref"] for c in with_tasks["items"]], ["CALL-1234"])
        owners = self.client.get("/api/calls/owners").json()
        self.assertEqual({o["id"] for o in owners}, {self.owner.id, self.other.id})

    # ── HELI-style analysis: turns, summary points, linking hints ──────────
    TURNS = [
        {"speaker": "A", "role": "owner", "start": 0.0, "end": 2.1, "text": "हॅलो बोला", "text_en": "Hello, go ahead."},
        {"speaker": "B", "role": "contact", "start": 2.1, "end": 9.4, "text": "वीस बॅग ओल्या होत्या",
         "text_en": "Twenty bags were wet."},
    ]

    def heli_body(self, **task_over):
        b = self.body(title="Wet cement bags replacement",
                      summary_points=["20 bags arrived wet.", "Replacement promised."],
                      decisions=["Replace 20 bags by 15 Dec."])
        b["transcript"]["turns"] = copy.deepcopy(self.TURNS)
        b["tasks"][0].update(task_over)
        return b

    def test_turns_title_points_and_decisions_are_stored_and_returned(self):
        call_id = self.put(self.heli_body()).json()["call_id"]
        self.as_user = self.owner
        out = self.client.get(f"/api/calls/{call_id}").json()
        self.assertEqual(out["title"], "Wet cement bags replacement")
        self.assertEqual(out["summary_points"], ["20 bags arrived wet.", "Replacement promised."])
        self.assertEqual(out["decisions"], ["Replace 20 bags by 15 Dec."])
        turns = out["transcript"]["turns"]
        self.assertEqual([t["speaker"] for t in turns], ["A", "B"])
        self.assertEqual(turns[1]["text_en"], "Twenty bags were wet.")
        self.assertEqual(turns[1]["role"], "contact")

    def test_old_payload_without_new_fields_still_works(self):
        call_id = self.put(self.body()).json()["call_id"]
        out = self.client.get(f"/api/calls/{call_id}").json()
        self.assertEqual(out["transcript"]["turns"], [])
        self.assertEqual(out["summary_points"], [])
        self.assertIsNone(out["title"])

    def test_overlong_fields_are_cut_not_rejected(self):
        b = self.heli_body()
        b["summary_points"] = ["x" * 900] * 20
        b["transcript"]["turns"][0]["role"] = "boss"
        b["tasks"][0]["assignee_hint"] = "y" * 500
        r = self.put(b)
        self.assertEqual(r.status_code, 200, r.text)
        out = self.client.get(f"/api/calls/{r.json()['call_id']}").json()
        self.assertEqual(len(out["summary_points"]), 8)
        self.assertLessEqual(len(out["summary_points"][0]), 300)
        self.assertEqual(out["transcript"]["turns"][0]["role"], "unknown")

    def test_assignee_hint_gives_task_to_named_person_and_owner_watches(self):
        self.put(self.heli_body(assignee_hint="Other"))
        t1, t2 = self.tasks()
        self.assertEqual(t1.assigned_to_user_id, self.other.id)
        self.assertEqual(t1.watchers, ["Aniruddha K"])
        self.assertEqual(t2.assigned_to_user_id, self.owner.id)

    def test_ambiguous_or_unknown_assignee_hint_stays_with_owner(self):
        with self.Session() as db:
            db.add(User(email="o2@example.com", full_name="Other Two", hashed_password="x",
                        role="user", is_active=True))
            db.commit()
        r = self.put(self.heli_body(assignee_hint="Other"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.tasks()[0].assigned_to_user_id, self.owner.id)

    def test_unknown_assignee_hint_stays_with_owner(self):
        r = self.put(self.heli_body(assignee_hint="Nobody Here"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.tasks()[0].assigned_to_user_id, self.owner.id)
        self.assertEqual(self.tasks()[0].watchers, [])

    def test_po_hint_links_task_and_call(self):
        from app.models.procurement import ProcurementRecord
        with self.Session() as db:
            db.add(ProcurementRecord(crm_no="C1", material_name="Cement", supplier_po_no="PO-77",
                                     supplier_name="Shree Steel"))
            db.commit()
        call_id = self.put(self.heli_body(po_hint="po-77")).json()["call_id"]
        t1 = self.tasks()[0]
        self.assertEqual((t1.supplier_po_no, t1.supplier_name), ("PO-77", "Shree Steel"))
        with self.Session() as db:
            call = db.get(BridgeCall, call_id)
            self.assertEqual((call.po_number, call.supplier_name), ("PO-77", "Shree Steel"))
            self.assertIsNone(call.po_linked_by_user_id)

    def test_auto_po_never_replaces_a_person_decision(self):
        from app.models.procurement import ProcurementRecord
        with self.Session() as db:
            db.add(ProcurementRecord(crm_no="C1", material_name="Cement", supplier_po_no="PO-77",
                                     supplier_name="Shree Steel"))
            db.commit()
        call_id = self.put(self.body()).json()["call_id"]
        with self.Session() as db:  # a person cleared the link in the app
            call = db.get(BridgeCall, call_id)
            call.po_linked_by_user_id = self.owner.id
            db.commit()
        b = self.heli_body()
        b["po_hint"] = "PO-77"
        self.put(b)
        with self.Session() as db:
            self.assertIsNone(db.get(BridgeCall, call_id).po_number)


if __name__ == "__main__":
    unittest.main()
