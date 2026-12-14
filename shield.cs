// Screen Time's native shield: the "Time Limit" popups as one resident
// program. main.py compiles this file on the user's PC with the C# compiler
// that ships with Windows (.NET Framework 4, C# 5) and keeps it running while
// limits are set, so a popup is a window that's ready at once. limit.ps1 does
// the same in PowerShell and is the fallback when this can't be built.
//
// Talks line by line:
//   in:  show|<id>|<kind>|<accent>|<theme: dark|light, +"-solid">|<hwnd>|<seconds>|<page 0/1>|<base64 utf-8 app name>
//        close|<id> (at once)   end|<id> (fades out)   rearm|<id>|<kind>|<seconds>   quit
//   out: ready             a|<id>|<answer>             h|<id>|<answer>
// A website's popup doesn't go away on OK (or Strict closing the tab): it
// answers h| ("held"), hands the keyboard to the browser so the plugin can
// close the tab, and stays. If the next tab is the same site the plugin sends
// rearm (the card is simply ready again, no animation), otherwise end.
// Kinds: ask, strict, save, again, toast. Answers: ok, ignore:more1,
// ignore:remind15, ignore:today, close, exit (went away without an answer).
// --parent <pid>: ends with the plugin. --xaml <file>: the window.
//
// Each popup is two windows owned by the app (above it, hidden with it):
//   - the glass: an ordinary window exactly over the app (or a browser's page),
//     showing the app live, blurred and dimmed, with the card on top. Ordinary
//     (not per-pixel transparent) so it resizes and redraws for free; it fades
//     with a whole-window alpha.
//   - the pill: a small transparent window for the "save your work" pill and
//     the 5-minutes toast; clicks around it reach the app.
// The live picture comes from Windows.Graphics.Capture: the app window itself
// (even when covered), shrunk on the GPU (mipmaps) so only a tiny image is
// read back. Without it (Windows 10 shows a yellow border, or it fails) the
// screen under the app is photographed once a second while the app is in front.
// Windows tells us (WinEvents) when the app moves, resizes or minimizes.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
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
using WGC = Windows.Graphics.Capture;
using WDX = Windows.Graphics.DirectX;

static class Native {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint flags);
    [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
    [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
    [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetLayeredWindowAttributes(IntPtr h, uint key, byte alpha, uint flags);
    [DllImport("user32.dll")] public static extern int SetWindowRgn(IntPtr h, IntPtr rgn, bool redraw);
    [DllImport("gdi32.dll")] public static extern IntPtr CreateRectRgn(int l, int t, int r, int b);
    [DllImport("gdi32.dll")] public static extern IntPtr CreateRoundRectRgn(int l, int t, int r, int b, int w, int h);
    [DllImport("gdi32.dll")] public static extern int CombineRgn(IntPtr dst, IntPtr a, IntPtr b, int mode);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int v, int size);
    public struct MARGINS { public int L, R, T, B; }
    [DllImport("dwmapi.dll")] public static extern int DwmExtendFrameIntoClientArea(IntPtr h, ref MARGINS m);
    [DllImport("user32.dll")] public static extern IntPtr DefWindowProc(IntPtr h, int msg, IntPtr w, IntPtr l);
    [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromPoint(POINT p, uint flags);
    [DllImport("shcore.dll")] public static extern int GetDpiForMonitor(IntPtr mon, int type, out uint dpiX, out uint dpiY);
    // The scale of the screen a rectangle is on (1.25 at 125%).
    public static double ScaleAt(Drawing.Rectangle r) {
        try {
            POINT p; p.X = r.X + r.Width / 2; p.Y = r.Y + r.Height / 2;
            uint x, y;
            if (GetDpiForMonitor(MonitorFromPoint(p, 2), 0, out x, out y) == 0 && x > 0) return x / 96.0;
        } catch { }
        return 1.0;
    }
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

// ---- live capture: Windows.Graphics.Capture + Direct3D 11, shrunk on the GPU
[ComImport, Guid("3628E81B-3CAC-4C60-B7F4-23CE0E0C3356"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IGraphicsCaptureItemInterop {
    IntPtr CreateForWindow(IntPtr window, [In] ref Guid iid);
    IntPtr CreateForMonitor(IntPtr monitor, [In] ref Guid iid);
}
[ComImport, Guid("A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IDirect3DDxgiInterfaceAccess {
    IntPtr GetInterface([In] ref Guid iid);
}
[StructLayout(LayoutKind.Sequential)] struct TEX2D {
    public uint Width, Height, MipLevels, ArraySize, Format, SampleCount, SampleQuality, Usage, BindFlags, CPUAccessFlags, MiscFlags;
}
[StructLayout(LayoutKind.Sequential)] struct MAPPED { public IntPtr pData; public uint RowPitch, DepthPitch; }

// One captured picture of the app window: small BGRA pixels; Scale = small pixels per screen pixel.
class Frame { public byte[] Px; public int W, H; public double Scale; }

static class Gpu {
    [DllImport("d3d11.dll")] static extern int D3D11CreateDevice(IntPtr adapter, int driverType, IntPtr software, uint flags, IntPtr levels, uint nLevels, uint sdk, out IntPtr device, out int level, out IntPtr context);
    [DllImport("d3d11.dll")] static extern int CreateDirect3D11DeviceFromDXGIDevice(IntPtr dxgiDevice, out IntPtr inspectable);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int CreateTexture2DFn(IntPtr self, ref TEX2D d, IntPtr init, out IntPtr tex);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int CreateSRVFn(IntPtr self, IntPtr res, IntPtr desc, out IntPtr srv);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void CopySubFn(IntPtr self, IntPtr dst, uint dstSub, uint x, uint y, uint z, IntPtr src, uint srcSub, IntPtr box);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int MapFn(IntPtr self, IntPtr res, uint sub, uint type, uint flags, out MAPPED m);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void UnmapFn(IntPtr self, IntPtr res, uint sub);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void GenMipsFn(IntPtr self, IntPtr srv);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void GetDescFn(IntPtr self, out TEX2D d);
    static T Fn<T>(IntPtr obj, int i) where T : class {
        IntPtr vt = Marshal.ReadIntPtr(obj);
        return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(vt, i * IntPtr.Size), typeof(T)) as T;
    }

    static IntPtr dev, ctx;
    static WDX.Direct3D11.IDirect3DDevice d3d;
    static bool tried, ok;
    public static readonly object Lock = new object();   // the device context is used by one capture at a time

    public static bool Init() {
        if (tried) return ok;
        tried = true;
        try {
            int lvl;
            if (D3D11CreateDevice(IntPtr.Zero, 1, IntPtr.Zero, 0x20, IntPtr.Zero, 0, 7, out dev, out lvl, out ctx) != 0) return false;
            Guid dxgiId = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
            IntPtr dxgi;
            if (Marshal.QueryInterface(dev, ref dxgiId, out dxgi) != 0) return false;
            IntPtr insp;
            int hr = CreateDirect3D11DeviceFromDXGIDevice(dxgi, out insp);
            Marshal.Release(dxgi);
            if (hr != 0) return false;
            d3d = (WDX.Direct3D11.IDirect3DDevice)Marshal.GetObjectForIUnknown(insp);
            Marshal.Release(insp);
            ok = WGC.GraphicsCaptureSession.IsSupported();
        } catch (Exception e) {
            Console.Error.WriteLine("gpu: " + e.Message);
            ok = false;
        }
        return ok;
    }

    public class Capture : IDisposable {
        WGC.GraphicsCaptureItem item;
        WGC.Direct3D11CaptureFramePool pool;
        WGC.GraphicsCaptureSession session;
        Windows.Graphics.SizeInt32 size;
        IntPtr mipTex, mipSrv, staging;
        uint texW, texH, level, smallW, smallH;
        Action<Frame> onFrame;
        bool closed;

        // Throws when the window can't be captured without a border (Windows 10) or at all.
        public Capture(IntPtr hwnd, Action<Frame> onFrame) {
            this.onFrame = onFrame;
            var interop = (IGraphicsCaptureItemInterop)WindowsRuntimeMarshal.GetActivationFactory(typeof(WGC.GraphicsCaptureItem));
            Guid itemId = new Guid("79C3F95B-31F7-4EC2-A464-632EF5D30760");
            IntPtr p = interop.CreateForWindow(hwnd, ref itemId);
            item = (WGC.GraphicsCaptureItem)Marshal.GetObjectForIUnknown(p);
            Marshal.Release(p);
            size = item.Size;
            pool = WGC.Direct3D11CaptureFramePool.CreateFreeThreaded(d3d, WDX.DirectXPixelFormat.B8G8R8A8UIntNormalized, 2, size);
            session = pool.CreateCaptureSession(item);
            session.IsBorderRequired = false;            // Windows 11; throws on 10 -> photographs instead
            try { session.IsCursorCaptureEnabled = false; } catch { }
            pool.FrameArrived += OnFrame;
            session.StartCapture();
        }

        void OnFrame(WGC.Direct3D11CaptureFramePool p, object o) {
            try {
                Frame f = null;
                using (var frame = p.TryGetNextFrame()) {
                    if (frame == null || closed) return;
                    var cs = frame.ContentSize;
                    lock (Lock) {
                        var access = (IDirect3DDxgiInterfaceAccess)(object)frame.Surface;
                        Guid texId = new Guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c");
                        IntPtr tex = access.GetInterface(ref texId);
                        try {
                            TEX2D d; Fn<GetDescFn>(tex, 10)(tex, out d);
                            if (mipTex == IntPtr.Zero || d.Width != texW || d.Height != texH) Setup(d.Width, d.Height);
                            Fn<CopySubFn>(ctx, 46)(ctx, mipTex, 0, 0, 0, 0, tex, 0, IntPtr.Zero);
                            Fn<GenMipsFn>(ctx, 54)(ctx, mipSrv);
                            Fn<CopySubFn>(ctx, 46)(ctx, staging, 0, 0, 0, 0, mipTex, level, IntPtr.Zero);
                            MAPPED m;
                            if (Fn<MapFn>(ctx, 14)(ctx, staging, 0, 1, 0, out m) == 0) {
                                f = new Frame();
                                f.W = (int)smallW; f.H = (int)smallH; f.Scale = smallW / (double)texW;
                                f.Px = new byte[smallW * smallH * 4];
                                for (int y = 0; y < smallH; y++)
                                    Marshal.Copy(new IntPtr(m.pData.ToInt64() + y * m.RowPitch), f.Px, (int)(y * smallW * 4), (int)smallW * 4);
                                Fn<UnmapFn>(ctx, 15)(ctx, staging, 0);
                            }
                        } finally { Marshal.Release(tex); }
                    }
                    if (cs.Width != size.Width || cs.Height != size.Height) {   // the window was resized
                        size = cs;
                        pool.Recreate(d3d, WDX.DirectXPixelFormat.B8G8R8A8UIntNormalized, 2, size);
                    }
                }
                if (f != null && !closed) onFrame(f);
            } catch (Exception e) { Console.Error.WriteLine("frame: " + e.Message); }
        }

        IntPtr full; uint fullW, fullH;

        // The latest frame at full size (for the sharp first moment of the blur-in), or null.
        public Frame Full() {
            lock (Lock) {
                if (mipTex == IntPtr.Zero || closed) return null;
                if (full == IntPtr.Zero || fullW != texW || fullH != texH) {
                    if (full != IntPtr.Zero) Marshal.Release(full);
                    var s = new TEX2D { Width = texW, Height = texH, MipLevels = 1, ArraySize = 1, Format = 87, SampleCount = 1, Usage = 3, CPUAccessFlags = 0x20000 };
                    Fn<CreateTexture2DFn>(dev, 5)(dev, ref s, IntPtr.Zero, out full);
                    fullW = texW; fullH = texH;
                }
                Fn<CopySubFn>(ctx, 46)(ctx, full, 0, 0, 0, 0, mipTex, 0, IntPtr.Zero);
                MAPPED m;
                if (Fn<MapFn>(ctx, 14)(ctx, full, 0, 1, 0, out m) != 0) return null;
                var f = new Frame();
                f.W = (int)fullW; f.H = (int)fullH; f.Scale = 1.0;
                f.Px = new byte[fullW * fullH * 4];
                for (int y = 0; y < fullH; y++)
                    Marshal.Copy(new IntPtr(m.pData.ToInt64() + y * m.RowPitch), f.Px, (int)(y * fullW * 4), (int)fullW * 4);
                Fn<UnmapFn>(ctx, 15)(ctx, full, 0);
                return f;
            }
        }

        void Setup(uint w, uint h) {   // a texture with mipmaps the GPU shrinks the frame into, and a tiny readable one
            Free();
            texW = w; texH = h;
            var d = new TEX2D { Width = w, Height = h, MipLevels = 0, ArraySize = 1, Format = 87, SampleCount = 1, BindFlags = 0x8 | 0x20, MiscFlags = 0x1 };
            Fn<CreateTexture2DFn>(dev, 5)(dev, ref d, IntPtr.Zero, out mipTex);
            Fn<CreateSRVFn>(dev, 7)(dev, mipTex, IntPtr.Zero, out mipSrv);
            level = 0; uint lw = w, lh = h;
            while (lw > Math.Max(1u, w / 16) && lh > 8) { lw = Math.Max(1, lw / 2); lh = Math.Max(1, lh / 2); level++; }
            smallW = lw; smallH = lh;
            var s = new TEX2D { Width = lw, Height = lh, MipLevels = 1, ArraySize = 1, Format = 87, SampleCount = 1, Usage = 3, CPUAccessFlags = 0x20000 };
            Fn<CreateTexture2DFn>(dev, 5)(dev, ref s, IntPtr.Zero, out staging);
        }

        void Free() {
            if (mipSrv != IntPtr.Zero) Marshal.Release(mipSrv);
            if (mipTex != IntPtr.Zero) Marshal.Release(mipTex);
            if (staging != IntPtr.Zero) Marshal.Release(staging);
            if (full != IntPtr.Zero) Marshal.Release(full);
            mipSrv = mipTex = staging = full = IntPtr.Zero;
        }

        public void Dispose() {
            closed = true;
            try { session.Dispose(); } catch { }
            try { pool.Dispose(); } catch { }
            lock (Lock) { Free(); }
        }
    }
}

class Popup {
    public int Id;
    public string Kind, App, Accent;
    public bool Dark, Solid, Page, Preview;   // Solid: a filled card, not glass (the blur behind stays)
    public bool Acrylic;   // test: Windows draws a live acrylic behind the card (no capture, no photos)

    // Acrylic needs Windows 11 22H2 (build 22621) and Transparency effects on; else glass.
    public static bool AcrylicOk() {
        try {
            object b = Microsoft.Win32.Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber", "0");
            int build; int.TryParse(Convert.ToString(b), out build);
            object t = Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", 1);
            return build >= 22621 && !(t is int && (int)t == 0);
        } catch { return false; }
    }
    public IntPtr Hwnd;
    public uint Pid;
    public int Seconds;

    Drawing.Rectangle tgt, frameRect;
    bool square, paged;
    int[] pageEdge;   // the page's distance from the window's left, top, right and bottom (remembered)
    bool edgeL, edgeT, edgeR, edgeB;          // which page sides are the window's own edges
    List<Drawing.Rectangle> tabRects = new List<Drawing.Rectangle>();   // the browser's tab strips (screen)
    string uiaKey = "";
    int[] uiaInset;
    bool uiaBusy, chromium;
    double dip = 1.0;
    Rect area;
    bool hasArea, answered, closing, extraUsed, shooting, refitQueued, framePending;
    bool held;    // answered OK on a website: waiting for the tab to close (rearm or end follows)
    bool quiet;   // rearming: the card changes without popping
    int left;
    string step = "";
    DateTime nextShot = DateTime.Now, nextPoll = DateTime.Now;
    DispatcherTimer timer, follow;
    IntPtr[] hooks = new IntPtr[0];
    const int PAD = 60;    // screen pixels of picture around the window, so the blur doesn't fade at its edges
    const int SHADOW = 40; // room around the pill for its shadow

    Gpu.Capture cap;
    Frame latest, frame;
    WriteableBitmap live;
    int shotW, shotH;      // the window size the current picture was made for

    // the glass window (ordinary) and the pill window (transparent)
    Window Glass, PillWin;
    Grid Root, PRoot;
    Image WinBlur, Backdrop, PBackdrop;
    Border Card, Pill;
    ScaleTransform CardScale, CardSize, PillScale;
    TextBlock Msg, Count, PillText;
    StackPanel Main, SheetBox;
    Button BtnA, BtnB, PillBtn;
    bool glassOn, pillOn;   // which of the two should be on screen
    Image Sharp;            // the app, sharp: what the blur grows out of and melts back into
    Rectangle Dim;
    System.Windows.Media.Effects.BlurEffect sharpBlur;
    const double BLUR = 30; // how blurred the sharp picture gets while it fades
    bool parked = true;     // the glass waits off-screen until its first picture is drawn (no flash)
    Drawing.Rectangle pillRect;

    public static string Xaml;   // the window, with {ACCENT}-style colour slots

    // ---- where: exactly over the app's window (pixels); a preview has no app
    bool GetTarget(out Drawing.Rectangle result) {
        result = Drawing.Rectangle.Empty;
        if (Hwnd == IntPtr.Zero) return false;
        if (!Native.IsWindowVisible(Hwnd) || Native.IsIconic(Hwnd)) return false;
        Native.RECT r;
        // DWMWA_EXTENDED_FRAME_BOUNDS: the frame you see (and what the capture shows)
        if (Native.DwmGetWindowAttribute(Hwnd, 9, out r, 16) != 0) {
            if (!Native.GetWindowRect(Hwnd, out r)) return false;
        }
        if (r.R - r.L < 200 || r.B - r.T < 160) return false;
        Drawing.Rectangle fr = new Drawing.Rectangle(r.L, r.T, r.R - r.L, r.B - r.T);
        frameRect = fr;
        Drawing.Rectangle mon = System.Windows.Forms.Screen.FromRectangle(fr).Bounds;
        square = Native.IsZoomed(Hwnd) || (fr.Width >= mon.Width && fr.Height >= mon.Height);
        paged = false;
        if (Page) {
            Drawing.Rectangle pg;
            if (GetPageRect(fr, out pg)) {
                // remembered: while the browser swaps its page window the popup stays put
                pageEdge = new int[] { pg.X - fr.X, pg.Y - fr.Y, fr.Right - pg.Right, fr.Bottom - pg.Bottom };
            }
            if (pageEdge != null) {
                int[] e = pageEdge;
                var pr = new Drawing.Rectangle(fr.X + e[0], fr.Y + e[1], fr.Width - e[0] - e[2], fr.Height - e[1] - e[3]);
                if (pr.Width >= 200 && pr.Height >= 120) {
                    paged = true;
                    edgeL = e[0] == 0; edgeT = e[1] == 0; edgeR = e[2] == 0; edgeB = e[3] == 0;
                    result = Acrylic ? AcrylicFit(pr) : pr;
                    return true;
                }
            }
        }
        result = fr;
        return true;
    }

    // Acrylic: a window region turns Windows' backdrop off (and brings back an old frame),
    // so instead of cutting holes the window itself stops short of the browser's tab
    // panels along the page's sides, and of the 1-pixel edges that reveal hidden panels.
    Drawing.Rectangle AcrylicFit(Drawing.Rectangle pr) {
        int L = pr.Left, T = pr.Top, R = pr.Right, B = pr.Bottom;
        foreach (Drawing.Rectangle t in tabRects) {
            Drawing.Rectangle x = Drawing.Rectangle.Intersect(t, pr);
            if (x.Width <= 0 || x.Height <= 0 || (long)x.Width * x.Height > (long)pr.Width * pr.Height / 2) continue;
            if (x.Height >= pr.Height * 0.6) {   // a vertical tab strip at a side
                if (x.Left - pr.Left <= 4) L = Math.Max(L, x.Right);
                else if (pr.Right - x.Right <= 4) R = Math.Min(R, x.Left);
            } else if (x.Width >= pr.Width * 0.6 && x.Top - pr.Top <= 4) T = Math.Max(T, x.Bottom);
        }
        if (edgeL) L = Math.Max(L, pr.Left + 1);
        if (edgeR) R = Math.Min(R, pr.Right - 1);
        if (edgeT) T = Math.Max(T, pr.Top + 1);
        if (R - L < 200 || B - T < 120) return pr;
        return Drawing.Rectangle.FromLTRB(L, T, R, B);
    }

    // The page of a browser window: Chromium's page child window, otherwise
    // (Firefox) the web document as UI Automation sees it, cached per window size.
    bool GetPageRect(Drawing.Rectangle fr, out Drawing.Rectangle result) {
        result = Drawing.Rectangle.Empty;
        Native.RECT c = Native.PageRect(Hwnd);
        if (c.R - c.L < 200 || c.B - c.T < 120) {
            // Chromium without its page window: switching tabs, or closing (Ctrl+W on the
            // last tab). Never UI Automation then: a closing browser can block it, and the
            // browser waits for us in turn. The remembered page top stands in.
            if (chromium) return false;
            string key = fr.Width + "x" + fr.Height;
            if (uiaKey != key && !uiaBusy) { uiaKey = key; AskUia(fr); }
            if (uiaInset == null) return false;
            c.L = fr.X + uiaInset[0]; c.T = fr.Y + uiaInset[1];
            c.R = fr.Right - uiaInset[2]; c.B = fr.Bottom - uiaInset[3];
        }
        // Exactly the page, wherever the browser puts its tabs and panels (on top, on
        // either side, any width). A side within a few pixels of the window's edge is
        // a border around the page: covered too, or it would stay sharp.
        const int SNAP = 12;
        int L = c.L - fr.X <= SNAP ? fr.X : c.L;
        int T = c.T - fr.Y <= SNAP ? fr.Y : c.T;
        int R = fr.Right - c.R <= SNAP ? fr.Right : c.R;
        int B = fr.Bottom - c.B <= SNAP ? fr.Bottom : c.B;
        L = Math.Max(L, fr.X); T = Math.Max(T, fr.Y); R = Math.Min(R, fr.Right); B = Math.Min(B, fr.Bottom);
        if (T > fr.Y + fr.Height / 2) return false;
        if (R - L < Math.Max(200, fr.Width / 4) || B - T < 120) return false;
        result = new Drawing.Rectangle(L, T, R - L, B - T);
        return true;
    }

    // UI Automation talks to the browser and can wait on it: never on this (the UI) thread.
    void AskUia(Drawing.Rectangle fr) {
        uiaBusy = true;
        IntPtr h = Hwnd;
        var t = new Thread(delegate() {
            int[] inset = null;
            try { inset = UiaInset(h, fr); } catch { }
            if (inset == null) Thread.Sleep(700);   // not there yet (a page still loading): look again soon
            Glass.Dispatcher.BeginInvoke(new Action(delegate {
                uiaBusy = false;
                if (closing) return;
                if (inset != null) uiaInset = inset;
                else uiaKey = "";   // ask again on the next fit
                Refit();
            }));
        });
        t.IsBackground = true;
        t.SetApartmentState(ApartmentState.MTA);
        t.Start();
    }

    static int[] UiaInset(IntPtr hwnd, Drawing.Rectangle fr) {
        var A = typeof(System.Windows.Automation.AutomationElement);
        var root = System.Windows.Automation.AutomationElement.FromHandle(hwnd);
        // Firefox and every browser built on it: the content area is "tabbrowser-tabpanels"
        // (its own page reports no size while it loads, a preloaded new tab a wrong one)
        Rect b = Rect.Empty;
        var panels = root.FindFirst(System.Windows.Automation.TreeScope.Descendants, new System.Windows.Automation.PropertyCondition(
            System.Windows.Automation.AutomationElement.AutomationIdProperty, "tabbrowser-tabpanels"));
        if (panels != null) b = panels.Current.BoundingRectangle;
        if (b.IsEmpty || b.Width < 200 || b.Height < 120) {   // others: the biggest web page on the screen
            b = Rect.Empty;
            var docs = root.FindAll(System.Windows.Automation.TreeScope.Descendants, new System.Windows.Automation.PropertyCondition(
                System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Document));
            foreach (System.Windows.Automation.AutomationElement d in docs) {
                if (d.Current.IsOffscreen) continue;
                Rect r = d.Current.BoundingRectangle;
                if (!r.IsEmpty && (b.IsEmpty || r.Width * r.Height > b.Width * b.Height)) b = r;
            }
        }
        if (b.IsEmpty) return null;
        return new int[] { (int)b.Left - fr.X, (int)b.Top - fr.Y, fr.Right - (int)b.Right, fr.Bottom - (int)b.Bottom };
    }

    // ---- the picture: the app (plus a margin) small, saturated ~70% like macOS vibrancy
    const float SAT = 1.7f;
    static readonly float LR = 0.3086f * (1 - SAT), LG = 0.6094f * (1 - SAT), LB = 0.0820f * (1 - SAT);

    // From the live capture: the window part under the popup plus PAD, edges repeated outward.
    void Compose() {
        Frame f = frame;
        if (f == null || closing) return;
        double k = f.Scale;
        int ow = Math.Max(1, (int)Math.Ceiling((tgt.Width + 2 * PAD) * k)), oh = Math.Max(1, (int)Math.Ceiling((tgt.Height + 2 * PAD) * k));
        if (live == null || live.PixelWidth != ow || live.PixelHeight != oh) {
            live = new WriteableBitmap(ow, oh, 96, 96, PixelFormats.Bgra32, null);
            WinBlur.Source = live; Backdrop.Source = live; PBackdrop.Source = live;
        }
        byte[] o = new byte[ow * oh * 4];
        byte[] src = f.Px;
        for (int oy = 0; oy < oh; oy++) {
            int sy = (int)((tgt.Y - PAD - frameRect.Y + (oy + 0.5) / k) * k);
            if (sy < 0) sy = 0; else if (sy >= f.H) sy = f.H - 1;
            for (int ox = 0; ox < ow; ox++) {
                int sx = (int)((tgt.X - PAD - frameRect.X + (ox + 0.5) / k) * k);
                if (sx < 0) sx = 0; else if (sx >= f.W) sx = f.W - 1;
                int si = (sy * f.W + sx) * 4, di = (oy * ow + ox) * 4;
                float b = src[si], g = src[si + 1], r = src[si + 2];
                float nr = r * (LR + SAT) + g * LG + b * LB, ng = r * LR + g * (LG + SAT) + b * LB, nb = r * LR + g * LG + b * (LB + SAT);
                o[di] = (byte)(nb < 0 ? 0 : nb > 255 ? 255 : nb);
                o[di + 1] = (byte)(ng < 0 ? 0 : ng > 255 ? 255 : ng);
                o[di + 2] = (byte)(nr < 0 ? 0 : nr > 255 ? 255 : nr);
                o[di + 3] = 255;
            }
        }
        live.WritePixels(new Int32Rect(0, 0, ow, oh), o, ow * 4, 0);
        shotW = tgt.Width; shotH = tgt.Height;
        SizeGlass();
    }

    // Without the live capture: the screen under the app, photographed (div: how much smaller).
    BitmapSource Photograph(int div, int pad) { return Photograph(div, pad, true); }
    BitmapSource Photograph(int div, int pad, bool vivid) {
        try {
            var want = new Drawing.Rectangle(tgt.X - pad, tgt.Y - pad, tgt.Width + 2 * pad, tgt.Height + 2 * pad);
            var got = Drawing.Rectangle.Intersect(want, System.Windows.Forms.SystemInformation.VirtualScreen);
            if (got.Width <= 0 || got.Height <= 0) return null;
            int cw = Math.Max(1, got.Width / div), ch = Math.Max(1, got.Height / div);
            IntPtr hb = Native.Snap(got.X, got.Y, got.Width, got.Height, cw, ch);
            Drawing.Image capImg = Drawing.Image.FromHbitmap(hb);
            Native.DeleteObject(hb);
            var cm = new Drawing.Imaging.ColorMatrix(new float[][] {
                new float[] { LR + SAT, LR, LR, 0, 0 },
                new float[] { LG, LG + SAT, LG, 0, 0 },
                new float[] { LB, LB, LB + SAT, 0, 0 },
                new float[] { 0, 0, 0, 1, 0 },
                new float[] { 0, 0, 0, 0, 1 } });
            var ia = new Drawing.Imaging.ImageAttributes();
            if (vivid) ia.SetColorMatrix(cm);
            int sw = Math.Max(1, want.Width / div), sh = Math.Max(1, want.Height / div);
            var small = new Drawing.Bitmap(sw, sh);
            using (var g = Drawing.Graphics.FromImage(small)) {
                g.InterpolationMode = Drawing.Drawing2D.InterpolationMode.HighQualityBilinear;
                double k = sw / (double)want.Width;
                if (got.Width != want.Width || got.Height != want.Height)   // off-screen margin: the picture stretched
                    g.DrawImage(capImg, new Drawing.Rectangle(0, 0, sw, sh), 0, 0, capImg.Width, capImg.Height, Drawing.GraphicsUnit.Pixel, ia);
                var dest = new Drawing.Rectangle((int)((got.X - want.X) * k), (int)((got.Y - want.Y) * k),
                    Math.Max(1, (int)Math.Ceiling(got.Width * k)), Math.Max(1, (int)Math.Ceiling(got.Height * k)));
                g.DrawImage(capImg, dest, 0, 0, capImg.Width, capImg.Height, Drawing.GraphicsUnit.Pixel, ia);
            }
            ia.Dispose(); capImg.Dispose();
            IntPtr hb2 = small.GetHbitmap();
            BitmapSource bs = Imaging.CreateBitmapSourceFromHBitmap(hb2, IntPtr.Zero, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
            Native.DeleteObject(hb2);
            small.Dispose();
            bs.Freeze();
            return bs;
        } catch { return null; }
    }

    void UsePhoto(BitmapSource bs) {
        if (bs == null) return;
        WinBlur.Source = bs; Backdrop.Source = bs; PBackdrop.Source = bs;
        shotW = tgt.Width; shotH = tgt.Height;
        SizeGlass();
    }

    // The app is in front (or one of our windows is): only then is the screen under it the app.
    bool AppInFront() {
        IntPtr fg = Native.GetForegroundWindow();
        if (fg == IntPtr.Zero) return false;
        IntPtr root = Native.GetAncestor(fg, 3);   // GA_ROOTOWNER: our popups count as the app
        return root == Hwnd || fg == Hwnd;
    }

    void OnFrame(Frame f) {   // capture thread: keep the newest, draw it once WPF is free
        latest = f;
        if (framePending) return;
        framePending = true;
        Glass.Dispatcher.BeginInvoke(DispatcherPriority.Render, new Action(delegate {
            framePending = false;
            frame = latest;
            Compose();
        }));
    }

    Window Make(bool glass) {
        var colors = new Dictionary<string, string>();
        colors["ACCENT"] = Accent;
        colors["TINT"] = Solid ? (Dark ? "#FF222224" : "#FFF9F9FB") : (Dark ? "#C71C1C1E" : "#D1F4F4F7");
        colors["RIM"] = Solid ? (Dark ? "#1FFFFFFF" : "#14000000") : (Dark ? "#26FFFFFF" : "#40FFFFFF");
        colors["TEXT"] = Dark ? "#FFFFFF" : "#1C1C1E";
        colors["DIM"] = Dark ? "#B0FFFFFF" : "#A01C1C1E";
        colors["ROW"] = Solid ? (Dark ? "#FF3A3A3C" : "#FFE9E9EE") : (Dark ? "#40767680" : "#33767680");
        colors["SEP"] = Dark ? "#30FFFFFF" : "#22000000";
        colors["HOVER"] = Dark ? "#18FFFFFF" : "#10000000";
        colors["SAND"] = Solid ? (Dark ? "#222224" : "#F9F9FB") : (Dark ? "#1C1C1E" : "#FFFFFF");
        colors["VEIL"] = Dark ? "#47000000" : "#40FFFFFF";
        string xaml = Xaml;
        foreach (var kv in colors) xaml = xaml.Replace("{" + kv.Key + "}", kv.Value);
        if (glass)   // an ordinary window: resizes and redraws for free
            xaml = xaml.Replace("AllowsTransparency=\"True\" Background=\"Transparent\"",
                                "AllowsTransparency=\"False\" Background=\"" + (Acrylic ? "Transparent" : Dark ? "#FF26262A" : "#FFE6E6EA") + "\"");
        var w = (Window)XamlReader.Parse(xaml);
        if (glass && Acrylic) {
            // Windows draws a system backdrop only behind a window with a frame: the frame's
            // glass is stretched over the whole window (no caption, no borders, no buttons)
            w.WindowStyle = WindowStyle.SingleBorderWindow;
            var chrome = new System.Windows.Shell.WindowChrome();
            chrome.GlassFrameThickness = new Thickness(-1); chrome.CaptionHeight = 0;
            chrome.ResizeBorderThickness = new Thickness(0); chrome.UseAeroCaptionButtons = false;
            System.Windows.Shell.WindowChrome.SetWindowChrome(w, chrome);
        }
        w.ShowActivated = glass && Kind != "toast";
        w.WindowStartupLocation = WindowStartupLocation.Manual;
        if (!Preview) { new WindowInteropHelper(w).Owner = Hwnd; w.Topmost = false; }   // above the app, hidden with it
        return w;
    }

    public void Open() {
        Drawing.Rectangle t;
        Preview = !GetTarget(out t);
        if (Preview) {
            var wa = System.Windows.Forms.Screen.PrimaryScreen.WorkingArea;
            int pw = Math.Min(wa.Width, (int)(wa.Width * 0.6)), ph = Math.Min(wa.Height, (int)(wa.Height * 0.66));
            t = new Drawing.Rectangle(wa.X + (wa.Width - pw) / 2, wa.Y + (wa.Height - ph) / 2, pw, ph);
            frameRect = t;
        }
        tgt = t;
        dip = Native.ScaleAt(tgt);   // known now: the toast never opens the glass window

        Glass = Make(true);
        Root = (Grid)Glass.FindName("Root");
        WinBlur = (Image)Glass.FindName("WinBlur"); Backdrop = (Image)Glass.FindName("Backdrop");
        ((FrameworkElement)Glass.FindName("Pill")).Visibility = Visibility.Collapsed;
        Dim = (Rectangle)Glass.FindName("Dim");
        Sharp = (Image)Glass.FindName("Sharp");
        sharpBlur = new System.Windows.Media.Effects.BlurEffect();
        sharpBlur.Radius = 0; sharpBlur.KernelType = System.Windows.Media.Effects.KernelType.Gaussian;
        Sharp.Effect = sharpBlur;
        WinBlur.Opacity = 1;
        Card = (Border)Glass.FindName("Card");
        CardScale = (ScaleTransform)Glass.FindName("CardScale"); CardSize = (ScaleTransform)Glass.FindName("CardSize");
        Msg = (TextBlock)Glass.FindName("Msg"); Count = (TextBlock)Glass.FindName("Count");
        Main = (StackPanel)Glass.FindName("Main"); SheetBox = (StackPanel)Glass.FindName("SheetBox");
        BtnA = (Button)Glass.FindName("BtnA"); BtnB = (Button)Glass.FindName("BtnB");

        PillWin = Make(false);
        PRoot = (Grid)PillWin.FindName("Root");
        PBackdrop = (Image)PillWin.FindName("Backdrop");
        foreach (string n in new string[] { "Card", "Dim", "BlurHost" })
            ((FrameworkElement)PillWin.FindName(n)).Visibility = Visibility.Collapsed;
        Pill = (Border)PillWin.FindName("Pill");
        PillScale = (ScaleTransform)PillWin.FindName("PillScale");
        PillText = (TextBlock)PillWin.FindName("PillText"); PillBtn = (Button)PillWin.FindName("PillBtn");
        PillWin.SizeToContent = SizeToContent.Manual;

        left = Seconds;
        timer = new DispatcherTimer(); timer.Interval = TimeSpan.FromSeconds(1); timer.Tick += OnTimer;
        BtnA.Click += delegate { OnA(); };
        BtnB.Click += delegate { OnB(); };
        ((Button)Glass.FindName("Cancel")).Click += delegate { SheetBox.Visibility = Visibility.Collapsed; Main.Visibility = Visibility.Visible; Center(); Pop(Card, CardScale, 0.96, 0.6, 320); };
        ((Button)Glass.FindName("More1")).Click += delegate { Finish("ignore:more1"); };
        ((Button)Glass.FindName("Remind")).Click += delegate { Finish("ignore:remind15"); };
        ((Button)Glass.FindName("Today")).Click += delegate { Finish("ignore:today"); };
        PillBtn.Click += delegate { Finish("close"); };
        Glass.KeyDown += delegate(object s, System.Windows.Input.KeyEventArgs e) {
            if (e.Key == System.Windows.Input.Key.Return && step == "ask") Finish("ok");
            if (e.Key == System.Windows.Input.Key.Escape && SheetBox.Visibility == Visibility.Visible) {
                SheetBox.Visibility = Visibility.Collapsed; Main.Visibility = Visibility.Visible; Center();
            }
        };
        Glass.Closed += delegate { Close(); };
        PillWin.Closed += delegate { Close(); };
        Glass.SourceInitialized += delegate {
            IntPtr h = new WindowInteropHelper(Glass).Handle;
            int ex = Native.GetWindowLong(h, -20);
            Native.SetWindowLong(h, -20, ex | 0x80000 | 0x80);           // LAYERED (whole-window alpha only), TOOLWINDOW
            Native.SetLayeredWindowAttributes(h, 0, 254, 2);             // see FadeAlpha: never 255
            int none = unchecked((int)0xFFFFFFFE);
            Native.DwmSetWindowAttribute(h, 34, ref none, 4);            // no window border
            if (Acrylic) UseAcrylic(h);
            FitGlass();
        };
        PillWin.SourceInitialized += delegate {
            IntPtr h = new WindowInteropHelper(PillWin).Handle;
            int ex = Native.GetWindowLong(h, -20);
            ex |= 0x80;                                                  // TOOLWINDOW
            if (Kind == "toast") ex |= 0x20 | 0x08000000;                // no buttons: clicks go to the app; never activated
            Native.SetWindowLong(h, -20, ex);
            Native.SetWindowPos(h, Preview ? new IntPtr(-1) : IntPtr.Zero, pillRect.X, pillRect.Y, pillRect.Width, pillRect.Height,
                                Preview ? 0x0010u : 0x0014u);   // exact pixels, whatever the screen's scale
        };
        Glass.DpiChanged += delegate { FitGlass(); };

        if (!Preview) {
            var cls = new StringBuilder(64);
            Native.GetClassName(Hwnd, cls, 64);
            chromium = cls.ToString().StartsWith("Chrome_WidgetWin");
            Watch();
            if (Page) WatchTabs();
            if (!Acrylic && Gpu.Init()) {
                try { cap = new Gpu.Capture(Hwnd, OnFrame); }
                catch (Exception e) { Console.Error.WriteLine("capture: " + e.Message); cap = null; }
            }
        }
        if (cap == null) UsePhoto(Photograph(16, PAD));   // until the first frame / without live capture (acrylic: the pill's)
        if (Acrylic) {   // Windows blurs behind the glass: none of our pictures there
            ((FrameworkElement)Glass.FindName("BlurHost")).Visibility = Visibility.Collapsed;
            Backdrop.Visibility = Visibility.Collapsed;
            Card.Effect = null;   // its shadow shows as a square around the card over Windows' backdrop
        }
        Place();

        follow = new DispatcherTimer(); follow.Interval = TimeSpan.FromMilliseconds(100); follow.Tick += OnFollow; follow.Start();

        if (Kind == "toast") {
            Begin();   // shows the pill window
        } else {
            Glass.ContentRendered += delegate {
                Native.SetForegroundWindow(new WindowInteropHelper(Glass).Handle);
                Begin();
            };
            Glass.Show();
        }
    }

    // Windows' own acrylic (DWMSBT_TRANSIENTWINDOW, like Arke's): the compositor blurs whatever
    // is under the window, live and nearly free. Windows shows it as a flat colour while the
    // window is inactive; the window says it's always active (WM_NCACTIVATE), so it stays.
    void UseAcrylic(IntPtr h) {
        var src = HwndSource.FromHwnd(h);
        src.CompositionTarget.BackgroundColor = Colors.Transparent;
        src.AddHook(delegate(IntPtr hw, int msg, IntPtr wp, IntPtr lp, ref bool handled) {
            if (msg != 0x0086) return IntPtr.Zero;   // WM_NCACTIVATE
            handled = true;
            return Native.DefWindowProc(hw, msg, new IntPtr(1), lp);
        });
        // the frame without its buttons (Windows would draw a close button on the glass)
        Native.SetWindowLong(h, -16, Native.GetWindowLong(h, -16) & ~(0x00080000 | 0x00020000 | 0x00010000));   // SYSMENU, MINIMIZEBOX, MAXIMIZEBOX
        int dark = Dark ? 1 : 0; Native.DwmSetWindowAttribute(h, 20, ref dark, 4);   // DWMWA_USE_IMMERSIVE_DARK_MODE: the acrylic's tint
        var m = new Native.MARGINS(); m.L = m.R = m.T = m.B = -1;
        Native.DwmExtendFrameIntoClientArea(h, ref m);
        int type = 3;   // DWMWA_SYSTEMBACKDROP_TYPE = DWMSBT_TRANSIENTWINDOW
        int hr = Native.DwmSetWindowAttribute(h, 38, ref type, 4);
        if (hr != 0) Console.Error.WriteLine("acrylic: DWMWA_SYSTEMBACKDROP_TYPE failed 0x" + hr.ToString("X"));
    }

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

    public void Changed() {   // from a WinEvent (already on our thread): follow right now
        if (refitQueued) return;
        refitQueued = true;
        Glass.Dispatcher.BeginInvoke(DispatcherPriority.Send, new Action(delegate { refitQueued = false; Refit(); }));
    }

    // Both windows go; the answer is "exit" unless one was given.
    void Close() {
        if (closing) return;
        closing = true;
        if (!answered) { answered = true; Program.Answer(Id, "exit"); }
        foreach (IntPtr h in hooks) if (h != IntPtr.Zero) Native.UnhookWinEvent(h);
        hooks = new IntPtr[0];
        if (follow != null) follow.Stop();
        if (timer != null) timer.Stop();
        if (clickWatch != null) clickWatch.Stop();
        if (cap != null) { cap.Dispose(); cap = null; }
        try { Glass.Close(); } catch { }
        try { PillWin.Close(); } catch { }
        Program.Forget(this);
    }

    public void Kill() { Close(); }   // the plugin closed it (another tab, the limit answered elsewhere)

    // ---- layout
    void FitGlass() {
        IntPtr h = new WindowInteropHelper(Glass).Handle;
        if (h == IntPtr.Zero) { dip = Native.ScaleAt(tgt); Place(); return; }   // no glass (the toast): the pill still follows
        IntPtr after = Preview ? new IntPtr(-1) : IntPtr.Zero;
        uint flags = Preview ? 0x0010u : 0x0014u;     // NOACTIVATE (+ NOZORDER when owned)
        int x = tgt.X, y = tgt.Y;
        if (parked) {   // off every screen, same size: it draws there, then moves in at once
            var vs = System.Windows.Forms.SystemInformation.VirtualScreen;
            x = vs.Right + 100; y = vs.Top;
        }
        Native.SetWindowPos(h, after, x, y, tgt.Width, tgt.Height, flags);
        uint dpi = Native.GetDpiForWindow(h);
        if (dpi > 0) dip = dpi / 96.0;
        Shape(h);
        Place();
    }

    // Rounded like the app's window (none when maximized). A browser page: rounded
    // only where it meets the window's rounded corners; a 1-pixel strip left open
    // where it meets the window's edge (the mouse at the edge still reaches the
    // browser: hidden tabs and panels slide out); holes where the browser's tab
    // strip lies over it (a panel that slid out, a floating one).
    void Shape(IntPtr h) {
        if (Acrylic) {   // no region (see AcrylicFit): Windows rounds it, or not
            int p = square || paged ? 1 : 2;
            Native.DwmSetWindowAttribute(h, 33, ref p, 4);
            Native.SetWindowRgn(h, IntPtr.Zero, true);
            return;
        }
        int W = tgt.Width, H = tgt.Height, r = (int)Math.Round(8 * dip);
        var holes = new List<Drawing.Rectangle>();
        if (paged) {
            foreach (Drawing.Rectangle t in tabRects) {
                Drawing.Rectangle x = Drawing.Rectangle.Intersect(t, tgt);
                if (x.Width <= 0 || x.Height <= 0 || (long)x.Width * x.Height > (long)W * H / 2) continue;
                x.Offset(-tgt.X, -tgt.Y);
                holes.Add(x);
            }
        }
        if (!paged) {
            int pref = square ? 1 : 2;   // DWMWCP_DONOTROUND / DWMWCP_ROUND, like the app
            Native.DwmSetWindowAttribute(h, 33, ref pref, 4);
            Native.SetWindowRgn(h, IntPtr.Zero, true);
            return;
        }
        int none = 1; Native.DwmSetWindowAttribute(h, 33, ref none, 4);
        bool round = !square;
        IntPtr rg = round ? Native.CreateRoundRectRgn(0, 0, W + 1, H + 1, 2 * r, 2 * r) : Native.CreateRectRgn(0, 0, W, H);
        if (round) {   // square again wherever the page isn't in the window's corner
            Square(rg, !(edgeL && edgeT), 0, 0, r);
            Square(rg, !(edgeR && edgeT), W - r, 0, r);
            Square(rg, !(edgeL && edgeB), 0, H - r, r);
            Square(rg, !(edgeR && edgeB), W - r, H - r, r);
        }
        if (edgeL) Cut(rg, new Drawing.Rectangle(0, 0, 1, H));
        if (edgeR) Cut(rg, new Drawing.Rectangle(W - 1, 0, 1, H));
        if (edgeT) Cut(rg, new Drawing.Rectangle(0, 0, W, 1));
        foreach (Drawing.Rectangle x in holes) Cut(rg, x);
        Native.SetWindowRgn(h, rg, true);   // the window owns the region now
    }
    static void Square(IntPtr rg, bool yes, int x, int y, int r) {
        if (!yes) return;
        IntPtr b = Native.CreateRectRgn(x, y, x + r, y + r);
        Native.CombineRgn(rg, rg, b, 2);   // RGN_OR
        Native.DeleteObject(b);
    }
    static void Cut(IntPtr rg, Drawing.Rectangle x) {
        IntPtr b = Native.CreateRectRgn(x.X, x.Y, x.Right, x.Bottom);
        Native.CombineRgn(rg, rg, b, 4);   // RGN_DIFF
        Native.DeleteObject(b);
    }

    // ---- the browser's tab strip, as screen readers see it (Chromium and Firefox
    // both show it as a "Tab" list outside the web page). Read on a background
    // thread: UI Automation waits on the browser, and the browser can wait on us.
    void WatchTabs() {
        IntPtr hw = Hwnd;
        var t = new Thread(delegate() {
            List<System.Windows.Automation.AutomationElement> tabs = null;
            DateTime refind = DateTime.MinValue;
            string last = "";
            while (!closing) {
                try {
                    if (tabs == null || DateTime.Now >= refind) {
                        tabs = FindTabs(System.Windows.Automation.AutomationElement.FromHandle(hw));
                        refind = DateTime.Now.AddSeconds(tabs.Count > 0 ? 8 : 3);
                    }
                    var rects = new List<Drawing.Rectangle>();
                    foreach (var el in tabs) {
                        Rect b = el.Current.BoundingRectangle;
                        if (b.IsEmpty || b.Width < 4 || b.Height < 4) continue;
                        rects.Add(new Drawing.Rectangle((int)Math.Round(b.X), (int)Math.Round(b.Y),
                                                        (int)Math.Round(b.Width), (int)Math.Round(b.Height)));
                    }
                    string key = string.Join(";", rects.ConvertAll(delegate(Drawing.Rectangle x) { return x.ToString(); }).ToArray());
                    if (key != last) {
                        last = key;
                        Glass.Dispatcher.BeginInvoke(new Action(delegate {
                            if (closing) return;
                            tabRects = rects;
                            IntPtr gh = new WindowInteropHelper(Glass).Handle;
                            if (gh != IntPtr.Zero && hasArea) { if (Acrylic) Refit(); else Shape(gh); }
                        }));
                    }
                } catch {
                    tabs = null;   // gone (the window changed or closed): look again
                    if (!Native.IsWindow(hw)) return;
                }
                Thread.Sleep(150);
            }
        });
        t.IsBackground = true;
        t.SetApartmentState(ApartmentState.MTA);
        t.Start();
    }

    // The tab list's whole panel (a vertical strip: the list itself may be just its
    // top row): its biggest ancestor still well under half the window.
    static System.Windows.Automation.AutomationElement Panel(System.Windows.Automation.AutomationElement tab,
                                                             System.Windows.Automation.AutomationElement root) {
        Rect w = root.Current.BoundingRectangle;
        double limit = w.Width * w.Height * 0.4;
        var walker = System.Windows.Automation.TreeWalker.ControlViewWalker;
        var best = tab;
        Rect tb = tab.Current.BoundingRectangle;
        var a = walker.GetParent(tab);
        for (int i = 0; i < 6 && a != null; i++) {
            Rect r = a.Current.BoundingRectangle;
            if (r.IsEmpty || r.Width * r.Height >= limit || !r.Contains(tb)) break;
            best = a;
            a = walker.GetParent(a);
        }
        return best;
    }

    static List<System.Windows.Automation.AutomationElement> FindTabs(System.Windows.Automation.AutomationElement root) {
        var found = new List<System.Windows.Automation.AutomationElement>();
        var walker = System.Windows.Automation.TreeWalker.ControlViewWalker;
        var queue = new Queue<KeyValuePair<System.Windows.Automation.AutomationElement, int>>();
        queue.Enqueue(new KeyValuePair<System.Windows.Automation.AutomationElement, int>(root, 0));
        int seen = 0;
        while (queue.Count > 0 && seen < 1500) {
            var it = queue.Dequeue();
            var c = walker.GetFirstChild(it.Key);
            while (c != null && seen < 1500) {
                seen++;
                var ct = c.Current.ControlType;
                if (ct == System.Windows.Automation.ControlType.Tab) found.Add(Panel(c, root));
                else if (ct != System.Windows.Automation.ControlType.Document && it.Value < 20)   // never inside a web page
                    queue.Enqueue(new KeyValuePair<System.Windows.Automation.AutomationElement, int>(c, it.Value + 1));
                c = walker.GetNextSibling(c);
            }
        }
        return found;
    }

    void Place() {
        area = new Rect(0, 0, tgt.Width / dip, tgt.Height / dip); hasArea = true;
        double fit = Math.Min(1.0, Math.Min((area.Width - 32) / 340.0, (area.Height - 32) / 400.0));
        fit = Math.Max(0.78, fit);   // a smaller window gets a smaller card, a big one the full size
        CardSize.ScaleX = fit; CardSize.ScaleY = fit;
        if (cap != null && frame != null) Compose(); else SizeGlass();
        Center();
    }

    void SizeGlass() {   // the picture covers the window plus PAD; its blurry edges fall outside
        double pd = PAD / dip;
        double w = shotW / dip + 2 * pd, h = shotH / dip + 2 * pd;
        foreach (Image img in new Image[] { WinBlur, Backdrop }) {
            img.Margin = new Thickness(-pd, -pd, 0, 0); img.Width = w; img.Height = h;
        }
        PBackdrop.Width = w; PBackdrop.Height = h;
        PBackdrop.Margin = new Thickness((tgt.X - pillRect.X) / dip - pd, (tgt.Y - pillRect.Y) / dip - pd, 0, 0);
    }

    void Center() {
        if (!hasArea) return;
        Rect a = area;
        Card.Margin = new Thickness(0);   // measured sizes include the margin
        Card.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        double cw = Card.DesiredSize.Width, ch = Card.DesiredSize.Height;
        Card.Margin = new Thickness(Math.Max(8, (a.Width - cw) / 2), Math.Max(8, (a.Height - ch) / 2), 0, 0);
        PlacePill();
    }

    // The pill window: just around the pill, at the top of the app's window.
    void PlacePill() {
        if (Pill.Visibility != Visibility.Visible) return;
        Pill.Margin = new Thickness(SHADOW);
        Pill.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        double pw = Pill.DesiredSize.Width - 2 * SHADOW, ph = Pill.DesiredSize.Height - 2 * SHADOW;
        Pill.CornerRadius = new CornerRadius(ph / 2);   // a true capsule
        int ww = (int)Math.Ceiling((pw + 2 * SHADOW) * dip), wh = (int)Math.Ceiling((ph + 2 * SHADOW) * dip);
        int x = tgt.X + (tgt.Width - ww) / 2, y = tgt.Y + (int)(16 * dip) - (int)(SHADOW * dip);
        pillRect = new Drawing.Rectangle(x, y, ww, wh);
        IntPtr h = new WindowInteropHelper(PillWin).Handle;
        if (h != IntPtr.Zero) Native.SetWindowPos(h, Preview ? new IntPtr(-1) : IntPtr.Zero, x, y, ww, wh, Preview ? 0x0010u : 0x0014u);
        else { PillWin.Left = x / dip; PillWin.Top = y / dip; PillWin.Width = ww / dip; PillWin.Height = wh / dip; }
        PBackdrop.Margin = new Thickness((tgt.X - x) / dip - PAD / dip, (tgt.Y - y) / dip - PAD / dip, 0, 0);
    }

    // ---- the glass follows the card and pill, frame by frame
    public void ClipGlass() {
        Clip(Card, 26.0, Backdrop, Root);
        Clip(Pill, Pill.ActualHeight / 2, PBackdrop, PRoot);
    }
    static void Clip(FrameworkElement el, double radius, Image img, Grid root) {
        if (el.Visibility != Visibility.Visible || el.Opacity <= 0.01 || el.ActualWidth <= 0) { img.Opacity = 0; return; }
        Rect b;
        try { b = el.TransformToAncestor(root).TransformBounds(new Rect(0, 0, el.ActualWidth, el.ActualHeight)); }
        catch { return; }
        double k = b.Width / Math.Max(1.0, el.ActualWidth);
        b.Offset(-img.Margin.Left, -img.Margin.Top);   // into the picture's own coordinates
        img.Clip = new RectangleGeometry(b, radius * k, radius * k);
        img.Opacity = el.Opacity;
    }

    // ---- motion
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

    // The app as it looks right now, sharp and unchanged, exactly under the glass.
    BitmapSource SharpShot() {
        try {
            if (cap != null) {
                Frame f = cap.Full();
                if (f != null) {
                    int x0 = Math.Max(0, tgt.X - frameRect.X), y0 = Math.Max(0, tgt.Y - frameRect.Y);
                    int w = Math.Min(tgt.Width, f.W - x0), h = Math.Min(tgt.Height, f.H - y0);
                    if (w > 0 && h > 0) {
                        var wb = new WriteableBitmap(w, h, 96, 96, PixelFormats.Bgr32, null);
                        wb.WritePixels(new Int32Rect(0, 0, w, h), f.Px, f.W * 4, (y0 * f.W + x0) * 4);
                        wb.Freeze();
                        return wb;
                    }
                }
            }
            return Photograph(1, 0, false);   // no capture: the screen under the (still invisible) glass
        } catch { return null; }
    }

    // The blur grows out of the sharp app (in) or melts back into it (out), like on a Mac.
    void BlurIn(Action then) {
        BitmapSource shot = SharpShot();
        if (shot != null) {
            Sharp.Source = shot;
            Sharp.Width = shot.PixelWidth / dip; Sharp.Height = shot.PixelHeight / dip;
            Sharp.BeginAnimation(UIElement.OpacityProperty, null); Sharp.Opacity = 1;
        } else Sharp.Opacity = 0;
        Dim.BeginAnimation(UIElement.OpacityProperty, null); Dim.Opacity = 0;
        sharpBlur.BeginAnimation(System.Windows.Media.Effects.BlurEffect.RadiusProperty, null); sharpBlur.Radius = 0;
        if (!parked) { parked = true; FitGlass(); }
        if (!Glass.IsVisible) Glass.Show();
        // move the window in only once the sharp picture has been drawn in it
        // (else a frame of background or finished blur would flash), then let the blur grow
        int frames = 0;
        EventHandler onRender = null;
        onRender = delegate {
            if (++frames < 2) return;
            CompositionTarget.Rendering -= onRender;
            if (closing) return;
            parked = false;
            FitGlass();
            if (then != null) then();
            var ease = new CubicEase(); ease.EasingMode = EasingMode.EaseInOut;
            sharpBlur.BeginAnimation(System.Windows.Media.Effects.BlurEffect.RadiusProperty, Anim(0, BLUR, 320, ease));
            Sharp.BeginAnimation(UIElement.OpacityProperty, Anim(Sharp.Opacity, 0, 340, ease));
            if (!Acrylic) Dim.BeginAnimation(UIElement.OpacityProperty, Anim(0, 1, 300, ease));
        };
        CompositionTarget.Rendering += onRender;
    }
    void BlurOut(EventHandler done) {
        IntPtr gh = new WindowInteropHelper(Glass).Handle;
        if (Acrylic && cap == null && gh != IntPtr.Zero && Glass.IsVisible && Native.SetWindowDisplayAffinity(gh, 0x11)) {
            // the screen under the glass without the glass (hidden from capture for a moment)
            var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(50);
            t.Tick += delegate {
                t.Stop();
                BitmapSource s = closing ? null : SharpShot();
                Native.SetWindowDisplayAffinity(gh, 0);
                BlurOutWith(s, done);
            };
            t.Start();
            return;
        }
        BlurOutWith(SharpShot(), done);
    }
    void BlurOutWith(BitmapSource shot, EventHandler done) {
        var ease = new CubicEase(); ease.EasingMode = EasingMode.EaseInOut;
        var last = Anim(Sharp.Opacity, 1, 260, ease);
        if (done != null) last.Completed += done;
        if (shot != null) {
            Sharp.Source = shot;
            Sharp.Width = shot.PixelWidth / dip; Sharp.Height = shot.PixelHeight / dip;
            sharpBlur.BeginAnimation(System.Windows.Media.Effects.BlurEffect.RadiusProperty, Anim(BLUR, 0, 260, ease));
            Sharp.BeginAnimation(UIElement.OpacityProperty, last);
        } else if (done != null) {
            var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(200);
            t.Tick += delegate { t.Stop(); done(this, EventArgs.Empty); };
            t.Start();
        }
        Dim.BeginAnimation(UIElement.OpacityProperty, Anim(Dim.Opacity, 0, 240, ease));
    }
    // FadeAlpha: the glass is shown at 254, not 255: a fully opaque window over
    // Chrome/Edge (and other apps that save power under covered windows) would
    // make them stop drawing, and the live picture would freeze. 254 looks the same.

    void Finish(string answer) {
        if (answered || held) return;
        if (Page && !Preview && glassOn && (answer == "ok" || answer == "close")) { Hold(answer); return; }
        answered = true;
        timer.Stop();
        Program.Answer(Id, answer);
        EventHandler close = delegate { Close(); };
        if (pillOn) { Shrink(Pill, PillScale, close); if (glassOn) BlurOut(null); }
        else { Shrink(Card, CardScale, null); BlurOut(close); }
    }

    // A website: the tab closes under the popup; the next tab decides (rearm or end).
    void Hold(string answer) {
        held = true;
        timer.Stop();
        Card.IsHitTestVisible = false;
        Program.Held(Id, answer);
        Native.SetForegroundWindow(Hwnd);   // the browser gets the keyboard back: Ctrl+W closes the tab
    }
    public void Rearm(string kind, int seconds) {   // the next tab is the same site: ready again, no animation
        if (closing) return;
        held = false; answered = false; extraUsed = false;
        Kind = kind; Seconds = seconds; left = seconds;
        Card.IsHitTestVisible = true;
        quiet = true;
        try { Begin(); } finally { quiet = false; }
    }
    public void End() {   // fades out (another site, the limit answered elsewhere)
        if (closing) return;
        if (!answered) { answered = true; Program.Answer(Id, "exit"); }
        timer.Stop();
        EventHandler close = delegate { Close(); };
        if (pillOn) { Shrink(Pill, PillScale, close); if (glassOn) BlurOut(null); }
        else if (glassOn && Glass.IsVisible) { Shrink(Card, CardScale, null); BlurOut(close); }
        else Close();
    }

    static string Clock(int s) { return s >= 60 ? string.Format("{0}:{1:00}", s / 60, s % 60) : s + " s"; }
    const string DOT = "·";

    // ---- phases
    void ShowCard(string body, string a, string b, bool countdown) {
        if (pillOn) { pillOn = false; Shrink(Pill, PillScale, delegate { if (!pillOn) PillWin.Hide(); }); }
        Msg.Text = body;
        BtnA.Content = a;
        if (!string.IsNullOrEmpty(b)) { BtnB.Content = b; BtnB.Visibility = Visibility.Visible; } else BtnB.Visibility = Visibility.Collapsed;
        Main.Visibility = Visibility.Visible; SheetBox.Visibility = Visibility.Collapsed;
        Count.Visibility = countdown ? Visibility.Visible : Visibility.Collapsed;
        Card.Visibility = Visibility.Visible;   // a collapsed card measures 0 wide
        Center();
        Native.SetForegroundWindow(new WindowInteropHelper(Glass).Handle);
        if (!glassOn) {   // the card pops the moment the glass is in place
            glassOn = true;
            Card.Opacity = 0;
            BlurIn(delegate { Pop(Card, CardScale, 0.82, 0.42, 400); });
        } else if (!quiet) Pop(Card, CardScale, 0.82, 0.42, 400);
    }
    void ShowPill(string button) {
        if (glassOn) {   // step aside: the app is usable again around the pill
            glassOn = false;
            Shrink(Card, CardScale, null);
            BlurOut(delegate { if (!glassOn) Glass.Hide(); });
        }
        if (!string.IsNullOrEmpty(button)) { PillBtn.Content = button; PillBtn.Visibility = Visibility.Visible; } else PillBtn.Visibility = Visibility.Collapsed;
        Pill.Visibility = Visibility.Visible;
        PlacePill();
        pillOn = true;
        if (!PillWin.IsVisible) PillWin.Show();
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
        if (pillOn) PlacePill();   // the countdown changes the pill's width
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
            case "locked":   // Ask, with the passcode lock on: no ignoring
                step = "ask";
                ShowCard("You've reached your limit on " + App + ".", "OK", "", false);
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
                PillText.Text = Seconds + " minutes left on " + App + " today";
                ShowPill("");
                step = "toast"; left = 5; timer.Start();
                break;
        }
    }

    // ---- follow the app's window (WinEvents, plus a check every 250 ms); photos only without live capture
    void OnFollow(object sender, EventArgs e) {
        DateTime t = DateTime.Now;
        if (t >= nextPoll) Refit();
        if (paged && !Preview && glassOn && !answered && !held) BrowserHover();
        if (cap == null && !Acrylic && !shooting && t >= nextShot && !Preview && !answered && glassOn && AppInFront()) {
            nextShot = t.AddSeconds(1);
            RefreshPhoto();
        }
    }

    // The mouse on the browser's own visible parts (its tabs, a panel, the 1-pixel
    // edge): the browser gets the focus back, so panels that slide out on hover do
    // (browsers only do that in their active window). A click on the card takes it again.
    // Back on the card without having clicked in the browser: the card takes the focus
    // again (the panel slides back in). After a click (a tab, the address bar) the
    // browser keeps it: someone may be typing there.
    bool handedOff, clickedInBrowser;
    DispatcherTimer clickWatch;
    void BrowserHover() {
        Native.POINT p;
        if (!Native.GetCursorPos(out p)) return;
        IntPtr under = Native.WindowFromPoint(p);
        bool overBrowser = under != IntPtr.Zero && Native.GetAncestor(under, 2) == Hwnd;   // GA_ROOT
        IntPtr fg = Native.GetForegroundWindow();
        IntPtr me = new WindowInteropHelper(Glass).Handle;
        if (overBrowser && fg == me) {
            Native.SetForegroundWindow(Hwnd);
            handedOff = true; clickedInBrowser = false;
            if (clickWatch == null) {
                clickWatch = new DispatcherTimer(); clickWatch.Interval = TimeSpan.FromMilliseconds(15);
                clickWatch.Tick += delegate {
                    if (!handedOff) { clickWatch.Stop(); return; }
                    if ((Native.GetAsyncKeyState(0x01) & 0x8000) != 0 || (Native.GetAsyncKeyState(0x02) & 0x8000) != 0) {
                        Native.POINT q; IntPtr u;
                        if (Native.GetCursorPos(out q) && (u = Native.WindowFromPoint(q)) != IntPtr.Zero && Native.GetAncestor(u, 2) == Hwnd)
                            clickedInBrowser = true;
                    }
                };
            }
            clickWatch.Start();
        } else if (!overBrowser && handedOff) {
            handedOff = false;
            if (clickWatch != null) clickWatch.Stop();
            if (!clickedInBrowser && fg == Hwnd && under != IntPtr.Zero && Native.GetAncestor(under, 2) == me)
                Native.SetForegroundWindow(me);
        }
    }

    void Refit() {
        nextPoll = DateTime.Now.AddMilliseconds(250);
        if (Preview || closing) return;
        if (!Native.IsWindow(Hwnd)) { Close(); return; }   // the app closed: nothing left to ask
        Drawing.Rectangle now;
        if (!GetTarget(out now)) {   // minimized or hidden (in the tray): out of the way
            if (Glass.IsVisible) Glass.Hide();
            if (PillWin.IsVisible) PillWin.Hide();
            return;
        }
        if (glassOn && !Glass.IsVisible) { Glass.Show(); nextShot = DateTime.Now; }
        if (pillOn && !PillWin.IsVisible) PillWin.Show();
        if (now != tgt) {
            tgt = now;
            FitGlass();
            if (cap == null) {   // a fresh photo soon, also while it's still being dragged
                DateTime soon = DateTime.Now.AddMilliseconds(150);
                if (nextShot > soon) nextShot = soon;
            }
        }
    }

    void RefreshPhoto() {
        // photograph what's under us without photographing ourselves: hidden
        // from screen capture for a moment (it stays on the screen)
        IntPtr h = new WindowInteropHelper(Glass).Handle;
        if (!Native.SetWindowDisplayAffinity(h, 0x11)) return;   // WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+)
        shooting = true;
        var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(60);
        t.Tick += delegate {
            t.Stop();
            if (!closing && AppInFront()) UsePhoto(Photograph(16, PAD));
            if (!closing) Native.SetWindowDisplayAffinity(new WindowInteropHelper(Glass).Handle, 0);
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

    public static void Held(int id, string answer) {
        Console.Out.WriteLine("h|" + id + "|" + answer);
        Console.Out.Flush();
    }

    public static void Answer(int id, string answer) {
        Console.Out.WriteLine("a|" + id + "|" + answer);
        Console.Out.Flush();
    }

    public static void Forget(Popup p) { popups.Remove(p); }

    static void Handle(string line) {
        string[] f = line.Split('|');
        if (f[0] == "quit") { Quit(); return; }
        if ((f[0] == "close" || f[0] == "end" || f[0] == "rearm") && f.Length >= 2) {
            int id; if (!int.TryParse(f[1], out id)) return;
            foreach (Popup p in popups.ToArray()) {
                if (p.Id != id) continue;
                if (f[0] == "close") p.Kill();
                else if (f[0] == "end") p.End();
                else if (f.Length >= 4) { int secs; int.TryParse(f[3], out secs); p.Rearm(f[2], secs); }
            }
            return;
        }
        if (f[0] != "show" || f.Length < 9) return;
        var pop = new Popup();
        try {
            pop.Id = int.Parse(f[1]); pop.Kind = f[2]; pop.Accent = f[3]; pop.Dark = !f[4].StartsWith("light"); pop.Solid = f[4].EndsWith("-solid");
            pop.Acrylic = f[4].EndsWith("-acrylic") && Popup.AcrylicOk();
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
        // the slow first calls (XAML, windows, capture, the GPU) happen now, while nobody waits
        try {
            foreach (bool glass in new bool[] { true, false }) {
                string xaml = Popup.Xaml;
                foreach (string k in new string[] { "ACCENT", "TINT", "RIM", "TEXT", "DIM", "ROW", "SEP", "HOVER", "SAND", "VEIL" })
                    xaml = xaml.Replace("{" + k + "}", "#80808080");
                if (glass) xaml = xaml.Replace("AllowsTransparency=\"True\" Background=\"Transparent\"", "AllowsTransparency=\"False\" Background=\"#FF202020\"");
                var w = (Window)XamlReader.Parse(xaml);
                w.ShowActivated = false; w.Topmost = false;
                w.WindowStartupLocation = WindowStartupLocation.Manual;
                w.Left = -20000; w.Top = -20000; w.Width = 400; w.Height = 400;
                ((FrameworkElement)w.FindName("Card")).Opacity = 1;
                ((TextBlock)w.FindName("Msg")).Text = "You've reached your limit.";
                w.Show();
                var t = new DispatcherTimer(); t.Interval = TimeSpan.FromMilliseconds(250);
                t.Tick += delegate { t.Stop(); w.Close(); };
                t.Start();
            }
            IntPtr hb = Native.Snap(0, 0, 64, 64, 8, 8); Drawing.Image.FromHbitmap(hb).Dispose(); Native.DeleteObject(hb);
            var unused = System.Windows.Forms.Screen.FromRectangle(new Drawing.Rectangle(0, 0, 10, 10)).Bounds;
            var vs = System.Windows.Forms.SystemInformation.VirtualScreen;
            Native.PageRect(IntPtr.Zero);
            Gpu.Init();
        } catch (Exception e) { Console.Error.WriteLine("warm: " + e.Message); }
    }

    // Last resort: a UI thread stuck for ~9 s leaves a frozen popup on the screen
    // ("not responding"). Note where it was stuck and quit: the plugin starts a new shield.
    static void Watchdog(Thread uiThread) {
        while (true) {
            var pong = new ManualResetEvent(false);
            ui.BeginInvoke(DispatcherPriority.Send, new Action(delegate { pong.Set(); }));
            // twice: after the PC wakes from sleep the first wait can run out at once
            if (!pong.WaitOne(6000) && !pong.WaitOne(3000)) {
                string where;
#pragma warning disable 618
                try { uiThread.Suspend(); try { where = new StackTrace(uiThread, false).ToString(); } finally { uiThread.Resume(); } }
                catch (Exception e) { where = "(no stack: " + e.Message + ")"; }
#pragma warning restore 618
                try {
                    File.WriteAllText(System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "shield-hang.txt"),
                                      DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " stuck for 9 s:\r\n" + where);
                } catch { }
                Process.GetCurrentProcess().Kill();
            }
            pong.Close();
            Thread.Sleep(1000);
        }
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
        string xamlPath = System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "shield.xaml");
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

        var uiThread = Thread.CurrentThread;
        var dog = new Thread(delegate() { Watchdog(uiThread); });
        dog.IsBackground = true; dog.Start();
        ui.BeginInvoke(new Action(delegate {
            Warm();
            Console.Out.WriteLine("ready");
            Console.Out.Flush();
        }));
        app.Run();
        return 0;
    }
}
