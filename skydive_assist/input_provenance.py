"""Local-only provenance of this process's scoped SendInput events.

Adapted from Freefall's MIT-licensed Windows input constructors and hook
attribution check:
  https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/src/freefall/act/windows.py
  https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/src/freefall/act/interrupt_win.py
  https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/src/freefall/_win32.py
Copyright (c) 2026 Freefall contributors. MIT (see THIRD_PARTY_NOTICES).

Only pure input structure construction/classification is reused. No generic
executor, arbitrary key/coordinate commands, hooks, capture or raw event
logging imported. SKYDIVE retains its existing native ABI, target validation,
fresh observation, cancellation and independent readback.
"""
import ctypes as C
import secrets

# The hosted Windows hook actually delivered the exact low 32 bits of a
# pointer-sized injected marker and dropped the high bits (causal probe
# 52699225916). Generate a positive 31-bit nonzero random value to retain the
# entire marker across that transport; unlike upstream's fixed constant,
# the marker still differs per process. We still require exact full
# ULONG_PTR equality and OS injected flags, never lower-word comparison.
# This is ordinary automation provenance, not authentication against a
# malicious same-user process or privileged/kernel code.
OUR_TAG = secrets.randbelow((1 << 31) - 1) + 1


def tagged_mouse_input(input_type, mouse_type, flags, dx=0, dy=0, data=0):
    """Adapted Freefall _mouse_input: attach provenance to our native ABI."""
    inp = input_type()
    inp.kind = 0
    inp.mouse = mouse_type(dx, dy, data & 0xFFFFFFFF, flags, 0, OUR_TAG)
    return inp


def tagged_key_input(input_type, key_type, vk=0, scan=0, flags=0):
    """Adapted Freefall _key_input: attach provenance to every paired key."""
    inp = input_type()
    inp.kind = 1
    inp.keyboard = key_type(vk, scan, flags, 0, OUR_TAG)
    return inp


def own_injected_event(flags, injected_flag, extra):
    """Ignore only OS-marked injection with our exact tag.

    Upstream's dwExtraInfo equality is combined with the Win32 injected
    flag. Untagged injection, physical input even with a coincident tag,
    and explicitly lower-integrity injected events all stop the task.
    No key, pointer, timestamp or payload is read by this classifier.
    """
    return (type(flags) is int and 0 <= flags <= 0xFFFFFFFF
            and type(extra) is int and 0 <= extra < (1 << (C.sizeof(C.c_size_t)*8))
            and type(injected_flag) is int and injected_flag in (0x01, 0x10)
            and bool(flags & injected_flag) and not bool(flags & 0x02)
            and extra == OUR_TAG)
