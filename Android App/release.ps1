<#
  Builds a signed release APK and publishes it to the local Call Recording Sync server,
  so phones offer the update in the app.

    .\release.ps1 -Notes "Fixed X, added Y"

  Before running: bump versionCode (and versionName) in app/build.gradle.kts.
  For a server on another machine, copy app\build\outputs\apk\release\app-release.apk and
  output-metadata.json there and run:  python3 callsync_server.py --publish app-release.apk --notes "..."
#>
param(
    [string]$Notes = "",
    [string]$DataDir = "$PSScriptRoot\server\callsync_data"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

& .\gradlew.bat assembleRelease --console=plain
if ($LASTEXITCODE -ne 0) { throw "Gradle build failed" }

$apk = "$PSScriptRoot\app\build\outputs\apk\release\app-release.apk"
& python "$PSScriptRoot\server\callsync_server.py" --data-dir $DataDir --publish $apk --notes $Notes
if ($LASTEXITCODE -ne 0) { throw "Publish failed" }
