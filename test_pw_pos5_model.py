from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import check_pos5_ci as ci
import pw_pos5_model as m

BASE_DIR = Path(__file__).resolve().parent
DATA_JSON = BASE_DIR / "pos5_model_data.json"
CSV_PATH = BASE_DIR / "passwords.csv"


class TestPwPos5Model(unittest.TestCase):
    def test_external_json_schema(self) -> None:
        self.assertTrue(DATA_JSON.is_file(), f"Missing {DATA_JSON}")
        payload = json.loads(DATA_JSON.read_text(encoding="utf-8-sig"))
        self.assertEqual(len(payload["lanes"]["I"]), 31)
        self.assertEqual(len(payload["lanes"]["K"]), 31)
        reentry_raw = payload["reentry_target_rank"]
        reentry = {int(k): int(v) for k, v in reentry_raw.items()}
        res = m.validate_csv(CSV_PATH)
        self.assertEqual(len(reentry), res["rule_counts"]["reentry"])
        self.assertEqual(m.LANE_I_SEQ, list(payload["lanes"]["I"]))
        self.assertEqual(m.LANE_K_SEQ, list(payload["lanes"]["K"]))
        self.assertEqual(
            m.REENTRY_TARGET_RANK,
            {int(k): int(v) for k, v in payload["reentry_target_rank"].items()},
        )

    def test_load_model_data_rejects_invalid_json(self) -> None:
        base = json.loads(DATA_JSON.read_text(encoding="utf-8-sig"))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1. レーン内重複
            dup_payload = json.loads(json.dumps(base))
            lane_i = dup_payload["lanes"]["I"]
            dup_payload["lanes"]["I"] = lane_i[0] + lane_i[0] + lane_i[2:]
            p_dup = tmp_path / "dup.json"
            p_dup.write_text(json.dumps(dup_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_dup)

            # 2. レーン間（IとK）の交差重複
            cross_payload = json.loads(json.dumps(base))
            cross_payload["lanes"]["K"] = cross_payload["lanes"]["I"][0] + cross_payload["lanes"]["K"][1:]
            p_cross = tmp_path / "cross.json"
            p_cross.write_text(json.dumps(cross_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_cross)

            # 3. TERM 文字との衝突
            term_payload = json.loads(json.dumps(base))
            term_payload["lanes"]["I"] = "ア" + term_payload["lanes"]["I"][1:]
            p_term = tmp_path / "term.json"
            p_term.write_text(json.dumps(term_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_term)

            # 4. ランク範囲外（31）
            hi_payload = json.loads(json.dumps(base))
            hi_payload["reentry_target_rank"]["236"] = 31
            p_hi = tmp_path / "hi.json"
            p_hi.write_text(json.dumps(hi_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_hi)

            # 5. ランク範囲外（負数）
            lo_payload = json.loads(json.dumps(base))
            lo_payload["reentry_target_rank"]["236"] = -1
            p_lo = tmp_path / "lo.json"
            p_lo.write_text(json.dumps(lo_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_lo)

            # 6. bool 混入
            bool_payload = json.loads(json.dumps(base))
            bool_payload["reentry_target_rank"]["236"] = True
            p_bool = tmp_path / "bool.json"
            p_bool.write_text(json.dumps(bool_payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                m.load_model_data(p_bool)

    def test_validate_csv_exact_100_percent(self) -> None:
        res = m.validate_csv(CSV_PATH)
        self.assertEqual(res["eval_rows"], 420)
        self.assertEqual(res["exact_rows"], 420)
        self.assertEqual(res["blocks_total"], 61)
        self.assertEqual(res["exact_blocks"], 61)
        self.assertEqual(res["mismatches"], [])
        self.assertEqual(
            res["rule_counts"],
            {
                "base": 403,
                "reentry": 12,
                "post_reentry_push30": 3,
                "post_reentry_hold_bu": 1,
                "end30_clamp": 1,
            },
        )

    def test_generate_pos5_seq_481_of_481(self) -> None:
        rows = m.load_rows(CSV_PATH)
        blocks = m.group_blocks(rows)

        total = 0
        exact = 0
        mismatches = []

        for b_idx, blk in enumerate(blocks):
            rs = blk["rows"]
            entries = [
                {"p6": r["p6"], "tail": r["tail"], "line": r["line"], "p5": r["p5"]}
                for r in rs
            ]
            gen_seq = m.generate_pos5_seq(
                entries,
                b_idx=b_idx,
                start_p5=rs[0]["p5"],
                lane=rs[0]["l5"],
            )
            self.assertEqual(len(gen_seq), len(rs))
            for r, g in zip(rs, gen_seq):
                if r["l5"] in ("I", "K"):
                    total += 1
                    if r["p5"] == g:
                        exact += 1
                    else:
                        mismatches.append((b_idx, r["line"], r["p5"], g))

        self.assertEqual(total, 481)
        self.assertEqual(exact, 481)
        self.assertEqual(mismatches, [])

    def test_audit_csv_detects_anomalies(self) -> None:
        # 正常系
        ok_audit = ci.audit_csv(CSV_PATH)
        self.assertTrue(ok_audit["ok"])
        self.assertEqual(ok_audit["unknown_chars"], [])
        self.assertEqual(ok_audit["short_passwords"], [])
        self.assertEqual(ok_audit["lane_crossings"], [])
        self.assertEqual(ok_audit["term_rows_count"], 16)

        # 異常系（未知文字・レーン交差・8文字未満）
        lane_i_ch = m.LANE_I_SEQ[0]
        lane_k_ch = m.LANE_K_SEQ[0]
        sample_csv = "\n".join([
            "password,label",
            f"28セメア{lane_i_ch}ハ8,A",
            f"28セメア{lane_k_ch}ハ8,B",
            "28セメア？ハ8,C",
            "28セメア,D",
        ]) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            p_csv = Path(tmp) / "bad.csv"
            p_csv.write_text(sample_csv, encoding="utf-8")
            bad_audit = ci.audit_csv(p_csv)

        self.assertFalse(bad_audit["ok"])
        self.assertEqual(len(bad_audit["unknown_chars"]), 1)
        self.assertEqual(bad_audit["unknown_chars"][0]["char"], "？")
        self.assertEqual(bad_audit["unknown_chars"][0]["field"], "p5")

        self.assertEqual(len(bad_audit["lane_crossings"]), 1)
        self.assertEqual(bad_audit["lane_crossings"][0]["prev_lane"], "I")
        self.assertEqual(bad_audit["lane_crossings"][0]["cur_lane"], "K")

        self.assertEqual(len(bad_audit["short_passwords"]), 1)
        self.assertEqual(bad_audit["short_passwords"][0]["line"], 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)


