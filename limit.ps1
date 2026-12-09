# Screen Time's limit popup: an iOS-style "Time Limit" card centred on the
# app's window (sized to it), on frosted glass, or a small pill at the top of
# that window. main.py starts one per popup and reads one answer line:
#   ok              Ask: close the app
#   ignore:more1    Ask: one more minute
#   ignore:remind15 Ask: remind me in 15 minutes
#   ignore:today    Ask: ignore the limit for today
#   close           Strict: close the app now (OK, Done, Yes or the countdown ran out)
#   exit            the popup went away without an answer
#
# Kinds: ask, strict (OK only + countdown), save (Strict with time to save:
# a countdown pill, then "Finished?", once 15 more seconds), again (Strict,
# reopened after it was closed today) and toast (a short "5 minutes left").
#
# The glass: Windows can't blur what's behind a WPF window, so the screen is
# photographed just before the popup shows, shrunk and blurred, and shown
# only inside the card's rounded shape (clipped every frame, so it follows
# the spring animation). -Render <png> draws a phase to a file (for checks).
# -Page (website limits): cover only the page in the browser window, so its
# tabs and address bar stay usable.
# -Standby: load everything, then wait for one line on stdin (base64 JSON with
# kind, app, accent, theme, hwnd, seconds, page) and show that popup at once.
# main.py keeps one of these ready, so a popup appears in a blink instead of
# after PowerShell and WPF start up (1-2 s).
param(
    [string]$Kind = "ask",
    [string]$App = "this app",
    [string]$Accent = "#0A84FF",
    [string]$Theme = "dark",
    [long]$Hwnd = 0,
    [int]$Seconds = 15,
    [string]$Render = "",
    [string]$Phase = "",
    [switch]$Page,
    [int]$Parent = 0,          # the plugin process: when it's gone (reload, crash, Fenn quit), so is the popup
    [switch]$Standby
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing
Add-Type -Namespace ST -Name Win -MemberDefinition @"
[StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
[DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
[DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
[DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr h);
[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
[DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool SetWindowDisplayAffinity(IntPtr h, uint affinity);
[DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
public delegate bool EnumProc(IntPtr h, IntPtr l);
[DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr p, EnumProc cb, IntPtr l);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
[DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
[DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
[DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleBitmap(IntPtr dc, int w, int h);
[DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
[DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
[DllImport("gdi32.dll")] static extern int SetStretchBltMode(IntPtr dc, int mode);
[DllImport("gdi32.dll")] static extern bool SetBrushOrgEx(IntPtr dc, int x, int y, IntPtr p);
[DllImport("gdi32.dll")] static extern bool StretchBlt(IntPtr d, int dx, int dy, int dw, int dh, IntPtr s, int sx, int sy, int sw, int sh, uint rop);
// A screen area photographed straight into a small picture (averaged while
// shrinking): much faster than a full-size copy shrunk afterwards.
public static IntPtr Snap(int x, int y, int w, int h, int dw, int dh) {
    IntPtr scr = GetDC(IntPtr.Zero);
    IntPtr mem = CreateCompatibleDC(scr);
    IntPtr bmp = CreateCompatibleBitmap(scr, dw, dh);
    IntPtr old = SelectObject(mem, bmp);
    SetStretchBltMode(mem, 4);                 // HALFTONE: averages the pixels
    SetBrushOrgEx(mem, 0, 0, IntPtr.Zero);
    StretchBlt(mem, 0, 0, dw, dh, scr, x, y, w, h, 0x00CC0020);   // SRCCOPY
    SelectObject(mem, old);
    DeleteDC(mem);
    ReleaseDC(IntPtr.Zero, scr);
    return bmp;
}
// Told, not polling: Windows reports when the app's windows move, resize,
// show/hide (a browser swapping its page window) or minimize.
public delegate void WinEventProc(IntPtr hook, uint ev, IntPtr hwnd, int idObject, int idChild, uint thread, uint time);
[DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr mod, WinEventProc proc, uint pid, uint tid, uint flags);
[DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
static WinEventProc keepProc;
public static volatile bool Moved = true;
public static void Watch(IntPtr h) {
    uint pid; uint tid = GetWindowThreadProcessId(h, out pid);
    if (tid == 0) return;
    keepProc = new WinEventProc(OnWinEvent);
    SetWinEventHook(0x8002, 0x8003, IntPtr.Zero, keepProc, pid, tid, 0);  // shown / hidden
    SetWinEventHook(0x800B, 0x800B, IntPtr.Zero, keepProc, pid, tid, 0);  // moved or resized
    SetWinEventHook(0x0016, 0x0017, IntPtr.Zero, keepProc, pid, 0, 0);    // minimized / restored
}
static void OnWinEvent(IntPtr hook, uint ev, IntPtr hwnd, int idObject, int idChild, uint thread, uint time) {
    if (idObject == 0) Moved = true;
}
// Chromium browsers: the visible page of the active tab is a child window
public static RECT PageRect(IntPtr top) {
    RECT best = new RECT(); long area = 0;
    EnumChildWindows(top, delegate(IntPtr h, IntPtr l) {
        System.Text.StringBuilder sb = new System.Text.StringBuilder(64);
        GetClassName(h, sb, 64);
        RECT r;
        if (sb.ToString() == "Chrome_RenderWidgetHostHWND" && IsWindowVisible(h) && GetWindowRect(h, out r)) {
            long a = (long)(r.R - r.L) * (r.B - r.T);
            if (a > area) { area = a; best = r; }
        }
        return true;
    }, IntPtr.Zero);
    return best;
}
"@
# Measure and draw in real pixels (the screen may be scaled to 125%...): this
# must happen before WPF or Windows Forms look at the screen.
try { if (-not [ST.Win]::SetProcessDpiAwarenessContext([IntPtr](-4))) { [void][ST.Win]::SetProcessDPIAware() } }
catch { try { [void][ST.Win]::SetProcessDPIAware() } catch { } }

if ($Standby) {
    # warm up the slow first calls (XAML, WPF windows, screen capture) while nobody waits
    try {
        $script:wpf = New-Object System.Windows.Application
        $script:wpf.ShutdownMode = "OnExplicitShutdown"
        $warm = [Windows.Markup.XamlReader]::Parse('<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" WindowStyle="None" AllowsTransparency="True" Background="Transparent" ShowInTaskbar="False" ShowActivated="False" Left="-20000" Top="-20000" Width="40" Height="40"><Grid><Border CornerRadius="9" Background="#01000000"><Border.Effect><BlurEffect Radius="4"/></Border.Effect><StackPanel><TextBlock Text="x"/><Button Content="x"/></StackPanel></Border><Image/></Grid></Window>')
        $warm.Show()   # off-screen, never activated: creates and renders one layered window
        $frame = New-Object System.Windows.Threading.DispatcherFrame
        $done = New-Object System.Windows.Threading.DispatcherTimer
        $done.Interval = [TimeSpan]::FromMilliseconds(250)
        $done.add_Tick({ param($sender, $e) $sender.Stop(); $frame.Continue = $false })
        $done.Start()
        [System.Windows.Threading.Dispatcher]::PushFrame($frame)
        $warm.Close(); $warm = $null
        $null = '{"a":1,"b":"x"}' | ConvertFrom-Json
        $hb = [ST.Win]::Snap(0, 0, 64, 64, 8, 8); $b = [System.Drawing.Image]::FromHbitmap($hb); [void][ST.Win]::DeleteObject($hb)
        $b2 = New-Object System.Drawing.Bitmap(8, 8); $g = [System.Drawing.Graphics]::FromImage($b2)
        $ia = New-Object System.Drawing.Imaging.ImageAttributes; $ia.SetColorMatrix((New-Object System.Drawing.Imaging.ColorMatrix))
        $g.DrawImage($b, (New-Object System.Drawing.Rectangle(0, 0, 8, 8)), 0, 0, 8, 8, [System.Drawing.GraphicsUnit]::Pixel, $ia)
        $g.Dispose(); $ia.Dispose(); $b.Dispose()
        $hb = $b2.GetHbitmap(); $null = [System.Windows.Interop.Imaging]::CreateBitmapSourceFromHBitmap($hb, [IntPtr]::Zero,
            [System.Windows.Int32Rect]::Empty, [System.Windows.Media.Imaging.BitmapSizeOptions]::FromEmptyOptions())
        [void][ST.Win]::DeleteObject($hb); $b2.Dispose()
        $null = [System.Windows.Forms.Screen]::FromRectangle((New-Object System.Drawing.Rectangle(0, 0, 10, 10))).Bounds
        $null = [System.Windows.Forms.SystemInformation]::VirtualScreen
        $null = [ST.Win]::PageRect([IntPtr]::Zero)
    } catch { }
    $line = [Console]::In.ReadLine()          # null when the plugin is gone
    if (-not $line) { exit }
    try {
        $o = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line.Trim())) | ConvertFrom-Json
    } catch { exit }
    $Kind = [string]$o.kind; $App = [string]$o.app; $Accent = [string]$o.accent; $Theme = [string]$o.theme
    $Hwnd = [long]$o.hwnd; $Seconds = [int]$o.seconds
    if ($o.page) { $Page = [switch]::Present }
}

$script:parentProc = $null
if ($Parent) {
    try { $script:parentProc = [System.Diagnostics.Process]::GetProcessById($Parent) } catch { exit }
}

$dark = $Theme -ne "light"
$C = @{
    ACCENT = $Accent
    TINT   = $(if ($dark) { "#C71C1C1E" } else { "#D1F4F4F7" })   # ~78% / 82%: frosted, a little see-through
    RIM    = $(if ($dark) { "#26FFFFFF" } else { "#40FFFFFF" })
    TEXT   = $(if ($dark) { "#FFFFFF" } else { "#1C1C1E" })
    DIM    = $(if ($dark) { "#B0FFFFFF" } else { "#A01C1C1E" })
    ROW    = $(if ($dark) { "#40767680" } else { "#33767680" })
    SEP    = $(if ($dark) { "#30FFFFFF" } else { "#22000000" })
    HOVER  = $(if ($dark) { "#18FFFFFF" } else { "#10000000" })
    SAND   = $(if ($dark) { "#1C1C1E" } else { "#FFFFFF" })
    VEIL   = $(if ($dark) { "#47000000" } else { "#40FFFFFF" })   # over the blurred window
}

# ---- where: exactly over the app's window (pixels). A preview has no app:
# a window-sized area in the middle of the main screen, on top of everything.
function Get-Target {
    if (-not $Hwnd) { return $null }
    $hw = [IntPtr]$Hwnd
    if (-not [ST.Win]::IsWindowVisible($hw) -or [ST.Win]::IsIconic($hw)) { return $null }
    $r = New-Object ST.Win+RECT
    # DWMWA_EXTENDED_FRAME_BOUNDS: the frame you see. GetWindowRect also counts
    # the invisible 7-8 px resize border most (not all) windows have.
    if ([ST.Win]::DwmGetWindowAttribute($hw, 9, [ref]$r, 16) -ne 0) {
        if (-not [ST.Win]::GetWindowRect($hw, [ref]$r)) { return $null }
    }
    if ($r.R - $r.L -lt 200 -or $r.B - $r.T -lt 160) { return $null }
    $frame = New-Object System.Drawing.Rectangle($r.L, $r.T, ($r.R - $r.L), ($r.B - $r.T))
    # square corners when the window has none (maximized, fullscreen)
    $mon = [System.Windows.Forms.Screen]::FromRectangle($frame).Bounds
    $script:square = [ST.Win]::IsZoomed($hw) -or ($frame.Width -ge $mon.Width -and $frame.Height -ge $mon.Height)
    $script:paged = $false
    if ($Page) {
        $pg = Get-PageRect $hw $frame
        if ($pg) {
            $script:paged = $true
            $script:pageTop = $pg.Y - $frame.Y   # remembered: while the browser swaps its page window
            return $pg                           # (tab switch, loading) the popup stays put
        }
        if ($script:pageTop -gt 0) {
            $script:paged = $true
            return New-Object System.Drawing.Rectangle($frame.X, ($frame.Y + $script:pageTop), $frame.Width, ($frame.Height - $script:pageTop))
        }
    }
    return $frame
}
# The page area of a browser window: Chromium's page child window, otherwise
# (Firefox) the web document as UI Automation sees it, cached per window size.
$script:uiaKey = ""; $script:uiaInset = $null; $script:pageTop = 0
function Get-PageRect([IntPtr]$hw, $frame) {
    $c = [ST.Win]::PageRect($hw)
    if ($c.R - $c.L -lt 200 -or $c.B - $c.T -lt 120) {
        $key = "$($frame.Width)x$($frame.Height)"
        if ($script:uiaKey -ne $key) {
            $script:uiaKey = $key; $script:uiaInset = $null
            try {
                Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
                $root = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
                $cond = New-Object System.Windows.Automation.PropertyCondition(
                    [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
                $doc = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
                if ($doc) {
                    $b = $doc.Current.BoundingRectangle
                    $script:uiaInset = @(([int]$b.Left - $frame.X), ([int]$b.Top - $frame.Y),
                        ($frame.Right - [int]$b.Right), ($frame.Bottom - [int]$b.Bottom))
                }
            } catch { }
        }
        if (-not $script:uiaInset) { return $null }
        $i = $script:uiaInset
        $c.L = $frame.X + $i[0]; $c.T = $frame.Y + $i[1]; $c.R = $frame.Right - $i[2]; $c.B = $frame.Bottom - $i[3]
    }
    # only a believable page: inside the window, under its toolbar, most of it
    $c.L = [math]::Max($c.L, $frame.X); $c.R = [math]::Min($c.R, $frame.Right); $c.B = [math]::Min($c.B, $frame.Bottom)
    if ($c.T -lt $frame.Y + 24 -or $c.T -gt $frame.Y + $frame.Height / 2) { return $null }
    if ($c.R - $c.L -lt $frame.Width / 2 -or $c.B - $c.T -lt 120) { return $null }
    # only the top stops at the toolbar: some browsers (Helium) frame the page
    # with a few pixels of border, which would stay sharp at the sides and bottom
    return New-Object System.Drawing.Rectangle($frame.X, $c.T, $frame.Width, ($frame.Bottom - $c.T))
}
$tgt = Get-Target
$preview = -not $tgt
if ($preview) {
    $wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    $pw = [math]::Min($wa.Width, [int]($wa.Width * 0.6)); $ph = [math]::Min($wa.Height, [int]($wa.Height * 0.66))
    $tgt = New-Object System.Drawing.Rectangle(($wa.X + ($wa.Width - $pw) / 2), ($wa.Y + ($wa.Height - $ph) / 2), $pw, $ph)
}

# ---- the backdrop: a small, blurred photo of what's under the popup
function Get-Backdrop([int]$div = 8, [int]$pad = 0) {
    try {
        $want = New-Object System.Drawing.Rectangle(($tgt.X - $pad), ($tgt.Y - $pad), ($tgt.Width + 2 * $pad), ($tgt.Height + 2 * $pad))
        $got = [System.Drawing.Rectangle]::Intersect($want, [System.Windows.Forms.SystemInformation]::VirtualScreen)
        if ($got.Width -le 0 -or $got.Height -le 0) { return $null }
        # photograph the on-screen part already shrunk (a cheap, strong blur)
        $cw = [math]::Max(1, [int]($got.Width / $div)); $ch = [math]::Max(1, [int]($got.Height / $div))
        $hb = [ST.Win]::Snap($got.X, $got.Y, $got.Width, $got.Height, $cw, $ch)
        $cap = [System.Drawing.Image]::FromHbitmap($hb)
        [void][ST.Win]::DeleteObject($hb)
        # lift the colours ~70% like macOS vibrancy
        $sat = 1.7; $lr = 0.3086 * (1 - $sat); $lg = 0.6094 * (1 - $sat); $lb = 0.0820 * (1 - $sat)
        $cm = New-Object System.Drawing.Imaging.ColorMatrix
        $cm.Matrix00 = $lr + $sat; $cm.Matrix01 = $lr; $cm.Matrix02 = $lr
        $cm.Matrix10 = $lg; $cm.Matrix11 = $lg + $sat; $cm.Matrix12 = $lg
        $cm.Matrix20 = $lb; $cm.Matrix21 = $lb; $cm.Matrix22 = $lb + $sat
        $cm.Matrix33 = 1; $cm.Matrix44 = 1
        $ia = New-Object System.Drawing.Imaging.ImageAttributes
        $ia.SetColorMatrix($cm)
        $sw = [math]::Max(1, [int]($want.Width / $div)); $sh = [math]::Max(1, [int]($want.Height / $div))
        $small = New-Object System.Drawing.Bitmap($sw, $sh)
        $g2 = [System.Drawing.Graphics]::FromImage($small)
        $g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBilinear
        $px = [System.Drawing.GraphicsUnit]::Pixel
        $k = $sw / [double]$want.Width
        if ($got.Width -ne $want.Width -or $got.Height -ne $want.Height) {
            # a maximized or fullscreen window's margin is off the screen: fill
            # it with the picture stretched, then put the real pixels on top
            $g2.DrawImage($cap, (New-Object System.Drawing.Rectangle(0, 0, $sw, $sh)), 0, 0, $cap.Width, $cap.Height, $px, $ia)
        }
        $dest = New-Object System.Drawing.Rectangle([int](($got.X - $want.X) * $k), [int](($got.Y - $want.Y) * $k),
            [math]::Max(1, [int][math]::Ceiling($got.Width * $k)), [math]::Max(1, [int][math]::Ceiling($got.Height * $k)))
        $g2.DrawImage($cap, $dest, 0, 0, $cap.Width, $cap.Height, $px, $ia)
        $g2.Dispose(); $ia.Dispose(); $cap.Dispose()
        $hb = $small.GetHbitmap()
        $src = [System.Windows.Interop.Imaging]::CreateBitmapSourceFromHBitmap($hb, [IntPtr]::Zero, [System.Windows.Int32Rect]::Empty,
            [System.Windows.Media.Imaging.BitmapSizeOptions]::FromEmptyOptions())
        [void][ST.Win]::DeleteObject($hb)
        $small.Dispose()
        $src.Freeze()
        return $src
    } catch { return $null }
}
$script:shotW = $tgt.Width; $script:shotH = $tgt.Height   # the size the photos were taken at
$shot = Get-Backdrop 12
$PAD = 60                    # pixels photographed around the window, so its blur doesn't fade at the edges
$haze = Get-Backdrop 20 $PAD  # even softer, for the whole window behind the card

$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent" Topmost="True"
        ShowInTaskbar="False" ResizeMode="NoResize" Title="Time Limit"
        FontFamily="Segoe UI Variable Display, Segoe UI" UseLayoutRounding="True">
  <Window.Resources>
    <ControlTemplate x:Key="Pill" TargetType="Button">
      <Border x:Name="B" Background="{TemplateBinding Background}" CornerRadius="22" Padding="{TemplateBinding Padding}">
        <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <ControlTemplate.Triggers>
        <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.86"/></Trigger>
        <Trigger Property="IsPressed" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.68"/></Trigger>
      </ControlTemplate.Triggers>
    </ControlTemplate>
    <ControlTemplate x:Key="SmallPill" TargetType="Button">
      <Border x:Name="B" Background="{TemplateBinding Background}" CornerRadius="18" Padding="{TemplateBinding Padding}">
        <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <ControlTemplate.Triggers>
        <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.86"/></Trigger>
        <Trigger Property="IsPressed" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.68"/></Trigger>
      </ControlTemplate.Triggers>
    </ControlTemplate>
    <ControlTemplate x:Key="RowTop" TargetType="Button">
      <Border x:Name="B" Background="Transparent" Height="46" CornerRadius="16,16,0,0">
        <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <ControlTemplate.Triggers>
        <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="B" Property="Background" Value="{HOVER}"/></Trigger>
        <Trigger Property="IsPressed" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.6"/></Trigger>
      </ControlTemplate.Triggers>
    </ControlTemplate>
    <ControlTemplate x:Key="RowMid" TargetType="Button">
      <Border x:Name="B" Background="Transparent" Height="46">
        <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <ControlTemplate.Triggers>
        <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="B" Property="Background" Value="{HOVER}"/></Trigger>
        <Trigger Property="IsPressed" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.6"/></Trigger>
      </ControlTemplate.Triggers>
    </ControlTemplate>
    <ControlTemplate x:Key="RowBot" TargetType="Button">
      <Border x:Name="B" Background="Transparent" Height="46" CornerRadius="0,0,16,16">
        <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <ControlTemplate.Triggers>
        <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="B" Property="Background" Value="{HOVER}"/></Trigger>
        <Trigger Property="IsPressed" Value="True"><Setter TargetName="B" Property="Opacity" Value="0.6"/></Trigger>
      </ControlTemplate.Triggers>
    </ControlTemplate>
    <Style x:Key="Primary" TargetType="Button">
      <Setter Property="Template" Value="{StaticResource Pill}"/>
      <Setter Property="Background" Value="{ACCENT}"/>
      <Setter Property="Foreground" Value="#FFFFFF"/>
      <Setter Property="FontSize" Value="15"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="44"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Focusable" Value="False"/>
    </Style>
    <Style x:Key="Secondary" TargetType="Button" BasedOn="{StaticResource Primary}">
      <Setter Property="Background" Value="{ROW}"/>
      <Setter Property="Foreground" Value="{TEXT}"/>
      <Setter Property="FontWeight" Value="Normal"/>
    </Style>
    <Style x:Key="Row" TargetType="Button">
      <Setter Property="Template" Value="{StaticResource RowMid}"/>
      <Setter Property="Foreground" Value="{ACCENT}"/>
      <Setter Property="FontSize" Value="15"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Focusable" Value="False"/>
    </Style>
    <Geometry x:Key="Glass">M7,2 H37 A2.5,2.5 0 0 1 37,7 H35.5 C35.5,17 28,21.5 25,26 C28,30.5 35.5,35 35.5,45 H37 A2.5,2.5 0 0 1 37,50 H7 A2.5,2.5 0 0 1 7,45 H8.5 C8.5,35 16,30.5 19,26 C16,21.5 8.5,17 8.5,7 H7 A2.5,2.5 0 0 1 7,2 Z</Geometry>
    <Geometry x:Key="Sand">M13.5,44.5 C15,38.5 19.5,35.5 22,34.5 C24.5,35.5 29,38.5 30.5,44.5 Z</Geometry>
  </Window.Resources>
  <Grid x:Name="Root">
    <Grid x:Name="BlurHost" IsHitTestVisible="False">
      <Image x:Name="WinBlur" Stretch="Fill" Opacity="0" RenderOptions.BitmapScalingMode="Linear"
             HorizontalAlignment="Left" VerticalAlignment="Top">
        <Image.Effect><BlurEffect Radius="34" KernelType="Gaussian"/></Image.Effect>
      </Image>
    </Grid>
    <Rectangle x:Name="Dim" Fill="{VEIL}" Opacity="0"/>
    <Image x:Name="Backdrop" Stretch="Fill" Opacity="0" RenderOptions.BitmapScalingMode="Linear" IsHitTestVisible="False"
           HorizontalAlignment="Left" VerticalAlignment="Top">
      <Image.Effect><BlurEffect Radius="24" KernelType="Gaussian"/></Image.Effect>
    </Image>
    <Border x:Name="Card" Width="304" CornerRadius="26" Background="{TINT}" BorderBrush="{RIM}" BorderThickness="1"
            Padding="22,26,22,18" HorizontalAlignment="Left" VerticalAlignment="Top" RenderTransformOrigin="0.5,0.5" Opacity="0">
      <Border.LayoutTransform><ScaleTransform x:Name="CardSize" ScaleX="1" ScaleY="1"/></Border.LayoutTransform>
      <Border.RenderTransform><ScaleTransform x:Name="CardScale" ScaleX="0.82" ScaleY="0.82"/></Border.RenderTransform>
      <Border.Effect><DropShadowEffect BlurRadius="50" ShadowDepth="12" Opacity="0.35" Color="#000000"/></Border.Effect>
      <StackPanel>
        <Viewbox Width="38" Height="45" HorizontalAlignment="Center" Margin="0,0,0,14">
          <Canvas Width="44" Height="52">
            <Path Data="{StaticResource Glass}" Fill="{ACCENT}"/>
            <Path Data="{StaticResource Sand}" Fill="{SAND}" Opacity="0.92"/>
          </Canvas>
        </Viewbox>
        <TextBlock x:Name="Title" Text="Time Limit" FontSize="20" FontWeight="SemiBold" Foreground="{TEXT}" HorizontalAlignment="Center"/>
        <TextBlock x:Name="Msg" FontSize="14" Foreground="{DIM}" TextWrapping="Wrap" TextAlignment="Center" Margin="4,6,4,0" LineHeight="19"/>
        <TextBlock x:Name="Count" FontSize="13" Foreground="{DIM}" TextAlignment="Center" Margin="0,10,0,0" Visibility="Collapsed"/>
        <StackPanel x:Name="Main" Margin="0,20,0,0">
          <Button x:Name="BtnA" Style="{StaticResource Primary}" Content="OK"/>
          <Button x:Name="BtnB" Style="{StaticResource Secondary}" Content="Ignore Limit" Margin="0,8,0,0"/>
        </StackPanel>
        <StackPanel x:Name="SheetBox" Visibility="Collapsed" Margin="0,18,0,0">
          <Border CornerRadius="16" Background="{ROW}">
            <StackPanel>
              <Button x:Name="More1" Style="{StaticResource Row}" Template="{StaticResource RowTop}" Content="One More Minute"/>
              <Border Height="1" Background="{SEP}" Margin="14,0"/>
              <Button x:Name="Remind" Style="{StaticResource Row}" Content="Remind Me in 15 Minutes"/>
              <Border Height="1" Background="{SEP}" Margin="14,0"/>
              <Button x:Name="Today" Style="{StaticResource Row}" Template="{StaticResource RowBot}" Content="Ignore Limit for Today"/>
            </StackPanel>
          </Border>
          <Button x:Name="Cancel" Style="{StaticResource Secondary}" Content="Cancel" FontWeight="SemiBold" Margin="0,8,0,0"/>
        </StackPanel>
      </StackPanel>
    </Border>
    <Border x:Name="Pill" Visibility="Collapsed" VerticalAlignment="Top" HorizontalAlignment="Left"
            MinHeight="44" CornerRadius="22" Background="{TINT}" BorderBrush="{RIM}" BorderThickness="1" Padding="16,5,5,5"
            RenderTransformOrigin="0.5,0.5" Opacity="0">
      <Border.RenderTransform><ScaleTransform x:Name="PillScale" ScaleX="0.82" ScaleY="0.82"/></Border.RenderTransform>
      <Border.Effect><DropShadowEffect BlurRadius="30" ShadowDepth="6" Opacity="0.32" Color="#000000"/></Border.Effect>
      <StackPanel Orientation="Horizontal">
        <Viewbox Width="16" Height="19" VerticalAlignment="Center">
          <Canvas Width="44" Height="52">
            <Path Data="{StaticResource Glass}" Fill="{ACCENT}"/>
            <Path Data="{StaticResource Sand}" Fill="{SAND}" Opacity="0.92"/>
          </Canvas>
        </Viewbox>
        <TextBlock x:Name="PillText" FontSize="14" Foreground="{TEXT}" VerticalAlignment="Center" Margin="10,0,14,0"/>
        <Button x:Name="PillBtn" Style="{StaticResource Primary}" Template="{StaticResource SmallPill}" Content="Done" Height="36" Padding="18,0" FontSize="13.5"/>
      </StackPanel>
    </Border>
  </Grid>
</Window>
"@
foreach ($k in $C.Keys) { $xaml = $xaml.Replace("{$k}", $C[$k]) }
$win = [Windows.Markup.XamlReader]::Parse($xaml)
function N([string]$name) { $win.FindName($name) }
$Root = N "Root"; $Dim = N "Dim"; $Backdrop = N "Backdrop"; $WinBlur = N "WinBlur"; $BlurHost = N "BlurHost"
$Card = N "Card"; $CardScale = N "CardScale"; $CardSize = N "CardSize"; $Msg = N "Msg"; $Count = N "Count"; $Title = N "Title"
$Main = N "Main"; $BtnA = N "BtnA"; $BtnB = N "BtnB"; $SheetBox = N "SheetBox"
$Pill = N "Pill"; $PillScale = N "PillScale"; $PillText = N "PillText"; $PillBtn = N "PillBtn"
if ($shot) { $Backdrop.Source = $shot }
if ($haze) { $WinBlur.Source = $haze }

$script:answered = $false
$script:left = $Seconds
$script:step = ""
$script:extraUsed = $false
$script:dip = 1.0          # device pixels per WPF unit on this screen
$script:area = $null       # the app window in WPF units, relative to this screen
$script:timer = New-Object System.Windows.Threading.DispatcherTimer
$script:timer.Interval = [TimeSpan]::FromSeconds(1)

# ---- layout: centre the card on the app's window, sized to it
function Place {
    $s = $script:dip
    $script:area = New-Object System.Windows.Rect(0, 0, ($tgt.Width / $s), ($tgt.Height / $s))
    $a = $script:area
    # the blurred picture is the window plus a margin; its blurry edges fall
    # outside, and the host cuts it to the window's rounded shape
    Size-Glass
    $shape = Get-Shape $a
    $BlurHost.Clip = $shape; $Dim.Clip = $shape
    # a smaller window gets a smaller card (down to 78%), a big one keeps the full size
    $fit = [math]::Min(1.0, [math]::Min(($a.Width - 32) / 340.0, ($a.Height - 32) / 400.0))
    $fit = [math]::Max(0.78, $fit)
    $CardSize.ScaleX = $fit; $CardSize.ScaleY = $fit
    Center
}
function Get-Shape($a) {
    $rad = $(if ($script:square) { 0.0 } else { 8.0 / $script:dip })
    $g = New-Object System.Windows.Media.GeometryGroup
    $g.FillRule = "Nonzero"   # the union of the shapes
    $g.Children.Add((New-Object System.Windows.Media.RectangleGeometry($a, $rad, $rad)))
    if ($script:paged -and $rad -gt 0) {   # the page's top corners are square (the toolbar is above)
        $g.Children.Add((New-Object System.Windows.Media.RectangleGeometry(
            (New-Object System.Windows.Rect($a.X, $a.Y, $a.Width, [math]::Max(0, $a.Height - $rad))))))
    }
    $g.Freeze()
    return $g
}
function Size-Glass {
    # each photo is shown at the size it was taken: a resize leaves it in place
    # (the new edge shows the veil for a moment) until the next photo
    $s = $script:dip; $pd = $PAD / $s
    $Backdrop.Width = $script:shotW / $s; $Backdrop.Height = $script:shotH / $s
    $WinBlur.Margin = New-Object System.Windows.Thickness((-$pd), (-$pd), 0, 0)
    $WinBlur.Width = $script:shotW / $s + 2 * $pd; $WinBlur.Height = $script:shotH / $s + 2 * $pd
}
function Center {
    $a = $script:area
    if (-not $a) { return }
    $Card.Margin = New-Object System.Windows.Thickness(0)   # measured sizes include the margin
    $Pill.Margin = New-Object System.Windows.Thickness(0)
    $Card.Measure((New-Object System.Windows.Size([double]::PositiveInfinity, [double]::PositiveInfinity)))
    $cw = $Card.DesiredSize.Width; $ch = $Card.DesiredSize.Height
    $x = $a.X + ($a.Width - $cw) / 2; $y = $a.Y + ($a.Height - $ch) / 2
    $Card.Margin = New-Object System.Windows.Thickness([math]::Max(8, $x), [math]::Max(8, $y), 0, 0)
    $Pill.Measure((New-Object System.Windows.Size([double]::PositiveInfinity, [double]::PositiveInfinity)))
    $pw = $Pill.DesiredSize.Width
    # a true capsule: ends exactly half the height (a bigger radius squashes the curve)
    $Pill.CornerRadius = New-Object System.Windows.CornerRadius(($Pill.DesiredSize.Height / 2))
    $Pill.Margin = New-Object System.Windows.Thickness([math]::Max(8, $a.X + ($a.Width - $pw) / 2), ($a.Y + 16), 0, 0)
}

# ---- the glass follows the card and pill, frame by frame
function Clip-Glass {
    $group = New-Object System.Windows.Media.GeometryGroup
    $op = 0.0
    foreach ($pair in @(@($Card, 26.0), @($Pill, ($Pill.ActualHeight / 2)))) {
        $el = $pair[0]
        if ($el.Visibility -ne "Visible" -or $el.Opacity -le 0.01 -or $el.ActualWidth -le 0) { continue }
        try {
            $b = $el.TransformToAncestor($Root).TransformBounds((New-Object System.Windows.Rect(0, 0, $el.ActualWidth, $el.ActualHeight)))
        } catch { continue }
        $k = $b.Width / [math]::Max(1.0, $el.ActualWidth)
        $rad = $pair[1] * $k
        $group.Children.Add((New-Object System.Windows.Media.RectangleGeometry($b, $rad, $rad)))
        $op = [math]::Max($op, $el.Opacity)
    }
    $Backdrop.Clip = $group
    $Backdrop.Opacity = $op
}
[System.Windows.Media.CompositionTarget]::add_Rendering({ Clip-Glass })

# ---- motion: a quick scale-up that overshoots a little and settles (iOS alert feel)
function Anim([double]$from, [double]$to, [int]$ms, $ease) {
    $a = New-Object System.Windows.Media.Animation.DoubleAnimation($from, $to, [System.Windows.Duration]([TimeSpan]::FromMilliseconds($ms)))
    if ($ease) { $a.EasingFunction = $ease }
    return $a
}
function Spring([double]$amp) {
    $e = New-Object System.Windows.Media.Animation.BackEase
    $e.Amplitude = $amp
    $e.EasingMode = [System.Windows.Media.Animation.EasingMode]::EaseOut
    return $e
}
function Pop($el, $scale, [double]$from = 0.82, [double]$amp = 0.42, [int]$ms = 400) {
    $el.Visibility = "Visible"
    $s = Spring $amp
    $scale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleXProperty, (Anim $from 1 $ms $s))
    $scale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleYProperty, (Anim $from 1 $ms $s))
    $el.BeginAnimation([System.Windows.UIElement]::OpacityProperty, (Anim $el.Opacity 1 150 $null))
}
function Shrink($el, $scale, [scriptblock]$after) {
    $e = New-Object System.Windows.Media.Animation.QuadraticEase
    $e.EasingMode = [System.Windows.Media.Animation.EasingMode]::EaseIn
    $fade = Anim 1 0 150 $e
    if ($after) { $fade.add_Completed($after) }
    $scale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleXProperty, (Anim 1 0.9 150 $e))
    $scale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleYProperty, (Anim 1 0.9 150 $e))
    $el.BeginAnimation([System.Windows.UIElement]::OpacityProperty, $fade)
}
function DimTo([double]$v) {
    # the app's window blurs and darkens together (Safari's Time Limit look)
    $Dim.BeginAnimation([System.Windows.UIElement]::OpacityProperty, (Anim $Dim.Opacity $v 220 $null))
    $WinBlur.BeginAnimation([System.Windows.UIElement]::OpacityProperty, (Anim $WinBlur.Opacity $v 260 $null))
}

function Finish([string]$answer) {
    if ($script:answered) { return }
    $script:answered = $true
    $script:timer.Stop()
    [Console]::Out.WriteLine($answer)
    [Console]::Out.Flush()
    DimTo 0
    $close = { $win.Close() }
    if ($Pill.Visibility -eq "Visible") { Shrink $Pill $PillScale $close } else { Shrink $Card $CardScale $close }
}

function Clock([int]$s) { if ($s -ge 60) { "{0}:{1:00}" -f [math]::Floor($s / 60), ($s % 60) } else { "$s s" } }
$dot = [char]0x00B7

# ---- phases
function Show-Card([string]$body, [string]$a, [string]$b, [bool]$countdown) {
    $Pill.Visibility = "Collapsed"
    $Msg.Text = $body
    $BtnA.Content = $a
    if ($b) { $BtnB.Content = $b; $BtnB.Visibility = "Visible" } else { $BtnB.Visibility = "Collapsed" }
    $Main.Visibility = "Visible"; $SheetBox.Visibility = "Collapsed"
    $Count.Visibility = $(if ($countdown) { "Visible" } else { "Collapsed" })
    $Dim.IsHitTestVisible = $true
    $Card.Visibility = "Visible"   # a collapsed card measures 0 wide: show it (still clear) before centring
    Center
    DimTo 1
    Pop $Card $CardScale
}
function Show-Pill([string]$button) {
    $Dim.IsHitTestVisible = $false     # see-through from here: clicks reach the app underneath
    DimTo 0
    if ($Card.Visibility -eq "Visible" -and $Card.Opacity -gt 0) {
        Shrink $Card $CardScale { $Card.Visibility = "Collapsed" }
    }
    if ($button) { $PillBtn.Content = $button; $PillBtn.Visibility = "Visible" } else { $PillBtn.Visibility = "Collapsed" }
    $Pill.Visibility = "Visible"   # measured while collapsed it is 0 wide and sits right of centre
    Center
    Pop $Pill $PillScale 0.7 0.5 420
}
function Update-Text {
    $t = Clock $script:left
    switch ($script:step) {
        "strict"   { $Count.Text = "Closing in $t" }
        "save"     { $Count.Text = "Closes in $t"; $PillText.Text = "Save your work  $dot  $App closes in $t" }
        "finished" { $Count.Text = "Closing in $t" }
        "extra"    { $PillText.Text = "$App closes in $t" }
    }
    if ($Pill.Visibility -eq "Visible") { Center }   # the countdown changes the pill's width
}
function Start-Phase([string]$p, [int]$secs) {
    $script:step = $p
    $script:left = $secs
    Update-Text
    $script:timer.Start()
}

$script:timer.add_Tick({
    $script:left -= 1
    if ($script:left -le 0) {
        $script:timer.Stop()
        switch ($script:step) {
            "save"     { $script:step = "finished"; Show-Card "Did you save your work? $App closes now." "Yes, close $App" "15 more seconds" $true; Start-Phase "finished" 15 }
            "toast"    { Finish "exit" }
            default    { Finish "close" }
        }
        return
    }
    Update-Text
})

$BtnA.add_Click({
    switch ($script:step) {
        "ask"      { Finish "ok" }
        "save"     { Show-Pill "Done" }          # "Save my work": step aside, keep counting
        default    { Finish "close" }            # strict OK, finished Yes
    }
})
$BtnB.add_Click({
    switch ($script:step) {
        "ask" {
            $Main.Visibility = "Collapsed"; $SheetBox.Visibility = "Visible"
            Center
            Pop $Card $CardScale 0.96 0.6 320
        }
        "save"     { Finish "close" }            # "Close now"
        "finished" {
            if (-not $script:extraUsed) {
                $script:extraUsed = $true
                $script:timer.Stop()
                Show-Pill "Done"
                Start-Phase "extra" 15
            }
        }
    }
})
(N "Cancel").add_Click({ $SheetBox.Visibility = "Collapsed"; $Main.Visibility = "Visible"; Center; Pop $Card $CardScale 0.96 0.6 320 })
(N "More1").add_Click({ Finish "ignore:more1" })
(N "Remind").add_Click({ Finish "ignore:remind15" })
(N "Today").add_Click({ Finish "ignore:today" })
$PillBtn.add_Click({ Finish "close" })
$win.add_KeyDown({
    param($s, $e)
    if ($e.Key -eq "Return" -and $script:step -eq "ask") { Finish "ok" }
    if ($e.Key -eq "Escape" -and $SheetBox.Visibility -eq "Visible") { $SheetBox.Visibility = "Collapsed"; $Main.Visibility = "Visible"; Center }
})
$win.add_Closed({ if (-not $script:answered) { [Console]::Out.WriteLine("exit"); [Console]::Out.Flush() } })

function Begin {
    switch ($Kind) {
        "ask" {
            $script:step = "ask"
            Show-Card "You've reached your limit on $App." "OK" "Ignore Limit" $false
        }
        "strict" {
            Show-Card "You've reached your limit on $App. It closes now." "OK" "" $true
            Start-Phase "strict" $Seconds
        }
        "again" {
            Show-Card "You've reached today's limit on $App. It stays closed until midnight." "OK" "" $true
            Start-Phase "strict" $Seconds
        }
        "save" {
            Show-Card "You've reached your limit on $App. Save your work now; it closes when the time is up." "Save my work" "Close now" $true
            Start-Phase "save" $Seconds
        }
        "toast" {
            $win.ShowActivated = $false
            $Dim.IsHitTestVisible = $false
            $PillText.Text = "$Seconds minutes left on $App today"
            Show-Pill ""
            $script:step = "toast"; $script:left = 5; $script:timer.Start()
        }
    }
}

# ---- render a phase to a PNG (for checking the design without showing it)
if ($Render) {
    $W = $tgt.Width; $H = $tgt.Height
    $Root.Width = $W; $Root.Height = $H
    Place
    $Dim.Opacity = 1
    $WinBlur.Opacity = 1
    switch ($Phase) {
        "sheet"    { $Msg.Text = "You've reached your limit on $App."; $Main.Visibility = "Collapsed"; $SheetBox.Visibility = "Visible" }
        "pill"     { $Card.Visibility = "Collapsed"; $Dim.Opacity = 0.0; $WinBlur.Opacity = 0.0; $Pill.Visibility = "Visible"; $Pill.Opacity = 1; $PillScale.ScaleX = 1; $PillScale.ScaleY = 1; $PillText.Text = "Save your work  $dot  $App closes in 24 s" }
        "finished" { $Msg.Text = "Did you save your work? $App closes now."; $BtnA.Content = "Yes, close $App"; $BtnB.Content = "15 more seconds"; $Count.Visibility = "Visible"; $Count.Text = "Closing in 12 s" }
        "strict"   { $Msg.Text = "You've reached your limit on $App. It closes now."; $BtnB.Visibility = "Collapsed"; $Count.Visibility = "Visible"; $Count.Text = "Closing in 15 s" }
        default    { $Msg.Text = "You've reached your limit on $App." }
    }
    if ($Phase -ne "pill") { $Card.Opacity = 1; $CardScale.ScaleX = 1; $CardScale.ScaleY = 1 }
    Center
    $Root.Measure((New-Object System.Windows.Size($W, $H)))
    $Root.Arrange((New-Object System.Windows.Rect(0, 0, $W, $H)))
    $Root.UpdateLayout()
    Clip-Glass
    $Root.UpdateLayout()
    # what's behind the window, then the popup over it
    $visual = New-Object System.Windows.Media.DrawingVisual
    $dc = $visual.RenderOpen()
    $sharp = Get-Backdrop 1
    if ($sharp) { $dc.DrawImage($sharp, (New-Object System.Windows.Rect(0, 0, $W, $H))) }
    $dc.DrawRectangle((New-Object System.Windows.Media.VisualBrush($Root)), $null, (New-Object System.Windows.Rect(0, 0, $W, $H)))
    $dc.Close()
    $bmp = New-Object System.Windows.Media.Imaging.RenderTargetBitmap($W, $H, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($visual)
    $enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $fs = [System.IO.File]::Create($Render); $enc.Save($fs); $fs.Close()
    exit
}

# ---- sit exactly on the app's window, owned by it
function Fit-Window {
    $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
    if (-not $h -or $h -eq [IntPtr]::Zero) { return }
    $after = $(if ($preview) { [IntPtr](-1) } else { [IntPtr]::Zero })     # preview: topmost
    $flags = $(if ($preview) { 0x0010 } else { 0x0014 })                   # NOACTIVATE (+ NOZORDER when owned)
    [void][ST.Win]::SetWindowPos($h, $after, $tgt.X, $tgt.Y, $tgt.Width, $tgt.Height, $flags)
    $dpi = [ST.Win]::GetDpiForWindow($h)
    if ($dpi -gt 0) { $script:dip = $dpi / 96.0 }
    Place
}
$win.add_SourceInitialized({
    $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
    if ($Kind -eq "toast") {  # no buttons: every click goes to the app underneath
        $ex = [ST.Win]::GetWindowLong($h, -20)
        [void][ST.Win]::SetWindowLong($h, -20, ($ex -bor 0x20 -bor 0x08000000 -bor 0x80))  # TRANSPARENT, NOACTIVATE, TOOLWINDOW
    }
    Fit-Window
})
$win.add_DpiChanged({ Fit-Window })
$win.add_ContentRendered({
    if ($Kind -ne "toast") {
        $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
        [void][ST.Win]::SetForegroundWindow($h)
    }
    Begin
})

# ---- follow the app's window: moved or resized -> refit; hidden -> hide too
$script:nextShot = [DateTime]::Now.AddSeconds(1)
$script:shooting = $false
function Refresh-Glass {
    # Photograph what's under us without photographing ourselves: hide this
    # window from screen capture for a moment (screenshots still show it).
    $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
    if (-not [ST.Win]::SetWindowDisplayAffinity($h, 0x11)) { return }   # WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+)
    $script:shooting = $true
    $t = New-Object System.Windows.Threading.DispatcherTimer
    $t.Interval = [TimeSpan]::FromMilliseconds(60)
    $t.add_Tick({
        param($sender, $e)
        $sender.Stop()
        $s1 = Get-Backdrop 12; $s2 = Get-Backdrop 20 $PAD
        if ($s1) { $Backdrop.Source = $s1 }
        if ($s2) { $WinBlur.Source = $s2 }
        if ($s1 -or $s2) { $script:shotW = $tgt.Width; $script:shotH = $tgt.Height; Size-Glass }
        $hh = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
        [void][ST.Win]::SetWindowDisplayAffinity($hh, 0)
        $script:shooting = $false
    })
    $t.Start()
}
$follow = New-Object System.Windows.Threading.DispatcherTimer
$follow.Interval = [TimeSpan]::FromMilliseconds(16)     # cheap: real work only when Windows says so
$script:nextPoll = [DateTime]::Now
$follow.add_Tick({
    $t = [DateTime]::Now
    if (-not [ST.Win]::Moved -and $t -lt $script:nextPoll) {
        if (-not $script:shooting -and $t -ge $script:nextShot -and -not $preview -and -not $script:answered -and
            $win.Visibility -eq "Visible" -and ($Dim.Opacity -gt 0.05 -or $Card.Opacity -gt 0.05 -or $Pill.Opacity -gt 0.05)) {
            $script:nextShot = $t.AddSeconds(1)
            Refresh-Glass
        }
        return
    }
    [ST.Win]::Moved = $false
    $script:nextPoll = $t.AddMilliseconds(250)          # and a plain check now and then
    if ($script:parentProc -and $script:parentProc.HasExited) {   # nobody would read the answer
        $script:answered = $true; $win.Close(); return
    }
    if ($preview -or $script:answered) { return }
    if (-not [ST.Win]::IsWindow([IntPtr]$Hwnd)) { $win.Close(); return }   # the app closed: nothing left to ask
    $now = Get-Target
    if (-not $now) {                      # minimized or hidden (in the tray): out of the way
        if ($win.Visibility -eq "Visible") { $win.Visibility = "Hidden" }
        return
    }
    if ($win.Visibility -ne "Visible") { $win.Visibility = "Visible"; $script:nextShot = [DateTime]::Now }
    if ($now.X -ne $tgt.X -or $now.Y -ne $tgt.Y -or $now.Width -ne $tgt.Width -or $now.Height -ne $tgt.Height) {
        $script:tgt = $now
        Fit-Window
        $soon = [DateTime]::Now.AddMilliseconds(150)      # a fresh blur soon, also while it's still being dragged
        if ($script:nextShot -gt $soon) { $script:nextShot = $soon }
        return
    }
    if (-not $script:shooting -and [DateTime]::Now -ge $script:nextShot -and ($Dim.Opacity -gt 0.05 -or $Card.Opacity -gt 0.05 -or $Pill.Opacity -gt 0.05)) {
        $script:nextShot = [DateTime]::Now.AddSeconds(1)
        Refresh-Glass
    }
})
if (-not $preview) {
    (New-Object System.Windows.Interop.WindowInteropHelper($win)).Owner = [IntPtr]$Hwnd
    $win.Topmost = $false
    try { [ST.Win]::Watch([IntPtr]$Hwnd) } catch { }   # without it, the 250 ms check still follows
}
$follow.Start()
if ($script:wpf) { $wpf = $script:wpf } else { $wpf = New-Object System.Windows.Application }
$wpf.ShutdownMode = "OnMainWindowClose"
[void]$wpf.Run($win)
