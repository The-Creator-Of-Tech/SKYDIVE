"""Build-only extraction of the exact official Apache-2.0 Vosk model.

No network or runtime downloads here. The caller obtains the pinned official
archive during packaging into its disposable build directory. Every original
regular file is preserved unchanged, including any upstream notices.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import zipfile

MODEL="vosk-model-small-en-us-0.15"
ARCHIVE_SHA256="30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
OFFICIAL_URL=f"https://alphacephei.com/vosk/models/{MODEL}.zip"
_MAX_ARCHIVE=80*1024*1024
_MAX_EXPANDED=256*1024*1024
_MAX_ENTRIES=256
_REQUIRED={"am/final.mdl","conf/model.conf","conf/mfcc.conf","graph/HCLr.fst","graph/Gr.fst"}
_DOS_DEVICES={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}


def _valid_part(part):
    return (bool(re.fullmatch(r"[A-Za-z0-9_. -]{1,120}",part)) and part not in (".","..")
            and not part.endswith((" ",".")) and part.split(".",1)[0].rstrip(" .").upper() not in _DOS_DEVICES)


def _entries(archive):
    """Validate the complete ZIP metadata before creating any model files."""
    infos=archive.infolist()
    if not 1<=len(infos)<=_MAX_ENTRIES:
        raise ValueError("Unexpected wake model archive entry count.")
    found={};parsed=[];expanded=0
    for info in infos:
        name=info.filename
        if (getattr(info,"orig_filename",name)!=name or not name or len(name)>300 or "\\" in name
                or info.flag_bits&1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)):
            raise ValueError("Unsafe or unsupported wake model archive entry.")
        directory=info.is_dir()
        parts=(name[:-1] if directory else name).split("/")
        if (not all(_valid_part(p) for p in parts) or parts[0]!=MODEL
                or (len(parts)==1 and not directory)):
            raise ValueError("Wake model archive escaped its exact versioned directory.")
        # Reject links, Unix special file types and Windows reparse points.
        mode=(info.external_attr>>16)&0xffff
        allowed_type=stat.S_IFDIR if directory else stat.S_IFREG
        if stat.S_IFMT(mode) not in (0,allowed_type) or info.external_attr&0x400:
            raise ValueError("Wake model archive contains an unsafe file type.")
        if type(info.file_size) is not int or info.file_size<0 or (directory and info.file_size):
            raise ValueError("Invalid wake model archive entry size.")
        expanded+=info.file_size
        if expanded>_MAX_EXPANDED:
            raise ValueError("Wake model archive expanded size exceeded review bounds.")
        relative="/".join(parts[1:]);key=relative.casefold()
        if key in found:
            raise ValueError("Duplicate case-insensitive wake model archive entry.")
        found[key]=(directory,relative)
        parsed.append((info,parts[1:],relative))
    # Ensure descendants cannot alias a file or a differently cased directory
    # even if the ZIP uses implicit directories rather than explicit entries.
    paths={}
    for info,parts,relative in parsed:
        for n in range(1,len(parts)+1):
            actual="/".join(parts[:n]);key=actual.casefold();directory=n<len(parts) or info.is_dir()
            prior=paths.get(key)
            if prior is not None and prior!=(actual,directory):
                raise ValueError("Wake model archive directory alias or file collision.")
            paths[key]=(actual,directory)
    actual_files={relative:info.file_size for info,_,relative in parsed if not info.is_dir()}
    if not _REQUIRED<=actual_files.keys() or not all(actual_files[name]>0 for name in _REQUIRED):
        raise ValueError("Expected official wake model components are absent.")
    return parsed


def extract_bundle(archive_path, app_dir):
    archive_path=Path(archive_path);app_dir=Path(app_dir)
    if not archive_path.is_file() or archive_path.is_symlink():
        raise ValueError("Exact official Vosk wake model archive checksum mismatch.")
    # Hash and parse the same opened file object; no reopen gap between
    # checksum validation and ZIP metadata parsing.
    with archive_path.open("rb") as source:
        if not 1<=os.fstat(source.fileno()).st_size<=_MAX_ARCHIVE or hashlib.file_digest(source,"sha256").hexdigest()!=ARCHIVE_SHA256:
            raise ValueError("Exact official Vosk wake model archive checksum mismatch.")
        source.seek(0)
        _extract_verified(source,app_dir)


def _extract_verified(source,app_dir):
    if not app_dir.is_dir() or app_dir.is_symlink():
        raise ValueError("Expected isolated frozen application staging directory.")
    models=app_dir/"models"
    if models.exists() or models.is_symlink():
        raise ValueError("Refusing to overwrite existing application model data.")
    with zipfile.ZipFile(source) as archive:
        parsed=_entries(archive)
        model=models/MODEL
        model.mkdir(parents=True,exist_ok=False)
        files={}
        for info,parts,relative in parsed:
            output=model.joinpath(*parts)
            if info.is_dir():
                output.mkdir(parents=True,exist_ok=True)
                continue
            output.parent.mkdir(parents=True,exist_ok=True)
            digest=hashlib.sha256();written=0
            with archive.open(info,"r") as source,output.open("xb") as dest:
                while block:=source.read(1024*1024):
                    written+=len(block)
                    if written>info.file_size:
                        raise ValueError("Wake model archive entry exceeded validated size.")
                    dest.write(block);digest.update(block)
            if written!=info.file_size:
                raise ValueError("Wake model archive entry length mismatch.")
            files[relative]=digest.hexdigest()
        # Manifest is a sibling, not a modification of the original model.
        # This detects accidental installed-model corruption; it is not an
        # authenticity signature against a hostile user who can edit both.
        manifest={"model":MODEL,"archive_sha256":ARCHIVE_SHA256,"files":files}
        with (models/(MODEL+".sha256.json")).open("x",encoding="utf-8",newline="\n") as out:
            json.dump(manifest,out,sort_keys=True,indent=2);out.write("\n")
    print(f"Bundled exact official offline model {MODEL}: {len(files)} unchanged files, archive SHA-256 {ARCHIVE_SHA256}.")


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("Usage: bundle_wake_model.py <pinned vendor ZIP> <isolated frozen app staging directory>")
    extract_bundle(sys.argv[1],sys.argv[2])
