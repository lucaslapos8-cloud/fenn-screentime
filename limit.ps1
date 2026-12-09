# Screen Time's limit popup: an iOS-style "Time Limit" card over the app's
# screen, or a small pill at the top of it. main.py starts one per popup and
# reads one answer line from stdout:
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
# -Render <png> draws a phase to a file instead of showing it (for checks).
param(
    [string]$Kind = "ask",
    [string]$App = "this app",
    [string]$Accent = "#0A84FF",
    [string]$Theme = "dark",
    [long]$Hwnd = 0,
    [int]$Seconds = 15,
    [string]$Render = "",
    [string]$Phase = ""
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms
Add-Type -Namespace ST -Name Win -MemberDefinition @"
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
[DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
"@

$dark = $Theme -ne "light"
$C = @{
    ACCENT = $Accent
    CARD   = $(if ($dark) { "#F21C1C1E" } else { "#F7F9F9FB" })
    TEXT   = $(if ($dark) { "#FFFFFF" } else { "#1C1C1E" })
    DIM    = $(if ($dark) { "#A8FFFFFF" } else { "#A01C1C1E" })
    ROW    = $(if ($dark) { "#2C2C2E" } else { "#E9E9EE" })
    SEP    = $(if ($dark) { "#38FFFFFF" } else { "#22000000" })
    HOVER  = $(if ($dark) { "#14FFFFFF" } else { "#0C000000" })
    SAND   = $(if ($dark) { "#1C1C1E" } else { "#FFFFFF" })
}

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
    <ControlTemplate x:Key="RowT" TargetType="Button">
      <Border x:Name="B" Background="Transparent" Height="46">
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
      <Setter Property="Template" Value="{StaticResource RowT}"/>
      <Setter Property="Foreground" Value="{ACCENT}"/>
      <Setter Property="FontSize" Value="15"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Focusable" Value="False"/>
    </Style>
    <Geometry x:Key="Glass">M7,2 H37 A2.5,2.5 0 0 1 37,7 H35.5 C35.5,17 28,21.5 25,26 C28,30.5 35.5,35 35.5,45 H37 A2.5,2.5 0 0 1 37,50 H7 A2.5,2.5 0 0 1 7,45 H8.5 C8.5,35 16,30.5 19,26 C16,21.5 8.5,17 8.5,7 H7 A2.5,2.5 0 0 1 7,2 Z</Geometry>
    <Geometry x:Key="Sand">M13.5,44.5 C15,38.5 19.5,35.5 22,34.5 C24.5,35.5 29,38.5 30.5,44.5 Z</Geometry>
  </Window.Resources>
  <Grid x:Name="Root">
    <Border x:Name="Dim" Background="#66000000" Opacity="0"/>
    <Border x:Name="Card" Width="304" CornerRadius="26" Background="{CARD}" Padding="22,26,22,18"
            HorizontalAlignment="Center" VerticalAlignment="Center" RenderTransformOrigin="0.5,0.5" Opacity="0">
      <Border.RenderTransform><ScaleTransform x:Name="CardScale" ScaleX="0.82" ScaleY="0.82"/></Border.RenderTransform>
      <Border.Effect><DropShadowEffect BlurRadius="48" ShadowDepth="10" Opacity="0.42" Color="#000000"/></Border.Effect>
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
          <Border CornerRadius="16" Background="{ROW}" ClipToBounds="True">
            <StackPanel>
              <Button x:Name="More1" Style="{StaticResource Row}" Content="One More Minute"/>
              <Border Height="1" Background="{SEP}" Margin="14,0"/>
              <Button x:Name="Remind" Style="{StaticResource Row}" Content="Remind Me in 15 Minutes"/>
              <Border Height="1" Background="{SEP}" Margin="14,0"/>
              <Button x:Name="Today" Style="{StaticResource Row}" Content="Ignore Limit for Today"/>
            </StackPanel>
          </Border>
          <Button x:Name="Cancel" Style="{StaticResource Secondary}" Content="Cancel" FontWeight="SemiBold" Margin="0,8,0,0"/>
        </StackPanel>
      </StackPanel>
    </Border>
    <Border x:Name="Pill" Visibility="Collapsed" VerticalAlignment="Top" HorizontalAlignment="Center" Margin="0,22,0,0"
            CornerRadius="26" Background="{CARD}" Padding="16,9,9,9" RenderTransformOrigin="0.5,0.5" Opacity="0">
      <Border.RenderTransform><ScaleTransform x:Name="PillScale" ScaleX="0.82" ScaleY="0.82"/></Border.RenderTransform>
      <Border.Effect><DropShadowEffect BlurRadius="30" ShadowDepth="6" Opacity="0.4" Color="#000000"/></Border.Effect>
      <StackPanel Orientation="Horizontal">
        <Viewbox Width="16" Height="19" VerticalAlignment="Center">
          <Canvas Width="44" Height="52">
            <Path Data="{StaticResource Glass}" Fill="{ACCENT}"/>
            <Path Data="{StaticResource Sand}" Fill="{SAND}" Opacity="0.92"/>
          </Canvas>
        </Viewbox>
        <TextBlock x:Name="PillText" FontSize="14" Foreground="{TEXT}" VerticalAlignment="Center" Margin="10,0,14,0"/>
        <Button x:Name="PillBtn" Style="{StaticResource Primary}" Content="Done" Height="34" Padding="18,0" FontSize="13.5"/>
      </StackPanel>
    </Border>
  </Grid>
</Window>
"@
foreach ($k in $C.Keys) { $xaml = $xaml.Replace("{$k}", $C[$k]) }
$win = [Windows.Markup.XamlReader]::Parse($xaml)
function N([string]$name) { $win.FindName($name) }
$Dim = N "Dim"; $Card = N "Card"; $CardScale = N "CardScale"; $Msg = N "Msg"; $Count = N "Count"; $Title = N "Title"
$Main = N "Main"; $BtnA = N "BtnA"; $BtnB = N "BtnB"; $SheetBox = N "SheetBox"
$Pill = N "Pill"; $PillScale = N "PillScale"; $PillText = N "PillText"; $PillBtn = N "PillBtn"

$script:answered = $false
$script:left = $Seconds
$script:step = ""
$script:extraUsed = $false
$script:timer = New-Object System.Windows.Threading.DispatcherTimer
$script:timer.Interval = [TimeSpan]::FromSeconds(1)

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
function DimTo([double]$v) { $Dim.BeginAnimation([System.Windows.UIElement]::OpacityProperty, (Anim $Dim.Opacity $v 200 $null)) }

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

# ---- phases
function Show-Card([string]$body, [string]$a, [string]$b, [bool]$countdown) {
    $Pill.Visibility = "Collapsed"
    $Msg.Text = $body
    $BtnA.Content = $a
    if ($b) { $BtnB.Content = $b; $BtnB.Visibility = "Visible" } else { $BtnB.Visibility = "Collapsed" }
    $Main.Visibility = "Visible"; $SheetBox.Visibility = "Collapsed"
    $Count.Visibility = $(if ($countdown) { "Visible" } else { "Collapsed" })
    $Dim.IsHitTestVisible = $true
    DimTo 1
    Pop $Card $CardScale
}
function Show-Pill([string]$button) {
    $Dim.IsHitTestVisible = $false     # transparent from here: clicks reach the app underneath
    DimTo 0
    if ($Card.Visibility -eq "Visible" -and $Card.Opacity -gt 0) {
        Shrink $Card $CardScale { $Card.Visibility = "Collapsed" }
    }
    if ($button) { $PillBtn.Content = $button; $PillBtn.Visibility = "Visible" } else { $PillBtn.Visibility = "Collapsed" }
    Pop $Pill $PillScale 0.7 0.5 420
}
function Update-Text {
    $t = Clock $script:left
    switch ($script:step) {
        "strict"   { $Count.Text = "Closing in $t" }
        "save"     { $Count.Text = "Closes in $t"; $PillText.Text = "Save your work  $([char]0x00B7)  $App closes in $t" }
        "finished" { $Count.Text = "Closing in $t" }
        "extra"    { $PillText.Text = "$App closes in $t" }
    }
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
(N "Cancel").add_Click({ $SheetBox.Visibility = "Collapsed"; $Main.Visibility = "Visible"; Pop $Card $CardScale 0.96 0.6 320 })
(N "More1").add_Click({ Finish "ignore:more1" })
(N "Remind").add_Click({ Finish "ignore:remind15" })
(N "Today").add_Click({ Finish "ignore:today" })
$PillBtn.add_Click({ Finish "close" })
$win.add_KeyDown({
    param($s, $e)
    if ($e.Key -eq "Return" -and $script:step -eq "ask") { Finish "ok" }
    if ($e.Key -eq "Escape" -and $SheetBox.Visibility -eq "Visible") { $SheetBox.Visibility = "Collapsed"; $Main.Visibility = "Visible" }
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
    $Root = N "Root"
    $Dim.Opacity = 1
    switch ($Phase) {
        "sheet"    { $Msg.Text = "You've reached your limit on $App."; $Main.Visibility = "Collapsed"; $SheetBox.Visibility = "Visible" }
        "pill"     { $Card.Visibility = "Collapsed"; $Dim.Opacity = 0.0; $Pill.Visibility = "Visible"; $Pill.Opacity = 1; $PillScale.ScaleX = 1; $PillScale.ScaleY = 1; $PillText.Text = "Save your work  $([char]0x00B7)  $App closes in 24 s" }
        "finished" { $Msg.Text = "Did you save your work? $App closes now."; $BtnA.Content = "Yes, close $App"; $BtnB.Content = "15 more seconds"; $Count.Visibility = "Visible"; $Count.Text = "Closing in 12 s" }
        "strict"   { $Msg.Text = "You've reached your limit on $App. It closes now."; $BtnB.Visibility = "Collapsed"; $Count.Visibility = "Visible"; $Count.Text = "Closing in 15 s" }
        default    { $Msg.Text = "You've reached your limit on $App." }
    }
    if ($Phase -ne "pill") { $Card.Opacity = 1; $CardScale.ScaleX = 1; $CardScale.ScaleY = 1 }
    $win.Width = 640; $win.Height = 520
    $Root.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString($(if ($dark) { "#FF3A3F4A" } else { "#FFB8C4D6" })))
    $Root.Measure((New-Object System.Windows.Size(640, 520)))
    $Root.Arrange((New-Object System.Windows.Rect(0, 0, 640, 520)))
    $Root.UpdateLayout()
    $bmp = New-Object System.Windows.Media.Imaging.RenderTargetBitmap(1280, 1040, 192, 192, [System.Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($Root)
    $enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $fs = [System.IO.File]::Create($Render); $enc.Save($fs); $fs.Close()
    exit
}

# ---- cover the app's screen (pixels, so mixed-DPI setups line up)
$win.add_SourceInitialized({
    $scr = if ($Hwnd) { [System.Windows.Forms.Screen]::FromHandle([IntPtr]$Hwnd) } else { [System.Windows.Forms.Screen]::PrimaryScreen }
    $b = $scr.Bounds
    $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
    [void][ST.Win]::SetWindowPos($h, [IntPtr](-1), $b.X, $b.Y, $b.Width, $b.Height, 0x0010)  # TOPMOST, NOACTIVATE
    if ($Kind -eq "toast") {  # no buttons: every click goes to the app underneath
        $ex = [ST.Win]::GetWindowLong($h, -20)
        [void][ST.Win]::SetWindowLong($h, -20, ($ex -bor 0x20 -bor 0x08000000 -bor 0x80))  # TRANSPARENT, NOACTIVATE, TOOLWINDOW
    }
})
$win.add_ContentRendered({
    if ($Kind -ne "toast") {
        $h = (New-Object System.Windows.Interop.WindowInteropHelper($win)).Handle
        [void][ST.Win]::SetForegroundWindow($h)
    }
    Begin
})
$wpf = New-Object System.Windows.Application
$wpf.ShutdownMode = "OnMainWindowClose"
[void]$wpf.Run($win)
