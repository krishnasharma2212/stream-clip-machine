# One-time setup on a new Windows machine. Run in PowerShell from this folder:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1          (add -Gpu on an NVIDIA machine for faster captions)
# Safe to run again: it only installs what's missing.
param([switch]$Gpu)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

Step "System tools (winget)"
$need = @(
  @{ cmd = "python"; id = "Python.Python.3.13" },
  @{ cmd = "node";   id = "OpenJS.NodeJS.LTS" },
  @{ cmd = "ffmpeg"; id = "Gyan.FFmpeg" },
  @{ cmd = "git";    id = "Git.Git" },
  @{ cmd = "deno";   id = "DenoLand.Deno" }      # yt-dlp needs a JS runtime for YouTube (2026)
)
foreach ($n in $need) {
  if (Have $n.cmd) { Write-Host "  ok  $($n.cmd)" }
  else { Write-Host "  installing $($n.id)"; winget install --id $n.id -e --accept-source-agreements --accept-package-agreements }
}
if (-not (Have "uv")) { Write-Host "  installing uv"; winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements }
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

Step "Claude Code"
if (-not (Have "claude")) { npm install -g @anthropic-ai/claude-code }
Write-Host "  sign in once (opens a browser): claude   then type /exit"

Step "Python environment (.venv)"
if (-not (Test-Path ".venv\Scripts\python.exe")) { uv venv --python 3.13 .venv }
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
if ($Gpu) { uv pip install --python .venv\Scripts\python.exe nvidia-cublas-cu12 nvidia-cudnn-cu12 }

Step "Node packages (Playwright MCP, Vercel Blob)"
npm ci --no-audit --no-fund

Step "Narrator voice model (Kokoro, ~350 MB)"
New-Item -ItemType Directory -Force models | Out-Null
$base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
foreach ($f in "kokoro-v1.0.onnx", "voices-v1.0.bin") {
  if (-not (Test-Path "models\$f")) { Write-Host "  downloading $f"; Invoke-WebRequest "$base/$f" -OutFile "models\$f" }
  else { Write-Host "  ok  $f" }
}

Step "Whisper caption model (downloads on first use, ~500 MB)"
.\.venv\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8'); print('  ok  whisper small')"

Step "Settings"
if (-not (Test-Path ".env")) { Copy-Item .env.example .env; Write-Host "  created .env: fill it in (see SETUP.md)" -ForegroundColor Yellow }
else { Write-Host "  ok  .env exists" }

Step "Power: never sleep on AC power (24/7 machine)"
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
Write-Host "  done (screen may still turn off; that's fine)"

Write-Host "`nNext: fill .env, sign in to Claude Code, then:  .\gta.cmd doctor   and   .\gta.cmd task install" -ForegroundColor Green
