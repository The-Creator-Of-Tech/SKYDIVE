"""Explicit, offline installed-app self-test in a designated empty test folder.

It uses real GUI/owned native controls and actual file bytes. The caller selects
a synthetic empty directory; the test supplies the exact new output paths in
that directory instead of interacting with a human Save As chooser. No model,
network, microphone capture, system changes or arbitrary app automation occurs.
"""
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys
import tkinter as tk
from .__main__ import Console
from .session import Rejected
from .document_workflow import _selected_path, _parent_snapshot
from .win32 import set_dpi_awareness

def _test_directory(value):
    directory=Path(value)
    if (not directory.is_absolute() or not directory.is_dir()
            or not directory.name.startswith("AeroWorkbench-selftest-")
            or directory.is_symlink() or any(directory.iterdir())):
        raise Rejected("Choose an empty absolute AeroWorkbench-selftest-* directory.")
    if sys.platform == "win32":
        # Require a normal local path; never use a UNC/device path.
        import ntpath,re
        drive,_=ntpath.splitdrive(str(directory))
        if not re.fullmatch(r"[A-Za-z]:",drive):
            raise Rejected("Self-test directory must be a normal local path.")
    # Verify every ancestor, actual local drive type and ordinary path.
    _parent_snapshot(_selected_path(directory/"document.txt"))
    return directory

def _write_report(directory, report):
    with (directory/"report.json").open("x",encoding="utf-8",newline="\n") as stream:
        json.dump(report,stream,ensure_ascii=True,indent=2)
        stream.write("\n")

def run_selftest(directory_arg):
    try:
        directory=_test_directory(directory_arg)
    except (Rejected,OSError):
        return 2
    report={"result":"failed","frozen":bool(getattr(sys,"frozen",False)),
            "mode":"offline installed GUI test","checks":[],
            "human_file_dialog_tested":False,"live_provider_tested":False,
            "microphone_recording_tested":False}
    root=console=None
    try:
        set_dpi_awareness()
        # Import the packaged optional runtimes without opening any recording
        # stream or making any provider call. A Vosk model is still separate.
        for dependency in ("PIL","websockets","sounddevice","vosk"):
            importlib.import_module(dependency)
            report["checks"].append("bundled dependency imported: "+dependency)
        root=tk.Tk()
        console=Console(root)
        root.update()
        console.provider_setup("welcome")
        root.update()
        if not console.setup_dialog.dialog.winfo_exists():
            raise Rejected("Welcome wizard was not available.")
        console.setup_dialog.offline_button.invoke()
        root.update()
        if console.setup_dialog.dialog.winfo_exists() or console.provider.get()!="offline":
            raise Rejected("Offline welcome exit could not be verified.")
        report["checks"].append("actual setup wizard opened and continued offline")
        initial=console.start_document_workflow("Packaged synthetic document",confirmed=True)
        if initial.stage!="blank" or console.target.state()["note"]!="":
            raise Rejected("Actual native document was not blank.")
        report["checks"].append("new visible owned native document verified blank")

        for revision, text in enumerate(("Packaged offline first draft","Packaged offline revised draft"),1):
            console.capture()
            if console.frame is None:
                raise Rejected("Packaged native capture failed.")
            console.prompt.set("type "+text)
            console.request()
            if console.proposal is None or console.target.state()["note"] == text:
                raise Rejected("Proposal was not independently gated.")
            console.approve_button.invoke()
            root.update()
            progress=console.workflow.progress
            if (console.target.state()["note"]!=text or progress.revision!=revision
                    or progress.stage!=("drafted" if revision==1 else "revised")):
                raise Rejected("Native approved document revision did not verify.")
            report["checks"].append("verified actual native approved document revision "+str(revision))

        # CI explicitly designates this synthetic new path. Production UI uses
        # the real Save New Text dialog before calling the same saved-file gate.
        console.pause()
        result=console.save_selected_text(directory/"document.txt")
        expected=b"Packaged offline revised draft"
        if ((directory/"document.txt").read_bytes()!=expected or result.progress.stage!="saved"
                or result.sha256!=sha256(expected).hexdigest()):
            raise Rejected("Actual exported document verification failed.")
        report["document_sha256"]=result.sha256
        report["document_bytes"]=result.bytes_written
        report["checks"].append("exclusive actual document save, independent bytes/hash readback")
        try:
            console.save_selected_text(directory/"document.txt")
        except Rejected:
            if (directory/"document.txt").read_bytes()!=expected:
                raise Rejected("Existing output did not remain unchanged.")
        else:
            raise Rejected("Existing output was not rejected.")
        report["checks"].append("existing output protected from overwrite")

        console.resume()
        console.capture()
        console.prompt.set("click count")
        console.request()
        if console.proposal is None or console.target.state()["count"]!=0:
            raise Rejected("Native click was not independently gated.")
        console.approve_button.invoke()
        root.update()
        if console.target.state()["count"]!=1:
            raise Rejected("Actual native button click readback failed.")
        report["checks"].append("approved genuine native button click verified")
        frame=console.target.capture()
        with (directory/"workspace-evidence.png").open("xb") as stream:
            stream.write(frame.png)
        report["checks"].append("actual app-only native evidence image captured")
        console.stop()
        if console.proposal is not None:
            raise Rejected("Stop did not revoke proposal.")
        console.close()
        if not console.closed or console.workspace_target.proc.poll() is None:
            raise Rejected("Packaged console/native child did not close cleanly.")
        report["checks"].append("console and owned native child exited")
        report["result"]="passed"
    except Exception as exc:
        # Error class and bounded internal status only; no arbitrary provider
        # body, credentials, screen content or user data in the report.
        report["error_type"]=type(exc).__name__
        if isinstance(exc,Rejected):
            report["error"]=str(exc)[:300]
        if console is not None:
            try:
                if console.workspace_target:
                    console.workspace_target.close()
            except Exception:
                pass
        if root is not None:
            try:
                root.destroy()
            except tk.TclError:
                pass
    try:
        _write_report(directory,report)
    except OSError:
        return 3
    return 0 if report["result"]=="passed" else 1
