"""多重起動制御と外部起動ファイル受け渡し機構"""

import contextlib
import ctypes
import json
import math
import os
import time
import uuid
from PyQt6.QtCore import QLockFile, QTimer
from hmi_app.constants import SINGLE_INSTANCE_LOCK_PATH, SINGLE_INSTANCE_MUTEX_NAME
from hmi_app.helpers import _is_qt_alive, _natural_sort_key


def _collect_startup_files(raw_args):
    """コマンドライン引数から開くべきファイルパス一覧（絶対パス）を昇順で抽出する"""
    files = []
    seen = set()
    for raw_arg in raw_args:
        candidate = raw_arg.strip().strip('"')
        if not candidate:
            continue
        if candidate.startswith("-") and not os.path.exists(candidate):
            continue
        abs_path = os.path.abspath(candidate)
        norm = os.path.normcase(abs_path)
        if norm not in seen:
            seen.add(norm)
            files.append(abs_path)
    files.sort(key=_natural_sort_key)
    return files

class _SingleInstanceGuard:
    """OSレベルの排他ロック（WindowsはカーネルNamed Mutex、他OSはQLockFile）を保持する"""
    _WAIT_OBJECT_0 = 0x00000000
    _WAIT_ABANDONED = 0x00000080

    def __init__(self, mutex_name=SINGLE_INSTANCE_MUTEX_NAME, lock_path=SINGLE_INSTANCE_LOCK_PATH):
        self._mutex_name = mutex_name
        self._lock_path = lock_path
        self._win_handle = None
        self._qlock = None
        self._acquired = False

    def _try_acquire_windows(self):
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel32.ReleaseMutex.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.CreateMutexW(None, False, self._mutex_name)
        if not handle:
            return False
        res = kernel32.WaitForSingleObject(handle, 0)
        if res in (self._WAIT_OBJECT_0, self._WAIT_ABANDONED):
            self._win_handle = handle
            self._acquired = True
            return True
        kernel32.CloseHandle(handle)
        return False

    def _try_acquire_posix(self):
        lock = QLockFile(self._lock_path)
        lock.setStaleLockTime(30000)
        if lock.tryLock(0):
            self._qlock = lock
            self._acquired = True
            return True
        return False

    def try_acquire(self):
        if self._acquired:
            return True
        if os.name == "nt":
            try:
                return self._try_acquire_windows()
            except Exception:
                return self._try_acquire_posix()
        return self._try_acquire_posix()

    def release(self):
        if not self._acquired:
            return
        self._acquired = False
        if self._win_handle is not None:
            try:
                from ctypes import wintypes
                kernel32 = ctypes.windll.kernel32
                kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
                kernel32.ReleaseMutex.restype = wintypes.BOOL
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
                kernel32.ReleaseMutex(self._win_handle)
                kernel32.CloseHandle(self._win_handle)
            except Exception:
                pass
            self._win_handle = None
        if self._qlock is not None:
            try:
                if self._qlock.isLocked():
                    self._qlock.unlock()
            except Exception:
                pass
            self._qlock = None

def _write_inbox_ticket(inbox_dir, file_paths, activate=True):
    """ファイルパス一覧をアトミックなJSONチケットとしてinboxディレクトリへ書き出す"""
    os.makedirs(inbox_dir, exist_ok=True)
    stem = f"{int(time.time() * 1000)}_{os.getpid()}_{uuid.uuid4().hex}"
    tmp_path = os.path.join(inbox_dir, f"{stem}.tmp")
    final_path = os.path.join(inbox_dir, f"{stem}.json")
    payload = {
        "files": list(file_paths),
        "activate": bool(activate),
        "created_at": time.time(),
    }
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, final_path)
    except Exception:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        raise
    return final_path

def _drain_inbox_tickets(inbox_dir, seen_tickets=None, max_age_seconds=60.0):
    """inboxディレクトリ内の全チケットを回収・削除し、(file_paths, activate) を返す"""
    if not os.path.isdir(inbox_dir):
        return [], False
    now = time.time()
    collected_files = []
    should_activate = False
    try:
        with os.scandir(inbox_dir) as it:
            entries = list(it)
    except OSError:
        return [], False

    entries.sort(key=lambda e: e.name)
    for entry in entries:
        name = entry.name
        full_path = entry.path
        if name.endswith(".tmp"):
            try:
                if now - entry.stat().st_mtime > max_age_seconds:
                    os.remove(full_path)
            except OSError:
                pass
            continue
        if not name.endswith(".json"):
            continue
        if seen_tickets is not None and name in seen_tickets:
            try:
                os.remove(full_path)
                seen_tickets.discard(name)
            except OSError:
                pass
            continue
        try:
            with open(full_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            # 読み取りに失敗した破損チケットのみ削除（古ければ破棄）
            try:
                if now - entry.stat().st_mtime > 5.0:
                    os.remove(full_path)
            except OSError:
                pass
            continue

        if seen_tickets is not None:
            seen_tickets.add(name)
        try:
            os.remove(full_path)
            if seen_tickets is not None:
                seen_tickets.discard(name)
        except OSError:
            pass

        if not isinstance(data, dict):
            continue
        try:
            raw_created = data.get("created_at", now)
            if isinstance(raw_created, bool):
                continue
            created_at = float(raw_created)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(created_at) or now - created_at > max_age_seconds:
            continue
        if data.get("activate", True):
            should_activate = True
        files = data.get("files", [])
        if isinstance(files, list):
            collected_files.extend(p for p in files if isinstance(p, str) and p)
    return collected_files, should_activate

def _forward_to_primary_or_acquire(guard, inbox_dir, file_paths, wait_seconds=2.5):
    """セカンダリ時はチケットをinboxへアトミック配置し、プライマリ生存中は回収確認後に終了する。
    プライマリがちょうど終了した直後などで未回収のままロック取得できた場合は True（プライマリ昇格）を返す。"""
    ticket_path = _write_inbox_ticket(inbox_dir, file_paths, activate=True)
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if not os.path.exists(ticket_path):
            # プライマリが確実にチケットを回収した
            return False
        if guard.try_acquire():
            # プライマリ終了直後と競合した場合は自分がプライマリへ昇格し、自分のチケットも含めて開く
            return True
        time.sleep(0.05)
    # 2.5秒以上経ってもプライマリが起動中（重い初期化中等）ならチケットを残したまま安全に終了
    return bool(guard.try_acquire())

def _setup_inbox_watcher(inbox_dir, window, seen_tickets=None, interval_ms=100):
    """inboxディレクトリを軽量ポーリングし、別プロセスから届いたファイルを確実に取り込む"""
    os.makedirs(inbox_dir, exist_ok=True)
    if seen_tickets is None:
        seen_tickets = set()
    timer = QTimer(window)
    timer.setInterval(interval_ms)

    def _poll():
        if not _is_qt_alive(window) or window._is_closing:
            return
        files, activate = _drain_inbox_tickets(inbox_dir, seen_tickets=seen_tickets)
        if files or activate:
            window.queue_external_files(files, activate=activate)

    timer.timeout.connect(_poll)
    timer.start()
    return timer
