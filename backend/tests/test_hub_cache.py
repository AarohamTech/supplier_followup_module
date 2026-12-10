"""Optional Redis cache for the Communication Hub (app/services/hub_cache.py).

Uses an in-memory fake Redis and in-memory SQLite — no Redis server needed,
production data untouched. The key promise under test: a cached Hub list is
never served after a committed change to Hub data."""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_hub_cache.sqlite")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.tenant import use_company  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402,F401
    CommunicationMessage,
    Notification,
    ProcurementRecord,
    SupplierMaster,
)
from app.routers import communication_hub  # noqa: E402
from app.services import hub_cache  # noqa: E402


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key):
        val = self.store.get(key)
        if key != hub_cache._VERSION_KEY:
            if val is None:
                self.misses += 1
            else:
                self.hits += 1
        return val

    def setex(self, key, ttl, value):
        self.store[key] = value.encode() if isinstance(value, str) else value

    def incr(self, key):
        n = int(self.store.get(key, b"0")) + 1
        self.store[key] = str(n).encode()
        return n

    @property
    def version(self) -> int:
        return int(self.store.get(hub_cache._VERSION_KEY, b"0"))


class BrokenRedis:
    def __getattr__(self, name):
        def fail(*a, **k):
            raise ConnectionError("redis down")
        return fail


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    hub_cache.install_write_tracking(engine)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _seed(db):
    db.add(SupplierMaster(supplier_name="ACME TOOLS", is_active=True))
    db.add(ProcurementRecord(crm_no="C-1", material_name="Bolt",
                             supplier_po_no="ACME-1", supplier_name="ACME TOOLS"))
    db.commit()


def _incoming(db, read=False):
    db.add(CommunicationMessage(
        direction="INCOMING", status="RECEIVED", channel="EMAIL",
        supplier_name="ACME TOOLS", supplier_po_no="ACME-1", subject="reply", body="hi",
        read_at=datetime.utcnow() if read else None,
    ))
    db.commit()


def _acme(db):
    rows = communication_hub.list_suppliers(db=db)
    return next(r for r in rows if r["supplier_name"] == "ACME TOOLS")


class HubCacheTests(unittest.TestCase):
    def setUp(self):
        self._enabled = settings.HUB_CACHE_ENABLED
        settings.HUB_CACHE_ENABLED = True
        self.redis = FakeRedis()
        hub_cache.set_client(self.redis)

    def tearDown(self):
        settings.HUB_CACHE_ENABLED = self._enabled
        hub_cache.set_client(None)

    def test_second_load_is_served_from_cache(self):
        with _temp_db() as db:
            _seed(db)
            first = _acme(db)
            second = _acme(db)
            self.assertEqual(first, second)
            self.assertEqual((self.redis.misses, self.redis.hits), (1, 1))

    def test_new_supplier_reply_is_never_hidden_by_the_cache(self):
        with _temp_db() as db:
            _seed(db)
            self.assertEqual(_acme(db)["unread_inbound"], 0)  # cached now
            _incoming(db)  # committed write → cache version bumps
            self.assertEqual(_acme(db)["unread_inbound"], 1)
            # Marking it read clears the badge again, also through the cache.
            msg = db.query(CommunicationMessage).one()
            msg.read_at = datetime.utcnow()
            db.commit()
            self.assertEqual(_acme(db)["unread_inbound"], 0)

    def test_core_update_statements_also_invalidate(self):
        from sqlalchemy import update

        with _temp_db() as db:
            _seed(db)
            _incoming(db)
            self.assertEqual(_acme(db)["unread_inbound"], 1)
            db.execute(update(CommunicationMessage).values(read_at=datetime.utcnow()))
            db.commit()
            self.assertEqual(_acme(db)["unread_inbound"], 0)

    def test_rollback_and_ignored_tables_do_not_invalidate(self):
        with _temp_db() as db:
            _seed(db)
            v = self.redis.version
            db.add(CommunicationMessage(direction="INCOMING", status="RECEIVED", channel="EMAIL",
                                        supplier_name="ACME TOOLS", subject="x", body="x"))
            db.flush()
            db.rollback()
            self.assertEqual(self.redis.version, v)
            db.add(Notification(user_id=1, type="INFO", title="hello", body="x"))
            db.commit()
            self.assertEqual(self.redis.version, v)

    def test_keys_are_separate_per_company_and_per_user(self):
        with _temp_db() as db:
            _seed(db)
            _acme(db)
            with use_company("company_b"):
                _acme(db)  # other company → its own entry, not a hit
            self.assertEqual((self.redis.misses, self.redis.hits), (2, 0))
        self.assertEqual(hub_cache.scope_key(None), "all")

        class _Scope:
            user_id = 7
        self.assertEqual(hub_cache.scope_key(_Scope()), "u7")

    def test_redis_down_falls_back_to_database(self):
        hub_cache.set_client(BrokenRedis())
        with _temp_db() as db:
            _seed(db)
            _incoming(db)
            self.assertEqual(_acme(db)["unread_inbound"], 1)

    def test_disabled_means_no_redis_calls(self):
        settings.HUB_CACHE_ENABLED = False
        with _temp_db() as db:
            _seed(db)
            _acme(db)
            _acme(db)
        self.assertEqual(self.redis.store, {})

    def test_is_hub_write(self):
        w = hub_cache.is_hub_write
        self.assertTrue(w("INSERT INTO communication_messages (a) VALUES (?)"))
        self.assertTrue(w('UPDATE "tenant_a"."procurement_records" SET signal=?'))
        self.assertTrue(w("DELETE FROM communication_tasks WHERE id=?"))
        self.assertFalse(w("SELECT * FROM communication_messages"))
        self.assertFalse(w("INSERT INTO notifications (a) VALUES (?)"))
        self.assertFalse(w('SET search_path TO "x", public'))


if __name__ == "__main__":
    unittest.main()
