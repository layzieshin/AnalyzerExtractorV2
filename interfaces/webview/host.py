"""STA-only Edge process. No HTTP listener, application imports or filesystem bridge."""
import ctypes
import importlib.util
import json
from pathlib import Path
import queue
import sys
import tempfile
import threading

ORIGIN = "https://are.local/"
ENTRY = ORIGIN + "index.html"


def main(on_loaded=None, *, probe=False):
    # Rendering and input coordinates must share the monitor's actual DPI.
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    if getattr(sys, "frozen", False):
        assets = Path(sys.executable).parent / "client"
        lib = Path(sys.executable).parent / "lib"
    else:
        assets = Path(__file__).resolve().parents[2] / "webclient" / "dist"
        lib = Path(importlib.util.find_spec("webview").origin).parent / "lib"
    if not (assets / "index.html").is_file():
        raise FileNotFoundError("Webclient fehlt. Bitte zuerst webclient bauen.")
    loader = ctypes.WinDLL(str(lib / "runtimes" / "win-x64" / "native" / "WebView2Loader.dll"))
    import clr
    for name in ("System.Windows.Forms", "System.Drawing"):
        clr.AddReference(name)
    for name in ("Core", "WinForms"):
        clr.AddReference(str(lib / f"Microsoft.Web.WebView2.{name}.dll"))
    from Microsoft.Web.WebView2.Core import (CoreWebView2HostResourceAccessKind,
                                             CoreWebView2PermissionState)
    from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
    from System.Threading import Thread, ThreadStart, ApartmentState
    from System.Windows.Forms import (Application, Form, DockStyle, FormWindowState, Timer,
                                      DialogResult, OpenFileDialog, FolderBrowserDialog, SaveFileDialog)
    from System.Drawing import Size

    errors = []
    replies = queue.Queue()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")

    def read():
        for line in sys.stdin:
            replies.put(line)
        replies.put(None)

    def start():
        Application.EnableVisualStyles()
        form = Form()
        if getattr(sys, "frozen", False):
            from System.Drawing import Icon
            form.Icon = Icon.ExtractAssociatedIcon(sys.executable)
        form.Text = "Analyzer  ·  Arbeitsbereich"
        form.MinimumSize = Size(760, 500)
        form.WindowState = FormWindowState.Maximized
        if probe:
            form.ShowInTaskbar = False
            form.Opacity = 0.0
        web = WebView2()
        web.Dock = DockStyle.Fill
        props = CoreWebView2CreationProperties()
        props.UserDataFolder = profile
        web.CreationProperties = props
        form.Controls.Add(web)
        timer = Timer()
        timer.Interval = 25
        deadline = Timer()
        deadline.Interval = 45000

        def timed_out(*_):
            deadline.Stop()
            errors.append(RuntimeError("WebView2: Startanfrage ausgeblieben."))
            form.Close()

        def configure(core, permitted):
            core.SetVirtualHostNameToFolderMapping("are.local", str(assets), CoreWebView2HostResourceAccessKind.Deny)
            settings = core.Settings
            settings.AreDevToolsEnabled = settings.AreDefaultContextMenusEnabled = False
            settings.AreHostObjectsAllowed = settings.IsStatusBarEnabled = False
            settings.AreBrowserAcceleratorKeysEnabled = False
            core.NavigationStarting += lambda s, e: setattr(e, "Cancel", e.Uri != permitted or s.Source == permitted)
            core.PermissionRequested += lambda s, e: setattr(e, "State", CoreWebView2PermissionState.Deny)
            core.DownloadStarting += lambda s, e: setattr(e, "Cancel", True)

        if __package__:
            from .builder_window import BuilderWindow
        else:
            from builder_window import BuilderWindow
        popup = BuilderWindow(form, ENTRY + "?builder", configure)

        def receive(sender, event):
            if event.Source == ENTRY:
                message = event.WebMessageAsJson
                data = json.loads(message)
                if not isinstance(data, dict):
                    return
                if len(message) > 65536:
                    core = web.CoreWebView2
                    core.PostWebMessageAsJson(json.dumps({"id":data.get("id"), "error":"Anfrage zu groß."}))
                    return
                # Only a native choice may introduce new paths into this channel.
                data.pop("selection", None)
                action = data.get("action")
                if action == "builderWindowReset":
                    popup.reset()
                    return
                if action == "startup":
                    deadline.Stop()
                if probe:
                    if action == "startup":
                        print("ARE_WEBVIEW_READY", flush=True)
                    form.Close()
                    return
                if action in {"import", "findReport", "findSource", "choosePath", "rulePdf", "ruleDiscover",
                              "ruleSecondaryPdf", "archiveAssign", "qcExport"}:
                    kind = data.get("args", {}).get("key") if action == "choosePath" else "pdf"
                    folder = kind in {"watch_input_path", "watch_backup_path", "year_path"}
                    picker = FolderBrowserDialog() if folder else (SaveFileDialog() if action == "qcExport" else OpenFileDialog())
                    try:
                        if action == "qcExport":
                            picker.DefaultExt = "pdf"
                            picker.Filter = "PDF|*.pdf"
                            picker.FileName = "QMMA.pdf"
                        elif action == "archiveAssign":
                            picker.Filter = "Analyzer RES|*.res"
                        elif not folder:
                            picker.Multiselect = action == "import"
                            picker.Filter = ("SQLite|*.sqlite;*.sqlite3;*.db" if kind == "sqlite_path" else "PDF|*.pdf")
                        if picker.ShowDialog(form) == DialogResult.OK:
                            data["selection"] = [picker.SelectedPath] if folder else list(picker.FileNames)
                    finally:
                        picker.Dispose()
                print(json.dumps(data, ensure_ascii=True), flush=True)

        def tick(*_):
            try:
                reply = replies.get_nowait()
            except queue.Empty:
                return
            if reply is None:
                form.Close()
            elif web.CoreWebView2.Source == ENTRY:
                web.CoreWebView2.PostWebMessageAsJson(reply)

        def initialized(sender, args):
            try:
                if not args.IsSuccess:
                    raise RuntimeError(str(args.InitializationException))
                core = web.CoreWebView2
                configure(core, ENTRY)
                core.NewWindowRequested += popup.requested
                core.WebMessageReceived += receive
                if on_loaded:
                    core.NavigationCompleted += lambda s, e: on_loaded(form, web, e)
                if not probe:
                    threading.Thread(target=read, daemon=True).start()
                timer.Tick += tick
                timer.Start()
                core.Navigate(ENTRY)
            except Exception as exc:
                errors.append(exc)
                form.Close()

        web.CoreWebView2InitializationCompleted += initialized
        deadline.Tick += timed_out
        deadline.Start()
        form.Shown += lambda *_: web.EnsureCoreWebView2Async(None)
        Application.Run(form)
        deadline.Dispose()
        timer.Dispose()
        web.Dispose()

    with tempfile.TemporaryDirectory(prefix="are-edge-", ignore_cleanup_errors=True) as profile:
        thread = Thread(ThreadStart(start))
        thread.SetApartmentState(ApartmentState.STA)
        thread.Start()
        thread.Join()
        if errors:
            raise errors[0]


if __name__ == "__main__":
    main(probe=sys.argv[1:] == ["--probe"])
