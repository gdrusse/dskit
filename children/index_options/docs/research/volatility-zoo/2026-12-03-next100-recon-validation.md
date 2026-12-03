## Question

Are the two new untouched name sets clean enough to use as the out-of-sample check? The sets are next-100 (the next 100 names by option volume) and recon (names in the top 250 single stocks by a later December's option volume, 2017-2022). We also checked whether the long holes found in kept names can be repaired.

## Finding

Both sets are pulled and validated. The re-pull of the alarmed windows repaired almost nothing. Six names in the sets were in fact already studied.

- Kept after validation: next-100 96 of 100, recon 306 of 355 roots, with admission years recorded in recon/validation/final-kept.csv.
- Gap inventory, kept names, gaps over 10 days in the rows tables after repair. next-100 has 7: 3 alarmed snapshot excluded (LMT, LLY, LOW), 3 rule exclusion, 1 security life boundary (NE). recon has 79: 9 alarmed (LRCX, LBTYK, LI, LMND, LEN, LCID, LC, LAZR, OAS), 67 rule exclusion, 1 life boundary, 1 vendor has no data (NBR 2021-06..11) and 1 unexplained (ESSC 2022-07..10, 59 chain dates missing from the tables' surface). A rule exclusion means the chain dates exist but the rows rules excluded them.
- Re-pull of the 36 alarmed windows (3 next-100, 33 recon), using the same connector, driver and settings with a new store per window. 34 came back alarmed and identical to the original except for the pull time. SMMT w14 came back 24 rows short and still alarmed. RHT 2017-01-03..08-24 came back clean with the same content. Its original alarm had come from MBI, which was in the same batch. Every other hole stays.
- Rebuild (recon dead route only, in recon-v2/; nothing overwritten). Only RHT changed: it moves from dropped to kept, with 2017 coverage going from 0.351 to 1.0 and 3887 T6 rows. Dead-route kept/dropped went from 119/24 to 120/23. The audit passed (150 units, 0 mismatches, 300 T6 rows), but its sample missed RHT's repaired window.
- Lists v2 (lists/), counted as kept / dropped / flagged incomplete / kept and complete: next-100 96 / 4 / 4 / 92, recon 307 / 48 / 52 / 255. Coverage addendum (post hoc, flag only): in every year with at least 20 life sessions, at least 90% of sessions must have a row, and there must be no unexplained gap. Flagged in next-100: LLY, LOW, LMT, NE.
- Review fixes. AVGO, BIDU, PANW, PYPL, UAL (next-100) and NOW (recon) already carry original-32 T6 results, so they are not untouched. The untouched lists hold 91 and 306 names. The alarm's date-coverage check counts exchange holidays as missing days. Counted on trading sessions, 8 of 21 windows are at or under the 0.08 limit (LMT, LLY, LOW, MRNA, ABNB, MBI, RHT, AXSM). Those snapshots stay excluded until the owner decides. Because the re-pull returns identical data, the pull is deterministic. That rules out a one-off download failure, but it does not prove a vendor gap.
- Deferred Minor findings:
  - Dead-route names lose the 2022-09-09..16 quote dates, because the underlying is missing on 2022-10-21. This affects 14 names.
  - On the Yahoo route, ST (the outcome price) is Yahoo's close, while spot comes from the chain. The two differ by at most 0.95%.
  - RHT was not V6-audited, and moving it to kept is a post hoc change.
  - 217 hand identity calls rest on model knowledge. DVMT is not mapped to DELL.
  - The own_from dates for DD and SE do not match where their rows start.

## Sources

- /mnt/d/survivorship-20261201/next100/validation/final-kept.csv, recon/validation/final-kept.csv
- /mnt/d/survivorship-20261201/gap-repair-20261203/ (README.md, COVERAGE-ADDENDUM.md, inventory/v2-after-repair/gaps.csv, repull/compare.json, recon-v2/deadroute/validation/audit.json and drop-list.json, lists/, outputs.sha256)
- /mnt/d/survivorship-20261201/review-fixes-20261203/ (CORRECTIONS.md, out/, outputs.sha256)
- Reviews: data and clean-rerun skeptics, with no Critical finding. All five confirmed findings were fixed in new files, and none remains Critical or Major.
