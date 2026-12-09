# Screen Time's browser helper: tells which website a browser window shows.
#
# main.py starts it once and talks to it line by line:
#   in:  q|<hwnd>|<chromium|firefox>
#   out: r|<hwnd>|<site>|<private 0/1>
# <site> is only the host name ("youtube.com", without "www."), read from the
# window's address bar with UI Automation (the way screen readers do it). The
# full address, the page title and the page itself never leave this script.
# Private windows (Incognito, InPrivate, Private Browsing) answer with an
# empty site and private=1. "quit" ends it.

$ErrorActionPreference = "Stop"
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$AE = [System.Windows.Automation.AutomationElement]
$Scope = [System.Windows.Automation.TreeScope]
$EditCond = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
$FoxUrlCond = New-Object System.Windows.Automation.PropertyCondition($AE::AutomationIdProperty, "urlbar-input")
# The profile button of a private window is named like this in Chrome, Edge,
# Brave, Opera, Vivaldi and other Chromium browsers.
$PrivateNames = @("Incognito", "InPrivate", "Private", "Private window", "Incognito window", "Inkognito")
$conds = @()
foreach ($n in $PrivateNames) { $conds += New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, $n) }
$PrivateCond = New-Object System.Windows.Automation.OrCondition(, [System.Windows.Automation.Condition[]]$conds)

$cache = @{}  # hwnd -> @{ edit; private; site }

function Get-Site([string]$value) {
    if (-not $value) { return "" }
    $v = $value.Trim().ToLowerInvariant()
    if ($v -match '\s') { return "" }                       # typed search text, not an address
    $v = $v -replace '^view-source:', ''
    if ($v -match '^([a-z][a-z0-9+.-]*):') {
        $scheme = $Matches[1]
        if ($scheme -ne 'http' -and $scheme -ne 'https') { return "" }   # chrome://, about:, file:, edge://
        $v = $v -replace '^[a-z]+://', ''
    }
    $h = ($v -split '[/?#]')[0]
    $h = ($h -split '@')[-1]
    $h = $h -replace ':\d+$', ''
    $h = $h -replace '^(www\d?|m|mobile)\.', ''
    if ($h -match '^(localhost|\d{1,3}(\.\d{1,3}){3})$') { return $h }
    if ($h -notmatch '^[a-z0-9\u00a0-\uffff-]+(\.[a-z0-9\u00a0-\uffff-]+)+$') { return "" }
    return $h
}

function Find-Info([long]$hwnd, [string]$kind) {
    $c = $cache[$hwnd]
    if (-not $c) {
        $root = $AE::FromHandle([IntPtr]$hwnd)
        if ($kind -eq "firefox") {
            $edit = $root.FindFirst($Scope::Descendants, $FoxUrlCond)
            $private = [bool]($root.Current.Name -match 'Private Browsing')
        } else {
            $edit = $root.FindFirst($Scope::Descendants, $EditCond)
            # Look for the private profile button only in the toolbar that holds
            # the address bar, never in the web page (a page's own "Private" button).
            $private = $false
            if ($edit) {
                $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
                $bar = $walker.GetParent($edit)
                for ($i = 0; $i -lt 6 -and $bar; $i++) {
                    if ($bar.Current.ControlType -eq [System.Windows.Automation.ControlType]::ToolBar) { break }
                    $bar = $walker.GetParent($bar)
                }
                if ($bar) { $private = $null -ne $bar.FindFirst($Scope::Descendants, $PrivateCond) }
            }
        }
        $c = @{ edit = $edit; private = $private; site = "" }
        $cache[$hwnd] = $c
        if ($cache.Count -gt 64) { $cache.Clear(); $cache[$hwnd] = $c }
    }
    if ($c.private) { return @("", 1) }
    if (-not $c.edit) { return @("", 0) }
    $e = $c.edit
    $vp = $null
    if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
        $v = $vp.Current.Value
        if (-not $e.Current.HasKeyboardFocus) { $c.site = Get-Site $v }
        elseif (-not $v) { $c.site = "" }        # a new tab: the empty bar has the focus
        # else: typing in the bar keeps the page's site
    }
    return @($c.site, 0)
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line -or $line -eq "quit") { break }
    $parts = $line.Split("|")
    if ($parts.Count -lt 3 -or $parts[0] -ne "q") { continue }
    $hwnd = [long]$parts[1]
    try {
        $r = Find-Info $hwnd $parts[2]
        [Console]::Out.WriteLine("r|$hwnd|$($r[0])|$($r[1])")
    } catch {
        $cache.Remove($hwnd)
        [Console]::Out.WriteLine("r|$hwnd||0")
    }
    [Console]::Out.Flush()
}
