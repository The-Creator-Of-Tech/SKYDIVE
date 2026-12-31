"""Two to four separately reviewed ordinary windows, explicit directed switching.

Only the currently active approved target can enter the existing structural
broker. Window selection never comes from model output or a foreground scan.
"""
from hashlib import sha256
import threading

from .control_structural import StructuralControlRunner, _await_later_capture_tick
from .control_runner import ControlResult
from .agent_session import validate_observation, same_observation, MAX_APPROVAL_AGE
from .session import Rejected


class StructuralControlPairRunner:
    def __init__(self,scope,pinned,current,*,switch_foreground,planner=None,explainer=None,comparator=None,additional_pins=(),direct_output=None):
        if type(additional_pins) is not tuple or not 0<=len(additional_pins)<=2:
            raise Rejected("Only one to three exact reviewed pins are supported.")
        pins=(pinned,)+additional_pins
        if not callable(switch_foreground) or len(scope.selected_targets)!=len(pins)+1 or scope.active_selected_alias!="current window":
            raise Rejected("Explicit exact selected-window set and native switch guard required.")
        aliases=("pinned window",) if len(pins)==1 else tuple(f"pinned window {n}" for n in range(1,len(pins)+1))
        entries=tuple(zip(aliases,pins))+(("current window",current),)
        options={"paired":True,"direct_output":direct_output}
        self.direct_output=direct_output
        if planner is not None:options["planner"]=planner
        if explainer is not None:options["explainer"]=explainer
        if comparator is not None:options["comparator"]=comparator
        self.scope=scope
        self._children={}
        for alias,pair in entries:
            target,reviewed=pair
            grants=[g for g in scope.selected_targets if g.alias==alias]
            if (len(grants)!=1 or grants[0].identity!=target.identity
                    or grants[0].state_digest!=reviewed.state_digest
                    or grants[0].png_sha256!=sha256(reviewed.png).hexdigest()):
                raise Rejected("Exact reviewed set identity or preview changed before arm.")
            validate_observation(reviewed,target.identity,max_age=MAX_APPROVAL_AGE)
            self._children[alias]=StructuralControlRunner(scope,target,reviewed,**options)
        self._switch_foreground=switch_foreground
        self._native_lane=threading.Lock()
        self._closed=False

    def close(self):
        if self._closed:return
        self._closed=True
        self.scope.close()
        try:
            for child in self._children.values():child.close()
        finally:
            if self.direct_output is not None:
                self.direct_output.close()
                self.direct_output=None

    # Pair mode intentionally does not grant persistent frame streaming or
    # ambient continuation. Read-only tasks capture only the current target.
    def capture_idle_live_frame(self,cancel):return None
    def live_frame_target_current(self,sample):return False
    def reply_offer_target_current(self,offer):return False

    def run(self,command,cancel,*,foreground,guard_ok,bind_broker,emit):
        if not self._native_lane.acquire(blocking=False):
            raise Rejected("Exact selected-window operation still running; nothing queued.")
        try:
            from .control_session import ReviewedSequencePermit
            if type(command) is ReviewedSequencePermit:
                return self._run_sequence(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
            return self._run_one(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
        finally:
            self._native_lane.release()

    def _run_sequence(self,permit,cancel,*,foreground,guard_ok,bind_broker,emit):
        import os
        progress=0;actions=[];comparison=None;summaries=[];save_started=False
        def current():
            return (not self._closed and not cancel.is_set() and not permit.cancel.is_set()
                    and self.scope.sequence_current(permit) and guard_ok() is True)
        def check():
            if not current():raise Rejected("Reviewed selected sequence cancelled or revoked.")
        try:
            check()
            if permit.kinds[-1]=="selected_save":
                path=self.scope.sequence_destination(permit)
                if not path or os.path.lexists(path) or self.direct_output is None:
                    raise Rejected("Exact new reviewed output unavailable; no selected input.")
                self.direct_output.check()
            for i,kind in enumerate(permit.kinds):
                check();step=self.scope.begin_sequence_step(permit)
                emit("thinking",f"Reviewed window task {i+1}/{len(permit.kinds)}: {kind.replace('_',' ')}.")
                if kind=="selected_save":save_started=True
                result=self._run_one(step,cancel,foreground=foreground,guard_ok=current,bind_broker=bind_broker,emit=emit)
                check();progress=self.scope.finish_sequence_step(permit,step,result)
                actions.extend(result.verified_actions)
                if kind=="selected_summary":summaries.append((self.scope.active_selected_alias,result.summary))
                if kind=="selected_compare":comparison=result.summary
            check();self.scope.finish_reviewed_sequence(permit)
            return ControlResult(tuple(actions),f"Verified {progress} reviewed selected-window steps. "+result.message,
                summary=comparison if comparison is not None else "\n\n".join(alias+":\n"+body for alias,body in summaries),saved=result.saved,
                source="Retained reviewed snapshots")
        except BaseException as exc:
            self.scope.revoke_command()
            warning=" Inspect the approved destination; the file may exist. No retry/cleanup." if save_started else ""
            if isinstance(exc,Rejected) or save_started:
                raise Rejected(f"Selected sequence stopped after {progress} verified steps; no later step attempted. "+(str(exc) if isinstance(exc,Rejected) else "Local result unavailable.")+warning) from None
            raise

    def _run_one(self,command,cancel,*,foreground,guard_ok,bind_broker,emit):
        def guard():
            try:return not self._closed and not cancel.is_set() and self.scope.current(command) and guard_ok() is True
            except Exception:return False
        if not guard():raise Rejected("Selected-window set command cancelled or expired.")
        alias=self.scope.active_selected_alias
        child=self._children.get(alias)
        if child is None or child._used:
            self.scope.close();raise Rejected("Selected-window set needs fresh local review.")
        requested=getattr(command,"selected_switch_alias",None)
        if requested is not None:
            return self._switch(command,cancel,child,alias,requested,guard,emit)
        # Re-use the existing exact known-app native policy and provider
        # planning. Pair children cannot activate their own target from
        # another foreground window or send frames for inactive targets.
        try:
            result=child._run_owned(command,cancel,foreground=foreground,guard_ok=guard,
                                    bind_broker=bind_broker,emit=emit)
            if child._used:self.scope.close()
            return result
        except Exception:
            if child._used:self.scope.close()
            raise


    def _switch(self,command,cancel,source,alias,requested,guard,emit):
        destination=self._children.get(requested)
        if destination is None or destination._used:
            raise Rejected("Requested window is not in this exact reviewed set.")
        old,new=source.target,destination.target
        try:
            source_current=(guard() and old._foreground()==old.identity.hwnd and old._window()==old.identity.hwnd)
        except Exception:
            source_current=False
        if not source_current:
            if self.direct_output is not None:
                self.scope.invalidate_selected_summary();self.scope.close()
            raise Rejected("Exact active "+alias+" foreground or authority lost. Review the selected windows again; no activation sent.")
        try:
            observed=old.observe()
            validate_observation(observed,old.identity)
            if (not guard() or not self.scope.selected_state_current(command,observed)
                    or not same_observation(observed,source.reviewed) or observed.png!=source.reviewed.png):
                raise Rejected("Active window changed since local review.")
        except Exception:
            if self.direct_output is not None:self.scope.invalidate_selected_summary()
            self.scope.close();raise Rejected("Active window changed or failed verification. No switch or frame sent.") from None
        if requested==alias:
            return ControlResult((),"Exact requested "+alias+" is already foreground; no activation sent.")
        try:destination_current=new._window()==new.identity.hwnd
        except Exception:destination_current=False
        if not destination_current:
            if self.direct_output is not None:self.scope.invalidate_selected_summary()
            self.scope.close();raise Rejected("Requested reviewed window identity changed. No activation sent.")
        permit=self.scope.reserve_selected_switch(command,old.identity,new.identity,
            source_observation=observed,source_verified=True,target_verified=True)
        moved=False
        def switch_guard():return guard() and self.scope.selected_switch_current(permit)
        try:
            if not switch_guard():raise Rejected("Exact pair switch revoked before activation.")
            emit("acting","Switching between explicitly reviewed windows.")
            if self._switch_foreground(old,new,command.cancel,switch_guard) is not True:
                raise Rejected("Windows refused or interrupted the exact selected-window activation.")
            if not switch_guard() or new._window()!=new.identity.hwnd or new._foreground()!=new.identity.hwnd:
                raise Rejected("Exact requested foreground effect unavailable or revoked.")
            moved=True
            if self.direct_output is not None:
                # Export-set switch receipts must be independently later
                # than their exact local reservation, even on coarse clocks.
                _await_later_capture_tick(permit.reserved_at,command.cancel,switch_guard)
            actual=new.observe()
            validate_observation(actual,new.identity)
            if (not switch_guard() or new._foreground()!=new.identity.hwnd
                    or not same_observation(actual,destination.reviewed) or actual.png!=destination.reviewed.png):
                raise Rejected("Requested foreground window's retained reviewed state changed.")
            if self.scope.finish_selected_switch(permit,actual) is not True:
                raise Rejected("Exact selected-window switch permit did not verify.")
            destination.reviewed=actual
            return ControlResult(("switch",),"Exact requested "+requested+" foreground and retained reviewed state independently verified.")
        except Exception:
            self.scope.close()
            if moved:
                raise Rejected("Exact requested window reached foreground, but its retained reviewed state could not be verified. Review the selected windows again; no provider frame or second action sent.") from None
            raise
