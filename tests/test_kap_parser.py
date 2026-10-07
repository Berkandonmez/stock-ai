"""Offline Flight reference regressions; no live KAP or DB calls."""
import ast
import json
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / "services" / "kap_service.py").read_text(encoding="utf-8-sig")
tree = ast.parse(source)
classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
namespace = {"json": json, "re": re, "httpx": SimpleNamespace(Response=object),
             "datetime": datetime, "timedelta": timedelta, "timezone": timezone}
exec(compile(ast.Module(body=classes, type_ignores=[]), "kap_service.py", "exec"), namespace)
Kap = namespace["KapService"]
Error = namespace["KapDataError"]


def basic(index=1671000, issuer=None, related="BIMAS"):
    return {"disclosureBasic": {
        "disclosureIndex": index, "stockCode": issuer,
        "relatedStocks": related, "publishDate": "01.10.2026 19:28:29",
        "title": "Bildirim", "companyTitle": "Yayımlayan"
    }}


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.kap = Kap.__new__(Kap)

    def parse(self, text, symbol="BIMAS"):
        return self.kap.extract_disclosures([1, text], symbol)

    def test_direct_symbols_multiple_lists_and_deduplication(self):
        text = json.dumps({"data": [basic()]}) + "\n" + json.dumps({
            "data": [basic(), basic(2, issuer="BIMAS"), basic(3, issuer="GARAN", related=None)]
        })
        result = self.parse(text)
        self.assertEqual([r["disclosure_index"] for r in result], [1671000, 2])
        self.assertEqual(result[1]["source_type"], "company")
        self.assertEqual(len(self.parse(text, "GARAN")), 1)

    def test_nested_data_is_not_skipped(self):
        text = json.dumps({"data": [{"wrapper": {"data": [basic()]}}]})
        self.assertEqual(len(self.parse(text)), 1)

    def test_json_reference_and_reference_chain(self):
        text = '1f:"$20"\n20:["GARAN", "BIMAS"]\n' + json.dumps(basic(related="$1f"))
        result = self.parse(text)
        self.assertEqual(result[0]["related_stocks"], ["BIMAS", "GARAN"])

    def test_utf8_text_reference_split_across_flight_parts(self):
        value = "ŞİRKET, BIMAS"
        text = "1f:T%x,%s\n" % (len(value.encode("utf-8")), value)
        text += json.dumps(basic(related="$1f"))
        split = text.index("BIMAS") + 2
        result = self.kap.extract_disclosures([1, text[:split], text[split:]], "bimas")
        self.assertIn("BIMAS", result[0]["related_stocks"])

    def test_empty_or_missing_data_is_not_success(self):
        for text in ["", '1:"shell only"', '{"data":[]}']:
            with self.subTest(text=text), self.assertRaises(Error):
                self.parse(text)

    def test_missing_or_cyclic_reference_is_not_silently_skipped(self):
        for prefix in ["", '1f:"$1f"\n']:
            with self.subTest(prefix=prefix), self.assertRaises(Error):
                self.parse(prefix + json.dumps(basic(related="$1f")))

    def test_truncated_utf8_text_is_rejected(self):
        with self.assertRaises(Error):
            self.parse("1f:Tffff,BIMAS")

    def test_source_with_only_other_company_is_valid_empty_match(self):
        self.assertEqual(self.parse(json.dumps(basic(issuer="GARAN", related=None))), [])

    def test_verified_alias_matches_related_company(self):
        result = self.kap.extract_disclosures(
            [1, json.dumps(basic(issuer="SAHAR", related="KLN"))],
            "KLNMA", frozenset({"KLN", "KLNMA"})
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["source_type"], "market")

    def test_alias_is_not_guessed_without_profile(self):
        self.assertEqual(
            self.parse(json.dumps(basic(issuer="SAHAR", related="KLN")), "KLNMA"), []
        )

    def test_verified_alias_matches_issuer(self):
        result = self.kap.extract_disclosures(
            [1, json.dumps(basic(issuer="KLN", related=None))],
            "KLNMA", frozenset({"KLN", "KLNMA"})
        )
        self.assertEqual(result[0]["source_type"], "company")

    def test_profile_must_include_requested_symbol(self):
        with self.assertRaises(Error):
            self.kap.extract_disclosures(
                [1, json.dumps(basic())], "BIMAS", frozenset({"GARAN"})
            )


class MemberResolutionTests(unittest.IsolatedAsyncioTestCase):
    def make_kap(self, records):
        kap = Kap.__new__(Kap)
        kap.base_url = "https://www.kap.org.tr"
        kap.member_oid_cache = {}
        kap.member_symbols_cache = {}
        response = SimpleNamespace(text="profile page", raise_for_status=lambda: None)
        kap.get_with_retry = AsyncMock(return_value=response)
        kap.extract_next_data = lambda **kwargs: [1, "\n".join(
            f"{n:x}:" + json.dumps(value) for n, value in enumerate(records)
        )]
        return kap

    def profile(self, oid):
        return {"mkkMemberOid": oid, "kapMemberTitle": "Şirket A.Ş.",
                "kapMemberState": "A", "financialType": "SIR",
                "stockCode": "TEST"}

    async def test_publisher_is_not_company_and_old_cache_is_ignored(self):
        own = "a" * 32
        kap = self.make_kap([
            {"disclosureBasic": {"mkkMemberOid": "b" * 32, "companyTitle": "MKK"}},
            {"data": [self.profile(own)]}
        ])
        kap.member_oid_cache["123-company"] = "b" * 32
        kap.member_oid_cache["company_profile_v1:123-company"] = "b" * 32
        self.assertEqual(await kap.resolve_member_oid("123-company"), own)
        kap.get_with_retry.assert_awaited_once_with(
            "https://www.kap.org.tr/tr/sirket-bilgileri/ozet/123-company"
        )
        self.assertEqual(await kap.resolve_member_oid("123-company"), own)
        self.assertEqual(kap.get_with_retry.await_count, 1)

    async def test_missing_profile_and_invalid_oid_are_errors(self):
        for records in [[], [self.profile("invalid")], [{"mkkMemberOid": "b" * 32}]]:
            with self.subTest(records=records), self.assertRaises(Error):
                await self.make_kap(records).resolve_member_oid("123-company")

    async def test_multiple_profiles_are_not_arbitrarily_selected(self):
        kap = self.make_kap([self.profile("a" * 32), self.profile("b" * 32)])
        with self.assertRaises(Error):
            await kap.resolve_member_oid("123-company")
        self.assertEqual(kap.member_oid_cache, {})

    async def test_duplicate_profile_is_unambiguous(self):
        kap = self.make_kap([self.profile("A" * 32), self.profile("a" * 32)])
        self.assertEqual(await kap.resolve_member_oid("123-company"), "a" * 32)

    async def test_empty_member_does_not_fetch(self):
        kap = self.make_kap([])
        with self.assertRaises(Error):
            await kap.resolve_member_oid(" ")
        kap.get_with_retry.assert_not_awaited()

    async def test_profile_symbols_are_cached_and_validated(self):
        profile = self.profile("a" * 32)
        profile["stockCode"] = " kln, KLNMA "
        kap = self.make_kap([profile])
        self.assertEqual(
            await kap.get_company_symbols("klnma", "123-company"),
            frozenset({"KLN", "KLNMA"})
        )
        self.assertEqual(
            await kap.get_company_symbols("KLN", "123-company"),
            frozenset({"KLN", "KLNMA"})
        )
        self.assertEqual(kap.get_with_retry.await_count, 1)
        with self.assertRaises(Error):
            await kap.get_company_symbols("GARAN", "123-company")

    async def test_missing_empty_or_conflicting_codes_are_rejected(self):
        for code in [None, "", " , "]:
            profile = self.profile("a" * 32)
            profile["stockCode"] = code
            kap = self.make_kap([profile])
            with self.subTest(code=code), self.assertRaises(Error):
                await kap.resolve_member_oid("123-company")
            self.assertEqual(kap.member_oid_cache, {})
        first, second = self.profile("a" * 32), self.profile("a" * 32)
        second["stockCode"] = "OTHER"
        kap = self.make_kap([first, second])
        with self.assertRaises(Error):
            await kap.resolve_member_oid("123-company")


if __name__ == "__main__":
    unittest.main()
