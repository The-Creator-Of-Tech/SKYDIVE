"""Explicit selected-window, local read-only UI Automation discovery.

Windows UIA RawViewWalker: https://learn.microsoft.com/windows/win32/winauto/uiauto-treeoverview
Client-only PrintWindow: https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-printwindow

Selection is metadata only. The controller must obtain explicit non-sensitive
app-preview consent before constructing/capturing. This adapter does not
launch, activate, upload, log, persist, execute controls, read document
TextPattern/ValuePattern, or capture the monitor. Unknown installed apps are
not guaranteed non-sensitive; review local preview before any separate share.
"""
from dataclasses import dataclass
from hashlib import sha256
import ntpath
import os
from pathlib import Path
import secrets
import sys
import time

from . import desktop_native as adapter
from . import read_only_window as checks
from .session import Rejected

MAX_WINDOWS = 512
MAX_NODES = 256
MAX_DEPTH = 16
MAX_CONTROLS = 96
MAX_NAME = 128
MAX_VERIFY_AGE = 30.0

# System directory apps are restricted to known ordinary desktop tools.
_SYSTEM_ALLOWED = frozenset({"mspaint.exe", "calc.exe", "notepad.exe"})
_DENIED_EXECUTABLES = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "iexplore.exe", "tor.exe", "waterfox.exe", "arc.exe", "chromium.exe",
    "cmd.exe", "powershell.exe", "pwsh.exe", "wt.exe", "windowsterminal.exe", "conhost.exe",
    "mintty.exe", "putty.exe", "wezterm.exe", "alacritty.exe", "wsl.exe", "bash.exe",
    "taskmgr.exe", "regedit.exe", "mmc.exe", "control.exe", "explorer.exe",
    "systemsettings.exe", "msconfig.exe", "services.exe", "winlogon.exe", "logonui.exe",
    "credentialuibroker.exe", "consent.exe", "applicationframehost.exe", "securityhealthsystray.exe",
    "1password.exe", "keepass.exe", "keepassxc.exe", "bitwarden.exe", "lastpass.exe",
    "dashlane.exe", "outlook.exe", "olk.exe", "thunderbird.exe", "teams.exe", "ms-teams.exe",
    "slack.exe", "discord.exe", "whatsapp.exe", "telegram.exe", "signal.exe", "zoom.exe",
    "devenv.exe", "code.exe", "cursor.exe", "windsurf.exe", "docker desktop.exe",
    "credentialmanager.exe", "mstsc.exe", "msrdc.exe", "teamviewer.exe", "anydesk.exe",
    "aeroworkbench.exe", "aeroworkspace.exe", "skydive.exe", "chatgpt.exe", "codex.exe",
})
_DENIED_NAME_PARTS = (
    "password", "credential", "wallet", "bank", "payment", "terminal", "vpn",
    "remote desktop", "remotecontrol", "securityhealth", "authenticator", "antivirus",
)
_DENIED_CLASSES = frozenset({
    "chrome_widgetwin_1", "chrome_widgetwin_0", "mozillawindowclass", "consolewindowclass",
    "cascadia_hosting_window_class", "applicationframewindow", "credential dialog xaml host",
    "#32770", "taskmanagerwindow", "cabinetwclass",
})
# Only control-label metadata for explicitly bounded visible controls. Never
# read names of Edit, Text, Document, ListItem, TreeItem, TabItem, DataItem, etc.
_CONTROL_TYPES = {
    50000: "button", 50002: "checkbox", 50003: "combobox",
    50004: "editor", 50005: "hyperlink", 50011: "menu-item",
    50013: "radio-button", 50014: "scrollbar", 50015: "slider",
    50016: "spinner", 50019: "tab-item", 50030: "document",
}
# Combo values, tabs/links/documents/editors may directly represent user data.
_LABEL_TYPES = frozenset({50000, 50002, 50011, 50013})
_SENSITIVE_LABEL_PARTS = (
    "sign in", "sign-in", "log in", "login", "password", "passkey", "credential",
    "verification code", "one-time code", "security code", "credit card",
    "bank account", "payment", "checkout", "authenticate", "two-factor",
)


@dataclass(frozen=True)
class SemanticWindow:
    hwnd: int
    pid: int
    creation_time: int
    executable: str
    window_class: str

    @property
    def label(self):
        return f"{ntpath.basename(self.executable)} (PID {self.pid})"


@dataclass(frozen=True)
class SemanticControl:
    id: str
    control_type: str
    name: str
    bounds: tuple[int, int, int, int]


@dataclass(frozen=True)
class SemanticFrame:
    identity: SemanticWindow
    revision: str
    captured_at: float
    state_digest: str
    png: bytes
    width: int
    height: int
    controls: tuple[SemanticControl, ...]


def _allowed_executable(executable, system_directory):
    """Conservative ordinary install roots based on OS system drive.

    Unknown user-writable Downloads/AppData/temp executables, alternate
    drives, network paths, devices, and unsupported system tools are excluded.
    This is an eligibility heuristic, not a guarantee of app sensitivity.
    """
    if not isinstance(executable, str) or not isinstance(system_directory, str):
        return False
    path = ntpath.normcase(ntpath.normpath(executable))
    system = ntpath.normcase(ntpath.normpath(system_directory))
    drive, remainder = ntpath.splitdrive(path)
    system_drive, _ = ntpath.splitdrive(system)
    if (len(drive) != 2 or drive[1] != ":" or drive != system_drive
            or not remainder.startswith("\\") or ":" in remainder
            or path.startswith(("\\\\", "\\??\\"))):
        return False
    filename = ntpath.basename(path)
    if (not filename.endswith(".exe") or not filename.isprintable()
            or len(filename) > 128 or filename in _DENIED_EXECUTABLES
            or any(word in filename for word in _DENIED_NAME_PARTS)):
        return False
    if ntpath.dirname(path) == system:
        return filename in _SYSTEM_ALLOWED
    for name in ("Program Files", "Program Files (x86)"):
        parent = ntpath.normcase(ntpath.join(drive + "\\", name))
        try:
            if ntpath.commonpath((parent, path)) == parent and ntpath.dirname(path) != parent:
                return True
        except ValueError:
            pass
    return False


def _describe(hwnd):
    adapter._window_ordinary(hwnd)
    cls, pid = checks._class(hwnd), checks._owner_pid(hwnd)
    if (not isinstance(cls, str) or not cls or len(cls) > 256
            or cls.casefold() in _DENIED_CLASSES or not pid):
        raise Rejected("Selected app is an unsupported or sensitive window type.")
    executable = adapter._process_path(pid)
    system = checks._system_directory()
    if not _allowed_executable(executable, system):
        raise Rejected("App executable is outside supported ordinary installed scope.")
    try:
        # Do not trust a junction/symlink redirect into another install root.
        actual = str(Path(executable).resolve(strict=True))
        if ntpath.normcase(ntpath.normpath(actual)) != ntpath.normcase(ntpath.normpath(executable)):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise Rejected("App executable path could not be canonically verified.") from None
    creation, verified = checks._process_metadata(pid, executable)
    adapter._window_ordinary(hwnd)
    if checks._owner_pid(hwnd) != pid or checks._class(hwnd) != cls:
        raise Rejected("App identity changed during metadata verification.")
    return SemanticWindow(hwnd, pid, creation, verified, cls)


def list_semantic_windows():
    """Metadata-only list. Never read a window title, content or screenshot."""
    if sys.platform != "win32":
        return ()
    try:
        adapter._default_desktop()
        roots = checks._visible_roots()
        if len(roots) > MAX_WINDOWS:
            raise Rejected("Too many visible windows for bounded selection.")
        choices = []
        for hwnd, _ in roots:
            try:
                choices.append(_describe(hwnd))
            except Rejected:
                continue
        return tuple(choices)
    except Rejected:
        raise
    except Exception:
        raise Rejected("Selected-window metadata could not be established.") from None


def _label(element, kind):
    if kind not in _LABEL_TYPES:
        return ""
    name = element.CurrentName
    if not isinstance(name, str) or len(name) > MAX_NAME or not all(ch.isprintable() for ch in name):
        raise Rejected("A control label could not be safely bounded.")
    folded = " ".join(name.casefold().split())
    if any(word in folded for word in _SENSITIVE_LABEL_PARTS):
        raise Rejected("A potentially sensitive sign-in/payment control is present. No capture delivered.")
    return name


def _uia_bool(value):
    if type(value) is bool:
        return value
    if type(value) is int and value in (-1, 0, 1):
        return bool(value)
    raise Rejected("Selected UI Automation property was unavailable.")


# UIA_NativeWindowHandlePropertyId, documented VT_I4 / zero for a child
# that has no native HWND. The comtypes accessor is a c_void_p return: a
# successful NULL pointer can be represented as Python None. A None result
# on its own is not proof that the property was supported.
_NATIVE_WINDOW_HANDLE_PROPERTY_ID = 30020


def _verified_native_handle(element, *, allow_virtual=False, check_unsupported=None):
    """Normalize only a separately corroborated no-HWND child.

    A root still requires its exact nonzero HWND at the existing root gate.
    Reject unsupported properties, a COM failure, default-only metadata,
    mismatches and all malformed values. Never manufacture an HWND or use
    this as a substitute for process/root/ancestor/foreground checks.
    """
    # Fixed stage identifiers help local QA differentiate failures. No
    # provider exception text, property values, window handles or names
    # reach the diagnostic. Acceptance criteria and read order are unchanged.
    prefix = "Selected UI Automation window metadata was unavailable."
    try:
        value = element.CurrentNativeWindowHandle
    except Exception:
        raise Rejected(f"{prefix} (UIA-HANDLE-READ)") from None
    if type(value) is int and value >= 0:
        return value
    if value is None and allow_virtual is True:
        try:
            # TRUE asks UIA *not* to substitute the default for an
            # unsupported property. A genuine no-window element may return
            # an explicit integer zero. Reserved NotSupported, another
            # value, None, bool or any failure is not valid evidence.
            corroboration = element.GetCurrentPropertyValueEx(_NATIVE_WINDOW_HANDLE_PROPERTY_ID, True)
        except Exception:
            raise Rejected(f"{prefix} (UIA-HANDLE-CORROBORATE)") from None
        try:
            current = element.CurrentNativeWindowHandle
        except Exception:
            raise Rejected(f"{prefix} (UIA-HANDLE-RECHECK)") from None
        if type(corroboration) is not int or corroboration != 0:
            # Microsoft IUIAutomation.CheckNotSupported distinguishes the
            # reserved unsupported token. This is a diagnostic only, not
            # authority to treat a missing native handle as verified zero.
            unsupported = False
            if check_unsupported is not None:
                try:
                    result = check_unsupported(corroboration)
                    unsupported = (result is True or
                                   type(result) is int and result in (1, -1))
                except Exception:
                    pass
            tag = ("UIA-HANDLE-UNVERIFIED; PROPERTY-NOT-SUPPORTED" if unsupported
                   else "UIA-HANDLE-UNVERIFIED")
            raise Rejected(f"{prefix} ({tag})")
        if current is None or type(current) is int and current == 0:
            return 0
        raise Rejected(f"{prefix} (UIA-HANDLE-CHANGED)")
    raise Rejected(f"{prefix} (UIA-HANDLE-INVALID)")


def _walk_semantics(uia, root, identity, geometry, guard):
    """Bounded raw view, including off-screen nodes for password/identity checks.

    A provider failure, cycle, foreign process, over-limit tree or uncertain
    geometry is rejected before pixels. The UIA provider may omit information
    entirely, so successful discovery still is not a sensitive-data guarantee.
    """
    walker = uia.RawViewWalker
    seen, metadata, controls = set(), [], []
    def visit(element, depth, is_root=False):
        guard()
        if depth > MAX_DEPTH or len(seen) >= MAX_NODES:
            raise Rejected("Selected UI Automation tree exceeded a safe bound.")
        runtime = adapter._runtime(element)
        if runtime in seen:
            raise Rejected("Selected UI Automation tree changed or was cyclic.")
        seen.add(runtime)
        if element.CurrentProcessId != identity.pid:
            raise Rejected("Selected UI Automation tree crossed a process boundary.")
        if _uia_bool(element.CurrentIsPassword):
            raise Rejected("A password control is present. No capture delivered.")
        handle = _verified_native_handle(
            element, allow_virtual=not is_root,
            check_unsupported=lambda value: uia.CheckNotSupported(value))
        if handle and (not adapter.native.IsWindow(handle) or checks._owner_pid(handle) != identity.pid
                       or adapter._Ancestor(handle, 2) != identity.hwnd):
            raise Rejected("Selected UI Automation element crossed a native window boundary.")
        kind = element.CurrentControlType
        if type(kind) is not int or kind <= 0:
            raise Rejected("Selected UI Automation control type was unavailable.")
        offscreen = _uia_bool(element.CurrentIsOffscreen)
        enabled = _uia_bool(element.CurrentIsEnabled)
        # Record structural identity only even for offscreen and content nodes.
        # A native-handle change must make reviewed observations stale.
        metadata.append((runtime, depth, kind, offscreen, enabled, handle))
        if not is_root and not offscreen and enabled and kind in _CONTROL_TYPES:
            if len(controls) >= MAX_CONTROLS:
                raise Rejected("Selected app exposes too many visible controls.")
            bounds = adapter._bounds(element, geometry)
            name = _label(element, kind)
            uid = "ui-" + sha256(repr(runtime).encode("ascii")).hexdigest()[:24]
            controls.append(SemanticControl(uid, _CONTROL_TYPES[kind], name, bounds))
        child = walker.GetFirstChildElement(element)
        while child:
            visit(child, depth + 1)
            guard()
            child = walker.GetNextSiblingElement(child)
    visit(root, 0, True)
    if not controls:
        raise Rejected("No bounded visible semantic controls could be verified.")
    # Unique IDs are required even though no actions are offered.
    if len({item.id for item in controls}) != len(controls):
        raise Rejected("Selected control identities are ambiguous.")
    digest = sha256(repr((identity, geometry, metadata, controls)).encode("utf-8")).hexdigest()
    return digest, tuple(controls)


class SemanticWindowTarget:
    """One explicitly selected, non-sensitive foreground application only."""
    def __init__(self, descriptor):
        adapter.native.ensure_windows()
        if type(descriptor) is not SemanticWindow or descriptor not in list_semantic_windows():
            raise Rejected("Choose a current supported ordinary installed app.")
        self.identity = descriptor
        self._closed = False
        self._last = None

    def _window(self):
        """Metadata-only handle verification; never activates a window."""
        if self._closed:
            raise Rejected("Selected read-only app is detached.")
        adapter._default_desktop()
        hwnd = self.identity.hwnd
        if _describe(hwnd) != self.identity:
            raise Rejected("Selected app identity changed.")
        if any(window != hwnd and adapter._Ancestor(window, 3) == hwnd
               for window, _ in checks._visible_roots()):
            raise Rejected("Selected app opened a popup/dialog; no capture delivered.")
        return hwnd

    def _foreground(self):
        hwnd = self.identity.hwnd
        if adapter._Foreground() != hwnd:
            raise Rejected("Selected read-only app lost foreground. Reopen a fresh preview.")
        if self._window() != hwnd or adapter._Foreground() != hwnd:
            raise Rejected("Selected read-only app lost foreground during verification.")
        return hwnd

    def _observe(self, uia, cancelled):
        hwnd = self._foreground()
        geometry = adapter._geometry(hwnd)
        root = uia.ElementFromHandle(hwnd)
        if root.CurrentNativeWindowHandle != hwnd or root.CurrentProcessId != self.identity.pid:
            raise Rejected("UI Automation root does not belong to the selected app.")
        def guard():
            if cancelled() or self._closed or adapter._Foreground() != hwnd:
                raise Rejected("Selected read-only app changed foreground or was stopped.")
        guard()
        digest, controls = _walk_semantics(uia, root, self.identity, geometry, guard)
        if self._foreground() != hwnd or adapter._geometry(hwnd) != geometry:
            raise Rejected("Selected app geometry changed.")
        guard()
        return geometry, digest, controls

    def capture(self):
        self._last = None
        def work(uia, module, cancelled):
            before = self._observe(uia, cancelled)
            # Revalidate identity and foreground immediately before/after the
            # only pixels read. This function never uses desktop BitBlt.
            if cancelled() or self._foreground() != self.identity.hwnd:
                raise Rejected("Selected read-only preview stopped.")
            png = adapter._capture_png(self.identity.hwnd, before[0], ())
            after = self._observe(uia, cancelled)
            if before != after or cancelled() or self._closed:
                raise Rejected("Selected app state changed during capture; no image delivered.")
            return SemanticFrame(self.identity, secrets.token_hex(16), time.monotonic(), after[1],
                                 png, after[0][2], after[0][3], after[2])
        try:
            result = adapter._run_uia(work, on_timeout=self.close)
            self._foreground()
            self._last = result
            return result
        except Rejected:
            raise
        except Exception:
            raise Rejected("Selected-window semantic capture failed safely.") from None

    def verify_frame(self, frame):
        """Fresh metadata-only scope recheck, never pixels, text or values."""
        if (self._closed or type(frame) is not SemanticFrame or frame is not self._last
                or frame.identity != self.identity
                or not 0 <= time.monotonic() - frame.captured_at <= MAX_VERIFY_AGE):
            self._last = None
            raise Rejected("Selected read-only preview is no longer valid.")
        def work(uia, module, cancelled):
            geometry, digest, controls = self._observe(uia, cancelled)
            if (digest != frame.state_digest or controls != frame.controls
                    or geometry[2:] != (frame.width, frame.height)):
                raise Rejected("Selected app controls or geometry changed.")
        try:
            adapter._run_uia(work, on_timeout=self.close)
            self._foreground()
            if (self._last is not frame or self._closed
                    or not 0 <= time.monotonic() - frame.captured_at <= MAX_VERIFY_AGE):
                raise Rejected("Selected read-only preview stopped or expired.")
        except Rejected:
            self._last = None
            raise
        except Exception:
            self._last = None
            raise Rejected("Selected read-only preview could not be revalidated.") from None

    def close(self):
        self._closed = True
        self._last = None
