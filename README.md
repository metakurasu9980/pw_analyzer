# pw_analyzer

`passwords.csv` の `pos5` 生成モデル検証と GitHub Actions CI を管理する最小構成リポジトリです。

## 必須ファイル構成

| ファイル | 役割 |
| :--- | :--- |
| `.github/workflows/pos5-ci.yml` | PR / 手動実行用 CI（自己検証・テスト・厳格監査・Step Summary・Artifact 出力） |
| `passwords.csv` | 検証対象の元データ |
| `pos5_model_data.json` | レーン定義（`I` / `K`）・`reentry_target_rank` 外部データ |
| `pw_pos5_model.py` | モデル本体（`load_model_data()` / `validate_csv()` / `generate_pos5_seq()`） |
| `check_pos5_ci.py` | 事前監査（`audit_csv()`）・整合チェック・JSON レポート出力 |
| `test_pw_pos5_model.py` | 単体・回帰テスト（5テスト） |
| `verify_pos5_workflow.ps1` | ローカル用ワークフロー整合チェッカー |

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
