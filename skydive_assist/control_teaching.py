"""One-use, local ring-only teaching offer for exact reviewed selected app.

The owning UI must show the local Result control preview and obtain an explicit
button gesture. No model/voice response can display a ring by itself. No
provider transfer, input operation, window activation, or arbitrary geometry.
"""
from dataclasses import dataclass, field
import threading
import time

from . import desktop_native as native
from .control_session import ControlCommand, ControlSession
from .semantic_window import SemanticWindowTarget, SemanticFrame, SemanticControl
from .semantic_guidance import SemanticExplanation, MAX_AGE
from .semantic_guide import SemanticGuide, _guide_point
from .session import Rejected

_OFFER_SECONDS=18.0
_REFOCUS_SECONDS=3.0
_VISIBLE_SECONDS=4.0
_LOCAL_LABEL="Selected control."


@dataclass(frozen=True)
class ControlTeachingOffer:
    """Local sealed evidence; its one-shot latch is never sent to a provider."""
    scope: ControlSession = field(repr=False,compare=False)
    command: ControlCommand = field(repr=False,compare=False)
    frame: SemanticFrame = field(repr=False)
    explanation: SemanticExplanation = field(repr=False)
    epoch: int
    expires_at: float
    _claim: threading.Lock = field(default_factory=threading.Lock,repr=False,compare=False)

    @property
    def control(self):
        matches=[c for c in self.frame.controls if type(c) is SemanticControl and c.id==self.explanation.control_id]
        if len(matches)!=1:
            raise Rejected("The exact reviewed teaching control is unavailable.")
        return matches[0]


def _current(scope,command):
    return (type(scope) is ControlSession and scope.selected_structural and scope.allow_provider_frames
            and type(command) is ControlCommand and command.read_only is True and command.teaching_only is True
            and scope.current(command))


def make_teaching_offer(scope:ControlSession,command:ControlCommand,frame:SemanticFrame,explanation:SemanticExplanation):
    """Called by the trusted selected-app runner after exact accepted read-only explanation.

    The result is only a local pending offer. The model proposes a control;
    `_guide_point` independently validates that exact local semantic evidence.
    No ring is shown without later explicit review of this current Result.
    """
    if not _current(scope,command) or type(frame) is not SemanticFrame or type(explanation) is not SemanticExplanation:
        raise Rejected("A current reviewed read-only selected-app explanation is required.")
    if explanation.control_id is None:
        return None
    now=time.monotonic()
    # Validate all local visible metadata and model-proposed ID, but never
    # use any provider text as the native overlay label or pointer target.
    _guide_point(frame,explanation,frame.identity,now)
    expires=min(now+_OFFER_SECONDS,now+scope.remaining_seconds,frame.captured_at+MAX_AGE)
    if expires<=now:
        raise Rejected("The exact reviewed teaching offer expired.")
    return ControlTeachingOffer(scope,command,frame,explanation,command.epoch,expires)


def _same_scene(old,fresh):
    # New captures have distinct revision tokens; compare actual local
    # identity, geometry, PNG bytes, semantic state and every control.
    return (type(fresh) is SemanticFrame and old.identity==fresh.identity
            and old.png==fresh.png and old.state_digest==fresh.state_digest
            and old.width==fresh.width and old.height==fresh.height
            and old.controls==fresh.controls)


def show_teaching_offer(offer,controller_hwnd,cancel,guard_ok,emit):
    """Worker-only; caller must supply a current explicit Result ring gesture.

    guard_ok is a nonblocking local current-result/session/no-provider guard,
    not a native foreground check (the user may need to refocus manually).
    The completed read-only command is revoked before Result display; the
    trusted controller must bind this exact offer, scope and resulting local
    voice/task generation in guard_ok, not reuse the old command authority.
    Caller must set cancel on Stop, new voice/task, provider frame restart,
    target selection/rearm, or shutdown. No focus is ever changed by this code.
    Returns whether the ring was actually reported visible; loss or refusal
    raises Rejected and never retries. The offer is consumed even on failure.
    """
    if (type(offer) is not ControlTeachingOffer or type(controller_hwnd) is not int or controller_hwnd<=0
            or not isinstance(cancel,threading.Event) or not callable(guard_ok) or not callable(emit)):
        raise Rejected("An explicit current Result teaching gesture and cancellation guard are required.")
    if not offer._claim.acquire(blocking=False):
        raise Rejected("The teaching offer was already consumed.")
    linked_cancel=threading.Event()
    monitor_stop=threading.Event()
    def live():
        try:
            return (not linked_cancel.is_set() and not cancel.is_set() and offer.epoch==offer.command.epoch
                    and type(offer.scope) is ControlSession and offer.scope.selected_structural
                    and offer.scope.allow_provider_frames and offer.scope.remaining_seconds>0
                    and time.monotonic()<offer.expires_at
                    and guard_ok() is True)
        except Exception:
            return False
    def check():
        if not live():
            linked_cancel.set()
            raise Rejected("Teaching offer changed, stopped or expired. No marker authorized.")
    def monitor():
        while not monitor_stop.wait(.025):
            if not live():
                linked_cancel.set()
                return
    target=guide=watcher=None
    try:
        check()
        _guide_point(offer.frame,SemanticExplanation(_LOCAL_LABEL,offer.control.id),offer.frame.identity,time.monotonic())
        watcher=threading.Thread(target=monitor,daemon=True,name="aero-teaching-offer-cancel")
        watcher.start()
        target=SemanticWindowTarget(offer.frame.identity)
        if type(target) is not SemanticWindowTarget or target.identity!=offer.frame.identity:
            raise Rejected("The reviewed teaching app identity changed.")
        # Result-pane click may move foreground; bounded wait for manual
        # refocus only. The selected app identity must still remain exact.
        focus_deadline=min(offer.expires_at,time.monotonic()+_REFOCUS_SECONDS)
        if native._Foreground()!=target.identity.hwnd:
            emit("thinking","Focus the same reviewed app to show the local ring.")
        while native._Foreground()!=target.identity.hwnd:
            check()
            if target._window()!=target.identity.hwnd or time.monotonic()>=focus_deadline:
                raise Rejected("Refocus the exact reviewed app and request a fresh teaching offer.")
            linked_cancel.wait(.025)
        check()
        if target._foreground()!=target.identity.hwnd:
            raise Rejected("Teaching target is no longer the reviewed foreground app.")
        fresh=target.capture()
        check()
        if not _same_scene(offer.frame,fresh) or target._foreground()!=target.identity.hwnd:
            raise Rejected("The reviewed pixels or control metadata changed. Request a fresh teaching offer.")
        exact=SemanticExplanation(_LOCAL_LABEL,offer.control.id)
        _guide_point(fresh,exact,target.identity,time.monotonic())
        target.verify_frame(fresh)
        check()
        if target._foreground()!=target.identity.hwnd:
            raise Rejected("Teaching target lost foreground before rendering.")
        guide=SemanticGuide(controller_hwnd,target,fresh,exact,cancel=linked_cancel,label="")
        check()
        guide.show()
        check()
        if not guide.visible or target._foreground()!=target.identity.hwnd:
            raise Rejected("Local teaching ring could not be independently shown.")
        emit("guide","Local teaching ring shown on the exact reviewed control. No desktop input.")
        end=min(offer.expires_at,time.monotonic()+_VISIBLE_SECONDS)
        while time.monotonic()<end:
            check()
            if not guide.visible or target._foreground()!=target.identity.hwnd:
                raise Rejected("Teaching ring lost the reviewed foreground or visibility.")
            linked_cancel.wait(.025)
        # A normal bounded display completes; if revoked, never report a
        # stale result after the stop/new-command boundary.
        if cancel.is_set() or guard_ok() is not True:
            raise Rejected("Teaching result was revoked before delivery.")
        if time.monotonic()<offer.expires_at:
            check()
        return True
    finally:
        linked_cancel.set()
        monitor_stop.set()
        if guide is not None:
            guide.close()
        if target is not None:
            target.close()
        if watcher is not None and watcher.is_alive():
            watcher.join(.1)
