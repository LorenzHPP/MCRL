# Sample whole-machine utilization alongside the decision counter, without opening the game bridge.
[CmdletBinding()]
param([Parameter(Mandatory)] [string] $Run, [int] $IntervalSeconds = 10, [int] $TrainerPid = 0)
$ErrorActionPreference = 'Stop'
$directory = [IO.Path]::GetFullPath($Run)
while (!(Test-Path -LiteralPath $directory)) {
    if (!$TrainerPid -or !(Get-Process -Id $TrainerPid -ErrorAction SilentlyContinue)) { return }
    Start-Sleep -Seconds 1
}
$output = Join-Path $directory 'hardware.jsonl'
$live = Join-Path $directory 'live.json'
while (!(Test-Path -LiteralPath (Join-Path $directory 'export.zip'))) {
    if ($TrainerPid -and !(Get-Process -Id $TrainerPid -ErrorAction SilentlyContinue)) { break }
    $snapshot = if (Test-Path -LiteralPath $live) { Get-Content -Raw -LiteralPath $live | ConvertFrom-Json }
    $processor = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'"
    $gpu = & nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits
    $metrics = [ordered]@{
        utc = [DateTime]::UtcNow.ToString('o')
        decisions = $snapshot.decisions
        cpu_percent = $processor.PercentProcessorTime
        gpu_percent = $null
        gpu_memory_mib = $null
    }
    if ($LASTEXITCODE -eq 0 -and $gpu -match '^\s*(\d+)\s*,\s*(\d+)\s*$') {
        $metrics.gpu_percent = [int]$Matches[1]
        $metrics.gpu_memory_mib = [int]$Matches[2]
    }
    $metrics | ConvertTo-Json -Compress | Add-Content -LiteralPath $output -Encoding utf8
    Start-Sleep -Seconds $IntervalSeconds
}
