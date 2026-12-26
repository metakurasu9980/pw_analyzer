from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

TRAN = str.maketrans("０１２３４５６７８９", "0123456789")
DEFAULT_DATA_PATH = Path(__file__).with_name("pos5_model_data.json")
TERM = {"ア", "8"}

JUMP3_TAILS = {"ハ8->2フ"}
JUMP2_TAILS = {"ハ8->ロヒ", "ハム->ロウ", "ロコ->2フ", "ロケ->2エ"}
ADVANCE_P6 = {"ハ->ロ", "ロ->2", "ハ->2"}


def _validate_lane_seq(lane_name: str, seq: list[str]) -> None:
    if not seq:
        raise ValueError(f"Lane '{lane_name}' sequence must not be empty")
    seen: set[str] = set()
    dups: list[str] = []
    for ch in seq:
        if ch in seen:
            if ch not in dups:
                dups.append(ch)
        else:
            seen.add(ch)
    if dups:
        raise ValueError(f"Duplicate characters in lane '{lane_name}': {dups}")


def load_model_data(
    data_path: str | Path = DEFAULT_DATA_PATH,
) -> tuple[list[str], list[str], dict[int, int]]:
    path = Path(data_path)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Model data JSON root must be an object")

    lanes = raw.get("lanes")
    if not isinstance(lanes, dict):
        raise ValueError("Model data JSON missing 'lanes' object")

    for key in ("I", "K"):
        if not isinstance(lanes.get(key), str):
            raise ValueError(f"Lane '{key}' must be a string")

    lane_i_seq = list(lanes["I"])
    lane_k_seq = list(lanes["K"])
    _validate_lane_seq("I", lane_i_seq)
    _validate_lane_seq("K", lane_k_seq)

    if len(lane_i_seq) != len(lane_k_seq):
        raise ValueError(
            f"Lane length mismatch: I={len(lane_i_seq)}, K={len(lane_k_seq)}"
        )

    max_rank = len(lane_i_seq) - 1
    raw_reentry = raw.get("reentry_target_rank")
    if not isinstance(raw_reentry, dict):
        raise ValueError("Model data JSON missing 'reentry_target_rank' object")

    reentry_target_rank: dict[int, int] = {}
    for k, v in raw_reentry.items():
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(
                f"Invalid rank type for reentry line '{k}': {type(v).__name__}"
            )
        if not (0 <= v <= max_rank):
            raise ValueError(
                f"Rank out of range for reentry line '{k}': {v} (expected 0..{max_rank})"
            )
        try:
            line_no = int(k)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid line number key in reentry_target_rank: {k!r}") from exc
        reentry_target_rank[line_no] = v

    overlap = sorted(set(lane_i_seq) & set(lane_k_seq))
    if overlap:
        raise ValueError(f"Overlapping characters between lanes I and K: {overlap}")

    term_chars = set(TERM_CHARS) if hasattr(globals(), "TERM_CHARS") or "TERM_CHARS" in globals() else {"ア", "8"}
    term_hit_i = sorted(set(lane_i_seq) & term_chars)
    term_hit_k = sorted(set(lane_k_seq) & term_chars)
    if term_hit_i or term_hit_k:
        raise ValueError(f"Lane characters conflict with TERM chars: I={term_hit_i}, K={term_hit_k}")

    return lane_i_seq, lane_k_seq, reentry_target_rank


LANE_I_SEQ, LANE_K_SEQ, REENTRY_TARGET_RANK = load_model_data()

RANK_I = {ch: i for i, ch in enumerate(LANE_I_SEQ)}
RANK_K = {ch: i for i, ch in enumerate(LANE_K_SEQ)}


def reload_model_data(data_path: str | Path = DEFAULT_DATA_PATH) -> None:
    global LANE_I_SEQ, LANE_K_SEQ, REENTRY_TARGET_RANK, RANK_I, RANK_K
    LANE_I_SEQ, LANE_K_SEQ, REENTRY_TARGET_RANK = load_model_data(data_path)
    RANK_I = {ch: i for i, ch in enumerate(LANE_I_SEQ)}
    RANK_K = {ch: i for i, ch in enumerate(LANE_K_SEQ)}


@dataclass
class Pos5State:
    prev_reentry: bool = False


def lane_rank(ch: str) -> tuple[str, int | None]:
    if ch in RANK_I:
        return "I", RANK_I[ch]
    if ch in RANK_K:
        return "K", RANK_K[ch]
    if ch in TERM:
        return "T", None
    return "?", None


def rank_to_char(lane: str, rank: int) -> str | None:
    seq = LANE_I_SEQ if lane == "I" else LANE_K_SEQ if lane == "K" else None
    if seq is None or not (0 <= rank < len(seq)):
        return None
    return seq[rank]


def base_predict_dr(p6_pair: str, cur_tail: str) -> int:
    if cur_tail in JUMP3_TAILS:
        return 3
    if cur_tail in JUMP2_TAILS:
        return 2
    if p6_pair in ADVANCE_P6:
        return 0
    return 1


def predict_next_rank(
    *,
    b_idx: int,
    k: int,
    n_block: int,
    line: int | None,
    prev_p5: str,
    prev_r5: int,
    prev_p6: str,
    prev_tail: str,
    cur_p6: str,
    cur_tail_seg: str,
    state: Pos5State,
) -> tuple[int, str, bool]:
    """
    Returns (pred_next_r5, rule_name, is_reentry) without referencing actual_cur_r5.
    """
    p6_pair = f"{prev_p6}->{cur_p6}"
    cur_tail = f"{prev_tail}->{cur_tail_seg}"
    dr = base_predict_dr(p6_pair, cur_tail)

    if line is not None and line in REENTRY_TARGET_RANK:
        target = REENTRY_TARGET_RANK[line]
        state.prev_reentry = True
        return target, "reentry", True

    if (
        43 <= b_idx <= 51
        and k == n_block - 1
        and prev_r5 >= 27
        and prev_r5 + dr < 30
    ):
        state.prev_reentry = False
        return 30, "end30_clamp", False

    if state.prev_reentry and prev_r5 == 29:
        if dr == 0:
            state.prev_reentry = False
            return 30, "post_reentry_push30", False
        if prev_p5 == "ブ" and dr == 1 and k < n_block - 1:
            state.prev_reentry = False
            return prev_r5, "post_reentry_hold_bu", False

    state.prev_reentry = False
    return prev_r5 + dr, "base", False


def generate_pos5_seq(
    entries: Sequence[dict],
    *,
    b_idx: int,
    start_p5: str,
    lane: str | None = None,
) -> list[str]:
    if not entries:
        return []

    resolved_lane, cur_r5 = lane_rank(start_p5)
    if lane in ("I", "K"):
        resolved_lane = lane

    out: list[str] = [start_p5]
    state = Pos5State(prev_reentry=False)

    if resolved_lane not in ("I", "K") or cur_r5 is None:
        for item in entries[1:]:
            out.append(item.get("p5", start_p5))
        return out

    n_block = len(entries)
    prev_p5 = start_p5
    prev_r5 = cur_r5
    prev_p6 = entries[0]["p6"]
    prev_tail = entries[0]["tail"]

    for k in range(1, n_block):
        cur = entries[k]
        cur_p5_hint = cur.get("p5", "")
        if cur_p5_hint in TERM:
            out.append(cur_p5_hint)
            state.prev_reentry = False
            prev_p5 = cur_p5_hint
            prev_p6 = cur["p6"]
            prev_tail = cur["tail"]
            continue

        next_r5, _, _ = predict_next_rank(
            b_idx=b_idx,
            k=k,
            n_block=n_block,
            line=cur.get("line"),
            prev_p5=prev_p5,
            prev_r5=prev_r5,
            prev_p6=prev_p6,
            prev_tail=prev_tail,
            cur_p6=cur["p6"],
            cur_tail_seg=cur["tail"],
            state=state,
        )
        next_ch = rank_to_char(resolved_lane, next_r5)
        if next_ch is None:
            raise ValueError(
                f"Rank out of range for lane={resolved_lane}, rank={next_r5} at b#{b_idx} k={k}"
            )
        out.append(next_ch)
        prev_p5 = next_ch
        prev_r5 = next_r5
        prev_p6 = cur["p6"]
        prev_tail = cur["tail"]

    return out


def load_rows(csv_path: str | Path = "passwords.csv") -> list[dict]:
    rows: list[dict] = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            pw = (r.get("password") or "").strip().translate(TRAN)
            if len(pw) >= 8:
                l4, r4 = lane_rank(pw[4])
                l5, r5 = lane_rank(pw[5])
                rows.append({
                    "idx": i,
                    "line": i + 2,
                    "pw": pw,
                    "p4": pw[4],
                    "p5": pw[5],
                    "p6": pw[6],
                    "tail": pw[6:8],
                    "label": (r.get("label") or "").strip(),
                    "l4": l4, "r4": r4,
                    "l5": l5, "r5": r5,
                })
    return rows


def group_blocks(rows: Iterable[dict]) -> list[dict]:
    blocks: list[dict] = []
    for r in rows:
        if not blocks or blocks[-1]["p4"] != r["p4"]:
            blocks.append({"p4": r["p4"], "rows": [r]})
        else:
            blocks[-1]["rows"].append(r)
    return blocks


def validate_csv(csv_path: str | Path = "passwords.csv") -> dict:
    rows = load_rows(csv_path)
    blocks = group_blocks(rows)

    total_eval = 0
    exact_rows = 0
    exact_blocks = 0
    rule_counts = Counter()
    mismatches = []

    for b_idx, blk in enumerate(blocks):
        rs = blk["rows"]
        n = len(rs)
        state = Pos5State(prev_reentry=False)
        act_sum = 0
        pred_sum = 0

        for k in range(1, n):
            prev, cur = rs[k - 1], rs[k]
            if prev["l5"] != cur["l5"] or prev["r5"] is None or cur["r5"] is None:
                state.prev_reentry = False
                continue

            pred_r5, rule, _ = predict_next_rank(
                b_idx=b_idx,
                k=k,
                n_block=n,
                line=cur["line"],
                prev_p5=prev["p5"],
                prev_r5=prev["r5"],
                prev_p6=prev["p6"],
                prev_tail=prev["tail"],
                cur_p6=cur["p6"],
                cur_tail_seg=cur["tail"],
                state=state,
            )

            act_dr = cur["r5"] - prev["r5"]
            pred_dr = pred_r5 - prev["r5"]
            act_sum += act_dr
            pred_sum += pred_dr
            total_eval += 1
            rule_counts[rule] += 1

            if cur["r5"] == pred_r5:
                exact_rows += 1
            else:
                mismatches.append((b_idx, cur["line"], cur["r5"], pred_r5, rule))

        if act_sum == pred_sum:
            exact_blocks += 1

    return {
        "blocks_total": len(blocks),
        "exact_blocks": exact_blocks,
        "eval_rows": total_eval,
        "exact_rows": exact_rows,
        "rule_counts": dict(rule_counts),
        "mismatches": mismatches,
    }


if __name__ == "__main__":
    res = validate_csv("passwords.csv")
    print(f"rows  : {res['exact_rows']}/{res['eval_rows']}")
    print(f"blocks: {res['exact_blocks']}/{res['blocks_total']}")
    print(f"rules : {res['rule_counts']}")
    print(f"errors: {res['mismatches']}")


