import sqlite3
import threading
import time
import math
import os
import logging
from contextlib import closing
from datetime import datetime, timedelta, timezone

import config

logger = logging.getLogger(__name__)

_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)
_DEFAULT_DB_PATH = getattr(
    config, 'DB_PATH', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'health_guard.db')
)
DB_PATH = os.environ.get('HEALTHGUARD_DB_PATH', '').strip() or _DEFAULT_DB_PATH
_init_lock = threading.RLock()
_initialized_paths = set()


def get_db_path(db_path=None) -> str:
    """Resolve database file path: explicit arg -> HEALTHGUARD_DB_PATH env -> module DB_PATH."""
    if db_path is not None:
        resolved = os.fspath(db_path)
        if isinstance(resolved, bytes):
            resolved = os.fsdecode(resolved)
        if resolved.strip():
            return resolved
    env_path = os.environ.get('HEALTHGUARD_DB_PATH', '').strip()
    if env_path:
        return env_path
    return DB_PATH or _DEFAULT_DB_PATH


def format_timestamp(ts: float, fmt: str = '%Y-%m-%d') -> str:
    """Format epoch seconds without failing on Windows CRT pre-1970/out-of-range timestamps."""
    if not math.isfinite(ts):
        return datetime.now().strftime(fmt)
    try:
        return datetime.fromtimestamp(ts).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        try:
            return (_EPOCH_UTC + timedelta(seconds=ts)).strftime(fmt)
        except (OverflowError, ValueError):
            clamped = datetime.min if ts < 0 else datetime.max
            return clamped.strftime(fmt)


def _get_conn(db_path=None):
    target = os.path.abspath(get_db_path(db_path))
    with _init_lock:
        if target not in _initialized_paths or not os.path.exists(target):
            init_db(target)
    return closing(sqlite3.connect(target, timeout=10.0))


def init_db(db_path=None) -> str:
    target = os.path.abspath(get_db_path(db_path))
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with closing(sqlite3.connect(target, timeout=10.0)) as conn:
            with conn:
                conn.execute('PRAGMA journal_mode=WAL;')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp REAL,
                        date_str TEXT,
                        event_type TEXT,
                        severity TEXT,
                        confidence REAL,
                        description TEXT
                    )
                ''')
        with _init_lock:
            _initialized_paths.add(target)
        logger.info("Database initialized.")
    except Exception as e:
        logger.error(f"DB Init Error: {e}")
    return target


def log_event(event_type, severity, confidence, description, timestamp=None, db_path=None):
    try:
        ts = float(timestamp) if timestamp is not None else time.time()
        date_str = format_timestamp(ts, '%Y-%m-%d')
        with _get_conn(db_path=db_path) as conn:
            with conn:
                conn.execute('''
                    INSERT INTO events (timestamp, date_str, event_type, severity, confidence, description)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (ts, date_str, event_type, severity, confidence, description))
    except Exception as e:
        logger.error(f"DB Insert Error: {e}")


def get_recent_events(limit=50, db_path=None):
    try:
        with _get_conn(db_path=db_path) as conn:
            rows = conn.execute('''
                SELECT timestamp, event_type, severity, confidence, description
                FROM events
                ORDER BY timestamp DESC
                LIMIT ?
            ''', (limit,)).fetchall()

        return [
            {
                'timestamp': r[0],
                'event_type': r[1],
                'severity': r[2],
                'confidence': r[3],
                'description': r[4]
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"DB Select Error: {e}")
        return []


def get_weekly_stats(db_path=None):
    """Returns event counts grouped by date for the last 7 calendar days."""
    try:
        start_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)
        cutoff_ts = start_day.timestamp()
        with _get_conn(db_path=db_path) as conn:
            rows = conn.execute('''
                SELECT date_str, severity, COUNT(*)
                FROM events
                WHERE timestamp >= ?
                GROUP BY date_str, severity
                ORDER BY date_str ASC
            ''', (cutoff_ts,)).fetchall()

        stats = {}
        for date_str, severity, count in rows:
            if date_str not in stats:
                stats[date_str] = {'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'normal': 0}
            if severity in stats[date_str]:
                stats[date_str][severity] = count

        return stats
    except Exception as e:
        logger.error(f"DB Stats Error: {e}")
        return {}


get_stats = get_weekly_stats


def get_all_events_for_export(db_path=None):
    try:
        with _get_conn(db_path=db_path) as conn:
            return conn.execute(
                'SELECT timestamp, event_type, severity, confidence, description FROM events ORDER BY timestamp DESC'
            ).fetchall()
    except Exception as e:
        logger.error(f"DB Export Error: {e}")
        return []
