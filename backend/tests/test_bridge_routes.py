"""The /api/bridge door, and the two places a bridged task calls back out.

The secret tests matter more than they look: `/api/bridge/*` is mounted next to
`auth` and `webhooks` on the open side of `main.py`, outside every RBAC guard,
because its caller is a machine with no session. The only thing between it and
the internet is `require_webhook_secret` — so a test that it is actually
attached, and actually fails closed when no secret is configured, is the test
that the door is a door.
"""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_bridge_routes.sqlite")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import CommunicationTask, User  # noqa: E402
from app.models.task_collaboration import TaskComment  # noqa: E402
from app.routers import bridge as bridge_router  # noqa: E402
from app.routers import communication as comm  # noqa: E402
from app.routers.webhooks import require_webhook_secret  # noqa: E402
from app.schemas.bridge import BridgeAssignee, BridgeCommentIn, BridgeTaskIn  # noqa: E402
from app.schemas.communication_task import CommunicationTaskUpdate  # noqa: E402
from app.services import bridge_service as svc  # noqa: E402


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _staff(db) -> User:
    row = User(email="ninad@zanvargroup.com", full_name="Ninad Pawar",
               hashed_password="x", role="admin", is_active=True)
    db.add(row)
    db.flush()
    return row


def _task_in(**over) -> BridgeTaskIn:
    base = dict(
        external_system="zanflow",
        external_ref="MR-1042-M2",
        title="MR-1042-M2 · Bearing 6205 ZZ",
        external_url="https://zflow.example/materials/MR-1042-M2",
        priority="HIGH",
        status="IN_PROGRESS",
        assigned_by="Ninad Pawar",
    )
    base.update(over)
    return BridgeTaskIn(**base)


class SecretTests(unittest.TestCase):
    def test_the_router_carries_the_shared_secret_dependency(self):
        deps = [d.dependency for d in bridge_router.router.dependencies]
        self.assertIn(require_webhook_secret, deps)

    def test_no_secret_configured_rejects_every_call(self):
        with patch("app.routers.webhooks.settings") as s:
            s.WEBHOOK_SECRET = None
            with self.assertRaises(HTTPException) as caught:
                require_webhook_secret(x_webhook_secret="anything")
        self.assertEqual(caught.exception.status_code, 503)

    def test_a_wrong_secret_is_401(self):
        with patch("app.routers.webhooks.settings") as s:
            s.WEBHOOK_SECRET = "right"
            with self.assertRaises(HTTPException) as caught:
                require_webhook_secret(x_webhook_secret="wrong")
        self.assertEqual(caught.exception.status_code, 401)


class CompanyBindingTests(unittest.TestCase):
    """Which company's schema a bridged task lands in.

    Every other route takes its company from the JWT. This one has no JWT, so
    without an explicit binding it writes to the default company — and staff
    signed in to any other company see none of the tasks ZanFlow has sent.
    That failure is invisible from both ends: the push says SYNCED and the task
    exists, just in a schema nobody is looking at. Found in production.
    """

    def _schema_during(self):
        """Drive the dependency the way FastAPI does — as an async generator.

        The first version of this helper called it synchronously with `next()`,
        which passed against a *sync* dependency and hid the bug that mattered:
        FastAPI runs sync generator dependencies in a threadpool, so setup and
        teardown can land in different contexts and `reset_current_schema`
        raises `ValueError: <Token> was created in a different Context` — a 500
        on every bridge call, raised after the handler had already committed.
        Driving it as async is what the framework actually does.
        """
        import asyncio

        from app.core.tenant import get_current_schema

        async def run():
            gen = bridge_router.use_zanflow_company()
            await gen.__anext__()
            seen = get_current_schema()
            try:
                await gen.__anext__()
            except StopAsyncIteration:
                pass
            return seen, get_current_schema()

        return asyncio.run(run())

    def test_the_dependency_is_async_so_its_token_can_be_reset(self):
        """Pinned as its own test because the failure is invisible in a sync
        unit test and only appears under the real server."""
        import inspect
        assert inspect.isasyncgenfunction(bridge_router.use_zanflow_company), (
            "must be an async generator, or FastAPI runs it in a threadpool and "
            "the ContextVar token cannot be reset"
        )

    def test_unset_keeps_the_default_company(self):
        with patch.object(bridge_router.settings, "ZANFLOW_COMPANY", ""):
            during, after = self._schema_during()
        self.assertEqual(during, "public")
        self.assertEqual(after, "public")

    def test_a_company_code_binds_that_schema(self):
        with patch.object(bridge_router.settings, "ZANFLOW_COMPANY", "101"), \
             patch.object(bridge_router.company_service, "get_schema_for_code",
                          return_value="company_101"):
            during, after = self._schema_during()
        self.assertEqual(during, "company_101")
        self.assertEqual(after, "public", "the schema must not leak past the request")

    def test_an_unresolvable_code_falls_back_instead_of_500ing(self):
        """A typo in the env must not take the whole door down — the task still
        arrives, in the default company, and the log says why."""
        with patch.object(bridge_router.settings, "ZANFLOW_COMPANY", "nope"), \
             patch.object(bridge_router.company_service, "get_schema_for_code",
                          side_effect=ValueError("no such company")):
            during, after = self._schema_during()
        self.assertEqual(during, "public")
        self.assertEqual(after, "public")

    def test_the_binding_is_actually_attached_to_the_router(self):
        deps = [d.dependency for d in bridge_router.router.dependencies]
        self.assertIn(bridge_router.use_zanflow_company, deps)


class UpsertRouteTests(unittest.TestCase):
    def test_creating_reports_created_and_logs_the_activity(self):
        with _temp_db() as db:
            out = bridge_router.upsert_bridge_task(_task_in(), db=db)
            self.assertTrue(out.created)
            self.assertEqual(out.status, "IN_PROGRESS")
            types = [a.activity_type for a in db.query(
                __import__("app.models.task_collaboration", fromlist=["x"]).TaskActivityLog
            ).all()]
            self.assertIn("CREATED", types)

    def test_pushing_the_same_ref_twice_reports_created_false_and_keeps_one_row(self):
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            out = bridge_router.upsert_bridge_task(_task_in(title="renamed"), db=db)
            self.assertFalse(out.created)
            self.assertEqual(db.query(CommunicationTask).count(), 1)

    def test_an_unmapped_assignee_is_reported_not_refused(self):
        with _temp_db() as db:
            out = bridge_router.upsert_bridge_task(
                _task_in(assignee=BridgeAssignee(display_name="Shop Floor Store")), db=db
            )
            self.assertTrue(out.unmapped_assignee)
            self.assertIsNone(out.assigned_to_user_id)
            self.assertEqual(out.assigned_to, "Shop Floor Store")
            self.assertEqual(db.query(CommunicationTask).count(), 1)

    def test_read_back_reports_current_state(self):
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            out = bridge_router.read_bridge_task("MR-1042-M2", db=db)
            self.assertTrue(out["found"])
            self.assertEqual(out["status"], "IN_PROGRESS")

    def test_read_back_of_an_unknown_ref_is_found_false_not_an_error(self):
        with _temp_db() as db:
            self.assertEqual(bridge_router.read_bridge_task("nope", db=db), {"found": False})

    def test_task_source_cannot_be_set_by_the_caller(self):
        """INTERNAL is imposed. An external system does not get to label its
        work as an escalation to jump the board's filters."""
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            row = db.query(CommunicationTask).one()
            self.assertEqual(row.task_source, "INTERNAL")
        self.assertNotIn("task_source", BridgeTaskIn.model_fields)


class InboundCommentTests(unittest.TestCase):
    """Comments arriving from ZanFlow, and the reason they use their own door."""

    def test_a_comment_lands_on_the_bridged_task(self):
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            out = bridge_router.add_bridge_comment(
                "MR-1042-M2",
                BridgeCommentIn(comment="Store has checked stock.", author="Ninad Pawar"),
                db=db,
            )
            row = db.query(TaskComment).one()
            self.assertEqual(row.comment, "Store has checked stock.")
            self.assertEqual(row.created_by, "Ninad Pawar")
            self.assertIsNone(row.created_by_id, "the author has no account here")
            self.assertEqual(out["task_id"], row.task_id)

    def test_it_does_not_notify_zanflow_back(self):
        """The loop guard. `communication.add_task_comment` calls notify_zanflow
        on its way out; if this reused that, the comment would be sent straight
        back to the system it came from, written to the line again, and pushed
        here again."""
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            with patch.object(svc.settings, "ZANFLOW_API_BASE", "https://zf.example"), \
                 patch.object(svc.settings, "ZANFLOW_CALLBACK_SECRET", "s3cret"), \
                 patch.object(svc.requests, "post") as post:
                bridge_router.add_bridge_comment(
                    "MR-1042-M2", BridgeCommentIn(comment="no echo please"), db=db
                )
            post.assert_not_called()

    def test_the_comment_counter_moves_so_the_card_is_honest(self):
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            bridge_router.add_bridge_comment(
                "MR-1042-M2", BridgeCommentIn(comment="one"), db=db)
            bridge_router.add_bridge_comment(
                "MR-1042-M2", BridgeCommentIn(comment="two"), db=db)
            task = db.query(CommunicationTask).one()
            self.assertEqual(task.comments_count, 2)

    def test_an_unknown_ref_is_404(self):
        with _temp_db() as db:
            with self.assertRaises(HTTPException) as caught:
                bridge_router.add_bridge_comment(
                    "MR-9999-M9", BridgeCommentIn(comment="hello"), db=db)
            self.assertEqual(caught.exception.status_code, 404)

    def test_an_empty_comment_is_refused(self):
        with _temp_db() as db:
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            with self.assertRaises(HTTPException) as caught:
                bridge_router.add_bridge_comment(
                    "MR-1042-M2", BridgeCommentIn(comment="   "), db=db)
            self.assertEqual(caught.exception.status_code, 422)


class CallbackHookTests(unittest.TestCase):
    """Status changes and comments must reach ZanFlow from every surface."""

    def test_a_status_change_notifies(self):
        with _temp_db() as db:
            actor = _staff(db)
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            task = db.query(CommunicationTask).one()
            task.assigned_to_user_id = actor.id  # people only edit tasks they are on
            db.commit()

            with patch.object(comm.bridge, "safe_notify") as notify:
                comm.update_task(
                    task_id=task.id,
                    payload=CommunicationTaskUpdate(status="WAITING_SUPPLIER"),
                    db=db, actor=actor,
                )
            notify.assert_called_once()
            self.assertEqual(notify.call_args.kwargs["event"], "STATUS_CHANGED")
            self.assertEqual(notify.call_args.kwargs["status"], "WAITING_SUPPLIER")

    def test_an_edit_that_changes_no_status_does_not_notify(self):
        with _temp_db() as db:
            actor = _staff(db)
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            task = db.query(CommunicationTask).one()
            task.assigned_to_user_id = actor.id  # people only edit tasks they are on
            db.commit()

            with patch.object(comm.bridge, "safe_notify") as notify:
                comm.update_task(
                    task_id=task.id,
                    payload=CommunicationTaskUpdate(title="just a rename"),
                    db=db, actor=actor,
                )
            notify.assert_not_called()

    def test_a_comment_notifies_with_its_text(self):
        with _temp_db() as db:
            actor = _staff(db)
            bridge_router.upsert_bridge_task(_task_in(), db=db)
            task = db.query(CommunicationTask).one()
            task.assigned_to_user_id = actor.id  # people only edit tasks they are on
            db.commit()

            with patch.object(comm.bridge, "safe_notify") as notify:
                comm.add_task_comment(
                    task_id=task.id,
                    body={"comment": "Quote chased, supplier says Tuesday."},
                    db=db, actor=actor,
                )
            notify.assert_called_once()
            self.assertEqual(notify.call_args.kwargs["event"], "COMMENT_ADDED")
            self.assertEqual(
                notify.call_args.kwargs["comment"], "Quote chased, supplier says Tuesday."
            )
            self.assertEqual(notify.call_args.kwargs["actor"], "Ninad Pawar")

    def test_an_ordinary_task_notifies_nobody(self):
        """The hook fires for every task; `notify_zanflow` is what filters. Prove
        the filter holds, or every PO task would POST to ZanFlow."""
        with _temp_db() as db:
            actor = _staff(db)
            row = CommunicationTask(title="chase Acme", status="TODO", assigned_to_user_id=actor.id)
            db.add(row)
            db.commit()

            with patch.object(svc.settings, "ZANFLOW_API_BASE", "https://zf.example"), \
                 patch.object(svc.settings, "ZANFLOW_CALLBACK_SECRET", "s3cret"), \
                 patch.object(svc.requests, "post") as post:
                post.return_value = MagicMock(status_code=200)
                comm.update_task(
                    task_id=row.id,
                    payload=CommunicationTaskUpdate(status="DONE"),
                    db=db, actor=actor,
                )
            post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
