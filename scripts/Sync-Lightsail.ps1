[CmdletBinding()]
param([switch]$Watch, [switch]$AdoptCurrent)
# Run with PowerShell 7. AdoptCurrent is for an independently verified deployment.
$ErrorActionPreference = 'Stop'
if ($Watch -and $AdoptCurrent) { throw 'Use Watch and AdoptCurrent separately.' }
$repo = Split-Path -Parent $PSScriptRoot
$publicUrl = 'https://56.69.252.233'
$stateDir = Join-Path $env:LOCALAPPDATA 'WebGSO\LightsailSync'
[void][IO.Directory]::CreateDirectory($stateDir)
$stateFile = Join-Path $stateDir 'deployed.json'
$log = Join-Path $stateDir 'sync.log'
$lockPath = Join-Path $stateDir 'sync.lock'
$encoding = [Text.UTF8Encoding]::new($false)
$remoteDeploy = @'
set -eu
release="$1"
api="$2"
web="$3"
compose=/opt/webgso/compose.yml
archive="$HOME/$release/images.tar.gz"
backup="/opt/webgso/backups/compose-before-$release.yml"
tmp="$(mktemp)"
trap 'rm -f "$tmp" "$archive"; rmdir "$HOME/$release" 2>/dev/null || true' EXIT
dc() { sudo docker compose --project-directory /opt/webgso -f "$compose" "$@"; }
old_api="$(sudo docker inspect -f '{{.Config.Image}}' webgso-lightsail-api-1)"
old_web="$(sudo docker inspect -f '{{.Config.Image}}' webgso-lightsail-web-1)"
[ "$api" != '-' ] || api="$old_api"
[ "$web" != '-' ] || web="$old_web"
if [ "$api" = "$old_api" ] && [ "$web" = "$old_web" ]; then
  curl -fsS --max-time 25 http://127.0.0.1:8080/api/healthz >/dev/null
  exit 0
fi

sudo docker load -i "$archive"
sudo docker image inspect "$api" "$web" >/dev/null
sudo cp -p "$compose" "$backup"
sudo awk -v api="$api" -v web="$web" '
  $1=="image:" && $2~/^webgso-api:/ {sub(/[^[:space:]]+$/,api); a++}
  $1=="image:" && $2~/^webgso-web:/ {sub(/[^[:space:]]+$/,web); w++}
  {print}
  END {if(a<1 || w!=1) exit 1}
' "$backup" > "$tmp"
sudo cp "$tmp" "$compose"

rollback() {
  echo 'AWS health check failed; restoring the preceding application release' >&2
  sudo cp -p "$backup" "$compose"
  if [ "$api" != "$old_api" ]; then dc up -d --no-deps --no-build api || true; fi
  dc up -d --no-deps --no-build --force-recreate web || true
  exit 1
}

if [ "$api" != "$old_api" ]; then
  dc up -d --no-deps --no-build api || rollback
  ip="$(sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' webgso-lightsail-api-1)" || rollback
  ready=false
  for attempt in $(seq 1 28); do
    if [ -n "$ip" ] && curl -fs --max-time 12 -o /dev/null "http://$ip:8000/api/healthz"; then ready=true; break; fi
    sleep 15
  done
  [ "$ready" = true ] || rollback
fi
dc up -d --no-deps --no-build --force-recreate web || rollback
curl -fsS --retry 4 --max-time 20 http://127.0.0.1:8080/api/healthz >/dev/null || rollback
'@

function Trace-Sync([string]$Message) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
    Add-Content -LiteralPath $log -Value $line
    Write-Host $line
}

function Get-RunningBuild {
    $build = @{}
    foreach ($service in @('api','web')) {
        $container = docker compose ps --status running -q $service
        if ($LASTEXITCODE -ne 0 -or !$container) { throw "Local $service is not running." }
        $image = docker inspect --format '{{.Image}}' $container
        if ($LASTEXITCODE -ne 0 -or $image -notmatch '^sha256:[a-f0-9]{64}$') {
            throw "Cannot identify the local $service image."
        }
        $build[$service] = $image
    }
    $null = Invoke-WebRequest 'http://localhost:8080/api/healthz' -TimeoutSec 10
    return $build
}

function Publish-Build($Build, [string[]]$Services) {
    $awsArgs = @('--profile','default','--region','ap-southeast-5','--no-cli-pager','--cli-connect-timeout','10','--cli-read-timeout','12')
    $account = aws sts get-caller-identity @awsArgs --query Account --output text
    if ($LASTEXITCODE -ne 0 -or $account -ne '441798856671') { throw 'AWS session expired or account does not match.' }
    $instanceJson = aws lightsail get-instance @awsArgs --instance-name gsonewsystem --query instance --output json
    if ($LASTEXITCODE -ne 0) { throw 'Could not look up gsonewsystem.' }
    $instance = $instanceJson | ConvertFrom-Json
    if (!$instance.isStaticIp -or $instance.state.name -ne 'running' -or $instance.publicIpAddress -ne ([uri]$publicUrl).Host) {
        throw 'Expected gsonewsystem running at the configured public address.'
    }
    $release = 'webgso-sync-' + [Guid]::NewGuid().ToString('N').Substring(0,12)
    $temp = Join-Path ([IO.Path]::GetTempPath()) $release
    [void][IO.Directory]::CreateDirectory($temp)
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        icacls $temp /inheritance:r /grant:r "$($identity):(OI)(CI)F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not restrict permissions on temporary release.' }

        $tags = @{api='-'; web='-'}
        foreach ($service in $Services) {
            $tags[$service] = "webgso-$($service):local-$($Build[$service].Substring(7,12))"
            docker image tag $Build[$service] $tags[$service]
            if ($LASTEXITCODE -ne 0) { throw "Could not tag the local $service image." }
        }
        $exportTags = @($Services | ForEach-Object { $tags[$_] })
        docker image save -o "$temp/images.tar" @exportTags
        if ($LASTEXITCODE -ne 0) { throw 'Docker image export failed.' }
        $source = [IO.File]::OpenRead("$temp/images.tar")
        try {
            $destination = [IO.File]::Create("$temp/images.tar.gz")
            $gzip = [IO.Compression.GZipStream]::new($destination, [IO.Compression.CompressionLevel]::Fastest)
            try { $source.CopyTo($gzip) } finally { $gzip.Dispose() }
        } finally { $source.Dispose() }

        $accessJson = aws lightsail get-instance-access-details @awsArgs --instance-name gsonewsystem --protocol ssh --query accessDetails --output json
        if ($LASTEXITCODE -ne 0) { throw 'SSH access request failed.' }
        $access = $accessJson | ConvertFrom-Json
        if ($access.instanceName -ne 'gsonewsystem' -or $access.ipAddress -ne $instance.publicIpAddress -or !$access.hostKeys -or !$access.privateKey -or !$access.certKey) {
            throw 'Temporary SSH credentials did not match gsonewsystem.'
        }
        [IO.File]::WriteAllText("$temp/key", $access.privateKey.Trim() + [char]10, $encoding)
        [IO.File]::WriteAllText("$temp/key-cert.pub", $access.certKey.Trim() + [char]10, $encoding)
        [IO.File]::WriteAllLines("$temp/known", @($access.hostKeys | ForEach-Object {
            "$($access.ipAddress) $($_.algorithm) $($_.publicKey)"
        }), $encoding)
        $ssh = @('-i',"$temp/key",'-o',"CertificateFile=$temp/key-cert.pub",'-o',"UserKnownHostsFile=$temp/known",
                 '-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','IdentitiesOnly=yes',
                 '-o','ConnectTimeout=12','-o','ServerAliveInterval=20')
        $target = "$($access.username)@$($access.ipAddress)"
        ssh @ssh $target "umask 077; mkdir -m 700 $release"
        if ($LASTEXITCODE -ne 0) { throw 'AWS upload directory could not be created.' }
        scp -q @ssh "$temp/images.tar.gz" "$($target):$release/"
        if ($LASTEXITCODE -ne 0) { throw 'AWS image upload failed.' }
        $remoteDeploy | ssh @ssh $target ('tr -d "\r" | sh -s -- ' + $release + ' ' + $tags.api + ' ' + $tags.web)
        if ($LASTEXITCODE -ne 0) { throw 'AWS release did not pass verification.' }
        $null = Invoke-WebRequest "$publicUrl/api/healthz" -TimeoutSec 30
    } finally {
        foreach ($file in @('key','key-cert.pub','known','images.tar','images.tar.gz')) {
            [IO.File]::Delete((Join-Path $temp $file))
        }
        [IO.Directory]::Delete($temp)
    }
}

$lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
Push-Location -LiteralPath $repo
try {
    if ($AdoptCurrent) {
        $build = Get-RunningBuild
        $a = (Invoke-WebRequest 'http://localhost:8080/' -TimeoutSec 15).Content
        $b = (Invoke-WebRequest "$publicUrl/" -TimeoutSec 30).Content
        $path = [regex]::Match($a, '/assets/index-[^"]+\.js').Value
        if (!$path -or !$b.Contains($path)) { throw 'The AWS and local web builds differ.' }
        $null = Invoke-WebRequest "$publicUrl/api/healthz" -TimeoutSec 25
        [IO.File]::WriteAllText($stateFile, ($build | ConvertTo-Json -Compress), $encoding)
        Trace-Sync 'Recorded the already verified local and AWS release.'
        return
    }
    if ($Watch) { Trace-Sync 'Watching for healthy local Docker releases.' }
    $lastError = ''
    do {
        $delay = 45
        try {
            $build = Get-RunningBuild
            $known = if (Test-Path -LiteralPath $stateFile) {
                Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json -AsHashtable
            } else { @{} }
            $changed = @(@('api','web') | Where-Object { $build[$_] -ne $known[$_] })
            if ($changed.Count) {
                Trace-Sync "Publishing local build for $($changed -join ', ')."
                Publish-Build $build $changed
                [IO.File]::WriteAllText($stateFile, ($build | ConvertTo-Json -Compress), $encoding)
                Trace-Sync 'AWS release verified.'
            } elseif (!$Watch) {
                Trace-Sync 'The running local build is already deployed.'
            }
            $lastError = ''
        } catch {
            if (!$Watch) { throw }
            if ($_.Exception.Message -ne $lastError) {
                $lastError = $_.Exception.Message
                Trace-Sync "Waiting to retry. $lastError"
            }
            $delay = 120
        }
        if ($Watch) { Start-Sleep -Seconds $delay }
    } while ($Watch)
} finally {
    Pop-Location
    $lock.Dispose()
}
