"""Gmail-style, per-user read / unread state for Communication Hub supplier mails.

Rule for one INCOMING message and one staff user:

* the user has a row in ``communication_message_reads`` -> that row decides
  (``is_read``), so "Mark as unread" / "Mark as read" always win;
* no row, and the message is tracked per user (``read_tracked``) -> unread:
  somebody else opened it, this user has not;
* no row, not tracked -> the old shared state: unread while ``read_at`` is NULL.
  Mails that were read before per-user tracking started stay read for everyone,
  so switching this on does not flood every user with old "unread" mail.

Marking a mail read for a user also fills the shared ``read_at`` the first time
(and flags the message ``read_tracked``), because reports and the employee
portal still read ``read_at`` as "someone opened it" — that meaning is kept.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from ..models.communication_message import CommunicationMessage
from ..models.communication_message_read import CommunicationMessageRead

M = CommunicationMessage
R = CommunicationMessageRead


def unread_clause(user_id: Optional[int]):
    """SQL condition: message is unread for ``user_id`` (None = old shared rule).

    Use together with ``direction == 'INCOMING'``."""
    if user_id is None:
        return M.read_at.is_(None)
    own_read = exists().where(R.message_id == M.id, R.user_id == user_id, R.is_read.is_(True))
    own_unread = exists().where(R.message_id == M.id, R.user_id == user_id, R.is_read.is_(False))
    return and_(
        ~own_read,
        or_(own_unread, M.read_at.is_(None), M.read_tracked.is_(True)),
    )


def own_states(db: Session, user_id: Optional[int], message_ids: Iterable[int]) -> dict[int, bool]:
    """{message_id: is_read} of the user's own rows for these messages."""
    ids = sorted({int(i) for i in message_ids if i is not None})
    if user_id is None or not ids:
        return {}
    out: dict[int, bool] = {}
    for start in range(0, len(ids), 900):  # stay under SQL parameter limits
        chunk = ids[start:start + 900]
        for mid, is_read in db.execute(
            select(R.message_id, R.is_read).where(R.user_id == user_id, R.message_id.in_(chunk))
        ).all():
            out[int(mid)] = bool(is_read)
    return out


def is_unread(
    states: dict[int, bool],
    message_id: int,
    read_at: Optional[datetime],
    read_tracked: Optional[bool],
    user_id: Optional[int],
) -> bool:
    """Python twin of :func:`unread_clause` for rows already loaded."""
    if user_id is not None and message_id in states:
        return not states[message_id]
    if user_id is not None and read_tracked:
        return True
    return read_at is None


def set_state(
    db: Session,
    user_id: Optional[int],
    messages: Iterable[CommunicationMessage],
    is_read: bool,
) -> int:
    """Mark ``messages`` read / unread for ``user_id``. Returns how many changed
    for that user. Does not commit. ``user_id`` None = old shared behaviour
    (mark read only)."""
    msgs = [m for m in messages if m is not None and m.direction == "INCOMING"]
    if not msgs:
        return 0
    now = datetime.utcnow()
    if user_id is None:
        if not is_read:
            return 0
        changed = 0
        for m in msgs:
            if m.read_at is None:
                m.read_at = now
                changed += 1
        return changed

    states = own_states(db, user_id, [m.id for m in msgs])
    existing = {
        r.message_id: r
        for r in db.scalars(
            select(R).where(R.user_id == user_id, R.message_id.in_([m.id for m in msgs]))
        ).all()
    }
    changed = 0
    for m in msgs:
        was_unread = is_unread(states, m.id, m.read_at, m.read_tracked, user_id)
        if is_read:
            # First reader of a still-unread mail: from now on everyone else
            # keeps their own unread badge until they open it too.
            if m.read_at is None:
                m.read_at = now
                m.read_tracked = True
        row = existing.get(m.id)
        if row is None:
            db.add(R(message_id=m.id, user_id=user_id, is_read=is_read, updated_at=now))
        elif row.is_read != is_read:
            row.is_read = is_read
            row.updated_at = now
        if was_unread == is_read:  # state flipped for this user
            changed += 1
    db.flush()
    return changed


# ── Important (star) and Pin: per user, any mail of the thread ──────────────
def own_flags(db, user_id, message_ids) -> dict[int, tuple[bool, bool]]:
    """{message_id: (important, pinned)} for this user; missing = neither."""
    from ..models.communication_message_flag import CommunicationMessageFlag as F

    ids = list({i for i in message_ids if i is not None})
    if user_id is None or not ids:
        return {}
    out: dict[int, tuple[bool, bool]] = {}
    for start in range(0, len(ids), 900):
        rows = db.execute(
            select(F.message_id, F.is_important, F.is_pinned).where(
                F.user_id == user_id, F.message_id.in_(ids[start:start + 900])
            )
        ).all()
        out.update({mid: (bool(imp), bool(pin)) for mid, imp, pin in rows})
    return out


def set_flags(db, user_id: int, message_id: int, *, important=None, pinned=None) -> tuple[bool, bool]:
    """Set this user's star / pin on one mail; None leaves a flag as it is.
    Flushes, does not commit. Returns the new (important, pinned)."""
    from ..models.communication_message_flag import CommunicationMessageFlag as F

    row = db.execute(
        select(F).where(F.user_id == user_id, F.message_id == message_id)
    ).scalar_one_or_none()
    if row is None:
        row = F(message_id=message_id, user_id=user_id, is_important=False, is_pinned=False)
        db.add(row)
    if important is not None:
        row.is_important = bool(important)
    if pinned is not None:
        row.is_pinned = bool(pinned)
    db.flush()
    return bool(row.is_important), bool(row.is_pinned)
