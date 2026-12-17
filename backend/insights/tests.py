"""Tests for the Time Chamber Insights app."""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from cards.models import Card
from collection.models import CollectionEntry, Location, Want
from decks.models import DeckVersion, Match

from .models import InsightsSnapshot, InsightsSyncRun, LeaderDeckCache
from .services import compute_ranked_tier, compute_vs_field, sync_all
from .tasks import LOCK_KEY

SAMPLE_RANKED = {
    "dataset": {
        "season": "BT32",
        "seasons": ["BT32", "BT31"],
        "matchCount": 1200,
        "gameCount": 2600,
        "playerCount": 180,
        "dateFrom": "2026-03-01",
        "dateTo": "2026-04-01",
        "avgTurns": 6.4,
        "avgMinutes": 14.5,
    },
    "leaders": [
        {
            "leader": "BT30-108",
            "matches": 40,
            "players": 10,
            "wins": 28,
            "losses": 12,
            "draws": 0,
            "winRate": 0.70,
            "share": 0.12,
            "avgRating": 7416,
            "firstGames": 20,
            "firstWinRate": 0.75,
            "secondWinRate": 0.65,
            "avgTurns": 6.5,
            "avgMinutes": 15.0,
            "sampleLevel": "high",
            "byBand": [{"band": "Diamond", "winRate": 0.72, "games": 20}],
            "byLength": [{"bucket": "Short", "winRate": 0.75, "games": 24}],
        },
        {
            "leader": "BT31-001",
            "matches": 30,
            "players": 8,
            "wins": 15,
            "losses": 15,
            "draws": 0,
            "winRate": 0.50,
            "share": 0.08,
            "avgRating": 6800,
            "firstGames": 15,
            "firstWinRate": 0.53,
            "secondWinRate": 0.47,
            "avgTurns": 7.1,
            "avgMinutes": 16.0,
            "sampleLevel": "medium",
            "byBand": [],
            "byLength": [],
        },
    ],
    "matchupRows": [
        ["BT30-108", "BT31-001", 10, 7, 3, 0],
    ],
    "cards": [
        {
            "cardNumber": "BT30-005",
            "decks": 90,
            "usage": 0.45,
            "avgCopies": 3.8,
            "leaders": 12,
            "topLeader": "BT30-108",
            "winRate": 0.58,
            "impact": 0.04,
        },
    ],
}

SAMPLE_EVENTS = {
    "dataset": {
        "eventCount": 14,
        "playerCount": 620,
        "linkedDeckCount": 410,
        "dateFrom": "2026-03-01",
        "dateTo": "2026-04-01",
    },
    "archetypes": [
        {
            "leaderCardNumber": "BT30-108",
            "leaderName": "Son Goku, Pan, & Trunks",
            "deckCount": 45,
            "metaShare": 0.11,
            "topCount": 12,
            "top4Count": 5,
            "top8Count": 9,
            "top16Count": 12,
            "winCount": 3,
            "topShare": 0.18,
            "conversionRate": 0.27,
            "eventCount": 11,
            "eventPenetration": 0.78,
            "sampleLevel": "high",
            "rank": 1,
        }
    ],
}

SAMPLE_LEADER_DETAIL = {
    "cards": {
        "main": [
            {"cardNumber": "BT30-005", "decks": 18, "usage": 0.95, "avgCopies": 4.0, "winRate": 0.72},
            {"cardNumber": "BT30-099", "decks": 4, "usage": 0.21, "avgCopies": 2.0, "winRate": 0.65},
        ],
        "z": [
            {"cardNumber": "BT30-050", "decks": 15, "usage": 0.80, "avgCopies": 2.0, "winRate": 0.71},
        ],
        "sidedIn": [],
        "sidedOut": [],
    }
}


class InsightsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.leader = Card.objects.create(
            id=1001,
            card_number="BT30-108",
            name="Son Goku, Pan, & Trunks",
            card_type="LEADER",
            colors=["Black"],
        )
        self.opp = Card.objects.create(
            id=1002,
            card_number="BT31-001",
            name="Vegeta",
            card_type="LEADER",
            colors=["Red"],
        )
        self.staple = Card.objects.create(
            id=1003,
            card_number="BT30-005",
            name="Bulma, Noble Lady",
            card_type="BATTLE",
            colors=["Black"],
            rarity_code="R",
        )
        self.z_card = Card.objects.create(
            id=1004,
            card_number="BT30-050",
            name="SS4 Gogeta Z",
            card_type="Z-BATTLE",
            colors=["Black"],
            rarity_code="SR",
        )
        # User owns the leader in an active deck with 3-1 match record, owns 2 copies of Bulma, and wants 2 more.
        self.deck = Location.objects.create(name="GT Trio", kind=Location.Kind.DECK, status=Location.Status.ACTIVE)
        CollectionEntry.objects.create(card=self.leader, location=self.deck, quantity=1)
        CollectionEntry.objects.create(card=self.staple, location=self.deck, quantity=2)
        Want.objects.create(card=self.staple, quantity=2)
        version = DeckVersion.objects.create(deck=self.deck, number=1, principal=True)
        for res in (Match.Result.WIN, Match.Result.WIN, Match.Result.WIN, Match.Result.LOSS):
            Match.objects.create(version=version, played_on="2026-03-15", result=res)

    def test_tier_and_vs_field(self):
        self.assertEqual(compute_ranked_tier(0.60, 0.08, 30), "S")
        self.assertEqual(compute_ranked_tier(0.53, 0.03, 20), "A")
        self.assertEqual(compute_ranked_tier(0.48, 0.02, 12), "B")
        self.assertEqual(compute_ranked_tier(0.35, 0.01, 2), "D")
        vs, cov = compute_vs_field("BT30-108", SAMPLE_RANKED["matchupRows"], {"BT30-108": 0.12, "BT31-001": 0.08})
        self.assertAlmostEqual(vs, 0.70, places=3)
        self.assertAlmostEqual(cov, 0.08, places=3)

    @patch("insights.services.client.fetch_leader_detail", return_value=SAMPLE_LEADER_DETAIL)
    @patch("insights.services.client.fetch_event_seasons", return_value=[{"slug": "s1", "name": "Season 1"}])
    @patch("insights.services.client.fetch_event_insights", return_value=SAMPLE_EVENTS)
    @patch("insights.services.client.fetch_ranked_insights", return_value=SAMPLE_RANKED)
    def test_sync_all_and_overview_endpoints(self, _m_ranked, _m_events, _m_seasons, _m_leader):
        result = sync_all()
        self.assertEqual(result["status"], InsightsSyncRun.Status.SUCCESS)
        self.assertEqual(result["ranked_leaders"], 2)
        self.assertEqual(result["event_archetypes"], 1)
        self.assertTrue(InsightsSnapshot.objects.filter(source="ranked", season="").exists())
        self.assertTrue(InsightsSnapshot.objects.filter(source="events", season="").exists())

        resp = self.client.get("/api/insights/?source=ranked")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["empty"])
        self.assertEqual(data["season"], "BT32")
        self.assertEqual(len(data["leaders"]), 2)
        top = data["leaders"][0]
        self.assertEqual(top["card_number"], "BT30-108")
        self.assertEqual(top["tier"], "S")
        self.assertEqual(top["owned"], 1)
        self.assertIsNotNone(top["my_deck"])
        self.assertEqual(top["my_deck"]["name"], "GT Trio")
        self.assertAlmostEqual(top["my_deck"]["win_rate"], 0.75, places=3)
        self.assertEqual(data["cards"][0]["owned"], 2)
        self.assertEqual(data["cards"][0]["want_qty"], 2)

        ev = self.client.get("/api/insights/?source=events").json()
        self.assertEqual(ev["source"], "events")
        self.assertEqual(ev["leaders"][0]["tier"], "S")
        self.assertEqual(ev["leaders"][0]["win_count"], 3)

    @patch("insights.services.client.fetch_leader_detail", return_value=SAMPLE_LEADER_DETAIL)
    def test_leader_detail_and_cache(self, m_detail):
        InsightsSnapshot.objects.create(source="ranked", season="", payload=SAMPLE_RANKED)

        r1 = self.client.get("/api/insights/leader/BT30-108/")
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertEqual(len(d1["deck_cards"]["main"]), 2)
        self.assertEqual(d1["deck_cards"]["main"][0]["owned"], 2)
        self.assertEqual(d1["deck_cards"]["main"][0]["want_qty"], 2)
        self.assertAlmostEqual(d1["deck_cards"]["main"][0]["wr_delta"], 0.02, places=3)
        self.assertEqual(len(d1["deck_cards"]["z"]), 1)
        self.assertEqual(len(d1["matchups"]), 1)
        self.assertEqual(m_detail.call_count, 1)
        self.assertTrue(LeaderDeckCache.objects.filter(leader_number="BT30-108").exists())

        # Second call hits LeaderDeckCache without another HTTP call.
        r2 = self.client.get("/api/insights/leader/BT30-108/")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(m_detail.call_count, 1)

    @patch("insights.views.sync_insights.delay")
    def test_manual_sync_endpoint_and_lock(self, m_delay):
        m_delay.return_value.id = "task-123"
        r1 = self.client.post("/api/insights/sync/")
        self.assertEqual(r1.status_code, 202)
        self.assertEqual(r1.json()["task_id"], "task-123")

        cache.set(LOCK_KEY, "1", 60)
        r2 = self.client.post("/api/insights/sync/")
        self.assertEqual(r2.status_code, 409)
        cache.delete(LOCK_KEY)

        g = self.client.get("/api/insights/sync/")
        self.assertEqual(g.status_code, 200)
        self.assertIn("runs", g.json())

    @patch("insights.services.client.fetch_event_insights", side_effect=Exception("boom"))
    @patch("insights.services.client.fetch_ranked_insights")
    def test_transient_network_error_logs_warning_only(self, m_ranked, _m_events):
        from .client import TimeChamberError

        m_ranked.side_effect = TimeChamberError("Network is unreachable")
        _m_events.side_effect = TimeChamberError("Network is unreachable")
        # Existing leader cache must survive when Time Chamber is unreachable.
        from datetime import timedelta
        from django.utils import timezone

        LeaderDeckCache.objects.create(
            leader_number="BT30-108",
            season="",
            fetched_at=timezone.now() - timedelta(days=2),
            payload=SAMPLE_LEADER_DETAIL["cards"],
        )
        with self.assertLogs("insights.services", level="WARNING") as cm:
            res = sync_all()
        self.assertEqual(res["status"], InsightsSyncRun.Status.FAILED)
        self.assertTrue(all(r.levelname == "WARNING" for r in cm.records))
        self.assertTrue(LeaderDeckCache.objects.filter(leader_number="BT30-108").exists())
