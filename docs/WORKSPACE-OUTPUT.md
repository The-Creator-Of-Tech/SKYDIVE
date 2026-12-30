# Explicit reviewed local workspace output

This next development checkpoint adds a real local creation path to the existing
scoped desktop agent. It is a separate local output lane (no arbitrary model
filesystem access), not an imitation of an external application. It addresses
new-folder and reviewed draft artifact creation even when external normal-token
Windows applications or Gemini audio credentials are unavailable.

## Trust boundary

1. The human opens the local output panel and chooses an existing workspace
   directory. Merely opening the panel has no file authority.
2. The selected directory identity is pinned by an OS handle. The human enters
   one strict relative path and either a new folder or complete UTF-8 `.txt`
   text (maximum 65,536 bytes). A model-derived draft is explicitly unverified.
3. A separate scrollable local review shows the exact canonical root, relative
   path, full body, byte count and digest. The local confirmation mints one
   expiring token bound to that immutable exact review. The model has no path
   or token authority. Stop/new speech/changed generation before dispatch
   invalidates the pending approval.
4. The existing controller serializes the work. Cancellation is independently
   checked at native effect boundaries and during write/readback. Exclusive
   creation refuses existing entries. No overwrite, deletion, rename, moving,
   unrelated read, executable output, alternate stream or traversal is offered.
5. Text verification compares actual exact bytes, size, hash and object
   identity. Directory receipt verifies exclusive creation and exact native
   directory identity. A failure/cancellation after creation may have left an
   item, and never automatically retries or deletes it. Stop cannot recall
   an already dispatched operating system call.

Windows permits only canonical fixed local NTFS folders. It retains directory
handles without delete-sharing while validating parent/leaf identity and uses
single-component handle-relative native operations with no reparse following.
Network/device paths, aliases and links are excluded. Unprivileged OS ACLs
continue to apply. Strict canonical names may refuse unusual or redirected
folders; choose an ordinary local directory. The Linux development backend
uses O_NOFOLLOW and O_EXCL for exclusive text-file creation. On Linux only a
direct child text file of the pinned selected root may be created; select an
existing subfolder as a fresh root before writing inside it. Linux directory
creation is **not supported** and fails before mutation: mkdirat does not
return a file descriptor for the exact newly created directory. Independent QA
showed that a same-user actor could swap a preexisting empty directory into
the basename between mkdir and open, yielding a false receipt. The backend
therefore never calls mkdir for this feature. Windows returned-handle
exclusive directory creation remains separately tested. Linux cannot exclude same-UID
concurrent rename of the root by another process. Its identity stays pinned,
and a changed location is checked before and after; a race after dispatch may
leave an output in that same moved authorized directory, but no success is
claimed and no deletion occurs. No guarantee against a malicious same-user
filesystem race is claimed. Windows retains no-delete-sharing ancestor handles.

## Acceptance boundaries

- Actual real temporary filesystem tests on Linux and Windows are distinct
  from model/provider testing and app automation. Genuine Windows tests are not
  promoted from a Linux skip; the hosted Windows result must report execution.
- The installed UI opens with no selected root and disabled Create. Test
  fixtures may exercise exact local approval with synthetic text on actual OS
  files; this is not a user speaking naturally and an AI finishing a task.
- This lane does not autonomously generate folder trees, overwrite/edit existing
  documents, search/extract private filesystem content, save through arbitrary
  apps, or execute a model-directed filesystem command. Each creation is a
  discrete locally reviewed operation. Full natural language task generalization
  still requires independent actual external-app/provider acceptance.
