"""Disposable hosted test of installed real desktop controller, no user data.

This verifies startup/UI/hotkey and bundled native libraries, not a claim of
actual external app or provider acceptance. Native app cases run independently.
"""
import ctypes as C
from ctypes import wintypes as W
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import sys
import tkinter as tk
from PIL import Image
from .concurrent_controller import ConcurrentDesktopController as DesktopController
from .document_workflow import _selected_path
from .session import Rejected
from .win32 import set_dpi_awareness

def _test_directory(value):
    path=Path(value)
    if (os.environ.get("GITHUB_ACTIONS")!="true"
            or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted"
            or os.environ.get("AERO_DISPOSABLE_INSTALL_TEST")!="1"):
        raise Rejected("Installed self-test requires disposable hosted CI.")
    if (not path.is_absolute() or not path.is_dir() or not path.name.startswith("AeroWorkbench-selftest-")
            or path.is_symlink() or any(path.iterdir())):
        raise Rejected("Choose an empty designated hosted test directory.")
    _selected_path(path/"verified.txt")
    return path

def own_window_png(widget):
    """Capture only this process's visible Tk client; never desktop pixels."""
    from . import win32 as native
    hwnd=native.GetAncestor(widget.winfo_id(),2)
    rect=W.RECT()
    if (not hwnd or native.owner(hwnd)!=os.getpid() or not native.IsWindowVisible(hwnd)
            or not native.GetClientRect(hwnd,C.byref(rect))):
        raise Rejected("Floating controller identity could not be verified.")
    width,height=rect.right,rect.bottom
    if not 1<=width<=1600 or not 1<=height<=1200:
        raise Rejected("Unexpected floating window dimensions.")
    hdc=native.GetDC(hwnd)
    mem=bmp=old=None
    try:
        if not hdc:
            raise Rejected("Floating controller surface unavailable.")
        mem=native.CreateCompatibleDC(hdc)
        bmp=native.CreateCompatibleBitmap(hdc,width,height)
        if not mem or not bmp:
            raise Rejected("Floating evidence allocation failed.")
        old=native.SelectObject(mem,bmp)
        if not old or not native.PrintWindow(hwnd,mem,1):
            raise Rejected("Floating app-only capture unsupported.")
        native.SelectObject(mem,old)
        old=None
        info=native.BIH(C.sizeof(native.BIH),width,-height,1,32,0,width*height*4,0,0,0,0)
        data=C.create_string_buffer(width*height*4)
        if native.GetDIBits(hdc,bmp,0,height,data,C.byref(info),0)!=height:
            raise Rejected("Floating evidence readback failed.")
        image=Image.frombytes("RGB",(width,height),data.raw,"raw","BGRX")
        if all(lo==hi for lo,hi in image.getextrema()):
            raise Rejected("Floating app-only evidence was blank.")
        out=io.BytesIO()
        image.save(out,format="PNG")
        return out.getvalue()
    finally:
        if old and mem:
            native.SelectObject(mem,old)
        if bmp:
            native.DeleteObject(bmp)
        if mem:
            native.DeleteDC(mem)
        if hdc:
            native.ReleaseDC(hwnd,hdc)

def own_bar_png(controller):
    return own_window_png(controller.bar.window)

def run_selftest(directory_value):
    try:
        directory=_test_directory(directory_value)
    except (Rejected,OSError):
        return 2
    report={"result":"failed","frozen":bool(getattr(sys,"frozen",False)),
            "mode":"real desktop controller installed lifecycle",
            "actual_native_external_apps_tested":False,
            "real_provider_tested":False,"microphone_recording_tested":False,
            "checks":[]}
    root=controller=None
    try:
        # Never use any ambient provider credential in hosted lifecycle testing.
        os.environ.pop("GEMINI_API_KEY",None)
        set_dpi_awareness()
        for dependency in ("PIL","websockets","sounddevice","vosk",
                           "comtypes.gen.UIAutomationClient","skydive_assist.desktop_native"):
            importlib.import_module(dependency)
            report["checks"].append("installed dependency imported: "+dependency)
        root=tk.Tk()
        controller=DesktopController(root)
        root.update()
        if root.winfo_viewable() or not controller.bar.visible:
            raise Rejected("Real desktop controller did not start as primary floating surface.")
        if not controller.hotkey.available:
            raise Rejected("Global emergency stop registration unavailable; task execution disabled.")
        report["checks"].append("actual floating controller visible; global emergency shortcut registered")
        controller.show_panel()
        root.update()
        if not root.winfo_viewable() or not controller.panel_native_button.winfo_viewable():
            raise Rejected("Regular accessible controls and local task test button did not become visible.")
        report["checks"].append("actual regular accessible controls and local diagnostic button visible")
        if (not controller.panel_command_button.winfo_viewable() or not controller.panel_command_button.instate(["disabled"])
                or controller.command_turn is not None):
            raise Rejected("Optional command-turn control was not visible and disabled before explicit Live consent.")
        report["checks"].append("actual optional hold-to-command button visible but disabled, no gate or microphone initialized")
        if not controller.panel_semantic_button.winfo_viewable():
            raise Rejected("Actual read-only explorer entry is not visible.")
        controller.panel_semantic_button.invoke()
        root.update()
        explorer=controller.semantic_panel
        if (not explorer or not explorer.window.winfo_viewable() or explorer.target is not None
                or explorer.frame is not None or not explorer.ask_button.instate(["disabled"])):
            raise Rejected("Actual explorer did not open in a no-capture/no-upload state.")
        explorer.close()
        root.update()
        if not controller.panel_agent_button.winfo_viewable():
            raise Rejected("Actual dynamic navigation entry not visible.")
        controller.panel_agent_button.invoke()
        root.update()
        agent=controller.agent_panel
        if (not agent or not agent.window.winfo_viewable() or agent.target is not None
                or agent.frame is not None or not agent.ask_button.instate(["disabled"])
                or agent.pinned or agent.budget_var.get()!="8" or agent.ttl_var.get()!="120"
                or agent.review_unknown.get() or agent.review_effects.get() or agent.draft_mode.get()
                or not agent.draft_button.instate(["disabled"])):
            raise Rejected("Actual agent UI did not open in no-target/no-dispatch state.")
        def agent_visible(widget):
            canvas=agent.content_canvas
            return (widget.winfo_viewable() and canvas.winfo_viewable()
                    and widget.winfo_rooty()>=canvas.winfo_rooty()
                    and widget.winfo_rooty()+widget.winfo_height()<=canvas.winfo_rooty()+canvas.winfo_height())
        agent.content_canvas.yview_moveto(0.0)
        root.update()
        if not agent_visible(agent.workspace_button):
            raise Rejected("Actual reviewed local workspace output entry is not visible.")
        agent.content_canvas.yview_moveto(1.0)
        root.update()
        if not agent_visible(agent.draft_button):
            raise Rejected("Actual lower scoped task controls are not reachable by scrolling.")
        agent.content_canvas.yview_moveto(0.0)
        root.update()
        agent.workspace_button.invoke()
        root.update()
        output=agent.workspace_panel
        if (not output or not output.window.winfo_viewable() or output.root_path is not None
                or not output.create_button.instate(["disabled"]) or controller._busy()):
            raise Rejected("Local workspace output opened with unexpected authority.")
        try:
            data=own_window_png(output.window)
            with (directory/"workspace-output-evidence.png").open("xb") as stream:
                stream.write(data)
            report["workspace_output_image_sha256"]=hashlib.sha256(data).hexdigest()
        except Rejected:
            report["workspace_output_image_available"]=False
        output.close()
        report["checks"].append("actual reviewed local new-item panel visible; no root, no create authority, no upload")
        agent.close()
        root.update()
        report["checks"].append("actual dynamic navigation agent opens with no selected target and no action authority")
        report["checks"].append("actual scoped multi-app agent defaults: no pinned apps, finite budget, conditional extra review/draft off")

        report["checks"].append("actual ordinary read-only explorer opens locally with no selected image and provider submission disabled")
        controller.show_bar()
        root.update()
        if root.winfo_viewable() or not controller.bar.visible:
            raise Rejected("Returning to compact controller did not restore normal primary surface.")
        try:
            data=own_bar_png(controller)
            with (directory/"floating-evidence.png").open("xb") as stream:
                stream.write(data)
            report["floating_image_sha256"]=hashlib.sha256(data).hexdigest()
        except Rejected:
            report["floating_image_available"]=False
        controller.bar.set_input("synthetic request without selected app")
        controller.bar.submit_button.invoke()
        root.update()
        if controller.target is not None or controller._busy():
            raise Rejected("Task without a selected app was not blocked.")
        if controller.bar.input_var.get()!="synthetic request without selected app":
            raise Rejected("Rejected request was lost from the floating input.")
        report["checks"].append("actual floating input refuses unauthorized no-target task and preserves text")
        controller.settings()
        root.update()
        if not controller.setup or not controller.setup.dialog.winfo_exists():
            raise Rejected("Actual provider settings wizard did not open.")
        controller.setup.offline_button.invoke()
        root.update()
        from .provider_credentials import get_session_key
        if get_session_key():
            raise Rejected("Unexpected provider key.")
        report["checks"].append("actual settings wizard accepts offline close without provider call")
        # The primary Start now opens the explicitly scoped Talk & Act
        # workflow; missing provider configuration must still expose the
        # same readable diagnostic before any consent/media/task begins.
        controller.bar._buttons["live"].invoke()
        root.update()
        if ("LIVE-KEY" not in controller.status.get() or controller.target is not None
                or controller._busy() or not controller.bar._expanded or controller._media_busy()
                or controller.control_session is not None or controller.command_turn is not None):
            raise Rejected("Primary Start missing-key route or expanded diagnosis was not verified.")
        report["checks"].append("actual Start button without a key reaches explicit key diagnostic; no microphone/provider/control opened")
        # Preserve the independent standalone voice-chat missing-key route
        # through its real visible control, not a call to a mocked method.
        controller.show_panel()
        root.update()
        if not controller.panel_voice_chat_button.winfo_viewable():
            raise Rejected("Standalone Voice chat control was not visible.")
        controller.panel_voice_chat_button.invoke()
        root.update()
        if ("LIVE-KEY" not in controller.status.get() or controller.target is not None
                or controller._busy() or not controller.bar._expanded or controller._media_busy()
                or controller.control_session is not None or controller.command_turn is not None):
            raise Rejected("Standalone Live missing-key route or expanded diagnosis was not verified.")
        report["checks"].append("actual standalone Voice chat button also refuses missing key before media")
        controller.show_bar()
        root.update()
        try:
            data=own_bar_png(controller)
            with (directory/"floating-live-diagnostic.png").open("xb") as stream:
                stream.write(data)
            report["live_missing_key_image_sha256"]=hashlib.sha256(data).hexdigest()
        except Rejected:
            report["live_missing_key_image_available"]=False
        controller.bar._buttons["stop"].invoke()
        root.update()
        if not controller.cancel.is_set():
            raise Rejected("Visible Stop did not disarm the controller.")
        report["checks"].append("actual visible Stop disarms controller")
        controller.close()
        if controller.hotkey.available:
            raise Rejected("Global stop shortcut was not released on exit.")
        report["checks"].append("actual floating controller exits and unregisters shortcut")
        report["result"]="passed"
    except Exception as exc:
        report["error_type"]=type(exc).__name__
        if isinstance(exc,Rejected):
            report["error"]=str(exc)[:300]
        if controller:
            try:
                controller.close()
            except Exception:
                pass
        if root:
            try:
                root.destroy()
            except tk.TclError:
                pass
    try:
        with (directory/"report.json").open("x",encoding="utf-8",newline="\n") as stream:
            json.dump(report,stream,indent=2)
            stream.write("\n")
    except OSError:
        return 3
    return 0 if report["result"]=="passed" else 1
