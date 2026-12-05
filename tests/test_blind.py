from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.errors import BusinessError, Conflict, Forbidden
from app.domain.contracts import OTHER_POLICY, POLICY, QUERY
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER


class BlindServiceTests(CatalogCase):
    def setUp(self):
        super().setUp()
        self.seed()

    def draw(self, key="draw", actor=VIEWER, query=None):
        return self.catalog.blind_draw(actor, {"query": query or QUERY}, key)

    def choose(self, draw_id, item_id, key="pick", actor=VIEWER):
        return self.catalog.blind_select(actor, {"draw_id": draw_id, "item_id": item_id}, key)

    def test_two_arms_use_distinct_policies_and_merge_without_duplicates(self):
        result = self.draw()
        self.assertEqual(result["first_arm"], "a")
        self.assertNotEqual(result["revision"]["a"], result["revision"]["b"])
        ids = [item["id"] for item in result["items"]]
        self.assertEqual(ids, ["VN-101", "VN-201", "VN-102"])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([item["picked_by"] for item in result["items"]], ["a", "a", "b"])

    def test_adjacent_draws_rotate_first_pick(self):
        first = self.draw("one")
        second = self.draw("two")
        self.assertEqual((first["turn"], first["first_arm"]), (0, "a"))
        self.assertEqual((second["turn"], second["first_arm"]), (1, "b"))
        self.assertEqual([item["id"] for item in second["items"]], ["VN-101", "VN-102", "VN-201"])

    def test_vendor_in_both_arms_is_a_tie(self):
        draw = self.draw()
        outcome = self.choose(draw["draw_id"], "VN-101")
        self.assertTrue(outcome["recorded"])
        self.assertEqual(outcome["vote"], "tie")
        self.assertEqual((outcome["arm_a_rank"], outcome["arm_b_rank"]), (1, 1))

    def test_vendor_only_in_one_arm_is_attributed_to_that_arm(self):
        # 每家只看前两名时，a 臂取 101/201，b 臂取 101/102，201 与 102 各自只在一臂。
        draw = self.draw("short", query={**QUERY, "limit": 2})
        self.assertEqual([item["id"] for item in draw["items"]], ["VN-101", "VN-201", "VN-102"])
        only_a = self.choose(draw["draw_id"], "VN-201", "pick-a")
        self.assertEqual(only_a["vote"], "a")
        self.assertEqual(only_a["arm_a_rank"], 2)
        self.assertIsNone(only_a["arm_b_rank"])
        second = self.draw("short-2", query={**QUERY, "limit": 2})
        self.assertEqual([item["id"] for item in second["items"]], ["VN-101", "VN-102", "VN-201"])
        only_b = self.choose(second["draw_id"], "VN-102", "pick-b")
        self.assertEqual(only_b["vote"], "b")
        self.assertIsNone(only_b["arm_a_rank"])
        self.assertEqual(only_b["arm_b_rank"], 2)

    def test_tally_reports_votes_for_both_sides(self):
        first = self.draw("d1")
        self.choose(first["draw_id"], "VN-101", "p1")
        second = self.draw("d2", query={**QUERY, "limit": 2})
        self.choose(second["draw_id"], "VN-102", "p2")
        tally = self.catalog.blind_tally(PUBLISHER)
        self.assertEqual(tally["votes"], {"a": 0, "b": 1, "tie": 1})
        self.assertEqual(tally["decided_selections"], 2)
        self.assertEqual(tally["pending_draws"], 0)

    def test_retry_replays_original_draw_without_taking_a_new_turn(self):
        first = self.draw("network-retry")
        replayed = self.draw("network-retry")
        self.assertEqual(replayed, first)
        following = self.draw("next")
        self.assertEqual(following["turn"], 1)

    def test_retry_key_rejected_for_different_content(self):
        self.draw("shared")
        with self.assertRaises(Conflict):
            self.catalog.blind_draw(VIEWER, {"query": {**QUERY, "pages": 40}}, "shared")

    def test_replayed_selection_does_not_double_count(self):
        draw = self.draw()
        payload = {"draw_id": draw["draw_id"], "item_id": "VN-101"}
        first = self.catalog.blind_select(VIEWER, payload, "retry-pick")
        second = self.catalog.blind_select(VIEWER, payload, "retry-pick")
        # 断线重试读回原单原响应，不重复占票。
        self.assertTrue(first["recorded"])
        self.assertEqual(second, first)
        self.assertEqual(self.catalog.blind_tally(PUBLISHER)["votes"]["tie"], 1)
        self.assertEqual(self.catalog.blind_tally(PUBLISHER)["decided_selections"], 1)

    def test_selection_cannot_change_after_the_fact(self):
        draw = self.draw()
        self.choose(draw["draw_id"], "VN-101")
        with self.assertRaises(Conflict):
            self.choose(draw["draw_id"], "VN-201", "other-key")

    def test_selection_rejects_absent_item_and_other_actor(self):
        draw = self.draw()
        with self.assertRaises(BusinessError):
            self.choose(draw["draw_id"], "VN-401")
        with self.assertRaises(Conflict):
            self.choose(draw["draw_id"], "VN-101", actor=EDITOR)

    def test_concurrent_draws_each_keep_distinct_turns_and_first_picks(self):
        workers = 4
        gate = Barrier(workers)

        def issue(index):
            gate.wait(timeout=5)
            return self.catalog.blind_draw(VIEWER, {"query": QUERY}, f"parallel-{index}")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(issue, range(workers)))
        turns = sorted(item["turn"] for item in results)
        self.assertEqual(turns, [0, 1, 2, 3])
        self.assertEqual([item["first_arm"] for item in
                         sorted(results, key=lambda item: item["turn"])],
                         ["a", "b", "a", "b"])
        self.assertEqual(len({item["draw_id"] for item in results}), workers)

    def test_late_selection_after_new_release_uses_rankings_at_draw_time(self):
        draw = self.draw("before-release")
        old_generation = draw["generation"]
        staged = self.edit("stage", {"policy": {**OTHER_POLICY, "blind_marker": True}}, "stage-b")
        new_generation = self.edit(
            "publish", {"revision": staged["revision"], "expected_generation": old_generation}, "pub")["generation"]
        self.assertGreater(new_generation, old_generation)
        # 发单当时保存的两份排名不变：VN-101 仍在两臂名单里，记平票。
        outcome = self.choose(draw["draw_id"], "VN-101", "late")
        self.assertEqual(outcome["vote"], "tie")
        self.assertEqual((outcome["arm_a_rank"], outcome["arm_b_rank"]), (1, 1))

    def test_viewer_cannot_read_tally(self):
        with self.assertRaises(Forbidden):
            self.catalog.blind_tally(VIEWER)

    def test_draw_requires_a_published_catalog_and_a_feasible_query(self):
        with self.assertRaises(BusinessError):
            self.catalog.blind_draw(VIEWER, {"query": {**QUERY, "pages": 500}}, "impossible")
