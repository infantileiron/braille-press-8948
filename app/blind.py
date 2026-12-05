from uuid import uuid4

from app import journal, policies, releases
from app.domain import blind
from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import dump, load, object_value, text
from app.search import context_for, execute
from app.domain.blind import ARMS


def _blind_policies(db):
    """a 臂用当前发布策略，b 臂用同批数据暂存的对照策略。"""
    current = releases.active(db)
    if current is None:
        raise Missing("Publish a catalog before running a blind draw")
    live = policies.get(db, current["revision"])
    rows = db.execute("SELECT revision FROM policies ORDER BY revision").fetchall()
    revision_b = next((row["revision"] for row in rows if row["revision"] != current["revision"]),
                      current["revision"])
    return current, live, revision_b, policies.get(db, revision_b)


def _next_turn(db):
    row = db.execute("SELECT COUNT(*) AS count FROM blind_draws").fetchone()
    turn = row["count"]
    first_arm = ARMS[turn % 2]
    return turn, first_arm


def _load_draw(db, draw_id):
    row = db.execute("SELECT * FROM blind_draws WHERE draw_id=?", (draw_id,)).fetchone()
    if row is None:
        raise Missing("Blind draw does not exist")
    return row


def draw(db, actor, body):
    actor.require("search")
    payload = object_value(body, "blind draw payload")
    query = object_value(payload.get("query"), "query")
    current, policy_a, revision_b, policy_b = _blind_policies(db)
    snapshot = releases.checked_snapshot(db, current)
    rows = [record for _, _, record in snapshot]
    context = context_for(actor, current, query)
    result_a = execute(query, rows, policy_a, context)
    result_b = execute(query, rows, policy_b, context)
    arm_a, arm_b = result_a["items"], result_b["items"]
    if not arm_a and not arm_b:
        raise BusinessError("No vendor can accept this proof at the current minute")
    turn, first_arm = _next_turn(db)
    merged = blind.merge_rankings(arm_a, arm_b, first_arm)
    draw_id = uuid4().hex
    db.execute(
        "INSERT INTO blind_draws(draw_id,turn,first_arm,actor,generation,revision_a,revision_b,"
        "query,arm_a,arm_b,merged) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (draw_id, turn, first_arm, actor.name, current["generation"], current["revision"], revision_b,
         dump(query), dump(arm_a), dump(arm_b), dump(merged)),
    )
    journal.append(db, actor.name, "blind_draw", current["generation"],
                   {"draw_id": draw_id, "turn": turn, "first_arm": first_arm})
    return {"draw_id": draw_id, "turn": turn, "first_arm": first_arm,
            "generation": current["generation"],
            "revision": {"a": current["revision"], "b": revision_b},
            "items": merged,
            "arm_size": {"a": len(arm_a), "b": len(arm_b)},
            "eligible": {"a": result_a["metadata"]["eligible"],
                         "b": result_b["metadata"]["eligible"]}}


def select(db, actor, body):
    actor.require("feedback")
    payload = object_value(body, "blind selection payload")
    draw_id = text(payload.get("draw_id"), "draw_id", 32)
    item_id = text(payload.get("item_id"), "item_id", 80)
    row = _load_draw(db, draw_id)
    if row["actor"] != actor.name:
        raise Conflict("Blind draw belongs to a different actor")
    saved = db.execute("SELECT * FROM blind_selections WHERE draw_id=?", (draw_id,)).fetchone()
    if saved is not None:
        if saved["item_id"] != item_id:
            raise Conflict("This blind draw already selected a different item")
        return {"draw_id": draw_id, "item_id": item_id, "vote": saved["vote"],
                "recorded": False, "arm_a_rank": saved["arm_a_rank"], "arm_b_rank": saved["arm_b_rank"]}
    merged_ids = [item["id"] for item in load(row["merged"])]
    if item_id not in merged_ids:
        raise BusinessError("Item was absent from the blind draw list")
    rank_a = blind.ranks_for(load(row["arm_a"]))
    rank_b = blind.ranks_for(load(row["arm_b"]))
    vote = blind.attribute_vote(item_id, rank_a.get(item_id), rank_b.get(item_id))
    db.execute("INSERT INTO blind_selections(draw_id,item_id,actor,arm_a_rank,arm_b_rank,vote) "
               "VALUES (?,?,?,?,?,?)",
               (draw_id, item_id, actor.name, rank_a.get(item_id), rank_b.get(item_id), vote))
    journal.append(db, actor.name, "blind_select", row["generation"],
                   {"draw_id": draw_id, "item_id": item_id, "vote": vote})
    return {"draw_id": draw_id, "item_id": item_id, "vote": vote, "recorded": True,
            "arm_a_rank": rank_a.get(item_id), "arm_b_rank": rank_b.get(item_id)}


def tally(db, actor):
    actor.require("audit")
    counts = {"a": 0, "b": 0, "tie": 0}
    rows = db.execute("SELECT vote,COUNT(*) AS count FROM blind_selections GROUP BY vote").fetchall()
    for row in rows:
        counts[row["vote"]] = row["count"]
    draws = db.execute("SELECT COUNT(*) AS count FROM blind_draws").fetchone()["count"]
    decided = counts["a"] + counts["b"] + counts["tie"]
    return {"votes": counts, "decided_selections": decided,
            "pending_draws": draws - decided, "total_draws": draws}
