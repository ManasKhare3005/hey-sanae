# Her expressive voice (tts.engine: qwen) runs in its own venv, .venv-voice: PyTorch with CUDA 12.8
# (RTX 50 cards need it) + faster-qwen3-tts. Kept apart from .venv so Sanae itself stays light.
# Then: .venv-voice\Scripts\python scripts\make_voice.py   (records her acted clips once, ~2 min)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { throw "uv is needed (winget install astral-sh.uv)" }

if (-not (Test-Path .venv-voice\Scripts\python.exe)) { & $uv venv --python 3.12 .venv-voice }
$py = ".venv-voice\Scripts\python.exe"
& $uv pip install --python $py "torch==2.11.0" "torchaudio==2.11.0" --index-url https://download.pytorch.org/whl/cu128
# Versions checked together on 2026-12-09: newer transformers broke the speech tokenizer, and
# scikit-learn 1.10's DLLs were held back by Windows Smart App Control.
& $uv pip install --python $py "faster-qwen3-tts==0.5.4" "transformers==5.15.1" "scikit-learn==1.9.1" soundfile

# Smart App Control checks each new DLL the first time it loads (one failed import per DLL, then fine)
for ($i = 1; $i -le 30; $i++) {
    $out = & $py -c "from faster_qwen3_tts import FasterQwen3TTS; import torch; print('ok', torch.cuda.is_available())" 2>&1 | Select-Object -Last 1
    if ("$out" -like "ok*") { Write-Host "voice venv ready: $out"; break }
}
