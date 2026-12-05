# 两套排法盲测

打样组用同一张清样盲测两套承印商排法（两臂）。两臂在**同一刻**对同一批当前在线、
且通过设备 / 产能 / 截止硬条件的承印商分别排名，再按各自名次轮流补位合并成一张名单，
同一家承印商在一张名单里只露面一次。

## 发单（blind draw）

`POST /v1/blind/draw`，需 `search` 权限与 `Idempotency-Key`。

- 两臂使用同一条 query、同一份已发布快照；a 臂取当前发布策略，b 臂取同批数据下最近的对照策略。
- 合并时逐名次补位：每个名次内由本单的先手臂先挑，再轮到另一臂；已出现的厂跳过。
- 相邻两份名单轮换先手：发单序号 `turn` 从 0 起递增，偶数单 a 先、奇数单 b 先。
- 高峰并发下每次发单都是独立写事务，序号与先手在落库时确定，慢单不会挡住其他打样员。
- 断线用同一个幂等键重试，读回原单，不占用新序号、不改变先手。
- 两臂都没有可接单的厂时返回结构化错误。

## 选用与计票（blind select / tally）

`POST /v1/blind/select`，需 `feedback` 权限与 `Idempotency-Key`，入参为 `draw_id` 与 `item_id`。

- 只能从该单合并名单里选；只有发单本人能选用自己的单。
- 选中的厂在两臂原定名额内都有 → `tie`（平票）；只在 a 臂 → `a`；只在 b 臂 → `b`。
- 计票依据**发单当时保存的两份排名**。之后即使发布了新版本（换版），晚到的选用仍按当时排名计票。
- 同键重试读回原响应，不重复计票；同一单改选别的厂返回 409。

`GET /v1/blind/tally`，需 `audit` 权限，返回：

```json
{"votes": {"a": 0, "b": 1, "tie": 1}, "decided_selections": 2,
 "pending_draws": 0, "total_draws": 2}
```

## 终端命令

```sh
python3 -m app blind-draw draw.json --key p1-draw
python3 -m app blind-select select.json --key p1-pick
python3 -m app blind-tally
```
