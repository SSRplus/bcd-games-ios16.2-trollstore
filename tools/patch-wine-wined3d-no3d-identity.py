#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright 2026 thebcd69 (BCD)
# BCD Material: additional terms under GPL-3.0 section 7 apply; see LICENSE-BCD.md.
"""Wine's wined3d: the adapter without 3D (renderer=no3d) names the game's chosen GPU (dlls/wined3d/directx.c).

Watch_Dogs (iPad14,6, build 695, two logs, the same address): with env.WINE_D3D_CONFIG = renderer=no3d (the rule
wined3d-no-gl-context-no3d, because the game lists ddraw) Wine's Direct3D 9 has one adapter, wined3d's no3d adapter, which says
"WineD3D DirectDraw Emulation", vendor 0000, device 0000, 128 MB. Ubisoft's systemdetection64.dll reads the graphics card through
Direct3D 9 (GetAdapterIdentifier); with vendor 0 its list of cards is empty, and on Continue the game takes item 0 of that list
and reads through the NULL it gets (Disrupt_b64.dll+0xe31791, mov rdx,[rax] after call [r8+8]). DxDiag said the same
("Direct3D 9 names no adapter", tools/patch-wine-dxdiagn-directshow.py), while DXGI already named the chosen card.

wined3d's GL and Vulkan adapters honour VideoPciVendorID / VideoPciDeviceID (wined3d_get_user_override_gpu_description); the no3d
adapter passes its fixed description straight to wined3d_driver_info_init. The patch gives it, in this order:
  1. VideoPciVendorID / VideoPciDeviceID from WINE_D3D_CONFIG or the registry, as the other adapters already do;
  2. otherwise the card of the game's "Look like this GPU" line: MADEIRA_GPU_VENDOR, MADEIRA_GPU_DEVICE (four hex digits) and
     MADEIRA_GPU_NAME, which app/Madeira/BCDGPUCards.swift exports at the launch for win32u (the same identity DXGI and Windows
     report). A card in wined3d's table takes its driver and video memory from it; another gets the maker's driver and 4 GB;
  3. otherwise Wine's description, as before.
VideoMemorySize still overrides the memory. Nothing else of the adapter changes (still no 3D). One ERR line per process says
which identity it took ("[wined3d-no3d] madeira-bcd: ...").

The patched wined3d ships as arm64ec-windows/wined3d-optin.dll NEXT TO the untouched wined3d.dll; only a game whose settings have
wined3d in env.MADEIRA_OPTIN_DLLS gets it (app/Madeira/WineProcessBridge.m's opt-in loop links it as wined3d.dll for that session).
It is built from the pinned tree, the tree the shipped d3d9.dll and ddraw-optin.dll come from.

Wine's wined3d is LGPL 2.1 or later; the patched file carries a "Modified by BCD" notice, and this script is the source of the change.

Usage:
  patch-wine-wined3d-no3d-identity.py WINE_SRC               patch the tree (idempotent)
  patch-wine-wined3d-no3d-identity.py --verify DLL SHIPPED   check a built DLL: marker, machine type, and every export of the
                                                             shipped wined3d.dll is there
tools/build-wine-extra-dlls.sh applies it around its wined3d build and restores the tree afterwards.
"""
import os
import struct
import sys

MARKER = "wined3d-no3d-identity-v1 madeira-bcd"
FILE = "dlls/wined3d/directx.c"

NOTICE_ANCHOR = '#include "wined3d_private.h"\n#include "wined3d_gl.h"\n'
NOTICE = '''/*
 * Modified by BCD, 2026-11-29 (tools/patch-wine-wined3d-no3d-identity.py): the adapter without 3D (renderer=no3d) names the
 * GPU the user override or the game's chosen card gives (wined3d_adapter_no3d_create). Everything else in this file is as
 * Wine's; this file stays under the license above.
 */

'''

OLD_FN = '''static struct wined3d_adapter *wined3d_adapter_no3d_create(unsigned int ordinal, unsigned int wined3d_creation_flags)
{'''

NEW_FN = r'''static const char madeira_no3d_identity_tag[] __attribute__((used)) = "''' + MARKER + r'''";

/* Modified by BCD: the no3d adapter said vendor 0000 ("WineD3D DirectDraw Emulation") whatever the game was told elsewhere, and
 * a game that reads its card through Direct3D 9 (Watch_Dogs' systemdetection64.dll) found no card at all. */
static unsigned int madeira_env_hex(const char *name, BOOL *ok)
{
    char buf[16], *end;
    unsigned long v;
    DWORD n = GetEnvironmentVariableA(name, buf, sizeof(buf));

    *ok = FALSE;
    if (!n || n >= sizeof(buf)) return 0;
    v = strtoul(buf, &end, 16);
    if (end == buf || v > 0xffff) return 0;
    *ok = TRUE;
    return v;
}

static const struct wined3d_gpu_description *madeira_no3d_gpu(const struct wined3d_gpu_description *dflt,
        struct wined3d_gpu_description *buf, char *name, unsigned int name_size)
{
    const struct wined3d_gpu_description *known;
    unsigned int vendor, device;
    const char *source;
    BOOL ok_v, ok_d;
    DWORD n;

    if ((known = wined3d_get_user_override_gpu_description(dflt->vendor, dflt->device)))
    {
        *buf = *known;
        source = "VideoPciVendorID/VideoPciDeviceID";
    }
    else
    {
        vendor = madeira_env_hex("MADEIRA_GPU_VENDOR", &ok_v);
        device = madeira_env_hex("MADEIRA_GPU_DEVICE", &ok_d);
        if (!ok_v || !ok_d || !vendor)
        {
            ERR("[wined3d-no3d] madeira-bcd: no GPU override and no MADEIRA_GPU_VENDOR/DEVICE: the adapter says \"%s\" %04x:%04x (%s)\n",
                    dflt->description, dflt->vendor, dflt->device, madeira_no3d_identity_tag);
            return dflt;
        }
        if ((known = wined3d_get_gpu_description(vendor, device)))
            *buf = *known;
        else
        {
            buf->description = "";
            switch (vendor)
            {
                case HW_VENDOR_AMD: buf->driver = DRIVER_AMD_RX; break;
                case HW_VENDOR_NVIDIA: buf->driver = DRIVER_NVIDIA_FERMI; break;
                case HW_VENDOR_INTEL: buf->driver = DRIVER_INTEL_HD4000; break;
                default: buf->driver = DRIVER_WINE; break;
            }
            buf->vidmem = 4096;
        }
        buf->vendor = vendor;
        buf->device = device;
        n = GetEnvironmentVariableA("MADEIRA_GPU_NAME", name, name_size);
        if (n && n < name_size)
            buf->description = name;
        else if (!buf->description[0])
            buf->description = "Graphics Adapter";
        source = known ? "the game's card (MADEIRA_GPU_*, in wined3d's table)" : "the game's card (MADEIRA_GPU_*)";
    }
    ERR("[wined3d-no3d] madeira-bcd: the adapter without 3D says \"%s\" %04x:%04x, %u MB, from %s (%s)\n",
            buf->description, buf->vendor, buf->device, buf->vidmem, source, madeira_no3d_identity_tag);
    return buf;
}

static struct wined3d_adapter *wined3d_adapter_no3d_create(unsigned int ordinal, unsigned int wined3d_creation_flags)
{
    struct wined3d_gpu_description madeira_gpu;
    char madeira_gpu_name[128];'''

OLD_INIT = '''    if (!wined3d_driver_info_init(&adapter->driver_info, &gpu_description, WINED3D_FEATURE_LEVEL_NONE, 0, 0))'''
NEW_INIT = '''    if (!wined3d_driver_info_init(&adapter->driver_info,
            madeira_no3d_gpu(&gpu_description, &madeira_gpu, madeira_gpu_name, sizeof(madeira_gpu_name)),
            WINED3D_FEATURE_LEVEL_NONE, 0, 0))'''

EDITS = (
    (NOTICE_ANCHOR, NOTICE + '#include <stdlib.h>\n' + NOTICE_ANCHOR),
    (OLD_FN, NEW_FN),
    (OLD_INIT, NEW_INIT),
)


def patch(wine):
    path = os.path.join(wine, FILE)
    if not os.path.isfile(path):
        sys.exit("patch-wine-wined3d-no3d-identity: no " + path)
    text = open(path, encoding="utf-8").read()
    if MARKER in text:
        print("already patched")
        return
    for old, new in EDITS:
        if text.count(old) != 1:
            sys.exit("patch-wine-wined3d-no3d-identity: anchor found %d times in %s:\n%s"
                     % (text.count(old), FILE, old[:400]))
        text = text.replace(old, new)
    open(path, "w", encoding="utf-8").write(text)
    print("patched %s (%d edits)" % (path, len(EDITS)))


def pe_exports(path):
    d = open(path, "rb").read()
    if d[:2] != b"MZ":
        sys.exit("verify: %s is not a PE image" % path)
    pe = struct.unpack_from("<I", d, 0x3c)[0]
    machine, nsec = struct.unpack_from("<HH", d, pe + 4)
    optsz = struct.unpack_from("<H", d, pe + 20)[0]
    opt = pe + 24
    secs = []
    for i in range(nsec):
        s = opt + optsz + 40 * i
        vsz, va, rsz, raw = struct.unpack_from("<IIII", d, s + 8)
        secs.append((va, max(vsz, rsz), raw))

    def off(rva):
        for va, size, raw in secs:
            if va <= rva < va + size:
                return rva - va + raw
        raise ValueError("rva %#x outside the sections" % rva)

    exp_rva = struct.unpack_from("<I", d, opt + 112)[0]
    e = off(exp_rva)
    nnames, anames = struct.unpack_from("<I", d, e + 24)[0], struct.unpack_from("<I", d, e + 32)[0]
    names = set()
    for i in range(nnames):
        no = off(struct.unpack_from("<I", d, off(anames) + 4 * i)[0])
        names.add(d[no:d.index(b"\0", no)].decode("latin-1"))
    return d, machine, names


def verify(path, shipped):
    d, machine, names = pe_exports(path)
    _, smachine, snames = pe_exports(shipped)
    bad = []
    if MARKER.encode() not in d:
        bad.append("no '%s' string: not built from the patched tree" % MARKER)
    if machine != smachine:
        bad.append("machine %#x, the shipped wined3d.dll's is %#x" % (machine, smachine))
    if snames - names:
        bad.append("exports of the shipped wined3d.dll missing here: %s" % sorted(snames - names)[:8])
    if bad:
        sys.exit("verify %s:\n  %s" % (path, "\n  ".join(bad)))
    print("verify %s: no3d identity present, %d exports (the shipped file's %d all there)" % (path, len(names), len(snames)))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--verify":
        verify(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 2:
        patch(sys.argv[1])
    else:
        sys.exit(__doc__)
