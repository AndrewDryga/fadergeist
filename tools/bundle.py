"""Atomically replace a macOS application bundle on the same volume."""
import ctypes
import os


def publish_bundle(bundle, destination):
    if not destination.exists():
        try:
            bundle.rename(destination)
            return
        except FileExistsError:
            pass
    # Darwin's RENAME_SWAP leaves the previous bundle inside the temporary directory.
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    swap.restype = ctypes.c_int
    if swap(os.fsencode(bundle), os.fsencode(destination), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), destination)
