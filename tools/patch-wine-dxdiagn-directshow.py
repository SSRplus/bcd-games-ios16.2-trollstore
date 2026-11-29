#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright 2026 Russell Barton
"""Wine's DxDiag provider (dlls/dxdiagn) initialises without DirectShow's device enumerator.

The prefix registers CLSID_DxDiagProvider at C:\\windows\\system32\\dxdiagn.dll, and BCD ships Wine's dxdiagn
for 64-bit programs as an opt-in DLL (arm64ec-windows/dxdiagn-optin.dll, env.MADEIRA_OPTIN_DLLS =
dxdiagn,ddraw). Far Cry 4's hardware detection (Ubisoft's systemdetection64.dll) creates the provider and
calls IDxDiagProvider::Initialize; with Wine's file as it is, Initialize failed:

    err:module:load_dll [dll-missing] ... L"C:\\windows\\system32\\devenum.dll" status=c0000135
    err:ole:com_get_class_object no class object {62be5d10-60eb-11d0-bd3b-00a0c911ce86} could be created
    OutputDebugStringA: "[Gear::SystemDetection::Hardware] ERROR: Can't init the IDxDiagProvider.."

and the game then read a null pointer, as it did with no provider at all. build_information_tree fills ten
sections in turn and gives up on the first that fails; the DirectShow filters section starts with
CoCreateInstance(CLSID_SystemDeviceEnum), which needs devenum.dll, which the 64-bit set does not ship.
Every other section copes with a missing component (display devices fall back when Direct3D 9 cannot
start, sound devices are listed only when there are some); this one ended the whole tree.

The patch makes the DirectShow section behave like the others: when the device enumerator cannot be
created, or the filter enumeration fails, the section stays empty (what it found so far is kept),
Initialize goes on to the next section, and one ERR line says so ("[dxdiagn] madeira-bcd: ..."), because
the app runs with WINEDEBUG=err+all. Nothing else in the file changes; the file is built only into
dxdiagn.dll, and BCD ships that only as an opt-in DLL.

Wine's dlls/dxdiagn is LGPL 2.1 or later; the patched file carries a "Modified by BCD" notice, and this
script is the source of the change.

Usage:
  patch-wine-dxdiagn-directshow.py WINE_SRC        patch the tree (idempotent)
  patch-wine-dxdiagn-directshow.py --verify DLL    check a built DLL: ARM64EC/AMD64 PE, carries the marker
tools/build-wine-extra-dlls.sh applies it around the build and restores the tree afterwards.
"""
import os
import struct
import sys

MARKER = "dxdiagn-directshow-v1 madeira-bcd"
FILE = "dlls/dxdiagn/provider.c"

NOTICE_ANCHOR = '#include "dxdiag_private.h"\n'
NOTICE = '''/*
 * Modified by BCD, 2026-11-05 (tools/patch-wine-dxdiagn-directshow.py): the DirectShow filters section stays
 * empty when DirectShow's device enumerator is missing, instead of failing IDxDiagProvider::Initialize.
 * 2026-11-29: when Direct3D 9 names no adapter (vendor 0), the display device is DXGI's first adapter.
 * Everything else in this file is as Wine's; this file stays under the license above.
 */

'''

EDITS = (
    # no device enumerator (devenum.dll): an empty section, not a failed Initialize
    ('''    hr = CoCreateInstance(&CLSID_SystemDeviceEnum, NULL, CLSCTX_INPROC_SERVER,
                          &IID_ICreateDevEnum, (void **)&pCreateDevEnum);
    if (FAILED(hr))
        return hr;
''', '''    hr = CoCreateInstance(&CLSID_SystemDeviceEnum, NULL, CLSCTX_INPROC_SERVER,
                          &IID_ICreateDevEnum, (void **)&pCreateDevEnum);
    if (FAILED(hr))
    {
        ERR("[dxdiagn] madeira-bcd: no DirectShow device enumerator (%#lx); the DirectShow filters section stays empty (%s)\\n",
            hr, madeira_dxdiagn_marker);
        return S_OK;
    }
'''),
    # a filter enumeration that fails keeps what it found
    ('''cleanup:
    if (pEmCat) IEnumMoniker_Release(pEmCat);
    ICreateDevEnum_Release(pCreateDevEnum);
    return hr;
}
''', '''cleanup:
    if (pEmCat) IEnumMoniker_Release(pEmCat);
    ICreateDevEnum_Release(pCreateDevEnum);
    if (FAILED(hr))
    {
        ERR("[dxdiagn] madeira-bcd: DirectShow filter enumeration failed (%#lx); the section keeps what it found\\n", hr);
        return S_OK;
    }
    return hr;
}
'''),
    # 2026-11-29 (Watch_Dogs): DXGI's adapter when Direct3D 9 has none (vendor 0: Wine's d3d9 under renderer=no3d)
    ('''static HRESULT fill_display_information_d3d(IDxDiagContainerImpl_Container *node)
{''', '''/* madeira-bcd: Wine's Direct3D 9 runs without a renderer here (renderer=no3d) and names no adapter
 * (vendor 0, no HAL caps, no video memory). The game's Direct3D is DXMT's, and its DXGI describes the
 * adapter the game actually gets (the card of "Look like this GPU"), so DxDiag reports that one. */
static const GUID madeira_IID_IDXGIFactory1 =
    {0x770aae78, 0xf26f, 0x4dba, {0xa8, 0x29, 0x25, 0x3c, 0x83, 0xd1, 0xb3, 0x87}};

/* the parts of dxgi.h used here, declared locally (dxgi.h is generated and not needed for three calls):
 * IDXGIFactory1 slot 2 Release, slot 12 EnumAdapters1; IDXGIAdapter1 slot 2 Release, slot 10 GetDesc1 */
typedef struct
{
    WCHAR Description[128];
    UINT VendorId, DeviceId, SubSysId, Revision;
    SIZE_T DedicatedVideoMemory, DedicatedSystemMemory, SharedSystemMemory;
    LUID AdapterLuid;
    UINT Flags;
} madeira_DXGI_ADAPTER_DESC1;
typedef struct { void **vtbl; } madeira_dxgi_object;
#define MADEIRA_COM_SLOT(obj, n) (((madeira_dxgi_object *)(obj))->vtbl[n])

static BOOL madeira_dxgi_identity(D3DADAPTER_IDENTIFIER9 *info, UINT64 *vram)
{
    HRESULT (WINAPI *create)(REFIID, void **);
    void *factory = NULL, *adapter = NULL;
    madeira_DXGI_ADAPTER_DESC1 desc;
    HMODULE dxgi;
    BOOL ok = FALSE;

    if (!(dxgi = LoadLibraryW(L"dxgi.dll")))
        return FALSE;
    create = (void *)GetProcAddress(dxgi, "CreateDXGIFactory1");
    if (create && SUCCEEDED(create(&madeira_IID_IDXGIFactory1, &factory)))
    {
        if (SUCCEEDED(((HRESULT (WINAPI *)(void *, UINT, void **))MADEIRA_COM_SLOT(factory, 12))(factory, 0, &adapter)))
        {
            if (SUCCEEDED(((HRESULT (WINAPI *)(void *, madeira_DXGI_ADAPTER_DESC1 *))MADEIRA_COM_SLOT(adapter, 10))(adapter, &desc)) && desc.VendorId)
            {
                WideCharToMultiByte(CP_ACP, 0, desc.Description, -1, info->Description,
                                    sizeof(info->Description), NULL, NULL);
                info->Description[sizeof(info->Description) - 1] = 0;
                info->VendorId = desc.VendorId;
                info->DeviceId = desc.DeviceId;
                info->SubSysId = desc.SubSysId;
                info->Revision = desc.Revision;
                *vram = desc.DedicatedVideoMemory;
                ok = TRUE;
                ERR("[dxdiagn] madeira-bcd: Direct3D 9 names no adapter; DxDiag reports DXGI's %s %04x:%04x, %u MB "
                    "(dxdiagn-dxgi-v1)\\n", debugstr_a(info->Description), desc.VendorId, desc.DeviceId,
                    (unsigned)(desc.DedicatedVideoMemory >> 20));
            }
            ((ULONG (WINAPI *)(void *))MADEIRA_COM_SLOT(adapter, 2))(adapter);
        }
        ((ULONG (WINAPI *)(void *))MADEIRA_COM_SLOT(factory, 2))(factory);
    }
    FreeLibrary(dxgi);
    return ok;
}

static HRESULT fill_display_information_d3d(IDxDiagContainerImpl_Container *node)
{'''),
    ('''        BOOL hardware_accel;
''', '''        BOOL hardware_accel;
        BOOL madeira_from_dxgi = FALSE;
        UINT64 madeira_vram = 0;
'''),
    ('''        hr = IDirect3D9_GetAdapterIdentifier(pDirect3D9, index, 0, &adapter_info);
''', '''        hr = IDirect3D9_GetAdapterIdentifier(pDirect3D9, index, 0, &adapter_info);
        if (SUCCEEDED(hr) && !adapter_info.VendorId)
            madeira_from_dxgi = madeira_dxgi_identity(&adapter_info, &madeira_vram);
'''),
    ('''            WARN("get_texture_memory helper failed\\n");
''', '''            WARN("get_texture_memory helper failed\\n");
        if (madeira_from_dxgi && madeira_vram)
            available_mem = madeira_vram > 0xffffffffu ? 0xffffffffu : (DWORD)madeira_vram;
'''),
    ('''        hardware_accel = SUCCEEDED(hr);
''', '''        hardware_accel = SUCCEEDED(hr) || madeira_from_dxgi;
'''),
    # the marker, before the function that names it
    ('''static HRESULT build_directshowfilters_tree(IDxDiagContainerImpl_Container *node)
{''', '''static const char madeira_dxdiagn_marker[] __attribute__((used)) = "''' + MARKER + '''";

static HRESULT build_directshowfilters_tree(IDxDiagContainerImpl_Container *node)
{'''),
)


def patch(wine):
    path = os.path.join(wine, FILE)
    if not os.path.isfile(path):
        sys.exit("patch-wine-dxdiagn-directshow: no " + path)
    text = open(path).read()
    if MARKER in text:
        print("already patched")
        return
    if text.count(NOTICE_ANCHOR) != 1:
        sys.exit("patch-wine-dxdiagn-directshow: notice anchor found %d times in %s" % (text.count(NOTICE_ANCHOR), FILE))
    for old, new in EDITS:
        if text.count(old) != 1:
            sys.exit("patch-wine-dxdiagn-directshow: anchor found %d times in %s:\n%s" % (text.count(old), FILE, old[:400]))
        text = text.replace(old, new)
    text = text.replace(NOTICE_ANCHOR, NOTICE + NOTICE_ANCHOR, 1)
    open(path, "w").write(text)
    print("patched %s (%d edits)" % (path, len(EDITS)))


def verify(path):
    d = open(path, "rb").read()
    if d[:2] != b"MZ":
        sys.exit("verify: %s is not a PE image" % path)
    pe = struct.unpack_from("<I", d, 0x3c)[0]
    machine = struct.unpack_from("<H", d, pe + 4)[0]
    bad = []
    if MARKER.encode() not in d:
        bad.append("no '%s' string: not built from the patched tree" % MARKER)
    if machine not in (0xaa64, 0x8664):
        bad.append("machine %#x is neither ARM64 nor AMD64 (ARM64EC images carry 0x8664 or 0xaa64)" % machine)
    if bad:
        sys.exit("verify %s:\n  %s" % (path, "\n  ".join(bad)))
    print("verify %s: DirectShow patch present" % path)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify":
        verify(sys.argv[2])
    elif len(sys.argv) == 2:
        patch(sys.argv[1])
    else:
        sys.exit(__doc__)
