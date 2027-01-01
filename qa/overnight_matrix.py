"""Run explicit benign headless scenario comparisons; no native desktop or provider."""
from pathlib import Path
import argparse, subprocess, sys, json, os, time, re

SCENARIOS = [
 ("HWND01","Null child HWND requires separate explicit supported zero","tests.test_semantic_window.SemanticBoundaryTests.test_com_null_child_requires_explicit_supported_zero"),
 ("HWND02","Unsupported, inconsistent, noninteger or foreign data is rejected","tests.test_semantic_window.SemanticBoundaryTests.test_null_child_unknown_default_or_nonzero_rejects"),
 ("HWND03","Missing root HWND is never normalized","tests.test_semantic_window.SemanticBoundaryTests.test_root_null_is_never_normalized"),
 ("HWND04","A child HWND changing during corroboration cannot be accepted","tests.test_semantic_window.SemanticBoundaryTests.test_null_handle_race_or_invalid_native_handle_fails"),
 ("HWND05","Changed native handle makes reviewed metadata digest stale","tests.test_semantic_window.SemanticBoundaryTests.test_handle_change_is_part_of_reviewed_metadata_digest"),
 ("HWND06","Control from another process is rejected before its label is read","tests.test_semantic_window.SemanticBoundaryTests.test_cross_process_rejects_before_name"),
 ("HWND07","Foreign native window cannot inherit selected-window authority","tests.test_semantic_window.SemanticBoundaryTests.test_foreign_native_window_rejected"),
 ("HWND08","Protected input even offscreen prevents capture","tests.test_semantic_window.SemanticBoundaryTests.test_password_even_offscreen_rejects"),
 ("HWND09","Capture failure never reads pixels","tests.test_semantic_window.SemanticBoundaryTests.test_capture_observation_failure_never_reads_pixels"),
 ("UI01","Scroll down, named tab selection, scroll up are separately verified","tests.test_local_interaction.LocalInteractionTests.test_fresh_scroll_and_named_tab_then_followup"),
 ("UI02","Supported Hinglish command variants resolve the intended direction","tests.test_local_interaction.LocalInteractionTests.test_hinglish_parser"),
 ("UI03","Ambiguous scroll produces no native command","tests.test_local_interaction.LocalInteractionTests.test_ambiguous_scroll_no_input"),
 ("UI04","Wrong label causes no operation; next bounded command still works","tests.test_local_interaction.LocalInteractionTests.test_wrong_label_no_input_then_next_deliberate_command"),
 ("UI05","Ambiguous target causes no input, then exact label works without re-arm","tests.test_local_interaction.LocalInteractionTests.test_ambiguous_preflight_allows_exact_followup_not_blanket_input"),
 ("UI06","Changed state after preflight revokes native action lane","tests.test_local_interaction.LocalInteractionTests.test_new_state_after_preflight_still_revokes_native_lane"),
 ("UI07","Unsupported vague click, negative, compound action rejected","tests.test_local_interaction.LocalInteractionTests.test_no_unsafe_click_or_compound"),
 ("UI08","Deictic scroll needs current focus/pointer evidence","tests.test_local_interaction.LocalInteractionTests.test_reference_needs_observed_focus_or_pointer"),
 ("UI09","Expired or cancelled command cannot dispatch","tests.test_local_interaction.LocalInteractionTests.test_expiry_or_cancel_no_input"),
 ("SPEECH01","One deliberate clip is sealed with no fabricated transport receipt","tests.test_local_addressed_session.LocalClipTests.test_local_clip_exact_seal_no_wire_or_fake_transport_receipt"),
 ("SPEECH02","Release and minimum audio length required","tests.test_local_addressed_session.LocalClipTests.test_local_clip_needs_release_and_minimum_duration"),
 ("SPEECH03","New hold and Stop revoke old utterance","tests.test_local_addressed_session.LocalClipTests.test_new_hold_and_stop_revoke_previous_exact_clip"),
 ("SPEECH04","Wake candidate must be exact and current","tests.test_local_addressed_session.LocalClipTests.test_hands_free_requires_exact_current_wake_candidate"),
 ("SPEECH05","Text submission has distinct evidence and shared ordering","tests.test_local_addressed_session.LocalClipTests.test_typed_turn_is_distinct_and_shared_order"),
 ("SPEECH06","Local clip mode will not accept a Live frame source","tests.test_local_addressed_session.LocalClipTests.test_clip_path_rejects_live_frame_arguments"),
 ("SPEECH07","Two deliberate clips in one session with no idle Live socket","tests.test_local_addressed_session.LocalClipTests.test_two_deliberate_asr_turns_in_one_local_session_without_socket"),
 ("VERIFY01","A model claiming done does not certify an unmet observable goal","tests.test_agent_session.AgentSessionTests.test_model_done_cannot_certify_unmet_goal"),
 ("VERIFY02","Wrong direction or no state change cannot produce verified success","tests.test_agent_session.AgentSessionTests.test_different_direction_or_no_change_never_claims_verified"),
 ("VERIFY03","Stop/guard/expiry block dispatch","tests.test_agent_session.AgentSessionTests.test_external_stop_guard_loss_and_expiry_no_dispatch"),
 ("VERIFY04","Cancellation during native-call simulation cannot claim completion","tests.test_agent_session.AgentSessionTests.test_cancel_during_native_call_never_verifies_completion"),
 ("VERIFY05","State-changing controls still require fresh review","tests.test_agent_session.ScopedCapabilitiesTests.test_effectful_controls_require_fresh_local_approval"),
 ("VERIFY06","Changed pixels or control, or Stop, revoke reviewed effect","tests.test_agent_session.ScopedCapabilitiesTests.test_effectful_approval_revoked_by_stop_stale_pixels_or_control"),
 ("VERIFY07","A click verification requires actual state effect, not motion","tests.test_agent_session.ScopedCapabilitiesTests.test_click_requires_stateful_control_exact_effect_not_pointer_motion"),
 ("VERIFY08","A late action broker cannot bind after user's correction","tests.test_session_coordinator.CoordinatorTests.test_late_binding_after_correction_denied"),
]

def run_case(root,selector):
    started=time.monotonic()
    try:
        result=subprocess.run([sys.executable,"-m","unittest",selector,"-v"],
            cwd=root,env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1"),capture_output=True,
            text=True,timeout=60)
    except subprocess.TimeoutExpired:
        return {"status":"TIMEOUT","seconds":round(time.monotonic()-started,3)}
    out=(result.stdout+"\n"+result.stderr).strip()
    matched=re.search(r"Ran (\d+) test",out)
    if result.returncode==0 and matched and int(matched[1])==1 and re.search(r"(?m)^OK$",out):
        status="PASS"
    elif result.returncode==0 and "skipped=" in out:
        status="SKIP"
    elif "Failed to import test module" in out or "_FailedTest" in out:
        status="ERROR"
    else:
        status="FAIL"
    return {"status":status,"exit_code":result.returncode,"seconds":round(time.monotonic()-started,3),
            "evidence":out[-2400:]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--baseline",type=Path,required=True)
    p.add_argument("--candidate",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    rows=[]
    for sid,expected,selector in SCENARIOS:
        before=run_case(args.baseline,selector)
        after=run_case(args.candidate,selector)
        comparison="unchanged pass" if before["status"]==after["status"]=="PASS" else (
            "improved" if before["status"]!="PASS" and after["status"]=="PASS" else
            "regression" if before["status"]=="PASS" else "unresolved")
        row={"id":sid,"scenario":selector,"expected_behavior":expected,"expected_assertion":"PASS",
             "native_boundary":"synthetic; no actual microphone, remote provider or desktop",
             "before":before,"after":after,"matches_expected":after["status"]=="PASS","comparison":comparison}
        rows.append(row)
        print(f'{sid}: {before["status"]} -> {after["status"]} | {comparison}',flush=True)
        args.out.write_text(json.dumps(rows,indent=2)+"\n")
    return 0 if all(row["matches_expected"] for row in rows) else 1

if __name__=="__main__":
    sys.exit(main())
