"""One exact selected known ordinary app, independent semantic broker.

This opt-in lane uses the existing dynamic planner and native UIA verification;
it is not application-wide input or execution authority. No arbitrary typing,
click, external dispatch, unknown-app mutation or model-created permission.
"""
import threading
import time

from .agent_native import AgentNativeTarget
from .agent_planner import plan_step
from .agent_runner import run_agent
from .agent_session import (AgentSession, NextAction, PolicyBroker,
                            same_observation, validate_observation,
                            MAX_APPROVAL_AGE)
from .control_session import ControlSession, _norm, _word
from .control_runner import ControlResult
from .session import Rejected


_WORDS = {
    "scroll": ("scroll", "स्क्रॉल"),
    "expand": ("expand", "विस्तार"),
    "collapse": ("collapse", "सिकोड़ो"),
    "focus": ("focus", "फोकस"),
    "wait": ("wait", "इंतजार"),
}


class StructuralControlRunner:
    """Own one explicitly consented exact app and its reviewed local frame.

    Only independently verified resulting frames can advance the same preview
    across commands; changed content or a different app cannot inherit it.
    An uncertain failure consumes the preview and requires a fresh arm.
    No autonomous broad completion
    reported when there is no independently specified final goal.
    """

    def __init__(self, scope, target, reviewed, *, planner=plan_step):
        if (type(scope) is not ControlSession or not scope.selected_structural or
                not scope.allow_provider_frames or type(target) is not AgentNativeTarget or
                target._known_navigation is not True or target.requires_action_review is not False or
                not callable(planner)):
            raise Rejected("Explicit known selected-app structural scope required.")
        validate_observation(reviewed, target.identity, max_age=MAX_APPROVAL_AGE)
        self.scope, self.target, self.reviewed = scope, target, reviewed
        self.planner = planner
        self._closed = False
        self._used = False

    def close(self):
        self._closed = True
        self.scope.close()
        self.target.close()

    def run(self, command, cancel, *, foreground, guard_ok, bind_broker, emit):
        if self._closed or self._used or not self.scope.current(command) or command.search_query is not None:
            raise Rejected("Selected app preview consumed or command stale; re-arm a fresh exact preview.")
        self._used = True
        heard = _norm(command.transcript)
        allowed = tuple(kind for kind, words in _WORDS.items() if _word(heard, words))
        if not allowed:
            raise Rejected("Command does not explicitly authorize a supported structural operation.")
        seconds = int(self.scope.remaining_seconds)
        steps = min(8, self.scope.remaining_actions)
        if seconds < 1 or steps < 1:
            raise Rejected("Selected structural scope expired or exhausted.")
        def guard():
            try:
                return (not self._closed and not cancel.is_set() and self.scope.current(command)
                        and guard_ok() is True and self.target._foreground() == self.target.identity.hwnd)
            except Exception:
                return False
        # Expiry is propagated into the actual native operation's cancellation
        # Event, not merely checked after the native call has returned.
        timer = threading.Timer(seconds, command.cancel.set)
        timer.daemon = True
        timer.start()
        verified = []
        verified_frames = []
        receipt = []
        try:
            foreground(self.target, command.cancel)
            if not guard():
                raise Rejected("Selected app lost the independent native foreground guard.")
            session = AgentSession(self.target.identity, command.transcript, command.epoch,
                                   time.monotonic(), seconds, steps, allowed_ops=allowed)
            broker = PolicyBroker(session, self.target, guard_ok=guard, cancel=command.cancel)
            if bind_broker(broker) is not True:
                broker.stop()
                raise Rejected("Could not install selected structural broker as active cancellation owner.")
            first = True
            def bounded_planner(session, frame, **kwargs):
                nonlocal first
                if not guard():
                    raise Rejected("Selected structural grant revoked before planning.")
                if first:
                    # Broker's semantic equality itself is insufficient to
                    # bind consent to the reviewed first provider image.
                    if not same_observation(frame, self.reviewed) or frame.png != self.reviewed.png:
                        raise Rejected("Reviewed selected-app image changed; no provider transfer.")
                    first = False
                proposal = self.planner(session, frame, **kwargs)
                if not guard() or type(proposal) is not NextAction:
                    raise Rejected("Invalid or stale selected structural proposal.")
                if proposal.kind not in ("done", "guide"):
                    if proposal.kind not in allowed:
                        raise Rejected("Proposed structural operation was not expressly authorized by this voice command.")
                    self.scope.reserve_structural(command)
                return proposal
            def report(phase, message, observation):
                # These prefixes are emitted by the existing trusted runner
                # only after its broker verified the actual transition.
                prefix = "Native semantic operation independently verified: "
                wait = "Observed app-state transition (no native input): wait"
                if phase == "capturing" and message == wait:
                    verified.append("wait")
                    verified_frames.append(observation)
                elif phase == "capturing" and message.startswith(prefix) and message[len(prefix):] in allowed:
                    verified.append(message[len(prefix):])
                    verified_frames.append(observation)
                emit(phase, message)
            run_agent(broker, self.reviewed, report, planner=bounded_planner,
                      guard_ok=guard, summary_sink=receipt.append)
            if not receipt or receipt[-1].verified_steps != len(verified):
                raise Rejected("Selected structural verified-step receipt mismatch.")
            if verified_frames and guard():
                validate_observation(verified_frames[-1], self.target.identity)
                self.reviewed = verified_frames[-1]
                self._used = False
            return ControlResult(tuple(verified), "Selected app operations recorded; final objective needs review.")
        finally:
            timer.cancel()
