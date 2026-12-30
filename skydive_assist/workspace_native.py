"""Windows-only, user-selected workspace creation with pinned native handles.

This is a deliberately narrow capability, not a general filesystem API.
Only one new child directory or UTF-8 .txt file per operation is supported.
Every name is a single validated component passed relative to a live directory
handle; no fallback to path-based creation or traversal. Local fixed NTFS only.
The OS enforces ACLs. No privilege elevation, overwrite, delete, rename, or
opening existing files for content. Handles exclude delete-sharing while held.
Concurrent external changes after dispatch are not reversible; report failure
without retry or cleanup if an exclusive creation has already occurred.

API contracts:
https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntcreatefile
https://learn.microsoft.com/en-us/windows/win32/fileio/obtaining-a-handle-to-a-directory
https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew
"""
from hashlib import sha256 as _sha256
import ctypes as C
from ctypes import wintypes as W
import ntpath
import re
import sys
import threading
import unicodedata

from .session import Rejected
from .win32 import bind
from .workspace_output import WorkspaceEvidence, validate_parts, validate_text, _cancel_check, _UNCERTAIN

_RESERVED = re.compile(r"(?i)^(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)(?:\.|$)")
_INVALID_ROOT = re.compile(r'[<>:"/\\|?*~\x00-\x1f]')


def _valid_name(name, *, root=False):
    # Recheck every native single-name argument independently, including
    # existing user-selected root components. Reject alternate spellings,
    # non-printable Unicode, reserved names and DOS path syntax.
    return (type(name) is str and 0 < len(name) <= (255 if root else 128)
            and name.isprintable() and unicodedata.normalize("NFC",name) == name
            and not name.startswith((" ", ".")) and not name.endswith((" ", "."))
            and not _RESERVED.match(name) and not _INVALID_ROOT.search(name))


def _root_components(path):
    if type(path) is not str or len(path) > 1024:
        raise Rejected("Select an ordinary absolute Windows workspace folder.")
    # Tk's trusted folder dialog may spell separators with forward slashes.
    # Convert only separators, never collapse dots, duplicates or aliases.
    path = path.replace("/", "\\")
    drive, tail = ntpath.splitdrive(path)
    if not re.fullmatch(r"[A-Za-z]:", drive) or not tail.startswith("\\") or tail.startswith("\\\\"):
        raise Rejected("Workspace must be a local absolute drive folder.")
    # A selected drive itself is too broad; require a non-empty subdirectory.
    parts = tuple(tail[1:].split("\\"))
    if not all(_valid_name(part, root=True) for part in parts):
        raise Rejected("Workspace folder has an invalid, aliased or reserved component.")
    return drive.upper() + "\\", parts


# Native structures declared explicitly; never infer layouts from arbitrary
# provider or user data. Windows-only calls are not even bound on Linux.
class _UnicodeString(C.Structure):
    _fields_ = [("Length", W.USHORT), ("MaximumLength", W.USHORT),
                ("Buffer", C.POINTER(C.c_wchar))]
class _ObjectAttributes(C.Structure):
    _fields_ = [("Length", W.ULONG), ("RootDirectory", W.HANDLE),
                ("ObjectName", C.POINTER(_UnicodeString)), ("Attributes", W.ULONG),
                ("SecurityDescriptor", C.c_void_p), ("SecurityQualityOfService", C.c_void_p)]
class _Status(C.Union):
    _fields_ = [("Status", W.LONG), ("Pointer", C.c_void_p)]
class _IoStatus(C.Structure):
    _fields_ = [("u", _Status), ("Information", C.c_size_t)]
class _HandleInfo(C.Structure):
    _fields_ = [("attributes", W.DWORD), ("created", W.FILETIME), ("accessed", W.FILETIME),
                ("modified", W.FILETIME), ("serial", W.DWORD), ("size_high", W.DWORD),
                ("size_low", W.DWORD), ("links", W.DWORD), ("index_high", W.DWORD),
                ("index_low", W.DWORD)]


_FILE_READ_DATA = 0x1
_FILE_WRITE_DATA = 0x2
_FILE_TRAVERSE = 0x20
_FILE_READ_ATTRIBUTES = 0x80
_SYNCHRONIZE = 0x100000
_DIR_ACCESS = _FILE_READ_DATA | _FILE_TRAVERSE | _FILE_READ_ATTRIBUTES | _SYNCHRONIZE
_SHARE_READ_WRITE = 3  # not FILE_SHARE_DELETE
_FILE_OPEN = 1
_FILE_CREATE = 2
_FILE_OPENED = 1
_FILE_CREATED = 2
_FILE_DIRECTORY_FILE = 1
_FILE_SYNCHRONOUS_IO_NONALERT = 0x20
_FILE_NON_DIRECTORY_FILE = 0x40
_FILE_OPEN_REPARSE_POINT = 0x00200000
_OBJ_CASE_INSENSITIVE = 0x40
_OBJ_DONT_REPARSE = 0x1000
_FILE_ATTRIBUTE_DIRECTORY = 0x10
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400

if sys.platform == "win32":
    k = C.WinDLL("kernel32",use_last_error=True)
    n = C.WinDLL("ntdll",use_last_error=True)
    _CreateFile = bind(k,"CreateFileW",W.HANDLE,W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,
                       W.DWORD,W.DWORD,W.HANDLE)
    _Close = bind(k,"CloseHandle",W.BOOL,W.HANDLE)
    _DriveType = bind(k,"GetDriveTypeW",W.UINT,W.LPCWSTR)
    _Info = bind(k,"GetFileInformationByHandle",W.BOOL,W.HANDLE,C.POINTER(_HandleInfo))
    _FinalPath = bind(k,"GetFinalPathNameByHandleW",W.DWORD,W.HANDLE,W.LPWSTR,W.DWORD,W.DWORD)
    _VolumeInfo = bind(k,"GetVolumeInformationByHandleW",W.BOOL,W.HANDLE,W.LPWSTR,W.DWORD,
                       C.POINTER(W.DWORD),C.POINTER(W.DWORD),C.POINTER(W.DWORD),W.LPWSTR,W.DWORD)
    _NtCreateFile = bind(n,"NtCreateFile",W.LONG,C.POINTER(W.HANDLE),W.DWORD,
                         C.POINTER(_ObjectAttributes),C.POINTER(_IoStatus),C.c_void_p,
                         W.ULONG,W.ULONG,W.ULONG,W.ULONG,C.c_void_p,W.ULONG)
    _Write = bind(k,"WriteFile",W.BOOL,W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p)
    _Read = bind(k,"ReadFile",W.BOOL,W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p)
    _Seek = bind(k,"SetFilePointerEx",W.BOOL,W.HANDLE,C.c_longlong,
                 C.POINTER(C.c_longlong),W.DWORD)
    _Flush = bind(k,"FlushFileBuffers",W.BOOL,W.HANDLE)
_INVALID_HANDLE = C.c_void_p(-1).value


def _good_handle(handle):
    return handle not in (None,0,_INVALID_HANDLE)


def _close(handle):
    if _good_handle(handle):
        _Close(handle)


def _native_info(handle, *, directory):
    info = _HandleInfo()
    if not _Info(handle,C.byref(info)):
        raise Rejected("Workspace object identity could not be verified.")
    if (bool(info.attributes & _FILE_ATTRIBUTE_DIRECTORY) != directory
            or info.attributes & _FILE_ATTRIBUTE_REPARSE_POINT):
        raise Rejected("Workspace object is a link, junction or unexpected type.")
    identity = (info.serial,(info.index_high<<32)|info.index_low)
    if not identity[1] or (not directory and info.links != 1):
        raise Rejected("Workspace object identity or link count is ambiguous.")
    return identity,(info.size_high<<32)|info.size_low


def _canonical(handle, expected):
    buf = C.create_unicode_buffer(32768)
    count = _FinalPath(handle,buf,len(buf),0)
    if not 0 < count < len(buf):
        raise Rejected("Workspace object's canonical native path could not be verified.")
    actual = buf.value
    # Only drive letter casing differs harmlessly. Every descendant name
    # must be the exact canonical spelling, not a short-name alias.
    prefix = "\\\\?\\"
    if (not actual.startswith(prefix) or len(actual) < 7 or
            actual[4:6].upper() != expected[:2].upper() or actual[6:] != expected[2:]):
        raise Rejected("Workspace object's canonical path differs from the approved path.")


def _root_drive(drive):
    if _DriveType(drive) != 3:  # verified fixed local drive only
        raise Rejected("Workspace needs a local fixed NTFS drive.")
    handle = _CreateFile(drive,_DIR_ACCESS,_SHARE_READ_WRITE,None,3,
                         0x02000000|_FILE_OPEN_REPARSE_POINT,None)
    if not _good_handle(handle):
        raise Rejected("Workspace volume root could not be opened.")
    try:
        identity,_ = _native_info(handle,directory=True)
        _canonical(handle,drive)
        fs = C.create_unicode_buffer(64)
        if not _VolumeInfo(handle,None,0,None,None,None,fs,len(fs)) or fs.value.upper() != "NTFS":
            raise Rejected("Workspace needs a verified local NTFS volume.")
        return handle,identity
    except BaseException:
        _close(handle)
        raise


def _child(parent, name, *, create, directory):
    # Exactly one name component. No paths are passed to the native API.
    if not _valid_name(name,root=True):
        raise Rejected("Workspace child name is invalid.")
    length = len(name.encode("utf-16-le","strict"))
    buf = C.create_unicode_buffer(name,length//2+1)
    value = _UnicodeString(length,length+2,buf)
    attrs = _ObjectAttributes(C.sizeof(_ObjectAttributes),parent,C.pointer(value),
                              _OBJ_CASE_INSENSITIVE|_OBJ_DONT_REPARSE,None,None)
    ios = _IoStatus()
    result = W.HANDLE()
    desired = _DIR_ACCESS if directory else (_FILE_READ_DATA|_FILE_WRITE_DATA|_FILE_READ_ATTRIBUTES|_SYNCHRONIZE)
    options = _FILE_SYNCHRONOUS_IO_NONALERT
    if create and directory:
        # FILE_DIRECTORY_FILE is documented for FILE_CREATE. The no-reparse
        # OBJECT_ATTRIBUTES flag and exclusive creation prevent following an
        # existing target; verify the returned directory handle immediately.
        options |= _FILE_DIRECTORY_FILE
    else:
        options |= _FILE_OPEN_REPARSE_POINT
        if not directory:
            options |= _FILE_NON_DIRECTORY_FILE
    status = _NtCreateFile(C.byref(result),desired,C.byref(attrs),C.byref(ios),None,
                           0,_SHARE_READ_WRITE if directory else 0,
                           _FILE_CREATE if create else _FILE_OPEN,options,None,0)
    if status != 0 or not _good_handle(result.value):
        _close(result.value)
        raise Rejected("Workspace child open or exclusive create was refused; no retry.")
    if ios.Information != (_FILE_CREATED if create else _FILE_OPENED):
        _close(result.value)
        raise Rejected("Workspace native operation returned unexpected disposition; inspect manually.")
    return result.value


def _write_and_read(handle, data, guard):
    count = W.DWORD()
    if data:
        buf = C.create_string_buffer(data,len(data))
        guard()
        if not _Write(handle,buf,len(data),C.byref(count),None) or count.value != len(data):
            raise Rejected("Workspace file write incomplete; inspect new file manually. No retry.")
    guard()
    if not _Flush(handle):
        raise Rejected("Workspace file flush failed; inspect new file manually.")
    guard()
    if not _Seek(handle,0,None,0):
        raise Rejected("Workspace file flush or rewind failed; inspect new file manually.")
    output = C.create_string_buffer(len(data)+1)
    count = W.DWORD()
    guard()
    if not _Read(handle,output,len(data)+1,C.byref(count),None):
        raise Rejected("Workspace file readback failed; inspect new file manually.")
    readback = output.raw[:count.value]
    if readback != data or count.value != len(data):
        raise Rejected("Workspace file readback differs from requested bytes; inspect manually.")
    return readback


class WorkspaceRoot:
    """Pinned chosen folder. Construct only from trusted local UI selection."""
    def __init__(self,root_path):
        drive,parts = _root_components(root_path)
        if sys.platform != "win32":
            raise Rejected("Native workspace creation requires Windows; no simulated filesystem.")
        self._lock = threading.RLock()
        self._chain = []
        self._closed = False
        self._path = drive
        try:
            handle, identity = _root_drive(drive)
            self._chain.append((handle,identity,drive))
            for name in parts:
                handle = _child(self._chain[-1][0],name,create=False,directory=True)
                self._path = ntpath.join(self._path,name)
                try:
                    identity,_ = _native_info(handle,directory=True)
                    if identity[0] != self._chain[0][1][0]:
                        raise Rejected("Workspace directory crossed the approved volume.")
                    _canonical(handle,self._path)
                except BaseException:
                    _close(handle)
                    raise
                self._chain.append((handle,identity,self._path))
            self._verify_chain(self._chain)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        if self._closed:
            raise Rejected("Workspace session is closed.")
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        with self._lock:
            self._closed = True
            for handle,_,_ in reversed(self._chain):
                _close(handle)
            self._chain.clear()

    @property
    def root_path(self):
        return self._path

    def check(self):
        with self._lock:
            if self._closed:
                raise Rejected("Workspace session is closed.")
            self._verify_chain(self._chain)
        return True

    def _verify_chain(self,chain):
        for handle,identity,path in chain:
            current,_ = _native_info(handle,directory=True)
            if current != identity:
                raise Rejected("Pinned workspace directory identity changed.")
            _canonical(handle,path)

    def _create(self,parts,data,cancelled):
        directory = data is None
        validate_parts(parts,"directory" if directory else "text")
        if not all(_valid_name(part) for part in parts):
            raise Rejected("Workspace contains a noncanonical native child name.")
        if not callable(cancelled):
            raise Rejected("Workspace action needs a cancellation check.")

        def guard():
            _cancel_check(cancelled)
        with self._lock:
            if self._closed:
                raise Rejected("Workspace session is closed.")
            chain = list(self._chain)
            temporary = []
            leaf = None
            attempted = False
            try:
                guard()
                self._verify_chain(chain)
                for name in parts[:-1]:
                    guard()
                    handle = _child(chain[-1][0],name,create=False,directory=True)
                    temporary.append(handle)
                    identity,_ = _native_info(handle,directory=True)
                    if identity[0] != chain[0][1][0]:
                        raise Rejected("Workspace child crossed the approved volume.")
                    path = ntpath.join(chain[-1][2],name)
                    _canonical(handle,path)
                    chain.append((handle,identity,path))
                self._verify_chain(chain)
                path = ntpath.join(chain[-1][2],parts[-1])
                # Check immediately before the mutating call. Native creation
                # already dispatched cannot be undone by later cancellation.
                guard()
                attempted = True
                leaf = _child(chain[-1][0],parts[-1],create=True,directory=directory)
                identity,size = _native_info(leaf,directory=directory)
                if identity[0] != chain[0][1][0]:
                    raise Rejected("New workspace object crossed the approved volume; inspect manually.")
                _canonical(leaf,path)
                guard()
                if not directory:
                    if size != 0:
                        raise Rejected("New workspace file was not empty; inspect manually.")
                    readback = _write_and_read(leaf,data,guard)
                    final_identity,final_size = _native_info(leaf,directory=False)
                    if final_identity != identity or final_size != len(data):
                        raise Rejected("Workspace file identity or length differed after readback.")
                    evidence = WorkspaceEvidence(parts,"text",len(readback),_sha256(readback).hexdigest())
                else:
                    # FILE_CREATED, exact native type/identity/canonical path
                    # prove exclusive directory creation. Size=0 denotes no
                    # file payload, not a promise that external writers cannot
                    # add children concurrently.
                    evidence = WorkspaceEvidence(parts,"directory",0,None)
                self._verify_chain(chain)
                final_identity,_ = _native_info(leaf,directory=directory)
                _canonical(leaf,path)
                if final_identity != identity:
                    raise Rejected("Created workspace object identity changed; inspect manually.")
                guard()
                return evidence
            except Rejected as exc:
                if attempted:
                    raise Rejected(_UNCERTAIN+" "+str(exc)) from None
                raise
            except Exception:
                if attempted:
                    raise Rejected(_UNCERTAIN) from None
                raise Rejected("Native workspace operation failed before creation.") from None
            finally:
                if leaf is not None:
                    _close(leaf)
                for handle in reversed(temporary):
                    _close(handle)

    def create_directory(self,parts,*,cancelled=lambda:False):
        return self._create(parts,None,cancelled)

    def create_text(self,parts,text,*,cancelled=lambda:False):
        return self._create(parts,validate_text(text),cancelled)
