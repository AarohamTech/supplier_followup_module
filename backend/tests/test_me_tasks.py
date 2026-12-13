"""GET /api/me/tasks: another app logs in with an H-Connect account and gets
only that account's tasks. The user comes from the bearer token, never from a
query parameter."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import unittest  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.core.roles import Role  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models.communication_task import CommunicationTask  # noqa: E402
from app.models.supplier import SupplierMaster  # noqa: E402
from app.services import company_service, user_service  # noqa: E402

PASSWORD = "secret123"


class MeTasksTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        company_service.seed_companies(self.db)
        db = self.db
        self.alice = user_service.create_user(
            db, email="alice@example.com", password=PASSWORD, full_name="Alice", role=Role.USER)
        self.bob = user_service.create_user(
            db, email="bob@example.com", password=PASSWORD, full_name="Bob", role=Role.USER)
        self.admin = user_service.create_user(
            db, email="admin@example.com", password=PASSWORD, full_name="Admin", role=Role.ADMIN)
        self.emp = user_service.create_user(
            db, email="desk1@employee.local", password=PASSWORD, full_name="Desk One",
            role=Role.EMPLOYEE, emp_code="E1", username="DESK1")
        supplier = SupplierMaster(supplier_name="SHIVAM ENGINEERS")
        db.add(supplier)
        db.commit()
        user_service.create_user(
            db, email="shivam@supplier.com", password=PASSWORD, full_name="Shivam",
            role=Role.SUPPLIER, supplier_id=supplier.id,
            company_id=company_service.get_by_code(db, "102").id, check_email=False)

        past = datetime.utcnow() - timedelta(days=2)
        future = datetime.utcnow() + timedelta(days=5)
        db.add_all([
            CommunicationTask(title="alice assigned", status="TODO", due_date=future,
                              assigned_to_user_id=self.alice.id, watchers=[]),
            CommunicationTask(title="alice created, overdue", status="IN_PROGRESS", due_date=past,
                              created_by_user_id=self.alice.id, watchers=[]),
            CommunicationTask(title="alice watching", status="TODO",
                              watchers=[self.alice.id]),
            CommunicationTask(title="alice done", status="DONE",
                              assigned_to_user_id=self.alice.id, watchers=[]),
            CommunicationTask(title="bob only", status="TODO",
                              assigned_to_user_id=self.bob.id, watchers=[]),
            CommunicationTask(title="nobody", status="TODO", watchers=[]),
            CommunicationTask(title="admin assigned", status="TODO",
                              assigned_to_user_id=self.admin.id, watchers=[]),
            CommunicationTask(title="admin done", status="DONE",
                              assigned_to_user_id=self.admin.id, watchers=[]),
            CommunicationTask(title="employee assigned", status="TODO",
                              assigned_to_user_id=self.emp.id, watchers=[]),
        ])
        db.commit()
        main_mod.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(main_mod.app)

    def tearDown(self):
        main_mod.app.dependency_overrides.clear()
        self.db.close()

    def _token(self, **creds) -> str:
        r = self.client.post("/api/auth/mobile/login", json={"password": PASSWORD, **creds})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"]

    def _titles(self, token: str, params: dict | None = None) -> list[str]:
        r = self.client.get("/api/me/tasks", params=params or {},
                            headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 200, r.text)
        return [t["title"] for t in r.json()]

    def test_only_the_logged_in_users_open_tasks(self):
        titles = self._titles(self._token(email="alice@example.com"))
        self.assertEqual(set(titles), {"alice assigned", "alice created, overdue", "alice watching"})
        # Ordered by due date, tasks without a due date last.
        self.assertEqual(titles[-1], "alice watching")

    def test_another_users_tasks_are_never_returned(self):
        titles = self._titles(self._token(email="bob@example.com"))
        self.assertEqual(titles, ["bob only"])

    def test_admin_gets_own_tasks_only_including_done(self):
        titles = self._titles(self._token(email="admin@example.com"))
        self.assertEqual(set(titles), {"admin assigned", "admin done"})

    def test_employee_login_works(self):
        titles = self._titles(self._token(username="DESK1"))
        self.assertEqual(titles, ["employee assigned"])

    def test_user_param_cannot_switch_user(self):
        # Unknown query params are ignored: the token alone decides the user.
        titles = self._titles(self._token(email="bob@example.com"),
                              {"user_id": self.alice.id, "email": "alice@example.com"})
        self.assertEqual(titles, ["bob only"])

    def test_filters(self):
        token = self._token(email="alice@example.com")
        self.assertEqual(self._titles(token, {"status": "in_progress"}), ["alice created, overdue"])
        self.assertEqual(self._titles(token, {"overdue": "true"}), ["alice created, overdue"])
        self.assertEqual(len(self._titles(token, {"limit": 1})), 1)

    def test_supplier_login_refused(self):
        token = self._token(email="shivam@supplier.com")
        r = self.client.get("/api/me/tasks", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 403)

    def test_no_or_bad_token_is_401(self):
        self.assertEqual(self.client.get("/api/me/tasks").status_code, 401)
        r = self.client.get("/api/me/tasks", headers={"Authorization": "Bearer not-a-token"})
        self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
