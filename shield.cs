// Screen Time's native shield: the "Time Limit" popups as one resident
// program. main.py compiles this file on the user's PC with the C# compiler
// that ships with Windows (.NET Framework 4, C# 5) and keeps it running while
// limits are set, so a popup is a window that's ready at once instead of a
// PowerShell script starting up. limit.ps1 does the same in PowerShell and is
// the fallback when this can't be built.
//
// Talks line by line:
//   in:  show|<id>|<kind>|<accent>|<theme>|<hwnd>|<seconds>|<page 0/1>|<base64 utf-8 app name>
//        close|<id>        quit
//   out: ready             a|<id>|<answer>
// Kinds: ask, strict, save, again, toast. Answers: ok, ignore:more1,
// ignore:remind15, ignore:today, close, exit (went away without an answer).
// --parent <pid>: ends with the plugin.
//
// The glass: Windows can't blur another program's window for us, so what's
// under a popup is photographed (already shrunk), saturated, blurred by WPF
// and shown inside the card / over the window. Popups follow their window
// through WinEvents (moved, resized, shown, hidden, minimized) at once.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Drawing = System.Drawing;

static class Native {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
    [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
    [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetWindowDisplayAffinity(IntPtr h, uint affinity);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr p, EnumProc cb, IntPtr l);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    public delegate void WinEventProc(IntPtr hook, uint ev, IntPtr hwnd, int idObject, int idChild, uint thread, uint time);
    [DllImport("user32.dll")] public static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr mod, WinEventProc proc, uint pid, uint tid, uint flags);
    [DllImport("user32.dll")] public static extern bool UnhookWinEvent(IntPtr hook);
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleBitmap(IntPtr dc, int w, int h);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern int SetStretchBltMode(IntPtr dc, int mode);
    [DllImport("gdi32.dll")] static extern bool SetBrushOrgEx(IntPtr dc, int x, int y, IntPtr p);
    [DllImport("gdi32.dll")] static extern bool StretchBlt(IntPtr d, int dx, int dy, int dw, int dh, IntPtr s, int sx, int sy, int sw, int sh, uint rop);

    // A screen area photographed straight into a small picture (averaged while shrinking).
    public static IntPtr Snap(int x, int y, int w, int h, int dw, int dh) {
        IntPtr scr = GetDC(IntPtr.Zero);
        IntPtr mem = CreateCompatibleDC(scr);
        IntPtr bmp = CreateCompatibleBitmap(scr, dw, dh);
        IntPtr old = SelectObject(mem, bmp);
        SetStretchBltMode(mem, 4);                 // HALFTONE
        SetBrushOrgEx(mem, 0, 0, IntPtr.Zero);
        StretchBlt(mem, 0, 0, dw, dh, scr, x, y, w, h, 0x00CC0020);
        SelectObject(mem, old);
        DeleteDC(mem);
        ReleaseDC(IntPtr.Zero, scr);
        return bmp;
    }

    // Chromium browsers: the visible page of the active tab is a child window.
    public static RECT PageRect(IntPtr top) {
        RECT best = new RECT(); long area = 0;
        EnumChildWindows(top, delegate(IntPtr h, IntPtr l) {
            StringBuilder sb = new StringBuilder(64);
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
}

class Popup {
    public int Id;
    public string Kind, App, Accent;
    public bool Dark, Page, Preview;
    public IntPtr Hwnd;
    public uint Pid;
    public int Seconds;
    public Window Win;

    Drawing.Rectangle tgt;
    bool square, paged;
    int pageTop;
    string uiaKey = "";
    int[] uiaInset;
    int shotW, shotH;
    double dip = 1.0;
    Rect area;
    bool hasArea;
    bool answered;
    int left;
    string step = "";
    bool extraUsed;
    bool shooting;
    bool refitQueued;
    DateTime nextShot = DateTime.Now.AddSeconds(1);
    DateTime nextPoll = DateTime.Now;
    DispatcherTimer timer, follow;
    IntPtr[] hooks = new IntPtr[0];
    const int PAD = 60;   // pixels photographed around the window, so its blur doesn't fade at the edges

    Grid Root, BlurHost;
    Rectangle Dim;
    Image Backdrop, WinBlur;
    Border Card, Pill;
    ScaleTransform CardScale, CardSize, PillScale;
    TextBlock Msg, Count, PillText;
    StackPanel Main, SheetBox;
    Button BtnA, BtnB, PillBtn;

    // ---- where: exactly over the app's window (pixels); a preview has no app
    bool GetTarget(out Drawing.Rectangle result) {
        result = Drawing.Rectangle.Empty;
        if (Hwnd == IntPtr.Zero) return false;
        if (!Native.IsWindowVisible(Hwnd) || Native.IsIconic(Hwnd)) return false;
        Native.RECT r;
        // DWMWA_EXTENDED_FRAME_BOUNDS: the frame you see (GetWindowRect adds an invisible border)
        if (Native.DwmGetWindowAttribute(Hwnd, 9, out r, 16) != 0) {
            if (!Native.GetWindowRect(Hwnd, out r)) return false;
        }
        if (r.R - r.L < 200 || r.B - r.T < 160) return false;
        Drawing.Rectangle frame = new Drawing.Rectangle(r.L, r.T, r.R - r.L, r.B - r.T);
        Drawing.Rectangle mon = System.Windows.Forms.Screen.FromRectangle(frame).Bounds;
        square = Native.IsZoomed(Hwnd) || (frame.Width >= mon.Width && frame.Height >= mon.Height);
        paged = false;
        if (Page) {
            Drawing.Rectangle pg;
            if (GetPageRect(frame, out pg)) {
                paged = true;
                pageTop = pg.Y - frame.Y;      // remembered: while the browser swaps its page window the popup stays put
                result = pg;
                return true;
            }
            if (pageTop > 0) {
                paged = true;
                result = new Drawing.Rectangle(frame.X, frame.Y + pageTop, frame.Width, frame.Height - pageTop);
                return true;
            }
        }
        result = frame;
        return true;
    }

    // The page of a browser window: Chromium's page child window, otherwise
    // (Firefox) the web document as UI Automation sees it, cached per window size.
    bool GetPageRect(Drawing.Rectangle frame, out Drawing.Rectangle result) {
        result = Drawing.Rectangle.Empty;
        Native.RECT c = Native.PageRect(Hwnd);
        if (c.R - c.L < 200 || c.B - c.T < 120) {
            string key = frame.Width + "x" + frame.Height;
            if (uiaKey != key) {
                uiaKey = key; uiaInset = null;
                try { uiaInset = UiaInset(frame); } catch { }
            }
            if (uiaInset == null) return false;
            c.L = frame.X + uiaInset[0]; c.T = frame.Y + uiaInset[1];
            c.R = frame.Right - uiaInset[2]; c.B = frame.Bottom - uiaInset[3];
        }
        c.L = Math.Max(c.L, frame.X); c.R = Math.Min(c.R, frame.Right); c.B = Math.Min(c.B, frame.Bottom);
        if (c.T < frame.Y + 24 || c.T > frame.Y + frame.Height / 2) return false;
        if (c.R - c.L < frame.Width / 2 || c.B - c.T < 120) return false;
        // only the top stops at the toolbar: some browsers frame the page with a
        // few pixels of border, which would stay sharp at the sides and bottom
        result = new Drawing.Rectangle(frame.X, c.T, frame.Width, frame.Bottom - c.T);
        return true;
    }

    int[] UiaInset(Drawing.Rectangle frame) {
        var root = System.Windows.Automation.AutomationElement.FromHandle(Hwnd);
        var cond = new System.Windows.Automation.PropertyCondition(
            System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Document);
        var doc = root.FindFirst(System.Windows.Automation.TreeScope.Descendants, cond);
        if (doc == null) return null;
        Rect b = doc.Current.BoundingRectangle;
        return new int[] { (int)b.Left - frame.X, (int)b.Top - frame.Y, frame.Right - (int)b.Right, frame.Bottom - (int)b.Bottom };
    }

    // ---- the backdrop: a small, saturated photo of what's under the popup
    BitmapSource GetBackdrop(int div, int pad) {
        try {
            var want = new Drawing.Rectangle(tgt.X - pad, tgt.Y - pad, tgt.Width + 2 * pad, tgt.Height + 2 * pad);
            var got = Drawing.Rectangle.Intersect(want, System.Windows.Forms.SystemInformation.VirtualScreen);
            if (got.Width <= 0 || got.Height <= 0) return null;
            int cw = Math.Max(1, got.Width / div), ch = Math.Max(1, got.Height / div);
            IntPtr hb = Native.Snap(got.X, got.Y, got.Width, got.Height, cw, ch);
            Drawing.Image cap = Drawing.Image.FromHbitmap(hb);
            Native.DeleteObject(hb);
            // lift the colours ~70% like macOS vibrancy
            float sat = 1.7f, lr = 0.3086f * (1 - sat), lg = 0.6094f * (1 - sat), lb = 0.0820f * (1 - sat);
            var cm = new Drawing.Imaging.ColorMatrix(new float[][] {
                new float[] { lr + sat, lr, lr, 0, 0 },
                new float[] { lg, lg + sat, lg, 0, 0 },
                new float[] { lb, lb, lb + sat, 0, 0 },
                new float[] { 0, 0, 0, 1, 0 },
                new float[] { 0, 0, 0, 0, 1 } });
            var ia = new Drawing.Imaging.ImageAttributes();
            ia.SetColorMatrix(cm);
            int sw = Math.Max(1, want.Width / div), sh = Math.Max(1, want.Height / div);
            var small = new Drawing.Bitmap(sw, sh);
            using (var g = Drawing.Graphics.FromImage(small)) {
                g.InterpolationMode = Drawing.Drawing2D.InterpolationMode.HighQualityBilinear;
                double k = sw / (double)want.Width;
                if (got.Width != want.Width || got.Height != want.Height) {
                    // a maximized or fullscreen window's margin is off the screen:
                    // fill it with the picture stretched, then the real pixels on top
                    g.DrawImage(cap, new Drawing.Rectangle(0, 0, sw, sh), 0, 0, cap.Width, cap.Height, Drawing.GraphicsUnit.Pixel, ia);
                }
                var dest = new Drawing.Rectangle((int)((got.X - want.X) * k), (int)((got.Y - want.Y) * k),
                    Math.Max(1, (int)Math.Ceiling(got.Width * k)), Math.Max(1, (int)Math.Ceiling(got.Height * k)));
                g.DrawImage(cap, dest, 0, 0, cap.Width, cap.Height, Drawing.GraphicsUnit.Pixel, ia);
            }
            ia.Dispose(); cap.Dispose();
            IntPtr hb2 = small.GetHbitmap();
            BitmapSource src = Imaging.CreateBitmapSourceFromHBitmap(hb2, IntPtr.Zero, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
            Native.DeleteObject(hb2);
            small.Dispose();
            src.Freeze();
            return src;
        } catch { return null; }
    }

    public static string Xaml;   // the window, with {ACCENT}-style colour slots

    public void Open() {
        Drawing.Rectangle t;
        Preview = !GetTarget(out t);
        if (Preview) {
            var wa = System.Windows.Forms.Screen.PrimaryScreen.WorkingArea;
            int pw = Math.Min(wa.Width, (int)(wa.Width * 0.6)), ph = Math.Min(wa.Height, (int)(wa.Height * 0.66));
            t = new Drawing.Rectangle(wa.X + (wa.Width - pw) / 2, wa.Y + (wa.Height - ph) / 2, pw, ph);
        }
        tgt = t;
        shotW = tgt.Width; shotH = tgt.Height;
        BitmapSource shot = GetBackdrop(12, 0), haze = GetBackdrop(20, PAD);

        var colors = new Dictionary<string, string>();
        colors["ACCENT"] = Accent;
        colors["TINT"] = Dark ? "#C71C1C1E" : "#D1F4F4F7";
        colors["RIM"] = Dark ? "#26FFFFFF" : "#40FFFFFF";
        colors["TEXT"] = Dark ? "#FFFFFF" : "#1C1C1E";
        colors["DIM"] = Dark ? "#B0FFFFFF" : "#A01C1C1E";
        colors["ROW"] = Dark ? "#40767680" : "#33767680";
        colors["SEP"] = Dark ? "#30FFFFFF" : "#22000000";
        colors["HOVER"] = Dark ? "#18FFFFFF" : "#10000000";
        colors["SAND"] = Dark ? "#1C1C1E" : "#FFFFFF";
        colors["VEIL"] = Dark ? "#47000000" : "#40FFFFFF";
        string xaml = Xaml;
        foreach (var kv in colors) xaml = xaml.Replace("{" + kv.Key + "}", kv.Value);
        Win = (Window)XamlReader.Parse(xaml);
        Root = (Grid)N("Root"); BlurHost = (Grid)N("BlurHost"); Dim = (Rectangle)N("Dim");
        Backdrop = (Image)N("Backdrop"); WinBlur = (Image)N("WinBlur");
        Card = (Border)N("Card"); Pill = (Border)N("Pill");
        CardScale = (ScaleTransform)N("CardScale"); CardSize = (ScaleTransform)N("CardSize"); PillScale = (ScaleTransform)N("PillScale");
        Msg = (TextBlock)N("Msg"); Count = (TextBlock)N("Count"); PillText = (TextBlock)N("PillText");
        Main = (StackPanel)N("Main"); SheetBox = (StackPanel)N("SheetBox");
        BtnA = (Button)N("BtnA"); BtnB = (Button)N("BtnB"); PillBtn = (Button)N("PillBtn");
        if (shot != null) Backdrop.Source = shot;
        if (haze != null) WinBlur.Source = haze;

        left = Seconds;
        timer = new DispatcherTimer(); timer.Interval = TimeSpan.FromSeconds(1); timer.Tick += OnTimer;
        BtnA.Click += delegate { OnA(); };
        BtnB.Click += delegate { OnB(); };
        ((Button)N("Cancel")).Click += delegate { SheetBox.Visibility = Visibility.Collapsed; Main.Visibility = Visibility.Visible; Center(); Pop(Card, CardScale, 0.96, 0.6, 320); };
        ((Button)N("More1")).Click += delegate { Finish("ignore:more1"); };
        ((Button)N("Remind")).Click += delegate { Finish("ignore:remind15"); };
        ((Button)N("Today")).Click += delegate { Finish("ignore:today"); };
        PillBtn.Click += delegate { Finish("close"); };
        Win.KeyDown += delegate(object s, System.Windows.Input.KeyEventArgs e) {
            if (e.Key == System.Windows.Input.Key.Return && step == "ask") Finish("ok");
            if (e.Key == System.Windows.Input.Key.Escape && SheetBox.Visibility == Visibility.Visible) {
                SheetBox.Visibility = Visibility.Collapsed; Main.Visibility = Visibility.Visible; Center();
            }
        };
        Win.Closed += delegate {
            if (!answered) { answered = true; Program.Answer(Id, "exit"); }
            Cleanup();
        };
        Win.SourceInitialized += delegate {
            IntPtr h = new WindowInteropHelper(Win).Handle;
            if (Kind == "toast") {  // no buttons: every click goes to the app underneath
                int ex = Native.GetWindowLong(h, -20);
                Native.SetWindowLong(h, -20, ex | 0x20 | 0x08000000 | 0x80);   // TRANSPARENT, NOACTIVATE, TOOLWINDOW
            }
            FitWindow();
        };
        Win.DpiChanged += delegate { FitWindow(); };
        Win.ContentRendered += delegate {
            if (Kind != "toast") Native.SetForegroundWindow(new WindowInteropHelper(Win).Handle);
            Begin();
        };
        if (Kind == "toast") Win.ShowActivated = false;
        if (!Preview) {
            new WindowInteropHelper(Win).Owner = Hwnd;   // above the app, hidden with it
            Win.Topmost = false;
            Watch();
        }
        follow = new DispatcherTimer(); follow.Interval = TimeSpan.FromMilliseconds(100); follow.Tick += OnFollow; follow.Start();
        Win.Show();
    }

    object N(string name) { return Win.FindName(name); }

    // ---- told, not polling: Windows reports when the app's windows move, resize, show/hide or minimize
    void Watch() {
        uint pid;
        if (Native.GetWindowThreadProcessId(Hwnd, out pid) == 0) return;
        Pid = pid;
        hooks = new IntPtr[] {
            Native.SetWinEventHook(0x8002, 0x8003, IntPtr.Zero, Program.WinEvent, pid, 0, 0),   // shown / hidden
            Native.SetWinEventHook(0x800B, 0x800B, IntPtr.Zero, Program.WinEvent, pid, 0, 0),   // moved or resized
            Native.SetWinEventHook(0x0016, 0x0017, IntPtr.Zero, Program.WinEvent, pid, 0, 0) }; // minimized / restored
    }

    public void Changed() {   // from a WinEvent: refit once, as soon as WPF can
        if (refitQueued) return;
        refitQueued = true;
        Win.Dispatcher.BeginInvoke(DispatcherPriority.Render, new Action(delegate { refitQueued = false; Refit(); }));
    }

    void Cleanup() {
        foreach (IntPtr h in hooks) if (h != IntPtr.Zero) Native.UnhookWinEvent(h);
        hooks = new IntPtr[0];
        if (follow != null) follow.Stop();
        if (timer != null) timer.Stop();
        Program.Forget(this);
    }

    public void Kill() {   // the plugin closed it (another tab, the limit answered elsewhere)
        try { Win.Close(); } catch { }
    }

    // ---- layout: centre the card on the app's window, sized to it
    void FitWindow() {
        IntPtr h = new WindowInteropHelper(Win).Handle;
        if (h == IntPtr.Zero) return;
        IntPtr after = Preview ? new IntPtr(-1) : IntPtr.Zero;
        uint flags = Preview ? 0x0010u : 0x0014u;     // NOACTIVATE (+ NOZORDER when owned)
        Native.SetWindowPos(h, after, tgt.X, tgt.Y, tgt.Width, tgt.Height, flags);
        uint dpi = Native.GetDpiForWindow(h);
        if (dpi > 0) dip = dpi / 96.0;
        Place();
    }

    void Place() {
        area = new Rect(0, 0, tgt.Width / dip, tgt.Height / dip); hasArea = true;
        SizeGlass();
        Geometry shape = Shape(area);
        BlurHost.Clip = shape; Dim.Clip = shape;
        double fit = Math.Min(1.0, Math.Min((area.Width - 32) / 340.0, (area.Height - 32) / 400.0));
        fit = Math.Max(0.78, fit);   // a smaller window gets a smaller card, a big one the full size
        CardSize.ScaleX = fit; CardSize.ScaleY = fit;
        Center();
    }

    Geometry Shape(Rect a) {
        double rad = square ? 0.0 : 8.0 / dip;
        var g = new GeometryGroup();
        g.FillRule = FillRule.Nonzero;
        g.Children.Add(new RectangleGeometry(a, rad, rad));
        if (paged && rad > 0)   // the page's top corners are square (the toolbar is above)
            g.Children.Add(new RectangleGeometry(new Rect(a.X, a.Y, a.Width, Math.Max(0, a.Height - rad))));
        g.Freeze();
        return g;
    }

    void SizeGlass() {   // each photo at the size it was taken: a resize leaves it in place until the next one
        double pd = PAD / dip;
        Backdrop.Width = shotW / dip; Backdrop.Height = shotH / dip;
        WinBlur.Margin = new Thickness(-pd, -pd, 0, 0);
        WinBlur.Width = shotW / dip + 2 * pd; WinBlur.Height = shotH / dip + 2 * pd;
    }

    void Center() {
        if (!hasArea) return;
        Rect a = area;
        Card.Margin = new Thickness(0); Pill.Margin = new Thickness(0);   // measured sizes include the margin
        Card.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        double cw = Card.DesiredSize.Width, ch = Card.DesiredSize.Height;
        Card.Margin = new Thickness(Math.Max(8, a.X + (a.Width - cw) / 2), Math.Max(8, a.Y + (a.Height - ch) / 2), 0, 0);
        Pill.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        double pw = Pill.DesiredSize.Width;
        Pill.CornerRadius = new CornerRadius(Pill.DesiredSize.Height / 2);   // a true capsule
        Pill.Margin = new Thickness(Math.Max(8, a.X + (a.Width - pw) / 2), a.Y + 16, 0, 0);
    }

    // ---- the glass follows the card and pill, frame by frame
    public void ClipGlass() {
        var group = new GeometryGroup();
        double op = 0.0;
        UIElement[] els = { Card, Pill };
        double[] radii = { 26.0, Pill.ActualHeight / 2 };
        for (int i = 0; i < els.Length; i++) {
            var el = (FrameworkElement)els[i];
            if (el.Visibility != Visibility.Visible || el.Opacity <= 0.01 || el.ActualWidth <= 0) continue;
            Rect b;
            try { b = el.TransformToAncestor(Root).TransformBounds(new Rect(0, 0, el.ActualWidth, el.ActualHeight)); }
            catch { continue; }
            double k = b.Width / Math.Max(1.0, el.ActualWidth);
            group.Children.Add(new RectangleGeometry(b, radii[i] * k, radii[i] * k));
            op = Math.Max(op, el.Opacity);
        }
        Backdrop.Clip = group;
        Backdrop.Opacity = op;
    }

    // ---- motion: a quick scale-up that overshoots a little and settles (iOS alert feel)
    static DoubleAnimation Anim(double from, double to, int ms, IEasingFunction ease) {
        var a = new DoubleAnimation(from, to, new Duration(TimeSpan.FromMilliseconds(ms)));
        if (ease != null) a.EasingFunction = ease;
        return a;
    }
    static void Pop(UIElement el, ScaleTransform scale, double from, double amp, int ms) {
        el.Visibility = Visibility.Visible;
        var s = new BackEase(); s.Amplitude = amp; s.EasingMode = EasingMode.EaseOut;
        scale.BeginAnimation(ScaleTransform.ScaleXProperty, Anim(from, 1, ms, s));
        scale.BeginAnimation(ScaleTransform.ScaleYProperty, Anim(from, 1, ms, s));
        el.BeginAnimation(UIElement.OpacityProperty, Anim(el.Opacity, 1, 150, null));
    }
    static void Shrink(UIElement el, ScaleTransform scale, EventHandler after) {
        var e = new QuadraticEase(); e.EasingMode = EasingMode.EaseIn;
        var fade = Anim(1, 0, 150, e);
        if (after != null) fade.Completed += after;
        scale.BeginAnimation(ScaleTransform.ScaleXProperty, Anim(1, 0.9, 150, e));
        scale.BeginAnimation(ScaleTransform.ScaleYProperty, Anim(1, 0.9, 150, e));
        el.BeginAnimation(UIElement.OpacityProperty, fade);
    }
    void DimTo(double v) {   // the app's window blurs and darkens together
        Dim.BeginAnimation(UIElement.OpacityProperty, Anim(Dim.Opacity, v, 220, null));
        WinBlur.BeginAnimation(UIElement.OpacityProperty, Anim(WinBlur.Opacity, v, 260, null));
    }

    void Finish(string answer) {
        if (answered) return;
        answered = true;
        timer.Stop();
        Program.Answer(Id, answer);
        DimTo(0);
        EventHandler close = delegate { Win.Close(); };
        if (Pill.Visibility == Visibility.Visible) Shrink(Pill, PillScale, close); else Shrink(Card, CardScale, close);
    }

    static string Clock(int s) { return s >= 60 ? string.Format("{0}:{1:00}", s / 60, s % 60) : s + " s"; }
    const string DOT = "·";

    // ---- phases
    void ShowCard(string body, string a, string b, bool countdown) {
        Pill.Visibility = Visibility.Collapsed;
        Msg.Text = body;
        BtnA.Content = a;
        if (!string.IsNullOrEmpty(b)) { BtnB.Content = b; BtnB.Visibility = Visibility.Visible; } else BtnB.Visibility = Visibility.Collapsed;
        Main.Visibility = Visibility.Visible; SheetBox.Visibility = Visibility.Collapsed;
        Count.Visibility = countdown ? Visibility.Visible : Visibility.Collapsed;
        Dim.IsHitTestVisible = true;
        Card.Visibility = Visibility.Visible;   // a collapsed card measures 0 wide
        Center();
        DimTo(1);
        Pop(Card, CardScale, 0.82, 0.42, 400);
    }
    void ShowPill(string button) {
        Dim.IsHitTestVisible = false;   // see-through from here: clicks reach the app underneath
        DimTo(0);
        if (Card.Visibility == Visibility.Visible && Card.Opacity > 0)
            Shrink(Card, CardScale, delegate { Card.Visibility = Visibility.Collapsed; });
        if (!string.IsNullOrEmpty(button)) { PillBtn.Content = button; PillBtn.Visibility = Visibility.Visible; } else PillBtn.Visibility = Visibility.Collapsed;
        Pill.Visibility = Visibility.Visible;
        Center();
        Pop(Pill, PillScale, 0.7, 0.5, 420);
    }
    void UpdateText() {
        string t = Clock(left);
        switch (step) {
            case "strict": Count.Text = "Closing in " + t; break;
            case "save": Count.Text = "Closes in " + t; PillText.Text = "Save your work  " + DOT + "  " + App + " closes in " + t; break;
            case "finished": Count.Text = "Closing in " + t; break;
            case "extra": PillText.Text = App + " closes in " + t; break;
        }
        if (Pill.Visibility == Visibility.Visible) Center();   // the countdown changes the pill's width
    }
    void StartPhase(string p, int secs) { step = p; left = secs; UpdateText(); timer.Start(); }

    void OnTimer(object sender, EventArgs e) {
        left -= 1;
        if (left <= 0) {
            timer.Stop();
            if (step == "save") {
                step = "finished";
                ShowCard("Did you save your work? " + App + " closes now.", "Yes, close " + App, "15 more seconds", true);
                StartPhase("finished", 15);
            } else if (step == "toast") Finish("exit");
            else Finish("close");
            return;
        }
        UpdateText();
    }
    void OnA() {
        if (step == "ask") Finish("ok");
        else if (step == "save") ShowPill("Done");     // "Save my work": step aside, keep counting
        else Finish("close");                          // strict OK, finished Yes
    }
    void OnB() {
        if (step == "ask") {
            Main.Visibility = Visibility.Collapsed; SheetBox.Visibility = Visibility.Visible;
            Center();
            Pop(Card, CardScale, 0.96, 0.6, 320);
        } else if (step == "save") Finish("close");    // "Close now"
        else if (step == "finished" && !extraUsed) {
            extraUsed = true;
            timer.Stop();
            ShowPill("Done");
            StartPhase("extra", 15);
        }
    }

    void Begin() {
        switch (Kind) {
            case "ask":
                step = "ask";
                ShowCard("You've reached your limit on " + App + ".", "OK", "Ignore Limit", false);
                break;
            case "strict":
                ShowCard("You've reached your limit on " + App + ". It closes now.", "OK", "", true);
                StartPhase("strict", Seconds);
                break;
            case "again":
                ShowCard("You've reached today's limit on " + App + ". It stays closed until midnight.", "OK", "", true);
                StartPhase("strict", Seconds);
                break;
            case "save":
                ShowCard("You've reached your limit on " + App + ". Save your work now; it closes when the time is up.", "Save my work", "Close now", true);
                StartPhase("save", Seconds);
                break;
            case "toast":
                Dim.IsHitTestVisible = false;
                PillText.Text = Seconds + " minutes left on " + App + " today";
                ShowPill("");
                step = "toast"; left = 5; timer.Start();
                break;
        }
    }

    // ---- follow the app's window (WinEvents, plus a check every 250 ms) and refresh the glass
    void OnFollow(object sender, EventArgs e) {
        DateTime t = DateTime.Now;
        if (t >= nextPoll) Refit();
        if (!shooting && t >= nextShot && !Preview && !answered && Win.Visibility == Visibility.Visible &&
            (Dim.Opacity > 0.05 || Card.Opacity > 0.05 || Pill.Opacity > 0.05)) {
            nextShot = t.AddSeconds(1);
            RefreshGlass();
        }
    }

    void Refit() {
        nextPoll = DateTime.Now.AddMilliseconds(250);
        if (Preview || answered) return;
        if (!Native.IsWindow(Hwnd)) { Win.Close(); return; }   // the app closed: nothing left to ask
        Drawing.Rectangle now;
        if (!GetTarget(out now)) {   // minimized or hidden (in the tray): out of the way
            if (Win.Visibility == Visibility.Visible) Win.Visibility = Visibility.Hidden;
            return;
        }
        if (Win.Visibility != Visibility.Visible) { Win.Visibility = Visibility.Visible; nextShot = DateTime.Now; }
        if (now != tgt) {
            tgt = now;
            FitWindow();
            DateTime soon = DateTime.Now.AddMilliseconds(150);   // a fresh blur soon, also while it's still being dragged
            if (nextShot > soon) nextShot = soon;
        }
    }

    void RefreshGlass() {
        // photograph what's under us without photographing ourselves: hidden
        // from screen capture for a moment (it stays on the screen)
        IntPtr h = new WindowInteropHelper(Win).Handle;
        if (!Native.SetWindowDisplayAffinity(h, 0x11)) return;   // WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+)
        shooting = true;
        var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(60);
        t.Tick += delegate {
            t.Stop();
            BitmapSource s1 = GetBackdrop(12, 0), s2 = GetBackdrop(20, PAD);
            if (s1 != null) Backdrop.Source = s1;
            if (s2 != null) WinBlur.Source = s2;
            if (s1 != null || s2 != null) { shotW = tgt.Width; shotH = tgt.Height; SizeGlass(); }
            Native.SetWindowDisplayAffinity(new WindowInteropHelper(Win).Handle, 0);
            shooting = false;
        };
        t.Start();
    }
}

static class Program {
    static readonly List<Popup> popups = new List<Popup>();
    static Dispatcher ui;
    public static Native.WinEventProc WinEvent = OnWinEvent;   // kept alive for the hooks

    static void OnWinEvent(IntPtr hook, uint ev, IntPtr hwnd, int idObject, int idChild, uint thread, uint time) {
        if (idObject != 0 || popups.Count == 0) return;
        uint pid;
        Native.GetWindowThreadProcessId(hwnd, out pid);
        foreach (Popup p in popups.ToArray()) if (p.Pid == pid) p.Changed();
    }

    public static void Answer(int id, string answer) {
        Console.Out.WriteLine("a|" + id + "|" + answer);
        Console.Out.Flush();
    }

    public static void Forget(Popup p) { popups.Remove(p); }

    static void Handle(string line) {
        string[] f = line.Split('|');
        if (f[0] == "quit") { Quit(); return; }
        if (f[0] == "close" && f.Length >= 2) {
            int id; if (!int.TryParse(f[1], out id)) return;
            foreach (Popup p in popups.ToArray()) if (p.Id == id) p.Kill();
            return;
        }
        if (f[0] != "show" || f.Length < 9) return;
        var pop = new Popup();
        try {
            pop.Id = int.Parse(f[1]); pop.Kind = f[2]; pop.Accent = f[3]; pop.Dark = f[4] != "light";
            pop.Hwnd = new IntPtr(long.Parse(f[5])); pop.Seconds = int.Parse(f[6]); pop.Page = f[7] == "1";
            pop.App = Encoding.UTF8.GetString(Convert.FromBase64String(f[8]));
            popups.Add(pop);
            pop.Open();
        } catch (Exception e) {
            Console.Error.WriteLine("show failed: " + e);
            popups.Remove(pop);
            Answer(pop.Id, "exit");
        }
    }

    static void Quit() {
        foreach (Popup p in popups.ToArray()) p.Kill();
        ui.BeginInvokeShutdown(DispatcherPriority.Background);
    }

    static void Warm() {
        // the slow first calls (XAML, a layered window, capture) happen now, while nobody waits
        try {
            // the real popup, off-screen and never activated: every template, effect and font gets loaded
            string xaml = Popup.Xaml;
            foreach (string k in new string[] { "ACCENT", "TINT", "RIM", "TEXT", "DIM", "ROW", "SEP", "HOVER", "SAND", "VEIL" })
                xaml = xaml.Replace("{" + k + "}", "#80808080");
            var w = (Window)XamlReader.Parse(xaml);
            w.ShowActivated = false; w.Topmost = false;
            w.WindowStartupLocation = WindowStartupLocation.Manual;
            w.Left = -20000; w.Top = -20000; w.Width = 400; w.Height = 400;
            var card = (FrameworkElement)w.FindName("Card"); card.Opacity = 1;
            var msg = (TextBlock)w.FindName("Msg"); msg.Text = "You've reached your limit.";
            w.Show();
            var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(250);
            t.Tick += delegate { t.Stop(); w.Close(); };
            t.Start();
            IntPtr hb = Native.Snap(0, 0, 64, 64, 8, 8); Drawing.Image.FromHbitmap(hb).Dispose(); Native.DeleteObject(hb);
            var unused = System.Windows.Forms.Screen.FromRectangle(new Drawing.Rectangle(0, 0, 10, 10)).Bounds;
            var vs = System.Windows.Forms.SystemInformation.VirtualScreen;
            Native.PageRect(IntPtr.Zero);
        } catch { }
    }

    [STAThread]
    static int Main(string[] args) {
        // measure and draw in real pixels (the screen may be at 125%): before WPF looks at it
        try { if (!Native.SetProcessDpiAwarenessContext(new IntPtr(-4))) Native.SetProcessDPIAware(); }
        catch { try { Native.SetProcessDPIAware(); } catch { } }
        // a window program has no console: write UTF-8 straight to the output pipe
        var stdout = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
        stdout.AutoFlush = true;
        Console.SetOut(stdout);
        int parent = 0;
        for (int i = 0; i + 1 < args.Length; i++) if (args[i] == "--parent") int.TryParse(args[i + 1], out parent);
        string here = AppDomain.CurrentDomain.BaseDirectory;
        string xamlPath = System.IO.Path.Combine(here, "shield.xaml");
        for (int i = 0; i + 1 < args.Length; i++) if (args[i] == "--xaml") xamlPath = args[i + 1];
        Popup.Xaml = File.ReadAllText(xamlPath, Encoding.UTF8);

        var app = new Application();
        app.ShutdownMode = ShutdownMode.OnExplicitShutdown;
        ui = app.Dispatcher;
        CompositionTarget.Rendering += delegate { foreach (Popup p in popups.ToArray()) { try { p.ClipGlass(); } catch { } } };

        if (parent > 0) {
            var watcher = new Thread(delegate() {
                try { Process.GetProcessById(parent).WaitForExit(); } catch { }
                ui.BeginInvoke(new Action(Quit));
            });
            watcher.IsBackground = true; watcher.Start();
        }
        var reader = new Thread(delegate() {
            var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));
            string line;
            while ((line = input.ReadLine()) != null) {
                string l = line.Trim();
                if (l.Length == 0) continue;
                ui.BeginInvoke(new Action(delegate { Handle(l); }));
                if (l == "quit") return;
            }
            ui.BeginInvoke(new Action(Quit));   // the plugin is gone
        });
        reader.IsBackground = true; reader.Start();

        ui.BeginInvoke(new Action(delegate {
            Warm();
            Console.Out.WriteLine("ready");
            Console.Out.Flush();
        }));
        app.Run();
        return 0;
    }
}
