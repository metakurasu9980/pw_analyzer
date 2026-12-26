[CmdletBinding()]
param(
    [string]$WorkflowPath = ".\.github\workflows\pos5-ci.yml"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$failures = New-Object System.Collections.Generic.List[string]
$warnings = New-Object System.Collections.Generic.List[string]

if (-not (Test-Path -LiteralPath $WorkflowPath -PathType Leaf)) {
    Write-Error "[FAIL] Workflow file not found: $WorkflowPath"
    exit 2
}

$resolvedWorkflow = (Resolve-Path -LiteralPath $WorkflowPath).Path
$raw = Get-Content -LiteralPath $resolvedWorkflow -Raw -Encoding utf8
$lines = $raw -split "\r?\n"

function Test-TopKey {
    param([string]$Key)
    if ($raw -notmatch "(?m)^$([regex]::Escape($Key)):") {
        $failures.Add("Missing top-level key: '$Key'")
    }
}

# 1. 必須トップレベルキー
foreach ($k in @("name", "on", "jobs")) {
    Test-TopKey -Key $k
}

# 2. ジョブ基本キー
if ($raw -notmatch "(?m)^\s+runs-on:\s*\S+") {
    $failures.Add("Missing 'runs-on' in job definition")
}
if ($raw -notmatch "(?m)^\s+steps:\s*$") {
    $failures.Add("Missing 'steps:' in job definition")
}

# 3. 必須テスト・CIコマンド
if ($raw -notmatch "test_pw_pos5_model\.py") {
    $failures.Add("Missing 'test_pw_pos5_model.py' execution in workflow")
}
if ($raw -notmatch "check_pos5_ci\.py\s+passwords\.csv") {
    $failures.Add("Missing 'check_pos5_ci.py passwords.csv' execution in workflow")
}

# 4. working-directory と artifact path の抽出・整合チェック
$workDir = ""
if ($raw -match "(?m)^\s*working-directory:\s*(.+?)\s*$") {
    $workDir = $Matches[1].Trim().Trim('"').Trim("'")
}

$artifactPath = ""
if ($raw -match "(?m)^\s*path:\s*(.+?)\s*$") {
    $artifactPath = $Matches[1].Trim().Trim('"').Trim("'")
}

if ([string]::IsNullOrWhiteSpace($workDir)) {
    $warnings.Add("No 'working-directory' found; commands run at repository root.")
}

if ([string]::IsNullOrWhiteSpace($artifactPath)) {
    $failures.Add("Missing artifact 'path:' in upload-artifact step")
} else {
    $normalizedWorkDir = $workDir.Trim("./").Trim("/")
    $normalizedArtifact = $artifactPath.Trim("./").Trim("/")

    if (-not [string]::IsNullOrWhiteSpace($normalizedWorkDir)) {
        $expectedPrefix = "$normalizedWorkDir/"
        if (-not $normalizedArtifact.StartsWith($expectedPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            $failures.Add(
                "Artifact path mismatch: working-directory='$workDir' but artifact path='$artifactPath' (expected prefix '$expectedPrefix')"
            )
        }
    } else {
        if ($normalizedArtifact -match "/") {
            $warnings.Add(
                "working-directory is root, but artifact path has subdirectory '$artifactPath'"
            )
        }
    }
}

# 5. 実ファイル存在チェック（ワークフローの親階層から repo root を推定）
$workflowDir = Split-Path -Parent $resolvedWorkflow
$repoRoot = Split-Path -Parent (Split-Path -Parent $workflowDir)

if (-not [string]::IsNullOrWhiteSpace($workDir)) {
    $effectiveDir = Join-Path $repoRoot ($workDir -replace "/", "\")
} else {
    $effectiveDir = $repoRoot
}

foreach ($requiredFile in @("pw_pos5_model.py", "pos5_model_data.json", "check_pos5_ci.py", "test_pw_pos5_model.py", "passwords.csv")) {
    $candidate = Join-Path $effectiveDir $requiredFile
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $warnings.Add("Expected file not found under effective working dir ($effectiveDir): $requiredFile")
    }
}

# 6. Step Summary ステップ有無
if ($raw -notmatch "GITHUB_STEP_SUMMARY") {
    $warnings.Add("GITHUB_STEP_SUMMARY step not found")
}

Write-Host "Workflow : $resolvedWorkflow"
Write-Host "work-dir : $(if ($workDir) { $workDir } else { '<root>' })"
Write-Host "artifact : $(if ($artifactPath) { $artifactPath } else { '<missing>' })"
Write-Host "lines    : $($lines.Count)"

foreach ($w in $warnings) {
    Write-Warning "[WARN] $w"
}

if ($failures.Count -gt 0) {
    foreach ($f in $failures) {
        Write-Host "[FAIL] $f" -ForegroundColor Red
    }
    exit 1
}

Write-Host "[PASS] pos5-ci.yml workflow checks succeeded" -ForegroundColor Green
exit 0
