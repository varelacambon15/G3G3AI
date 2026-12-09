"""La ventana propia no debe caer al navegador por la marca «descargado de Internet» del zip portátil."""
import sys

import pytest

from g3g3ai.desktop import _unblock_own_dlls


@pytest.mark.skipif(sys.platform != "win32", reason="Zone.Identifier es un flujo alternativo de NTFS")
def test_unblock_removes_zone_identifier_only_from_own_dlls(tmp_path):
    dll = tmp_path / "pythonnet" / "runtime" / "Python.Runtime.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"MZ")
    ajeno = tmp_path / "otra" / "x.dll"
    ajeno.parent.mkdir()
    ajeno.write_bytes(b"MZ")
    for p in (dll, ajeno):
        with open(f"{p}:Zone.Identifier", "w") as f:
            f.write("[ZoneTransfer]\nZoneId=3\n")

    assert _unblock_own_dlls(tmp_path) == 1
    with pytest.raises(OSError):
        open(f"{dll}:Zone.Identifier").close()
    open(f"{ajeno}:Zone.Identifier").close()      # fuera de las carpetas de la ventana: no se toca
    assert dll.read_bytes() == b"MZ"
    assert _unblock_own_dlls(tmp_path) == 0      # segunda vez: nada que quitar


def test_unblock_is_noop_outside_frozen_windows():
    assert _unblock_own_dlls() == 0 or getattr(sys, "frozen", False)
