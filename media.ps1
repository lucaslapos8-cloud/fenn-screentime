# Screen Time's media helper: which apps Windows' media controls report as
# playing (the same list the volume flyout shows). Unlike sound, this also
# knows about muted videos. Prints one line a second while anything changes:
#   m|<app id>|<app id>...
# App ids are AppUserModelIDs, the same ids the apps' windows carry.
param([int]$Parent = 0)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$t.Wait(-1); $t.Result }
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$T = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
$mgr = Await ($T::RequestAsync()) $T
$last = $null
$n = 0
while ($true) {
    $ids = @()
    try {
        foreach ($s in $mgr.GetSessions()) {
            if ($s.GetPlaybackInfo().PlaybackStatus -eq "Playing") { $ids += $s.SourceAppUserModelId }
        }
    } catch {
        $mgr = Await ($T::RequestAsync()) $T
    }
    $line = "m|" + (($ids | Sort-Object -Unique) -join "|")
    $n += 1
    if ($line -ne $last -or $n % 10 -eq 0) {   # on change, and every 10 s as a heartbeat
        [Console]::Out.WriteLine($line)
        [Console]::Out.Flush()
        $last = $line
    }
    Start-Sleep -Milliseconds 1000
    if ($Parent -and -not (Get-Process -Id $Parent -ErrorAction SilentlyContinue)) { break }  # the plugin is gone
}
