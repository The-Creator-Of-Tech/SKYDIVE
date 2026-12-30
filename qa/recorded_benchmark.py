"""Public OpenSLR104 Hindi-English test, aggregate-only local evaluation."""
import argparse
import gc
import hashlib
import io
import importlib.metadata
import json
import math
from pathlib import Path, PurePosixPath
import platform
import resource
import tarfile
import time
import unicodedata
import wave

SOURCE="https://www.openslr.org/104/"
SALT="SKYDIVE-QA-SLR104-MIXED-2026-12-30-v1"
MAX_ARCHIVE_ENTRIES=20_000
MAX_DECLARED_EXPANSION=3*1024**3
CRITICAL={
    "negation_stop":{"no","not","never","dont","stop","cancel","नहीं","नही","मत","रुको","रोको","रुकें"},
    "action_words":{"open","click","save","search","close","return","back","select","delete","खोलो","खोल","खोलें","क्लिक","सेव","सर्च","खोज","बंद","चुनो","चुनें","वापस"},
}
def tokens(s):
    out=[]
    for c in unicodedata.normalize("NFC",s).casefold():
        if c in "'’":continue
        out.append(c if unicodedata.category(c)[0] in "LMN" else " ")
    return "".join(out).split()

def mixed(words):
    return (any(any("a"<=c<="z" for c in word) for word in words)
            and any(any("\u0900"<=c<="\u097f" for c in word) for word in words))

def rank(x):return hashlib.sha256((SALT+"\0"+x).encode()).digest()

def file_hash(path):
    with open(path,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def read_meta(tar,member):
    if not member.isfile() or not 0<member.size<=8*1024*1024:
        raise ValueError("invalid bounded metadata")
    return tar.extractfile(member).read().decode("utf-8-sig")

def bounded_members(archive):
    """Stop iteration as soon as an archive's declared metadata exceeds bounds."""
    members=[];expanded=0
    for member in archive:
        if len(members)>=MAX_ARCHIVE_ENTRIES or type(member.size) is not int or member.size<0:
            raise ValueError("archive entry count or size bound")
        expanded+=member.size
        if expanded>MAX_DECLARED_EXPANSION:
            raise ValueError("archive declared expansion exceeds bound")
        members.append(member)
    return members

def load_sample(path,count):
    # Never unpack archive. Metadata/reference text and sampled speech stay RAM.
    with tarfile.open(path,"r:gz") as tar:
        members=bounded_members(tar)
        indexed={}
        for member in members:
            name=PurePosixPath(member.name)
            if member.isfile() and name.suffix.lower()==".wav":
                if name.stem in indexed:raise ValueError("ambiguous recording stem")
                indexed[name.stem]=member
        def unique(name):
            matches=[m for m in members if m.isfile() and PurePosixPath(m.name).name==name]
            if len(matches)!=1:raise ValueError("unexpected metadata layout "+name)
            return matches[0]
        refs={}
        for line in read_meta(tar,unique("text")).splitlines():
            pieces=line.split(maxsplit=1)
            if len(pieces)!=2:continue
            key,text=pieces
            if key in refs:raise ValueError("duplicate transcript key")
            refs[key]=tokens(text)
        wav_alias={}
        wavscps=[m for m in members if m.isfile() and PurePosixPath(m.name).name=="wav.scp"]
        if len(wavscps)==1:
            for line in read_meta(tar,wavscps[0]).splitlines():
                fields=line.split()
                # Never execute pipelines from source metadata. Accept
                # only a literal path ending in WAV with unambiguous basename.
                if len(fields)==2 and fields[1].lower().endswith(".wav"):
                    wav_alias[fields[0]]=PurePosixPath(fields[1]).stem
        choices=[]
        seen=set()
        for line in read_meta(tar,unique("segments")).splitlines():
            fields=line.split()
            if len(fields)!=4:continue
            utt,recording,start,end=fields
            if utt in seen:raise ValueError("duplicate segment")
            seen.add(utt)
            try:a,b=float(start),float(end)
            except ValueError:continue
            key=wav_alias.get(recording,recording)
            words=refs.get(utt,[])
            if (key in indexed and math.isfinite(a) and math.isfinite(b) and 0<=a<b
                    and 1.5<=b-a<=9 and 3<=len(words)<=80 and mixed(words)):
                choices.append((utt,key,a,b,words))
        choices.sort(key=lambda x:rank(x[0]))
        selected=[];recordings=set();remaining=[]
        for item in choices:
            if item[1] not in recordings and len(selected)<count:
                selected.append(item);recordings.add(item[1])
            else:remaining.append(item)
        selected.extend(remaining[:count-len(selected)])
        if len(selected)!=count:raise ValueError("insufficient eligible mixed-script samples")
        selected.sort(key=lambda x:rank(x[0]))
        sample_hash=hashlib.sha256()
        for utt,key,a,b,words in selected:
            sample_hash.update((utt+"\0"+key+"\0"+f"{a:.6f},{b:.6f}\n").encode())
        rows=[];grouped={}
        for idx,item in enumerate(selected):grouped.setdefault(item[1],[]).append((idx,item))
        # Access recordings in archive order to avoid excessive gzip seeking.
        for key,group in sorted(grouped.items(),key=lambda item:indexed[item[0]].offset_data):
            member=indexed[key]
            if not 0<member.size<=100*1024*1024:raise ValueError("recording exceeds bound")
            data=tar.extractfile(member).read()
            with wave.open(io.BytesIO(data),"rb") as wav:
                if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getcomptype())!=(1,2,16000,"NONE"):
                    raise ValueError("unexpected source audio format")
                for idx,(utt,key,a,b,words) in group:
                    start=round(a*16000);length=round(b*16000)-start
                    if start+length>wav.getnframes():raise ValueError("segment outside recording")
                    wav.setpos(start);pcm=wav.readframes(length)
                    if len(pcm)!=length*2:raise ValueError("short segment")
                    rows.append((idx,pcm,words))
            del data
        return sorted(rows),sample_hash.hexdigest(),len(choices),len(recordings)

def edits(ref,hyp):
    # Deterministic minimum unit-cost edit alignment; exact diagonal first,
    # substitution before deletion and insertion in a tie.
    n,m=len(ref),len(hyp)
    dp=[[0]*(m+1) for _ in range(n+1)]
    for i in range(n+1):dp[i][0]=i
    for j in range(m+1):dp[0][j]=j
    for i in range(1,n+1):
        for j in range(1,m+1):
            dp[i][j]=min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(ref[i-1]!=hyp[j-1]))
    aligned=[];i=n;j=m
    while i or j:
        if i and j and dp[i][j]==dp[i-1][j-1]+(ref[i-1]!=hyp[j-1]):
            aligned.append(("match" if ref[i-1]==hyp[j-1] else "substitution",ref[i-1],hyp[j-1]));i-=1;j-=1
        elif i and dp[i][j]==dp[i-1][j]+1:
            aligned.append(("deletion",ref[i-1],None));i-=1
        else:aligned.append(("insertion",None,hyp[j-1]));j-=1
    return aligned

def aggregate(rows,model_dir):
    from vosk import Model,KaldiRecognizer,SetLogLevel
    SetLogLevel(-1)
    before=resource.getrusage(resource.RUSAGE_SELF)
    wall=time.monotonic()
    model=Model(model_path=str(model_dir))
    load=time.monotonic()-wall
    inference=0.;speech=0.;counts={k:0 for k in ("match","substitution","deletion","insertion")}
    ref_total=0
    scripts={k:{"reference":0,"exact_matches":0,"substituted_or_deleted":0} for k in ("devanagari","latin","other_or_mixed")}
    def script(word):
        has_hi=any("\u0900"<=c<="\u097f" for c in word)
        has_en=any("a"<=c<="z" for c in word)
        return "devanagari" if has_hi and not has_en else "latin" if has_en and not has_hi else "other_or_mixed"
    critical={k:{"reference":0,"matched":0,"substituted_or_deleted":0,"unmatched_hypothesis":0} for k in CRITICAL}
    for _,pcm,ref in rows:
        started=time.monotonic()
        rec=KaldiRecognizer(model,16000)
        parts=[]
        for offset in range(0,len(pcm),8000):
            if rec.AcceptWaveform(pcm[offset:offset+8000]):parts.append(json.loads(rec.Result()).get("text",""))
        parts.append(json.loads(rec.FinalResult()).get("text",""))
        inference+=time.monotonic()-started
        hyp=tokens(" ".join(parts));speech+=len(pcm)/32000
        ref_total+=len(ref)
        for op,a,b in edits(ref,hyp):
            counts[op]+=1
            if a is not None:
                bucket=scripts[script(a)];bucket["reference"]+=1
                bucket["exact_matches" if op=="match" else "substituted_or_deleted"]+=1
            for name,lexicon in CRITICAL.items():
                c=critical[name]
                if a in lexicon:
                    c["reference"]+=1
                    if op=="match":c["matched"]+=1
                    else:c["substituted_or_deleted"]+=1
                if b in lexicon and op!="match":c["unmatched_hypothesis"]+=1
        del rec,hyp,parts
    del model;gc.collect()
    after=resource.getrusage(resource.RUSAGE_SELF)
    return {"reference_words":ref_total,"word_edit_counts":counts,
            "strict_script_wer":(counts["substitution"]+counts["deletion"]+counts["insertion"])/ref_total,
            "critical_token_proxy":critical,"reference_script_alignment_counts":scripts,"speech_seconds":speech,"model_load_wall_seconds":load,
            "recognition_wall_seconds":inference,"recognition_real_time_factor":inference/speech,
            "model_load_and_recognition_cpu_seconds":(after.ru_utime-before.ru_utime)+(after.ru_stime-before.ru_stime),
            "process_peak_rss_kib_linux":after.ru_maxrss,
            "pre_model_process_peak_rss_kib_linux":before.ru_maxrss}

def model_digest(dir):
    digest=hashlib.sha256()
    files=[x for x in dir.rglob("*") if x.is_file()]
    if not 1<=len(files)<=128:raise ValueError("unexpected local model tree")
    for path in sorted(files):
        if path.is_symlink():raise ValueError("symlink in model")
        digest.update((path.relative_to(dir).as_posix()+"\0"+file_hash(path)+"\n").encode())
    return digest.hexdigest()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--dataset",required=True,type=Path)
    p.add_argument("--dataset-sha256",required=True)
    p.add_argument("--model",required=True,type=Path)
    p.add_argument("--model-archive",required=True,type=Path)
    p.add_argument("--model-archive-sha256",required=True)
    p.add_argument("--count",type=int,default=24,choices=range(10,41))
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    actual=file_hash(args.dataset)
    if actual!=args.dataset_sha256:raise ValueError("test archive digest mismatch")
    model_archive_hash=file_hash(args.model_archive)
    if model_archive_hash!=args.model_archive_sha256:raise ValueError("model archive digest mismatch")
    rows,sample_hash,eligible,recording_count=load_sample(args.dataset,args.count)
    report={"source":SOURCE,"license":"CC BY-SA 4.0","split":"Hindi-English_test.tar.gz",
            "dataset_sha256":actual,"method_salt":SALT,"sample_id_inventory_sha256":sample_hash,
            "samples":len(rows),"eligible_mixed_script_segments":eligible,"distinct_recordings":recording_count,
            "model":args.model.name,"model_archive_sha256":model_archive_hash,
            "vosk_version":importlib.metadata.version("vosk"),
            "actual_model_tree_digest":model_digest(args.model),
            "machine":platform.system()+" "+platform.machine(), "python":platform.python_version(),
            "normalization":"NFC, casefold, apostrophes dropped, other punctuation to spaces, no transliteration",
            "limitations":"Recorded technical lecture segments, not commands, no mic/desktop/provider, strict-script WER not transliteration-equivalent, lexicon alignment proxy not intent accuracy. Peak RSS whole process incl in-memory sample preparation."}
    report.update(aggregate(rows,args.model))
    with args.output.open("x",encoding="utf-8") as stream:json.dump(report,stream,indent=2);stream.write("\n")
    print(json.dumps(report,indent=2))
if __name__=="__main__":main()
