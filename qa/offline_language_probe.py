"""Opt-in offline Vosk language evaluation using actual Windows SAPI memory.

This is not a microphone, Gemini, desktop execution or mixed-language
acceptance test. Only fixed test phrases are generated and recognized locally.
No downloaded models, network requests, user speech, provider or input action.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import time
import unicodedata

MODEL_PAGE="https://alphacephei.com/vosk/models"
LANGUAGES={
    "en-us": ("vosk-model-small-en-us-0.15",0x0409,(
        "Cloudy open Chrome","Open Chrome","Please describe this screen")),
    "en-in": ("vosk-model-small-en-in-0.4",0x4009,(
        "Cloudy open Chrome","Search for networking courses","Please describe this screen")),
    "hi-in": ("vosk-model-small-hi-0.22",0x0439,(
        "क्लाउडी स्क्रीन देखो","स्क्रीन पर क्या दिख रहा है","इस पेज को समझाओ")),
}
REQUIRED=("am/final.mdl","conf/model.conf","conf/mfcc.conf","graph/HCLr.fst","graph/Gr.fst")
MAX_PCM=32000*10

class Blocked(Exception):
    pass


def local_ordinary(path, directory=False):
    try:info=path.lstat()
    except OSError:raise Blocked("Explicit local model path is missing.") from None
    if (stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400 or
            not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise Blocked("Local model path is not an ordinary non-reparse file/tree.")
    return info


def model_dir(value, expected_name):
    if not value:raise Blocked("No explicitly selected local model directory.")
    path=Path(value)
    if (not path.is_absolute() or str(path).startswith(("\\\\","//")) or
            ".." in path.parts or path.name!=expected_name):
        raise Blocked("Select the exact explicitly installed model's local directory.")
    for parent in (*reversed(path.parents),path):local_ordinary(parent,True)
    for name in REQUIRED:
        child=path/name
        local_ordinary(child.parent,True)
        if local_ordinary(child).st_size<=0:raise Blocked("A required model component is empty.")
    # Bound and check all files, without reading contents or using arbitrary
    # model identifiers. Model-name matching identifies the tester's declared
    # version, not cryptographic authenticity of externally selected models.
    total=0;files=0;dirs=0;todo=[path]
    while todo:
        directory=todo.pop();local_ordinary(directory,True);dirs+=1
        if dirs>128:raise Blocked("Selected model directory tree exceeds bounds.")
        for child in directory.iterdir():
            info=child.lstat()
            if stat.S_ISDIR(info.st_mode):
                local_ordinary(child,True);todo.append(child)
            else:
                info=local_ordinary(child);files+=1;total+=info.st_size
                if files>128 or total>256*1024*1024:
                    raise Blocked("Selected model file tree exceeds bounds.")
    return path


def select_exact_voice(voice,lcid):
    """Require an installed Microsoft classic SAPI token of the exact locale."""
    tokens=voice.GetVoices()
    if not 1<=tokens.Count<=64:raise Blocked("No bounded installed SAPI voice collection.")
    for i in range(tokens.Count):
        token=tokens.Item(i)
        try:
            if token.GetAttribute("Vendor").strip().casefold()!="microsoft":continue
            if lcid in [int(value.strip(),16) for value in token.GetAttribute("Language").split(";")]:
                voice.Voice=token
                return
        except Exception:continue
    raise Blocked("Matching installed Microsoft SAPI locale voice is unavailable; no substitute used.")


def valid_pcm(pcm):
    return (type(pcm) is bytes and 1600<=len(pcm)<MAX_PCM and len(pcm)%2==0 and any(pcm)
            and pcm[:4] not in (b"RIFF",b"RIFX",b"RF64",b"WAVE") and pcm[8:12]!=b"WAVE")


def synthesize(voice,create,text):
    stream=create("SAPI.SpMemoryStream",dynamic=True)
    stream.Format.Type=18
    voice.AllowAudioOutputFormatChangesOnNextSet=False
    voice.AudioOutputStream=stream
    if int(stream.Format.Type)!=18:raise Blocked("Actual memory SAPI format mismatch.")
    pending=True
    try:
        voice.Speak(text,1|2|16)
        deadline=time.monotonic()+10.
        while time.monotonic()<deadline:
            if voice.WaitUntilDone(50):
                pending=False;break
        if pending or int(voice.Status.LastHResult)!=0 or int(stream.Format.Type)!=18:
            raise Blocked("Actual memory SAPI synthesis failed or timed out.")
        pcm=bytes(stream.GetData())
        if not valid_pcm(pcm):raise Blocked("Actual SAPI PCM failed format/length validation.")
        return pcm
    finally:
        if pending:
            try:voice.Speak("",1|2|16)
            except Exception:pass


def normalize(text):
    return " ".join("".join(c if (c.isalnum() or unicodedata.category(c).startswith("M")) else " "
                            for c in unicodedata.normalize("NFKC",text).casefold()).split())


def recognize(model,pcm,recognizer_type):
    """Actual local ASR output, not a fabricated transcript or confidence."""
    if not valid_pcm(pcm):raise Blocked("No valid generated speech clips.")
    rec=recognizer_type(model,16000);rec.SetWords(True)
    words=[];texts=[]
    def collect(value):
        try:obj=json.loads(value)
        except (TypeError,ValueError):raise Blocked("Invalid local recognizer result.") from None
        if type(obj) is not dict or type(obj.get("text")) is not str or len(obj["text"])>1000:
            raise Blocked("Invalid local recognizer text.")
        text=obj["text"]
        if not all(c.isprintable() for c in text):raise Blocked("Invalid local recognizer text.")
        if text.strip():texts.append(text.strip())
        entries=obj.get("result",[])
        if type(entries) is not list or len(entries)>128:raise Blocked("Invalid bounded local recognizer words.")
        for word in entries:
            if (type(word) is not dict or type(word.get("word")) is not str or
                    not 1<=len(word["word"])<=128 or not word["word"].isprintable() or
                    any(type(word.get(n)) not in (int,float) or not math.isfinite(word[n])
                        for n in ("start","end","conf")) or not 0<=word["conf"]<=1
                    or not 0<=word["start"]<=word["end"]<=15):
                raise Blocked("Invalid actual per-word recognition evidence.")
            words.append({k:word[k] for k in ("word","start","end","conf")})
        if len(words)>128:raise Blocked("Local word evidence exceeds bounds.")
    for offset in range(0,len(pcm),3200):
        if rec.AcceptWaveform(pcm[offset:offset+3200]):collect(rec.Result())
    collect(rec.FinalResult())
    return " ".join(texts),words


def result(expected,observed,words):
    exact=normalize(expected)==normalize(observed)
    # Current production exact ASCII-leading wake vocabulary is separate from
    # this multilingual recognition experiment; Hindi script is not remapped.
    first=words[0] if words else None
    candidate=bool(first and first["word"] in {"cloudy","aero"} and first["start"]<=.65 and first["conf"]>=.85)
    return {"fixed_reference":expected,"actual_local_transcript":observed,"actual_words":words,
            "status":"PASS" if exact else "REPORTED_MISMATCH",
            "normalized_exact_text_match":exact,"current_ascii_wake_candidate_only":candidate,
            "actual_production_gate_tested":False}


def run(args):
    output=Path(args.output)
    if not output.is_absolute() or str(output).startswith(("\\\\","//")) or ".." in output.parts:
        raise ValueError("new local absolute report path required")
    for parent in reversed(output.parents):local_ordinary(parent,True)
    report={"mode":"offline generated Windows SAPI to local Vosk evaluation",
            "vendor_model_listing":MODEL_PAGE,"generated_fixed_speech_only":True,
            "microphone_tested":False,"audible_playback_tested":False,"provider_tested":False,
            "desktop_execution_tested":False,"mixed_language_acceptance_tested":False,"results":[]}
    if os.path.lexists(output):raise ValueError("report path must be new")
    try:
        if sys.platform!="win32":
            report["results"]=[{"language":lang,"declared_model":entry[0],"status":"BLOCKED","reason":"Actual Windows SAPI unavailable."}
                               for lang,entry in LANGUAGES.items()]
            return 2
        try:
            import comtypes
            from comtypes.client import CreateObject
            from vosk import Model,KaldiRecognizer,SetLogLevel
        except ImportError:
            report["results"]=[{"language":lang,"declared_model":entry[0],"status":"BLOCKED","reason":"Actual local dependencies unavailable."}
                               for lang,entry in LANGUAGES.items()]
            return 2
        SetLogLevel(-1)
        comtypes.CoInitializeEx(2)
        try:
            for lang,(name,lcid,references) in LANGUAGES.items():
                item={"language":lang,"declared_model":name,"status":"BLOCKED","phrases":[]}
                report["results"].append(item)
                try:
                    path=model_dir(getattr(args,lang.replace("-","_")),name)
                    voice=CreateObject("SAPI.SpVoice",dynamic=True)
                    select_exact_voice(voice,lcid)
                    # Explicit model_path prevents Vosk model name/language
                    # auto-selection or download. Only the given local folder.
                    model=Model(model_path=str(path))
                    for reference in references:
                        observed,words=recognize(model,synthesize(voice,CreateObject,reference),KaldiRecognizer)
                        item["phrases"].append(result(reference,observed,words))
                    item["status"]="PASS" if all(x["status"]=="PASS" for x in item["phrases"]) else "REPORTED_MISMATCH"
                except Blocked as exc:item["reason"]=str(exc)
                except Exception:item["reason"]="Actual native offline model/voice evaluation unavailable."
                finally:
                    voice=None;model=None
        finally:comtypes.CoUninitialize()
        return 0 if all(x["status"]=="PASS" for x in report["results"]) else 1
    finally:
        with output.open("x",encoding="utf-8") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2);stream.write("\n")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in LANGUAGES:p.add_argument("--"+name,help="Explicit existing local extracted expected model directory")
    p.add_argument("--output",required=True,help="New local absolute report JSON file")
    p.add_argument("--evaluate-offline",action="store_true")
    args=p.parse_args()
    if not args.evaluate_offline:p.error("Explicit offline generated-speech evaluation consent required")
    try:return run(args)
    except (Blocked,OSError,ValueError):return 2

if __name__=="__main__":raise SystemExit(main())
