"""Connected guarded multi-turn public-browser / new-document execution lane.

The persistent object retains only the exact isolated locally launched apps,
the scope's bounded verified receipt history and its local page-derived summary.
Every deliberate finalized command creates a fresh cancellable local epoch.
Model steps are proposals; no native call is made until the independent grant
has issued and consumed an operation-specific permit.
"""
from dataclasses import dataclass, replace
import time
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .control_planner import ControlProposal, plan_control_step
from .control_session import ControlSession, ActionEvidence, VisibleLink, _text_digest
from .desktop_broker import _LinkedCancellation, DesktopAction, DesktopBroker, DesktopReceipt, TaskAuthorization, _same_path, _draft_hashes, _normalize_newlines
from .document_workflow import _selected_path, _parent_snapshot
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
                 planner=plan_control_step):
        if type(scope) is not ControlSession:
            raise Rejected("CONTROL: Actual local session grant required.")
        self.scope = scope
        self.output_path = output_path
        self.output_parents = output_parents
        self.planner = planner
        self.browser = None
        self.notepad = None
        self._closed = False
        self._native_lane=threading.Lock()

    def close(self):
        # Only called after the action worker exits. No automatic deletion or
        # termination of any external application, including an isolated one.
        self._closed = True
        self.scope.close()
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
            result = self._run_owned(command,cancel,foreground=foreground,guard_ok=guard_ok,bind_broker=bind_broker,emit=emit)
            if self.scope.current(command):
                offer=self.scope.end_addressed_turn(command,offer_reply=bool(result.verified_actions))
                if offer is not None:
                    result=replace(result,reply_offer=offer)
            return result
        finally:
            if self.scope.current(command):
                self.scope.revoke_command()
            self._native_lane.release()

    def _run_owned(self, command, cancel, *, foreground, guard_ok, bind_broker, emit):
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
            self.scope.finish(p, e)
            actions.append(p.kind)
        def native_foreground(target):
            check()
            foreground(target, native_cancel)
            check()
            if target._window() != target.identity.hwnd:
                raise Rejected("CONTROL: Exact native target identity changed.")
        def launch(app):
            p = permit("launch", app)
            target = None
            try:
                report("acting", "Opening an explicitly granted new " + app + " window.")
                if app == "chrome":
                    from .public_browser import PublicBrowserScope, launch_public_browser
                    target = launch_public_browser(PublicBrowserScope(tuple(self.scope.approved_hosts),
                        max_actions=self.scope.max_actions, ttl_seconds=300), native_cancel)
                    native_foreground(target)
                    actual = target.observe(native_cancel)
                    if actual.url != "about:blank":
                        raise Rejected("CONTROL: Launched browser is not a verified fresh blank window.")
                    finish(p, ActionEvidence("launch", app, _identity_key(target.identity),
                                               True, url=actual.url, blank=True))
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

        def save_summary():
            text = self.scope.summary_text
            digest = _text_digest(text)
            if not digest or not self.output_path or self.output_parents is None:
                raise Rejected("CONTROL: No verified source-bound local summary or exact new output path.")
            selected = _selected_path(self.output_path)
            if selected.exists() or _parent_snapshot(selected) != self.output_parents:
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
                                     save_path=self.output_path, max_actions=2, ttl_seconds=120)
            broker = DesktopBroker(auth, target,outer_cancel=command.cancel,outer_deadline=self.scope.deadline)
            if bind_broker(broker) is not True:
                broker.stop()
                raise Rejected("CONTROL: Native editor lane was revoked.")
            pending = None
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
                if selected.exists() or _parent_snapshot(selected) != self.output_parents:
                    raise Rejected("CONTROL: Selected new output path changed; no Save As permitted.")
                pending = permit("save", "notepad", value=text, url=self.output_path, target_verified=True)
                report("acting", "Verified actual draft. Saving to the explicitly granted new path.")
                check()
                action = DesktopAction("save_as", "notepad_save")
                if not self.scope.permit_current(pending):
                    raise Rejected("CONTROL: Save permit revoked.")
                result = broker.step(action, receipt.frame)
                check()
                if (type(result) is not DesktopReceipt or result.action != action or not result.completed
                        or not broker.completed or result.frame.identity != target.identity
                        or not _same_path(result.frame.saved_path, self.output_path)
                        or result.frame.saved_sha256 not in _draft_hashes(text)
                        or _normalize_newlines(result.frame.verified_text) != _normalize_newlines(text)
                        or _parent_snapshot(selected) != self.output_parents):
                    raise Rejected("CONTROL: Actual new-file Save As verification failed; inspect without retry.")
                finish(pending, ActionEvidence("save", "notepad", _identity_key(target.identity),
                    True, text=result.frame.verified_text, sha256=result.frame.saved_sha256, path=result.frame.saved_path))
                pending = None
                return ControlResult(tuple(actions),
                    "Actual new Notepad document saved; native readback and exact file hash verified.", saved=True)
            finally:
                if pending is not None:
                    self.scope.fail(pending)
                broker.stop()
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
                current=browser_observation(activate=False)
                if not _observation_same(actual,current):
                    raise Rejected("CONTROL: Visible source changed before explanation acceptance.")
                digest=_text_digest(proposal.argument)
                if not digest:
                    raise Rejected("CONTROL: Invalid model screen explanation.")
                finish(p,ActionEvidence("summarize","chrome",_identity_key(self.browser.identity),True,
                                        text=proposal.argument,sha256=digest,source_url=current.url))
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
            # A generic geometric link list cannot prove search-result rank.
            # Never consult a model for an ordinal guess, and do not turn this
            # local display list into any later grant or cached selection.
            check()
            self.scope.reserve_disambiguation(command)
            actual=browser_observation(activate=False)
            if actual is None or actual.url=="about:blank":
                return ControlResult((),"No current authorized public result to disambiguate. No link opened.")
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

        seen = set()
        try:
            if getattr(command,"back_only",False):
                return back_turn()
            if command.ordinal_only or command.reference_only:
                return ordinal_turn()
            if command.read_only:
                return read_only_turn()
            for _ in range(6):
                check()
                actual = browser_observation()
                context = {"approved_apps": list(self.scope.approved_apps),
                           "approved_public_hosts": list(self.scope.approved_hosts),
                           "opened_apps": [name for name,target in (("chrome",self.browser),("notepad",self.notepad)) if target is not None],
                           "new_file_path_granted": bool(self.output_path),
                           "prior_local_page_summary_available": self.scope.summary_text is not None,
                           "remaining_actions": self.scope.remaining_actions,
                           "direct_search_query":command.search_query,
                           "verified_receipts": [{"kind": x.kind, "app": x.app} for x in self.scope.receipts],
                           "verified_steps_this_turn": list(actions)}
                kinds = ["reply","done","stop"]
                if any(name not in context["opened_apps"] for name in self.scope.approved_apps):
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
                    if proposal.argument not in self.scope.approved_apps:
                        raise Rejected("CONTROL: App outside local grant.")
                    launch(proposal.argument)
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
