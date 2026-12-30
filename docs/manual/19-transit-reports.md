# 19. Reports

This chapter covers the files the Transit fit page writes and where they go:

- the AAVSO exoplanet report, for the AAVSO Exoplanet Database,
- the ExoFOP package, for TESS targets,
- the ExoClock upload file, for ExoClock,
- the plot PNG, the corner plot and the light-curve CSV,
- the settings file and the field image saved with a report,
- opening an EXOTIC report to compare its fit with SHOBS-P's.

All the save buttons are in the **Results** row at the bottom of the Transit fit page. They need a finished fit:
until there is one they are grayed, and hovering over one says *"Fit a transit first (Fit transit, above the
plot)."* (from 2.4.0). While the comparison-star check is still running, the AAVSO report, ExoFOP package, ExoClock
and plot PNG saves are grayed for a few seconds (*"The comps are being checked (a few seconds)."*), so the files carry
its result; they wake up by themselves.

## Where files go

If the Input page has an **Output** folder, every save goes there without a dialog, and the status line says what
was saved. A file already there is never overwritten: a new copy gets `_2`, `_3` and so on. The AAVSO report,
light-curve CSV, fit CSV, plot PNG, and the corner plot, settings file and field image saved beside them share one
number, so they sort together. A fit of an opened report (EXOTIC or another program) numbers only its own files: the
light curve of an earlier run still on the Output page is neither saved with it nor counted. Without an Output folder,
each save
asks where to put the file.

See [22. Files SHOBS-P writes](22-files-shobs-p-writes.md) for the full list of names.

## The AAVSO exoplanet report

To save and upload it:

1. Fill in **Observer code** on the Input page (**AAVSO report** box). It goes in the report's `#OBSCODE` line.
2. Optionally type a note in **Notes** (in Variable View); it goes in the report's NOTES. If the notes name a star
   that is not in this reduction, SHOBS-P asks before saving (chapter 17, "Notes that name another star").
3. Click **Save AAVSO exoplanet report…**.
   The file is called `AAVSO_<planet>_<DD-MON-YYYY>_SHOBS-P.txt`, for example `AAVSO_KELT-16b_05-OCT-2026_SHOBS-P.txt`.
4. The status line says *"Saved … — upload to the AAVSO Exoplanet Database (check its current instructions) with
   Open AAVSO Exoplanet Database… on the Results row."* Click that button, beside **Save AAVSO exoplanet report…**,
   to open the submit page in your browser.
5. Upload the file there.

The report uses the same format as EXOTIC's (`#TYPE=EXOPLANET`): a header with your site, filter, exposure,
binning, the priors and the fitted results, then one line per frame with the BJD_TDB time, the relative flux, its
error and the detrend columns. Times are always BJD_TDB.

**The detrend columns.** `#DETREND_PARAMETERS` names what the fit detrended with, and every data line carries one
column per name, in the same order (`DETREND_1`, `DETREND_2`):

| **Detrend** on the Transit fit page | `#DETREND_PARAMETERS=` | Columns line | Each data line |
|---|---|---|---|
| airmass | `AIRMASS` | `#DATE,DIFF,ERR,DETREND_1` | time, flux, error, the point's airmass |
| time slope | `TIME` | `#DATE,DIFF,ERR,DETREND_1` | time, flux, error, the point's BJD_TDB again |
| both | `AIRMASS, TIME` | `#DATE,DIFF,ERR,DETREND_1,DETREND_2` | time, flux, error, airmass, BJD_TDB |
| time curve (2.4.0) | `TIME, TIME_SQUARED` | `#DATE,DIFF,ERR,DETREND_1,DETREND_2` | time, flux, error, BJD_TDB, (BJD_TDB − the night's mean)² in days² |
| airmass + time curve (2.4.0) | `AIRMASS, TIME, TIME_SQUARED` | `#DATE,DIFF,ERR,DETREND_1,DETREND_2,DETREND_3` | time, flux, error, airmass, BJD_TDB, (BJD_TDB − mean)² |
| neither | (empty) | `#DATE,DIFF,ERR` | time, flux, error |

A point with no airmass has `na` in its airmass column. Before 2.4.0 every report had one detrend column holding the
airmass, whatever the list said: the AAVSO Exoplanet Database rejected a report fitted with both (*"not enough
fields; need 5"* on every data line), and a report fitted with time slope alone was accepted with the airmass under
the name TIME. If you uploaded a time-slope-only report made with 2.3.6 or earlier, save it again with 2.4.0 and
replace it. SHOBS-P still opens the older files (and EXOTIC's, with the airmass first) as before.

`#BINNING` is how the **camera** binned the frames, read from the frames' headers (`XBINNING`/`YBINNING`), for example
`2x2` for MicroObservatory frames; `1x1` when the headers name no binning. SHOBS-P's own **Binning** box is not the
camera's binning, so it goes into the NOTES instead, for example `SHOBS-P processing bin 1 (OSC superpixel base: 2x2
camera pixels per measured pixel)`.

> **Note:** the header carries your site latitude and longitude (`#OBSLAT`, `#OBSLON`), as the format requires,
> so they are uploaded with your data. Round them in the Site box before saving if you
> prefer not to publish your exact location; a few kilometers makes no difference to the BJD times.

SHOBS-P adds to the NOTES line, automatically, anything a reader should know. From 2.4.0 the most important items
come first (the verdict and any caution, the flip time, times left in JD_UTC, the O − C, what the ERR column holds),
and the long diagnostics (the reduction settings and gain, the two error terms, the robustness check, the time-curve
depth) are in the settings file saved beside the report, with one pointer in NOTES: `SHOBS-P: the settings and gain
and the two error terms are in the settings file saved beside this report`. On a flip night with everything on, the
one NOTES line had grown past 2,000 characters. A report of another program's fit has no reduction settings, so its
robustness check and two error terms stay in NOTES; so does everything in the ExoFOP package's fit text, which has no
settings file beside it. The items:

- the verdict, when it is not "detected" (for example `SHOBS-P verdict INCONCLUSIVE: …`),
- "timing usable, depth unreliable", with the reason,
- in a grazing fit, the dip as observed (from 2.4.0): `SHOBS-P: grazing fit; dip as observed 1.42 +/- 0.10 % (the Depth
  result is (Rp/R*)^2, poorly constrained)`, because the **Depth** in `#RESULTS` is not the dip there (chapter 17, "A
  grazing transit"). It says `near-grazing fit` when b is just short of the limit, and leaves out `poorly constrained` when
  (Rp/R*)^2 is known to 20 %,
- any trimmed span,
- any point left out as a single-point outlier (from 2.4.0: the frame, its BJD_TDB and how far it was from the fit),
- cloud-flagged frames put back into the fit,
- from 2.4.0, frames left out because the target's sky ring ran past the frame edge (`SHOBS-P: 7 frames left out
  of the fit: the target's sky ring ran past the frame edge (frames 31-37; as little as 62 % of the ring on the
  frame).`), or such frames fitted as they are (with **Leave flagged points out** unticked),
- times left in JD_UTC from a source report (see below),
- SHOBS-P's processing bin (see above),
- the O − C against the predicted Tc, for example `SHOBS-P O - C +5.38 +/- 11.15 min (+0.48 sigma; …) vs predicted Tc
  … at epoch 2362; ephemeris from …` (not for "no transit", or for times left in JD_UTC); when the Archive was down
  and SHOBS-P used its saved answer, the source ends `, from cache (fetched 12 Oct 2026)`; with a T0 or period you typed
  over the lookup's, it says `ephemeris from the Input page (T0 and period typed); T0 and period with no stated
  uncertainty` and gives the prediction no ± (from 2.4.0; before, it credited the catalog and wrote `+/- 0.000000`),
- on a night with a meridian flip, the flip time and the flip-step decision, written whether or not the step was
  kept, for example `SHOBS-P: meridian flip at BJD_TDB 2463218.67686; baseline step -1.45+/-0.05% (kept, dBIC 629) …`
  or `SHOBS-P: meridian flip at BJD_TDB …; Flip step not needed: …, no step in this fit`. A later refit of the report
  (by SHOBS-P or another program) then uses the same flip time. `#DETREND_PARAMETERS` does not name the step: it
  lists data columns only (see "The detrend columns" above), and the step is in the NOTES,
- (before 2.4.0) one line of reduction settings, starting `SHOBS-P settings:` (aperture, comps, check, frames left out, trimmed
  frames, detrending, gain, calibration, and, for stacked points, `points are stacks of 40 frames (effective exposure
  30 s)`). The gain part says which gain was used: `Gain 0.255 e-/ADU (header EGAIN)`, `Gain measured from the
  night's sky, 39.3 e- per image unit` (2.4.0), `Gain as the sky measured it with this camera before, 0.26 e-/ADU,
  …` (2.4.0: no EGAIN and no measurement that night), or `Gain from the sky's own noise, a lower limit of 28.7 e-
  per image unit`,
- what the ERR column holds (2.4.0): `SHOBS-P: ERR is each point's measured error x 1.234, scaled to the scatter and
  the red noise (raw reduced chi-square 1.31, red-noise beta 1.08)`, or `… not scaled …` when the scale is 1 (error
  bars are never scaled down). The ExoFOP package's `…_lightcurve.csv` says the same of its `rel_flux_err` in a `#`
  line under the Created line,
- (in the settings file from 2.4.0) with a comp check, the result with both error terms: `SHOBS-P: depth 1.84 +/- 0.05 (stat) +/- 0.04 (comps)
  %; Tc +/- 0.52 (stat) +/- 0.31 (comps) min (all comps 1.84 %; without each 1.80-1.88 %)`. The `#RESULTS` line keeps
  the statistical error alone,
- a parameter limited by its prior range (chapter 17, "The corner plot").

### The settings file and the field image

Beside the report, SHOBS-P writes:

- `…_settings.txt`: the full settings of the reduction, one per line: **Source**, **Aperture** (what the night was
  measured with), **Binning** (camera and processing), **Comps**, **Check**, **Frames skipped at photometry**,
  **Frames left out** (by flag and frame number), **Frames trimmed**, **Single points left out of the fit as outliers** (from 2.4.0; `none` unless you pressed **Leave it out and refit**), **Detrend**, **Calibration** (the masters, and
  the dark's exposure) and the **Gain** with where it came from (from 2.4.0, on a night with EGAIN, a **Gain check
  from the night's sky** line follows it, in the same unit as EGAIN: for example `Gain check from the night's sky:
  0.255 e-/ADU, 1.05 x the header EGAIN (3 e- per image unit; from 11 frame pairs, …)`, the image-unit figure being the
  electrons per measured pixel at SHOBS-P's processing bin (on frames the camera binned and averaged, the first
  figure is per stored ADU, as in the Gain row: `… 2.3 e- per stored ADU (camera bin 3x3 averaged), 1.05 x what the
  header EGAIN gives …`); and a **SHOBS-FLUX camera profile** line when FLUX has a
  profile for the camera; see "The gain behind the error bars" in [8. Photometry basics](08-photometry-basics.md)), **Scintillation** (on or off, with the telescope
  aperture and elevation the error bars used), **Telescope aperture box when the night was measured** (nights measured with 2.3.1 or
  later), and **Stacking** for stacked points. With it, you (or
  anyone you send it to) can reduce the night again the same way. Some rows in more detail:
  - **Comps** lists only what this night really measured, for example `Comps: C1, C2 (Use comps choice; measured: C1,
    C2, C3 (missing in 14 frames: off the frame edge), SP (as spare))`. A comp no frame of the night measured is not
    listed. Without a Use comps choice, the `(measured: …)` part is added only when it says something new.
  - **Frames skipped at photometry (reason: frame numbers)**: frames the photometry run could not measure, for example
    `every comp lost (off the frame edge): 158-213`, or `none`. **Frames left out (flag: frame numbers)** is a
    different list: frames the fit left out because of their flags.
  - **Calibration** names the dark flat master when there is one, and with no bias adds `dark flat used as the bias
    (no bias frames)`.
  - **Gain** on camera-binned frames says how the camera binned, for example `Gain 0.768 e-/ADU (header EGAIN); camera
    bin 3x3 averaged, so 6.91 e- per stored ADU used (from the sky's noise)` (chapter 7).
  - **Stacking**: `stacks of 40 frames (effective exposure 30 s) (sigma-clipped mean, whole-pixel shifts, never across
    a flip)` (chapter 8).
  - On an alt-az night where the field turned by about 180° between two frames, a row `Field turn: field turned 180 deg
    between frames … on an alt-az night (a meridian flip? check Mount)` (chapter 8).
  - **Fit inputs** (from 2.4.0): the exact values the fit started from, at full precision (15 significant figures:
    every digit the catalog gave, without the computer's rounding noise in a worked-out value, so a depth reads
    `0.019321`, not `0.019321000000000005`), so a later rerun can be checked for identical inputs. One row each: `Fit input period: 2.21857 +/- 1e-06 d`, **t0** and its error,
    **a/R\*** and **b** with their errors, the published **Rp/R\*** and depth, **T14**, the **Teff** and band the limb
    darkening was taken for (`V / clear table`, or `Sloan i' (Claret 2004)`), the **limb darkening prior** (u1, u2 and
    its width), the **shape priors used** (the published values with SHOBS-P's minimum widths, which can be wider
    than the catalog's), the **catalog** (with where the ephemeris came from when that is a different source; said once when it is the
    same), and the **lookup**: when the NASA
    Exoplanet Archive (or ExoFOP) answered, `from the lookup cache (fetched …)` when it did not, `typed on the Input
    page`, or `not looked up (the report's own values)` for a fit of an opened report. When you typed over some of
    the looked-up values on the Input page before fitting, the row names them: `…(live); typed over on the Input page
    after it: period, b`, and with a typed T0 or period the **catalog** row adds `ephemeris from the Input page (…
    typed)`. A fit of an opened report now
    gets a settings file too, holding these rows. The report's own `#PRIORS` line keeps its usual, shorter form, and
    the `#NOTES` line does not grow: the full values are here. A period with no error is written there without one
    (`Period=3.010635000`; before 2.4.0 `+/- 0.000000000`).
- `…_field.png`: the reference frame exactly as shot (never turned or mirrored), filling the picture on a smooth
  dark-gray background. The target, comps and check star are marked with their apertures to scale, with a scale
  bar at the bottom right. Yellow **N** and **E** arrows in the top-right corner show where north and east lie on
  the frame, from the plate solution. On a frame that is not solved, the corner says *"Orientation unknown (the
  image is not solved)"* instead. The line under the title (frame name, size, plate scale, apertures, chart ID)
  wraps onto a second line when it is long. When the target is itself an AAVSO sequence star (HD 219134 is one),
  only its own marker is drawn, with no extra sequence ring beside it. The log says *"Field image saved (as shot,
  N/E arrows): …"*. When the AAVSO's chart server answers, the AAVSO chart of the same field and size is saved next
  to it as `…_aavso_chart.png`. That chart is north up and east left, so use the arrows to match the two. If the
  chart server does not answer, the log says so and the **Save field image…** button reads **Fetch AAVSO chart**:
  press it later to fetch just the chart. The field image comes with the report, so once the report is saved the
  button reads **Field image saved ✓** and is grayed out (its tooltip gives the path); it never makes a second,
  identical `…_2_field.png` (from 2.4.0). A new night or reduction makes it **Save field image…** again. No field image is
  made for an opened EXOTIC report's fit, nor from another star's frame after **Load series…** (the log says
  *"Reduce a night of … first; the field image comes from a reduction …"*; chapter 10).

> **Caution:** The AAVSO's exoplanet section sets its own rules for what it accepts. Check its current
> instructions before your first upload.

## The ExoFOP package (TESS targets)

ExoFOP-TESS collects follow-up observations of TESS targets (TOIs and TIC stars). Uploading needs an ExoFOP
account.

To save the package:

1. Click **Save ExoFOP package…**. Without an Output folder, SHOBS-P asks for a folder ("Folder for the ExoFOP
   package").
2. SHOBS-P writes a folder named `ExoFOP_<planet>_<YYYYMMDD>_<observer code>_SHOBS-P` (the date is the UTC date of
   the first frame). Inside it:
   - `…_lightcurve.csv`: columns BJD_TDB, rel_flux, rel_flux_err, airmass, detrended_flux, model, residual.
   - `…_fit.txt`: the fitted values and the notes ExoFOP asks for (telescope and camera, pixel scale, binning (the
     camera's, and SHOBS-P's processing bin), aperture, transit coverage, and the comp-choice check, the leave-one-comp-out
     spread, as a diagnostic). When the planet's TOI status and ExoClock priority were looked up (chapter 16), the summary
     at the top has a **TESS TOI** line (with the target's ExoFOP-TESS address) and an **ExoClock** line. On a
     night with a meridian flip it has the *Meridian flip* lines and the *Flip step …* line, and **Detrending** says
     `airmass, meridian flip step` when the step was kept (chapter 17). From 2.4.0 it ends with a **Fit inputs (full
     precision)** block: the same rows as the settings file's *Fit input* rows (above).
   - `…_plot.png`: the transit plot.

The package is a plain folder, not a zip, and it does not contain the AAVSO report; save that separately if you want
to upload it too. Saving the same fit again into the same place makes nothing new (*"ExoFOP package unchanged: …"*).

To upload it:

1. Click **Open ExoFOP…**. SHOBS-P opens the target's ExoFOP-TESS page, found by its TOI number, else its TIC
   number. If neither is known, ExoFOP-TESS's home page opens and you search for the star there.
2. The first time, a message explains the upload: log in, use **Add new** in the Time Series section for the light
   curve and fit notes, and **Add new** under Files for the plot, with the same data tag.
3. The data tag has the form `YYYYMMDD_username_description_n`, for example `20261015_jsmith_SHOBS-P-transit_1`.
   The description may use only letters, numbers and hyphens.

## The ExoClock file

ExoClock (exoclock.space) collects transit times to keep planets' ephemerides up to date for the Ariel mission.
**Save for ExoClock…** writes two files into a folder of their own in the Output folder (from 2.4.0),
`ExoClock_<planet>_<YYYYMMDD>_<observer code>_SHOBS-P` (a second save of the same night ends in `_2`):

- `ExoClock_<planet>_<YYYYMMDD>.txt`, for example `ExoClock_TOI-2046b_20261027.txt`: the planet's name with no
  spaces (as ExoClock spells it) and the UTC date of the first frame. A few header lines start with `#` (planet,
  time format, filter, exposure, observer code, number of frames). Then one line per frame with three columns: the
  time in **JD_UTC** at **mid-exposure**, the relative flux (divided by its median, not detrended; ExoClock fits its
  own baseline; from 2.4.0 a meridian-flip step the fit kept is taken out of the points after the flip, and a header
  line says so) and its measurement error (ExoClock scales the errors itself). Only the frames the fit used are in
  it, as in the AAVSO report; flagged frames you put back with **Refit with flagged frames** are left out too.
- `ExoClock_info.txt` (always this name, since each folder holds its own): what to pick on ExoClock's upload form for that file: **Planet** (for example `TOI-2046b`),
  **Time format** `JD_UTC`, **Time stamp** `Mid-exposure`, **Flux format** `Flux`, **Filter** (a color camera's `TG`
  is listed as Johnson V), **Exposure time** in seconds, and the upload page's address.

> **Caution:** ExoClock's form starts on **Exposure start**. Change it to **Mid-exposure**, or every time is off by
> half an exposure. The status line points at the form notes: *"✔ Saved ExoClock_…_SHOBS-P: upload the .txt inside
> (what to pick on the form is in ExoClock_info.txt)."*

**Go to ExoClock…** opens the upload page (https://www.exoclock.space/upload/) in your browser; log in and upload the
`ExoClock_…txt` file. Chapter 17 walks through the form.


## The plot PNG and the light-curve CSV

- **Save plot PNG…** writes `<planet>_<filter>_<date>_SHOBS-P_transit.png`: the plot with a header above it holding
  the planet line, the verdict (in its color), the quality line, the parameter table and the notes. It works for
  report fits too. It is the best single picture of a result to share or keep. The legend sits under the residual
  panel.
- The **corner plot** of the fit is saved beside it, as `<planet>_<filter>_<date>_SHOBS-P_transit_corner.png`
  (chapter 17). **Save corner plot…** (Results row) opens the corner plot window, whose **Save PNG…** saves it on its
  own.
- **Save light-curve CSV…** writes the general light-curve CSV, the same as in Variables mode: one row per frame with
  magnitudes, errors, airmass, flags and much more (see [9. Reduce a variable-star night](09-reduce-a-variable-night.md)).
  It is in magnitudes, not the transit fit's relative flux.
- With a fit shown, the same button also writes the **fit CSV** beside it:
  `<planet>_<filter>_<date>_SHOBS-P_transit_fit.csv`, with the columns `BJD_TDB`, `rel_flux`, `rel_flux_err`, `model`,
  `residual`, `flag`, `airmass`, `segment` and (from 2.3.4) `rel_flux_err_raw`. `rel_flux` is the raw relative flux (not
  detrended); `segment` says `before flip` or `after flip` on a night with a meridian flip. `rel_flux_err` is the error
  bar the fit used: the raw error (`rel_flux_err_raw`, from photon noise, sky and scintillation) times the scale **S**,
  and a `# Errors:` line above the columns gives S, the raw reduced chi-square and the red-noise β, so a reduced
  chi-square rebuilt from `rel_flux_err` (about 1 by design) is not mistaken for the raw one. Trimmed points are included and flagged `trimmed`. Without an Output folder it is named after
  the light-curve CSV you chose (for example `mine.csv` and `mine_transit_fit.csv`). For a report fit only the fit CSV
  is written; if the report's times stayed in JD_UTC, the first column is `JD_UTC`. For the detrended flux, use the
  CSV in the ExoFOP package. Under the `# Created` line, comment lines starting with `#` give the planet, filter,
  fitted Tc and verdict, the O − C, what the columns hold, and the time of the meridian flip if there was one.
  **Multi-night…** reads the night back from them (chapter 17).
- **Save field image…** saves the field image on its own, before any report is saved (see above).

![A field image as saved](img/19-field-image.png)

*The field image of HD 219134: the frame as shot, with N and E arrows at the top right and the stars marked.*

## Compare with an EXOTIC report

You can open an AAVSO exoplanet report written by EXOTIC (or by SHOBS-P, or any program using that format), and
SHOBS-P refits its light curve and shows both results side by side. This is useful to check a reduction, or to
look again at an older observation.

To open a report:

1. On the Transit fit page, click **Open AAVSO exoplanet report (EXOTIC)…** and choose the `.txt` file.
2. The old plot clears and the page says *"Report loaded. Set the detrend and press Fit transit …"* (a report without
   an ephemeris first has one looked up). Press **Fit transit**. A brown banner above the plot says what is being fitted, for
   example *"Fitting an EXOTIC 4.3.2 report: WASP-12 b, 05-OCT-2026, 210 points from AAVSO_WASP-12b.txt. Your … photometry
   is kept; choose its night above (or Close report) to go back."*
   A report SHOBS-P wrote is refitted as its fit was made (from 2.4.0): with its own priors from `#PRIORS` (a/R*,
   b and the limb darkening) and its measured errors (ERR divided by the S its NOTES give), so the refit can
   reproduce the reported numbers; the page's note says so. When the Input page holds the same planet, its priors
   are used instead (the errors are still the measured ones), and the note says that. Before, b was left free, the
   limb darkening came from a default star, and the scaled errors were scaled again. When you save the refit, its own
   NOTES items (verdict, dip, O − C, error scale, flip step) take the place of the first fit's; what the report says about
   the data stays.
3. When the fit is done, the table has a fourth column with the report's own values (headed with its software, for
   example **EXOTIC 4.3.2 report**), and the plot shows the report's model as a pink dashed line.

![SHOBS-P refitting an EXOTIC report](img/19-exotic-side-by-side.png)

Things to know:

- **The planet.** SHOBS-P uses the report's planet, unless the Input page names the same planet. The report's
  planet is used only for the report's own fit on this page. **Run photometry** and everything that comes from a run
  (the check that a transit falls in the lights, the ephemeris, O − C and the report fields) always use the Input
  page's planet. A new run closes the report, and so does **New reduction** (Input page).
- **TOI and ExoClock lines.** The *TOI-… / ExoClock: …* lines under the Results row follow the planet the page is
  fitting: for a report of another planet than the Input page's they are hidden.
- **The ephemeris.** If the report has no predicted mid-transit, SHOBS-P looks one up (NASA Exoplanet Archive, then
  an EXOTIC `inits` file next to the report). Without any, no O − C is given.
- **Time systems.** BJD_TDB is used as it is. HJD is moved to BJD_TDB (+69.184 s). JD_UTC is converted when the star's
  position is known from the Input page or the lookup. If it is not, SHOBS-P looks the star up from the report's
  planet (NASA Exoplanet Archive; from 2.4.0) and converts the times when the answer is in: the banner reads *"The
  report's times are JD_UTC: SHOBS-P is looking up its star's position to convert them to BJD_TDB…"* and then *"…
  SHOBS-P converted them to BJD_TDB at the position of its star, looked up from the planet (NASA Exoplanet
  Archive)."* **Fit transit** pressed meanwhile waits for it. Only when that lookup finds nothing are the times kept
  as JD_UTC, and a warning says Tc may be off by up to about 9½ minutes, with no usable O − C; enter the star on the Input
  page and open the report again.
- **What is not available.** **Comp health…**, **Use comps…**, **Refit with flagged frames** and the comp check
  need your own photometry, so they are off for a report.
- **Going back.** Click **Close report**, or pick one of your nights in **Night**. Your own photometry was kept. The
  banner's *Your … photometry is kept* part is there only while a series is open; after **New reduction** the report
  is closed anyway.

You can save the AAVSO report, ExoFOP package, fit CSV and plot of a report fit like any other.

---

Previous: [18. When the fit says "inconclusive" or "none"](18-inconclusive-or-none.md) · Next: [20. Scan a field](20-scan-a-field.md)
