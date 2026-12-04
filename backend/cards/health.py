"""Estado del sistema (/api/health/): cada pieza, si funciona y por qué no.

- Críticas (si falla alguna, el estado es "down" y la respuesta 503): base de datos, Redis,
  el worker de Celery y el del escáner.
- Avisos (estado "degraded", respuesta 200): syncs con Bandai, las listas oficiales y los
  precios de Cardmarket que llevan demasiado sin actualizarse, y la copia de seguridad diaria (fallida, antigua o
  sin réplica a la Raspberry).
- Opcional (se informa pero no cuenta): la cámara de la estación fija.
"""
from __future__ import annotations

from datetime import timedelta

import json
from datetime import datetime

import requests
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.models import Max
from django.utils import timezone

from .models import BanListEntry, CardErrata, CardRuling, SyncRun

SYNC_MAX_AGE = timedelta(days=2)  # cartas nuevas y banlist: a diario
BACKUP_MAX_AGE = timedelta(hours=30)  # la copia es diaria (03:30)
WEEKLY_MAX_AGE = timedelta(days=8)  # erratas y Q&A: los lunes
PING_TIMEOUT = 1.5


def _ago(when) -> str:
    if when is None:
        return "never"
    hours = (timezone.now() - when).total_seconds() / 3600
    return f"{hours:.0f} h ago" if hours < 48 else f"{hours / 24:.0f} days ago"


def _database():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return True, "responding"


def _redis():
    value = timezone.now().isoformat()
    cache.set("health-probe", value, 30)
    ok = cache.get("health-probe") == value
    return ok, "responding" if ok else "does not store or return data"


def _workers() -> dict[str, bool]:
    from config.celery import app

    names = [name for reply in (app.control.ping(timeout=PING_TIMEOUT) or []) for name in reply]
    return {
        "worker": any(n.startswith("celery@") for n in names),
        "scanner_worker": any(n.startswith("scanner@") for n in names),
    }


def _cards_sync():
    last_ok = SyncRun.objects.filter(status__in=[SyncRun.Status.SUCCESS, SyncRun.Status.PARTIAL]) \
        .order_by("-started_at").values_list("finished_at", flat=True).first()
    latest = SyncRun.objects.order_by("-started_at").first()
    ok = last_ok is not None and timezone.now() - last_ok <= SYNC_MAX_AGE
    detail = f"last success {_ago(last_ok)}"
    if latest is not None and latest.status == SyncRun.Status.FAILED:
        ok = False
        detail += f"; the last one failed: {latest.error[:120]}"
    return ok, detail


def _prices_model():
    from prices.models import CardmarketProduct

    return CardmarketProduct


def _official(model, max_age):
    fetched = model.objects.aggregate(last=Max("fetched_at"))["last"]
    ok = fetched is not None and timezone.now() - fetched <= max_age
    return ok, f"updated {_ago(fetched)}"


def _backup():
    """Última copia de seguridad, según el estado que deja scripts/backup.sh (fuera de Docker)."""
    path = settings.BACKUP_STATUS_FILE
    if not path:
        return None, "not configured on this machine"
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            status = json.load(fh)
    except FileNotFoundError:
        return False, "no backup on record"
    finished = datetime.fromisoformat(status["finished_at"])
    size = (status.get("size") or "").strip()
    if status.get("status") != "ok":
        return False, f"the last backup failed ({_ago(finished)}): {status.get('message', '')}"
    if timezone.now() - finished > BACKUP_MAX_AGE:
        return False, f"the last backup is from {_ago(finished)}"
    detail = f"last backup {_ago(finished)}" + (f", {size}" if size else "")
    if status.get("remote") == "error":
        return False, detail + "; the off-server copy failed"
    if status.get("remote") == "ok":
        detail += "; copied off the server"
    return True, detail


def _insights():
    from insights.models import InsightsSnapshot

    latest = InsightsSnapshot.objects.order_by("-fetched_at").first()
    if latest is None:
        return None, "not synced yet"
    age = timezone.now() - latest.fetched_at
    mins = int(age.total_seconds() // 60)
    label = f"{mins}m ago" if mins < 120 else f"{mins // 60}h ago"
    if age > SYNC_MAX_AGE:
        return False, f"stale (last updated {label})"
    return True, f"updated {label}"


def _camera():
    if not settings.CAMERA_URL:
        return None, "not configured"
    try:
        response = requests.get(f"{settings.CAMERA_URL}/health", timeout=2)
    except requests.RequestException:
        return False, "the camera service is not responding"
    if response.ok:
        return True, "webcam connected"
    return False, "no webcam connected (the fixed station is optional)"


CHECKS = [
    # clave, nombre, tipo, función
    ("database", "Database", "critical", _database),
    ("redis", "Redis (cache and queues)", "critical", _redis),
    ("worker", "Celery worker", "critical", None),
    ("scanner_worker", "Scanner worker", "critical", None),
    ("cards_sync", "Bandai card sync", "warning", _cards_sync),
    ("banlist", "Official banlist", "warning", lambda: _official(BanListEntry, SYNC_MAX_AGE)),
    ("errata", "Official errata", "warning", lambda: _official(CardErrata, WEEKLY_MAX_AGE)),
    ("rulings", "Official Card Q&A", "warning", lambda: _official(CardRuling, WEEKLY_MAX_AGE)),
    ("prices", "Cardmarket prices", "warning", lambda: _official(_prices_model(), SYNC_MAX_AGE)),
    ("insights", "Time Chamber insights", "warning", _insights),
    ("backup", "Backup", "warning", _backup),
    ("camera", "Fixed station camera", "optional", _camera),
]


def system_health() -> dict:
    try:
        workers = _workers()
        workers_error = None
    except Exception as exc:  # noqa: BLE001 - sin broker no hay forma de preguntar a los workers
        workers, workers_error = {}, f"could not ask: {exc}"

    checks = []
    for key, label, kind, func in CHECKS:
        if func is None:  # workers: ya preguntados de una vez
            ok = workers.get(key, False)
            detail = workers_error or ("responding" if ok else "not responding")
        else:
            try:
                ok, detail = func()
            except Exception as exc:  # noqa: BLE001 - una comprobación rota cuenta como fallo
                ok, detail = False, f"error: {exc}"[:200]
        checks.append({"key": key, "label": label, "kind": kind, "ok": ok, "detail": detail})

    if any(c["kind"] == "critical" and not c["ok"] for c in checks):
        status = "down"
    elif any(c["kind"] == "warning" and c["ok"] is False for c in checks):  # None: no aplica aquí
        status = "degraded"
    else:
        status = "ok"
    return {"status": status, "checked_at": timezone.now(), "checks": checks}
