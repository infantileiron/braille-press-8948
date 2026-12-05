from unittest import TestCase

from app.domain.blind import attribute_vote, merge_rankings, ranks_for


def row(identity):
    return {"id": identity, "base_cost": 1, "ready": 600}


class BlindMergeTests(TestCase):
    def test_alternates_by_rank_with_first_arm_picking_first(self):
        arm_a = [row("A1"), row("A2"), row("A3")]
        arm_b = [row("B1"), row("B2"), row("B3")]
        merged = merge_rankings(arm_a, arm_b, "a")
        self.assertEqual([item["id"] for item in merged], ["A1", "B1", "A2", "B2", "A3", "B3"])
        self.assertEqual([item["picked_by"] for item in merged],
                         ["a", "b", "a", "b", "a", "b"])

    def test_first_arm_rotates_to_b(self):
        arm_a = [row("A1"), row("A2")]
        arm_b = [row("B1"), row("B2")]
        merged = merge_rankings(arm_a, arm_b, "b")
        self.assertEqual([item["id"] for item in merged], ["B1", "A1", "B2", "A2"])

    def test_same_vendor_is_exposed_once_keeping_first_arm_credit(self):
        arm_a = [row("X1"), row("A2")]
        arm_b = [row("X1"), row("B2")]
        merged = merge_rankings(arm_a, arm_b, "a")
        # 同一名次内先手臂先补位：rank0 的 X1 归 a，rank1 先 A2 后 B2。
        self.assertEqual([item["id"] for item in merged], ["X1", "A2", "B2"])
        self.assertEqual(merged[0]["picked_by"], "a")

    def test_uneven_rankings_keep_filling_with_remaining_arm(self):
        arm_a = [row("A1")]
        arm_b = [row("B1"), row("B2"), row("B3")]
        merged = merge_rankings(arm_a, arm_b, "a")
        self.assertEqual([item["id"] for item in merged], ["A1", "B1", "B2", "B3"])

    def test_rank_map_and_vote_attribution(self):
        ranking = [row("X1"), row("X2")]
        self.assertEqual(ranks_for(ranking), {"X1": 1, "X2": 2})
        ranks = ranks_for(ranking)
        self.assertEqual(attribute_vote("X1", ranks.get("X1"), None), "a")
        self.assertEqual(attribute_vote("X1", None, 1), "b")
        self.assertEqual(attribute_vote("X1", 1, 2), "tie")
        with self.assertRaises(ValueError):
            attribute_vote("missing", None, None)
        with self.assertRaises(ValueError):
            merge_rankings([], [], "c")
