"""Point-in-time Daily Tracker JSON snapshots and revision-checked restores."""
import hashlib
import json
import time

from storage import check, stop, unique, validate

MAX_BYTES = 32 * 1024 * 1024


def snapshot(store, now=None) -> bytes:
    # Store.transact can expire a timer. A backup must never change local state.
    with store.connect() as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        state = store.read(db)
        if now is None:
            now = time.time_ns() // 1_000_000
        db.commit()
    stop(state, now)
    raw = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    check(len(raw) <= MAX_BYTES, "Backup exceeds the size limit")
    return raw


def validate_backup(raw: bytes, digest: str) -> dict:
    check(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "Invalid backup size")
    check(type(digest) is str and len(digest) == 64 and
          hashlib.sha256(raw).hexdigest() == digest.lower(), "Backup checksum mismatch")
    try:
        state = validate(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid Daily Tracker backup") from exc
    check(state["running"] is None, "A backup cannot contain a running timer")
    return state


def restore(store, raw: bytes, digest: str, revision: int) -> dict:
    check(type(revision) is int and revision >= 0, "Invalid tracker revision")
    state = validate_backup(raw, digest)
    # Store.write records the previous state, updates the revision and verifies
    # the replacement in the same transaction. A failed write rolls back both.
    return store.transact(lambda current, now: current.update(state),
                          expected=revision, source="google-drive-restore")
