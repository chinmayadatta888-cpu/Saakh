# Step 1 live commands (PowerShell)

Do these only after reviewing `docs/privacy_terms_check.md` and rechecking
provider rates. Use invented sample data only. Never use a founder's voice
recording or business details.

## 1. Make the synthetic clip locally

Create a fictional spoken test sentence as a WAV at
`D:\saakh\samples\synthetic\latency.wav`, at most 30 seconds. Windows' built-in
speech synthesizer can create it locally, so no text is sent to a provider:

```powershell
Set-Location D:\saakh
New-Item -ItemType Directory -Force samples\synthetic | Out-Null
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SetOutputToWaveFile((Join-Path (Get-Location) 'samples\synthetic\latency.wav'))
$synth.Speak('Today I bought 5 kilograms of rice for 250 rupees, sold 20 meal plates for 60 rupees each, and one customer owes 300 rupees.')
$synth.Dispose()
```

This uses made-up business facts. If Windows has no installed speech voice,
make a short fictional clip with an offline synthetic voice and save it at the
same path.

## 2. Run five end-to-end latency turns

Read the Sarvam key without displaying it, run the one clip five times, then
remove the key from the process environment:

```powershell
Set-Location D:\saakh
$env:PYTHON_DOTENV_DISABLED = '1'
$env:RUN_LIVE = '1'
$secureSarvamKey = Read-Host 'SARVAM_API_KEY' -AsSecureString
$env:SARVAM_API_KEY = [System.Net.NetworkCredential]::new('', $secureSarvamKey).Password
try {
  .\venv\Scripts\python.exe -m scripts.measure_latency --audio samples\synthetic\latency.wav --n 5 --language en-IN --mode codemix
} finally {
  Remove-Item Env:SARVAM_API_KEY -ErrorAction SilentlyContinue
  Remove-Item Env:RUN_LIVE -ErrorAction SilentlyContinue
  Remove-Item Env:PYTHON_DOTENV_DISABLED -ErrorAction SilentlyContinue
  Remove-Variable secureSarvamKey -ErrorAction SilentlyContinue
}
```

The script refuses audio outside `samples\synthetic`, refuses clips over 30
seconds, disables `.env` loading, and stops before its ₹9.50 estimated-spend
guard.

## 3. Run the capped model bake-off

Recheck the price and model rows in `scripts\bakeoff_config.json`. If either
provider price or the conservative USD-to-INR assumption changed, update the
file before running. Fill the account-tier check in `docs\privacy_terms_check.md`.
If Gemini confirms this key is on the free tier, set `gemini_account_tier` to
`free` in the config. The report will then show ₹0 for Gemini while the spend
guard still reserves the paid-rate upper bound. Otherwise leave it `unverified`
or set it to `paid`. Then supply each key only to this PowerShell process:

```powershell
Set-Location D:\saakh
$env:PYTHON_DOTENV_DISABLED = '1'
$env:RUN_LIVE = '1'
$secureSarvamKey = Read-Host 'SARVAM_API_KEY' -AsSecureString
$secureGeminiKey = Read-Host 'GEMINI_API_KEY' -AsSecureString
$env:SARVAM_API_KEY = [System.Net.NetworkCredential]::new('', $secureSarvamKey).Password
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $secureGeminiKey).Password
try {
  .\venv\Scripts\python.exe -m scripts.run_bakeoff --run-live --rates-verified
} finally {
  Remove-Item Env:SARVAM_API_KEY -ErrorAction SilentlyContinue
  Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
  Remove-Item Env:RUN_LIVE -ErrorAction SilentlyContinue
  Remove-Item Env:PYTHON_DOTENV_DISABLED -ErrorAction SilentlyContinue
  Remove-Variable secureSarvamKey, secureGeminiKey -ErrorAction SilentlyContinue
}
```

The bake-off contains eight synthetic AdvicePacket prompts and six synthetic
tool-call probes per model. Its paid-rate reserve stops at ₹18, below the ₹20
task cap. Raw run files stay in the git-ignored `runs\` folder.
