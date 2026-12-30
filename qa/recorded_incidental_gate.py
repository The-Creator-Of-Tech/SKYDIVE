"""Local, aggregate-only SLR104 prefix probe (not WER or false-positive rate).

Requires explicitly supplied local archive prefix and model archives/folders,
with expected SHA-256 digests. No network, microphone, player, provider or
native desktop input. No raw speech/transcripts are extracted or written.
Source: https://www.openslr.org/104/ (CC BY-SA 4.0).
Vosk model source: https://alphacephei.com/vosk/models (Apache-2.0).
"""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tarfile
import threading
import time
import wave
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from skydive_assist.hands_free import LocalWakeCapture,recognize_wake,recognize_follow_up
from skydive_assist.command_turn import CommandTurn,PCM_BYTES

_MODELS={"vosk-model-small-en-us-0.15","vosk-model-small-en-in-0.4","vosk-model-small-hi-0.22"}
_MAX_PREFIX=443929204
_MAX_MODEL=200*1024*1024

def digest(stream):
    return hashlib.file_digest(stream,"sha256").hexdigest()

def checked_file(path,expected,max_bytes):
    path=Path(path)
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=max_bytes or not re.fullmatch(r"[0-9a-f]{64}",expected):
        raise ValueError("Invalid local file or digest bound.")
    with path.open("rb") as stream:
        if digest(stream)!=expected:raise ValueError("Local archive digest mismatch.")
    return path

def verify_model(name,directory,archive,expected):
    if name not in _MODELS:raise ValueError("Unexpected model name.")
    directory=Path(directory)
    archive=checked_file(archive,expected,_MAX_MODEL)
    if directory.name!=name or directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected exact local model directory.")
    known=set();total=0
    with zipfile.ZipFile(archive) as zipped:
        for item in zipped.infolist():
            relative=PurePosixPath(item.filename)
            parts=relative.parts
            if (not parts or parts[0]!=name or relative.is_absolute() or ".." in parts
                    or "\\" in item.filename or stat.S_ISLNK(item.external_attr>>16)):
                raise ValueError("Unexpected model archive member.")
            if item.is_dir():continue
            total+=item.file_size
            key="/".join(parts[1:])
            if not key or key in known or len(known)>=128 or total>_MAX_MODEL:
                raise ValueError("Unexpected model archive bound.")
            known.add(key)
            path=directory.joinpath(*parts[1:])
            for ancestor in path.parents:
                if ancestor==directory:break
                if ancestor.is_symlink():raise ValueError("Unexpected model link.")
            if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size!=item.file_size:
                raise ValueError("Model tree differs from verified archive.")
            with zipped.open(item) as original,path.open("rb") as local:
                if digest(original)!=digest(local):raise ValueError("Model tree digest mismatch.")
    actual=set()
    for item in directory.rglob("*"):
        if item.is_symlink():raise ValueError("Unexpected model link.")
        if item.is_file():actual.add(item.relative_to(directory).as_posix())
    if actual!=known:raise ValueError("Unexpected model tree file set.")
    return directory

def collect(prefix):
    samples=[];recordings=0;scanned=0;declared_bytes=0
    with tarfile.open(prefix,"r|gz") as tar:
        for member in tar:
            scanned+=1;declared_bytes+=member.size
            if scanned>100 or declared_bytes>512*1024*1024 or member.size>64*1024*1024:
                raise ValueError("Bounded prefix scan exceeded.")
            name=PurePosixPath(member.name)
            if not member.isfile() or name.suffix!=".wav" or name.is_absolute() or ".." in name.parts or name.parts[0]!="test":
                continue
            try:data=tar.extractfile(member).read()
            except (tarfile.TarError,EOFError):break
            if len(data)!=member.size:break
            with wave.open(io.BytesIO(data),"rb") as wav:
                if (wav.getframerate(),wav.getsampwidth(),wav.getnchannels())!=(16000,2,1):continue
                frames=wav.getnframes()
                if frames<16000*12:continue
                for fraction in (.25,.75):
                    start=min(int(frames*fraction),frames-16000*4)
                    wav.setpos(start);pcm=wav.readframes(16000*4)
                    if len(pcm)!=128000:raise ValueError("Incomplete selected source clip.")
                    samples.append((member.name,start,pcm))
            recordings+=1
            if recordings==6:break
    if len(samples)!=12:raise ValueError("At least six complete eligible recordings required.")
    return samples

def main():
    import vosk
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix",required=True)
    parser.add_argument("--prefix-sha256",required=True)
    parser.add_argument("--model",action="append",nargs=4,required=True,metavar=("NAME","DIR","ARCHIVE","SHA256"))
    args=parser.parse_args()
    if not 1<=len(args.model)<=3:raise ValueError("Supply one to three distinct models.")
    if len({item[0] for item in args.model})!=len(args.model):raise ValueError("Duplicate model.")
    prefix=checked_file(args.prefix,args.prefix_sha256,_MAX_PREFIX)
    samples=collect(prefix)
    quiet=b"\0"*PCM_BYTES;candidates=[]
    for _,_,pcm in samples:
        gate=CommandTurn(final_capture=True,hands_free=True);cap=LocalWakeCapture(gate)
        for block in [quiet]*40+[pcm[i:i+PCM_BYTES] for i in range(0,len(pcm),PCM_BYTES)]+[quiet]*150:
            cap.feed(block)
            item=cap.take_candidate()
            if item is not None:
                if gate.next_wire() is not None:raise RuntimeError("Unexpected local wire.")
                candidates.append(item.pcm)
                gate.reject_handsfree_candidate(item.revision)
        cap.close();gate.close()
    print(json.dumps({"source":"OpenSLR SLR104 local official test archive prefix; unlabeled excerpts",
        "prefix_bytes":prefix.stat().st_size,"prefix_sha256":args.prefix_sha256,
        "complete_recordings_sampled":6,"actual_human_audio_clips":12,"seconds_human_audio":48,
        "selection":"first 6 complete 16kHz mono WAV recordings; two 4-second excerpts at 25% and 75%",
        "sample_set_sha256":hashlib.sha256("|".join(f"{name}:{start}:64000" for name,start,_ in samples).encode()).hexdigest(),
        "local_vad_candidates":len(candidates),"reference_labels_used":False,
        "synthetic_silence_only":True,"provider_calls":0,"native_desktop_actions":0}),flush=True)
    vosk.SetLogLevel(-1)
    for name,directory,archive,expected in args.model:
        verified=verify_model(name,directory,archive,expected)
        start=time.monotonic();model=vosk.Model(str(verified));load=time.monotonic()-start
        start=time.monotonic();wake=reply=0
        for pcm in candidates:
            wake+=recognize_wake(model,pcm,threading.Event()) is not None
            reply+=recognize_follow_up(model,pcm,threading.Event()) is not None
        print(json.dumps({"model":name,"model_archive_sha256":expected,
            "model_load_wall_seconds":round(load,3),"actual_candidate_decodes_per_matcher":len(candidates),
            "incidental_wake_match_count":wake,"incidental_readonly_match_count":reply,
            "wall_seconds_two_matcher_passes":round(time.monotonic()-start,3),
            "provider_calls":0,"native_desktop_actions":0}),flush=True)

if __name__=="__main__":main()
