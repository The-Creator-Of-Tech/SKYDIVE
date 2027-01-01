"""Exact app credential: Windows current-user Credential Manager, memory-only use.

No key enumeration, files, config, command line, shared environment writes, or
network use. See Microsoft WinCred CredReadW/CredWriteW/CredDeleteW documentation.
"""
import ctypes as C
from ctypes import wintypes as W
import os
import sys
import threading
from .session import Rejected

_TARGET = "AeroWorkbench/SKYDIVE/Gemini/v1"
_GENERIC=1
_LOCAL_MACHINE=2  # current user persists on this computer; not enterprise roaming
_NOT_FOUND=1168
_key=None
_lock=threading.RLock()
_status=""

class _Credential(C.Structure):
    _fields_=[("Flags",W.DWORD),("Type",W.DWORD),("TargetName",W.LPWSTR),
              ("Comment",W.LPWSTR),("LastWritten",W.FILETIME),("CredentialBlobSize",W.DWORD),
              ("CredentialBlob",C.POINTER(C.c_ubyte)),("Persist",W.DWORD),
              ("AttributeCount",W.DWORD),("Attributes",C.c_void_p),
              ("TargetAlias",W.LPWSTR),("UserName",W.LPWSTR)]

def _validate(key):
    if not isinstance(key,str):
        raise Rejected("Enter your own Gemini API key.")
    key=key.strip()
    if not 8<=len(key)<=512 or not key.isascii() or any(not c.isprintable() or c.isspace() for c in key):
        raise Rejected("Enter a valid key without spaces. You can continue offline.")
    return key

def _vault():
    if sys.platform!="win32":
        raise Rejected("Windows secure credential storage unavailable.")
    try:
        from . import read_only_window as checks
        checks._check_token(checks._GetCurrentProcess())
        return _WindowsVault()
    except Exception:
        raise Rejected("Windows secure credential storage unavailable for this session.") from None

class _WindowsVault:
    """No public target parameter; native calls always address the exact app target."""
    target=_TARGET
    def __init__(self):
        lib=C.WinDLL("Advapi32.dll",use_last_error=True)
        ptr=C.POINTER(_Credential)
        self._read=lib.CredReadW
        self._read.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.POINTER(ptr)]
        self._read.restype=W.BOOL
        self._write=lib.CredWriteW
        self._write.argtypes=[ptr,W.DWORD]
        self._write.restype=W.BOOL
        self._delete=lib.CredDeleteW
        self._delete.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD]
        self._delete.restype=W.BOOL
        self._free=lib.CredFree
        self._free.argtypes=[C.c_void_p]
        self._free.restype=None
    def read(self):
        result=C.POINTER(_Credential)()
        if not self._read(self.target,_GENERIC,0,C.byref(result)):
            if C.get_last_error()==_NOT_FOUND:
                return None
            raise Rejected("Could not load the remembered Gemini key.")
        try:
            data=result.contents
            if (data.Type!=_GENERIC or data.TargetName!=self.target
                    or data.Persist!=_LOCAL_MACHINE or not 8<=data.CredentialBlobSize<=512
                    or not data.CredentialBlob):
                raise Rejected("Remembered Gemini key is unavailable or invalid.")
            try:
                return _validate(C.string_at(data.CredentialBlob,data.CredentialBlobSize).decode("ascii"))
            except (UnicodeError,Rejected):
                raise Rejected("Remembered Gemini key is unavailable or invalid.") from None
        finally:
            self._free(result)
    def write(self,key):
        key=_validate(key)
        buf=(C.c_ubyte*len(key)).from_buffer_copy(key.encode("ascii"))
        try:
            entry=_Credential(Type=_GENERIC,TargetName=self.target,CredentialBlobSize=len(key),
                              CredentialBlob=buf,Persist=_LOCAL_MACHINE,UserName="Aero Workbench")
            if not self._write(C.byref(entry),0):
                raise Rejected("Windows did not save the Gemini key.")
        finally:
            C.memset(buf,0,len(key))
    def delete(self):
        if not self._delete(self.target,_GENERIC,0) and C.get_last_error()!=_NOT_FOUND:
            raise Rejected("Could not remove the remembered Gemini key.")

def get_session_key():
    with _lock:
        # Preserve callers that deliberately supply legacy environment input;
        # the UI and vault never put keys there.
        return _key if _key is not None else os.environ.get("GEMINI_API_KEY","")

def set_session_key(key):
    global _key,_status
    value=_validate(key)
    with _lock:
        _key=value
        _status="Current key is session-only; previously remembered key remains unchanged."
        # Prevent an old inherited credential from surviving a new explicit
        # local UI configuration in this process.
        os.environ.pop("GEMINI_API_KEY",None)

def clear_session_key():
    global _key,_status
    with _lock:
        _key=None
        _status=""
        os.environ.pop("GEMINI_API_KEY",None)

def credential_status():
    with _lock:
        return _status

def load_remembered_key():
    """Normal startup: explicit app-saved key before external env fallback.

    An inherited environment value is not an app credential or a prior
    in-process user choice. Query only the exact app vault target first on
    Windows. Never save an environment value implicitly; if the vault read
    fails, do not mistake an inherited stale key for the saved credential.
    """
    global _key,_status
    with _lock:
        if _key is not None:
            return
        if sys.platform!="win32":
            # No Windows vault on this platform; legacy explicit environment
            # configuration remains available, with no persistence.
            if get_session_key():_status="External environment key available for this session only; not saved."
            return
        try:
            key=_vault().read()
            if key is not None:
                set_session_key(key)
                _status="Remembered Gemini key loaded from Windows Credential Manager."
            elif get_session_key():
                _status="No remembered key found. External environment key available for this session only; not saved."
            else:
                _status=""
        except Exception:
            # Fail closed for this app process only. The empty sentinel
            # prevents get_session_key from reviving inherited credentials.
            _key=""
            os.environ.pop("GEMINI_API_KEY",None)
            _status="Remembered key could not be loaded; external key not selected. Enter your key or continue offline."

def remember_key(key):
    """Explicit user clicked Save. Never store an invalid or unapproved key."""
    global _status
    value=_validate(key)
    with _lock:
        try:
            _vault().write(value)
        except Exception:
            _status="Secure save failed. The previous saved key, if any, was not confirmed changed."
            raise Rejected(_status) from None
        set_session_key(value)
        _status="Gemini key securely remembered on this Windows user account."

def forget_key():
    """Explicit Forget: clear session regardless of exact vault deletion outcome."""
    global _status
    with _lock:
        clear_session_key()
        # On non-Windows, no vault was available to save a key.
        if sys.platform!="win32":
            _status=""
            return
        try:
            _vault().delete()
            _status="Remembered Gemini key removed."
        except Exception:
            _status="Session key cleared, but Windows could not confirm deletion. The key may remain saved."
            raise Rejected(_status) from None
