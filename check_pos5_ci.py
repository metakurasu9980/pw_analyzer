from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pw_pos5_model as m


def audit_csv(csv_path: str | Path) -> dict:
    path = Path(csv_path)
    unknown_chars: list[dict] = []
    short_passwords: list[dict] = []
    lane_crossings: list[dict] = []
    term_rows: list[dict] = []

    import csv

    with open(path, encoding="utf-8-sig", newline="") as f:
        for i, raw_r in enumerate(csv.DictReader(f)):
            raw_pw = (raw_r.get("password") or "").strip().translate(m.TRAN)
            if len(raw_pw) < 8:
                short_passwords.append({"line": i + 2, "pw": raw_pw, "len": len(raw_pw)})

    rows = m.load_rows(path)
    blocks = m.group_blocks(rows)

    for r in rows:
        pw = r["pw"]

        for pos_idx, field in ((4, "p4"), (5, "p5"), (6, "p6")):
            ch = pw[pos_idx]
            lane, _ = m.lane_rank(ch)
            if lane == "?":
                unknown_chars.append({
                    "line": r["line"],
                    "pos": pos_idx,
                    "field": field,
                    "char": ch,
                    "pw": pw,
                })
        if r["l5"] == "T":
            term_rows.append({"line": r["line"], "p5": r["p5"], "pw": pw})

    for b_idx, blk in enumerate(blocks):
        rs = blk["rows"]
        for k in range(1, len(rs)):
            prev, cur = rs[k - 1], rs[k]
            if (
                prev["l5"] in ("I", "K")
                and cur["l5"] in ("I", "K")
                and prev["l5"] != cur["l5"]
            ):
                lane_crossings.append({
                    "line": cur["line"],
                    "b_idx": b_idx,
                    "p4": blk["p4"],
                    "prev_lane": prev["l5"],
                    "cur_lane": cur["l5"],
                    "prev_p5": prev["p5"],
                    "cur_p5": cur["p5"],
                    "pw": cur["pw"],
                })

    has_issues = bool(unknown_chars or short_passwords or lane_crossings)
    return {
        "ok": not has_issues,
        "rows_total": len(rows),
        "blocks_total": len(blocks),
        "unknown_chars": unknown_chars,
        "short_passwords": short_passwords,
        "lane_crossings": lane_crossings,
        "term_rows_count": len(term_rows),
    }


def build_report(csv_path: Path, strict_blocks: bool, audit: dict | None = None) -> dict:
    res = m.validate_csv(csv_path)
    rows = m.load_rows(csv_path)
    blocks = m.group_blocks(rows)
    by_line = {r["line"]: r for r in rows}
    line_to_block = {}
    for b_idx, blk in enumerate(blocks):
        for r in blk["rows"]:
            line_to_block[r["line"]] = (b_idx, blk["p4"])

    mismatches_detail = []
    for b_idx, line, act_r5, pred_r5, rule in res["mismatches"]:
        r = by_line.get(line, {})
        lane = r.get("l5", "?")
        mismatches_detail.append({
            "b_idx": b_idx,
            "line": line,
            "p4": r.get("p4", ""),
            "pw": r.get("pw", ""),
            "lane": lane,
            "act_r5": act_r5,
            "pred_r5": pred_r5,
            "act_p5": m.rank_to_char(lane, act_r5) if lane in ("I", "K") else r.get("p5", ""),
            "pred_p5": m.rank_to_char(lane, pred_r5) if lane in ("I", "K") else "",
            "rule": rule,
        })

    # validate_csv は act_sum == pred_sum で exact_blocks を数えるため差分ブロックを抽出
    block_diffs = []
    for b_idx, blk in enumerate(blocks):
        rs = blk["rows"]
        n = len(rs)
        state = m.Pos5State(prev_reentry=False)
        act_sum = 0
        pred_sum = 0
        for k in range(1, n):
            prev, cur = rs[k - 1], rs[k]
            if prev["l5"] != cur["l5"] or prev["r5"] is None or cur["r5"] is None:
                state.prev_reentry = False
                continue
            pred_r5, _, _ = m.predict_next_rank(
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
            act_sum += cur["r5"] - prev["r5"]
            pred_sum += pred_r5 - prev["r5"]
        if act_sum != pred_sum:
            block_diffs.append({
                "b_idx": b_idx,
                "p4": blk["p4"],
                "act_sum": act_sum,
                "pred_sum": pred_sum,
                "diff": pred_sum - act_sum,
            })

    rows_ok = res["exact_rows"] == res["eval_rows"] and not mismatches_detail
    blocks_ok = (not strict_blocks) or (res["exact_blocks"] == res["blocks_total"] and not block_diffs)

    report = {
        "ok": rows_ok and blocks_ok,
        "csv": str(csv_path),
        "strict_blocks": strict_blocks,
        "blocks_total": res["blocks_total"],
        "exact_blocks": res["exact_blocks"],
        "eval_rows": res["eval_rows"],
        "exact_rows": res["exact_rows"],
        "rule_counts": res["rule_counts"],
        "mismatches": mismatches_detail,
        "block_diffs": block_diffs,
        "line_to_block_count": len(line_to_block),
    }
    if audit is not None:
        report["audit"] = audit
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CI checker for passwords.csv pos5 model")
    parser.add_argument("csv_path", nargs="?", default="passwords.csv")
    parser.add_argument("--strict-blocks", action="store_true")
    parser.add_argument("--audit-chars", action="store_true", help="Pre-audit unknown chars and lane crossings")
    parser.add_argument("--strict-audit", action="store_true", help="Fail CI if pre-audit detects issues")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args(argv)

    csv_path = Path(args.csv_path)
    if not csv_path.is_file():
        print(f"[ERROR] CSV not found: {csv_path}", file=sys.stderr)
        return 2

    run_audit = args.audit_chars or args.strict_audit
    audit = audit_csv(csv_path) if run_audit else None

    if not args.json and audit is not None:
        status = "OK" if audit["ok"] else "WARN"
        print(
            f"[AUDIT:{status}] unknown={len(audit['unknown_chars'])} "
            f"short={len(audit['short_passwords'])} "
            f"crossings={len(audit['lane_crossings'])} "
            f"term_p5={audit['term_rows_count']}"
        )
        for u in audit["unknown_chars"][:10]:
            print(f"  UNKNOWN line={u['line']} pos={u['pos']}({u['field']}) ch={u['char']!r} pw={u['pw']}")
        for c in audit["lane_crossings"][:10]:
            print(
                f"  CROSS   line={c['line']} b#{c['b_idx']} p4={c['p4']} "
                f"{c['prev_lane']}({c['prev_p5']})->{c['cur_lane']}({c['cur_p5']}) pw={c['pw']}"
            )

    if args.strict_audit and audit is not None and not audit["ok"]:
        if args.json:
            report = build_report(csv_path, args.strict_blocks, audit=audit)
            report["ok"] = False
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"[FAIL] {csv_path} (strict-audit)")
        return 1

    report = build_report(csv_path, args.strict_blocks, audit=audit)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        tag = "[PASS]" if report["ok"] else "[FAIL]"
        print(f"{tag} {csv_path}")
        print(f"  rows  : {report['exact_rows']}/{report['eval_rows']} (mismatches={len(report['mismatches'])})")
        print(f"  blocks: {report['exact_blocks']}/{report['blocks_total']} (diff_blocks={len(report['block_diffs'])})")
        print(f"  rules : {report['rule_counts']}")
        for m_item in report["mismatches"][:20]:
            print(
                f"  ! line {m_item['line']} b#{m_item['b_idx']} p4={m_item['p4']} "
                f"act={m_item['act_p5']}({m_item['act_r5']}) pred={m_item['pred_p5']}({m_item['pred_r5']}) rule={m_item['rule']}"
            )

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

