"""Bounded native UIA view navigation, not arbitrary input.

UIA pattern contract:
https://learn.microsoft.com/windows/win32/winauto/uiauto-control-pattern-availability-propids
https://learn.microsoft.com/windows/win32/api/uiautomationclient/nn-uiautomationclient-iuiautomationscrollpattern
"""
from hashlib import sha256
import math
import ntpath
import secrets
import threading
import time

from . import desktop_native as native
from . import semantic_window as sem
from .agent_session import AgentControl, Observation, NextAction, MAX_AGE, EXPECTED
from .session import Rejected

_ROLES = {**sem._CONTROL_TYPES, 50008: "list", 50023: "tree",
          50024: "tree-item", 50026: "group", 50033: "pane"}
# Mutation is restricted further than read-only discovery. Names alone are
# not proof: semantic identity verifies the canonical installed executable.
_NAVIGATION_APPS = frozenset({"mspaint.exe", "calc.exe", "notepad.exe", "calculatorapp.exe"})
_CALCULATOR_FAMILY = "Microsoft.WindowsCalculator_8wekyb3d8bbwe"
_CALCULATOR_AUMID = _CALCULATOR_FAMILY + "!App"


def _calculator_package(identity):
    """Exact OS package family, application identity and registered path;
    hosted app containers/cross-process UIA are still rejected elsewhere.

    https://learn.microsoft.com/windows/client-management/mdm/assignedaccess-csp
    https://github.com/microsoft/calculator/blob/main/src/Calculator/Package.appxmanifest
    """
    checks = sem.checks
    handle = checks._OpenProcess(0x1000, False, identity.pid)
    if not handle:
        return False
    try:
        if (native._package_string(native._PackageFamily, handle).casefold() != _CALCULATOR_FAMILY.casefold()
            or native._package_string(native._AppId, handle).casefold() != _CALCULATOR_AUMID.casefold()):
            return False
        package = native._package_string(native._PackageFull, handle)
        root = native._package_string(native._PackagePath, package, 32768)
        return ntpath.isabs(root) and ntpath.normcase(ntpath.normpath(identity.executable)) == ntpath.normcase(
            ntpath.normpath(ntpath.join(root, "CalculatorApp.exe")))
    except Rejected:
        return False
    finally:
        checks._CloseHandle(handle)



def _navigation_app(identity):
    basename = ntpath.basename(identity.executable).casefold()
    if basename not in _NAVIGATION_APPS:
        return False
    system = ntpath.normcase(ntpath.normpath(sem.checks._system_directory()))
    path = ntpath.normcase(ntpath.normpath(identity.executable))
    if basename != "calculatorapp.exe" and path == ntpath.join(system, basename):
        return True
    if basename == "calculatorapp.exe":
        return _calculator_package(identity)
    if basename == "notepad.exe":
        try:
            return bool(native._notepad_package(identity.pid, identity.executable))
        except Rejected:
            return False
    return False


def list_agent_windows():
    """Only existing eligible metadata; no capture, activation, or launch."""
    return sem.list_semantic_windows()


def _pattern(element, module, property_id, pattern_id, interface):
    if not sem._uia_bool(element.GetCurrentPropertyValue(property_id)):
        return None
    return element.GetCurrentPattern(pattern_id).QueryInterface(getattr(module, interface))


def _percent(pattern, axis):
    if not sem._uia_bool(getattr(pattern, f"Current{axis}Scrollable")):
        return None
    value = getattr(pattern, f"Current{axis}ScrollPercent")
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
        raise Rejected("Native scroll readback was ambiguous.")
    return float(value)


def _capabilities(element, module, role, allow):
    if not allow:
        return (), None, None, None, None, {}
    caps, patterns = [], {}
    expanded = selected = vertical = horizontal = None
    if role in {"tree-item", "group"}:
        pattern = _pattern(element, module, 30028, 10005, "IUIAutomationExpandCollapsePattern")
        if pattern is not None:
            state = pattern.CurrentExpandCollapseState
            if type(state) is int and state in (0, 1):
                expanded = bool(state)
                caps.extend(("expand", "collapse"))
                patterns.update(expand=pattern, collapse=pattern)
    if role == "tab-item":
        pattern = _pattern(element, module, 30036, 10010, "IUIAutomationSelectionItemPattern")
        if pattern is not None:
            selected = sem._uia_bool(pattern.CurrentIsSelected)
            caps.append("select")
            patterns["select"] = pattern
    if role in {"document", "list", "tree", "pane"}:
        pattern = _pattern(element, module, 30034, 10004, "IUIAutomationScrollPattern")
        if pattern is not None:
            vertical = _percent(pattern, "Vertical")
            horizontal = _percent(pattern, "Horizontal")
            if vertical is not None or horizontal is not None:
                caps.append("scroll")
                patterns["scroll"] = pattern
    return tuple(caps), expanded, selected, vertical, horizontal, patterns


def _perform(action, control, patterns, guard):
    if (action.kind not in control.capabilities or action.kind not in patterns or
        action.expected != EXPECTED.get(action.kind) or action.text or
        type(action.amount) is not int or action.amount != 1 or
        (action.kind != "scroll" and action.direction)):
        raise Rejected("No verified native navigation pattern for this control.")
    pattern = patterns[action.kind]
    if action.kind in {"expand", "collapse"}:
        desired = action.kind == "expand"
        if control.expanded is None or control.expanded == desired:
            raise Rejected("Requested expansion state is already present or unavailable.")
        state = pattern.CurrentExpandCollapseState
        if state != int(control.expanded):
            raise Rejected("Native expansion state changed.")
        guard()
        (pattern.Expand if desired else pattern.Collapse)()
    elif action.kind == "select":
        if control.selected is not False or sem._uia_bool(pattern.CurrentIsSelected):
            raise Rejected("Native selection changed or already present.")
        guard()
        pattern.Select()
    elif action.kind == "scroll":
        directions = {"up": ("Vertical", 1), "down": ("Vertical", 4),
                      "left": ("Horizontal", 1), "right": ("Horizontal", 4)}
        if action.direction not in directions or type(action.amount) is not int or action.amount != 1:
            raise Rejected("Only one verified scroll increment is supported.")
        axis, amount = directions[action.direction]
        previous = control.scroll_vertical if axis == "Vertical" else control.scroll_horizontal
        if previous is None or _percent(pattern, axis) != previous or (amount == 1 and previous == 0) or (amount == 4 and previous == 100):
            raise Rejected("Native scroll state changed or is at its boundary.")
        guard()
        pattern.Scroll(amount if axis == "Horizontal" else 2,
                       amount if axis == "Vertical" else 2)
    else:
        raise Rejected("Unsupported navigation action.")


class AgentNativeTarget(sem.SemanticWindowTarget):
    """Explicitly selected window. No launch, typing, arbitrary invoke or pointer input."""
    def _agent_observe(self, uia, module, cancelled, execute=None):
        hwnd = self._foreground()
        geometry, base_digest, _ = self._observe(uia, cancelled)
        root = uia.ElementFromHandle(hwnd)
        walker = uia.RawViewWalker
        seen, controls, resolved = set(), [], {}
        allow = _navigation_app(self.identity)

        def guard():
            if cancelled() or self._closed or native._Foreground() != hwnd:
                raise Rejected("Native navigation was stopped or lost foreground.")

        def visit(element, depth, is_root=False):
            guard()
            runtime = native._runtime(element)
            if depth > sem.MAX_DEPTH or len(seen) >= sem.MAX_NODES or runtime in seen:
                raise Rejected("Native navigation tree exceeded its verified bound.")
            seen.add(runtime)
            if element.CurrentProcessId != self.identity.pid or sem._uia_bool(element.CurrentIsPassword):
                raise Rejected("Native navigation crossed identity or sensitive scope.")
            handle = element.CurrentNativeWindowHandle
            if type(handle) is not int or handle < 0 or (handle and (
                not native.native.IsWindow(handle) or sem.checks._owner_pid(handle) != self.identity.pid
                or native._Ancestor(handle, 2) != hwnd)):
                raise Rejected("Native navigation element crossed window scope.")
            kind = element.CurrentControlType
            offscreen = sem._uia_bool(element.CurrentIsOffscreen)
            enabled = sem._uia_bool(element.CurrentIsEnabled)
            if not is_root and not offscreen and enabled and kind in _ROLES:
                if len(controls) >= sem.MAX_CONTROLS:
                    raise Rejected("Native navigation controls exceeded their verified bound.")
                role = _ROLES[kind]
                bounds = native._bounds(element, geometry)
                name = sem._label(element, kind)
                uid = "ui-" + sha256(repr(runtime).encode("ascii")).hexdigest()[:24]
                caps, expanded, selected, vertical, horizontal, patterns = _capabilities(element, module, role, allow)
                control = AgentControl(uid, role, name, bounds, caps, expanded, selected, vertical, horizontal)
                controls.append(control)
                if uid in resolved:
                    raise Rejected("Ambiguous native control identity.")
                resolved[uid] = (control, element, runtime, patterns)
            child = walker.GetFirstChildElement(element)
            while child:
                visit(child, depth + 1)
                guard()
                child = walker.GetNextSiblingElement(child)
        if root.CurrentNativeWindowHandle != hwnd or root.CurrentProcessId != self.identity.pid:
            raise Rejected("Native navigation root identity changed.")
        visit(root, 0, True)
        after_geometry, after_digest, _ = self._observe(uia, cancelled)
        if (geometry, base_digest) != (after_geometry, after_digest):
            raise Rejected("Native navigation tree changed during verification.")
        digest = sha256(repr((base_digest, geometry, controls)).encode("utf-8")).hexdigest()
        if execute is not None:
            action, observed = execute
            if digest != observed.state_digest or tuple(controls) != observed.controls or geometry[2:] != (observed.width, observed.height):
                raise Rejected("Native navigation observation became stale.")
            if action.control_id not in resolved:
                raise Rejected("Native navigation control disappeared.")
            control, element, runtime, patterns = resolved[action.control_id]
            def final_guard():
                guard()
                if self._foreground() != hwnd or native._geometry(hwnd) != geometry:
                    raise Rejected("Native navigation target changed.")
                if (native._runtime(element) != runtime or element.CurrentProcessId != self.identity.pid
                    or sem._uia_bool(element.CurrentIsPassword) or sem._uia_bool(element.CurrentIsOffscreen)
                    or not sem._uia_bool(element.CurrentIsEnabled) or native._bounds(element, geometry) != control.bounds):
                    raise Rejected("Native navigation control changed.")
                if not 0 <= time.monotonic() - observed.captured_at <= MAX_AGE:
                    raise Rejected("Native navigation observation expired before action.")
                guard()
            _perform(action, control, patterns, final_guard)
            guard()
        return geometry, digest, tuple(controls)

    def observe(self):
        self._last = None
        def work(uia, module, cancelled):
            before = self._agent_observe(uia, module, cancelled)
            if cancelled() or self._foreground() != self.identity.hwnd:
                raise Rejected("Native observation stopped.")
            png = native._capture_png(self.identity.hwnd, before[0], ())
            after = self._agent_observe(uia, module, cancelled)
            if before != after or cancelled() or self._closed:
                raise Rejected("Native navigation scene changed during capture.")
            return Observation(self.identity, secrets.token_hex(16), time.monotonic(), after[1],
                               png, after[0][2], after[0][3], after[2])
        result = native._run_uia(work, on_timeout=self.close)
        self._foreground()
        self._last = result
        return result

    def execute(self, action, observed, cancel):
        if (type(action) is not NextAction or type(observed) is not Observation or
                observed is not self._last or observed.identity != self.identity or
                not 0 <= time.monotonic() - observed.captured_at <= MAX_AGE or
                cancel.is_set() or self._closed or not _navigation_app(self.identity)):
            raise Rejected("Native navigation authorization expired or unsupported.")
        self._last = None
        native._run_uia(lambda uia, module, cancelled: self._agent_observe(
            uia, module, cancelled, (action, observed)), external_cancel=cancel, on_timeout=self.close)
        self._foreground()


def list_literal_windows():
    """Candidate fresh-title packaged Notepad metadata only; no blank guarantee
    until explicit selected foreground observation proves it by length.
    """
    return tuple(item for item in native.list_desktop_windows() if item.application == "notepad")


class LiteralEditTarget:
    """Specialized new blank Notepad adapter; generic UIA writing is not provided.

    Reuses the existing native DesktopTarget's independently verified editor,
    exact positive identity, blank/untitled single tab, guarded literal entry,
    and actual readback. Only local user-reviewed literal is passed to it.
    """
    def __init__(self, descriptor):
        if type(descriptor) is not native.DesktopWindow or descriptor not in list_literal_windows():
            raise Rejected("Select a fresh blank verified modern Notepad window.")
        self._target = native.DesktopTarget(descriptor)
        self._descriptor = descriptor
        self.identity = sem.SemanticWindow(descriptor.hwnd, descriptor.pid, descriptor.creation_time,
                                           descriptor.executable, descriptor.window_class)
        self._last = self._frame = None
        self._closed = self._blank_proved = self._written = False
        self._literal = None
        self._cancel = threading.Event()
        self._control_id = None

    def _window(self):
        if self._closed:
            raise Rejected("Selected literal editor is detached.")
        return self._target._window()

    def observe(self):
        self._last = self._frame = None
        if self._closed or self._cancel.is_set():
            raise Rejected("Selected literal editor stopped.")
        if not self._written:
            # This existing native predicate checks title, one exact tab and
            # editor length/endpoints without reading any restored document.
            native._prove_new_notepad_blank(self._descriptor, self._cancel)
            self._blank_proved = True
        frame = self._target.capture()
        text = native._notepad_text(frame.verified_text)
        if (frame.identity != self._target.identity or frame.verified_url or frame.saved_path
            or text != (self._literal if self._written else "")):
            self.close()
            raise Rejected("Selected literal editor changed or readback was not exact.")
        edits = tuple(a for a in frame.affordances if a.id == "notepad_edit")
        if len(edits) != 1 or edits[0].value != text or not self._target._tab_id:
            self.close()
            raise Rejected("Selected literal editor identity was ambiguous.")
        cid = "ui-" + sha256(repr((self._target.identity, self._target._tab_id, "notepad_edit")).encode("utf-8")).hexdigest()[:24]
        if self._control_id is not None and cid != self._control_id:
            self.close()
            raise Rejected("Selected literal editor tab changed.")
        self._control_id = cid
        control = AgentControl(cid, "editor", "", edits[0].bounds, () if self._written else ("edit",),
                               text_length=len(text), text_sha256=sha256(text.encode("utf-8")).hexdigest())
        # Native digest contains trusted identity/geometry/actual state. The
        # wrapper adds the independently derived control evidence; never sends
        # raw text values in semantic metadata.
        digest = sha256(repr((self.identity, frame.state_digest, control)).encode("utf-8")).hexdigest()
        observed = Observation(self.identity, frame.revision, frame.captured_at, digest,
                               frame.png, frame.width, frame.height, (control,))
        if self._closed or self._cancel.is_set():
            raise Rejected("Selected literal editor stopped.")
        self._last, self._frame = observed, frame
        return observed

    def execute(self, action, observed, cancel):
        raise Rejected("General view navigation is not supported in literal-editor scope.")

    def execute_literal(self, action, observed, literal_text, cancel):
        if (type(action) is not NextAction or action.kind != "edit" or action.control_id != self._control_id
            or action.expected != "literal_verified" or action.direction or action.text
            or type(action.amount) is not int or action.amount != 1 or type(observed) is not Observation
            or observed is not self._last or observed.identity != self.identity or self._frame is None
            or self._closed or self._written or not self._blank_proved or cancel.is_set()
            or self._cancel.is_set() or not 0 <= time.monotonic()-observed.captured_at <= MAX_AGE):
            raise Rejected("Literal edit is not bound to a fresh approved blank editor.")
        text = native._notepad_text(literal_text)
        if not text or self._frame.verified_text != "" or observed.controls[0].text_length != 0:
            raise Rejected("Literal edit needs exact nonempty text and an actually blank editor.")
        frame = self._frame
        self._last = self._frame = None
        # Exact locally approved literal; no model text, generic input or save.
        try:
            self._target.execute(native.DesktopAction("replace_text","notepad_edit",text),frame,cancel)
        except Exception:
            self.close()
            raise
        self._literal, self._written = text, True

    def release_inputs(self):
        self._target.release_inputs()

    def close(self):
        self._closed = True
        self._cancel.set()
        self._last = self._frame = self._literal = None
        self._target.close()
