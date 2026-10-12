# SI2601 framework inventory: keep or archive (2026-10-11)

**Why this exists:** decision D14. The operator: "find out. it should be based on date . archive the old version clean up the framworks and archive them" (Trello, 2026-10-11). Package S02-P06 lists every framework file, posts the keep/archive list on D14, and moves nothing until that list is posted. **Nothing has been moved yet.**

Sources: Google Drive, read through the claude.ai connector on 2026-10-11 (titles, IDs, dates, and the text of the Drive `AGENTS.md`, the two SI2601 manuals and two release-status files); and a read-only listing of the laptop's Desktop. Dates are Drive `modifiedTime` in UTC.

## How "current" was decided

- **The operator's rule:** the newest dated version of each document is canonical.
- **The S2601 files v1.2 to v1.4.2 are layers, not competing versions.** Drive `AGENTS.md` §0G: "Current prospective profiles: S2601 v1.4.2 (inherits v1.4.1/v1.4/v1.3/v1.2)". All five were revised on 2026-10-05, and the 2026-10-05 audit lists v1.3, v1.4, v1.4.1 and v1.4.2 among its 12 protected files. So all five are current. PROVEN.
- **SI2601:** the plain-named manual (revised 2026-09-06) says "This is the active rebuild manual … The separately named v2.3_CanonicalWorkflow file is the preserved prior snapshot." `AGENTS.md` §0A says the same. PROVEN.
- **Cross-check:** the keep list below matches the operator's own 2026-10-05 release records: `RELEASE_STATUS.json` (7 updated files plus the active path control) and `protected_drive_preservation.json` (12 protected files). PROVEN.

## Keep: current framework files (Drive folder "Stock Bro Research Reports")

| File | What it is | Last changed | Drive ID |
|---|---|---|---|
| `AGENTS.md` | Stock Bro operating contract; logic revision 2026-10-05 | 2026-10-05 | `1d5FJPoFE6q9eXV8g-wyhfj1-0MK2o3Zg` |
| `SF2601_S2601_S2602_Master_Rebuild_Manual.txt` | master manual; embeds the cores (§§XVII–XXVI) | 2026-10-05 | `1zgdAiCMZqBiQfhFJWobJjKWkMRa83cMp` |
| `SI2601_Full_Codebase_Logic_Rebuild_Manual.txt` | SI2601 v2.3 + Discovery Integrity v1.1 | 2026-09-07 | `1YcrdPWIRvIk4FpXKSRdYzbEaT1f1OGWA` |
| `S2601_Math_and_Validation_v1.2.md` | S2601 layer v1.2 | 2026-10-05 | `1kxea1w8tf97F5llsULY7llGLx9QNmxPG` |
| `S2601_Score_Calibration_and_Orthogonality_v1.3.md` | S2601 layer v1.3 | 2026-10-05 | `1bQCh6E8czOlec_9zuNxHK5RFRx6Og041` |
| `S2601_Independent_Absolute_Evidence_Scoring_v1.4.md` | S2601 layer v1.4 | 2026-10-05 | `1j2LWjqj6OT8DEjPoQqBw_6Z96vy2wOh9` |
| `S2601_Independent_Repeatability_Control_v1.4.1.md` | S2601 layer v1.4.1 | 2026-10-05 | `1ncu9O0FqPf2MmBvy690A0tioKKxY4V2X` |
| `S2601_Definition_and_Boundary_Control_v1.4.2.md` | S2601 v1.4.2, the current profile | 2026-10-05 | `1hGDzPcBUQ1qu6T9XOdgN5E_rBHajXveQ` |
| `S2602_Common_Equity_Validation_Core_v1.1.md` | S2602 v1.1, the current profile | 2026-10-05 | `1jDuMh1wH7wv-CqurSO3tcy-T5hyDZWLH` |
| `Joint_Financial_Math_and_Validation_Control_v1.0.md` | joint S2601/S2602 math control | 2026-10-05 | `1-QITZumPpc9LrmXz-ZzqOfJP_j_HtB2p` |
| `Joint_Execution_Path_Control_v1.1.md` | joint execution-path control | 2026-10-05 | `1Fja32IiiCvYhSRoWkicFHFpdD5zd4i6m` |
| `STOCK_ANALYSIS_CANONICAL_REPORT_DESIGN_SYSTEM_v1.md` | report design manual (the only version) | 2026-09-02 | `19WljRA1hG7qk15ISeemibMVyD1zcuY1N` |

**Left untouched (not framework versions, or live):**
- `BOT DATA` folder: the contract, schema and template (current, revised 2026-10-05), and every JSON report.
- `Templates` folder: `S2601 TEMP`, the locked report template.
- the `SI2601 Weekly Industry Gem Report` workbook (folder "ChatGPT"); it is the only file in that folder;
- every report PDF, and `DFLI_S2601_Publication_Manifest_20261005T185500Z.json`. These are outputs, linked from Report Access.

## Archive in Drive (proposed: a new folder "ARCHIVE - old framework versions" inside "Stock Bro Research Reports")

**Loose files (6):**

| File | Why it goes | Last changed | Drive ID |
|---|---|---|---|
| `SI2601_Full_Codebase_Logic_Rebuild_Manual_v2.3_CanonicalWorkflow.txt` | older SI2601 manual ("preserved prior snapshot") | 2026-09-01 | `1wRQZH3vxlUECcX1URnc3JjlYVqGFOO-M` |
| `Framework_Logic_Update_2026-09-06.md` | change note for the Sep 6 release | 2026-09-07 | `1iqDsEHgNgyeyzI4U3JV9IhhWegxQEWd-` |
| `Framework_Logic_Release_2026-09-06.zip` | Sep 6 release bundle | 2026-09-07 | `1iaKKpAPFXmnz4wYSxmNiVPNx8wdPN7sA` |
| `S2601_Audit_2026-09-30.md` | v1.2 release audit | 2026-09-30 | `1QTBOhrLxbo3SHiA09xHE3sunerlLl0Ca` |
| `S2601_Release_2026-09-30.zip` | v1.2 release bundle | 2026-09-30 | `1slgBiWrGrSLfcRxYgTtp8v--uNEsJcqy` |
| `S2601_v1.4_math_validation.txt` | v1.4 validation output | 2026-10-03 | `1JBytCb1WkkZlmeEBc3MtuoDSTIZpSfZN` |

**Release folders (4), moved whole.** Together they hold 21 backup copies of older versions:
- `AGENTS.md` ×3 and the master manual ×3;
- the S2601 layers ×9;
- the BOT DATA contract ×3 and template ×1;
- S2602 ×1 and Joint Math ×1.

| Folder | Contents | Drive ID |
|---|---|---|
| `S2601 v1.3 Calibration Release - 2026-10-02` | 10 files: audit, test results, 6 diagnostic CSVs, one v1.3 snapshot | `1aZ50-wJfp3vezkjBJtDrUjkGEp3WBdoZ` |
| `S2601 v1.4.1 Independence Audit Release - 2026-10-04` | 19 files: PACB root-cause audit, reference code, regression results, 6 pre-release snapshots | `10rKWl5xma37smjidnSUgXQs6hed_N70I` |
| `S2601 S2602 Robustness Release - 2026-10-04` | 22 files: reviews, notebook, bundle, 7 pre-robustness snapshots | `19rcOjG5-HwNZV2_ncORYWxXWslk30-4s` |
| `S2601_S2602_Execution_Path_Audit_2026-10-05` | 17 files plus `Pre-change_authority_backups` (7 pre-change copies) | `1a033ybFrb6eDKu1JIKST-kUtKyikTFpk` |

**What still points at these:** `AGENTS.md` cites `S2601_Audit_2026-09-30.md` by name and the v1.3 release folder by Drive ID. A Drive move keeps both the name and the ID, so those references keep working. INFERRED from how Drive moves work; to be checked after the move.

**What the operator's own checks protect:** none of the 12 files in `protected_drive_preservation.json` is on this archive list. Those 12 are the schema, the design manual, `S2601 TEMP`, five historical report PDFs and the S2601 v1.3 to v1.4.2 layers.

## Archive on the laptop (16 old copies, Aug 26 to Sep 2; all older than Drive)

Proposed target: one folder, `~/Desktop/Files/ARCHIVE_old_frameworks/`.

- `~/Desktop/Files/`:
  - `SF2601_S2601_S2602_Framework_Manual.docx` (Aug 27);
  - `SF2601_S2601_S2602_Master_Rebuild_Manual_UPDATED.txt` (Sep 1);
  - `SI2601_Full_Codebase_Logic_Rebuild_Manual_UPDATED.txt` (Sep 1);
  - `Stock_Bro_Canonical_Institutional_Report_Template_v1.pptx` (Sep 2);
  - Stock Bro scripts `StockBro_v5_4_async.gs`, `v5_6`, `v5_7`, `v5_8`, `v5_9` and `v5_10_tpm_safe.gs` (Aug 27–28).
- `~/Desktop/VEDIA TUNNEL/`:
  - `S2601_Framework_Logic.txt` (Aug 26);
  - Stock Bro scripts `StockBro.gs`, `StockBro_v4.gs`, `StockBro_v5.gs`, `StockBro_v5_1.gs` and `StockBro_v5_3.gs` (Aug 26–27).
- Report PDFs on the Desktop stay where they are.
- Research note `09_…` cites some of these paths as evidence. Update its source table when they move.

## D14 scoring questions: what the current files already answer

- **Which S2602 version is current?** S2602 Common-Equity Validation Core v1.1. PROVEN (`AGENTS.md` §§0G–0H).
- **Which S2601 version is current?** v1.4.2, which inherits the v1.4.1, v1.4, v1.3 and v1.2 layers. PROVEN (`AGENTS.md` §0G).
- **Which SI2601 version is current?** v2.3, with Discovery Integrity v1.1 (manual revision 2026-09-06). PROVEN (the manual's header and `AGENTS.md` §0A).
- **SF2601: out of 10 or 100?** The current `AGENTS.md` writes SF2601 caps on a /100 scale ("Gem max 69", "≥80 eligibility"). The Stock Bro code copies from August (v4 to v5.10) scored 0–10. INFERRED: the current SF2601 Gem is /100. UNVERIFIED until the master manual's SF2601 section and the Report Access rows are checked.
- **Still open:**
  - which SF2601 formula is canonical;
  - whether one-off reports feed the list;
  - whether Weekly Order records real trades.
  These need the master manual and the workbook's Report Access and Weekly Order tabs: the next step of S02-P06, together with S00-P04.
- **Side finding:** the Drive `AGENTS.md` defines "mini-S2601", the open point K1 in research `09_…` §11. The weekly chain it defines runs:
  1. SI2601 ranks the top 10 industries;
  2. SF2601 runs only inside industries #1, #2 and #3;
  3. the top 3 stocks of each are picked;
  4. "mini-S2601" runs on those 9 stocks;
  5. full S2601 stays outside the weekly loop.

  PROVEN (`AGENTS.md` §8 self-check). PROVISIONAL / FULL VALIDATION were not looked up in this pass.

## Move log (2026-10-11, after the operator's "go" on D14)

- **Drive archive folder:** `ARCHIVE - old framework versions` (ID `1IyBYoxCSMvYRtrLoFuD2naLFuyy5Cndl`), inside "Stock Bro Research Reports".
- **Moved (6 of 10).** Each was checked afterwards: same ID, new parent, `modifiedTime` unchanged.
  - `SI2601_Full_Codebase_Logic_Rebuild_Manual_v2.3_CanonicalWorkflow.txt`
  - `Framework_Logic_Release_2026-09-06.zip`
  - `S2601_Audit_2026-09-30.md`
  - `S2601_v1.4_math_validation.txt`
  - folder `S2601 v1.3 Calibration Release - 2026-10-02`
  - folder `S2601_S2602_Execution_Path_Audit_2026-10-05`
- **Not moved yet (4).** Claude Code's permission check blocked these Drive moves partway through, so they are still at the top level, unchanged:
  - `Framework_Logic_Update_2026-09-06.md`
  - `S2601_Release_2026-09-30.zip`
  - folder `S2601 v1.4.1 Independence Audit Release - 2026-10-04`
  - folder `S2601 S2602 Robustness Release - 2026-10-04`

  The operator can drag them into the archive folder, or allow Drive moves so that a session can finish (asked on D14).
- **Laptop:** all 16 copies are now in `~/Desktop/Files/ARCHIVE_old_frameworks/`, with names unchanged. Report PDFs stayed where they were.
- **Not touched:**
  - the 12 current files;
  - BOT DATA, Templates and the SI2601 workbook;
  - every report PDF;
  - the 12 protected files.
- **A note for Codex (2026-10-12).** The operator asked: "if you move the agents.md and codex refrence file please leave anot so codex can find them."
  - `AGENTS.md` and every current file stayed in place.
  - A note listing each moved item with its Drive ID is now at the top level of the report folder: `ARCHIVE_NOTE_2026-10-11.md` (ID `12plhkQdrt9pcPI57kBsDARGF73Fy-9Ml`).
