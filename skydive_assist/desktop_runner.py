"""Single authorized observe/decide/execute/verify task orchestration."""
from .provider_credentials import get_session_key
import os
import queue
import threading
import time
from .desktop_broker import DesktopBroker, DesktopAction, _same_state
from .desktop_planner import plan, MODEL, ProposalPointFormatRejected
from .session import Rejected

class TaskRunner:
    """Actual native actions only through the scoped broker; no scripted fallback."""
    def __init__(self,broker,objective,emit,*,expected_preview,guard_ok=lambda:True,on_guide=None,model=MODEL,planner=plan,clock=time.monotonic):
        if not isinstance(broker,DesktopBroker):
            raise Rejected("A local task broker is required.")
        self.broker=broker
        self.objective=objective
        self.emit=emit
        self.model=model
        self.planner=planner
        self.clock=clock
        self.progress=[]
        self.expected_preview=expected_preview
        self.guard_ok=guard_ok
        self.on_guide=on_guide

    def stop(self):
        self.broker.stop()

    def _guard(self):
        if not self.guard_ok():
            self.broker.stop()
            raise Rejected("Manual activity guard unavailable. No further native input authorized.")

    def _send(self,phase,message,frame=None):
        self.emit(phase,message,frame)

    def _decide(self,frame,*,interpret_only=False,correction=False,expected_key=None):
        """Keep the local selected-window preview fresh during an API request.

        One model call at a time. The broker owns all native observation
        lanes; preview does not create an action authority. A late request
        never dispatches after Stop; wait until actual remote worker exits.
        """
        outcome=queue.Queue(maxsize=1)
        cancel=self.broker.cancel
        def request():
            try:
                if cancel.is_set():
                    return
                options={"model":self.model,"remote_consent":True,
                         "progress":tuple(self.progress),"interpret_only":interpret_only}
                if correction:
                    options.update(correction=True,expected_key=expected_key,
                                   guard_ok=lambda:not cancel.is_set() and self.guard_ok() is True)
                action=self.planner(self.broker.authorization,frame,self.objective,**options)
                if not cancel.is_set():
                    outcome.put_nowait((True,action))
            except ProposalPointFormatRejected:
                if not cancel.is_set():
                    outcome.put_nowait((False,ProposalPointFormatRejected("Only bounded guidance points are allowed, never coordinate input.")))
            except Exception as exc:
                if not cancel.is_set():
                    outcome.put_nowait((False,str(exc) if isinstance(exc,Rejected) else "Gemini request failed."))
        self._guard()
        if cancel.is_set():
            raise Rejected("Task stopped.")
        worker=threading.Thread(target=request,name="aero-step-planner",daemon=True)
        worker.start()
        failure=None
        try:
            while worker.is_alive():
                if cancel.is_set():
                    break
                if not self.guard_ok():
                    self.broker.stop()
                    failure=Rejected("Manual activity guard was lost.")
                    break
                if not interpret_only:
                    try:
                        preview=self.broker.preview()
                        if preview is not None:
                            self._send("thinking","Gemini considering the authorized task • local preview refreshed.",preview)
                    except Rejected as exc:
                        failure=exc
                        self.broker.stop()
                        break
                worker.join(.12)
        finally:
            # Do not hide in-flight provider cleanup or allow another task to overlap.
            if worker.is_alive():
                self._send("stopping","No new actions. Waiting for in-flight request cleanup.")
                while worker.is_alive():
                    worker.join(.1)
        if failure is not None:
            raise failure
        if cancel.is_set():
            raise Rejected("Task stopped. Late proposal discarded.")
        try:
            ok,value=outcome.get_nowait()
        except queue.Empty:
            raise Rejected("No valid planner response received.") from None
        if not ok:
            if type(value) is ProposalPointFormatRejected:
                raise value
            raise Rejected(value)
        if type(value) is not DesktopAction:
            raise Rejected("Planner did not return a typed action.")
        return value

    def run(self):
        """Return actual verification status; never claim a model's proposal succeeded."""
        from .desktop_broker import _Stale
        retries=0
        corrected=False
        provider_key=get_session_key()
        self._send("capturing","Observing the selected real application.")
        try:
            self._guard()
            frame=self.broker.observe()
            if not _same_state(self.expected_preview,frame):
                raise Rejected("Selected app changed after consent. Capture and authorize again before any upload.")
            while not self.broker.cancel.is_set():
                self._send("thinking","Requesting one step from Gemini on the approved app.",frame)
                try:
                    action=self._decide(frame)
                except ProposalPointFormatRejected:
                    if corrected or self.broker.cancel.is_set() or get_session_key()!=provider_key:
                        raise
                    corrected=True  # one correction across the entire task
                    self._guard()
                    frame=self.broker.refresh_proposal(frame)
                    self._guard()
                    self._send("thinking","Gemini proposal had an invalid point field; requesting one corrected proposal from the unchanged app. No action was performed.",frame)
                    action=self._decide(frame,correction=True,expected_key=provider_key)
                if self.broker.cancel.is_set():
                    raise Rejected("Task stopped.")
                self._guard()
                self._send("acting","Checking fresh state and applying only an authorized step.")
                try:
                    receipt=self.broker.step(action,frame)
                except _Stale:
                    retries+=1
                    if retries>2 or self.broker.cancel.is_set():
                        raise Rejected("App changed repeatedly. Task stopped without another input.")
                    self._send("capturing","App changed before dispatch. Re-observing; no input sent.")
                    frame=self.broker.observe()
                    continue
                frame=receipt.frame
                if action.kind=="guide":
                    if self.on_guide is not None and action.point is not None:
                        self.on_guide(frame,action)
                    self._send("paused","Guidance: "+action.text,frame)
                    return False
                if action.kind=="done":
                    if not receipt.completed:
                        raise Rejected("Model completion is not verified locally.")
                    self._send("idle","Task completion independently verified.",frame)
                    return True
                self.progress.append(action.kind+" independently verified")
                self._send("capturing",self.progress[-1],frame)
                if receipt.completed:
                    # Stop remote transfer after native Notepad Save As: the
                    # selected screenshot can now contain a local filename.
                    if self.broker.authorization.intent=="notepad_draft":
                        self._send("idle","Actual Notepad draft/save completion independently verified. No post-save image sent.",frame)
                        return True
                    # Chrome explanation is read-only after actual result verification.
                    self._send("thinking","Native task verified; reading the actual result.",frame)
                    try:
                        explanation=self._decide(frame,interpret_only=True)
                        if explanation.kind in {"done","guide"} and explanation.text:
                            if explanation.kind=="guide" and explanation.point is not None and self.on_guide is not None:
                                from .desktop_broker import _point_in_affordance
                                affordance=next((item for item in frame.affordances if item.id==explanation.target),None)
                                if affordance is not None and _point_in_affordance(explanation.point,frame,affordance):
                                    self.on_guide(frame,explanation)
                            self._send("idle","Verified native task. Gemini explanation: "+explanation.text,frame)
                        else:
                            self._send("idle","Verified native task; no valid explanation returned.",frame)
                    except Rejected:
                        if self.broker.cancel.is_set():
                            raise
                        self._send("idle","Verified native task. Provider explanation unavailable.",frame)
                    return True
            raise Rejected("Task stopped.")
        finally:
            # Scope is one task only; no auto-resume or lingering authority.
            self.broker.stop()


def native_notepad_diagnostic(broker,expected_preview,emit,guard_ok=lambda:True):
    """Explicit synthetic whole-task test; actual native broker, no Gemini.

    This must never substitute for normal planner execution or a provider
    acceptance claim. The caller gets explicit user consent and a new path.
    """
    auth=broker.authorization
    if auth.intent!="notepad_draft" or not auth.save_path:
        raise Rejected("Native diagnostic needs one approved fresh Notepad draft and new file.")
    try:
        frame=broker.observe()
        if not guard_ok() or not _same_state(expected_preview,frame):
            raise Rejected("Diagnostic preview or manual guard changed; capture again.")
        emit("acting","Native diagnostic: entering exact synthetic draft in real Notepad.",frame)
        receipt=broker.step(DesktopAction("replace_text","notepad_edit",auth.draft_text),frame)
        if receipt.completed or not guard_ok():
            raise Rejected("Native diagnostic did not verify an unsaved draft.")
        emit("acting","Native draft readback verified. Performing actual approved Save As.",receipt.frame)
        result=broker.step(DesktopAction("save_as","notepad_save",""),receipt.frame)
        if not result.completed or not result.frame.saved_sha256:
            raise Rejected("Actual Notepad Save As not verified.")
        emit("idle","Native Notepad diagnostic PASSED: actual new file SHA-256 "+
             result.frame.saved_sha256+". No Gemini request was made.",result.frame)
        return result
    finally:
        broker.stop()


def run_exact_scoped_task(broker, expected_preview, emit, guard_ok=lambda: True):
    """Perform one explicitly reviewed literal task using only the real broker.

    This deterministic path is not an automatic planner fallback or a remote
    model capability. The caller must independently authorize the exact fresh
    selected application, literal text/query, and optional new local path.
    No provider calls are made. The trusted adapter and broker independently
    verify actual native results; any uncertainty stops the one-task scope.
    """
    from .desktop_broker import (
        DesktopFrame, DesktopReceipt, _draft_hashes, _normalize_newlines,
        _same_path, _valid_public_search_url, _Stale,
    )
    if type(broker) is not DesktopBroker:
        raise Rejected("Exact task requires the verified local desktop broker.")

    def guard():
        if broker.cancel.is_set():
            raise Rejected("Desktop task stopped. No further actions authorized.")
        try:
            available = guard_ok() is True
        except Exception:
            available = False
        if not available:
            broker.stop()
            raise Rejected("Manual activity guard unavailable. No further native input authorized.")

    def dispatch(action, frame, message):
        guard()
        emit("acting", message, frame)
        guard()
        # Broker recaptures and revalidates semantic state immediately before
        # actual native dispatch; no automatic stale retry on this path.
        receipt = broker.step(action, frame)
        guard()
        if (type(receipt) is not DesktopReceipt or receipt.action != action or
                receipt.frame.identity != broker.authorization.identity):
            raise Rejected("Native task receipt did not match the authorized action.")
        return receipt

    try:
        auth = broker.authorization
        if type(expected_preview) is not DesktopFrame or expected_preview.identity != auth.identity:
            raise Rejected("Review the exact selected app preview before authorizing a task.")
        guard()
        emit("capturing", "Checking the selected application's current native state.", None)
        guard()
        frame = broker.observe()
        guard()
        if not _same_state(expected_preview, frame):
            raise Rejected("Selected app changed after consent. Review a fresh preview before any input.")

        if auth.intent == "chrome_search":
            receipt = dispatch(DesktopAction("search", "chrome_address", auth.query), frame,
                               "Applying the exact authorized public Google search.")
            if (not receipt.completed or not broker.completed or receipt.action_count != 1
                    or not receipt.frame.settled
                    or not _valid_public_search_url(receipt.frame.verified_url, auth.query)):
                raise Rejected("Actual approved public search result was not verified.")
            guard()
            emit("idle", "Native Chrome search verified: exact approved query and settled result verified. No Gemini request made.",
                 receipt.frame)
            return receipt

        if auth.intent == "notepad_save_draft":
            receipt = dispatch(DesktopAction("save_as", "notepad_save"), frame,
                               "Previously verified draft readback checked. Performing the authorized new-file Save As.")
            if (not receipt.completed or not broker.completed or receipt.action_count != 1
                    or not receipt.frame.settled
                    or not _same_path(receipt.frame.saved_path, auth.save_path)
                    or _normalize_newlines(receipt.frame.verified_text) != _normalize_newlines(auth.draft_text)
                    or receipt.frame.saved_sha256 not in _draft_hashes(auth.draft_text)):
                raise Rejected("Actual follow-up Notepad Save As path and saved bytes were not verified.")
            guard()
            emit("idle", "Native follow-up Notepad Save As verified: exact new path and saved bytes SHA-256 " +
                 receipt.frame.saved_sha256 + ". No Gemini request made.", receipt.frame)
            return receipt

        if auth.intent != "notepad_draft":
            raise Rejected("Unsupported exact native task.")
        receipt = dispatch(DesktopAction("replace_text", "notepad_edit", auth.draft_text), frame,
                           "Entering the exact authorized literal text in fresh Notepad.")
        if (receipt.action_count != 1 or receipt.frame.saved_path or
                _normalize_newlines(receipt.frame.verified_text) != _normalize_newlines(auth.draft_text)):
            raise Rejected("Actual Notepad draft readback was not verified.")
        if auth.save_path is None:
            if not receipt.completed or not broker.completed:
                raise Rejected("Native unsaved draft completion was not verified.")
            guard()
            emit("idle", "Native Notepad draft verified: exact text read back; unsaved as authorized. No Gemini request made.",
                 receipt.frame)
            return receipt

        if receipt.completed or broker.completed:
            raise Rejected("Notepad draft completed before the authorized Save As was verified.")
        receipt = dispatch(DesktopAction("save_as", "notepad_save", ""), receipt.frame,
                           "Draft readback verified. Performing the actual authorized new-file Save As.")
        if (not receipt.completed or not broker.completed or receipt.action_count != 2
                or not receipt.frame.settled
                or not _same_path(receipt.frame.saved_path, auth.save_path)
                or _normalize_newlines(receipt.frame.verified_text) != _normalize_newlines(auth.draft_text)
                or receipt.frame.saved_sha256 not in _draft_hashes(auth.draft_text)):
            raise Rejected("Actual Notepad Save As path and file bytes were not verified.")
        guard()
        emit("idle", "Native Notepad Save As verified: exact new path and saved bytes SHA-256 " +
             receipt.frame.saved_sha256 + ". No Gemini request made.", receipt.frame)
        return receipt
    except _Stale:
        raise Rejected("Selected app changed immediately before input. No further input authorized; review again.") from None
    finally:
        broker.stop()
