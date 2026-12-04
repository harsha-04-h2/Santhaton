param(
    [string]$ResearchPython = "",
    [string]$ClassifierPython = "",
    [string]$ModelDirectory = ""
)
$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
$ResearchRoot = Join-Path $ProjectRoot "veritas-research"

function Resolve-Python([string]$Requested, [string]$VenvPath) {
    if ($Requested) { return $Requested }
    if (Test-Path $VenvPath) { return $VenvPath }
    return (Get-Command python -ErrorAction Stop).Source
}

$ResearchPython = Resolve-Python $ResearchPython (Join-Path $ResearchRoot ".venv\Scripts\python.exe")
$ClassifierPython = Resolve-Python $ClassifierPython (Join-Path $ProjectRoot ".venv-classifier\Scripts\python.exe")
if (-not $ModelDirectory) {
    $ModelDirectory = Join-Path (Split-Path $ProjectRoot -Parent) "veritas-ml\models\veritas-distilbert"
}
$env:VERITAS_MODEL_DIR = $ModelDirectory
if (-not $env:VERITAS_CLASSIFIER_DEVICE) { $env:VERITAS_CLASSIFIER_DEVICE = "cpu" }

function Test-Api([string]$Url) {
    try { return Invoke-RestMethod -Uri $Url -TimeoutSec 3 }
    catch { return $null }
}
function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect("127.0.0.1", $Port); return $true }
    catch { return $false }
    finally { $client.Dispose() }
}

Write-Host "Checking LM Studio on port 1234..."
if (Test-Api "http://127.0.0.1:1234/v1/models") {
    Write-Host "LM Studio is reachable."
} else {
    Write-Warning "LM Studio is unavailable. Start its local server and load qwen2.5-coder-7b-instruct."
}

& $ResearchPython -c "import fastapi, uvicorn, openai, httpx, pydantic_settings, cv2, PIL, trafilatura"
if ($LASTEXITCODE -ne 0) {
    throw "Research dependencies missing. Install veritas-research/requirements.txt using the research interpreter."
}

if (Test-Port 8001) {
    $existing = Test-Api "http://127.0.0.1:8001/health"
    if ($existing -and $existing.model -eq "veritas-distilbert" -and $existing.ready) {
        Write-Host "VERITAS classifier already running."
    } else { Write-Warning "Port 8001 is occupied or classifier not ready; leaving other process untouched." }
} elseif (-not (Test-Path (Join-Path $ModelDirectory "model.safetensors"))) {
    Write-Warning "Missing model weights; clone veritas-ml and run git lfs pull. Research will continue without classifier."
} else {
    $WeightSize = (Get-Item (Join-Path $ModelDirectory "model.safetensors")).Length
    if ($WeightSize -lt 1000000) {
        Write-Warning "Model file is a Git LFS pointer. Run git lfs pull. Skipping classifier."
    } else {
        & $ClassifierPython -c "import torch, transformers, fastapi, uvicorn; print('Classifier dependencies OK')"
        if ($LASTEXITCODE -eq 0) {
            Start-Process -FilePath $ClassifierPython -ArgumentList @("-m", "uvicorn", "classifier.app:app", "--host", "127.0.0.1", "--port", "8001") -WorkingDirectory $ProjectRoot | Out-Null
            for ($i = 0; $i -lt 20; $i++) {
                $ready = Test-Api "http://127.0.0.1:8001/health"
                if ($ready -and $ready.ready) { break }
                Start-Sleep -Milliseconds 500
            }
            if ($ready -and $ready.ready) { Write-Host "DistilBERT ready." }
            else { Write-Warning "Classifier not ready yet. Check its window; research will continue." }
        } else {
            Write-Warning "Classifier runtime unavailable (including possible Windows application-control block). Use an approved Linux runtime; do not change Windows security settings."
        }
    }
}

if (Test-Port 8000) {
    $existing = Test-Api "http://127.0.0.1:8000/health"
    if ($existing -and $existing.service -eq "veritas-research") { Write-Host "Research backend already running." }
    else { Write-Warning "Port 8000 is occupied; no unrelated process was stopped." }
} else {
    Start-Process -FilePath $ResearchPython -ArgumentList @("-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $ResearchRoot | Out-Null
}

Write-Host "Classifier docs: http://127.0.0.1:8001/docs"
Write-Host "Research docs:   http://127.0.0.1:8000/docs"
Write-Host "Frontend:        http://localhost:3000 (run pnpm dev:static inside frontend)"
