"""Connected guarded multi-turn public-browser / new-document execution lane.

The persistent object retains only the exact isolated locally launched apps,
the scope's bounded verified receipt history and its local page-derived summary.
Every deliberate finalized command creates a fresh cancellable local epoch.
Model steps are proposals; no native call is made until the independent grant
has issued and consumed an operation-specific permit.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
import os
import time
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .control_planner import ControlProposal, plan_control_step
from .research_comparison import compare_research_sources
from .subject_comparison import compare_subjects, SubjectComparisonResult
from .control_session import ControlSession, ReviewedSequencePermit, ActionEvidence, VisibleLink, DirectSaveEvidence, _text_digest
from .desktop_broker import _LinkedCancellation, DesktopAction, DesktopBroker, DesktopReceipt, TaskAuthorization, _same_path, _draft_hashes, _normalize_newlines
from .document_workflow import _selected_path, _parent_snapshot, _verify_saved_bytes
from .session import Rejected


@dataclass(frozen=True, slots=True)
class ControlResult:
    verified_actions: tuple[str, ...]
    message: str
    summary: str | None = None
    saved: bool = False
    source: str | None = None
    choices: tuple[str, ...] = ()
    guide: object | None = None  # local typed teaching offer, never serialized or provider authority
    reply_offer: object | None = None  # exact one-use local continuation offer, never provider authority


def _identity_key(identity):
    # Actual verified target identity: no executable path or other private
    # metadata transmitted to the model.
    return ":".join(str(getattr(identity, name)) for name in ("app", "hwnd", "pid", "creation_time", "nonce"))


def _observation_same(a, b):
    # A fresh frame is mandatory. Capture revisions differ across captures;
    # compare native identity, geometry, verified location and actual visible
    # text/link evidence instead of accepting the previous screenshot.
    return (a.frame.identity == b.frame.identity and
            a.frame.state_digest == b.frame.state_digest and a.frame.png == b.frame.png and
            a.frame.width == b.frame.width and a.frame.height == b.frame.height and
            a.url == b.url and a.visible_text == b.visible_text and
            [(x.label, x.url, x.bounds, x.allowed) for x in a.links] ==
            [(x.label, x.url, x.bounds, x.allowed) for x in b.links])


class ControlRunner:
    def __init__(self, scope: ControlSession, *, output_path=None, output_parents=None,
                 planner=plan_control_step, switch_foreground=None, direct_output=None,
                 research_comparator=compare_research_sources,subject_comparator=compare_subjects):
        if type(scope) is not ControlSession:
            raise Rejected("CONTROL: Actual local session grant required.")
        from .direct_summary_output import DirectSummaryOutput
        direct_mode=getattr(scope,"direct_file_save",False)
        if (direct_mode and (type(direct_output) is not DirectSummaryOutput
                or os.path.normcase(direct_output.root)!=os.path.normcase(scope.output_directory)
                or direct_output.identity_key!=scope.workspace_identity)) or (not direct_mode and direct_output is not None):
            raise Rejected("CONTROL: Exact selected direct-file capability required.")
        self.direct_output=direct_output
        self.scope = scope
        self.output_path = output_path
        self.output_parents = output_parents
        self.planner = planner
        if not callable(research_comparator):raise Rejected("CONTROL: Invalid bounded research comparison adapter.")
        self.research_comparator=research_comparator
        if not callable(subject_comparator):raise Rejected("CONTROL: Invalid subject comparison adapter.")
        self.subject_comparator=subject_comparator
        self.switch_foreground = switch_foreground
        self.browser = None
        self.notepad = None
        self._closed = False
        self._native_lane=threading.Lock()

    def close(self):
        # Only called after the action worker exits. No automatic deletion or
        # termination of any external application, including an isolated one.
        self._closed = True
        self.scope.close()
        if self.direct_output is not None:
            self.direct_output.close()
            self.direct_output=None
        for target in (self.browser, self.notepad):
            if target is not None:
                target.close()
        self.browser = self.notepad = None

    def reply_offer_target_current(self,offer):
        """Lightweight local exact foreground identity guard, no capture/activation."""
        if (self._closed or self.browser is None or not self.scope.reply_offer_current(offer)):
            return False
        try:
            return (offer.identity_key==_identity_key(self.browser.identity)
                    and offer.source_url==self.scope.current_browser_url
                    and self.browser._require_foreground()==self.browser.identity.hwnd)
        except (Rejected,AttributeError):
            return False

    def capture_idle_live_frame(self,cancel):
        """One optional exact public idle observation; never competes with native task input."""
        if not self._native_lane.acquire(blocking=False):return None
        try:
            if self._closed or cancel.is_set() or self.scope.idle_frame_epoch() is None:return None
            target=self.browser
            if target is None or self.scope.current_browser_url in ("","about:blank"):return None
            try:
                if target._require_foreground()!=target.identity.hwnd:return None
            except Rejected:return None
            actual=target.observe_live(cancel)
            if (cancel.is_set() or self.scope.idle_frame_epoch() is None or target is not self.browser
                    or actual.frame.identity!=target.identity or actual.url!=self.scope.current_browser_url):
                raise Rejected("Current isolated public browser source changed; no live frame.")
            from .scoped_live_frames import LiveFrameSample
            return LiveFrameSample(target,actual)
        finally:
            self._native_lane.release()

    def live_frame_target_current(self,sample):
        if self._closed or self._native_lane.locked() or sample.target is not self.browser or self.browser is None:
            return False
        try:
            return (sample.observation.frame.identity==self.browser.identity and sample.observation.url==self.scope.current_browser_url
                    and self.browser._require_foreground()==self.browser.identity.hwnd)
        except (Rejected,AttributeError):
            return False

    def run(self, command, cancel, *, foreground, guard_ok, bind_broker, emit):
        if not self._native_lane.acquire(blocking=False):
            raise Rejected("CONTROL: Local observation still finishing; no competing action.")
        try:
            if type(command) is ReviewedSequencePermit:
                return self._run_sequence_owned(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
            result = self._run_owned(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
            if self.scope.current(command):
                offer=self.scope.end_addressed_turn(command,offer_reply=bool(result.verified_actions))
                if offer is not None:
                    result=replace(result,reply_offer=offer)
            return result
        finally:
            if type(command) is ReviewedSequencePermit:
                if self.scope.sequence_current(command):self.scope.revoke_command()
            elif self.scope.current(command):self.scope.revoke_command()
            self._native_lane.release()

    def _run_sequence_owned(self,permit,cancel,*,foreground,guard_ok,bind_broker,emit):
        """One reviewed bounded sequence, actual existing native step adapters.

        The scope owns dependency, budget, same sealed revision, exact action
        receipt and cancellation. No intermediate reply offer or renewed grant.
        The runner additionally rechecks the exact visible source immediately
        before moving retained summary content to the separately granted file.
        """
        progress=0;actions=[];summary_result=None;local={};save_started=False
        def current():
            return (not self._closed and not cancel.is_set() and not permit.cancel.is_set() and
                    self.scope.sequence_current(permit) and guard_ok() is True)
        def check():
            if not current():raise Rejected("Reviewed sequence cancelled or exact native guard changed.")
        try:
            check()
            if permit.kinds[-1] in ("save_direct","save_notepad"):
                destination=self.scope.sequence_destination(permit)
                if not destination or os.path.lexists(destination):raise Rejected("Reviewed sequence destination already exists or is no longer granted.")
                if permit.kinds[-1]=="save_direct":
                    if self.direct_output is None:raise Rejected("Reviewed direct-output adapter unavailable.")
                    self.direct_output.check()
                else:
                    if self.output_parents is None or _parent_snapshot(_selected_path(destination))!=self.output_parents:
                        raise Rejected("Reviewed Notepad destination directory changed.")
            for index,kind in enumerate(permit.kinds):
                check();step=self.scope.begin_sequence_step(permit)
                if not self.scope.current(step):raise Rejected("Reviewed sequence step is no longer current.")
                emit("thinking",f"Reviewed sequence step {index+1} of {len(permit.kinds)}: {kind.replace('_',' ')}.")
                if kind in ("save_direct","save_notepad"):
                    prior=local.get("summary_observation")
                    if prior is None or self.browser is None:raise Rejected("No sequence-owned verified summary source for output.")
                    linked=_LinkedCancellation(step.cancel,self.scope.deadline,time.monotonic)
                    for _ in range(21):
                        check()
                        if time.monotonic()>prior.frame.captured_at:break
                        if linked.wait(.005):raise Rejected("Sequence output cancelled before current source observation.")
                    else:raise Rejected("Could not obtain a genuinely later sequence source capture.")
                    if self.browser._require_foreground()!=self.browser.identity.hwnd:raise Rejected("Sequence summary source lost exact foreground.")
                    actual=self.browser.observe(linked)
                    check()
                    if (not self.scope.current(step) or actual.revision==prior.revision or actual.frame.captured_at<=prior.frame.captured_at or
                            not _observation_same(prior,actual) or actual.ranked_results!=prior.ranked_results):
                        raise Rejected("Sequence summary source changed before output; no save authorized.")
                if kind in ("save_direct","save_notepad"):save_started=True
                result=self._run_owned(step,cancel,foreground=foreground,guard_ok=current,bind_broker=bind_broker,emit=emit,sequence_state=local)
                check()
                progress=self.scope.finish_sequence_step(permit,step,result)
                actions.extend(result.verified_actions)
                if kind=="summarize":summary_result=result
                elif kind in ("search","open_result","back"):
                    local.pop("summary_observation",None);summary_result=None
            check();self.scope.finish_reviewed_sequence(permit)
            return ControlResult(tuple(actions),f"Verified {progress} reviewed sequence steps. "+result.message,
                summary=summary_result.summary if summary_result is not None else result.summary,
                saved=result.saved,source=summary_result.source if summary_result is not None else result.source,
                choices=result.choices)
        except BaseException as exc:
            self.scope.revoke_command()
            warning=" Inspect the exact approved destination; a file may have been created. No retry/cleanup." if save_started else ""
            if isinstance(exc,Rejected) or save_started:
                detail=str(exc) if isinstance(exc,Rejected) else "Local output result unavailable."
                raise Rejected(f"CONTROL: Reviewed sequence stopped after {progress} verified steps; no later step attempted. "+detail+warning) from None
            raise

    def _run_owned(self, command, cancel, *, foreground, guard_ok, bind_broker, emit, sequence_state=None):
        """One deliberate turn; native state retained for subsequent turns.

        foreground is the existing restricted normal activation helper; the
        external worker guard is installed by the actual local controller.
        """
        # Propagate outer session deadline/correction to every native input wait.
        native_cancel = _LinkedCancellation(command.cancel,self.scope.deadline,time.monotonic)
        def guard():
            return (not self._closed and not cancel.is_set() and not native_cancel.is_set() and self.scope.current(command)
                    and guard_ok() is True)
        def check():
            if not guard():
                raise Rejected("CONTROL: Command cancelled, expired or lost its local guard.")
        def report(phase, msg):
            check()
            emit(phase, msg)
        def permit(kind, app, **fields):
            check()
            p = self.scope.authorize(command, kind, app, **fields)
            self.scope.claim(p)
            if not self.scope.permit_current(p):
                raise Rejected("CONTROL: Local permit revoked before dispatch.")
            try:
                check()
            except Rejected:
                self.scope.fail(p)
                raise
            return p
        actions = []
        def finish(p, e):
            check()
            if type(e) is ActionEvidence and e.app=="chrome" and p.kind!="launch":
                if self.browser is None or self.browser.identity.browser_engine!=self.scope.browser_engine:
                    raise Rejected("CONTROL: Exact selected browser engine changed.")
                e=replace(e,browser_engine=self.browser.identity.browser_engine)
            self.scope.finish(p, e)
            actions.append(p.kind)
        def native_foreground(target):
            check()
            # The existing normal activation helper may activate only from
            # the assistant itself. A cross-app return uses the separate
            # scoped two-window switch primitive; never steal unrelated focus.
            other=self.notepad if target.identity.app=="chrome" else self.browser if target.identity.app=="notepad" else None
            from_scoped_other=False
            if other is not None and callable(self.switch_foreground):
                try:
                    from_scoped_other=(other._require_foreground()==other.identity.hwnd)
                except Rejected:
                    pass
            if from_scoped_other:
                if self.switch_foreground(other,target,native_cancel,guard) is not True:
                    raise Rejected("CONTROL: Windows refused the exact scoped app switch. No input sent.")
            else:
                foreground(target, native_cancel)
            check()
            if target._window()!=target.identity.hwnd or target._require_foreground()!=target.identity.hwnd:
                raise Rejected("CONTROL: Exact native target identity or verified foreground changed.")
        def launch(app):
            p = permit("launch", app)
            target = None
            try:
                app_label=("Microsoft Edge" if self.scope.browser_engine=="edge" else "Google Chrome") if app=="chrome" else "Notepad"
                report("acting", "Opening an explicitly granted new " + app_label + " window.")
                if app == "chrome":
                    from .public_browser import PublicBrowserScope, launch_public_browser
                    target = launch_public_browser(PublicBrowserScope(tuple(self.scope.approved_hosts),
                        max_actions=self.scope.max_actions, ttl_seconds=300,browser_engine=self.scope.browser_engine), native_cancel)
                    if target.identity.browser_engine!=self.scope.browser_engine:
                        raise Rejected("CONTROL: Launched browser does not match the explicitly selected engine.")
                    native_foreground(target)
                    actual = target.observe(native_cancel)
                    if actual.url != "about:blank":
                        raise Rejected("CONTROL: Launched browser is not a verified fresh blank window.")
                    finish(p, ActionEvidence("launch", app, _identity_key(target.identity),
                                               True, url=actual.url, blank=True,browser_engine=target.identity.browser_engine))
                    self.browser = target
                elif app == "notepad":
                    from .desktop_native import DesktopTarget, launch_fresh_app
                    target = DesktopTarget(launch_fresh_app("notepad", cancel=native_cancel))
                    native_foreground(target)
                    frame = target.capture()
                    if frame.verified_text or frame.saved_path or frame.identity != target.identity:
                        raise Rejected("CONTROL: Launched editor is not verified blank.")
                    finish(p, ActionEvidence("launch", app, _identity_key(target.identity), True,
                                              text="", blank=True))
                    self.notepad = target
                else:
                    raise Rejected("CONTROL: No independent native launch adapter for this app.")
                target = None
            except Exception:
                self.scope.fail(p)
                raise
            finally:
                if target is not None:
                    target.close()

        def browser_observation(*, activate=True):
            if self.browser is None:
                return None
            if self.browser.identity.browser_engine!=self.scope.browser_engine:
                raise Rejected("CONTROL: Exact selected browser engine changed.")
            if activate:
                native_foreground(self.browser)
            else:
                check()
                if self.browser._require_foreground()!=self.browser.identity.hwnd:
                    raise Rejected("CONTROL: Focus the exact authorized browser before reading. No focus was changed.")
            actual = self.browser.observe(native_cancel)
            check()
            if actual.frame.identity != self.browser.identity or actual.url != self.scope.current_browser_url:
                raise Rejected("CONTROL: Current browser location changed outside the approved task. Start a fresh session.")
            return actual

        def direct_summary_save():
            # Deliberate scope plus exact local leaf; never send retained text
            # or filename to a model, launch an editor, or substitute lanes.
            text=self.scope.summary_text
            destination=self.scope.save_command_path(command)
            leaf=command.output_name
            if self.direct_output is None or not destination or not leaf or not _text_digest(text):
                raise Rejected("CONTROL: Exact local direct-summary grant is unavailable.")
            check()
            self.direct_output.check()
            pending=permit("direct_save","workspace",value=text,url=destination,target_verified=True,
                           workspace_identity=self.direct_output.identity_key)
            native_started=False;native_returned=False
            try:
                report("acting","Creating one new plain-text summary directly in the selected folder. No editor will open.")
                check()
                native_started=True
                evidence=self.direct_output.create(leaf,text,native_cancel,
                    guard_ok=lambda:guard() and self.scope.permit_current(pending))
                native_returned=True
                check()
                finish(pending,DirectSaveEvidence(self.direct_output.identity_key,evidence))
                return ControlResult(tuple(actions),"Saved verified new text file directly: "+leaf+". Exact file bytes verified; Notepad was not opened.",saved=True)
            except Exception as exc:
                self.scope.fail(pending)
                if native_returned or (native_started and not isinstance(exc,Rejected)):
                    raise Rejected("CONTROL: Direct file operation did not yield a current verified receipt. Inspect the selected folder; a file may have been created. No retry or cleanup.") from None
                raise

        def save_summary():
            text = self.scope.summary_text
            digest = _text_digest(text)
            destination=self.scope.save_command_path(command)
            if not digest or not destination or self.output_parents is None:
                raise Rejected("CONTROL: No verified source-bound local summary or exact new output path.")
            selected = _selected_path(destination)
            if os.path.lexists(selected) or _parent_snapshot(selected) != self.output_parents:
                raise Rejected("CONTROL: Output path already exists or its selected directory changed.")
            if self.notepad is None:
                launch("notepad")
            target = self.notepad
            native_foreground(target)
            # The output-path grant never comes from the model: only the local
            # exact user-selected path can reach the existing Notepad broker.
            initial = target.capture()
            if initial.verified_text or initial.saved_path:
                raise Rejected("CONTROL: New editor is no longer blank. No overwrite.")
            auth = TaskAuthorization(target.identity, "notepad_draft", draft_text=text,
                                     save_path=destination, max_actions=2, ttl_seconds=120)
            broker = DesktopBroker(auth, target,outer_cancel=command.cancel,outer_deadline=self.scope.deadline)
            if bind_broker(broker) is not True:
                broker.stop()
                raise Rejected("CONTROL: Native editor lane was revoked.")
            pending = None
            retain_verified_editor=False
            try:
                frame = broker.observe()
                check()
                pending = permit("draft", "notepad", value=text, target_verified=True)
                report("acting", "Writing the locally retained model summary in verified fresh Notepad.")
                action = DesktopAction("replace_text", "notepad_edit", text)
                check()
                if not self.scope.permit_current(pending):
                    raise Rejected("CONTROL: Draft permit revoked.")
                receipt = broker.step(action, frame)
                check()
                if (type(receipt) is not DesktopReceipt or receipt.action != action
                        or receipt.completed or receipt.frame.identity != target.identity
                        or _normalize_newlines(receipt.frame.verified_text) != _normalize_newlines(text)
                        or receipt.frame.saved_path):
                    raise Rejected("CONTROL: Actual Notepad draft did not verify.")
                finish(pending, ActionEvidence("draft", "notepad", _identity_key(target.identity),
                                              True, text=receipt.frame.verified_text, sha256=digest))
                pending = None
                if os.path.lexists(selected) or _parent_snapshot(selected) != self.output_parents:
                    raise Rejected("CONTROL: Selected new output path changed; no Save As permitted.")
                pending = permit("save", "notepad", value=text, url=destination, target_verified=True)
                report("acting", "Verified actual draft. Saving to the explicitly granted new path.")
                check()
                action = DesktopAction("save_as", "notepad_save")
                if not self.scope.permit_current(pending):
                    raise Rejected("CONTROL: Save permit revoked.")
                result = broker.step(action, receipt.frame)
                check()
                if (type(result) is not DesktopReceipt or result.action != action or not result.completed
                        or not broker.completed or result.frame.identity != target.identity
                        or not _same_path(result.frame.saved_path, destination)
                        or result.frame.saved_sha256 not in _draft_hashes(text)
                        or _normalize_newlines(result.frame.verified_text) != _normalize_newlines(text)
                        or _parent_snapshot(selected) != self.output_parents):
                    raise Rejected("CONTROL: Actual new-file Save As verification failed; inspect without retry.")
                # Separate final independent file readback, not a model
                # answer or a reported GUI success. Exact UTF-8 draft with
                # native LF/CRLF convention must match the actual bytes.
                canonical=_normalize_newlines(text)
                expected={sha256(raw).hexdigest():raw for raw in (
                    canonical.encode("utf-8"),canonical.replace("\n","\r\n").encode("utf-8"))}
                raw=expected.get(result.frame.saved_sha256)
                if raw is None:
                    raise Rejected("CONTROL: Unknown native file byte convention; no completion claim.")
                actual_hash,_=_verify_saved_bytes(selected,raw,self.output_parents)
                check()
                if actual_hash!=result.frame.saved_sha256:
                    raise Rejected("CONTROL: Independent new-file bytes differ; no completion claim.")
                finish(pending, ActionEvidence("save", "notepad", _identity_key(target.identity),
                    True, text=result.frame.verified_text, sha256=actual_hash, path=result.frame.saved_path))
                pending = None
                retain_verified_editor=True
                return ControlResult(tuple(actions),
                    "Saved verified new Notepad document: "+selected.name+". Exact file bytes verified.", saved=True)
            finally:
                if pending is not None:
                    self.scope.fail(pending)
                broker.stop()
                # Retain only this independently verified saved editor's
                # exact identity for a later locally authorized focus switch.
                # The native broker is stopped and the scope save capability
                # consumed; no further draft/save rights survive.
                if not retain_verified_editor:
                    target.close()
                    self.notepad = None

        def read_only_turn():
            # No launch/focus/click/search/save authority in this lane. Local
            # observation only of the already consented, foreground exact app.
            check()
            if not self.scope.allow_provider_frames:
                raise Rejected("CONTROL: No selected public frame sharing consent.")
            actual=browser_observation(activate=False)
            if actual is None:
                raise Rejected("CONTROL: No authorized current public page. Open an explicitly granted browser first.")
            if actual.url=="about:blank":
                return ControlResult((),"Observed isolated blank browser. No public page to explain.",summary="The authorized isolated browser is blank.",source="Selected app")
            from .control_screen import prepare_control_screen
            def frame_guard():
                try:
                    return (guard() and self.browser.identity==actual.frame.identity
                            and self.browser._require_foreground()==actual.frame.identity.hwnd)
                except Rejected:
                    return False
            screen=prepare_control_screen(actual,identity=self.browser.identity,approved_hosts=self.scope.approved_hosts,
                                          allow_provider_frames=True,guard_ok=frame_guard)
            p=permit("summarize","chrome",target_verified=True)
            try:
                report("thinking","Explaining the authorized visible page; no desktop input.")
                context={"read_only_screen":True,"current_public_page":screen.context}
                offered=("summarize","done","stop")
                proposal=self.planner(command.transcript,context,allowed_kinds=offered,
                    screen_parts=({"inlineData":{"mimeType":"image/png","data":screen.image_b64}},),
                    guard_ok=lambda:guard() and self.scope.permit_current(p),remote_consent=True,
                    pre_send=lambda:screen.check_delivery(frame_guard))
                check()
                if type(proposal) is not ControlProposal or proposal.kind not in offered:
                    raise Rejected("CONTROL: Read-only turn rejected a non-explanation proposal. No input.")
                if proposal.kind!="summarize":
                    self.scope.fail(p)
                    return ControlResult((),"No reliable visible-screen explanation produced; no input.")
                if sequence_state is not None:
                    for _ in range(21):
                        check()
                        if time.monotonic()>actual.frame.captured_at:break
                        if native_cancel.wait(.005):raise Rejected("Sequence summary cancelled before current observation.")
                    else:raise Rejected("Could not obtain a genuinely later sequence summary capture.")
                current=browser_observation(activate=False)
                if (not _observation_same(actual,current) or (sequence_state is not None and
                        (actual.revision==current.revision or current.frame.captured_at<=actual.frame.captured_at or
                         current.ranked_results!=actual.ranked_results))):
                    raise Rejected("CONTROL: Visible source changed before explanation acceptance.")
                digest=_text_digest(proposal.argument)
                if not digest:
                    raise Rejected("CONTROL: Invalid model screen explanation.")
                finish(p,ActionEvidence("summarize","chrome",_identity_key(self.browser.identity),True,
                                        text=proposal.argument,sha256=digest,source_url=current.url))
                if sequence_state is not None:sequence_state["summary_observation"]=current
                return ControlResult(tuple(actions),"Read-only model explanation of the verified visible page. No desktop input.",
                                     summary=proposal.argument,source=urlsplit(current.url).hostname)
            except Exception:
                self.scope.fail(p)
                raise

        def back_turn():
            # Revisit the exact immediately previous independently verified
            # public address from this local grant. No model or native browser
            # history decides the destination, and no foreground switch.
            from .control_session import BackEvidence
            destination=self.scope.back_destination(command)
            actual=browser_observation(activate=False)
            if actual is None or not destination:
                raise Rejected("CONTROL: No previous verified public page in this exact session.")
            evidence=BackEvidence(_identity_key(self.browser.identity),actual.revision,
                                  actual.url,actual.frame.captured_at)
            p=permit("back","chrome",url=destination,evidence=evidence,target_verified=True)
            try:
                report("acting","Returning to the exact previous verified public page.")
                result=self.browser.return_to_previous(destination,actual,native_cancel,
                    guard_ok=lambda:guard() and self.scope.permit_current(p))
                check()
                if result.url!=destination or result.frame.identity!=self.browser.identity:
                    raise Rejected("CONTROL: Exact previous URL did not verify; no retry.")
                finish(p,ActionEvidence("back","chrome",_identity_key(self.browser.identity),True,
                                        url=result.url,source_url=actual.url))
                return ControlResult(tuple(actions),"Exact previous verified public page revisited. Native URL independently verified.")
            except Exception:
                self.scope.fail(p)
                raise

        def ordinal_turn():
            # Only independently observed native organic card grouping may
            # authorize an exact addressed ordinal. Generic links, geometric
            # order and model guesses never confer rank authority.
            check()
            actual=browser_observation(activate=False)
            if actual is None or actual.url=="about:blank":
                self.scope.reserve_disambiguation(command)
                return ControlResult((),"No current authorized public result to disambiguate. No link opened.")
            rank=getattr(command,"requested_rank",None)
            if rank is not None and not command.reference_only:
                member=self.browser.rank_evidence(actual,rank)
                if member is not None:
                    from .control_session import OrganicRankEvidence, OrganicResult
                    groups=tuple(OrganicResult(card.ordinal,card.group_id,card.link_id,card.title,card.url)
                                 for card in actual.ranked_results)
                    if not 1<=rank<=len(groups) or groups[rank-1] != OrganicResult(
                            member.ordinal,member.group_id,member.link_id,member.title,member.url):
                        raise Rejected("CONTROL: Exact current native organic group changed; no result opened.")
                    host=urlsplit(member.url).hostname
                    if host not in self.scope.approved_hosts:
                        self.scope.reserve_disambiguation(command)
                        return ControlResult((),"Organic result rank verified, but the exact destination host "+str(host)+
                            " is outside this grant. End control and explicitly authorize that host; no link opened.",
                            source=urlsplit(actual.url).hostname,choices=(member.title,))
                    evidence=OrganicRankEvidence(_identity_key(self.browser.identity),actual.revision,
                        actual.url,actual.frame.captured_at,groups)
                    p=permit("open_link","chrome",url=member.url,title=member.title,ordinal=rank,
                             evidence=evidence,target_verified=True)
                    try:
                        report("acting","Opening the exact independently identified organic result.")
                        result=self.browser.open_ranked_link(rank,member.group_id,member.link_id,actual,native_cancel,
                            guard_ok=lambda:guard() and self.scope.permit_current(p))
                        check()
                        if result.url!=member.url or result.frame.identity!=self.browser.identity:
                            raise Rejected("CONTROL: Exact organic destination did not verify; no retry.")
                        finish(p,ActionEvidence("open_link","chrome",_identity_key(self.browser.identity),True,
                                              url=result.url,source_url=actual.url))
                        return ControlResult(tuple(actions),"Opened organic result "+str(rank)+
                            " after native group and exact destination verification.")
                    except Exception:
                        self.scope.fail(p)
                        raise
            # No native positive rank evidence; offer exact local titles only.
            self.scope.reserve_disambiguation(command)
            from .public_browser import visible_title_choices
            choices=visible_title_choices(actual,self.scope.approved_hosts)
            check()
            if (choices.identity!=actual.frame.identity or choices.revision!=actual.revision
                    or choices.source_url!=actual.url):
                raise Rejected("CONTROL: Visible title evidence changed. No link opened.")
            if not choices.titles:
                return ControlResult((),"No safe unique visible approved titles. No link opened.")
            message=("Visual reference is not independently grounded. Open Result and deliberately speak an exact current visible title; no link opened." if command.reference_only else "Search result rank is unverified. Open Result and deliberately speak an exact visible title; no link opened.")
            return ControlResult((),message,
                                 source=urlsplit(actual.url).hostname,choices=choices.titles)

        def direct_app_turn():
            # One exact simple addressed application intent, independent of
            # provider planning. A switch never launches a missing app.
            app=command.direct_app
            mode=command.direct_app_mode
            label=("Microsoft Edge" if self.scope.browser_engine=="edge" else "Google Chrome") if app=="chrome" else "Notepad"
            target=self.browser if app=="chrome" else self.notepad if app=="notepad" else None
            if target is None:
                if mode!="open":
                    raise Rejected("CONTROL: No exact previously authorized app window to switch to.")
                launch(app)
                return ControlResult(tuple(actions),"Verified fresh "+label+" window opened.")
            p=permit("switch",app,target_verified=True)
            try:
                report("acting","Returning to the exact already authorized "+label+" window.")
                native_foreground(target)
                if target._require_foreground()!=target.identity.hwnd:
                    raise Rejected("CONTROL: Exact requested app did not become foreground.")
                finish(p,ActionEvidence("switch",app,_identity_key(target.identity),True))
                return ControlResult(tuple(actions),"Exact authorized "+label+" window is foreground and independently verified.")
            except Exception:
                self.scope.fail(p)
                raise

        def direct_search_turn():
            # A complete directly spoken public query already has an exact
            # local intent gate. Execute the reusable search primitive without
            # a second model-planning roundtrip or sending selected app pixels.
            query=command.search_query
            if self.browser is None:
                launch("chrome")
            actual=browser_observation()
            if actual is None:
                raise Rejected("CONTROL: No exact authorized browser for public search.")
            p=permit("search","chrome",value=query,target_verified=True)
            try:
                report("acting","Performing the exact directly spoken public search.")
                result=self.browser.search(query,actual,native_cancel,
                    guard_ok=lambda:guard() and self.scope.permit_current(p))
                check()
                if result.frame.identity!=self.browser.identity:
                    raise Rejected("CONTROL: Native search target changed; no retry.")
                finish(p,ActionEvidence("search","chrome",_identity_key(self.browser.identity),True,
                                       url=result.url,query=query))
                return ControlResult(tuple(actions),"Exact public search completed; native result URL independently verified.")
            except Exception:
                self.scope.fail(p)
                raise

        def compound_turn():
            """Actual bounded observe/plan/validate/dispatch/verify public research.

            Scope independently owns topic, source count, exact search and
            result provenance, one output leaf, current turn and budgets.
            """
            from .control_session import OrganicRankEvidence, OrganicResult, BackEvidence
            from .control_screen import prepare_control_screen
            def fresh_after(previous,*,later_than=None):
                # Actual later clock tick, never synthesized capture time.
                watermark=max(previous.frame.captured_at,later_than) if later_than is not None else previous.frame.captured_at
                for _ in range(21):
                    check()
                    if time.monotonic()>watermark:break
                    if native_cancel.wait(.005):raise Rejected("CONTROL: Research observation cancelled.")
                else:raise Rejected("CONTROL: Could not establish a genuinely later research observation.")
                current=browser_observation(activate=False)
                if (current is None or current.revision==previous.revision
                        or current.frame.captured_at<=watermark
                        or not _observation_same(previous,current)
                        or current.ranked_results!=previous.ranked_results):
                    raise Rejected("CONTROL: Exact public research source changed; no action or summary accepted.")
                return current
            def stage_observation():
                # Native result/return proof must be actual new observation
                # after the current independently verified stage receipt.
                watermark=self.scope.compound_observation_not_before(command)
                if type(watermark) not in (int,float):
                    raise Rejected("CONTROL: Exact research stage observation watermark unavailable.")
                for _ in range(21):
                    check()
                    if time.monotonic()>watermark:break
                    if native_cancel.wait(.005):raise Rejected("CONTROL: Research stage observation cancelled.")
                else:raise Rejected("CONTROL: Could not establish a genuine later research stage observation.")
                actual=browser_observation(activate=False)
                if actual is None or actual.frame.captured_at<=watermark:
                    raise Rejected("CONTROL: Native research observation predates the current verified stage.")
                return actual
            def browser_guard():
                try:return (guard() and self.browser is not None and
                    self.browser._window()==self.browser.identity.hwnd and
                    self.browser._require_foreground()==self.browser.identity.hwnd)
                except (Rejected,AttributeError):return False
            # Each accepted proposal consumes a native/local budget or
            # terminates. No unbounded model recursion, retry or action queue.
            step_limit=min(15,self.scope.remaining_actions+1)
            for _ in range(step_limit):
                check()
                kinds=self.scope.compound_allowed_kinds(command)
                if type(kinds) is not tuple or not kinds:
                    raise Rejected("CONTROL: No next exact authorized research operation.")
                local=self.scope.compound_context(command)
                if type(local) is not dict:
                    raise Rejected("CONTROL: Exact research ledger unavailable.")
                visited=local.get("visited_urls",())
                context={"compound_research":True,"research_topic":command.compound_topic,
                         "browser_engine":self.scope.browser_engine,
                         "required_sources":command.compound_source_count,
                         "explicit_compare_and_recommend":command.compound_compare,
                         "subject_criteria":list(command.subject_criteria),
                         "retained_sources":local.get("retained_sources",0),
                         "remaining_actions":self.scope.remaining_actions,
                         "approved_public_hosts":list(self.scope.approved_hosts),
                         "verified_steps_this_turn":list(actions)}
                if command.subject_target_count:context["target_subject_count"]=command.subject_target_count
                if command.subject_recommendation_count is not None:context["recommendation_count"]=command.subject_recommendation_count
                if command.subject_constraints:
                    context["subject_requirements"]=[{"criterion_id":c.criterion_id,"strength":c.strength,"relation":c.relation,"value":c.value,"unit":c.unit} for c in command.subject_constraints]
                actual=None;screen=None;screen_parts=();members={}
                # Current public frame only when evidence is required to
                # choose or summarize a source; never unrelated old frames.
                if "open_link" in kinds or "summarize" in kinds:
                    actual=stage_observation()
                    if actual is None or not browser_guard():
                        raise Rejected("CONTROL: No current exact approved research page.")
                    def screen_guard():
                        return browser_guard() and self.browser.identity==actual.frame.identity
                    screen=prepare_control_screen(actual,identity=self.browser.identity,approved_hosts=self.scope.approved_hosts,
                        allow_provider_frames=self.scope.allow_provider_frames,guard_ok=screen_guard)
                    context["current_public_page"]=screen.context
                    screen_parts=({"inlineData":{"mimeType":"image/png","data":screen.image_b64}},)
                    if "open_link" in kinds:
                        for card in actual.ranked_results:
                            if urlsplit(card.url).hostname not in self.scope.approved_hosts or card.url in visited:continue
                            member=self.browser.rank_evidence(actual,card.ordinal)
                            if member==card and card.link_id not in members:members[card.link_id]=card
                        if not members:
                            raise Rejected("CONTROL: No independently verified distinct approved organic result is currently available. No guessed source or partial file.")
                        context["eligible_results"]=[{"id":x.link_id,"title":x.title,"host":urlsplit(x.url).hostname}
                                                     for x in members.values()]
                    if "summarize" in kinds and not actual.visible_text:
                        raise Rejected("CONTROL: Opened research source has no verified visible text to summarize.")
                def plan_guard():
                    # Re-evaluate exact positive public-topic grammar and
                    # current local stage/ledger immediately before egress
                    # and after the provider's proposal, not a cached permit.
                    return (guard() and self.scope.compound_context(command)==local
                            and self.scope.compound_allowed_kinds(command)==kinds)
                def presend():
                    return plan_guard() and (screen is None or screen.check_delivery(screen_guard))
                if not plan_guard():raise Rejected("CONTROL: Research topic or stage is no longer current; no provider transfer.")
                if command.compound_compare and "direct_save" in kinds:
                    # The sealed user objective already requests this exact
                    # one-file output once typed comparison is accepted.
                    # No further provider egress or model choice of file/body.
                    if self.scope.compound_output_text(command) is None:
                        raise Rejected("CONTROL: Explicit research comparison output is not current.")
                    proposal=ControlProposal("direct_save","")
                else:
                    report("thinking","Planning the next bounded research operation against the verified current state.")
                    # The independent local grant already owns the exact
                    # filename. The provider needs only public topic and typed
                    # criteria/context, never even a user-spoken output leaf.
                    public_objective="Research "+command.compound_topic
                    proposal=self.planner(public_objective,context,allowed_kinds=kinds,screen_parts=screen_parts,
                        guard_ok=plan_guard,remote_consent=True,pre_send=presend)
                if not plan_guard():raise Rejected("CONTROL: Stale research proposal discarded before native authorization.")
                if type(proposal) is not ControlProposal or proposal.kind not in kinds:
                    raise Rejected("CONTROL: Research proposal outside the current independently offered operations.")
                kind,value=proposal.kind,proposal.argument
                if kind in ("reply","done","stop"):
                    return ControlResult(tuple(actions),"Research stopped without a verified new file. "+
                        ("Model clarification: "+value if kind=="reply" else "No broader completion claimed."))
                if kind=="launch":
                    if value!=self.scope.browser_engine:raise Rejected("CONTROL: Research cannot launch another app or browser engine.")
                    launch("chrome")
                    continue
                if kind=="search":
                    if value!=command.compound_topic:raise Rejected("CONTROL: Research query must equal the exact spoken public topic.")
                    actual=stage_observation()
                    if actual is None:raise Rejected("CONTROL: No exact isolated selected browser research target.")
                    p=permit("search","chrome",value=value,target_verified=True)
                    try:
                        report("acting","Searching the exact user-spoken public research topic.")
                        result=self.browser.search(value,actual,native_cancel,guard_ok=lambda:browser_guard() and self.scope.permit_current(p))
                        check()
                        if result.frame.identity!=self.browser.identity:raise Rejected("CONTROL: Research search target changed.")
                        finish(p,ActionEvidence("search","chrome",_identity_key(self.browser.identity),True,url=result.url,query=value))
                    except Exception:self.scope.fail(p);raise
                    continue
                if kind=="open_link":
                    if value not in members or actual is None:
                        raise Rejected("CONTROL: Proposed result is not a current independently verified eligible organic group.")
                    earlier=members[value];current=fresh_after(actual)
                    member=self.browser.rank_evidence(current,earlier.ordinal)
                    if member!=earlier or member.link_id!=value:
                        raise Rejected("CONTROL: Exact proposed research result changed after planning.")
                    groups=tuple(OrganicResult(card.ordinal,card.group_id,card.link_id,card.title,card.url)
                                 for card in current.ranked_results)
                    evidence=OrganicRankEvidence(_identity_key(self.browser.identity),current.revision,
                        current.url,current.frame.captured_at,groups)
                    p=permit("open_link","chrome",url=member.url,title=member.title,ordinal=member.ordinal,
                        evidence=evidence,target_verified=True)
                    try:
                        report("acting","Opening the exact current approved organic research result chosen by the planner.")
                        result=self.browser.open_ranked_link(member.ordinal,member.group_id,member.link_id,current,native_cancel,
                            guard_ok=lambda:browser_guard() and self.scope.permit_current(p))
                        check()
                        if result.url!=member.url or result.frame.identity!=self.browser.identity:
                            raise Rejected("CONTROL: Exact research source destination did not verify.")
                        finish(p,ActionEvidence("open_link","chrome",_identity_key(self.browser.identity),True,
                            url=result.url,source_url=current.url))
                    except Exception:self.scope.fail(p);raise
                    continue
                if kind=="summarize":
                    if actual is None:raise Rejected("CONTROL: No verified visible research source.")
                    current=fresh_after(actual)
                    digest=_text_digest(value)
                    if not digest:raise Rejected("CONTROL: Invalid bounded model-generated source summary.")
                    p=permit("summarize","chrome",target_verified=True)
                    try:
                        finish(p,ActionEvidence("summarize","chrome",_identity_key(self.browser.identity),True,
                            text=value,sha256=digest,source_url=current.url))
                        if command.subject_criteria:
                            self.scope.retain_subject_evidence(command,actual,current)
                    except Exception:self.scope.fail(p);raise
                    continue
                if kind=="back":
                    if value!="":raise Rejected("CONTROL: Research return cannot include a model-chosen URL.")
                    destination=self.scope.back_destination(command)
                    actual=stage_observation()
                    if actual is None or not destination:
                        raise Rejected("CONTROL: Exact original research search page unavailable.")
                    evidence=BackEvidence(_identity_key(self.browser.identity),actual.revision,actual.url,actual.frame.captured_at)
                    p=permit("back","chrome",url=destination,evidence=evidence,target_verified=True)
                    try:
                        report("acting","Returning to the exact verified research search page.")
                        result=self.browser.return_to_previous(destination,actual,native_cancel,
                            guard_ok=lambda:browser_guard() and self.scope.permit_current(p))
                        check()
                        if result.url!=destination or result.frame.identity!=self.browser.identity:
                            raise Rejected("CONTROL: Exact research search-page return not verified.")
                        finish(p,ActionEvidence("back","chrome",_identity_key(self.browser.identity),True,
                            url=result.url,source_url=actual.url))
                    except Exception:self.scope.fail(p);raise
                    continue
                if kind=="compare":
                    if value!="" or not command.compound_compare:
                        raise Rejected("CONTROL: Model cannot expand research comparison authority.")
                    before=stage_observation()
                    if command.subject_criteria:
                        request=self.scope.reserve_subject_comparison(command,observation=before)
                        def subject_guard():return browser_guard() and self.scope.subject_comparison_current(command,request)
                        if not subject_guard():raise Rejected("CONTROL: Subject comparison revoked before visible text transfer.")
                        report("thinking","Comparing actual candidate subjects by the explicitly reviewed criteria; quoted visible evidence only.")
                        result=self.subject_comparator(request,remote_consent=True,guard_ok=subject_guard)
                        if type(result) is not SubjectComparisonResult or not subject_guard():raise Rejected("CONTROL: Invalid/revoked subject comparison.")
                        watermark=self.scope.subject_comparison_watermark(command,request)
                        if type(watermark) not in (int,float):raise Rejected("CONTROL: Exact subject comparison watermark unavailable.")
                        after=fresh_after(before,later_than=watermark)
                        if not subject_guard() or self.scope.finish_subject_comparison(command,request,before,after,result) is not True:
                            raise Rejected("CONTROL: Exact subject evidence or comparison failed independent recheck.")
                        actions.append("compare")
                        continue
                    from .control_session import ResearchComparisonRequest,ResearchComparisonResult
                    request=self.scope.reserve_compound_comparison(command,observation=before)
                    if type(request) is not ResearchComparisonRequest:
                        raise Rejected("CONTROL: Exact one-use retained research comparison request unavailable.")
                    def comparison_guard():
                        return browser_guard() and self.scope.compound_comparison_current(command,request)
                    if not comparison_guard():raise Rejected("CONTROL: Research comparison revoked before text transfer.")
                    report("thinking","Comparing explicitly permitted retained public source texts and recommending among those source IDs only.")
                    result=self.research_comparator(request,remote_consent=True,guard_ok=comparison_guard)
                    if type(result) is not ResearchComparisonResult or not comparison_guard():
                        raise Rejected("CONTROL: Research comparison result invalid or revoked.")
                    after=fresh_after(before,later_than=request.reserved_at)
                    if not comparison_guard() or self.scope.finish_compound_comparison(command,request,before,after,result) is not True:
                        raise Rejected("CONTROL: Research comparison ledger or current source failed independent recheck.")
                    actions.append("compare")
                    continue
                if kind=="direct_save":
                    if value!="":raise Rejected("CONTROL: Model cannot choose research filename or document body.")
                    text=self.scope.compound_output_text(command)
                    count_status=self.scope.subject_count_status(command) if command.subject_criteria else None
                    if command.subject_criteria and count_status is None:
                        raise Rejected("CONTROL: Exact independently accepted subject count unavailable.")
                    count_message=""
                    if count_status is not None and count_status.requested_count:
                        count_message=(f"{len(count_status.qualified_ids)} distinct names qualified under independently checked reviewed mandatory predicates "
                            f"from {count_status.visible_source_count} retained visible sources. Requested {count_status.requested_count}; shortfall {count_status.shortfall}. ")
                        if count_status.shortfall:count_message+="Target not met; no additional browsing was authorized and no overall recommendation is claimed. "
                    destination=self.scope.save_command_path(command);leaf=command.output_name
                    if self.direct_output is None or not text or not destination or not leaf:
                        raise Rejected("CONTROL: Required independently retained research sources or exact file grant incomplete.")
                    self.direct_output.check()
                    before=stage_observation()
                    if before is None or not browser_guard():raise Rejected("CONTROL: Current verified research source unavailable before save.")
                    p=permit("direct_save","workspace",value=text,url=destination,target_verified=True,
                        workspace_identity=self.direct_output.identity_key)
                    native_started=False
                    try:
                        report("acting","Creating one exact new source-labelled research file; no editor or additional provider call.")
                        native_started=True
                        evidence=self.direct_output.create(leaf,text,native_cancel,
                            guard_ok=lambda:browser_guard() and self.scope.permit_current(p))
                        check()
                        fresh_after(before)
                        finish(p,DirectSaveEvidence(self.direct_output.identity_key,evidence))
                        return ControlResult(tuple(actions),"Verified new research file saved: "+leaf+
                            ". "+str(command.compound_source_count)+" distinct approved public source snapshots, exact UTF-8 bytes verified. "+
                            (count_message+"Includes criteria-based subject evidence, model inference and recommendation or stated uncertainty. " if command.subject_criteria else
                             "Includes the explicitly requested model comparison and source recommendation or stated uncertainty. " if command.compound_compare else "")+
                            "Model-generated analysis and summaries are not independently verified facts.",saved=True)
                    except Exception:
                        self.scope.fail(p)
                        if native_started:
                            raise Rejected("CONTROL: Research file may have been created but a current exact receipt did not verify. Inspect the selected folder; no retry or cleanup.") from None
                        raise
                raise Rejected("CONTROL: Unsupported research proposal.")
            raise Rejected("CONTROL: Bounded research proposal budget exhausted. No verified new file.")

        seen = set()
        try:
            if getattr(command,"compound_research",False):
                return compound_turn()
            if getattr(command,"direct_app",None) is not None:
                return direct_app_turn()
            if command.search_query is not None:
                return direct_search_turn()
            if getattr(command,"direct_file_save",False):
                return direct_summary_save()
            if getattr(command,"summary_save",False) or getattr(command,"output_name",None) is not None:
                # Exact addressed summary save is local. The user-selected
                # path and retained verified summary never require a second
                # model interpretation or a model-chosen destination.
                return save_summary()
            if getattr(command,"back_only",False):
                return back_turn()
            if command.ordinal_only or command.reference_only:
                return ordinal_turn()
            if command.read_only:
                return read_only_turn()
            for _ in range(6):
                check()
                actual = browser_observation()
                external_app=lambda name:self.scope.browser_engine if name=="chrome" else name
                context = {"approved_apps": [external_app(name) for name in self.scope.approved_apps],
                           "browser_engine":self.scope.browser_engine,
                           "approved_public_hosts": list(self.scope.approved_hosts),
                           "opened_apps": [external_app(name) for name,target in (("chrome",self.browser),("notepad",self.notepad)) if target is not None],
                           "new_file_path_granted": bool(self.output_path),
                           "prior_local_page_summary_available": self.scope.summary_text is not None,
                           "remaining_actions": self.scope.remaining_actions,
                           "direct_search_query":command.search_query,
                           "verified_receipts": [{"kind": x.kind, "app": external_app(x.app)} for x in self.scope.receipts],
                           "verified_steps_this_turn": list(actions)}
                kinds = ["reply","done","stop"]
                if any(name not in context["opened_apps"] for name in context["approved_apps"]):
                    kinds.append("launch")
                screen = None
                screen_parts = ()
                def screen_guard():
                    if not guard() or self.browser is None or actual is None:
                        return False
                    try:
                        return self.browser.identity==actual.frame.identity and self.browser._require_foreground()==actual.frame.identity.hwnd
                    except Rejected:
                        return False
                if actual is not None:
                    # No image, visible screen text or link metadata may reach
                    # any provider without separate prior explicit consent.
                    if self.scope.allow_provider_frames:
                        from .control_screen import prepare_control_screen
                        screen = prepare_control_screen(actual, identity=self.browser.identity,
                            approved_hosts=self.scope.approved_hosts,
                            allow_provider_frames=True, guard_ok=screen_guard)
                        context["current_public_page"] = screen.context
                        screen_parts = ({"inlineData":{"mimeType":"image/png","data":screen.image_b64}},)
                        kinds.append("search")
                        if any(link.allowed for link in actual.links):
                            kinds.append("open_link")
                        if actual.visible_text:
                            kinds.append("summarize")
                if self.output_path and self.scope.summary_text and "notepad" in self.scope.approved_apps:
                    kinds.append("save_summary")
                report("thinking", "Planning against current scoped state and verified prior steps.")
                def presend():
                    if not guard():
                        return False
                    if screen is not None:
                        return screen.check_delivery(screen_guard)
                    return True
                proposal = self.planner(command.transcript, context, allowed_kinds=tuple(kinds),
                    screen_parts=screen_parts, guard_ok=guard, remote_consent=True, pre_send=presend)
                check()
                if type(proposal) is not ControlProposal or proposal.kind not in kinds:
                    raise Rejected("CONTROL: Invalid proposal; no action.")
                step = (proposal.kind, proposal.argument)
                if step in seen:
                    raise Rejected("CONTROL: Repeated same proposed operation; no duplicate input.")
                seen.add(step)
                if proposal.kind in {"done", "stop"}:
                    return ControlResult(tuple(actions), ("Verified local steps: "+", ".join(actions)
                        if actions else "No native action executed.") + ". No broader completion claimed.")
                if proposal.kind == "reply":
                    # This is untrusted model-generated conversational advice,
                    # never a verified action receipt or an authority source.
                    return ControlResult(tuple(actions), ("Verified local steps: "+", ".join(actions)+". " if actions else "")
                                         + "Model reply (not native verification): "+proposal.argument)
                if proposal.kind == "launch":
                    if proposal.argument not in context["approved_apps"]:
                        raise Rejected("CONTROL: App or browser engine outside local grant.")
                    launch("chrome" if proposal.argument==self.scope.browser_engine else proposal.argument)
                    if proposal.argument=="notepad":
                        return ControlResult(tuple(actions),"Verified new blank Notepad window opened.")
                    continue
                if proposal.kind == "save_summary":
                    return save_summary()
                if actual is None or screen is None:
                    raise Rejected("CONTROL: No current consented actual browser observation.")
                # Reobserve between provider proposal and native work. Do not
                # reuse stale pixels/link IDs following screen or user change.
                if proposal.kind == "search":
                    p = permit("search", "chrome", value=proposal.argument, target_verified=True)
                    try:
                        report("acting", "Performing the exact approved public search.")
                        result = self.browser.search(proposal.argument, actual, native_cancel, guard_ok=lambda:guard() and self.scope.permit_current(p))
                        check()
                        finish(p, ActionEvidence("search","chrome",_identity_key(self.browser.identity),
                                                  True,url=result.url,query=proposal.argument))
                    except Exception:
                        self.scope.fail(p)
                        raise
                    continue
                if proposal.kind == "open_link":
                    choices=[(i,x) for i,x in enumerate(actual.links,1) if x.id==proposal.argument]
                    if len(choices)!=1 or not choices[0][1].allowed:
                        raise Rejected("CONTROL: Link is not a unique current approved visible public destination.")
                    ordinal,link=choices[0]
                    from .public_browser import is_unique_safe_visible_title
                    if not is_unique_safe_visible_title(actual,self.scope.approved_hosts,link.label):
                        raise Rejected("CONTROL: Exact current title is ambiguous or unsafe. No link opened.")
                    evidence=VisibleLink(_identity_key(self.browser.identity),actual.revision,
                        actual.url,actual.frame.captured_at,ordinal,link.label,link.url)
                    p=permit("open_link","chrome",url=link.url,title=link.label,ordinal=ordinal,
                             evidence=evidence,target_verified=True)
                    try:
                        report("acting","Opening the observed approved public result.")
                        result=self.browser.open_link(link.id,actual,native_cancel,guard_ok=lambda:guard() and self.scope.permit_current(p))
                        check()
                        finish(p,ActionEvidence("open_link","chrome",_identity_key(self.browser.identity),
                                              True,url=result.url,source_url=actual.url))
                    except Exception:
                        self.scope.fail(p)
                        raise
                    continue
                if proposal.kind == "summarize":
                    p=permit("summarize","chrome",target_verified=True)
                    try:
                        current=browser_observation()
                        if not _observation_same(actual,current):
                            raise Rejected("CONTROL: Visible source changed before summary acceptance.")
                        digest=_text_digest(proposal.argument)
                        if not digest:
                            raise Rejected("CONTROL: Invalid model-generated page summary.")
                        finish(p,ActionEvidence("summarize","chrome",_identity_key(self.browser.identity),
                                              True,text=proposal.argument,sha256=digest,source_url=current.url))
                    except Exception:
                        self.scope.fail(p)
                        raise
                    return ControlResult(tuple(actions), "Model summary of the verified visible page (factual accuracy not independently verified). Open Result.",
                                         summary=proposal.argument,source=urlsplit(current.url).hostname)
            raise Rejected("CONTROL: Bounded per-turn plan exhausted. No additional native actions.")
        except BaseException:
            self.scope.revoke_command()
            raise
