param(
    [Parameter(Position = 0)]
    [ValidateSet("inspect", "run", "gate", "freeze", "status")]
    [string]$Action = "status",
    [ValidateSet("focused", "task", "candidate")]
    [string]$Level = "candidate",
    [string]$Report = "workbench/runs/latest-verification-report.json",
    [string]$Output = ""
)

$ErrorActionPreference = "Stop"
$Arguments = @(
    ".\.claude\kernel\harness\harness.py",
    $Action,
    "--level", $Level,
    "--report", $Report
)
if ($Output) {
    $Arguments += @("--output", $Output)
}
& python @Arguments
exit $LASTEXITCODE
