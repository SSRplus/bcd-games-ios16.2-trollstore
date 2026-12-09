# 2026-12-09 — merge upstream bcd-games (BCD 0.1.1005) เข้า Claude/bcd

Merge-base กับ upstream = `a8a49fb` (BCD 0.1.686). Upstream มีใหม่ 7 commit (712, 721, 724, 1000, Arcade, README list, 1005).
submodule pin (`FEX`, `wine`, `dxmt`) ไม่เปลี่ยนใน upstream → ci/patches ของ iOS 16 ยัง apply ได้ตามเดิม.

## นโยบาย: เอาของ upstream ที่ปลอดภัยกับ iOS 16 / ไม่เอา UI ที่ใช้ API iOS 17+
upstream เพิ่ม UI ใหม่ ~27,000 บรรทัด (`@Observable`, `onScrollPhaseChange`, `onGeometryChange`, `UnevenRoundedRectangle`,
`toolbarVisibility`, TV-out scene ฯลฯ) → ไม่มี Swift compiler ที่นี่ จึง **คง Swift/UI ของ fork (iOS16SwiftUICompat)** ทั้งหมด.

เอาจาก upstream (auto-merge + แก้ conflict):
- `build/**` (ntdll-unix, icu-win, vkd3d-msl, win32u-unix, mesa-ios …), `tools/**` (patch-wine-*, patch-dxmt-*, build-icu-optin.sh …)
- `recommended/**`, `tests/**`, `docs/**`, `wine/` `dxmt/` ไม่เปลี่ยน pin
- `app/Madeira/WineProcessBridge.m` (+ licenses/THIRD-PARTY-NOTICES) — ไม่อ้างอิง Swift/ObjC ใหม่
- `madeira-dock` pin → `f3e7b02` (ล่าสุดของ thebcd69/bcd-dock main)

คงของ fork (ไม่เอา upstream): ทุก `app/**/*.swift`, `BCDFrameRing.*`, `BCDStartMenu.*`, `Madeira-Bridging-Header.h`,
`Winios/*`, `IOSDisplayShim.m`, `Info.plist`, `madeira-exports.txt`, `Madeira.xcodeproj/project.pbxproj`
(เหตุผล: ของ upstream อ้างถึง BCDPostFX/BCDTVOutput/BCDTVSceneDelegate ที่ไม่ได้อยู่ใน fork → ลิงก์/เปิดแอปไม่ได้).
ไฟล์ Swift/.m/.h ใหม่ของ upstream ถูกลบออกจาก tree (ไม่มีใครเรียก).

## Conflict 15 ไฟล์ แก้อย่างไร
| ไฟล์ | วิธี |
|---|---|
| `app/Madeira/BCD{DownloadsView,FrontEnd,HomeView,LibraryView,Settings,SettingsAppearance,Theme}.swift` | ใช้ฝั่ง fork (iOS 16 compat) |
| `app/Madeira/GameRecommendationsList.swift` | 3-way merge จริง (ต้องเป็นของ upstream เพราะ `recommended/recommendations.json` v99 ใช้ env/opt-in ใหม่ที่ policy เก่าจะปฏิเสธทั้งไฟล์); union: รวม opt-in DLL ของ fork (`wined3d`) กับ upstream (`icuuc/icuin/sapi/windows.gaming.ui.gamebar`) ทั้ง allowlist และข้อความ error |
| `tools/build-wine-extra-dlls.sh` | union ตัวแปร `$W3D … $SECHOST …` |
| `build/tools/gen-config-catalog.py` | union รายชื่อสคริปต์ + คำอธิบาย icuuc/icuin + wined3d |
| `tests/host/check-{dxcompiler,kernelbase,optin-dlls}*.py` | ใช้ฝั่ง upstream |
| `docs/local-build/BUILD-NUMBER` | `704` (คงรูปแบบ comment ของ upstream) |
| `madeira-dock` | pin ของ upstream |

## Workflow
- เหลือ `.github/workflows/build-trollstore.yml` ตัวเดียว (ลบ `build-ipa.yml`, `compile-check-ios16.yml`, `altsource.yml`).
- เพิ่ม 2 ขั้นตอนจาก upstream (`continue-on-error: true`):
  `tools/patch-dxmt-d9-vb-range.py` (หลัง ib-range) และ `tools/patch-dxmt-d11-query-park.py` (หลัง d11-query-stuck).
  ทั้งสองเป็น opt-in ด้วย env (`DXMT_D9_VB_RANGE=1`) จึงไม่เปลี่ยนพฤติกรรมเดิม.

## สิ่งที่ยังไม่ได้เอามา (ต้องการ UI iOS 17+)
Recommended catalog UI, Compatibility, Mods, Post-FX, TV output, Live log server, Steam Desktop, Achievements, Arcade.
(โค้ด native ของ wine/ntdll ที่ upstream แก้อยู่ใน `build/` ได้มาแล้ว)
