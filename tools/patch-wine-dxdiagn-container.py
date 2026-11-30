#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright 2026 thebcd69 (BCD)
# BCD Material: additional terms under GPL-3.0 section 7 apply; see LICENSE-BCD.md.
"""Wine's DxDiag containers find their sections and properties by an exact compare, not a locale compare (dlls/dxdiagn/container.c).

Watch_Dogs (iPad14,6, build 696, opt-ins dxdiagn,ddraw,wined3d): IDxDiagProvider::Initialize built the whole tree (the DirectShow
line of tools/patch-wine-dxdiagn-directshow.py came, and the sections after it cannot fail), yet Ubisoft's systemdetection64.dll
then said

    [Gear::SystemDetection::Hardware] ERROR: Can't get the child of the IDxDiagContainer container passed.
    Child name is: DxDiag_DisplayDevices..

and on Continue the game read through the NULL of an empty card list (Disrupt_b64.dll+0xe31791, in systemdetection64.dll+0xfdf0).
The root has a DxDiag_DisplayDevices section; Wine's lookup compares names with lstrcmpW, which is CompareStringW in the thread's
locale and gives -2, never 0, when the locale's sort data does not answer. Section and property names are fixed ASCII; Windows'
dxdiagn matches them exactly. The patch:
  - compares with wcscmp in GetChildContainer (each part of a dotted path) and in GetProp;
  - when a name is not found, one ERR line says which name, in which container, and which names the container has
    ("[dxdiagn] madeira-bcd: ..."), at most 48 lines per process, because the app runs with WINEDEBUG=err+all.
Nothing else changes; the file is built only into dxdiagn.dll, which BCD ships only as an opt-in DLL (dxdiagn-optin.dll).

Wine's dlls/dxdiagn is LGPL 2.1 or later; the patched file carries a "Modified by BCD" notice, and this script is the source of the
change.

Usage:
  patch-wine-dxdiagn-container.py WINE_SRC        patch the tree (idempotent)
  patch-wine-dxdiagn-container.py --verify DLL    check a built DLL carries the marker
tools/build-wine-extra-dlls.sh applies it with patch-wine-dxdiagn-directshow.py and restores the tree afterwards.
"""
import os
import sys

MARKER = "dxdiagn-container-exact-v1 madeira-bcd"
FILE = "dlls/dxdiagn/container.c"

NOTICE_ANCHOR = '#include "dxdiag_private.h"\n'
NOTICE = '''/*
 * Modified by BCD, 2026-11-30 (tools/patch-wine-dxdiagn-container.py): sections and properties are found by an exact compare
 * (wcscmp) instead of lstrcmpW, and a name that is not found is logged. Everything else in this file is as Wine's; this file
 * stays under the license above.
 */

'''

OLD_INTERNAL = '''static HRESULT IDxDiagContainerImpl_GetChildContainerInternal(IDxDiagContainerImpl_Container *cont, LPCWSTR pwszContainer, IDxDiagContainerImpl_Container **subcont) {
  IDxDiagContainerImpl_Container *p;

  LIST_FOR_EACH_ENTRY(p, &cont->subContainers, IDxDiagContainerImpl_Container, entry)
  {
    if (0 == lstrcmpW(p->contName, pwszContainer)) {
      *subcont = p;
      return S_OK;
    }
  }

  return E_INVALIDARG;
}'''

NEW_INTERNAL = r'''static const char madeira_dxdiagn_container_marker[] __attribute__((used)) = "''' + MARKER + r'''";
static LONG madeira_dxdiagn_misses;

/* Modified by BCD: say which name was asked for, where, and what is there */
static void madeira_dxdiagn_miss(const char *what, IDxDiagContainerImpl_Container *cont, LPCWSTR name)
{
  IDxDiagContainerImpl_Container *c;
  IDxDiagContainerImpl_Property *p;
  char have[512];
  int len = 0, n = 0;

  if (InterlockedIncrement(&madeira_dxdiagn_misses) > 48) return;
  have[0] = 0;
  if (!strcmp(what, "section"))
  {
    LIST_FOR_EACH_ENTRY(c, &cont->subContainers, IDxDiagContainerImpl_Container, entry)
    {
      if (len < (int)sizeof(have) - 64)
        len += snprintf(have + len, sizeof(have) - len, "%s%s", n ? "," : "", debugstr_w(c->contName));
      n++;
    }
  }
  else
  {
    LIST_FOR_EACH_ENTRY(p, &cont->properties, IDxDiagContainerImpl_Property, entry)
    {
      if (len < (int)sizeof(have) - 64)
        len += snprintf(have + len, sizeof(have) - len, "%s%s", n ? "," : "", debugstr_w(p->propName));
      n++;
    }
  }
  ERR("[dxdiagn] madeira-bcd: no %s %s in container %s; it has %d: %s (%s)\n", what, debugstr_w(name),
      cont->contName ? debugstr_w(cont->contName) : "(root)", n, have, madeira_dxdiagn_container_marker);
}

static HRESULT IDxDiagContainerImpl_GetChildContainerInternal(IDxDiagContainerImpl_Container *cont, LPCWSTR pwszContainer, IDxDiagContainerImpl_Container **subcont) {
  IDxDiagContainerImpl_Container *p;

  LIST_FOR_EACH_ENTRY(p, &cont->subContainers, IDxDiagContainerImpl_Container, entry)
  {
    if (p->contName && 0 == wcscmp(p->contName, pwszContainer)) {
      *subcont = p;
      return S_OK;
    }
  }

  madeira_dxdiagn_miss("section", cont, pwszContainer);
  return E_INVALIDARG;
}'''

OLD_PROP = '''    if (0 == lstrcmpW(p->propName, pwszPropName)) {
      VariantInit(pvarProp);
      return VariantCopy(pvarProp, &p->vProp);
    }
  }

  return E_INVALIDARG;'''

NEW_PROP = '''    if (p->propName && 0 == wcscmp(p->propName, pwszPropName)) {
      VariantInit(pvarProp);
      return VariantCopy(pvarProp, &p->vProp);
    }
  }

  madeira_dxdiagn_miss("property", This->cont, pwszPropName);
  return E_INVALIDARG;'''

EDITS = (
    (NOTICE_ANCHOR, NOTICE + '#include <stdio.h>\n#include <string.h>\n#include <wchar.h>\n' + NOTICE_ANCHOR),
    (OLD_INTERNAL, NEW_INTERNAL),
    (OLD_PROP, NEW_PROP),
)


def patch(wine):
    path = os.path.join(wine, FILE)
    if not os.path.isfile(path):
        sys.exit("patch-wine-dxdiagn-container: no " + path)
    text = open(path, encoding="utf-8").read()
    if MARKER in text:
        print("already patched")
        return
    for old, new in EDITS:
        if text.count(old) != 1:
            sys.exit("patch-wine-dxdiagn-container: anchor found %d times in %s:\n%s" % (text.count(old), FILE, old[:400]))
        text = text.replace(old, new)
    open(path, "w", encoding="utf-8").write(text)
    print("patched %s (%d edits)" % (path, len(EDITS)))


def verify(path):
    d = open(path, "rb").read()
    if d[:2] != b"MZ":
        sys.exit("verify: %s is not a PE image" % path)
    if MARKER.encode() not in d:
        sys.exit("verify %s: no '%s' string: not built from the patched tree" % (path, MARKER))
    print("verify %s: exact-compare container patch present" % path)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify":
        verify(sys.argv[2])
    elif len(sys.argv) == 2:
        patch(sys.argv[1])
    else:
        sys.exit(__doc__)
