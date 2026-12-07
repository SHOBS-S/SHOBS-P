# SHOBS-P User's Manual (version 2.4.0)

**2.4.0 edition.**

> November 2026. Written for SHOBS-P 2.2.18, updated for 2.2.19 (Linux and Mac start files, New reduction,
> defocused stars, the linear limit, the corner plot and multi-night transit timing, among others) and for 2.2.20
> (one busy bar for every wait; the field image as shot with N/E arrows; New reduction resets the Output page notes,
> and a report whose notes name another star asks first; the No-AUID warning; Save for ExoClock; a roomier
> Multi-night window with its own corner plot; airmass in the transit-fit CSV; a simpler Linux and Mac setup that
> prefers Python 3.13) and for 2.2.21 (the site's time zone; TOI status and ExoClock priority at planet lookup; a
> saved copy of each lookup for when a service is down, with Clear cached catalogs; Fit the series' nights…; report
> saves that keep the series' own site) and for 2.3.0 (stacking when comps are weak; comps off the frame edge and
> Measure skipped frames; the Dark flats box; error bars on camera-binned frames; the meridian-flip step in the transit
> fit; the planet lookup from the host star; chapter 16 rewritten now that Tonight's transits and the Transit planner
> are gone; Save corner plot in the Results row) and for 2.3.1 (the Telescope aperture follows the telescope; a
settings file for Variables reports; the short-night period search; a catalog outage named as such; the frame-edge
warning for comps and the check only, with a better check star) and for 2.3.2 (a site typed for someone else's frames
is asked about before it is saved; the transit fit waits for Fit transit; Plot bins; the Free shape check per
parameter; pier sides within 10°; Calibrate runs the Scan folders checks; a roomier Photometry image; the Mac app from
Create shortcut.command) and for 2.3.3 (damaged catalog answers turned away; the new-version check; the Export window's result line; Time of max/min listing the saved times, with Elements from saved times) and for 2.3.4 (series comps and check placed after the solve; markers that follow a new reference frame; Comp health zero points; the fit CSV's raw error column; how S1–S4 are chosen; starting a new series) and for 2.3.5 (safe default buttons on every "…anyway?" question; the two-star solve asked on every solve; a held flip-step night no longer blocks the other saves; the comp-choice check on the main fit's frames; a comp missing in part of the night named before the fit; the self-test's result line; the Windows setup working like the Mac and Linux one) and for 2.3.6 (one ⚠ / ✖ / ✔ vocabulary with plain notes plain; the leveled log and job summary; a run's findings in reports and settings files; skipped frames ⚠ only above 10 % of the night; chapter 23 listing every message and its sign), checked against the program. Screenshots were retaken on 2.3.0
> wherever the page or its version line changed, and on 2.3.2 for the pages 2.3.2 changed (the Photometry page, the
> Transit fit page and the WebObs offer), and on 2.3.3 for the pages 2.3.3 changed (the Credits page and the Time of
> maximum / minimum window), and on 2.3.4 for the pages 2.3.4 changed (the Photometry page and its Stars panel,
> the Comp health window, and the Also measure R and B setting).
> 2.4.0 (December 2026) is described throughout, marked "(2.4.0)" or "from 2.4.0" where it changed something;
> chapter 27 (how the comps are suggested and the gain measured) is new.
> Each chapter is its own file in this folder; this page is the table of contents.

## Part 1 — Getting to know SHOBS-P

1. **[Welcome](01-welcome.md)** — what SHOBS-P is, who it is for, what it does not do.
2. **[Installing and starting](02-installing-and-starting.md)** — Python, the release zip, shortcuts, first launch, Linux and Mac start files (which Python, what the first start says, pip_log.txt), the self-test, starting afresh.
3. **[A tour of the window](03-tour-of-the-window.md)**
   - The three modes and their colors: Variables (navy), Transits (green), Discovery (plum).
   - The five steps: Input → Blink → Calibrate → Photometry → Output.
   - Page titles, the status strip and the busy bar, warnings and cautions, the Credits page.
   - Where settings are kept, and what is never saved (for example your site, unless you enter it).
4. **[Before your first night](04-before-your-first-night.md)**
   - Your site and optics (Input page Site and Optics boxes), including the mount (German equatorial or alt-az).
   - Color (OSC) or monochrome camera, and color images that are already debayered; filters, including Sloan g′ r′ i′.
   - Calibration frames: bias, darks, dark flats, flats; matching flats to the rotator angle (also on alt-az mounts and derotators); saved masters.
   - Folder layout that works well.

## Part 2 — Common steps (all modes)

5. **[Input](05-input.md)** — choosing folders (including Dark flats), target lookup, New reduction, the series line (Load / Close series), what the program checks in your headers (another star's frames, mislabeled frames, mixed binning).
6. **[Blink](06-blink.md)** — playing the frames, stretch, rejecting and keeping frames, the rejected list, frame numbers.
7. **[Calibrate](07-calibrate.md)** — what happens, masters reuse, dark flats, camera binning and the gain, common warnings.
8. **[Photometry page basics](08-photometry-basics.md)** — auto-solve, the image view (zoom, pop-out, compass, View box, stretch), the step strip, clicking stars and how names and magnitudes fill in, apertures and Suggest apertures, defocused stars, the linear limit, running photometry and the questions it may ask, comps near the frame edge and Measure skipped frames, stacking when comps are weak (the Stack row and the Points switch).

## Part 3 — Variables mode

9. **[Reduce a variable-star night](09-reduce-a-variable-night.md)** — target, comparison stars (AAVSO sequence first), check star, run, read the light curve.
10. **[Build a multi-night series](10-build-a-multi-night-series.md)** — starting a new series (the first night sets the rules), add a night (comps placed after the solve), the "same star" and equipment questions, night notes, saving, the backup copy.
11. **[Check your comparison stars](11-check-your-comparison-stars.md)** — Comp health, Use comps, correcting a catalog magnitude, spares, zero-point warnings.
12. **[Flags and bad data](12-flags-and-bad-data.md)** — saturation, cloud, dew/haze (the Keep question), planet transits in a variable's frames, pier side.
13. **[Look for a period](13-look-for-a-period.md)** — the periodogram, what "significant" means here, aliases, the airmass check.
14. **[Time a maximum or minimum](14-time-a-maximum-or-minimum.md)** — Time of max/min, O − C.
15. **[Submit to AAVSO](15-submit-to-aavso.md)** — the Extended report, AUIDs, single-night vs series reports, uploading with WebObs, the duplicate warning and the Sent column, the No-AUID warning, the notes check.

## Part 4 — Transits mode

16. **[Prepare for a transit night](16-plan-a-transit-night.md)** — planet lookup by any name or by the host star, TOI status and ExoClock priority, choosing the night, baseline, meridian flips and the zenith keyhole.
17. **[Fit a transit and submit it](17-fit-a-transit-and-submit-it.md)** — the Transit fit page, the verdict, O − C, rms lines, the meridian-flip step, leave-one-comp-out, Trim, Comp health and Use comps on this page, the corner plot, per-frame or stacked points, multi-night transit timing.
18. **[When the fit says "inconclusive" or "none"](18-inconclusive-or-none.md)** — gaps, one-sided baselines, cloud-flagged frames, the depth-unreliable warning.
19. **[Reports](19-transit-reports.md)** — AAVSO exoplanet report, ExoFOP package, the fit CSV, the settings file and field image, opening an EXOTIC report for a side-by-side fit.

## Part 5 — Discovery mode

20. **[Scan a field](20-scan-a-field.md)** — solving, known variables, Faintest magnitude, the threshold, the two Suspect tests, the scan table and suspect kinds, the night's suspects file.
21. **[Check a suspect](21-check-a-suspect.md)** — what a suspect is, Check neighbors, Outside data, the watch list (remembered between sessions), adding nights, exporting light curves.

## Part 6 — Reference

22. **[Files SHOBS-P writes](22-files-shobs-p-writes.md)** — names, folders, the "Created" line, series files.
23. **[Messages explained](23-messages-explained.md)** — Part A: the warnings, questions and grayed-button notes that need you, what they mean, what to do; Part B (appendix): the plain notes in the log.
24. **[Troubleshooting](24-troubleshooting.md)** — the self-test, the log file, pip_log.txt, typical problems.
25. **[Glossary](25-glossary.md)** — comp, check, ensemble, AUID, BJD_TDB, O − C, scintillation, superpixel, stack, dark flat, flip step, and more.
26. **[Credits and how to cite SHOBS-P](26-credits-and-citing.md)** — the Copy button, DOI, CITATION.cff.
27. **[How SHOBS-P chooses comps and measures the gain](27-how-comps-and-gain-are-chosen.md)** — the rules behind the suggested comps (S1–S4, CK): the catalog rules, the Gaia DR4 constancy check, close pairs, the comp survey of the night's frames, the meridian-flip set; and how the camera gain is measured from the night's sky.

---
*Screenshots are from SHOBS-P 2.2.17–2.3.0 on Windows; every window that shows the version, and every page that 2.3.0 changed or added, was retaken on 2.3.0 (one exception: the No AUID shot in chapter 15 stays from 2.2.21, because its example star now has an AUID).*
