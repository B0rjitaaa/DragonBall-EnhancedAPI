from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from cards.models import Card
from cards.parsing import parse_card, resolve_rarity


class RarityResolutionTests(TestCase):
    def test_bandai_swapped_uc_and_spr(self):
        self.assertEqual(
            resolve_rarity("Uncommon", "UC", "https://files.bandai-tcg-plus.com/card_image/DB-EN/B28/sample_DBSCG_BT28-013_battle_SPR_dummy.png", "BT28-013"),
            ("Special Rare", "SPR"),
        )
        self.assertEqual(
            resolve_rarity("Special Rare", "SPR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/B28/sample_DBSCG_BT28-013_battle_UC_dummy.png", "BT28-013"),
            ("Uncommon", "UC"),
        )

    def test_bandai_swapped_sr_and_spr(self):
        self.assertEqual(
            resolve_rarity("Super Rare", "SR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT17/DBSCG_BT17-049_battle_SPR_dummy.png", "BT17-049"),
            ("Special Rare", "SPR"),
        )
        self.assertEqual(
            resolve_rarity("Special Rare", "SPR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT17/DBSCG_BT17-049_battle_SR_dummy.png", "BT17-049"),
            ("Super Rare", "SR"),
        )

    def test_bandai_swapped_scr_and_gdr(self):
        self.assertEqual(
            resolve_rarity("Secret Rare", "SCR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT32/DBSCG_BT32-154_battle_RB_GDR_dummy.png", "BT32-154"),
            ("God Rare", "GDR"),
        )
        self.assertEqual(
            resolve_rarity("Secret Rare", "SCR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT32/DBSCG_BT32-156_battle_AGDR_dummy.png", "BT32-156"),
            ("God Rare", "GDR"),
        )
        self.assertEqual(
            resolve_rarity("God Rare", "GDR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT32/DBSCG_BT32-154_battle_RB_SCR_dummy.png", "BT32-154"),
            ("Secret Rare", "SCR"),
        )

    def test_slr_upgrades_without_downgrading_bt31_slr(self):
        self.assertEqual(
            resolve_rarity("Uncommon", "UC", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT18/SamDBSCG_BT18-089_Leader_F_UC_SLR_dummy.png", "BT18-089"),
            ("Special Leader Rare", "SLR"),
        )
        self.assertEqual(
            resolve_rarity("Starter Rare", "ST", "https://files.bandai-tcg-plus.com/card_image/DB-EN/SD17/SamDBSCG_SD17-01_Leader_F_ST_SLR_dummy.png", "SD17-01"),
            ("Special Leader Rare", "SLR"),
        )
        # BT31 SLR leaders reuse the _UC_dummy.png filename and must stay SLR.
        self.assertEqual(
            resolve_rarity("Special Leader Rare", "SLR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/BT31/DBSCG_BT31-001_Leader_F_UC_dummy.png", "BT31-001"),
            ("Special Leader Rare", "SLR"),
        )

    def test_empty_rarities_and_custom_printings(self):
        self.assertEqual(
            resolve_rarity("", "", "https://files.bandai-tcg-plus.com/card_image/DB-EN/AB2025/SAMPLE_DBSCG_EX25-11_Z-EX_EX_dummy.png", "EX25-11"),
            ("Expansion Rare", "EX"),
        )
        self.assertEqual(
            resolve_rarity("", "", "https://tcgplayer-cdn.tcgplayer.com/product/283550_in_1000x1000.jpg", "P-425"),
            ("Promotion", "PR"),
        )
        self.assertEqual(
            resolve_rarity("Super Rare", "SR", "https://www.dbs-cardgame.com/images/cardlist/cardimg/BT20-145_SPR.png", "BT20-145"),
            ("Special Rare", "SPR"),
        )
        self.assertEqual(
            resolve_rarity("Secret Rare", "SCR", "https://multi-deckplanet.us-southeast-1.linodeobjects.com/dbs_masters/BT18-148_GDR.webp", "BT18-148"),
            ("God Rare", "GDR"),
        )

    def test_preserves_reprints_and_promos(self):
        self.assertEqual(
            resolve_rarity("Secret Rare", "SCR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/EX23/DBSCG_EX23-52_battle_SCR_R_dummy.png", "EX23-52"),
            ("Secret Rare", "SCR"),
        )
        self.assertEqual(
            resolve_rarity("Promotion", "PR", "https://files.bandai-tcg-plus.com/card_image/DB-EN/P/DBSCG_P-526_battle_R_dummy.png", "P-526"),
            ("Promotion", "PR"),
        )

    def test_parse_card_and_fix_rarities_command(self):
        fields = parse_card({
            "id": 96615,
            "card_number": "BT28-013",
            "card_name": "Krillin, Surprise Move",
            "image_url": "https://files.bandai-tcg-plus.com/card_image/DB-EN/B28/sample_DBSCG_BT28-013_battle_SPR_dummy.png",
            "card_config": [{"config_name": "Rarity", "value": "Uncommon[UC]"}, {"config_name": "Type", "value": "BATTLE"}],
        })
        self.assertEqual((fields["rarity"], fields["rarity_code"]), ("Special Rare", "SPR"))

        Card.objects.create(
            id=96615,
            card_number="BT28-013",
            name="Krillin, Surprise Move",
            rarity="Uncommon",
            rarity_code="UC",
            image_url="https://files.bandai-tcg-plus.com/card_image/DB-EN/B28/sample_DBSCG_BT28-013_battle_SPR_dummy.png",
        )
        out = StringIO()
        call_command("fix_rarities", "--dry-run", stdout=out)
        self.assertEqual(Card.objects.get(id=96615).rarity_code, "UC")
        call_command("fix_rarities", stdout=out)
        c = Card.objects.get(id=96615)
        self.assertEqual((c.rarity, c.rarity_code), ("Special Rare", "SPR"))
