# YatBot otomatik guncelleme: GitHub'daki son surumu indirir.
# .env, fiyatbot.db, .venv ve baslatici .bat dosyalarina dokunmaz.
# Kapatmak icin .env dosyasina: OTOMATIK_GUNCELLE=0
$ErrorActionPreference = "Stop"
$repo = "eienuac/YatBot"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir
if ((Test-Path .env) -and (Select-String -Path .env -Pattern '^\s*OTOMATIK_GUNCELLE\s*=\s*0' -Quiet)) {
    Write-Host "Otomatik guncelleme kapali (.env: OTOMATIK_GUNCELLE=0)."
    exit 0
}
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    # onbellekten eski cevap gelmesin (adrese zaman eklenir, no-cache istenir)
    $hdr = @{ "User-Agent" = "YatBot"; "Cache-Control" = "no-cache" }
    $nocache = [DateTime]::UtcNow.Ticks
    $head = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/commits/main?t=$nocache" -Headers $hdr -TimeoutSec 15
    $sha = $head.sha
    $cur = ""
    if (Test-Path .surum) { $cur = (Get-Content .surum -Raw).Trim() }
    if ($sha -eq $cur) {
        Write-Host ("YatBot guncel (" + $sha.Substring(0, 7) + ").")
        exit 0
    }
    # asla eski surume donme: GitHub'in verdigi surum mevcut olanin GERISINDEYSE (bayat cevap) atla
    if ($cur) {
        $cmp = $null
        try { $cmp = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/compare/$cur...$sha`?t=$nocache" -Headers $hdr -TimeoutSec 15 } catch { }
        if ($cmp -and $cmp.status -eq "behind") {
            Write-Host ("GitHub eski bir surum bildirdi (" + $sha.Substring(0, 7) + "), mevcut surum daha yeni; guncelleme atlandi.")
            exit 0
        }
    }
    Write-Host "Yeni surum bulundu, indiriliyor..."
    $tmp = Join-Path $env:TEMP ("yatbot_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    $zip = Join-Path $tmp "yatbot.zip"
    Invoke-WebRequest -Uri "https://github.com/$repo/archive/$sha.zip" -OutFile $zip -UseBasicParsing -TimeoutSec 180
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $src = Get-ChildItem -Path $tmp -Directory | Select-Object -First 1
    robocopy $src.FullName $dir /E /NFL /NDL /NJH /NJS /NP /XF .env fiyatbot.db baslat.bat web.bat /XD .venv .git __pycache__ | Out-Null
    if ($LASTEXITCODE -ge 8) { throw ("Dosyalar kopyalanamadi (robocopy kodu " + $LASTEXITCODE + ")") }
    Set-Content -Path .surum -Value $sha -NoNewline
    Remove-Item -Recurse -Force $tmp
    Write-Host ("Guncellendi: " + $sha.Substring(0, 7))
} catch {
    Write-Host ("Guncelleme atlandi, mevcut surumle devam: " + $_.Exception.Message)
}
exit 0
