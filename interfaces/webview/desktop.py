"""Business-side end of the private, point-to-point subprocess pipe."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from src.application.api import create_desktop_services, SettingsValidationError, QualityControlApplicationError
from .review import Review, RequestError
from .workspace import Workspace


class Session:
    def __init__(self, results, *, services=None, connected=lambda: True):
        self.results = results
        self.services = services
        self.connected = connected
        self.workspace = None
        self.token = self.initials = ""
        self.review = None

    def request(self, action, token, args, selection=()):
        if not isinstance(args, dict):
            raise RequestError("Anfrage ungültig.")
        if action == "startup":
            return {"automatic": bool(self.services and self.services.settings.automatic_rule().enabled)}
        if action == "login" and not self.token:
            name = args.get("initials")
            if not isinstance(name, str) or not name.strip() or len(name) > 24 or not name.isprintable():
                raise RequestError("Bitte ein gültiges Kürzel eingeben.")
            self.initials = name.strip()
            self.token = uuid.uuid4().hex
            if self.services:
                session_id = self.token
                self.workspace = Workspace(self.services, self.initials,
                    lambda: self.token == session_id and self.connected())
            return {"initials": self.initials, "token": self.token, "workspace": bool(self.workspace)}
        if not self.token or token != self.token:
            raise RequestError("Sitzung nicht mehr gültig. Bitte neu anmelden.")
        if action == "logout":
            self.token = self.initials = ""
            self.review = None
            self.workspace = None
            return {}
        if self.workspace and action.startswith("rule"):
            self.review = None
            return self.workspace.author(action, args, selection)
        if self.workspace and action in Workspace.year_actions:
            return self.workspace.handle(action, args, selection)
        if self.workspace and (action in self.workspace.actions or action in self.workspace.tools):
            if action not in {"watch", "overview"}:
                self.review = None
            if self.review and action == "overview":
                self.review._preview_scope = None
            try:
                result = self.workspace.handle(action, args, selection)
            except Exception:
                if self.review:
                    self.review._preview_scope = None
                raise
            if self.review and action == "watch" and any(item["status"] != "skipped" for item in result):
                self.review._preview_scope = None
            return result
        if self.review is None:
            self.review = Review(self.results, self.initials)
        if action == "queue" and args.get("target") and self.workspace:
            return self.workspace.target_queue(self.review, args["target"])
        return self.review.handle(action, args)

    def reply(self, line):
        response = {}
        try:
            if len(line) > 512000:
                raise RequestError("Anfrage zu groß.")
            message = json.loads(line)
            if type(message.get("id")) is not int:
                raise RequestError("Anfrage ungültig.")
            response["id"] = message["id"]
            response["result"] = self.request(message["action"], message.get("token"), message.get("args", {}),
                                              message.get("selection", ()))
        except RequestError as exc:
            response["error"] = str(exc)
        except (SettingsValidationError, QualityControlApplicationError) as exc:
            response["error"] = str(exc)
        except Exception:
            response["error"] = "Aktion nicht abgeschlossen. Bitte Arbeitsliste aktualisieren und Stand prüfen."
        return json.dumps(response, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def host_command():
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).parent / "_internal" / "AREWebView"
        return [str(folder / "AREWebView.exe")], folder, dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    interpreter = os.environ.get("ARE_WEBVIEW_PYTHON") or sys.executable
    return [interpreter, "-B", "-m", "interfaces.webview.host"], Path(__file__).resolve().parents[2], None


def _check_packaged_client(folder: Path) -> None:
    try:
        manifest = json.loads((folder.parents[1] / "build-info.json").read_text(encoding="utf-8"))["webview"]
        client = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (folder / "client").rglob("*") if p.is_file()}
        expected = {p: digest for p, digest in manifest.items() if p.startswith("client/")}
        if client != expected or "client/index.html" not in client or not any(p.endswith(".js") for p in client):
            raise RuntimeError("WebView-Client unvollständig.")
    except (AttributeError, TypeError, ValueError, KeyError) as exc:
        raise RuntimeError("WebView-Nachweis fehlt.") from exc


def _host_failure(folder: Path) -> str:
    dll = folder / "_internal/pythonnet/runtime/Python.Runtime.dll"
    if not dll.is_file():
        return "Python.Runtime.dll fehlt. Bitte das vollständige Analyzer-Setup ausführen."
    try:
        with Path(str(dll) + ":Zone.Identifier").open("rb") as stream:
            if {b"ZoneId=3", b"ZoneId=4"}.intersection(stream.read(4096).splitlines()):
                return ("Windows hat Python.Runtime.dll als Internetdownload markiert. "
                        "Bitte das Analyzer-Setup statt des ZIPs verwenden und dort den bisherigen Datenordner wählen.")
    except OSError:
        pass
    return "WebView-Start fehlgeschlagen. Bitte die Startprüfung im Analyzer-Setup ausführen."


def run(root: Path):
    command, folder, env = host_command()
    if getattr(sys, "frozen", False):
        _check_packaged_client(folder)
    services = create_desktop_services(root)
    with subprocess.Popen(command, cwd=folder, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8") as child:
        session = Session(services.results, services=services, connected=lambda: child.poll() is None)
        for line in child.stdout:
            try:
                child.stdin.write(session.reply(line) + "\n")
                child.stdin.flush()
            except BrokenPipeError:
                break
        if child.wait():
            if getattr(sys, "frozen", False):
                raise RuntimeError(_host_failure(folder))
            raise RuntimeError("WebView2 konnte nicht ausgeführt werden. Host und Webclient prüfen.")
