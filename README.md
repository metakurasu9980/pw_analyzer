# pw_analyzer

`passwords.csv` の `pos5` 生成モデル検証と GitHub Actions CI を管理する最小構成リポジトリです。

## 必須ファイル構成

| ファイル | 役割 |
| --- | --- |
| `.github/workflows/pos5-ci.yml` | PR / 手動実行用CI（自己検証・テスト・監査・ステップサマリー・アーティファクト出力） |
| `passwords.csv` | 元データ |
| `pos5_model_data.json` | レーン定義（I / K）・`reentry_target_rank` 外部データ |
| `pw_pos5_model.py` | モデル本体（`load_model_data()` / `validate_csv()` / `generate_pos5_seq()`） |
| `check_pos5_ci.py` | 事前監査（`audit_csv()`）・統合チェック・JSONレポート出力 |
| `test_pw_pos5_model.py` | 回帰テスト（5テスト） |
| `verify_pos5_workflow.ps1` | ローカル用ワークフロー統合チェッカ |

## ローカル検証コマンド（PowerShell）

`pw_analyzer` フォルダで実行します。

~~~powershell
.\verify_pos5_workflow.ps1 -WorkflowPath .\.github\workflows\pos5-ci.yml
py -m unittest -v test_pw_pos5_model.py
py .\check_pos5_ci.py .\passwords.csv --strict-blocks --strict-audit --no-color
"EXIT_CODE=$LASTEXITCODE"
~~~

## CI 運用手順（新規ブロック追記時）

1. **失敗箇所を切り分ける**
   * GitHub Actions の Step Summary または Artifact `pos5-ci-report`（`pos5_report.json`）を確認します。
   * `audit.ok == false` の場合（`unknown_chars` / `short_passwords` / `lane_crossings`）は、先に `passwords.csv` 側の異常を修正します。
2. **`reentry_target_rank` を更新する**
   * `audit.ok == true` で `mismatches` のみ出ている場合、該当 `line` と実測ランク `act_r5` を `pos5_model_data.json` の `reentry_target_rank` に反映します。
   * `test_external_json_schema` は `validate_csv()` の `rule_counts["reentry"]` と連動しているため、件数の固定値書き換えは不要です。
3. **再検証して PR を出す**
   * 上記のローカル検証3コマンドがすべて `EXIT_CODE=0` であることを確認します。
   * 一時生成物（`pos5_report.json`、`__pycache__/`、`_patch_*.py` など）を含めずにコミットします。
     
  ## pos5 モデルの検証結果と限界（メモ）

- 対象: `passwords.csv`（全497行 / 61ブロック / 評価対象420遷移）
- 結果: `check_pos5_ci.py` 合格（`420/420` 行、`61/61` ブロック、`mismatches=0`）、`generate_pos5_seq` 再現性 `61/61`
- 差分内訳（497 → 420）: ブロック先頭行 61行 + `T` レーン `r5=None` 16行 = 77行除外
- 判明した境界:
  - 本モデルは `pos5` 遷移の回帰・整合チェック用であり、新規パスワード生成器ではない
  - 実機では既存エントリは受理される一方、モデル予測ベースの差し替え文字列は不成立
  - 原因はチェックサム未復元、`p6`/`tail` 側の制約、および文字位置置換時の構造破壊（過去の `[:4] + p + [5:]` 誤爆など）
    ## 注意事項と運用ルール

- **用途の限定**: `pw_pos5_model.py` および `check_pos5_ci.py` は既存データの `pos5` 遷移整合を監査する CI/解析ツールです。未検証文字列を実機へ入力する目的では使用しないでください。
- **候補テストの隔離**: 差し替え実験や新規行の挙動確認は `passwords.csv` を直接編集せず、一時 CSV（検証後は削除）で行ってください。
- **追記・更新時の確認**: `passwords.csv` を更新した際は、`check_pos5_ci.py --strict-blocks --strict-audit --no-color` と `git status -s` で差分と作業ツリーのクリーンさを確認してから PR を作成してください。
@'

## pos5 検証結果と差分内訳（解析メモ）

- **対象データ**: `passwords.csv`（全497行 / 61ブロック）
- **監査対象（`eval_rows`）**: 420行（差分 **77行** の内訳）
  - ブロック先頭行（`k = 0`、比較元 `prev` なし）: **61行**（`497 - 61 = 436`）
  - 終端レーン `T` の `r5 = None` 行: **16行**（`I: 0`, `K: 0`, `T: 16` → `436 - 16 = 420`）
- **検証結果**: `61/61` ブロック一致、`420/420` 遷移一致、`mismatches = 0`
  - ルール内訳: `base: 403`, `reentry: 12`, `post_reentry_push30: 3`, `post_reentry_hold_bu: 1`, `end30_clamp: 1`
- **位置づけ**: `pw_pos5_model.py` は `pos5` 遷移の整合・回帰確認用であり、チェックサムや他桁の仕様を網羅する新規パスワード生成器ではない
'@ | Add-Content -Path .\README.md -Encoding utf8
