# -*- coding: utf-8 -*-
"""自选与预警的本地持久化（JSON 文件，位于项目 data/ 目录）"""
import json
import os
import threading
import time
import uuid

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_lock = threading.RLock()

DEFAULT_WATCHLIST = [
    "sh603357", "sz300750", "sz300308", "sz002594", "sh601899",
    "sh600036", "sh601318", "sz000858", "sz002475", "sz300059",
    "sh600900", "sh601127",
]


def _path(name):
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, name)


def _read(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, obj):
    tmp = _path(name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(name))


#  自选

def get_watchlist():
    with _lock:
        return _read("watchlist.json", DEFAULT_WATCHLIST)


def add_watch(symbol):
    with _lock:
        wl = get_watchlist()
        if symbol not in wl:
            wl.append(symbol)
            _write("watchlist.json", wl)
        return wl


def remove_watch(symbol):
    with _lock:
        wl = [s for s in get_watchlist() if s != symbol]
        _write("watchlist.json", wl)
        return wl


#  预警

def get_alerts():
    with _lock:
        return _read("alerts.json", [])


def add_alert(rule):
    with _lock:
        alerts = get_alerts()
        rule = dict(rule)
        rule["id"] = uuid.uuid4().hex[:10]
        rule["created"] = time.strftime("%H:%M:%S")
        rule["last_triggered"] = None
        rule["count"] = 0
        alerts.append(rule)
        _write("alerts.json", alerts)
        return rule


def remove_alert(rule_id):
    with _lock:
        alerts = [a for a in get_alerts() if a.get("id") != rule_id]
        _write("alerts.json", alerts)
        return alerts


def mark_triggered(rule_id, ts):
    with _lock:
        alerts = get_alerts()
        for a in alerts:
            if a.get("id") == rule_id:
                a["last_triggered"] = ts
                a["count"] = int(a.get("count") or 0) + 1
        _write("alerts.json", alerts)


def get_triggered():
    with _lock:
        return _read("triggered.json", [])


def push_triggered(event):
    with _lock:
        log = get_triggered()
        log.insert(0, event)
        _write("triggered.json", log[:100])
