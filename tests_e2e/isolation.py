"""Strict state isolation and workspace non-mutation guards for E2E tests."""

from __future__ import annotations

import copy
import gc
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple


ASD_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

PROTECTED_FILES = (
    "health_guard.db",
    "health_guard.db-shm",
    "health_guard.db-wal",
    os.path.join("data", "user_settings.json"),
    os.path.join("data", "settings.json"),
    os.path.join("data", "safe_zones.json"),
    "stroke_detection.log",
)


def _ensure_asd_on_path() -> None:
    if ASD_ROOT not in sys.path:
        sys.path.insert(0, ASD_ROOT)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_listing_signature(dir_path: str) -> List[Tuple[str, int, int]]:
    if not os.path.isdir(dir_path):
        return []
    items: List[Tuple[str, int, int]] = []
    for name in sorted(os.listdir(dir_path)):
        full = os.path.join(dir_path, name)
        if os.path.isfile(full):
            st = os.stat(full)
            items.append((name, st.st_size, st.st_mtime_ns))
    return items


def snapshot_protected_paths() -> Dict[str, Any]:
    """Capture non-mutating snapshot of protected files/dirs in d:\\ASD."""
    files_snap: Dict[str, Any] = {}
    for rel in PROTECTED_FILES:
        full = os.path.join(ASD_ROOT, rel)
        if os.path.exists(full):
            st = os.stat(full)
            files_snap[rel] = {
                "exists": True,
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "sha256": _sha256_file(full),
            }
        else:
            files_snap[rel] = {"exists": False}

    return {
        "files": files_snap,
        "data_dir": _dir_listing_signature(os.path.join(ASD_ROOT, "data")),
        "records_dir": _dir_listing_signature(os.path.join(ASD_ROOT, "static", "records")),
    }


def assert_protected_paths_unchanged(before: Dict[str, Any]) -> None:
    """Raise AssertionError if any protected path in d:\\ASD was created, deleted, or modified."""
    after = snapshot_protected_paths()
    diffs: List[str] = []

    for rel, prev in before["files"].items():
        curr = after["files"][rel]
        if prev["exists"] != curr["exists"]:
            diffs.append(f"{rel}: existence changed ({prev['exists']} -> {curr['exists']})")
        elif prev["exists"]:
            if prev["size"] != curr["size"] or prev["sha256"] != curr["sha256"]:
                diffs.append(
                    f"{rel}: content changed (size {prev['size']}->{curr['size']}, "
                    f"sha256 {prev['sha256'][:10]}->{curr['sha256'][:10]})"
                )

    if before["data_dir"] != after["data_dir"]:
        diffs.append(f"data/ changed: {before['data_dir']} -> {after['data_dir']}")

    if before["records_dir"] != after["records_dir"]:
        diffs.append(
            f"static/records/ changed: count {len(before['records_dir'])} -> {len(after['records_dir'])}"
        )

    if diffs:
        raise AssertionError("Protected d:\\ASD paths were mutated:\n  - " + "\n  - ".join(diffs))


def _snapshot_module_attrs(mod: Any) -> Dict[str, Any]:
    snap: Dict[str, Any] = {}
    for k, v in vars(mod).items():
        if k.startswith("__") or callable(v) or isinstance(v, type(sys)):
            continue
        try:
            snap[k] = copy.deepcopy(v)
        except Exception:
            snap[k] = v
    return snap


def _restore_module_attrs(mod: Any, snap: Dict[str, Any]) -> None:
    for k in list(vars(mod).keys()):
        if k.startswith("__"):
            continue
        v = vars(mod)[k]
        if callable(v) or isinstance(v, type(sys)):
            continue
        if k not in snap:
            try:
                delattr(mod, k)
            except Exception:
                pass
    for k, v in snap.items():
        try:
            setattr(mod, k, copy.deepcopy(v))
        except Exception:
            setattr(mod, k, v)


class IsolatedRuntime:
    """
    Context manager that isolates all mutable runtime state into a TemporaryDirectory:
    - Redirects HEALTHGUARD_DB_PATH & database.DB_PATH
    - Redirects config.BASE_DIR, DATA_DIR, SETTINGS_FILE, USER_SETTINGS_FILE,
      SAFE_ZONES_FILE, LOG_FILE while pinning ASSETS_DIR / POSE_MODEL_PATH / OBJECT_MODEL_PATH
      to d:\\ASD\\assets\\...
    - Clears SAFE_ZONES by default and disables external Ntfy/SMTP/Telegram alerts
    - Restores os.environ, config.*, and database.DB_PATH cleanly on exit
    """

    def __init__(
        self,
        *,
        allow_alerts: bool = False,
        clear_safe_zones: bool = True,
        camera_source: Any = 0,
    ) -> None:
        self.allow_alerts = allow_alerts
        self.clear_safe_zones = clear_safe_zones
        self.camera_source = camera_source

        self._temp_dir_obj: Optional[tempfile.TemporaryDirectory] = None
        self.temp_dir: str = ""
        self.db_path: str = ""
        self.data_dir: str = ""
        self.settings_file: str = ""
        self.user_settings_file: str = ""
        self.safe_zones_file: str = ""
        self.log_file: str = ""
        self.records_dir: str = ""

        self._saved_environ: Dict[str, str] = {}
        self._saved_config_attrs: Dict[str, Any] = {}
        self._saved_config_funcs: Dict[str, Any] = {}
        self._saved_db_path: Optional[str] = None
        self._config_mod: Any = None
        self._database_mod: Any = None
        self.observed_import_db_path: Optional[str] = None

    def __enter__(self) -> "IsolatedRuntime":
        _ensure_asd_on_path()
        self._saved_environ = dict(os.environ)

        self._temp_dir_obj = tempfile.TemporaryDirectory(prefix="hg_e2e_")
        self.temp_dir = self._temp_dir_obj.name
        self.data_dir = os.path.join(self.temp_dir, "data")
        self.records_dir = os.path.join(self.temp_dir, "static", "records")
        self.log_file = os.path.join(self.temp_dir, "logs", "stroke_detection.log")
        self.db_path = os.path.join(self.temp_dir, "test_health_guard.db")
        self.settings_file = os.path.join(self.data_dir, "settings.json")
        self.user_settings_file = os.path.join(self.data_dir, "user_settings.json")
        self.safe_zones_file = os.path.join(self.data_dir, "safe_zones.json")

        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.records_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.log_file), exist_ok=True)

        os.environ["HEALTHGUARD_DB_PATH"] = self.db_path
        os.environ["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
        os.environ["STROKE_CAMERA_SOURCE"] = str(self.camera_source)
        os.environ["STROKE_DASHBOARD_PASSWORD"] = ""
        if not self.allow_alerts:
            os.environ["STROKE_SMTP_SERVER"] = "127.0.0.1"
            os.environ["STROKE_SMTP_PORT"] = "0"

        import config as cfg_mod

        self._config_mod = cfg_mod
        self._saved_config_attrs = _snapshot_module_attrs(cfg_mod)

        real_assets = os.path.join(ASD_ROOT, "assets")
        variant = getattr(cfg_mod, "POSE_MODEL_VARIANT", "full")
        cfg_mod.ASSETS_DIR = real_assets
        cfg_mod.POSE_MODEL_PATH = os.path.join(real_assets, f"pose_landmarker_{variant}.task")
        cfg_mod.OBJECT_MODEL_PATH = os.path.join(real_assets, "efficientdet_lite0.tflite")

        cfg_mod.BASE_DIR = self.temp_dir
        cfg_mod.DATA_DIR = self.data_dir
        if hasattr(cfg_mod, "SETTINGS_FILE"):
            cfg_mod.SETTINGS_FILE = self.settings_file
        cfg_mod.USER_SETTINGS_FILE = self.user_settings_file
        if hasattr(cfg_mod, "DB_PATH"):
            cfg_mod.DB_PATH = self.db_path
        cfg_mod.SAFE_ZONES_FILE = self.safe_zones_file
        cfg_mod.LOG_FILE = self.log_file
        cfg_mod.CAMERA_SOURCE = self.camera_source
        cfg_mod.DASHBOARD_PASSWORD = ""

        if self.clear_safe_zones:
            cfg_mod.SAFE_ZONES = []

        if not self.allow_alerts:
            cfg_mod.NTFY_TOPIC = ""
            cfg_mod.RECEIVER_EMAIL = ""
            cfg_mod.SMTP_USER = ""
            cfg_mod.SMTP_PASS = ""
            cfg_mod.EMAIL_SMTP_SERVER = "127.0.0.1"
            cfg_mod.EMAIL_SMTP_PORT = 0
            for attr, val in (
                ("EMAIL_FROM", ""),
                ("EMAIL_PASSWORD", ""),
                ("EMAIL_TO", []),
                ("TELEGRAM_BOT_TOKEN", ""),
                ("TELEGRAM_CHAT_IDS", []),
            ):
                if hasattr(cfg_mod, attr):
                    setattr(cfg_mod, attr, val)

        cfg_mod.PRIVACY_MODE = False
        if hasattr(cfg_mod, "set_demo_mode"):
            cfg_mod.set_demo_mode(False)
        if hasattr(cfg_mod, "apply_immobility_timeout"):
            cfg_mod.apply_immobility_timeout(10.0)

        # Guard against import-time default args (e.g. def save_user_settings(path=SETTINGS_FILE))
        # writing into d:\ASD\data\* while DATA_DIR/SETTINGS_FILE are redirected to temp_dir.
        prod_data_dir = os.path.normcase(os.path.abspath(os.path.join(ASD_ROOT, "data")))
        for fn_name in ("save_settings", "save_user_settings", "load_settings", "load_user_settings"):
            orig_fn = getattr(cfg_mod, fn_name, None)
            if callable(orig_fn):
                self._saved_config_funcs[fn_name] = orig_fn

                def _make_guarded(fn, name):
                    def _guarded(*args, **kwargs):
                        target = kwargs.get("path")
                        if target is None and len(args) >= (2 if "save" in name else 1):
                            target = args[1] if "save" in name else args[0]
                        if target is None and getattr(fn, "__defaults__", None):
                            target = fn.__defaults__[-1]
                        if target is not None:
                            norm_target = os.path.normcase(os.path.abspath(str(target)))
                            if norm_target.startswith(prod_data_dir + os.sep):
                                raise RuntimeError(
                                    f"Refusing to access {target} while IsolatedRuntime redirected SETTINGS_FILE "
                                    "(config.py bound SETTINGS_FILE at import time via default arg)"
                                )
                        return fn(*args, **kwargs)

                    return _guarded

                setattr(cfg_mod, fn_name, _make_guarded(orig_fn, fn_name))

        # Protect d:\ASD\health_guard.db if database.py does not yet read HEALTHGUARD_DB_PATH at import time
        if "database" not in sys.modules:
            prod_db = os.path.normcase(os.path.abspath(os.path.join(ASD_ROOT, "health_guard.db")))
            orig_connect = sqlite3.connect
            temp_db = self.db_path

            def _guarded_connect(database_arg, *args, **kwargs):
                try:
                    target = os.path.normcase(os.path.abspath(str(database_arg)))
                except Exception:
                    target = str(database_arg)
                if target == prod_db:
                    database_arg = temp_db
                return orig_connect(database_arg, *args, **kwargs)

            sqlite3.connect = _guarded_connect
            try:
                import database as db_mod
            finally:
                sqlite3.connect = orig_connect
            self.observed_import_db_path = getattr(db_mod, "DB_PATH", None)
        else:
            import database as db_mod
            self.observed_import_db_path = getattr(db_mod, "DB_PATH", None)

        self._database_mod = db_mod
        self._saved_db_path = getattr(db_mod, "DB_PATH", None)
        db_mod.DB_PATH = self.db_path
        db_mod.init_db()

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            if self._database_mod is not None and self._saved_db_path is not None:
                self._database_mod.DB_PATH = self._saved_db_path
            if self._config_mod is not None:
                for fn_name, orig_fn in self._saved_config_funcs.items():
                    setattr(self._config_mod, fn_name, orig_fn)
                if self._saved_config_attrs:
                    _restore_module_attrs(self._config_mod, self._saved_config_attrs)
        finally:
            os.environ.clear()
            os.environ.update(self._saved_environ)
            if self._temp_dir_obj is not None:
                gc.collect()
                try:
                    self._temp_dir_obj.cleanup()
                except OSError:
                    gc.collect()
                    shutil.rmtree(self.temp_dir, ignore_errors=True)


@contextmanager
def preserve_sys_argv():
    """Save and restore sys.argv around tests that import CLI/webview modules."""
    saved = list(sys.argv)
    try:
        yield
    finally:
        sys.argv[:] = saved
