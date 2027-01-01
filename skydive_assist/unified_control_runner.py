"""One native worker for two separately reviewed lanes; no model lane authority."""
import threading
import time
from dataclasses import replace

from .agent_session import same_observation, validate_observation
from .control_runner import ControlRunner, ControlResult, _observation_same
from .control_session import UnifiedSessionAuthority, UnifiedSwitchPermit, ControlCommand, ReviewedSequencePermit
from .control_structural import StructuralControlRunner
from .control_structural_pair import StructuralControlPairRunner
from .desktop_broker import _same_state, _validate_frame
from .session import Rejected


class UnifiedControlRunner:
    """Explicit local lane switches between exact retained app identities.

    A lane selection is not a launch or a focus claim. In particular, selecting
    an empty browser lane leaves the reviewed selected app physically focused
    until a separately authorized browser command launches a new target.
    """
    def __init__(self, authority, browser_runner, selected_runner, *, switch_foreground):
        if (type(authority) is not UnifiedSessionAuthority or authority.active_lane!="selected"
                or type(browser_runner) is not ControlRunner or type(selected_runner) not in
                (StructuralControlRunner,StructuralControlPairRunner) or not callable(switch_foreground)
                or authority.active_scope is not selected_runner.scope
                or browser_runner.scope is selected_runner.scope
                or getattr(browser_runner.scope,"_authority",None) is not authority
                or getattr(selected_runner.scope,"_authority",None) is not authority
                or browser_runner.browser is not None or browser_runner.notepad is not None):
            raise Rejected("Exactly two independently reviewed unified lane owners required before arm.")
        if type(selected_runner) is StructuralControlRunner:
            selected_identity=getattr(selected_runner.scope,"selected_route_identity",None)
            if selected_identity is not None and selected_identity!=selected_runner.target.identity:
                raise Rejected("Named selected-lane identity does not match its exact reviewed native target.")
        self.scope=authority
        self.browser_runner=browser_runner
        self.selected_runner=selected_runner
        self._switch_foreground=switch_foreground
        self._native_lane=threading.Lock()
        self._closed=False
        self._retained_browser=None  # exact retained target and local evidence only

    def close(self):
        # The outer controller first cancels/joins its native worker. Closing
        # one child must not strand the other native resource on failure.
        if self._closed:return
        self._closed=True
        self.scope.close()
        self._retained_browser=None
        try:self.browser_runner.close()
        finally:self.selected_runner.close()

    def _live_runner(self):
        active=self.scope.active_live_scope
        if active is self.browser_runner.scope:return self.browser_runner
        if active is self.selected_runner.scope and type(self.selected_runner) is StructuralControlRunner:
            return self.selected_runner
        return None

    def capture_idle_live_frame(self,cancel):
        # Same native lane as all actions and explicit switches. Never
        # activate a window, and never ask an inactive child to capture.
        if not self._native_lane.acquire(blocking=False):return None
        try:
            if self._closed or cancel.is_set():return None
            runner=self._live_runner()
            if runner is None:return None
            sample=runner.capture_idle_live_frame(cancel)
            if self._closed or cancel.is_set() or self._live_runner() is not runner:return None
            return sample
        finally:self._native_lane.release()

    def live_frame_target_current(self,sample):
        if self._closed or self._native_lane.locked():return False
        runner=self._live_runner()
        return runner is not None and runner.live_frame_target_current(sample) is True

    def reply_offer_target_current(self,offer):return False

    def _selected(self):
        runner=self.selected_runner
        if type(runner) is StructuralControlPairRunner:
            runner=runner._children.get(runner.scope.active_selected_alias)
        if type(runner) is not StructuralControlRunner or runner._closed or runner._used:
            raise Rejected("Selected lane has no current reviewed native target.")
        return runner

    @staticmethod
    def _focus(target,kind):
        actual=target._foreground() if kind=="selected" else target._require_foreground()
        if actual!=target.identity.hwnd or target._window()!=target.identity.hwnd:
            raise Rejected("Exact unified native identity or foreground changed.")

    def _read_selected(self,child,guard):
        target=child.target
        if not guard():raise Rejected("Unified selected source revoked before capture.")
        self._focus(target,"selected")
        actual=target.observe()
        validate_observation(actual,target.identity)
        self._focus(target,"selected")
        if (not guard() or not same_observation(actual,child.reviewed) or actual.png!=child.reviewed.png):
            raise Rejected("Exact retained selected-app pixels or semantic state changed; review both lanes.")
        return actual

    def _read_browser(self,target,cancel,guard):
        if not guard() or target is None:raise Rejected("Exact unified browser source revoked.")
        self._focus(target,"browser")
        if target is self.browser_runner.browser:
            actual=target.observe_live(cancel)
            frame=actual.frame
            if actual.url!=self.browser_runner.scope.current_browser_url:
                raise Rejected("Retained public page location changed outside the granted action.")
        elif target is self.browser_runner.notepad:
            actual=frame=target.capture()
        else:raise Rejected("Target is not the exact retained browser-lane app.")
        _validate_frame(frame,target.identity,time.monotonic())
        self._focus(target,"browser")
        if not guard():raise Rejected("Unified browser source revoked after capture.")
        return actual

    def _same_browser(self,target,actual,retained):
        if target is self.browser_runner.browser:
            return _observation_same(actual,retained)
        if target is self.browser_runner.notepad:
            return _same_state(actual,retained) and actual.png==retained.png
        return False

    def _empty_browser(self):
        return self.browser_runner.browser is None and self.browser_runner.notepad is None

    def _exact_browser(self,cancel,guard):
        if self._empty_browser():
            if self._retained_browser is not None:raise Rejected("Previously retained native app disappeared.")
            return None
        if self._retained_browser is None:raise Rejected("No independently retained browser-lane focus evidence.")
        target,prior=self._retained_browser
        current=self._read_browser(target,cancel,guard)
        if not self._same_browser(target,current,prior):raise Rejected("Retained browser-lane source state changed.")
        return target,current

    def _record_browser(self,cancel,guard):
        # Examine only the independently launched exact child targets, never
        # discover or read any unrelated foreground application.
        matches=[]
        for target in (self.browser_runner.browser,self.browser_runner.notepad):
            if target is None:continue
            try:self._focus(target,"browser")
            except Rejected:continue
            matches.append(target)
        if len(matches)!=1:raise Rejected("No unique exact browser-lane foreground after action.")
        target=matches[0]
        self._retained_browser=(target,self._read_browser(target,cancel,guard))

    def _switch(self,permit,cancel,guard_ok,emit,*,route=None):
        def guard():
            return (not self._closed and not cancel.is_set() and not permit.cancel.is_set()
                    and guard_ok() is True and (self.scope.switch_current(permit) if route is None
                    else self.scope.routed_switch_current(route)))
        moved=False;verified=False
        def finish(result):
            nonlocal verified
            if not guard():raise Rejected("Unified lane switch revoked before verification.")
            verified=True
            if route is None:
                self.scope.finish_switch(permit,source_verified=True,target_verified=True)
                return result
            child_command=self.scope.finish_routed_switch(route,source_verified=True,target_verified=True)
            if child_command is None:
                selected_scope=self.selected_runner.scope
                alias=selected_scope.active_selected_alias if selected_scope.paired_selected else "current window"
                selected=self._selected()
                if (route.destination_lane!="selected" or self.scope.active_lane!="selected"
                        or route.selected_alias!=alias or (not selected_scope.paired_selected and
                            selected_scope.selected_route_identity!=selected.target.identity)):
                    raise Rejected("Named route did not end on its exact verified selected target.")
                return result,None
            if type(child_command) not in (ControlCommand,ReviewedSequencePermit) or (type(child_command) is ReviewedSequencePermit and route.sequence_commands!=child_command.commands):
                raise Rejected("Missing exact authorized routed child command.")
            return result,child_command
        try:
            if not guard():raise Rejected("Unified lane switch revoked.")
            child=self._selected()
            if permit.source_lane=="selected" and permit.destination_lane=="browser":
                selected_frame=self._read_selected(child,guard)
                if self._empty_browser():
                    if self._retained_browser is not None:raise Rejected("Retained browser target lost.")
                    # No target to activate. The source remains exact and
                    # foreground; no app launch is implied by lane selection.
                    if not guard():raise Rejected("Unified lane selection revoked.")
                    return finish(ControlResult((),"Browser lane selected. No browser window opened or activated; request Open "+("Microsoft Edge" if self.browser_runner.scope.browser_engine=="edge" else "Chrome")+" separately."
                        if route is None else "Browser lane selected without an initial window activation."))
                if self._retained_browser is None:raise Rejected("No retained browser target for lane return.")
                destination,prior=self._retained_browser
                if destination not in (self.browser_runner.browser,self.browser_runner.notepad):
                    raise Rejected("Retained browser target no longer belongs to exact lane.")
                if route is not None and destination is not self.browser_runner.browser:
                    # Natural routing never silently foregrounds the retained
                    # editor and then crosses another app on a guessed route.
                    raise Rejected("The browser lane currently retains the editor. Re-arm both lanes, then use an explicit lane switch and exact app command.")
                old=child.target;new=destination
                emit("acting","Switching to the exact retained approved browser-lane window.")
                if not guard() or self._switch_foreground(old,new,permit.cancel,guard) is not True:
                    raise Rejected("Exact browser-lane foreground switch refused or interrupted.")
                moved=True
                actual=self._read_browser(destination,cancel,guard)
                if not self._same_browser(destination,actual,prior):
                    raise Rejected("Browser-lane destination no longer matches retained evidence.")
                self._retained_browser=(destination,actual)
                child.reviewed=selected_frame
            elif permit.source_lane=="browser" and permit.destination_lane=="selected":
                current=self._exact_browser(cancel,guard)
                if current is None:
                    self._read_selected(child,guard)
                    return finish(ControlResult((),"Selected lane restored. Exact selected app was already foreground; no activation sent."))
                old,browser_frame=current;new=child.target
                emit("acting","Switching to the exact previously reviewed selected window.")
                if not guard() or self._switch_foreground(old,new,permit.cancel,guard) is not True:
                    raise Rejected("Exact selected-lane foreground switch refused or interrupted.")
                moved=True
                actual=self._read_selected(child,guard)
                child.reviewed=actual
                self._retained_browser=(old,browser_frame)
            else:raise Rejected("Invalid local lane transition.")
            return finish(ControlResult(("switch",),"Exact requested lane window foreground and retained state independently verified."))
        except Exception:
            if route is None:self.scope.fail_switch(permit)
            else:self.scope.fail_routed_switch(route)
            if route is not None and verified:
                self.scope.close()
                raise Rejected(("Exact requested lane window foreground was independently verified. " if moved else "No new window activation was needed. ")+
                               "The following routed command was not authorized; re-arm both lanes before continuing.") from None
            if moved:raise Rejected("Window foreground may have changed; retained state did not verify. Re-arm both lanes; no provider transfer or further input.") from None
            raise

    def run(self,command,cancel,*,foreground,guard_ok,bind_broker,emit):
        if not self._native_lane.acquire(blocking=False):
            raise Rejected("Unified native lane is busy; no command queued.")
        try:
            from .control_session import UnifiedRoutedCommand
            from .control_session import ReviewedSequencePermit
            if type(command) is ReviewedSequencePermit:
                if self.scope.active_lane=="browser":return self._run_child(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
                if self.scope.active_lane!="selected" or type(self.selected_runner) is not StructuralControlPairRunner or not self.scope.current(command):
                    raise Rejected("No exact active unified selected sequence.")
                return self.selected_runner.run(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
            if type(command) is UnifiedSwitchPermit:return self._switch(command,cancel,guard_ok,emit)
            if type(command) is UnifiedRoutedCommand:
                switch_result,child=self._switch(command.switch,cancel,guard_ok,emit,route=command)
                if child is None:return switch_result
                try:
                    result=self._run_child(child,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
                    if type(result) is not ControlResult:raise Rejected("Invalid routed child result.")
                except Exception:
                    self.scope.close()
                    raise Rejected(switch_result.message+" The following task did not produce a verified result; re-arm both lanes. No retry sent.") from None
                return replace(result,verified_actions=switch_result.verified_actions+result.verified_actions,
                               message=switch_result.message+" "+result.message)
            return self._run_child(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
        finally:self._native_lane.release()

    def _run_child(self,command,cancel,*,foreground,guard_ok,bind_broker,emit):
            if (type(command) is not ControlCommand and not (type(command) is ReviewedSequencePermit and self.scope.active_lane=="browser")) or not self.scope.current(command):
                raise Rejected("No current sealed unified child command.")
            lane=self.scope.active_lane
            def guard():return (not self._closed and not cancel.is_set() and guard_ok() is True and self.scope.current(command))
            def after_guard():return (not self._closed and not cancel.is_set() and guard_ok() is True and self.scope.active_lane==lane)
            if not guard():raise Rejected("Unified child command revoked.")
            try:
                if lane=="selected":
                    child=self._selected()
                    self._read_selected(child,guard)
                    def selected_foreground(target,native_cancel):
                        if target is not child.target or native_cancel.is_set() or not guard():
                            raise Rejected("Unified selected input target revoked.")
                        self._focus(target,"selected")
                    result=self.selected_runner.run(command,cancel,foreground=selected_foreground,guard_ok=guard,bind_broker=bind_broker,emit=emit)
                    if not after_guard() or self._selected()._used:raise Rejected("Selected lane became uncertain or revoked.")
                    return result
                if lane!="browser":raise Rejected("No active unified child lane.")
                current=self._exact_browser(cancel,guard)
                selected=self._selected() if current is None else None
                if selected is not None:self._read_selected(selected,guard)
                # New target activation may only originate from the exact
                # still-reviewed physical selected source or an independently
                # granted child app. No arbitrary third-window activation.
                def native_foreground(target,native_cancel):
                    if not guard():raise Rejected("Unified browser command revoked before native activation.")
                    try:self._focus(target,"browser");return
                    except Rejected:pass
                    if selected is None:
                        # Child's existing normal scoped app switching runs
                        # before calling here; no unrelated focus fallback.
                        raise Rejected("Exact browser-lane target is not foreground.")
                    self._read_selected(selected,guard)
                    if self._switch_foreground(selected.target,target,native_cancel,guard) is not True:
                        raise Rejected("Exact scoped new app activation refused.")
                    self._focus(target,"browser")
                result=self.browser_runner.run(command,cancel,foreground=native_foreground,guard_ok=guard,bind_broker=bind_broker,emit=emit)
                if not after_guard():raise Rejected("Unified browser command revoked before result acceptance.")
                if self._empty_browser():self._read_selected(selected,after_guard)
                else:self._record_browser(cancel,after_guard)
                return result
            except Exception:
                self.scope.close()
                raise
