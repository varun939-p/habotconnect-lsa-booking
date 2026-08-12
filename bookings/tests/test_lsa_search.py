"""
Test case 4: ``GET /api/v1/lsas/search/``
==========================================

Verifies skill filtering AND proves the endpoint is free of the N+1 query
problem using ``assertNumQueries``.

With 25 LSAs on the page, a naive implementation would run 1 + N queries
(the page query plus one skill query per LSA -- 26 total).  The optimized
implementation runs a constant 3 queries: COUNT (pagination) + the LSA page
+ one prefetched skills query.  If someone removes ``prefetch_related``, the
query count assertion fails and the test goes red.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from .factories import make_lsa, make_skill

SEARCH_URL = "/api/v1/lsas/search/"


class TestLSASearch(TestCase):
    def setUp(self):
        # Skills used by the fixture set.
        self.math = make_skill("Math")
        self.reading = make_skill("Reading")
        make_skill("Art")

        # 26 LSAs: 10 Math-only, 10 Reading-only, 3 with BOTH, 2 with neither,
        # plus 1 unavailable Math-only LSA (excluded from results).
        self.both_ids = []
        for i in range(10):
            make_lsa(skills=["Math"])
            make_lsa(skills=["Reading"])
        for i in range(3):
            self.both_ids.append(make_lsa(skills=["Math", "Reading"]).id)
        for i in range(2):
            make_lsa(skills=["Art"])

        # One Math-only LSA is marked unavailable -> must be excluded.
        unavailable = make_lsa(skills=["Math"], is_available=False)
        self.unavailable_id = unavailable.id

        self.client = APIClient()

    def test_search_lsas_by_skills_is_nplus1_free(self):
        # --- Query-count proof of the N+1 fix --------------------------
        # 3 queries: pagination COUNT + the LSA page + prefetched skills.
        with self.assertNumQueries(3):
            response = self.client.get(SEARCH_URL, {"skills": "Math,Reading"})

        self.assertEqual(response.status_code, 200)
        body = response.json()

        # --- AND semantics: only LSAs with BOTH skills -----------------
        returned_ids = {item["id"] for item in body["results"]}
        self.assertEqual(returned_ids, set(self.both_ids))
        self.assertEqual(body["count"], len(self.both_ids))

        # --- Every result carries its full skill list ------------------
        # If prefetch_related were removed, these would still pass --
        # the query count above is what catches the N+1.  The assertion
        # documents the contract.
        for item in body["results"]:
            self.assertEqual(set(item["skills"]), {"Math", "Reading"})

        # --- Unavailable LSAs are excluded ------------------------------
        self.assertNotIn(self.unavailable_id, returned_ids)
        self.assertIn("results", body)
        self.assertIn("count", body)

        # --- Unknown skill -> empty result set, still 200 ---------------
        with self.subTest("unknown_skill_returns_empty"):
            response = self.client.get(SEARCH_URL, {"skills": "QuantumPhysics"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["count"], 0)

        # --- No filters -> every available LSA, paginated ---------------
        with self.subTest("no_filters_returns_all_available"):
            response = self.client.get(SEARCH_URL)
            self.assertEqual(response.status_code, 200)
            # 26 total - 1 unavailable = 25 available LSAs.
            self.assertEqual(response.json()["count"], 25)
