"""Bounded native UIA view navigation and reviewed control-center motion, not arbitrary input.

UIA pattern contract:
https://learn.microsoft.com/windows/win32/winauto/uiauto-control-pattern-availability-propids
https://learn.microsoft.com/windows/win32/api/uiautomationclient/nn-uiautomationclient-iuiautomationscrollpattern
"""
from dataclasses import replace
from hashlib import sha256
import ctypes as C
from ctypes import wintypes as W
import math
import ntpath
import secrets
import sys
import threading
import time

from . import desktop_native as native
from . import semantic_window as sem
from .agent_session import AgentControl, Observation, NextAction, MAX_AGE, EXPECTED
from .session import Rejected

_ROLES = {**sem._CONTROL_TYPES, 50008: "list", 50023: "tree",
          50024: "tree-item", 50026: "group", 50033: "pane", 50007: "list-item"}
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


def _capabilities(element, module, role, allow, *, structural_only=False):
    if not allow:
        return (), None, None, None, None, None, None, {}
    caps, patterns = [], {}
    expanded = selected = vertical = horizontal = focused = toggled = None
    if role in {"tree-item", "group"}:
        pattern = _pattern(element, module, 30028, 10005, "IUIAutomationExpandCollapsePattern")
        if pattern is not None:
            state = pattern.CurrentExpandCollapseState
            if type(state) is int and state in (0, 1):
                expanded = bool(state)
                caps.extend(("expand", "collapse"))
                patterns.update(expand=pattern, collapse=pattern)
    if role == "tab-item" or (not structural_only and role in {"list-item", "radio-button"}):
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
    # These are documented UIA patterns/properties, not generic
    # clicks. The exact native app identity and control scope must still pass.
    focus_roles = {"tab-item","tree-item","group","pane","document"}
    if not structural_only:
        focus_roles |= {"checkbox","radio-button","list-item"}
    if role in focus_roles:
        if sem._uia_bool(element.CurrentIsKeyboardFocusable):
            focused = sem._uia_bool(element.CurrentHasKeyboardFocus)
            caps.append("focus")
            patterns["focus"] = element
    if role == "checkbox" and not structural_only:
        pattern = _pattern(element, module, 30041, 10015, "IUIAutomationTogglePattern")
        if pattern is not None:
            state = pattern.CurrentToggleState
            if type(state) is int and state in (0, 1):
                toggled = bool(state)
                caps.append("toggle")
                patterns["toggle"] = pattern
    return tuple(caps), expanded, selected, vertical, horizontal, focused, toggled, patterns


def _control_center(bounds, geometry):
    l, t, r, b = bounds
    x, y, w, h = geometry
    if not (0 <= l < r <= w and 0 <= t < b <= h):
        raise Rejected("Native pointer control has invalid client bounds.")
    return x+(l+r-1)//2, y+(t+b-1)//2


def _cursor_position():
    with native._native_stage("DESKTOP-POINTER-CURSOR", "Native cursor readback failed."):
        point = W.POINT()
        if not native._GetCursorPos(C.byref(point)):
            raise Rejected("Native cursor position could not be verified.")
        return point.x, point.y


def _control_hit(uia, module, element, hwnd, pid, xy):
    """Require visible native root AND exact UIA control or proven child."""
    with native._native_stage("DESKTOP-POINTER-WINDOW-HIT", "Native point window hit test failed."):
        if native._Foreground() != hwnd:
            raise Rejected("Native pointer target lost foreground.")
        x, y = xy
        window = native._WindowFromPoint(W.POINT(x, y))
        if not window or native._Ancestor(window, 2) != hwnd:
            raise Rejected("Native pointer target is covered or outside the approved window.")
    hit = native._uia_element_from_point(uia,module,x,y)
    with native._native_stage("DESKTOP-POINTER-UIA-HIT", "Native control hit identity could not be verified."):
        expected = native._runtime(element)
        seen = set()
        for _ in range(12):
            if not hit or hit.CurrentProcessId != pid or sem._uia_bool(hit.CurrentIsPassword):
                raise Rejected("Native pointer hit crossed the approved non-password application.")
            runtime = native._runtime(hit)
            if runtime == expected:
                return
            if runtime in seen:
                break
            seen.add(runtime)
            hit = uia.RawViewWalker.GetParentElement(hit)
        raise Rejected("Native pointer position does not hit the exact observed control.")


def _virtual_desktop():
    with native._native_stage("DESKTOP-POINTER-METRICS", "Virtual desktop metrics could not be read."):
        return tuple(native._SystemMetrics(metric) for metric in (76,77,78,79))


def _insert_move(dx, dy):
    # One absolute virtual-desktop MOVE only: never a button/key event.
    with native._native_stage("DESKTOP-POINTER-MOVE", "Windows pointer insertion failed."):
        event = native._mouse(0x0001 | 0x4000 | 0x8000, dx, dy)
        array = (native._Input * 1)(event)
        if native._SendInput(1, array, C.sizeof(native._Input)) != 1:
            raise Rejected("Windows refused the scoped pointer movement.")


def _move_control(uia, module, element, control, hwnd, pid, geometry, guard):
    xy = _control_center(control.bounds, geometry)
    desktop = _virtual_desktop()
    dx, dy = native._absolute_point(*xy, desktop)
    guard()
    if _cursor_position() == xy or _virtual_desktop() != desktop:
        raise Rejected("Native cursor or virtual desktop changed before movement.")
    native._modifiers_released()
    _control_hit(uia, module, element, hwnd, pid, xy)
    guard()
    if _virtual_desktop() != desktop:
        raise Rejected("Native virtual desktop changed before movement.")
    native._modifiers_released()
    _control_hit(uia,module,element,hwnd,pid,xy)
    guard()
    _insert_move(dx,dy)
    # A successful SendInput merely queues movement. The independent
    # next native observation must verify position and exact control hit.
    guard()


def _click_state(control, pattern):
    if control.role == "checkbox" and type(control.toggled) is bool:
        actual=pattern.CurrentToggleState
        if type(actual) is int and actual in (0,1) and bool(actual) is control.toggled:
            return
    elif control.role in {"list-item","radio-button"} and control.selected is False:
        if not sem._uia_bool(pattern.CurrentIsSelected):
            return
    raise Rejected("Native click target state changed or has no independently verifiable effect.")


def _insert_left_click():
    """One paired LEFTDOWN/LEFTUP input sequence; never retries a click."""
    events = (native._Input*2)(native._mouse(0x0002),native._mouse(0x0004))
    inserted = native._SendInput(2, events, C.sizeof(native._Input))
    if inserted == 1:
        # Only our inserted down is released, even if cancellation or
        # foreground changed. The OS may refuse a release: stop and report.
        release = (native._Input*1)(native._mouse(0x0004))
        if native._SendInput(1,release,C.sizeof(native._Input)) != 1:
            raise Rejected("Windows inserted part of a click and refused release. Release the mouse and inspect the app.")
        raise Rejected("Windows inserted only part of the scoped click; input released, inspect the app. No retry.")
    if inserted != 2:
        raise Rejected("Windows refused the scoped left click.")


def _click_control(uia,module,element,control,state_pattern,hwnd,pid,geometry,guard):
    """Reviewed click on exact checkbox/list/radio pre-state. No arbitrary button.

    Native SendInput is not atomically HWND-targeted. Recheck identity,
    foreground, geometry, cursor and exact UIA state immediately before
    one paired input. Cancellation once input is dispatched cannot undo it.
    """
    xy=_control_center(control.bounds,geometry)
    guard()
    _click_state(control,state_pattern)
    _control_hit(uia,module,element,hwnd,pid,xy)
    if _cursor_position()!=xy:
        _move_control(uia,module,element,control,hwnd,pid,geometry,guard)
        deadline=time.monotonic()+.25
        while _cursor_position()!=xy:
            guard()
            if time.monotonic()>=deadline:
                raise Rejected("Native pointer did not reach the approved control; no click sent.")
            time.sleep(.01)
    # Hover may have changed this control, opened other UI or selected
    # another state. Do not click unless exact observed state still holds.
    guard()
    _click_state(control,state_pattern)
    _control_hit(uia,module,element,hwnd,pid,xy)
    native._modifiers_released()
    guard()
    if _cursor_position()!=xy:
        raise Rejected("Native cursor moved away from the approved control; no click sent.")
    _click_state(control,state_pattern)
    native._modifiers_released()
    _control_hit(uia,module,element,hwnd,pid,xy)
    if _cursor_position()!=xy:
        raise Rejected("Native cursor moved away from the approved control; no click sent.")
    guard()
    _insert_left_click()
    guard()
    # Independently observed native control transition is required by
    # the broker after dispatch; input insertion alone is not success.


def _pointer_here(uia, module, element, hwnd, pid, bounds, geometry, cursor):
    center = _control_center(bounds, geometry)
    try:
        _control_hit(uia, module, element, hwnd, pid, center)
    except Rejected:
        # Unknown/covered is not an actionable capability. This is a
        # fresh observation even when the cursor is not at the center.
        return None
    return cursor == center


# Physical Tab is exposed only for a verified native dialog adjacency,
# not as a general keyboard shortcut or arbitrary UIA focus fallback.
_TAB_ROLES = frozenset({"checkbox","radio-button","list-item","tab-item"})

if sys.platform == "win32":
    class _GuiThreadInfo(C.Structure):
        _fields_ = [("size", W.DWORD), ("flags", W.DWORD),
                    ("active", W.HWND), ("focus", W.HWND), ("capture", W.HWND),
                    ("menu", W.HWND), ("move", W.HWND), ("caret", W.HWND),
                    ("rect", W.RECT)]
    _GetGuiThreadInfo = native.native.bind(native.native.u,"GetGUIThreadInfo",
        W.BOOL,W.DWORD,C.POINTER(_GuiThreadInfo))
    _GetNextDlgTabItem = native.native.bind(native.native.u,"GetNextDlgTabItem",
        W.HWND,W.HWND,W.HWND,W.BOOL)
    _WindowEnabled = native.native.bind(native.native.u,"IsWindowEnabled",W.BOOL,W.HWND)


def _tab_gui_focus(hwnd,pid):
    with native._native_stage("DESKTOP-TAB-GUI","Native dialog keyboard focus could not be read."):
        actual_pid=W.DWORD()
        tid=native.native.GetPid(hwnd,C.byref(actual_pid))
        info=_GuiThreadInfo()
        info.size=C.sizeof(info)
        if (not tid or actual_pid.value!=pid or native._Foreground()!=hwnd
                or not _GetGuiThreadInfo(tid,C.byref(info)) or info.active!=hwnd
                or not info.focus or info.flags & 0x1E
                or info.capture or info.menu or info.move):
            raise Rejected("Native dialog is not in an ordinary foreground keyboard state.")
        return tid,info.focus


def _tab_item(uia,module,record,hwnd,pid,geometry,tid):
    """Read an exact real Win32 child, never a virtual or shared HWND."""
    control,element,runtime,handle=record
    with native._native_stage("DESKTOP-TAB-ITEM","Native dialog control identity could not be read."):
        owner=W.DWORD()
        if (control.role not in _TAB_ROLES or type(handle) is not int or not handle or handle==hwnd
                or element.CurrentNativeWindowHandle!=handle or native._runtime(element)!=runtime
                or element.CurrentProcessId!=pid or _ROLES.get(element.CurrentControlType)!=control.role
                or sem._label(element,element.CurrentControlType)!=control.name
                or sem._uia_bool(element.CurrentIsPassword) or sem._uia_bool(element.CurrentIsOffscreen)
                or not sem._uia_bool(element.CurrentIsEnabled)
                or not sem._uia_bool(element.CurrentIsKeyboardFocusable)
                or native._bounds(element,geometry)!=control.bounds
                or not native.native.IsWindow(handle) or not native.native.IsWindowVisible(handle)
                or not _WindowEnabled(handle) or native._Ancestor(handle,2)!=hwnd
                or native.native.GetPid(handle,C.byref(owner))!=tid or owner.value!=pid):
            raise Rejected("Native tab control identity, role or visibility changed.")
        exact=uia.ElementFromHandle(handle)
        if (not exact or native._runtime(exact)!=runtime
                or exact.CurrentNativeWindowHandle!=handle or exact.CurrentProcessId!=pid
                or sem._uia_bool(exact.CurrentIsPassword)):
            raise Rejected("Native tab control does not have its own exact HWND.")
        _control_hit(uia,module,element,hwnd,pid,_control_center(control.bounds,geometry))
        return sem._uia_bool(element.CurrentHasKeyboardFocus)


def _tab_focused_uia(uia,record,pid):
    _,_,runtime,handle=record
    with native._native_stage("DESKTOP-TAB-FOCUS","UI Automation focused element could not be read."):
        focused=uia.GetFocusedElement()
        return bool(focused and native._runtime(focused)==runtime
                    and focused.CurrentNativeWindowHandle==handle and focused.CurrentProcessId==pid
                    and not sem._uia_bool(focused.CurrentIsPassword)
                    and sem._uia_bool(focused.CurrentHasKeyboardFocus))


def _tab_adjacent(hwnd,source,direction):
    with native._native_stage("DESKTOP-TAB-ORDER","Native dialog tab order could not be read."):
        if direction not in {"forward","backward"}:
            raise Rejected("Native tab direction is not supported.")
        return _GetNextDlgTabItem(hwnd,source,direction=="backward")


def _tab_relation(uia,module,source,destination,hwnd,pid,geometry,direction):
    if source[0].id==destination[0].id or source[3]==destination[3]:
        raise Rejected("Native tab relation must have two different exact controls.")
    tid,focused=_tab_gui_focus(hwnd,pid)
    if (source[0].focused is not True or destination[0].focused is not False
            or focused!=source[3] or not _tab_focused_uia(uia,source,pid)
            or not _tab_item(uia,module,source,hwnd,pid,geometry,tid)
            or _tab_item(uia,module,destination,hwnd,pid,geometry,tid)
            or _tab_adjacent(hwnd,source[3],direction)!=destination[3]):
        raise Rejected("Native tab destination is not the exact current adjacent control.")
    return tid


def _tab_keys_released():
    native._modifiers_released()
    with native._native_stage("DESKTOP-TAB-KEYSTATE","Native tab key state could not be read."):
        if native._KeyState(0x09)&0x8000:
            raise Rejected("Release the Tab key before the scoped action.")


def _tab_key_sequence(direction):
    if direction=="forward":
        return ((0x09,0),(0x09,2))
    if direction=="backward":
        return ((0x10,0),(0x09,0),(0x09,2),(0x10,2))
    raise Rejected("Native tab direction is not supported.")


def _insert_tab(direction):
    """One paired Tab or Shift+Tab sequence; release only our partial keys."""
    with native._native_stage("DESKTOP-TAB-INSERT","Windows tab input insertion failed."):
        sequence=_tab_key_sequence(direction)
        events=(native._Input*len(sequence))(*(native._keyboard(vk,flags=flags) for vk,flags in sequence))
        inserted=native._SendInput(len(events),events,C.sizeof(native._Input))
        if inserted==len(events):
            return
        if type(inserted) is int and 0<inserted<len(events):
            held=[]
            for vk,flags in sequence[:inserted]:
                if flags==2:
                    held.remove(vk)
                else:
                    held.append(vk)
            if held:
                release=(native._Input*len(held))(*(native._keyboard(vk,flags=2) for vk in reversed(held)))
                if native._SendInput(len(release),release,C.sizeof(native._Input))!=len(release):
                    raise Rejected("Windows inserted partial tab input and refused key release. Release the keys manually. No retry.")
            raise Rejected("Windows inserted partial tab input; held keys released. Inspect the selected app. No retry.")
        raise Rejected("Windows refused the full scoped tab input. No retry.")


def _tab_control(uia,module,source,destination,hwnd,pid,geometry,direction,guard):
    """One real keyboard step after fresh native order and focus proofs."""
    guard()
    _tab_relation(uia,module,source,destination,hwnd,pid,geometry,direction)
    _tab_keys_released()
    guard()
    tid=_tab_relation(uia,module,source,destination,hwnd,pid,geometry,direction)
    _tab_keys_released()
    guard()
    _insert_tab(direction)
    # SendInput is global and cannot be undone; no retry. Only readbacks
    # are polled. Abort if native focus reaches an unexpected third control.
    deadline=time.monotonic()+.6
    while True:
        guard()
        thread,focused=_tab_gui_focus(hwnd,pid)
        if thread!=tid or focused not in {source[3],destination[3]}:
            raise Rejected("Native Tab moved focus outside the exact expected controls. No retry.")
        old_state=_tab_item(uia,module,source,hwnd,pid,geometry,tid)
        new_state=_tab_item(uia,module,destination,hwnd,pid,geometry,tid)
        if (focused==destination[3] and old_state is False and new_state is True
                and _tab_focused_uia(uia,destination,pid)):
            guard()
            return
        if time.monotonic()>=deadline:
            raise Rejected("Native Tab did not show the exact independently verified focus transition. No retry.")
        time.sleep(.015)


def _tab_links(uia,module,controls,resolved,handles,hwnd,pid,geometry,guard):
    """Map only exact real native adjacency; absent/ambiguous means no action."""
    focused=[c for c in controls if c.focused is True]
    if len(focused)!=1 or focused[0].role not in _TAB_ROLES:
        return {}
    source=resolved[focused[0].id][:3]+(handles[focused[0].id],)
    links={}
    for direction in ("forward","backward"):
        guard()
        try:
            tid,current=_tab_gui_focus(hwnd,pid)
            if (current!=source[3] or not _tab_item(uia,module,source,hwnd,pid,geometry,tid)
                    or not _tab_focused_uia(uia,source,pid)):
                return {}
            next_handle=_tab_adjacent(hwnd,source[3],direction)
            matching=[c for c in controls if c.id!=source[0].id and c.role in _TAB_ROLES
                      and c.focused is False and next_handle and handles[c.id]==next_handle]
            if len(matching)!=1:
                continue
            destination=resolved[matching[0].id][:3]+(next_handle,)
            _tab_relation(uia,module,source,destination,hwnd,pid,geometry,direction)
        except Rejected:
            continue
        links.setdefault(destination[0].id,{})[direction]=(source,destination)
    guard()
    return links


def _perform(action, control, patterns, guard):
    if (action.kind not in control.capabilities or action.kind not in patterns or
        action.expected != EXPECTED.get(action.kind) or action.text or
        type(action.amount) is not int or action.amount != 1 or
        (action.kind not in {"scroll","tab_focus"} and action.direction)):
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
        if control.role not in {"tab-item", "list-item", "radio-button"} or control.selected is not False or sem._uia_bool(pattern.CurrentIsSelected):
            raise Rejected("Native selection changed or already present.")
        guard()
        pattern.Select()
    elif action.kind == "focus":
        if (control.focused is not False or not sem._uia_bool(pattern.CurrentIsKeyboardFocusable)
                or sem._uia_bool(pattern.CurrentHasKeyboardFocus)):
            raise Rejected("Native keyboard focus changed or is already present.")
        guard()
        pattern.SetFocus()
    elif action.kind == "toggle":
        state = pattern.CurrentToggleState
        if control.role != "checkbox" or control.toggled is None or type(state) is not int or state not in (0, 1) or bool(state) != control.toggled:
            raise Rejected("Native checkbox toggle state changed or is ambiguous.")
        guard()
        pattern.Toggle()
    elif action.kind == "click":
        if (type(control.pointer_here) is not bool
                or not ((control.role == "checkbox" and type(control.toggled) is bool)
                        or (control.role in {"list-item","radio-button"} and control.selected is False))):
            raise Rejected("Physical click requires a verified stateful control.")
        guard()
        pattern(guard)
    elif action.kind == "tab_focus":
        source_id = (control.tab_forward_from if action.direction=="forward" else
                     control.tab_backward_from if action.direction=="backward" else None)
        if (control.role not in _TAB_ROLES or control.focused is not False
                or not source_id or source_id==control.id):
            raise Rejected("Native Tab requires exact observed adjacent structural controls.")
        guard()
        pattern(action.direction,guard)
    elif action.kind == "move":
        if control.pointer_here is not False:
            raise Rejected("Native cursor is already on the target or unknown.")
        guard()
        pattern(guard)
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
    """Exact ordinary selected app; no arbitrary typing/click or launch.

    Known ordinary apps use bounded structural patterns, plus separately
    reviewed stateful/center-only pointer operations. Unknown compatible
    canonical ordinary apps are read-only by default. Explicit local
    reviewed_navigation opt-in exposes only structural operations with
    mandatory individual broker action review; never generic pointer or
    mutating checkbox/list/radio authority.
    """
    def __init__(self, descriptor, *, reviewed_navigation=False):
        if type(reviewed_navigation) is not bool:
            raise Rejected("Unknown app navigation opt-in must be an explicit local choice.")
        super().__init__(descriptor)
        # Pin the authority class. A transient package metadata change
        # can revoke known capabilities, never expand an unknown grant.
        self._known_navigation = _navigation_app(self.identity)
        self._requires_action_review = reviewed_navigation and not self._known_navigation

    @property
    def requires_action_review(self):
        # Controller/broker pin this read-only capability at session start.
        # No model-selected app can change it.
        return self._requires_action_review

    def _agent_observe(self, uia, module, cancelled, execute=None):
        hwnd = self._foreground()
        geometry, base_digest, _ = self._observe(uia, cancelled)
        root = uia.ElementFromHandle(hwnd)
        walker = uia.RawViewWalker
        seen, controls, resolved, handles = set(), [], {}, {}
        known = self._known_navigation and _navigation_app(self.identity)
        structural_only = not known and self.requires_action_review
        allow = known or structural_only
        cursor = _cursor_position() if known else None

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
                caps, expanded, selected, vertical, horizontal, focused, toggled, patterns = _capabilities(element, module, role, allow, structural_only=structural_only)
                pointer = None
                # Expose a center-only move for observed ordinary controls.
                # Actual occlusion/exact UIA hit is rechecked immediately
                # before the one input; no model-supplied coordinates.
                if known and role in {"button","checkbox","radio-button","tab-item","list-item","tree-item",
                                       "group","pane","editor","combobox","scrollbar","slider","spinner","document"}:
                    pointer = _pointer_here(uia,module,element,hwnd,self.identity.pid,bounds,geometry,cursor)
                    if pointer is not None:
                        caps += ("move",)
                state_pattern = None
                if pointer is not None:
                    if role == "checkbox" and type(toggled) is bool:
                        state_pattern=patterns.get("toggle")
                    elif role in {"list-item","radio-button"} and selected is False:
                        state_pattern=patterns.get("select")
                    if state_pattern is not None:
                        caps += ("click",)
                control = AgentControl(uid, role, name, bounds, caps, expanded, selected, vertical, horizontal,
                                       focused=focused, toggled=toggled, pointer_here=pointer)
                if pointer is not None:
                    patterns["move"] = (lambda final_guard, e=element, c=control:
                                        _move_control(uia,module,e,c,hwnd,self.identity.pid,geometry,final_guard))
                if state_pattern is not None:
                    patterns["click"] = (lambda final_guard,e=element,c=control,p=state_pattern:
                                         _click_control(uia,module,e,c,p,hwnd,self.identity.pid,geometry,final_guard))
                controls.append(control)
                if uid in resolved:
                    raise Rejected("Ambiguous native control identity.")
                resolved[uid] = (control, element, runtime, patterns)
                handles[uid] = handle
            child = walker.GetFirstChildElement(element)
            while child:
                visit(child, depth + 1)
                guard()
                child = walker.GetNextSiblingElement(child)
        if root.CurrentNativeWindowHandle != hwnd or root.CurrentProcessId != self.identity.pid:
            raise Rejected("Native navigation root identity changed.")
        visit(root, 0, True)
        if known:
            links=_tab_links(uia,module,controls,resolved,handles,hwnd,self.identity.pid,geometry,guard)
            for index,control in enumerate(controls):
                directions=links.get(control.id)
                if not directions:
                    continue
                updated=replace(control,capabilities=control.capabilities+("tab_focus",),
                    tab_forward_from=directions["forward"][0][0].id if "forward" in directions else None,
                    tab_backward_from=directions["backward"][0][0].id if "backward" in directions else None)
                _,element,runtime,patterns=resolved[control.id]
                def step(direction,final_guard,options=directions):
                    if direction not in options:
                        raise Rejected("Native tab direction was not observed.")
                    source,destination=options[direction]
                    _tab_control(uia,module,source,destination,hwnd,self.identity.pid,geometry,direction,final_guard)
                patterns["tab_focus"]=step
                resolved[control.id]=(updated,element,runtime,patterns)
                controls[index]=updated
        after_geometry, after_digest, _ = self._observe(uia, cancelled)
        if (geometry, base_digest) != (after_geometry, after_digest):
            raise Rejected("Native navigation tree changed during verification.")
        digest = sha256(repr((base_digest, geometry, controls, tuple(sorted(handles.items())))).encode("utf-8")).hexdigest()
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
                    or not sem._uia_bool(element.CurrentIsEnabled) or native._bounds(element, geometry) != control.bounds
                    or _ROLES.get(element.CurrentControlType) != control.role
                    or sem._label(element, element.CurrentControlType) != control.name):
                    raise Rejected("Native navigation control changed.")
                native_handle = element.CurrentNativeWindowHandle
                if native_handle != handles[control.id] or type(native_handle) is not int or native_handle < 0 or (native_handle and (
                    not native.native.IsWindow(native_handle) or sem.checks._owner_pid(native_handle) != self.identity.pid
                    or native._Ancestor(native_handle,2) != hwnd)):
                    raise Rejected("Native navigation control window changed.")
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
                cancel.is_set() or self._closed or
                (not (self._known_navigation and _navigation_app(self.identity)) and not (
                    self.requires_action_review and action.kind in {"scroll","expand","collapse","focus","select"}))):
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
