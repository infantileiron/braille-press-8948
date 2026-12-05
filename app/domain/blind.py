"""盲测两套承印商排法的纯领域逻辑。

两套排法（臂 a / 臂 b）在同一刻对同一批能接单的承印商各自排名，
然后按各自名次轮流补位，同一家承印商在合并名单里只露面一次。
"""

ARMS = ("a", "b")


def merge_rankings(arm_a, arm_b, first_arm):
    """按两臂名次轮流补位，first_arm 决定本单谁先挑，同一家只保留首次出现。"""
    if first_arm not in ARMS:
        raise ValueError("first_arm must be 'a' or 'b'")
    ordered = [first_arm, ARMS[0] if first_arm == ARMS[1] else ARMS[1]]
    rankings = {"a": list(arm_a), "b": list(arm_b)}
    merged, used = [], set()
    depth = max(len(rankings["a"]), len(rankings["b"]))
    for rank in range(depth):
        for arm in ordered:
            rows = rankings[arm]
            if rank < len(rows):
                item = rows[rank]
                if item["id"] not in used:
                    used.add(item["id"])
                    merged.append({**item, "picked_by": arm})
    return merged


def ranks_for(ranking):
    """把一份排名转成 {厂号: 名次}，名次从 1 开始。"""
    return {item["id"]: index + 1 for index, item in enumerate(ranking)}


def attribute_vote(item_id, rank_a, rank_b):
    """选中厂在两边原定名额内都有记平票，只有一边有归那边。"""
    in_a, in_b = rank_a is not None, rank_b is not None
    if in_a and in_b:
        return "tie"
    if in_a:
        return "a"
    if in_b:
        return "b"
    raise ValueError("selected item belongs to neither blind arm")
