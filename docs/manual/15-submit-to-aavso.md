# 15. Submit to AAVSO

SHOBS-P writes reports in the **AAVSO Extended File Format**, ready to upload with the file tool of AAVSO WebObs. This chapter covers what to set up, how to save a report for one night or a whole series, what each field holds, and how to avoid sending the same observations twice.

## Set up once

On the Input page, in the **AAVSO report** box:

- **Observer code**: your AAVSO observer code. Without it the report says `na`, and WebObs will not accept it under your name.

The **Chart ID** (the AAVSO chart your comparison magnitudes come from) is not typed on the Input page. When any comp or the check star is an AAVSO sequence star, SHOBS-P takes the chart ID from the solve; otherwise it is `na`, which is what AAVSO expects for comps that are not from an AAVSO chart. It is never empty. You see it in two places, each with an **Edit…** button:

- under the comps in the **Stars** panel of the Photometry page: **AAVSO chart ID: X36281ABC (from the AAVSO sequence of the marked stars)**, or **na (no AAVSO sequence star is marked as a comp or the check)**, or **… (typed)**, or **… (from the saved series)**;
- in a question when you press **Save AAVSO report** (below).

Use **Edit…** only for the typed cases: AAVSO's chart server was down at the solve, or you typed the comparison magnitudes yourself from an AAVSO chart. Type the ID printed on that chart. An ID you typed is left alone by later solves. Leave the box empty to go back to SHOBS-P's own value.

In the Output page's **Notes** box, the default note is **OSC reduced; not transformed** for a color camera, or **Monochrome camera; not transformed** for a mono camera. It goes into every line of the report. Add anything AAVSO's reviewers should know, but keep it short. **New reduction** on the Input page puts the note back to this default, so one star's notes do not travel to the next star's report.

## Save the report

1. On the Output page, press **Save AAVSO report** (grayed, from 2.4.0, until there is a light curve: run photometry or load a series).
2. Answer any questions (below).
3. Choose where to save, unless an **Output** folder is set on the Input page; then the file goes there directly.

The file is named like `AAVSO_SZ_Lyn_TG_14-OCT-2026_SHOBS-P.txt`: the star, the filter code, and the UTC date (or a date range such as `16-SEP-2026_to_06-OCT-2026` for several nights). With an Output folder, an existing file is never overwritten; a new copy gets `_2`, `_3` and so on.

The field image comes with the report: beside it, SHOBS-P also saves a field image (`…_field.png`): the frame as shot, with yellow **N** and **E**
arrows showing where north and east lie, and the target, comps and check star marked. When the AAVSO's chart server answers, the AAVSO chart of the same field is
saved next to it (`…_aavso_chart.png`), so you can check that your comps are the chart's stars. The chart is fetched in
the background after the report is saved; whatever happens to it goes into the log only, so the status line keeps
**Saved AAVSO_….txt — upload to AAVSO WebObs with Open AAVSO WebObs… on the Results row.** If the chart server does not
answer, the log says *"AAVSO chart not saved (…): the field image is saved alone."*; the **Save field image** button
then reads **Fetch AAVSO chart**, and pressing it later fetches just the chart. Once both are saved the button reads
**Field image saved ✓** and is grayed out, so you never get a second, identical `…_2_field.png` (from 2.4.0). A new
photometry run, other marks or other aperture radii make the button live again.

It also saves a settings file (`…_settings.txt`, from 2.3.1): night by night, the aperture and sky radii, binning,
comps and check measured, frames skipped and left out, calibration, gain, telescope aperture and stacking, with the
report's own comps, check and scintillation, and (from 2.4.0) the Period box's verdict as a last line, for example
`Period verdict: Reliable: 0.03912 d (FAP 0.1 %)` (chapter 13), or that no verdict is given because settings
changed since the last search. Keep it with the report: with it, a night can be
reduced again the same way.

When a series file is open, saving the report also notes it in the series (for the **Sent** column), so the series
file is rewritten: the status line ends with **Series file updated: SZ_Lyn.cvseries.** The series keeps its own site
and observer code. If the Input page's latitude, longitude, elevation or observer code differ from the series', you
are asked first (see chapter 10, "Report saves and the series file").

### The AUID: when the star has none

WebObs files every observation under the star's **AUID**, the AAVSO's own ID for it. SHOBS-P gets it from VSX when you
look the star up on the Input page. Some stars are in VSX but have no AUID yet, often newly found variables such as
`ASASSN-V J185009.93+281035.4`. WebObs rejects a report for such a star.

SHOBS-P tells you before you get that far. In Variables mode, when VSX knows the star but gave no AUID, an orange line
appears on the Output page, just under the **Results** row:

> ⚠ No AUID: WebObs will reject this report. Request one in VSX (open the star's VSX page, Request AUID).

You can still save the report: the status line then starts with the same **⚠ No AUID: …** warning before **Saved
AAVSO_….txt — upload to AAVSO WebObs:**, and the warning goes into the log too. Request the AUID first: open the star's
page in VSX, press **Request AUID**, and wait for the AAVSO to assign one. Then look the star up again on the Input page
and save the report again.

The line does not appear when the star is not in VSX at all (then there is nothing to request in VSX).

![The Output page with the orange No AUID line under the Results row](img/15-no-auid.png)
*The No AUID warning, here for Gaia DR3 929011703982360448, a δ Scuti-type star in VSX next to SZ Lyn that has no AUID yet.*

### Questions before saving

**⚠ The notes name HD 219134, which is not in this reduction.**
The **Notes** box names a star that is not your target, planet, comps or check star, most likely left over from the
star you reduced before. The question shows the notes and asks **Save anyway?** The default is **No**: the report is
not saved, and the status line says **Not saved: fix the Notes (Output page), then save again.** Correct the Notes
box and press **Save AAVSO report** again. Answer **Yes** only if you meant to name that star (for example, a nearby
star you mention on purpose). The same question comes before an AAVSO exoplanet report or an ExoFOP package.

![The notes question before a report is saved](img/15-notes-question.png)
*The notes name a star that is not in this reduction.*

**Star ID written the way AAVSO spells it: HD 219134 (was hd219134).**
Not a question (from 2.4.0): a plain line. WebObs may not match another spelling to the star, so when a Star ID
differs from AAVSO's spelling only in spacing or capitals, SHOBS-P switches to AAVSO's spelling by itself. It does so
when the star is looked up on the Input page; a name that no lookup has seen (one that came with a loaded series) is
switched when the report is saved. The report and its file name use that spelling.

**Chart ID in this report: na (no AAVSO sequence star is marked as a comp or the check).**
When the chart ID is `na`, typed by hand, or came from a saved series, the save shows the chart ID that goes into
the report's `CHART` field. (A chart ID SHOBS-P filled in from the AAVSO sequence of the marked stars saves without
this question; the Log names it.) **Save with this chart ID** goes on.
**Edit…** lets you type another one (see **Set up once**) and asks again. **Don't save** stops, and so do Esc and
closing the question's window. With `na`, the
question reminds you that AAVSO takes `na` only when the comparison magnitudes are not from an AAVSO chart or
sequence.

**WebObs will reject this file:** followed by a list (from 2.4.0 only the things WebObs really rejects are asked
about):

- **the AAVSO observer code is empty (Input page)**, **the Star ID is empty (Input page)**: fill them in on the Input page. (There is no "Chart ID is empty" any more: the chart ID is `na` until a sequence star or you give it a value.)
- **more than one comp and no check star (AAVSO takes an ensemble report only with one)**: mark a check star and run again.

Answer **No** (the default) to stop and fix things, or **Yes** to save anyway.

You do not have to wait for the question. As soon as there is a light curve and one of these is missing, the Results
row says so beside **Save AAVSO report**, for example **WebObs needs an observer code (Input page)**, and the empty
**Observer code** or **Star ID** box on the Input page turns red. Fill the box and both go away.

Two more things are worth knowing but do not stop an upload, so they are plain Log lines and no question:

- **AAVSO report: the series mixes filters; each row carries its own.** Report each filter separately if you want one filter per file (chapter 10).
- **AAVSO report: a comp has no star name (the report calls it “comp1”).** Give the comp its catalog name.

**The check star has no name in this series …**
The check star was never given a real name, so the report would say `KNAME = check`. Type its AUID (for example `000-BJR-417`) or catalog name (for example `TYC 4006-956-1`). SHOBS-P remembers it with the series. If you leave it empty or press Cancel, the report is not saved; the status line says so (no second box), and **Save AAVSO report** asks again the next time.

A night reduced by a very early version of SHOBS-P (before 1.7, with binning) is not reported: its colors are not real. **Save AAVSO report** says *Report not saved: … was reduced by an early version of SHOBS-P that binned before the debayer …*. Run photometry on that night again, or choose another night in the **Saving** box.

## One night or the whole series

The first box on the **Results** row says what **Save AAVSO report** and **Save light-curve CSV** will hold (from
2.4.0; no save asks any more):

- **Saving: night 5–6 Oct 2026** when a night is highlighted in the night table (and the series has more than one
  night). The highlighted night is the default.
- **Saving: whole series (8 nights)** with no night highlighted.

While a night is highlighted you can open the box and choose the whole series instead; the choice holds until you
highlight another night or none. After a save, the status line names what the file holds, together with the upload
offer, for example **Saved AAVSO_SZ_Lyn_….txt (it holds the night 5–6 Oct 2026) — upload to AAVSO WebObs with Open
AAVSO WebObs… on the Results row.**

![The Results row with the Saving box](img/15-results-row-scope.png)
*The Saving box at the start of the Results row.*

**Report each night once.** The simplest habit for a campaign: after you add a night, click it in the night table, save the report for just that night, and upload it.

### The duplicate warning

Saving a report never warns: many reports are saved and never uploaded. The warning comes when you upload, that is
when you press **Open AAVSO WebObs…** on the Output page.

- When the upload page opens, SHOBS-P marks the nights of the last report you saved as **sent**. The night table's
  **Sent** column then shows where and when, for example `✓ WebObs 2026-10-18`, and the log says **Marked sent to
  AAVSO WebObs: …**.
- If the last saved report holds a night that was already sent in another report, SHOBS-P asks before the page opens:

  > Night 5–6 Oct 2026 was already sent on 2026-10-06 (in AAVSO_…); AAVSO will hold duplicates. Open anyway?
  >
  > … holds it again. Upload only the nights not sent yet (save a report of just one night: highlight it first), or
  > delete the earlier upload at AAVSO. A night that was never really sent can be unmarked: double-click it in the
  > night table.

  **No** does not open the page.
- **Unmark a night.** If an upload never went through, or you deleted it at the AAVSO, double-click the night in the
  night table. SHOBS-P asks **Mark it as not sent?**; **Yes** clears the mark, and the next upload of a report with that
  night will not warn.

The marks are saved in the series file. The same marks and warning apply to the transit uploads (chapter 17).

## Which points go in

- Only **used** points: flagged points are left out while **Leave flagged points out (sat, drift, cloud)** is ticked (chapter 12). Points you trimmed are always left out, and the NOTES of that night's rows record the trimmed spans (from 2.4.0).
- Frames flagged during a planet transit are **always** left out. The log says how many.
- The magnitudes are as measured against your comps. The line-up checkboxes, the check-star correction and the airmass-corrected night means do not change the report.

If nothing is left, you see **No usable points to report for that choice: every point of it is flagged, trimmed or inside a planet's transit. …** Choose another night or the whole series in the **Saving** box, or untick **Leave flagged points out**.

## What is in the file

The file begins with `#` header lines: `#TYPE=Extended`, `#OBSCODE=`, `#SOFTWARE=Shiloh Hill Observatory - Photometry (SHOBS-P) 2.4.0` (the version you are running; the file is plain ASCII, so a plain hyphen), `#DELIM=,`, `#DATE=JD`, `#OBSTYPE=CCD`, and a line saying when SHOBS-P created it. Then one line per point:

| Field | What SHOBS-P writes |
|---|---|
| NAME | The Star ID |
| DATE | Julian Date (UTC) at mid-exposure |
| MAG, MERR | The magnitude and its error (photon noise, scintillation, and any extra for dew/haze). A point with no error gets `na` (from 2.4.0; it used to be written `0.000`, a perfect measurement). |
| FILT | The filter code, e.g. TG, V, CV, SI |
| TRANS | `NO` (not transformed) |
| MTYPE | `STD` |
| CNAME, CMAG | One comp: its name and instrumental magnitude. Two or more: `ENSEMBLE` and `na`. Decided night by night (from 2.4.0): a night left with fewer comps (one was off the frame or over the linear limit all night) is reported with its own set, and a night left with one comp is reported as a single-comp night. |
| KNAME, KMAG | The check star's name and, with one comp, its instrumental magnitude; with an ensemble, its calculated magnitude (from 2.4.0, as AAVSO's format asks), the value the Output page plots for the check star. |
| AMASS | The airmass, or `na` without a site and pointing |
| GROUP | `na` |
| CHART | The chart ID (`na` when the comps are not from an AAVSO chart) |
| NOTES | Your note, then for an ensemble `ens` and that night's comps' names (each in full), then the full name of a comp or check star whose CNAME / KNAME had to be shortened (`comp …`, `check …`), then the night key (e.g. `night JD2461319`), then any flag words on a flagged point you chose to keep; for stacked points, `points are stacks of 40 frames (effective exposure 30 s)` |

**Names longer than 20 characters.** AAVSO allows 20 characters in CNAME and KNAME. From 2.4.0 SHOBS-P shortens a
longer name in a way that still identifies the star: `Gaia DR3 929011703982360448` becomes `G929011703982360448`,
`APASS J024816.7+504250` becomes `J024816.7+504250`, `2MASS J02481220+5052548` becomes `2M J02481220+5052548`. The full
name goes in NOTES. AUIDs and TYC names fit as they are.

For stacked points (chapter 8, "Stacking when comps are weak"), each line is one stack: its time is the mean of its
frames' mid-times, and the NOTES give the stack size and its effective exposure (the sum of its frames'
exposures).

Stars from the AAVSO sequence appear under their **AUID**. Other stars appear under their catalog name. The comps named are the ones actually in use, including a choice made with **Use comps…** (chapter 11). For a Sloan filter, the notes also say which catalogs the comp and check magnitudes came from.

## Upload with WebObs

After saving (and, without an Output folder, a **Saved** dialog), the status line names the file (after the **⚠ No AUID** warning, if the star has no AUID) and points to **Open AAVSO WebObs…**, beside **Save AAVSO report** in the **Results** row of the Output page. That button checks for nights already sent and marks the report's nights as sent (see "The duplicate warning" above).

1. Press **Open AAVSO WebObs…** on the Results row. AAVSO's photometry submission page opens in your browser.
2. Log in with your AAVSO account.
3. Use the file upload, and choose the report file.
4. Read WebObs's check of the file before you confirm.

Before uploading, check three things in the file: your observer code, the chart ID, and the comparison magnitudes.

![The Output page after saving a report: the status line names the file, Open AAVSO WebObs… is on the Results row](img/15-webobs-offer.png)

---

Previous: [14. Time a maximum or minimum](14-time-a-maximum-or-minimum.md) · Next: [16. Prepare for a transit night](16-plan-a-transit-night.md)
