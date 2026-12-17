"""Business logic: syncing Time Chamber snapshots, computing tiers, and enriching with local DB data."""
from __future__ import annotations

import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

from cards.models import Card
from cards.thumbs import thumb_url
from collection.models import CollectionEntry, Location, Want
from decks.models import Match
from prices.services import PRICE_RELATED, card_price

from . import client
from .models import InsightsSnapshot, InsightsSyncRun, LeaderDeckCache

logger = logging.getLogger(__name__)

LEADER_CACHE_TTL = timedelta(hours=2)
SEASON_CACHE_TTL = timedelta(hours=6)
STALE_LEADER_CACHE_AGE = timedelta(hours=24)
PRECACHE_TOP_LEADERS = 40
TIER_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4}


def _norm(num: str | None) -> str:
    return (num or "").strip().upper()


def _safe_float(val, default=None):
    if val is None:
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val, default: int = 0) -> int:
    if val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def compute_ranked_tier(win_rate: float | None, share: float | None, matches: int) -> str:
    """Assign S/A/B/C/D tier for a ranked leader based on win rate, play share, and sample size."""
    wr = win_rate or 0.0
    sh = share or 0.0
    if (wr >= 0.57 and matches >= 15) or (wr >= 0.54 and sh >= 0.05 and matches >= 25) or (wr >= 0.65 and matches >= 10):
        return "S"
    if (wr >= 0.525 and matches >= 15) or (wr >= 0.50 and sh >= 0.04 and matches >= 20) or (wr >= 0.58 and matches >= 8):
        return "A"
    if (wr >= 0.47 and matches >= 10) or (sh >= 0.025 and matches >= 15) or (wr >= 0.50 and matches >= 5):
        return "B"
    if (wr >= 0.40 and matches >= 5) or matches >= 10:
        return "C"
    return "D"


def compute_event_tier(meta_share: float | None, conversion_rate: float | None, top_count: int, win_count: int, deck_count: int) -> str:
    """Assign S/A/B/C/D tier for a tournament archetype."""
    sh = meta_share or 0.0
    conv = conversion_rate or 0.0
    if win_count >= 2 or (sh >= 0.07 and conv >= 0.25) or (top_count >= 5 and conv >= 0.30):
        return "S"
    if win_count >= 1 or top_count >= 3 or (sh >= 0.04 and conv >= 0.20):
        return "A"
    if top_count >= 1 or sh >= 0.02:
        return "B"
    if deck_count >= 3:
        return "C"
    return "D"


def compute_vs_field(
    leader_num: str,
    matchup_rows: list,
    share_by_leader: dict[str, float],
    min_matches: int = 3,
) -> tuple[float | None, float]:
    """Weighted win rate against the field and fraction of the field covered."""
    weighted_sum = 0.0
    weight_total = 0.0
    for row in matchup_rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        la, lb, matches, wins_a, losses_a, draws = row[0], row[1], _safe_int(row[2]), _safe_int(row[3]), _safe_int(row[4]), _safe_int(row[5])
        if matches < min_matches:
            continue
        la_u, lb_u = _norm(la), _norm(lb)
        if la_u == leader_num and lb_u != leader_num:
            opp = lb_u
            wr = (wins_a + 0.5 * draws) / matches
        elif lb_u == leader_num and la_u != leader_num:
            opp = la_u
            wr = (losses_a + 0.5 * draws) / matches
        else:
            continue
        opp_share = share_by_leader.get(opp, 0.0)
        if opp_share <= 0:
            continue
        weighted_sum += wr * opp_share
        weight_total += opp_share
    if weight_total <= 0:
        return None, 0.0
    return round(weighted_sum / weight_total, 4), round(min(weight_total, 1.0), 4)


def _precache_top_leaders(ranked_payload: dict, now) -> int:
    """Pre-warm LeaderDeckCache for the most played leaders so modal opens stay instant offline/blocked."""
    raw_leaders = ranked_payload.get("leaders") or []
    ordered = sorted(raw_leaders, key=lambda l: _safe_int(l.get("matches")), reverse=True)
    targets = [_norm(l.get("leader")) for l in ordered[:PRECACHE_TOP_LEADERS] if _norm(l.get("leader"))]
    if not targets:
        return 0
    fresh = set(
        LeaderDeckCache.objects.filter(
            leader_number__in=targets,
            season="",
            fetched_at__gte=now - LEADER_CACHE_TTL,
        ).values_list("leader_number", flat=True)
    )
    pending = [num for num in targets if num not in fresh]
    if not pending:
        return 0

    def _fetch_one(num: str) -> tuple[str, dict | None]:
        try:
            data = client.fetch_leader_detail(num, season="", timeout=client.INTERACTIVE_TIMEOUT)
            cards = data.get("cards") if isinstance(data.get("cards"), dict) else None
            return num, cards
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pre-cache skipped for %s: %s", num, exc)
            return num, None

    cached = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for num, cards in pool.map(_fetch_one, pending):
            if cards:
                LeaderDeckCache.objects.update_or_create(
                    leader_number=num,
                    season="",
                    defaults={"fetched_at": timezone.now(), "payload": cards},
                )
                cached += 1
    return cached


def sync_all() -> dict:
    """Fetch current Ranked Ladder & Tournament snapshots from Time Chamber and persist them."""
    run = InsightsSyncRun.objects.create(status=InsightsSyncRun.Status.RUNNING)
    errors: list[str] = []
    now = timezone.now()
    ranked_payload = None

    try:
        ranked = client.fetch_ranked_insights()
        ranked_payload = ranked
        InsightsSnapshot.objects.update_or_create(
            source=InsightsSnapshot.Source.RANKED,
            season="",
            defaults={"fetched_at": now, "payload": ranked},
        )
        current_season = str((ranked.get("dataset") or {}).get("season") or "").strip()
        if current_season:
            InsightsSnapshot.objects.update_or_create(
                source=InsightsSnapshot.Source.RANKED,
                season=current_season,
                defaults={"fetched_at": now, "payload": ranked},
            )
        run.ranked_leaders = len(ranked.get("leaders") or [])
    except client.TimeChamberError as exc:
        logger.warning("Time Chamber ranked insights unreachable: %s", exc)
        errors.append(f"ranked: {exc}")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to sync Time Chamber ranked insights")
        errors.append(f"ranked: {exc}")

    try:
        events = client.fetch_event_insights()
        try:
            events["eventSeasons"] = client.fetch_event_seasons()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not fetch Time Chamber event seasons: %s", exc)
            events.setdefault("eventSeasons", [])
        InsightsSnapshot.objects.update_or_create(
            source=InsightsSnapshot.Source.EVENTS,
            season="",
            defaults={"fetched_at": now, "payload": events},
        )
        run.event_archetypes = len(events.get("archetypes") or [])
    except client.TimeChamberError as exc:
        logger.warning("Time Chamber event insights unreachable: %s", exc)
        errors.append(f"events: {exc}")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to sync Time Chamber event insights")
        errors.append(f"events: {exc}")

    # Only pre-warm and prune leader caches when Time Chamber was actually reachable.
    if ranked_payload is not None:
        _precache_top_leaders(ranked_payload, now)
        LeaderDeckCache.objects.filter(fetched_at__lt=now - STALE_LEADER_CACHE_AGE).delete()

    if not errors:
        run.status = InsightsSyncRun.Status.SUCCESS
    elif run.ranked_leaders or run.event_archetypes:
        run.status = InsightsSyncRun.Status.PARTIAL
    else:
        run.status = InsightsSyncRun.Status.FAILED
    run.error = "; ".join(errors)[:2000]
    run.finished_at = timezone.now()
    run.save()

    return {
        "run": run.pk,
        "status": run.status,
        "ranked_leaders": run.ranked_leaders,
        "event_archetypes": run.event_archetypes,
        "error": run.error,
    }


def get_or_fetch_snapshot(source: str, season: str = "") -> InsightsSnapshot | None:
    """Return cached snapshot for (source, season); fetch on demand for non-default seasons if missing/stale."""
    season = (season or "").strip()
    snap = InsightsSnapshot.objects.filter(source=source, season=season).first()
    if snap is not None:
        if not season or timezone.now() - snap.fetched_at < SEASON_CACHE_TTL:
            return snap
    if not season:
        return snap
    # Historical / specific season requested: fetch on demand and cache it.
    try:
        if source == InsightsSnapshot.Source.RANKED:
            payload = client.fetch_ranked_insights(season=season, timeout=client.INTERACTIVE_TIMEOUT)
        else:
            payload = client.fetch_event_insights(season=season, timeout=client.INTERACTIVE_TIMEOUT)
            try:
                payload["eventSeasons"] = client.fetch_event_seasons()
            except Exception:  # noqa: BLE001
                payload.setdefault("eventSeasons", [])
        snap, _ = InsightsSnapshot.objects.update_or_create(
            source=source,
            season=season,
            defaults={"fetched_at": timezone.now(), "payload": payload},
        )
        return snap
    except client.TimeChamberError as exc:
        logger.warning("On-demand fetch unreachable for %s season=%s: %s", source, season, exc)
        return snap
    except Exception:  # noqa: BLE001
        logger.exception("On-demand fetch failed for %s season=%s", source, season)
        return snap


def get_or_fetch_leader_cards(leader_number: str, season: str = "") -> dict:
    """Return cached {main, z, sidedIn, sidedOut} for a leader, fetching from Time Chamber if missing/stale."""
    leader_u = _norm(leader_number)
    season = (season or "").strip()
    # Normalize current season to "" so pre-cached rows match both default and explicit current-season queries.
    if season:
        latest = InsightsSnapshot.objects.filter(source=InsightsSnapshot.Source.RANKED, season="").first()
        current = str(((latest.payload if latest else None) or {}).get("dataset", {}).get("season") or "").strip()
        if season == current:
            season = ""
    cached = LeaderDeckCache.objects.filter(leader_number=leader_u, season=season).first()
    if cached and timezone.now() - cached.fetched_at < LEADER_CACHE_TTL:
        return cached.payload or {}
    try:
        data = client.fetch_leader_detail(leader_u, season=season, timeout=client.INTERACTIVE_TIMEOUT)
        cards = data.get("cards") if isinstance(data.get("cards"), dict) else {}
        LeaderDeckCache.objects.update_or_create(
            leader_number=leader_u,
            season=season,
            defaults={"fetched_at": timezone.now(), "payload": cards},
        )
        return cards
    except client.TimeChamberError as exc:
        logger.warning("Leader detail unreachable for %s: %s", leader_u, exc)
        return cached.payload if cached else {}
    except Exception:  # noqa: BLE001
        logger.exception("Failed to fetch leader detail for %s", leader_u)
        return cached.payload if cached else {}


# --- Local DB enrichment helpers -------------------------------------------------------------------------------

def _load_local_context(card_numbers: set[str]) -> tuple[dict[str, Card], dict[str, int], dict[int, int], dict[str, dict], list[dict]]:
    """Batch-load Cards, owned copies, wants, and active user decks by leader card number."""
    nums = {_norm(n) for n in card_numbers if n}
    card_map: dict[str, Card] = {}
    if nums:
        # Order by id so we consistently pick the base print first.
        qs = Card.objects.filter(card_number__in=nums).select_related(*PRICE_RELATED).order_by("id")
        for c in qs:
            key = _norm(c.card_number)
            if key not in card_map:
                card_map[key] = c

    owned_map: dict[str, int] = {}
    if nums:
        rows = (
            CollectionEntry.objects.filter(card__card_number__in=nums, fake=False)
            .values("card__card_number")
            .annotate(total=Sum("quantity"))
        )
        for r in rows:
            owned_map[_norm(r["card__card_number"])] = int(r["total"] or 0)

    card_ids = [c.id for c in card_map.values()]
    want_map: dict[int, int] = {}
    if card_ids:
        want_map = dict(Want.objects.filter(card_id__in=card_ids).values_list("card_id", "quantity"))

    # Active decks + their leader + personal match stats.
    my_decks_by_leader: dict[str, dict] = {}
    my_decks_list: list[dict] = []
    active_decks = list(Location.objects.filter(kind=Location.Kind.DECK, status=Location.Status.ACTIVE).order_by("position", "name"))
    if active_decks:
        deck_ids = [d.id for d in active_decks]
        leader_entries = (
            CollectionEntry.objects.filter(location_id__in=deck_ids, card__card_type="LEADER")
            .select_related("card")
            .order_by("fake", "id")
        )
        deck_leader: dict[int, Card] = {}
        for entry in leader_entries:
            if entry.location_id not in deck_leader:
                deck_leader[entry.location_id] = entry.card

        match_stats: dict[int, dict[str, int]] = defaultdict(lambda: {"wins": 0, "losses": 0, "draws": 0})
        for deck_id, result in Match.objects.filter(version__deck_id__in=deck_ids).values_list("version__deck_id", "result"):
            if result == Match.Result.WIN:
                match_stats[deck_id]["wins"] += 1
            elif result == Match.Result.LOSS:
                match_stats[deck_id]["losses"] += 1
            elif result == Match.Result.DRAW:
                match_stats[deck_id]["draws"] += 1

        for d in active_decks:
            leader = deck_leader.get(d.id)
            if not leader:
                continue
            st = match_stats[d.id]
            total = st["wins"] + st["losses"] + st["draws"]
            info = {
                "id": d.id,
                "uid": str(d.uid),
                "name": d.name,
                "leader_number": _norm(leader.card_number),
                "leader_name": leader.name,
                "leader_thumb": thumb_url(leader.id, leader.image_url) if leader.image_url else "",
                "wins": st["wins"],
                "losses": st["losses"],
                "draws": st["draws"],
                "matches": total,
                "win_rate": round((st["wins"] + 0.5 * st["draws"]) / total, 4) if total else None,
            }
            my_decks_list.append(info)
            key = _norm(leader.card_number)
            if key not in my_decks_by_leader:
                my_decks_by_leader[key] = info

    return card_map, owned_map, want_map, my_decks_by_leader, my_decks_list


def _card_meta(card_num: str, card_map: dict[str, Card], owned_map: dict[str, int], want_map: dict[int, int], include_price: bool = False) -> dict:
    key = _norm(card_num)
    card = card_map.get(key)
    if card:
        meta = {
            "card_number": card.card_number,
            "bandai_id": card.id,
            "name": card.name,
            "back_name": card.back_name or "",
            "card_type": card.card_type,
            "colors": card.colors or [],
            "rarity_code": card.rarity_code or "",
            "thumb_url": thumb_url(card.id, card.image_url) if card.image_url else "",
            "image_url": card.image_url or "",
            "owned": owned_map.get(key, 0),
            "want_qty": want_map.get(card.id, 0),
        }
        if include_price:
            meta["price"] = card_price(card)
        return meta
    meta = {
        "card_number": key,
        "bandai_id": None,
        "name": key,
        "back_name": "",
        "card_type": "",
        "colors": [],
        "rarity_code": "",
        "thumb_url": "",
        "image_url": "",
        "owned": owned_map.get(key, 0),
        "want_qty": 0,
    }
    if include_price:
        meta["price"] = None
    return meta


def _is_syncing() -> bool:
    from .tasks import LOCK_KEY

    return bool(cache.get(LOCK_KEY))


def build_insights_response(source: str = "ranked", season: str = "") -> dict:
    """Build the full enriched payload for GET /api/insights/."""
    source = source if source in (InsightsSnapshot.Source.RANKED, InsightsSnapshot.Source.EVENTS) else InsightsSnapshot.Source.RANKED
    snap = get_or_fetch_snapshot(source, season)
    if snap is None or not snap.payload:
        return {
            "empty": True,
            "source": source,
            "season": season,
            "current_season": "",
            "seasons": [],
            "fetched_at": None,
            "syncing": _is_syncing(),
            "dataset": None,
            "leaders": [],
            "matchups": [],
            "cards": [],
            "my_decks": [],
        }

    if source == InsightsSnapshot.Source.EVENTS:
        return _build_events_response(snap, season)
    return _build_ranked_response(snap, season)


def _build_ranked_response(snap: InsightsSnapshot, requested_season: str) -> dict:
    payload = snap.payload
    dataset = payload.get("dataset") or {}
    raw_leaders = payload.get("leaders") or []
    matchup_rows = payload.get("matchupRows") or []
    raw_cards = (payload.get("cards") or [])[:250]

    all_numbers: set[str] = set()
    share_by_leader: dict[str, float] = {}
    for l in raw_leaders:
        num = _norm(l.get("leader"))
        if num:
            all_numbers.add(num)
            share_by_leader[num] = _safe_float(l.get("share"), 0.0) or 0.0
    for c in raw_cards:
        num = _norm(c.get("cardNumber"))
        if num:
            all_numbers.add(num)

    card_map, owned_map, want_map, my_decks_by_leader, my_decks_list = _load_local_context(all_numbers)

    leaders = []
    for l in raw_leaders:
        num = _norm(l.get("leader"))
        if not num:
            continue
        meta = _card_meta(num, card_map, owned_map, want_map, include_price=False)
        matches = _safe_int(l.get("matches"))
        win_rate = _safe_float(l.get("winRate"))
        share = _safe_float(l.get("share"), 0.0)
        vs_field, field_covered = compute_vs_field(num, matchup_rows, share_by_leader)
        tier = compute_ranked_tier(win_rate, share, matches)
        leaders.append({
            **meta,
            "tier": tier,
            "matches": matches,
            "players": _safe_int(l.get("players")),
            "wins": _safe_int(l.get("wins")),
            "losses": _safe_int(l.get("losses")),
            "draws": _safe_int(l.get("draws")),
            "win_rate": win_rate,
            "share": share,
            "vs_field": vs_field,
            "field_covered": field_covered,
            "avg_rating": _safe_float(l.get("avgRating")),
            "first_games": _safe_int(l.get("firstGames")),
            "first_win_rate": _safe_float(l.get("firstWinRate")),
            "second_win_rate": _safe_float(l.get("secondWinRate")),
            "avg_turns": _safe_float(l.get("avgTurns")),
            "avg_minutes": _safe_float(l.get("avgMinutes")),
            "sample_level": l.get("sampleLevel") or "",
            "by_band": l.get("byBand") or [],
            "by_length": l.get("byLength") or [],
            "my_deck": my_decks_by_leader.get(num),
        })

    leaders.sort(key=lambda x: (TIER_ORDER.get(x["tier"], 9), -(x["win_rate"] or 0.0), -(x["share"] or 0.0)))

    cards = []
    for c in raw_cards:
        num = _norm(c.get("cardNumber"))
        if not num:
            continue
        meta = _card_meta(num, card_map, owned_map, want_map, include_price=True)
        top_leader_num = _norm(c.get("topLeader"))
        top_leader_card = card_map.get(top_leader_num)
        cards.append({
            **meta,
            "decks": _safe_int(c.get("decks")),
            "usage": _safe_float(c.get("usage"), 0.0),
            "avg_copies": _safe_float(c.get("avgCopies"), 0.0),
            "leaders_count": _safe_int(c.get("leaders")),
            "top_leader": top_leader_num,
            "top_leader_name": top_leader_card.name if top_leader_card else top_leader_num,
            "win_rate": _safe_float(c.get("winRate")),
            "impact": _safe_float(c.get("impact")),
        })

    raw_seasons = dataset.get("seasons") or dataset.get("allSeasons") or []
    seasons = []
    for s in raw_seasons:
        if isinstance(s, dict):
            val = str(s.get("id") or s.get("season") or s.get("value") or "")
            label = str(s.get("label") or s.get("name") or val)
            if val:
                seasons.append({"value": val, "label": label})
        elif isinstance(s, str) and s:
            seasons.append({"value": s, "label": s})

    return {
        "empty": False,
        "source": InsightsSnapshot.Source.RANKED,
        "season": requested_season or str(dataset.get("season") or ""),
        "current_season": str(dataset.get("season") or ""),
        "seasons": seasons,
        "fetched_at": snap.fetched_at.isoformat(),
        "syncing": _is_syncing(),
        "dataset": {
            "match_count": _safe_int(dataset.get("matchCount")),
            "game_count": _safe_int(dataset.get("gameCount")),
            "player_count": _safe_int(dataset.get("playerCount")),
            "date_from": dataset.get("dateFrom"),
            "date_to": dataset.get("dateTo"),
            "avg_turns": _safe_float(dataset.get("avgTurns")),
            "avg_minutes": _safe_float(dataset.get("avgMinutes")),
            "leader_count": len(leaders),
        },
        "leaders": leaders,
        "matchups": matchup_rows,
        "cards": cards,
        "my_decks": my_decks_list,
    }


def _build_events_response(snap: InsightsSnapshot, requested_season: str) -> dict:
    payload = snap.payload
    dataset = payload.get("dataset") or {}
    archetypes = payload.get("archetypes") or []

    all_numbers: set[str] = set()
    for a in archetypes:
        num = _norm(a.get("leaderCardNumber"))
        if num:
            all_numbers.add(num)

    card_map, owned_map, want_map, my_decks_by_leader, my_decks_list = _load_local_context(all_numbers)

    leaders = []
    for a in archetypes:
        num = _norm(a.get("leaderCardNumber"))
        if not num:
            continue
        meta = _card_meta(num, card_map, owned_map, want_map, include_price=False)
        if not meta["thumb_url"] and a.get("leaderImageUrl"):
            meta["thumb_url"] = a["leaderImageUrl"]
            meta["image_url"] = a["leaderImageUrl"]
        if meta["name"] == num and a.get("leaderName"):
            meta["name"] = a["leaderName"]

        deck_count = _safe_int(a.get("deckCount"))
        meta_share = _safe_float(a.get("metaShare"), 0.0)
        top_count = _safe_int(a.get("topCount"))
        win_count = _safe_int(a.get("winCount"))
        conversion_rate = _safe_float(a.get("conversionRate"))
        tier = compute_event_tier(meta_share, conversion_rate, top_count, win_count, deck_count)

        leaders.append({
            **meta,
            "tier": tier,
            "matches": deck_count,
            "players": _safe_int(a.get("eventCount")),
            "wins": win_count,
            "losses": 0,
            "draws": 0,
            # For tournaments, conversion_rate acts as the headline performance metric.
            "win_rate": conversion_rate,
            "share": meta_share,
            "vs_field": _safe_float(a.get("topShare")),
            "field_covered": _safe_float(a.get("eventPenetration"), 0.0),
            "avg_rating": None,
            "first_games": 0,
            "first_win_rate": None,
            "second_win_rate": None,
            "avg_turns": None,
            "avg_minutes": None,
            "sample_level": a.get("sampleLevel") or "",
            "by_band": [],
            "by_length": [],
            "my_deck": my_decks_by_leader.get(num),
            # Tournament-specific fields:
            "deck_count": deck_count,
            "top_count": top_count,
            "top4_count": _safe_int(a.get("top4Count")),
            "top8_count": _safe_int(a.get("top8Count")),
            "top16_count": _safe_int(a.get("top16Count")),
            "win_count": win_count,
            "top_share": _safe_float(a.get("topShare")),
            "conversion_rate": conversion_rate,
            "event_count": _safe_int(a.get("eventCount")),
            "rank": _safe_int(a.get("rank")),
        })

    leaders.sort(key=lambda x: (TIER_ORDER.get(x["tier"], 9), -(x["share"] or 0.0), -(x["top_count"] or 0)))

    seasons = []
    for s in payload.get("eventSeasons") or []:
        if isinstance(s, dict):
            val = str(s.get("slug") or s.get("id") or s.get("season") or s.get("value") or "")
            label = str(s.get("name") or s.get("label") or val)
            if val:
                seasons.append({"value": val, "label": label})
        elif isinstance(s, str) and s:
            seasons.append({"value": s, "label": s})

    return {
        "empty": False,
        "source": InsightsSnapshot.Source.EVENTS,
        "season": requested_season,
        "current_season": "",
        "seasons": seasons,
        "fetched_at": snap.fetched_at.isoformat(),
        "syncing": _is_syncing(),
        "dataset": {
            "event_count": _safe_int(dataset.get("eventCount")),
            "player_count": _safe_int(dataset.get("playerCount")),
            "linked_deck_count": _safe_int(dataset.get("linkedDeckCount")),
            "date_from": dataset.get("dateFrom"),
            "date_to": dataset.get("dateTo"),
            "leader_count": len(leaders),
        },
        "leaders": leaders,
        "matchups": [],
        "cards": [],
        "my_decks": my_decks_list,
    }


def build_leader_detail_response(leader_number: str, source: str = "ranked", season: str = "") -> dict:
    """Build detailed breakdown for a single leader, including enriched deck cards (main/z/sidedIn/sidedOut)."""
    leader_u = _norm(leader_number)
    overview = build_insights_response(source=source, season=season)
    leader_info = next((l for l in overview["leaders"] if _norm(l["card_number"]) == leader_u), None)

    # Fetch deck cards from Time Chamber (cached 2 h).
    raw_cards = get_or_fetch_leader_cards(leader_u, season=season if source == InsightsSnapshot.Source.RANKED else "")

    # Gather all card numbers from deck sections + matchup opponents.
    all_nums: set[str] = {leader_u}
    for sec in ("main", "z", "sidedIn", "sidedOut"):
        for item in raw_cards.get(sec) or []:
            num = _norm(item.get("cardNumber"))
            if num:
                all_nums.add(num)

    # Extract this leader's matchups from the ranked snapshot.
    leader_matchups = []
    for row in overview.get("matchups") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        la, lb = _norm(row[0]), _norm(row[1])
        matches = _safe_int(row[2])
        wins_a, losses_a, draws = _safe_int(row[3]), _safe_int(row[4]), _safe_int(row[5])
        if la == leader_u and lb != leader_u:
            opp, wins, losses = lb, wins_a, losses_a
        elif lb == leader_u and la != leader_u:
            opp, wins, losses = la, losses_a, wins_a
        else:
            continue
        all_nums.add(opp)
        wr = round((wins + 0.5 * draws) / matches, 4) if matches else None
        leader_matchups.append({
            "opponent": opp,
            "matches": matches,
            "wins": wins,
            "losses": losses,
            "draws": draws,
            "win_rate": wr,
        })

    card_map, owned_map, want_map, my_decks_by_leader, _ = _load_local_context(all_nums)

    if leader_info is None:
        leader_info = {
            **_card_meta(leader_u, card_map, owned_map, want_map, include_price=False),
            "tier": "D",
            "matches": 0,
            "players": 0,
            "wins": 0,
            "losses": 0,
            "draws": 0,
            "win_rate": None,
            "share": 0.0,
            "vs_field": None,
            "field_covered": 0.0,
            "avg_rating": None,
            "first_games": 0,
            "first_win_rate": None,
            "second_win_rate": None,
            "avg_turns": None,
            "avg_minutes": None,
            "sample_level": "",
            "by_band": [],
            "by_length": [],
            "my_deck": my_decks_by_leader.get(leader_u),
        }

    leader_wr = leader_info.get("win_rate")

    # Enrich matchup opponents with name, colors, thumb_url.
    enriched_matchups = []
    for m in leader_matchups:
        opp_meta = _card_meta(m["opponent"], card_map, owned_map, want_map, include_price=False)
        enriched_matchups.append({
            **m,
            "opponent_name": opp_meta["name"],
            "opponent_colors": opp_meta["colors"],
            "opponent_thumb": opp_meta["thumb_url"],
        })
    enriched_matchups.sort(key=lambda x: (-(x["matches"]), -(x["win_rate"] or 0.0)))

    def _enrich_section(items: list) -> list[dict]:
        out = []
        for item in items or []:
            num = _norm(item.get("cardNumber"))
            if not num:
                continue
            meta = _card_meta(num, card_map, owned_map, want_map, include_price=True)
            c_wr = _safe_float(item.get("winRate"))
            wr_delta = round(c_wr - leader_wr, 4) if (c_wr is not None and leader_wr is not None) else None
            out.append({
                **meta,
                "decks": _safe_int(item.get("decks")),
                "usage": _safe_float(item.get("usage"), 0.0),
                "avg_copies": _safe_float(item.get("avgCopies"), 0.0),
                "win_rate": c_wr,
                "wr_delta": wr_delta,
            })
        out.sort(key=lambda x: (-(x["usage"] or 0.0), -(x["avg_copies"] or 0.0)))
        return out

    return {
        "leader": leader_info,
        "matchups": enriched_matchups,
        "deck_cards": {
            "main": _enrich_section(raw_cards.get("main") or []),
            "z": _enrich_section(raw_cards.get("z") or []),
            "sided_in": _enrich_section(raw_cards.get("sidedIn") or []),
            "sided_out": _enrich_section(raw_cards.get("sidedOut") or []),
        },
        "source": source,
        "season": overview["season"],
        "fetched_at": overview["fetched_at"],
    }
