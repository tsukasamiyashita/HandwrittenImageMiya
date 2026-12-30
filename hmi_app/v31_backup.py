"""作業中データの自動バックアップ（一時退避・起動時復元・正常終了時削除）"""

import json
import math
import os
import tempfile
import time
from hmi_app.constants import APP_NAME
from hmi_app.helpers import _write_json_atomic
from hmi_app.serializer import deserialize_workspace_tabs, serialize_workspace_tabs


def get_autosave_dir():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, APP_NAME, "autosave")


def get_autosave_path():
    return os.path.join(get_autosave_dir(), "recovery.hwi")


def has_autosave_snapshot():
    p = get_autosave_path()
    try:
        return os.path.isfile(p) and os.path.getsize(p) > 20
    except OSError:
        return False


def clear_autosave_snapshot():
    p = get_autosave_path()
    try:
        if os.path.exists(p):
            os.remove(p)
        return True
    except OSError:
        return False


def save_autosave_snapshot(tab_entries, current_tab_index=0):
    """未保存タブが存在する間だけ一時領域へ安全に退避保存する（元ファイルには一切触れない）"""
    if not tab_entries:
        clear_autosave_snapshot()
        return False
    payload = serialize_workspace_tabs(tab_entries, current_tab_index=current_tab_index, jpeg_quality=72)
    payload["autosave_timestamp"] = time.time()
    target_dir = get_autosave_dir()
    os.makedirs(target_dir, exist_ok=True)
    _write_json_atomic(get_autosave_path(), payload, indent=None)
    return True


def load_autosave_snapshot():
    """一時バックアップを読み込んで検証済みタブデータと時刻を返す"""
    p = get_autosave_path()
    if not has_autosave_snapshot():
        return None
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        restored, cur_tab = deserialize_workspace_tabs(data)
        ts = data.get("autosave_timestamp", 0.0)
        safe_ts = (
            float(ts)
            if (not isinstance(ts, bool) and isinstance(ts, (int, float)) and math.isfinite(ts) and 0.0 < float(ts) < 4102444800.0)
            else 0.0
        )
        return restored, cur_tab, safe_ts
    except Exception:
        return None
