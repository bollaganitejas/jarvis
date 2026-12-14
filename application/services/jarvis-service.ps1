param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Install", "Uninstall", "Start", "Stop", "Status")]
    [string]$Action,
    [string]$TaskName = "JarvisControlCenter",
    [string]$AppDir = "D:\jarvis\application",
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$JarvisExe = Join-Path $AppDir "backend\.venv\Scripts\jarvis.exe"

switch ($Action) {
    "Install" {
        if (-not (Test-Path $JarvisExe)) {
            throw "Jarvis CLI executable not found at $JarvisExe"
        }
        $Trigger = New-ScheduledTaskTrigger -AtLogOn
        $TaskAction = New-ScheduledTaskAction -Execute $JarvisExe -Argument "serve --host $BindHost --port $Port" -WorkingDirectory $AppDir
        Register-ScheduledTask -TaskName $TaskName -Trigger $Trigger -Action $TaskAction -Description "Jarvis Local-First Control Center" -Force | Out-Null
        Write-Output "Installed scheduled task '$TaskName'."
    }
    "Uninstall" {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        Write-Output "Uninstalled scheduled task '$TaskName'."
    }
    "Start" {
        & $JarvisExe start --host $BindHost --port $Port
    }
    "Stop" {
        & $JarvisExe stop
    }
    "Status" {
        & $JarvisExe status
    }
}
