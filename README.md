# Screen Time for Fenn

How long you actively use this PC, per app, with graphs like the phone's
Screen Time: today's hours, the week and the month stacked by category,
your most used apps with their own icons, a daily goal and per-app limits.

## Contents

- [What it does](#what-it-does)
- [What counts as screen time](#what-counts-as-screen-time)
- [Settings](#settings)
- [Known limits](#known-limits)
- [Privacy and network](#privacy-and-network)
- [How it works (for developers)](#how-it-works-for-developers)
- [Requirements and install](#requirements-and-install)
- [Changelog](#changelog)

## What it does

- **Tile:** today's screen time and the app you used most. With a daily
  goal, a ring fills up (orange once you pass it). Works in every tile
  size; the large tile adds today's hours as a mini chart.
- **Overview:** Day, Week or Month, with arrows to go back in time.
  - **Day:** total screen time, 24 hourly bars stacked by category, and
    how it compares with your usual day.
  - **Week / Month:** the daily average (and the total), a bar per day
    stacked by category with an average line, compared with the previous
    week or month. Click a bar to open that day.
  - Top categories under the chart, a category donut, the first activity,
    longest session, app switches (or busiest day and active days), and
    your most used apps.
- **Apps:** every app you used in the period with its icon, time and
  category. Click one for its last 14 days, today, this week and its daily
  average; change its category (history follows), set a daily limit, hide
  it from the lists (it still counts in your totals), stop counting it, or
  delete its history.
- **Websites:** browsers get an arrow in the lists that opens the sites you
  spent the time on, each with its icon: YouTube 24 m, CNN 10 m, and
  "Other pages" for new tabs and settings. A browser's page lists every site
  for the period. Private and incognito windows count as one **Private
  browsing** row with no sites. The eye button hides a site (or Private
  browsing) from the list; Settings shows them again.
- **Web apps:** YouTube, Instagram, Facebook, X, TikTok, Reddit, Netflix,
  Twitch, WhatsApp Web, ChatGPT and about 30 more are listed as apps of
  their own (marked "web"), wherever you use them. Their time comes out of
  the browser's row, so nothing counts twice; the browser's website list
  still shows them. Any site can be made an app (or not) on its page.
- **Installed web apps** (Instagram from the Microsoft Store, sites
  installed as apps from Edge or Chrome) count as apps of their own with
  their own name and icon, never as browser time.
- **Website pages:** click a site for its last 14 days, category, a daily
  limit, and the hide options. At a site's limit, Ask and Strict close the
  site's tab (Ctrl+W in that browser window).
- **Limits:** a daily goal (1 to 8 hours) and per-app daily limits (15 min
  to 4 h) with progress bars. A limit stays until you turn it off, or for
  today, 7 or 30 days. A new limit counts from the moment you set it: time
  already used that day doesn't count toward it (it still shows in the
  app's totals). Five minutes before a limit, a small "5 minutes
  left" pill appears at the top of the screen. At the limit, one of three
  modes (Limits page):
  - **Notify:** Screen Time opens in Fenn's notch with the Limits page.
  - **Ask:** a "Time Limit" window like on iPhone. **OK** closes the app the
    normal way (it can still ask you to save); **Ignore Limit** offers *One
    More Minute*, *Remind Me in 15 Minutes* and *Ignore Limit for Today*.
  - **Strict:** the app closes and stays closed until midnight; opening it
    again closes it again. With **Give me time to save first** (on by
    default) you get 30 seconds with a small countdown at the top of the
    screen, then "Did you save your work?" with *Yes, close it* or, once,
    *15 more seconds*. Anything still running 5 seconds after the normal
    close is force-closed. Strict asks for confirmation before it turns on.
  - **Preview the window** on the Limits page shows the popup without
    closing anything.
- **Passcode lock** (Limits page): a 4-digit passcode, typed on a keypad
  (or the number keys) and shown as dots, like on iPhone. While limits are
  locked they can only get stricter: a new or lower limit, a stricter mode.
  Raising or removing a limit, letting it expire, a softer mode, pausing
  tracking, not counting an app, turning website tracking off, a shorter
  idle limit, deleting history and **Ignore Limit** in the Time Limit window
  are locked. The passcode unlocks everything for 15 minutes, **once a
  day**; after five wrong tries in a row the next one has to wait (1, 5, 15
  minutes, then an hour). There is no way to recover a forgotten passcode in
  Screen Time.

## What counts as screen time

Once a second the plugin looks at the app in the foreground and counts that
second for it, but only while you are actually using the PC:

- **Idle:** time counts until there has been no keyboard or mouse input for
  5 minutes (1 to 30 in Settings).
- **Fullscreen:** a video or game in fullscreen keeps counting without input
  (can be switched off).
- **Locked, asleep:** nothing counts while the PC is locked or asleep; a
  single step never adds more than 2.5 seconds, so sleep and clock jumps add
  nothing.
- **Watching in another window** (Settings, on by default): a video or song
  playing in a window you can see, like YouTube in a second window while you
  chat, counts for that app too, and watching it without touching the PC
  counts as screen time. "Playing" means Windows hears sound from that
  program right now, or Windows' media controls (the ones beside the volume)
  say it's playing, so a muted video counts too. "You can see it" means at
  least 40% of the window is uncovered and not minimized, so Spotify playing
  in the tray never counts.
  Your total still counts each minute once; app times can then add up to
  more than the total, and the Overview says how much was watched. Switch it
  off to count only the window in front. Limits always count only the
  window in front.
- **Only real windows:** a window counts only if Windows would show it on
  the taskbar and in Alt+Tab, so overlays (NVIDIA, Game Bar, Discord), tool
  windows, hidden and background windows never count, whatever app they
  belong to. A dialog or menu counts for the app it belongs to.
- **Not counted:** the desktop, taskbar, Start, search, the lock screen,
  Snipping Tool and Fenn itself, plus any app you choose not to count.
- **Apps** are told apart by their program file and named from it. Browsers
  that all ship a `chrome.exe` (Helium, Brave builds, ...) are kept apart by
  the name the program gives itself.

## Settings

**Tracking:** idle limit · keep counting in fullscreen · pause tracking (also
the pause button in the page header).
**Display:** week starts on Monday or Sunday · 24-hour clock · Time Limit
window: **Glass**, **Solid** (a filled card) or **Acrylic (test)** · accent
color (Fenn's own or any other).
**Alerts:** alert on limits and the goal · goal progress ring on Fenn's island.
**Websites:** track websites in browsers · show private browsing in lists.
**Hidden apps:** apps left out of the lists (still counted), with a button to show them again.
**Ignored apps:** apps you stopped counting, with a button to count them again.
**Data:** keep history for 90 days, a year or forever · **Export CSV** (to
Downloads) · **Delete all data** (click twice).

## Known limits

- The passcode lock is a self-control aid, not parental control: anyone using
  this Windows account can still close Fenn, remove the plugin, edit its
  `settings.json` or change the PC's date to get another day's unlock.
- Apps running as administrator can't be closed by Screen Time (Windows
  doesn't allow it); they get the popup only.
- System apps, shells (Terminal, PowerShell, Command Prompt), File Explorer
  and Fenn can't get a limit, so you can't lock yourself out of Windows.
- Over some exclusive-fullscreen games the popup may only show after Alt+Tab.
- Apps that hide in the tray when their window closes (Discord, Steam) stay
  in the tray in Ask mode; Strict ends them.
- A website's popup covers only the page, so you can switch tabs; it closes
  the tab when you click OK (or Strict's time is up) while that site is showing.

- Screen Time only counts while Fenn is running. Time before Fenn starts,
  or after it is closed, is not recorded.
- A video in a window (not fullscreen) with no keyboard or mouse input stops
  counting after the idle limit.
- Websites work in Chrome, Edge, Brave, Opera, Vivaldi, Helium and other
  Chromium browsers, and in Firefox and its relatives (LibreWolf, Zen,
  Floorp, Waterfox...). A browser that isn't on Screen Time's list is found
  by its engine: a Chromium or Firefox window with an address bar (it may
  take a few seconds the first time). Browsers on other engines count as one
  app. Firefox's private windows are recognised in any language; Chromium
  browsers' by their "Incognito", "InPrivate" or "Private" label, so one in
  another language may show its private windows as ordinary ones.
- Sites without an icon in the browser's cache (or only an ICO or SVG one)
  get a coloured letter.
- Store apps hosted by Windows' ApplicationFrameHost are recognised by their
  own program where Windows allows it.

## Privacy and network

- **No network at all.** The plugin never connects anywhere.
- Apps: only the program name of the foreground app is used. Keystrokes,
  screenshots and the clipboard are never read.
- The passcode is never stored: only a salted PBKDF2-SHA256 hash of it, in
  `settings.json`.
- Websites (can be switched off): the browser's address bar is read the way
  screen readers do it, and only the site's name (`youtube.com`) is kept;
  the full address, the page title and the page are never stored or passed
  on. Firefox private windows are recognised from the window's taskbar id. Site icons are copied from the browser's own icon
  cache on this PC (read-only copy).
- Everything is in the plugin's data folder (`FENN_DATA_DIR`):
  `settings.json`, `apps.json` (name, program path and category of each
  app), one `day-YYYY-MM-DD.json` per day (with time per site), `icons\`
  (app and site icons), `tmp\` (copies of browsers' icon caches) and
  `bin\shield-<version>.exe`.
- `shield.exe` is the Time Limit window as a small program. Screen Time
  builds it on your PC from its own source file (`shield.cs`, in the plugin
  folder, readable) with the C# compiler that comes with Windows (.NET
  Framework 4). Nothing is downloaded. It runs only while you have limits
  set, ends with the plugin, and never connects anywhere.
- While a Time Limit window is open, it watches the app it covers through
  Windows' own window capture (the one screen recorders use), shrunk to a
  tiny picture on the graphics card, only to draw the live blur. Pictures stay
  in memory and are never saved or sent. With **Acrylic (test)** there is no
  capture at all: Windows draws the blur itself.

## Disclaimer

**Please read this before turning on Ask or Strict.**

- **App limits can close other programs.** Ask and Strict close apps for
  you, and Strict can force-close them (end their process). **Unsaved work,
  documents, downloads, game progress, calls or any other data in those
  programs can be lost.** Screen Time asks every app to close the normal
  way first, and Strict can give you time to save, but whether an app saves
  its data is up to that app. Website limits close the browser tab.
- **You choose to use these features, at your own risk.** Ask and Strict
  are off until you turn them on, and Strict asks you to confirm first.
  Notify mode (the default) never closes anything.
- **Times are estimates.** Screen time, website time and limits are worked
  out from which window is in front, keyboard and mouse activity, audio and
  the browser's address bar. They can be wrong or incomplete, and limits
  can fire early, late or not at all. Don't rely on Screen Time where
  accuracy matters (billing, work hours, legal or medical purposes).
- **Not a security or parental-control tool.** Anyone with access to the
  PC can change the settings, stop Fenn or the plugin, or use another
  program or browser. Don't rely on it to supervise or protect anyone.
- **No warranty, no liability.** Screen Time is provided "as is", without
  warranty of any kind. To the fullest extent the law allows, its author
  and contributors are not liable for any loss of data, work, income or
  time, or any other direct, indirect, incidental or consequential damage
  arising from installing or using it, even if told such damage is
  possible. See [LICENSE](LICENSE).
- **Not affiliated.** Screen Time is an independent plugin. It is not made,
  endorsed or supported by Apple, Microsoft, Fenn's developers, or any app
  or website it shows. App and website names and icons belong to their
  owners and are shown only to identify them; icons come from your own PC.

By installing or using Screen Time you accept these terms. If you don't,
don't install it, or keep the limit mode on Notify.

## How it works (for developers)

- `winapi.py` (ctypes): the foreground window's process and program,
  ApplicationFrameHost children for Store apps, idle time (`GetLastInputInfo`),
  the lock screen (`OpenInputDesktop`), fullscreen windows, and app names from
  the program's version info. `python winapi.py` prints what it sees once a
  second, to check detection without Fenn.
- `icons.py`: the shell's icon for each program (`IShellItemImageFactory`),
  saved as PNG on a background thread.
- `browser.ps1` + `sites.py`: a long-running PowerShell helper reads the
  front browser window's address bar with UI Automation every 2 seconds
  (only while a browser is in front) and answers with just the host name
  and whether the window is private. Site icons come from Chromium's
  `Favicons` and Firefox's `favicons.sqlite`.
- `events.py`: Windows tells Screen Time the moment another window comes to
  the front, or a browser window's title changes (a tab switch or a page
  loading), through `SetWinEventHook` on a thread of its own; title events
  are only asked for browsers that were in front. Limits are checked right
  then instead of at the next one-second tick.
- **Acrylic (test):** Windows 11 22H2+ draws the blur itself
  (`DWMWA_SYSTEMBACKDROP_TYPE` = transient window acrylic, kept looking active
  through `WM_NCACTIVATE`, on a WindowChrome frame). No capture, about 3% of a
  core instead of ~38% over a moving page. A window region would switch the
  acrylic off, so on websites the window stops short of the browser's tab
  strips instead of having holes cut in it. Elsewhere it falls back to Glass.
- `memtrim.py`: every 10 s, the plugin and the programs it started (shield,
  `browser.ps1`, `media.ps1`) that have been quiet for 30 s give their idle
  memory back to Windows (`EmptyWorkingSet`; never a shield with a popup up).
  Windows hands it straight back when they need it.
- `shield.cs` + `shield.xaml` + `popup.py`: the Time Limit window (WPF) with a
  quick spring scale-in, the Ignore sheet, the save countdown pill and the
  5-minute toast. `popup.py` compiles `shield.cs` with Windows' own `csc.exe`
  into the data folder (once per version of the source) and keeps it running
  while limits are set (about 75 MB): every popup is a window it opens in
  about 0.1 s and moves with its app within a few milliseconds (WinEvents).
  The blur is an ordinary window (resizes for free; fades with whole-window
  alpha, capped at 254 so Chromium apps under it keep drawing) showing the
  app live: Windows.Graphics.Capture of the app window, shrunk on the GPU
  with mipmaps (Direct3D 11) so only a ~100 px picture is read back per
  frame. The pill and toast are a small transparent window of their own.
  Without the capture (Windows 10, where it would add a yellow border), the
  screen under the app is photographed once a second, only while it's in front.
  Lines in (`show|...`, `close|id`, `quit`), lines out (`ready`,
  `a|id|answer`). `limit.ps1` is the same window in PowerShell, one process
  per popup, used until the shield is built or if it can't be. The blur
  photos are taken already shrunk (GDI StretchBlt, HALFTONE), and website
  popups sit over exactly the browser's page (Chromium's page window, or
  Firefox's content area as UI Automation sees it), wherever the tabs are.
  The browser's tab panel is cut out of the glass when it lies over the page
  (a panel that slides out on hover, a floating one); a background thread
  reads its place with UI Automation a few times a second while a website's
  popup is open.
  `winapi.py` closes apps by posting WM_CLOSE to their windows and, in
  Strict, ending the processes left after 5 seconds.
- `audio.py`: Windows Core Audio sessions on every output device; programs
  whose sound level is above silence (matched by exe path, because browsers
  play from helper processes). `media.ps1` lists the app ids Windows' media
  controls report as playing (muted included), matched to windows by their
  AppUserModelID. `winapi.visible_fraction()` checks which
  window is on top at 24 points over a window.
- `store.py`: day files, categories, periods and aggregation, CSV export.
- `main.py`: sampling once a second, alerts, the tile and every page.
  Charts are drawn on Fenn canvases that remember their clickable areas
  (`draw.py`).
- Day files are written every 30 seconds while something changed, and when
  Fenn quits.

## Requirements and install

- Windows 10 or 11
- Python 3.8+ (Fenn offers to download it if it's missing), standard library only

Use **Install in Fenn** on the marketplace listing, or by hand:

```powershell
git clone https://github.com/lucaslapos8-cloud/fenn-screentime.git "$env:APPDATA\Fenn\plugins\screentime"
```

## License

MIT, see [LICENSE](LICENSE). `fenn.py` is Fenn's plugin helper (MIT, © The
Nook contributors).

## Changelog

**1.0.4**
- Much lighter while idle: Screen Time and its helper programs give memory
  they aren't using back to Windows after 30 quiet seconds. In Task Manager
  it drops from about 165 MB to about 15-20 MB; popups open just as fast.
- Settings > Display > Time Limit window > **Acrylic (test)**: Windows 11's
  own live acrylic behind the card, like in Windows' own apps. It uses far
  less CPU than Glass while the page under it moves. Needs Windows 11 22H2 or
  later with Transparency effects on (otherwise you get Glass). On websites it
  stops short of the browser's tab strips instead of leaving holes for them,
  and the card has no drop shadow.

**1.0.3**
- A native shield: the Time Limit window is now a small program Screen Time
  builds on your PC (with the C# compiler that comes with Windows) and keeps
  ready while you have limits. Popups show in about 0.1 s, follow their
  window within a few milliseconds, and use about half the memory of before.
- Live blur (Windows 11): the app keeps moving under the frosted glass, like
  on a Mac. Resizing a window by its edges is smooth, with the blur glued to
  it, and switching apps never shows another app's picture in the blur.
- The blur grows out of the sharp app when a Time Limit window opens and melts
  back into it when it closes, together with the card's spring.
- Several tabs of a blocked site: OK closes the tab and the Time Limit window
  simply stays for the next tab of the same site (no new animation); it closes
  when the next tab is another site. Strict does the same.
- Settings > Display > Time Limit window: Glass (as before) or Solid, a filled
  card with no see-through. The blurred app behind it stays the same.
- Passcode lock for limits: locked limits can only get stricter, and the
  passcode unlocks them once a day for 15 minutes (Limits page).
- Fixed: pressing OK on a website's last tab could freeze the Time Limit
  window ("not responding") and leave the browser half-closed.
- Websites in every browser engine: Firefox (also a brand-new one whose
  address bar appears a few seconds late), its relatives, and any Chromium
  or Firefox-based browser not on the list, found by its address bar.
  Firefox private windows are recognised in any language, and Firefox from
  the Microsoft Store counts as Firefox.
- A website's Time Limit window covers only the page in every tab layout:
  vertical tabs on the left or right, any width, collapsed or expanded,
  Helium's zen mode, Firefox's and Edge's vertical tabs. Panels that slide
  out on hover still do and show above the window, and the mouse at a
  window's edge still reaches hidden tabs and toolbars.
- Instant: Screen Time is now told by Windows the moment you switch apps or
  browser tabs instead of checking every second. The popup shows about a
  third of a second after a limited app or site comes up, and goes away
  within a few hundredths of a second when you switch to another tab.
- The popup follows its window within a frame (about 17 ms) when you move or
  resize it, and hides the moment the window is minimized.

**1.0.2**
- Popups show much faster: about a second after a limited site or app comes
  up (it was 2-5 s), and go away within half a second on another tab.
- No more jumping: the website popup stays put while the browser loads or
  switches tabs, and the blur keeps its size while you resize the window.
- A new tab (Ctrl+T) counts as leaving the site, for limits and for website time.

**1.0.1**
- Limits work in every window at once: YouTube open in Helium and in Chrome
  each get their own popup. Ignoring a limit in one answers them all; closing
  a window no longer pauses the limit elsewhere.
- Website limits cover only the page: the tabs and address bar stay usable.
  Switch to another tab and the popup goes away; come back and it shows again.
- The popup's blur reaches every edge of a maximized or fullscreen window, with
  square corners where the window has none.
- The "5 minutes left" pill (and the card after "Save my work") is centred on
  the window again, and is a true capsule (round ends, like Fenn's island)
  with a matching round Done button.
- Popups close when Screen Time restarts or Fenn quits, instead of staying
  over the window.

**1.0.0**
- First release: day, week and month graphs by category, app icons, app
  details, daily goal and app limits, CSV export.
- Websites in browsers with site icons, private browsing as its own row.
- Web apps (YouTube, Instagram, ...) as their own apps; website pages with
  limits that close the tab; hide sites from browser lists; a Social category.
- Installed web apps (Store and PWA) are their own apps, not browser time.
- Limits count from when they're set.
- Apps watched or listened to in another visible window, with a switch.
- Hide apps from the lists while still counting them.
- App limits that last until you turn them off, or for today, 7 or 30 days;
  Notify, Ask and Strict modes with the Time Limit window; a 5-minute warning.
- Only windows that would be on the taskbar count: overlays and background
  windows never do.
