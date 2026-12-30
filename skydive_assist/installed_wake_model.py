"""Resolve only the bundled offline Windows wake model from the installed app.

The builder verifies the public archive against the pinned digest, and writes
a manifest of the exact extracted files. Runtime verification detects missing,
extra, corrupt or replaced files against that installed manifest. It is not a
signature or protection against an adversary who can rewrite both model and
manifest in the locally writable (unsigned) installation.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from .session import Rejected

MODEL_NAME="vosk-model-small-en-us-0.15"
ARCHIVE_SHA256="30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
_MANIFEST=MODEL_NAME+".sha256.json"
_MAX_FILES=128
_MAX_BYTES=200*1024*1024
_MAX_MANIFEST=128*1024
_REQUIRED={"am/final.mdl","conf/model.conf","conf/mfcc.conf","graph/HCLr.fst","graph/Gr.fst"}

def _safe_stat(path,*,directory=False):
    info=path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise Rejected("Bundled wake model path is not an ordinary local file/tree.")
    return info

def _same_stat(a,b):
    return (a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns)==(b.st_dev,b.st_ino,b.st_size,b.st_mtime_ns)

def _safe_file(path,max_bytes,*,digest=False):
    before=_safe_stat(path)
    if not 0<=before.st_size<=max_bytes:
        raise Rejected("Bundled wake model file exceeds its bound.")
    with path.open("rb") as stream:
        if not _same_stat(before,os.fstat(stream.fileno())):
            raise Rejected("Bundled wake model file changed before read.")
        result=hashlib.file_digest(stream,"sha256").hexdigest() if digest else stream.read(max_bytes+1)
        if not _same_stat(before,os.fstat(stream.fileno())):
            raise Rejected("Bundled wake model file changed during read.")
    if not _same_stat(before,_safe_stat(path)):
        raise Rejected("Bundled wake model file changed after read.")
    return result

def _unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError("duplicate key")
        out[key]=value
    return out

def _valid_name(name):
    if type(name) is not str or not 1<=len(name)<=240:return False
    for part in name.split("/"):
        if (part in (".","..") or not re.fullmatch(r"[A-Za-z0-9_.-]+",part)
                or part.endswith((" ","."))):
            return False
        # Windows treats reserved device stems as aliases even with an
        # extension. Do not rely on the current filesystem to normalize them.
        stem=part.split(".",1)[0].rstrip(" .").upper()
        if stem in {"CON","PRN","AUX","NUL","CONIN$","CONOUT$"} or re.fullmatch(r"(?:COM|LPT)[0-9]",stem):
            return False
    return True

def _validate_bundled_tree(app_root):
    """Internal narrow verifier; callers resolve the fixed installed app root."""
    root=Path(app_root)
    if not root.is_absolute() or str(root).startswith(("\\\\","//")):
        raise Rejected("Bundled wake model requires a local installation path.")
    # Reject reparse-point ancestors rather than trusting their target.
    for parent in (*reversed(root.parents),root):
        _safe_stat(parent,directory=True)
    models=root/"models";_safe_stat(models,directory=True)
    model=models/MODEL_NAME;_safe_stat(model,directory=True)
    try:
        manifest=json.loads(_safe_file(models/_MANIFEST,_MAX_MANIFEST).decode("utf-8-sig"),
                            object_pairs_hook=_unique)
    except (ValueError,UnicodeError,TypeError):
        raise Rejected("Bundled wake model manifest is invalid.") from None
    if (type(manifest) is not dict or set(manifest)!={"model","archive_sha256","files"}
            or manifest["model"]!=MODEL_NAME or manifest["archive_sha256"]!=ARCHIVE_SHA256
            or type(manifest["files"]) is not dict):
        raise Rejected("Bundled wake model manifest has the wrong identity.")
    listed=manifest["files"]
    if (not 1<=len(listed)<=_MAX_FILES or not _REQUIRED<=set(listed)
            or any(not _valid_name(name) or type(digest) is not str
                   or re.fullmatch(r"[0-9a-f]{64}",digest) is None for name,digest in listed.items())
            or len({name.casefold() for name in listed})!=len(listed)):
        raise Rejected("Bundled wake model manifest file list is invalid.")
    actual={}; todo=[model]; dirs=0; total=0
    while todo:
        directory=todo.pop();_safe_stat(directory,directory=True);dirs+=1
        if dirs>_MAX_FILES:raise Rejected("Bundled wake model directory count exceeds bounds.")
        for child in directory.iterdir():
            info=child.lstat()
            if stat.S_ISDIR(info.st_mode) and not (getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)):
                todo.append(child)
                continue
            info=_safe_stat(child)
            name=child.relative_to(model).as_posix()
            if len(actual)>=_MAX_FILES or name not in listed or name in actual:
                raise Rejected("Bundled wake model has an unexpected file.")
            if name in _REQUIRED and info.st_size<=0:
                raise Rejected("Bundled wake model has an empty required component.")
            total+=info.st_size
            if total>_MAX_BYTES:raise Rejected("Bundled wake model exceeds its byte bound.")
            actual[name]=_safe_file(child,_MAX_BYTES,digest=True)
            if actual[name]!=listed[name]:
                raise Rejected("Bundled wake model file digest mismatch.")
    if set(actual)!=set(listed):
        raise Rejected("Bundled wake model file is missing.")
    return model

def _fixed_candidate():
    if sys.platform!="win32" or getattr(sys,"frozen",False) is not True:
        return None
    root=Path(sys.executable).parent
    if not root.is_absolute() or str(root).startswith(("\\\\","//")):
        return None
    return root/"models"/MODEL_NAME

def bundled_model_dir():
    """Verified bundled path or None; never starts Vosk, downloads or falls back."""
    candidate=_fixed_candidate()
    if candidate is None:return None
    try:
        return str(_validate_bundled_tree(candidate.parent.parent))
    except (Rejected,OSError,ValueError,TypeError):
        return None

def verify_selected_bundled_path(directory):
    """Recheck when the selected local folder is our installed fixed resource."""
    candidate=_fixed_candidate()
    if candidate is None:return
    try:
        provided=Path(directory)
        same=(os.path.normcase(os.path.abspath(provided))==os.path.normcase(os.path.abspath(candidate)))
        if not same:
            same=(provided.resolve()==candidate.resolve())
    except (OSError,ValueError,TypeError):
        same=False
    if same and bundled_model_dir() is None:
        raise Rejected("Bundled offline wake model is missing or failed integrity verification; reinstall or choose a separate local model.")
