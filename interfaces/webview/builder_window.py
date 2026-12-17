"""One owned WebView2 popup. The opener owns all editor and application state."""
from __future__ import annotations


class BuilderWindow:
    def __init__(self, owner, entry, configure):
        self.owner = owner
        self.entry = entry
        self.configure = configure
        self.active = None
        self.bounds = None
        self.maximized = False

    def reset(self):
        self.bounds = None
        self.maximized = False

    def requested(self, sender, event):
        if (self.active is not None or not event.IsUserInitiated or
                event.Uri != self.entry or self.owner.IsDisposed):
            event.Handled = True
            return
        from System import Action
        from System.Drawing import Rectangle, Size
        from System.Windows.Forms import (DockStyle, Form, FormStartPosition, FormWindowState,
                                          Screen, Timer)
        from Microsoft.Web.WebView2.WinForms import WebView2

        # Do not run a nested modal message loop inside the WebView2 event.
        deferred = event.GetDeferral()
        finished = False
        dialog = Form()
        self.active = dialog
        child = WebView2()
        timeout = Timer()

        def complete(core=None):
            nonlocal finished
            if finished:
                return
            finished = True
            try:
                if core is None:
                    event.Handled = True
                else:
                    event.NewWindow = core
            except Exception:
                event.Handled = True
                later_close()
            finally:
                deferred.Complete()

        def later_close(*_):
            if not dialog.IsDisposed and dialog.IsHandleCreated:
                dialog.BeginInvoke(Action(dialog.Close))

        def closed(*_):
            timeout.Stop()
            timeout.Dispose()
            complete()
            self.active = None
            if not self.owner.IsDisposed:
                self.owner.Enabled = True
                self.owner.Activate()

        def remember(*_):
            if dialog.WindowState == FormWindowState.Normal and dialog.Visible:
                self.bounds = dialog.Bounds
                self.maximized = False
            elif dialog.WindowState == FormWindowState.Maximized:
                self.maximized = True

        def fit(area):
            scale = dialog.DeviceDpi / 96
            width = min(area.Width, int(800 * scale))
            height = min(area.Height, int(560 * scale))
            dialog.MinimumSize = Size(width, height)
            previous = self.bounds
            w = min(area.Width, max(width, previous.Width if previous else int(1060 * scale)))
            h = min(area.Height, max(height, previous.Height if previous else int(700 * scale)))
            x = previous.X if previous else area.Left + (area.Width - w) // 2
            y = previous.Y if previous else area.Top + (area.Height - h) // 2
            dialog.Bounds = Rectangle(max(area.Left, min(x, area.Right - w)),
                                      max(area.Top, min(y, area.Bottom - h)), w, h)

        def initialized(_, args):
            if finished:
                return
            try:
                if not args.IsSuccess:
                    raise RuntimeError("WebView2")
                core = child.CoreWebView2
                self.configure(core, self.entry)
                core.NewWindowRequested += lambda s, e: setattr(e, "Handled", True)
                core.WindowCloseRequested += later_close
                core.ProcessFailed += later_close
                core.DocumentTitleChanged += lambda s, e: setattr(dialog, "Text", s.DocumentTitle)
                core.NavigationCompleted += navigated
                complete(core)
            except Exception:
                complete()
                later_close()

        def navigated(_, args):
            timeout.Stop()
            if not args.IsSuccess:
                later_close()

        def begin():
            try:
                dialog.FormClosed += closed
                dialog.Text = "Regex-Baukasten"
                dialog.Icon = self.owner.Icon
                dialog.StartPosition = FormStartPosition.Manual
                dialog.MinimizeBox = False
                dialog.ShowInTaskbar = False
                area = (Screen.FromRectangle(self.bounds) if self.bounds is not None
                        else Screen.FromControl(self.owner)).WorkingArea
                fit(area)
                child.Dock = DockStyle.Fill
                dialog.Controls.Add(child)
                child.CoreWebView2InitializationCompleted += initialized
                timeout.Interval = 15000
                timeout.Tick += later_close
                dialog.Show(self.owner)
                self.owner.Enabled = False
                if self.maximized:
                    dialog.WindowState = FormWindowState.Maximized
                dialog.Move += remember
                dialog.ResizeEnd += remember
                dialog.SizeChanged += remember
                timeout.Start()
                child.EnsureCoreWebView2Async(sender.Environment)
            except Exception:
                complete()
                if dialog.Visible:
                    dialog.Close()
                else:
                    closed()
                    dialog.Dispose()

        self.owner.BeginInvoke(Action(begin))
