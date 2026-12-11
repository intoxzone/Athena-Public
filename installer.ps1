<#
.SYNOPSIS
    Installe les composants locaux d'Athena : Whisper, Kokoro, Vosk, Silero, l'environnement Python et le modèle Ollama.

.DESCRIPTION
    À lancer depuis le dossier du code (« app »). Le script crée, dans le dossier PARENT, l'arborescence attendue par Athena :

        Athena\
        ?? app\            ? ce dépôt (là où se trouve ce script)
        ?? venv\           ? environnement Python 3.12
        ?? whisper\        ? ggml-small-q5_1.bin (+ whisper-cli.exe, repli)
        ?? whisper-cpu\    ? whisper-server.exe et ses DLL
        ?? kokoro\         ? kokoro-v1.0.onnx et voices-v1.0.bin
        ?? vosk\           ? vosk-model-small-fr-0.22\
        ?? silero\         ? silero_vad.onnx

    Le script peut être relancé sans risque : ce qui est déjà installé est sauté.
    Environ 900 Mo à télécharger (sans compter le modèle Ollama, ~6,6 Go).

.PARAMETER SansPython
    Ne crée pas le venv et n'installe pas les dépendances Python.

.PARAMETER SansOllama
    Ne télécharge pas le modèle de langage avec Ollama.

.PARAMETER Forcer
    Retélécharge tout, même ce qui est déjà présent.

.PARAMETER ModeleOllama
    Modèle à récupérer avec « ollama pull » (par défaut qwen3.5:9b).

.PARAMETER VersionWhisper
    Version de whisper.cpp à installer, par exemple « v1.8.2 ». Par défaut : v1.9.2, la version testée avec Athena.
    Les versions 1.9.3 et suivantes ne publient plus de binaires Windows : « latest » ne marche donc plus.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\installer.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\installer.ps1 -SansOllama
#>
[CmdletBinding()]
param(
    [switch]$SansPython,
    [switch]$SansOllama,
    [switch]$Forcer,
    [string]$ModeleOllama   = 'qwen3.5:9b',
    [string]$VersionWhisper = 'v1.9.2'
)

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'   # la barre de progression d'Invoke-WebRequest ralentit énormément PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# --- Adresses de téléchargement ---------------------------------------------------------------
if ($VersionWhisper -eq 'latest') {
    $UrlWhisperBin = 'https://github.com/ggml-org/whisper.cpp/releases/latest/download/whisper-bin-x64.zip'
} else {
    $UrlWhisperBin = "https://github.com/ggml-org/whisper.cpp/releases/download/$VersionWhisper/whisper-bin-x64.zip"
}
$UrlWhisperModele = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin'
$UrlKokoroModele  = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx'
$UrlKokoroVoix    = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin'
$UrlVosk          = 'https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip'
$UrlSilero        = 'https://github.com/snakers4/silero-vad/raw/v6.2.3/src/silero_vad/data/silero_vad.onnx'

# --- Dossiers ----------------------------------------------------------------------------------
$App    = $PSScriptRoot
$Racine = Split-Path -Parent $App
$Temp   = Join-Path $env:TEMP 'athena-installation'

$Dossiers = @{
    whisper    = Join-Path $Racine 'whisper'
    whisperCpu = Join-Path $Racine 'whisper-cpu'
    kokoro     = Join-Path $Racine 'kokoro'
    vosk       = Join-Path $Racine 'vosk'
    silero     = Join-Path $Racine 'silero'
}
$Venv = Join-Path $Racine 'venv'

$Erreurs = New-Object System.Collections.Generic.List[string]

# --- Outils ------------------------------------------------------------------------------------
function Write-Etape([string]$Texte) {
    Write-Host ''
    Write-Host "==> $Texte" -ForegroundColor Cyan
}
function Write-Ok([string]$Texte)    { Write-Host "    [OK] $Texte" -ForegroundColor Green }
function Write-Passe([string]$Texte) { Write-Host "    [--] $Texte (déjà présent)" -ForegroundColor DarkGray }
function Write-Info([string]$Texte)  { Write-Host "    $Texte" }
function Write-Echec([string]$Texte) {
    Write-Host "    [ERREUR] $Texte" -ForegroundColor Red
    $script:Erreurs.Add($Texte)
}

function Test-Present([string]$Chemin) {
    if ($Forcer) { return $false }
    if (Test-Path $Chemin -PathType Container) { return $true }
    return (Test-Path $Chemin -PathType Leaf) -and ((Get-Item $Chemin).Length -gt 0)
}

# Télécharge dans un fichier .part puis le renomme : un téléchargement interrompu ne laisse jamais un fichier incomplet.
function Get-Fichier([string]$Url, [string]$Destination) {
    $Partiel = "$Destination.part"
    if (Test-Path $Partiel) { Remove-Item $Partiel -Force }
    Write-Info "Téléchargement de $(Split-Path -Leaf $Destination)."

    $Curl = Get-Command curl.exe -ErrorAction SilentlyContinue   # livré avec Windows 10 (1803+) et 11 : rapide, avec progression
    if ($Curl) {
        & $Curl.Source -L --fail --retry 3 --retry-delay 2 --progress-bar -o $Partiel $Url
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path $Partiel) { Remove-Item $Partiel -Force }
            throw "échec du téléchargement (curl, code $LASTEXITCODE) : $Url"
        }
    } else {
        Invoke-WebRequest -Uri $Url -OutFile $Partiel -UseBasicParsing
    }
    Move-Item -Path $Partiel -Destination $Destination -Force
}

function Get-Archive([string]$Url, [string]$Nom) {
    New-Item -ItemType Directory -Force -Path $Temp | Out-Null
    $Zip = Join-Path $Temp $Nom
    Get-Fichier $Url $Zip
    $Extrait = Join-Path $Temp ([IO.Path]::GetFileNameWithoutExtension($Nom))
    if (Test-Path $Extrait) { Remove-Item $Extrait -Recurse -Force }
    Expand-Archive -Path $Zip -DestinationPath $Extrait -Force
    return $Extrait
}

# --- Vérifications de départ -------------------------------------------------------------------
Write-Host ''
Write-Host 'Installation d''Athena' -ForegroundColor White
Write-Host "Code    : $App"
Write-Host "Modèles : $Racine"

if (-not (Test-Path (Join-Path $App 'engine.py'))) {
    Write-Host ''
    Write-Host 'Ce script doit être lancé depuis le dossier du code d''Athena (celui qui contient engine.py).' -ForegroundColor Red
    exit 1
}
if ([Environment]::OSVersion.Platform -ne 'Win32NT') {
    Write-Host 'Athena ne fonctionne que sous Windows.' -ForegroundColor Red
    exit 1
}

# --- 1. Arborescence ---------------------------------------------------------------------------
Write-Etape 'Création des dossiers'
foreach ($D in $Dossiers.Values) { New-Item -ItemType Directory -Force -Path $D | Out-Null }
Write-Ok "Dossiers prêts dans $Racine"

# --- 2. Whisper (programmes) -------------------------------------------------------------------
Write-Etape 'Whisper : programmes (whisper.cpp, version processeur)'
$WhisperServer = Join-Path $Dossiers.whisperCpu 'whisper-server.exe'
if (Test-Present $WhisperServer) {
    Write-Passe 'whisper-server.exe'
} else {
    try {
        $Extrait = Get-Archive $UrlWhisperBin 'whisper-bin-x64.zip'
        $Serveur = Get-ChildItem -Path $Extrait -Recurse -Filter 'whisper-server.exe' | Select-Object -First 1
        if (-not $Serveur) { throw 'whisper-server.exe introuvable dans l''archive de whisper.cpp' }
        $Source = $Serveur.DirectoryName   # en général un sous-dossier « Release »
        Copy-Item -Path (Join-Path $Source '*') -Destination $Dossiers.whisperCpu -Recurse -Force
        # Repli d'Athena si le serveur ne démarre pas : whisper-cli.exe et ses DLL dans whisper\
        Copy-Item -Path (Join-Path $Source 'whisper-cli.exe') -Destination $Dossiers.whisper -Force -ErrorAction SilentlyContinue
        Copy-Item -Path (Join-Path $Source '*.dll') -Destination $Dossiers.whisper -Force -ErrorAction SilentlyContinue
        Write-Ok 'whisper-server.exe installé dans whisper-cpu\'
    } catch {
        Write-Echec "Whisper (programmes) : $($_.Exception.Message)"
        Write-Info 'Télécharge whisper-bin-x64.zip à la main : https://github.com/ggml-org/whisper.cpp/releases'
    }
}

# --- 3. Whisper (modèle) -----------------------------------------------------------------------
Write-Etape 'Whisper : modèle ggml-small-q5_1.bin (~190 Mo)'
$WhisperModele = Join-Path $Dossiers.whisper 'ggml-small-q5_1.bin'
if (Test-Present $WhisperModele) { Write-Passe 'ggml-small-q5_1.bin' }
else {
    try   { Get-Fichier $UrlWhisperModele $WhisperModele; Write-Ok 'Modèle Whisper installé' }
    catch { Write-Echec "Modèle Whisper : $($_.Exception.Message)" }
}

# --- 4. Kokoro ---------------------------------------------------------------------------------
Write-Etape 'Kokoro : synthèse vocale (~340 Mo)'
foreach ($Fichier in @(@{ Url = $UrlKokoroModele; Nom = 'kokoro-v1.0.onnx' },
                       @{ Url = $UrlKokoroVoix;   Nom = 'voices-v1.0.bin' })) {
    $Dest = Join-Path $Dossiers.kokoro $Fichier.Nom
    if (Test-Present $Dest) { Write-Passe $Fichier.Nom; continue }
    try   { Get-Fichier $Fichier.Url $Dest; Write-Ok "$($Fichier.Nom) installé" }
    catch { Write-Echec "Kokoro ($($Fichier.Nom)) : $($_.Exception.Message)" }
}

# --- 5. Vosk -----------------------------------------------------------------------------------
Write-Etape 'Vosk : mot de réveil « Athena » (~40 Mo)'
$VoskModele = Join-Path $Dossiers.vosk 'vosk-model-small-fr-0.22'
if (Test-Present $VoskModele) { Write-Passe 'vosk-model-small-fr-0.22' }
else {
    try {
        $Extrait = Get-Archive $UrlVosk 'vosk-model-small-fr-0.22.zip'
        $Interne = Get-ChildItem -Path $Extrait -Directory -Filter 'vosk-model-small-fr-0.22' -Recurse | Select-Object -First 1
        if (-not $Interne) { throw 'dossier vosk-model-small-fr-0.22 introuvable dans l''archive' }
        if (Test-Path $VoskModele) { Remove-Item $VoskModele -Recurse -Force }
        Move-Item -Path $Interne.FullName -Destination $VoskModele
        Write-Ok 'Modèle Vosk installé'
    } catch {
        Write-Echec "Vosk : $($_.Exception.Message)"
    }
}

# --- 6. Silero ---------------------------------------------------------------------------------
Write-Etape 'Silero VAD : détection de fin de phrase (~2 Mo)'
$SileroModele = Join-Path $Dossiers.silero 'silero_vad.onnx'
if (Test-Present $SileroModele) { Write-Passe 'silero_vad.onnx' }
else {
    try   { Get-Fichier $UrlSilero $SileroModele; Write-Ok 'Modèle Silero installé' }
    catch { Write-Echec "Silero : $($_.Exception.Message)" }
}

# --- 7. Python ---------------------------------------------------------------------------------
if ($SansPython) {
    Write-Etape 'Python : sauté (-SansPython)'
} else {
    Write-Etape 'Python 3.12 : environnement et dépendances'
    $VenvPython = Join-Path $Venv 'Scripts\python.exe'
    try {
        if ((Test-Path $VenvPython) -and -not $Forcer) {
            Write-Passe 'venv'
        } else {
            $Py = Get-Command py.exe -ErrorAction SilentlyContinue
            if (-not $Py) { throw 'le lanceur « py » est introuvable : installe Python 3.12 depuis python.org (ou « winget install Python.Python.3.12 »)' }
            & $Py.Source -3.12 -c 'import sys' 2>$null
            if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 est introuvable : installe-le depuis python.org (ou « winget install Python.Python.3.12 »)' }
            Write-Info 'Création du venv.'
            & $Py.Source -3.12 -m venv $Venv
            if ($LASTEXITCODE -ne 0) { throw 'la création du venv a échoué' }
            Write-Ok 'venv créé'
        }
        Write-Info 'Installation des dépendances (requirements.txt).'
        & $VenvPython -m pip install --upgrade pip --quiet --disable-pip-version-check
        & $VenvPython -m pip install -r (Join-Path $App 'requirements.txt') --disable-pip-version-check
        if ($LASTEXITCODE -ne 0) { throw 'pip install a échoué (voir les messages ci-dessus)' }
        Write-Ok 'Dépendances Python installées'
    } catch {
        Write-Echec "Python : $($_.Exception.Message)"
    }
}

# --- 8. Configuration --------------------------------------------------------------------------
Write-Etape 'Configuration'
$Config = Join-Path $App 'config.toml'
if (Test-Path $Config) {
    Write-Passe 'config.toml'   # jamais écrasé, même avec -Forcer : il contient tes réglages
} else {
    Copy-Item (Join-Path $App 'config.exemple.toml') $Config
    Write-Ok 'config.toml créé à partir de config.exemple.toml'
}

# --- 9. Ollama ---------------------------------------------------------------------------------
if ($SansOllama) {
    Write-Etape 'Ollama : sauté (-SansOllama)'
} else {
    Write-Etape "Ollama : modèle $ModeleOllama (~6,6 Go)"
    $Ollama = Get-Command ollama.exe -ErrorAction SilentlyContinue
    $OllamaExe = if ($Ollama) { $Ollama.Source } else { Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe' }
    if (-not (Test-Path $OllamaExe)) {
        Write-Echec 'Ollama n''est pas installé : télécharge-le sur https://ollama.com (ou « winget install Ollama.Ollama »), puis relance ce script.'
    } else {
        try {
            # Le serveur doit tourner pour « ollama list » et « ollama pull »
            $EnMarche = $false
            try { Invoke-WebRequest -Uri 'http://localhost:11434' -UseBasicParsing -TimeoutSec 2 | Out-Null; $EnMarche = $true } catch {}
            if (-not $EnMarche) {
                Write-Info 'Démarrage du serveur Ollama.'
                Start-Process -FilePath $OllamaExe -ArgumentList 'serve' -WindowStyle Hidden
                for ($i = 0; $i -lt 30 -and -not $EnMarche; $i++) {
                    Start-Sleep -Milliseconds 500
                    try { Invoke-WebRequest -Uri 'http://localhost:11434' -UseBasicParsing -TimeoutSec 2 | Out-Null; $EnMarche = $true } catch {}
                }
                if (-not $EnMarche) { throw 'le serveur Ollama ne répond pas sur http://localhost:11434' }
            }
            $Liste = & $OllamaExe list 2>$null | Out-String
            if (($Liste -match [regex]::Escape($ModeleOllama)) -and -not $Forcer) {
                Write-Passe $ModeleOllama
            } else {
                & $OllamaExe pull $ModeleOllama
                if ($LASTEXITCODE -ne 0) { throw "« ollama pull $ModeleOllama » a échoué" }
                Write-Ok "$ModeleOllama installé"
            }
        } catch {
            Write-Echec "Ollama : $($_.Exception.Message)"
        }
    }
}

# --- Nettoyage et bilan ------------------------------------------------------------------------
if (Test-Path $Temp) { Remove-Item $Temp -Recurse -Force -ErrorAction SilentlyContinue }

Write-Etape 'Bilan'
$Attendus = [ordered]@{
    'whisper-cpu\whisper-server.exe'       = $WhisperServer
    'whisper\ggml-small-q5_1.bin'          = $WhisperModele
    'kokoro\kokoro-v1.0.onnx'              = Join-Path $Dossiers.kokoro 'kokoro-v1.0.onnx'
    'kokoro\voices-v1.0.bin'               = Join-Path $Dossiers.kokoro 'voices-v1.0.bin'
    'vosk\vosk-model-small-fr-0.22'        = $VoskModele
    'silero\silero_vad.onnx'               = $SileroModele
}
if (-not $SansPython) { $Attendus['venv\Scripts\python.exe'] = Join-Path $Venv 'Scripts\python.exe' }

$Manquants = 0
foreach ($Nom in $Attendus.Keys) {
    if (Test-Path $Attendus[$Nom]) { Write-Host "    [OK]       $Nom" -ForegroundColor Green }
    else { Write-Host "    [MANQUANT] $Nom" -ForegroundColor Red; $Manquants++ }
}

Write-Host ''
if ($Erreurs.Count -eq 0 -and $Manquants -eq 0) {
    Write-Host 'Installation terminée.' -ForegroundColor Green
    Write-Host ''
    Write-Host 'Il reste à :'
    Write-Host '  1. ouvrir config.toml et régler ta recherche web ([recherche] url et utilisateur), ta ville, ton prénom ;'
    Write-Host '  2. déclarer tes mots de passe en variables d''environnement (voir la section « Secrets » du README) ;'
    Write-Host '  3. lancer Athena : double-clic sur Athena-console.bat.'
    exit 0
} else {
    Write-Host "Installation incomplète : $($Erreurs.Count) erreur(s), $Manquants élément(s) manquant(s)." -ForegroundColor Yellow
    foreach ($E in $Erreurs) { Write-Host "  - $E" -ForegroundColor Yellow }
    Write-Host ''
    Write-Host 'Corrige le problème puis relance le script : ce qui est déjà installé ne sera pas retéléchargé.'
    exit 1
}
