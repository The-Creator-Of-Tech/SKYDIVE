"""Disposable installed-executable acoustic check; no microphone/provider/input.

Only fixed benign test phrases are synthesized as actual Windows SAPI memory
PCM, never passed from CLI or paid/network services. The frozen model comes
from the same verified installed resource resolver as the product UI.
"""
import json
import os
import sys
import threading
import time
from .session import Rejected
from .command_turn import CommandTurn,PCM_BYTES
from .hands_free import LocalWakeCapture,load_wake_model,recognize_wake,recognize_follow_up
from .installed_wake_model import bundled_model_dir,MODEL_NAME,ARCHIVE_SHA256

_QUIET=b"\0"*PCM_BYTES

def _actual_acoustic(model,report):
    import comtypes
    from comtypes.client import CreateObject
    from .local_receipt_speech import _select_voice
    comtypes.CoInitializeEx(2)
    voice=None
    try:
        voice=CreateObject("SAPI.SpVoice",dynamic=True)
        _select_voice(voice,"en")
        for text,expected,is_reply in (("Cloudy open Chrome","cloudy",False),("Open Chrome",None,False),
                                       ("What is visible","what is visible",True),("Open Chrome",None,True)):
            stream=CreateObject("SAPI.SpMemoryStream",dynamic=True)
            stream.Format.Type=18  # actual 16 kHz signed PCM mono
            voice.AllowAudioOutputFormatChangesOnNextSet=False
            voice.AudioOutputStream=stream
            if int(stream.Format.Type)!=18:raise Rejected("Actual SAPI memory format mismatch.")
            pending=True
            try:
                voice.Speak(text,1|2|16) # async, purge, literal fixed text
                deadline=time.monotonic()+10.
                while time.monotonic()<deadline:
                    if voice.WaitUntilDone(50):
                        pending=False;break
                if pending or int(voice.Status.LastHResult)!=0 or int(stream.Format.Type)!=18:
                    raise Rejected("Actual local SAPI memory synthesis failed.")
                pcm=bytes(stream.GetData())
                if (len(pcm)%2 or not 16000<=len(pcm)<16000*2*10 or not any(pcm)
                        or pcm[:4] in (b"RIFF",b"RIFX",b"RF64",b"WAVE") or pcm[8:12]==b"WAVE"):
                    raise Rejected("Actual SAPI memory PCM failed independent format bounds.")
                gate=CommandTurn(final_capture=True,hands_free=True)
                capture=LocalWakeCapture(gate)
                for chunk in [_QUIET]*40+[pcm[i:i+PCM_BYTES].ljust(PCM_BYTES,b"\0")
                    for i in range(0,len(pcm),PCM_BYTES)]+[_QUIET]*150:
                    capture.feed(chunk)
                item=capture.take_candidate()
                if item is None or gate.next_wire() is not None or gate.take_sealed() is not None:
                    raise Rejected("Actual synthesized phrase did not form an isolated local VAD candidate.")
                matcher=recognize_follow_up if is_reply else recognize_wake
                matched=matcher(model,item.pcm,threading.Event())
                if matched!=expected:
                    raise Rejected("Actual installed Vosk did not recognize/reject the expected read-only reply phrase."
                                   if is_reply else "Actual installed Vosk did not recognize/reject the expected leading wake.")
                if is_reply:
                    # No actual prior user receipt or UI acknowledgment was
                    # generated in this acoustic-only test, so no wake-free
                    # slot may be armed or transmitted. Verify the real local
                    # full-phrase matcher only.
                    if gate.follow_up_deadline is not None or not gate.reject_handsfree_candidate(item.revision) or gate.next_wire() is not None:
                        raise Rejected("Actual local reply acoustic check unexpectedly gained a wire slot.")
                    report["checks"].append(
                        "actual SAPI generated memory speech -> production VAD -> installed Vosk exact read-only reply phrase; no reply slot or provider"
                        if expected is not None else
                        "actual SAPI generated memory speech native-action phrase rejected by installed Vosk read-only reply matcher; no reply slot or provider")
                elif expected is not None:
                    if not gate.confirm_handsfree_candidate(item.revision,item.pcm,matched):
                        raise Rejected("Actual wake result could not enter the local sealed gate.")
                    # Inspect exact local wire queue only; no provider/socket.
                    chunks=[];kinds=[]
                    while (event:=gate.next_wire()) is not None:
                        kinds.append(event.kind)
                        if event.kind=="audio":chunks.append(event.pcm)
                        if not gate.sent(event):raise Rejected("Actual local sealed gate order failed.")
                    sealed=gate.take_sealed()
                    if (not kinds or kinds[0]!="start" or kinds[-1]!="end" or sealed is None
                            or b"".join(chunks)!=item.pcm or sealed.pcm!=item.pcm or sealed.wake!=expected
                            or gate.take_sealed() is not None or gate.valid_final(item.revision)):
                        raise Rejected("Actual local wake gate failed exact one-use PCM check.")
                    report["checks"].append("actual SAPI memory PCM -> production VAD -> installed Vosk wake match -> exact one-use local sealed gate")
                else:
                    if not gate.reject_handsfree_candidate(item.revision) or gate.next_wire() is not None:
                        raise Rejected("Unaddressed actual phrase was not excluded from local wire queue.")
                    report["checks"].append("actual SAPI memory unaddressed phrase -> installed Vosk rejection, no local wire")
                capture.close();gate.close()
            finally:
                if pending:
                    try:voice.Speak("",1|2|16)
                    except Exception:pass
                stream=None
    finally:
        voice=None
        comtypes.CoUninitialize()

def run_wake_selftest(directory_value):
    # Existing disposable hosted/test-directory guard; no flexible CLI path.
    if sys.platform!="win32" or getattr(sys,"frozen",False) is not True:return 2
    from .desktop_package_selftest import _test_directory
    try:directory=_test_directory(directory_value)
    except (Rejected,OSError):return 2
    report={"result":"failed","frozen":True,"mode":"installed offline wake acoustic acceptance",
            "model":MODEL_NAME,"expected_build_archive_sha256":ARCHIVE_SHA256,
            "installed_manifest_verified":False,"checks":[],
            "microphone_recording_tested":False,"real_provider_tested":False,
            "speaker_playback_tested":False,"actual_native_external_apps_tested":False}
    try:
        os.environ.pop("GEMINI_API_KEY",None)
        path=bundled_model_dir()
        if path is None:raise Rejected("Installed bundled model missing or manifest verification failed.")
        report["installed_manifest_verified"]=True
        model=load_wake_model(path)
        _actual_acoustic(model,report)
        report["result"]="passed"
    except Exception as exc:
        report["error_type"]=type(exc).__name__
        if isinstance(exc,Rejected):report["error"]=str(exc)[:300]
    try:
        with (directory/"report.json").open("x",encoding="utf-8",newline="\n") as stream:
            json.dump(report,stream,ensure_ascii=True,indent=2)
            stream.write("\n")
    except OSError:return 3
    return 0 if report["result"]=="passed" else 1
