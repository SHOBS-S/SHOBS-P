Shiloh Hill Observatory – Photometry (SHOBS-P)  2.4.0
======================================================

Desktop app (Windows 10/11, macOS, Linux) for photometry with color (OSC) and monochrome cameras: variable-star light curves and AAVSO
reports, exoplanet transit fits and AAVSO exoplanet reports, and a field scan that finds stars that vary.

Quick start
1. Install Python 3.11 or newer (python.org, "Add python.exe to PATH" ticked; Anaconda also works). Double-click "Create shortcuts.bat"
   in this folder, then "Run self-test.bat" (it should end with "Self-test passed").
2. Try it first: on the Input page press "Try it with sample data…" and pick an empty folder; every box is filled and
   the stars are marked (with no site set yet, "Site unknown" is ticked for that night). Then Blink, Calibrate,
   Photometry, Output.
3. Your own frames: Input (folders, Scan folders, site and optics once, the target's name then Enter), Blink (reject bad
   frames), Calibrate (camera pattern or MONO; Build masters and calibrate), Photometry (the image solves itself;
   click the target, comps and check star, Run photometry), Output (light curve and AAVSO report; transit fit; or field scan).
4. Problems and ideas: GitHub Issues (github.com/SHOBS-S/SHOBS-P/issues). Attach selftest_log.txt and .shobs_p.log
   (in your user folder) and a screenshot.

Process flow
1. Input: folders of bias, dark, dark flat (optional), flat, and light FITS, and an optional Output folder; the target (type the Star ID
   and press Enter: SIMBAD, then VSX, fill RA/Dec); AAVSO observer code and chart; site and optics. (Comparison and check stars are chosen on the
   Photometry page.)
2. Blink: step through raw lights (or flats) and reject trails, clouds, and bad guiding. Rejected frames stay on disk.
3. Calibrate: master bias, exposure-scaled master dark, master dark flat (if given), normalized master flat. Each
   light becomes (light - bias - dark) / flat; with no bias, the dark flats stand in for it, and the flats become
   flat - dark flat. The first light is then debayered (superpixel; the channel is chosen on this page:
   green is the default, AAVSO TG with V comps; red is TR, blue is TB, luminance is CV; MONO for monochrome cameras)
   and the app goes straight to Photometry.
4. Photometry: mark the target, one to ten comparison stars (C1-C10), and the check star. The image is solved on
   its own when the page opens (from the plate solution in the FITS header, or against the catalogs), and every
   catalog is asked at once: the AAVSO sequence, Gaia DR4 (DR3 when DR4 does not answer), APASS DR9 and Tycho-2, merged into one list (one entry
   per star, high proper-motion stars moved to the night's date). With Comps or Check selected, clicking any star
   fills in its ID and magnitude, whichever circles are shown. Names: Tycho, then APASS, then Gaia (the other names
   are kept, and typing any of them finds the star). Magnitudes: the AAVSO sequence first, then Gaia's synthetic
   photometry (DR4, then DR3), then APASS, then Gaia's V worked out from G, then Tycho (Sloan: AAVSO, APASS, Gaia,
   Tycho); the panel says where each came from. AAVSO sequence stars are always circled in cyan with their chart label
   (91 = V 9.1) and are suggested first; a sequence comp puts the AAVSO chart ID in the Chart box (otherwise na).
   The Circles box only chooses which catalog's circles are drawn. Type a name or RA/Dec in an empty comp or check
   slot and press Enter to put the marker on that star. Solve again retries (for example after a catalog did not
   answer). Every frame is aligned to the marked frame (shift, rotation, meridian flip). After the run, the Stack row
   says whether stacking frames would help (weak comps); Stack measures stacks of N frames, and the Points box
   (Per frame / Stacked) chooses which set the results use.
5. Output: light curve, folded curve, check-star plot, Lomb-Scargle periodogram; AAVSO Extended report, CSV, PNG.

Run on Windows 11
Python 3.11 or newer: python.org (with "Add python.exe to PATH" checked) or Anaconda/Miniconda.
Double-click "Create shortcuts.bat" once: it finds Python, makes SHOBS-P's own environment, installs the packages and puts a SHOBS-P icon on the Desktop and
in the Start menu. Pin it by right-clicking the running app's taskbar button (Pin to taskbar); the shortcuts carry the
app's ID, so the pin keeps the SHOBS-P icon and name. The shortcut starts the app without a console
window; any error message is shown in the app and written to .shobs_p.log in your user folder. Run it again if you
move the folder. run_windows.bat still works and shows the console, which is handy when something goes wrong.

Run on Linux or a Mac (2.2.19; Python choice 2.2.20)
Linux: install Python 3.11+ with Tkinter (Debian/Ubuntu: sudo apt install python3-tk python3-venv; Fedora: sudo dnf
install python3-tkinter; Arch: sudo pacman -S tk), unzip SHOBS-P in your home folder, open a terminal there and type
./run_linux.sh (the first start sets up SHOBS-P's own environment in ~/.local/share/SHOBS-P and downloads the
packages; later starts skip that). ./run_linux.sh --desktop adds an applications-menu entry; ./run_selftest.sh checks
the install.
Mac: install Python 3.14 from python.org (it includes Tk; 3.13.17, the last 3.13 with a Mac installer, works too), unzip SHOBS-P, and double-click "Start SHOBS-P.command".
The first time macOS may refuse a file from an unidentified developer: right-click (or Control-click) it, Open, Open
(macOS 15 and newer: System Settings > Privacy & Security > Open Anyway). Or, in Terminal, in the SHOBS-P folder:
xattr -d com.apple.quarantine *.command *.sh. Keep the Terminal window open while SHOBS-P runs. "Run
self-test.command" checks the install. SHOBS-P's environment lives in ~/Library/Application Support/SHOBS-P.
"Create shortcut.command" (2.3.2) makes SHOBS-P.app with the SHOBS-P logo in Applications and a SHOBS-P link on the
Desktop (drag it to the Dock); it starts SHOBS-P through Terminal and puts that window in the Dock while SHOBS-P
runs; it comes back when SHOBS-P closes (macOS lets Terminal read Downloads, Desktop and Documents). Run it again if
you move the folder.
Which Python (2.2.20): SHOBS-P tries the Pythons it finds in the order 3.13, 3.12, 3.11, then newer ones, and only
installs ready-made packages, so it never asks to compile anything (no "developer tools" prompt on a Mac). A
brand-new Python (e.g. 3.15) often has no ready-made packages yet; SHOBS-P then says so and moves on to the next
Python. If none works it says what to install. pip's own messages are in pip_log.txt next to the environment.
Starting afresh: delete that SHOBS-P folder (Linux or Mac) and the next start sets everything up again.

Modes (2.0)
The three buttons at the top of the sidebar switch modes; the whole frame takes the mode's color and the banner
names it. Input, Blink, and Calibrate are shared, and calibrated frames and marked stars carry over.
- Variables (navy): light curves, periods, color, comp health, and AAVSO reports, as before.
- Transits (green): the planet on the Input page, then photometry as in Variables, then the Transit fit page
  (see New in 2.1).
- Discovery (plum): Scan field is the main button on the Photometry page, and the scan results fill the Output page.
A series file records its mode. Loading one switches to its mode; series from different modes are never merged.

New in 2.4.0 (S = shared by every mode, T = Transits, V = Variables, D = Discovery; GitHub issue numbers in
brackets; [Fable review] = from the independent review of all four SHOBS apps, December 2026)
- S  Las Cumbres Observatory (LCO) frames [158]: raw .fits.fz frames with LCO's own bias and flats, site, elevation,
     optics, gain and frame type from LCO's header names, the overscan strip left out. The telescope's name gets its
     site, since LCO moves cameras between sites.
- S  Wide fields and LCO nights, from John's first six LCO runs (24 Dec 2026) [162, 163]:
     A spare or color-calibration star far from the center of a wide field is measured on the star, or left out (also
     when no star shows there); a watch star is moved onto its star only when the light under its marker clearly is not it.
     Its catalog position can be off by most of the aperture there, and the centering then settled on noise beside it
     in some frames (TYC 3993-517-1 jumped 0.45 mag). RESULTS-CHANGING for such stars only.
     A loaded comp's known magnitude picks its star when fainter catalog stars are near.
     The mount of an LCO telescope is set for it. Calibration frames of another size than the lights are left out and named.
     The color warning no longer depends on how far the comp is from the center.
- S  A defocused field solves (28 Dec 2026): each donut counts as one star, at the middle of its light; its bright knots
     counted as two or three, so an LCO night stayed "Not solved", and catalog stars sat about 7 px off (now 1 to 3).
     A donut field near the limit no longer takes its star size from noise (1.7 px for rings of 9.6 px): RESULTS-
     CHANGING for the suggested aperture on such nights.
- S  A night of a far telescope added to a loaded series is stored with that telescope's name and aperture; it was
     stored with yours. The scintillation part of its error bars follows the right aperture.
- S  Closing a series no longer puts another telescope's site under the lights in use, nor keeps it for their telescope
     (an LCO Tenerife night got the Texas site: airmass 1.52 for 1.22). An LCO header's site is always used. RESULTS-
     CHANGING for the airmass and local times of such nights; magnitudes are the same.
- S  A filter named "Bessell V" (two l's, the correct spelling), B, R or Rc is that photometric filter (29 Dec 2026); it was
     reported as CV. So was "Johnson-Cousins R". Brackets in a filter name do not matter. RESULTS-CHANGING for nights shot with such a name.
- M  Variables: the check star's sigma in the Series box and over its plot is the night table's Check sigma (robust
     scatter); on one night they read 0.004 and 0.003.
- S  "1 other star inside the aperture" leaves the Findings when you mark another star in that slot, clear it, or change
     the aperture so that it no longer holds; it follows its star when comps change slots.
- M  Transits: a grazing fit shows the dip as observed first (30 Dec 2026), with (Rp/R*)^2 beside it, marked poorly
     constrained when it is: table, plot legend, NEB check, the ExoFOP fit file and the AAVSO report's NOTES. TOI-3711.01's 1.4 % dip read "6.77 +/-
     10.90 %". The fit, Tc and the verdict are the same.
- M  Transits: a T0 or period typed over the looked-up one is credited to the Input page, not to the catalog, on the page
     and in every saved file, and a typed T0 no longer shows "+/- 0.0e+00" (or +/- 0.000000000 in a report's #PRIORS).
- M  Transits: a SHOBS-P report opened, refitted and saved again no longer keeps the first fit's results in its NOTES.
- M  Transits: the NEB check's Verdict column is as wide as its text, with a scroll bar when the window is narrower.
- S  Comps that drift [168] (31 Dec 2026): a comp that drifts more than 15 mmag through a night is no longer suggested, and
     Comp health calls it SUSPECT (new column: Drift in night). A comp is noisy from 7 to 10 mmag, by the night's own
     stars (it was always 10). The verdict no longer says steady where the pier-side column does not. Changes which
     comps are suggested; the photometry is the same.
- M  Transits: with Auto detrend, a refit of the Robustness check uses its own detrend when its data speak against the fit's [170]. RESULTS-CHANGING for
     the check's spread: on TOI-2364 b a refit with the wrong detrend moved Tc by 9 min; with its own, 1.6.
- M  Transits: the same for the comp check (each comp left out). RESULTS-
     CHANGING for the (comps) error in the notes and the saved files; the fit, its depth, Tc and statistical errors are the same.
- M  Transits: the Robustness check opens a window with every refit [171]: depth, Tc shift, rms, detrend, flip step.
     Robustness results... opens it again.
- M  Transits: the result line wraps in the page; the robustness window no longer repeats its cautions' numbers.
- S  A close double in Tycho-2 (two stars under 2" apart) counts as one star, its light added up, as Gaia's pairs are
     [173]: LCO's TYC 4006-454-1 is V 6.950 with its companion, not 7.109 (or the companion's 9.120). RESULTS-CHANGING
     for a new pick of such a star with Tycho-2's magnitude, and such a star is no longer turned away as crowded by its own
     companion, so a new night can have it as a spare or in the color fit. A saved series keeps the magnitude it has.
- S  In a series, a comp that is a close double keeps its own name and catalog magnitude (a save could
     replace them with its companion's), and a magnitude label ("7.1") is no longer kept as a name. The magnitude the series uses
     was never changed by it: every measured number is the same.
- S  Browse opens one level above the folder in the box; an empty box opens above the last frames folder picked, on any
     drive, also after a restart.
- S  Loading a series no longer solves the last frames' image by itself: only when you open the Photometry page.
- S  The comp survey no longer starts while you are on the Output page (a solve could end after you had gone on): it starts
     when you go back to the Photometry page.
- S  "Other star inside the aperture" says how bright it is; the centering caution no longer sends you to Suggest... when
     the aperture is already as large as the suggested one.
- S  Two telescopes on one evening [159]: the second run is stored beside the first in a series instead of replacing it.
- S  The self-test says so while it waits for SIMBAD [160].
- S  Defocused nights near the donut limit [151]: the brightest spot and the middle of the light of up to 15 stars are
     compared, and near the limit up to four more frames of the night are asked, so soft donuts are centered on their
     light. RESULTS-CHANGING on such nights only (HD 219134 through a mono camera, r 13: scatter 0.039 -> 0.029 mag);
     in-focus nights are measured as before.
- V  The period search waits for Refit period (the first one runs by itself): a changed range, bins, Points or
     Corrections setting, trim or comp set grays the old numbers and the button reads "Refit (settings changed)". One night
     is never "Reliable", nor a period whose equal lies outside the range you searched.
- T  The first transit fit after a photometry run starts by itself, with Detrend on Auto (BIC); after that every fit
     waits for the button, as before.
- S  The comp survey waits (90 s at most) for the catalogs still answering, reads the night once, and is not read again
     when the image is solved again; new stars that come later are offered on a button. The Stars panel says when the
     suggestions are coming. Run photometry starts at once when comps and check are marked, and reads "Waiting for
     comps..." when it does wait.
- S  SIMBAD's Harvard mirror is asked too; the self-test skips the Star ID lookup when SIMBAD is down.
- S  Typed magnitudes: on a night just measured and not saved yet, a magnitude you type is taken (the points follow);
     only a saved or many-night series puts its own back. "Use my series' magnitudes" fills the boxes with the ones an
     earlier series of the same star uses, so a new series starts on its scale.
- S  Save series asks before it saves one star's series into another star's file or file name.
- M  Transits (RESULTS CHANGE for weak ephemerides): when the predicted time is too uncertain to start from, or there is
     no T0, the run is searched for the best dip first, with every detrend choice; such a dip needs dBIC 30 over every
     smooth trend, and both its ends, to count as detected. TOI-3711.01 on 20 Dec went from "a flat
     line fits about as well" to a 0.7 % dip found and timed (inconclusive on one night). "No transit" also says when the transit may have fallen
     outside the run, when Auto's trend takes up a dip, and when the flat line does not fit either [#152].
- S  Another telescope's lights keep their site and optics when you change the star or press New reduction; a candidate
     and its star (TOI-3711.01, TOI-3711) are one target [#153].
- S  A derotator that turns back once in the night is recognized: no false question about the flats' angle [#154].
- S  The status strip shows one short line; long notes (camera gain, suggested comps) go to the Log [#155].
- M  Transits, NEB check: stars that share an aperture are judged together, and a catalog's blend of two stars is folded
     into them [#156].
- M  Discovery: the field scan opens with Hide known variables ticked, with the count [#157].
- S  Smaller things: a donut's second bright spot is not "another star inside the aperture"; a slot's aperture note
     follows the aperture, and a typed magnitude is not called the catalog's; the count of variables in the frame; the
     old "Photometry done" line goes when it no longer applies; a suggested comp's own note no longer argues with it; no
     thick ring left on a marked comp; Also measure R and B is grayed for a mono camera.
- S  Which catalog magnitude a new comp gets [135]: the order now goes by where each magnitude came from. AAVSO
     sequence first, then Gaia's synthetic Johnson-Cousins photometry (GSPC, from its spectra: DR4, then DR3), then
     APASS DR9, then Gaia's V worked out from G and BP-RP (fainter stars, or when only Gaia's mirror answers), then
     Tycho-2 (was: sequence, APASS, Gaia, Tycho). Checked against 579 Landolt standard stars: Gaia DR3's synthetic
     V scatters about 0.008 mag at G 10-14 (APASS 0.016-0.019) and stays good at the bright end and for very red
     stars, where APASS saturates (G <= 10: Gaia 0.005, APASS 0.030 with 9 % of stars off by more than 0.1). A
     synthetic magnitude Gaia flags outside its validated range keeps its place and its note; a star whose G
     photometry Gaia DR4 calls unreliable goes after APASS. B, R and I follow the same order, and so does B-V
     (both bands still from one catalog); Sloan bands keep AAVSO, APASS, Gaia, Tycho. On a night the ESA archive
     does not answer (mirror or VizieR: V from G only) a new comp takes APASS's V. RESULTS-CHANGING (typically a
     few hundredths of a magnitude) for new comps without a sequence value, their B-V, circle labels and Discovery
     field-scan magnitudes; a series keeps the magnitudes it already has (clicking a series comp now often offers
     Gaia's value under Series magnitudes...: Keep series value keeps it).
- S  A slow Gaia archive no longer costs the night its Gaia magnitudes [143]: when the ESA archive takes longer
     than the solve waits (32-106 s on 15 Dec 2026), the solve goes on with Gaia DR3 from VizieR for now and the
     archive is still asked in the background (up to 2 1/2 min). When its DR4 answer comes, it is kept for the field
     and the image is solved again by itself from that copy, with Gaia's own V; later solves read it at once. One
     ask per field at a time. Was: the archive was cut off at 25 s, so every solve that night used V from G.
- S  Bright comps get Gaia's synthetic V again on a DR4 night [144]: Gaia DR4's synthetic photometry catalog starts
     at G 10, so brighter stars took APASS's V or a V worked out from G. They now get Gaia DR3's synthetic B, V, R, I,
     as Gaia's own DR4 paper advises (Bellazzini et al. 2026), named 'Gaia DR3'. DR3's answer is kept by star, so it
     does not change from solve to solve. A saved catalog answer is asked again once.
- T  Robustness check on a fit limit [145]: on a partial night the least-squares refits can all run to the fit's
     limit for Rp/R* (0.59), so every refit gave the same depth and the check read "depth 34.81-34.81 %, +/- 0.000 %",
     as if perfectly robust (Joanna Puszkarska's Qatar-2 b night). Each refit now records any limit it ran to
     (Rp/R*, b at grazing, a/R*, Tc at the edge of its window). Those fits are named and left out of the depth range,
     the spread and "moves it most", with a caution (never a pass); when the night as fitted, or most refits, run
     to a limit, the check says Inconclusive with a caution, under any verdict. The aperture and sky-ring variations
     leave out a frame where their own wider ring cuts the target's.
- S  The target's sky ring cut by the frame edge is flagged [146]: on a frame where the target's sky ring runs past the
     frame edge (the edge rule comps already follow), the frame is flagged 'sky ring cut' (ringcut) and left out like
     other flagged frames, with the share of the ring on the frame kept with the point; the run's Log names the
     frames, the Stars panel warns at pick time over the night's drift, and the Transit fit page names them in its
     notes and the report NOTES. Refit with flagged frames puts them back (with a caution), and the robustness check
     tries them both ways; Comp health keeps them (the comps were measured fine). Was: measured silently; on Joanna Puszkarska's Qatar-2 b night the last frames, in
     transit, lost part of the ring and made a 23.6 % "detected" depth (published 2.75 %). RESULTS CHANGE on nights
     measured again where the target's ring reached the edge.
- D  Known variables tied by brightness as well as position [147]: a scan star was tied to a VSX/SIMBAD
     variable by position only, within a fixed 8". In a crowded field at 0.27"/px the r 18.8 EW ZTF
     J051915.07+374302.0 was tied to S286, a V 15.8 star 5.4" away, and called "steady tonight". Now the star
     must also fit the variable's VSX range in the scan's band: 1.5 mag either side when both bands are near
     V, 3 mag when either is blue or red (B, U, I, Sloan u' i' z', photographic p/pg) or the star is a red
     long-period variable; 1 mag more on the faint side when VSX gives no minimum, and no faint-side test for
     a "fainter than" minimum. Position only for infrared or band-less ranges, SIMBAD, saturated stars, and a
     scan with no catalog zero point. The radius is 2.5 x the seeing (4-8", never under 3 px). VSX's amplitude
     flag and limits are now read from VizieR too, so both VSX servers give the same answer. Each catalog
     entry is judged by its own position and its own range (a star that is VSX and SIMBAD at once, by its VSX
     range); each variable marks only its nearest fitting star, and two different variables closer together
     than the radius each mark their own star. A refused variable says which star was measured near it instead
     and why the variable itself was not; that star keeps its own status (not KNOWN), in the suspects table,
     Hide known variables, the Known variables window and the late field check alike. RESULTS CHANGE: some
     stars that were "known" are now suspects again, and the other way round.
- V  Time of max/min, flat-topped maxima [148]: the coverage test ("not covered on both sides") counted points in
     the AUTOMATIC window even when a Half-window was typed, so the box could never get past it (S033, 15-16 Dec,
     "4 points before, 3 after"). The count is now within the window used, and the message says what to do (or that
     the night itself is too short on that side). The Half-window box now refuses 0 or less (0 meant automatic
     without a word). The automatic window is unchanged: on a broad flat-topped maximum, type a Half-window of about
     a quarter of the period (manual ch 14); an automatic rule for flat tops is being studied.
- S  One Gaia ask per field, whatever the solve [147/148 build]: a solve with the target marked asks the catalogs
     for a circle reaching from the target, one without (or a field solve) for a wider circle from the center. With
     the frame's plate-solved box known, Gaia and APASS are asked for the box alone, yet the width was part of the
     field's catalog-cache key, so one field had two keys: S033's slow Gaia DR4 archive ask ran twice, 2 min apart
     (fov 49 and 41; in October 40/49 and 48/49). The width is no longer in the key when the box is known, and a
     second solve waits for the first ask. Fields kept before are asked once more.
- S  Status words [147/148 build]: 'did not finish (VizieR request failed., 138 s after it was asked)' lost its
     stray '.' (any server error inside a sentence, in the Log and on the status line).
- D  Best period longer than the data can test [147/148 build]: when a star's best Lomb-Scargle peak lies in the
     periodogram's gray zone (longer than half its run of data), the Best period column and the periodogram title
     say 'no period (longer than the data can test)' instead of a number (the Auriga scan of 16-17 Dec gave 0.3199,
     0.1439 and 0.4124 d on a 0.087 d run). The suspects CSV leaves it blank, and Outside data and Check neighbors
     do not use it: they search the night again, as for 'no period (drift)', and call a slow change the night's
     trend. RESULTS CHANGE for those stars' period column.
- S  Gain from the night's sky [104]: with no EGAIN in the headers (MicroObservatory and others) the camera gain is
     now MEASURED from the night's own frames instead of estimated as a lower limit: a smooth background model
     and a source mask on up to 24 pairs of neighboring frames, the frames' difference (fixed pattern cancels),
     and the read noise from two darks at the lights' exposure (else bias frames, else a photon-transfer line).
     Idea by Mike Fitzgerald (EXOTIC), credited in the manual and on the Credits page. On Joanna Puszkarska's
     WASP-50 b MicroObservatory night: 39.3 e- per image unit (the old lower limit was 28.7), so its photon-noise
     error bars are about 15 % smaller. With EGAIN, EGAIN is still used and the measurement is a check (a caution when they differ
     by more than 1.5x); a SHOBS-FLUX camera profile is compared too. The one-frame lower limit is the fallback,
     and the log, settings file and report NOTES say which was used.
- S  MicroObservatory elevation from the header [108]: the site's elevation now comes from the header's HEIGHT
     (1268 m, Whipple Observatory's base camp) instead of an approximate 2340 m. A results change on
     MicroObservatory nights: the scintillation part of the error bars is about 14 % larger.
- S  One edge rule for comps [119]: a comp whose sky ring runs past the frame edge on any frame is left out of the
     whole night (before, it was measured with up to half its sky ring off the frame). The same test everywhere:
     the Stars panel, a comp click, the run, the end-of-run line, Use comps with a spare, the field scan. A results
     change on nights with a comp that drifts near the edge (HAT-P-32 b, 19 Oct: Tc moved by about a minute).
- S  The window keeps moving during long fits [118]: the transit fit, the comp check, the robustness check and the
     multi-night fits run in a separate helper process (the same numbers, bit for bit). Before, on Windows, the
     fit held the window up and the busy bar froze. If the helper cannot start, the fits run as before and the
     Transit page says so while a fit runs.
- V  A re-center step that looks like an aperture problem holds the series' automatic save, as a flip step does.
- D  Suspects: a star the field scan points out is a Suspect, by any of three tests: it scatters at least 3x
     more than stars of the same brightness, or its scatter against its own error bars (chi2nu) is at least 2.5x
     that of stars as bright (this catches a bright, low-amplitude variable), or it shows a run of 3 or more
     points beyond 3 sigma on one side (an eclipse or flare caught on a few frames, which the first two tests
     cannot see). Add as suspect adds one by hand. RESULTS CHANGE for Discovery: a few more suspects (runs),
     every suspect gets its period (was the first 40), stars under 0.005 mag scatter are no near misses.
- D  Outside data finds eclipsing binaries: ZTF light curves are cleaned of bright outliers only (the eclipses
     stay in), and a survey that finds half or twice our period is named as support. A drifting star (no period)
     is compared with no verdict. The busy bar says which survey is being asked; ZTF, TESS QLP and ATLAS are on
     the Credits page.
- D  Field scan page: buttons that cannot work are grayed and hovering says why (no "do X first" messages).
- D  Suspect again: each night's suspects are kept in a file beside the night's results; a star that was a suspect
     on other nights of the same field says "Suspect again (N nights)".
- D  Field scan page: the buttons sit in labelled groups (Marks, Suspects, Checks, Results). Checks holds two
     tools for the selected star; both report and change nothing. Check neighbors: the star beside its close
     companions and look-alikes on that night, each one quiet or not at the star's period. Outside data: what
     ZTF, TESS, ATLAS and Gaia DR4 hold at the star's position, and whether they find the same period (within 1 %).
     Confirming a variable and reporting it to VSX stays the observer's job.
- T  Faster, exact transit model: the transit curve is now worked out with the exact formula for quadratic limb
     darkening (Mandel & Agol 2002) instead of adding up 200 rings of the star. Same curve (the two agree to under
     1 part per million for planets up to 0.15 of the star's size; the formula is the more exact one), several
     times faster: a 300-frame Auto (BIC) fit takes about a third of the time. RESULTS CHANGE, slightly: fitted
     values move by a small fraction of their error bars (under 0.2 sigma on a test night), because the MCMC's
     random steps fall a little differently. Multi-night uses the same exact formula for every night (it read
     the curve off a 126-point table before, about 1.3 parts per million off); its values move as little
     (under 0.25 sigma on a four-night test).
- S  Gaia DR4 for comparison stars: Gaia DR4 from ESA's archive is the Gaia catalog (Gaia DR3 from VizieR when
     DR4 does not answer; its ARI Heidelberg mirror is asked first when ESA is busy, said in the log). Comps are
     checked against Gaia's own variability answer: a star Gaia flags as variable with a named class, an eclipsing
     binary, a transit candidate, or unreliable G photometry is never suggested; a 20-100 mmag spread that Gaia ties
     to the instrument only fills in. Each series remembers what Gaia said of its comps when they were chosen (never
     changes a comp). Magnitudes outside Gaia's validated color range are noted; DR4's bluest stars get B from Gaia
     DR3. RESULTS CHANGE: which comps are suggested, and the V/B of some Gaia stars.
- D  Outside data asks Gaia DR4 too (a fourth survey): Gaia's class and its period, else a search of its own epoch
     photometry; a Gaia answer tied to the instrument never counts, and Gaia's TCB times are never used as timings.
- S  Calibration masters [Fable review]: 9-15 frames (or any count not a multiple of 8) are now a true median (the
     last frames counted at up to half weight, unrejected); such masters, everything built on them, and every
     master at Binning 2 or more are rebuilt once, with the reason in the log. A Dark folder holding several
     exposures uses only the group nearest the lights'. RESULTS CHANGE on those nights.
- S  The night key of a series is the observing night (local noon to local noon from the site longitude) instead of
     the JD day; older series keep their keys. Same keys as before in the Americas and Europe.
- S  Site required [Fable review]: Run photometry is grayed until the Site box is filled, or Site unknown is ticked
     (the sample night ticks it for you). Results go to an Output folder beside the Lights folder when the Output box
     is empty (no save dialog). A new night is added to the series without a question unless there is something to
     weigh. An orange band on the Photometry image shows where a comp would run off the frame on some frame.
- S  Buttons [Fable review]: every final-action button is green in all four SHOBS apps; a button that cannot work
     is grayed with the reason on hover instead of a message after the press.
- S  Photon noise: the SHOBS-FLUX camera profile's bench gain is used after tonight's sky gain (EGAIN still first).
     RESULTS CHANGE (error bars only) on nights without EGAIN that have a FLUX profile.
- S  Hot pixels and cosmic rays beside a star no longer flag frames "sat" or drop a comp; a star's own peak is
     always kept. Plate solve with a true tangent-plane projection (wide fields, high declination).
- T  [Fable review] Multi-night step 1 uses the measured errors; a SHOBS-P report is refitted with its own priors
     and its measured errors; joint MCMC at least 150 steps per free parameter (up to 8,000), with an
     autocorrelation note; a published T0 in UTC is moved to BJD_TDB (+69.184 s); series nights take the Transit
     page's trims; the ExoClock file has a kept flip step taken out; two observers or two filters of one transit
     are both fitted. RESULTS CHANGE: Tc and error bars on those fits.
- V  [Fable review] Period search and fold on HJD (with the site and RA/Dec), refined peak with a ± ; binned HJD/BJD
     exports get each bin's own light time; time of max/min errors no longer count red noise twice (about 3x
     smaller on long nights) and never use lined-up segment values; a pulsator's minimum is counted from the
     maximum before it. AAVSO report: KMAG of an ensemble is the check star's calculated magnitude, CNAME/KNAME at
     most 20 characters, each night's own comps. RESULTS CHANGE: period ±, time-of-extremum errors, O-C of a
     pulsator's minima.
- D  [Fable review] Discovery: a third Suspect test (a run of points), frame-wide events left out of it; Gaia DR4
     notes on suspects; the scan of a field with no flats measures the sky without whole-number steps.
- S  No more "sent" tracking: opening an upload page is not an upload. The Sent column, the marks, the "already sent,
     open anyway?" question and the double-click that cleared a mark are gone; the Open buttons only open the page.
     Saving an AAVSO report, ExoFOP package or ExoClock file no longer rewrites the open series.

New in 2.3.6 (messages, from the 14 Nov 2026 message review [79]; screen and file text only: every measured
number is the same as in 2.3.5; S = shared by every mode, T = Transits)
- S  One vocabulary for messages: ⚠ = something to look at or act on, ✖ = it did not work, ✔ = done, no sign =
     a plain note. Routine notes (darks, dark flats, comps fainter or brighter than the target, weak comps, a
     changed aperture, a few skipped frames) are plain, in the plain color; the "Note:", "Careful:" and
     "Warning:" prefixes are gone from the Log. Chapter 23 of the manual lists every message and its sign.
- S  Job summary: calibrate, solve, target search, aperture test, field scan, photometry and stack end with one
     summary line when they logged a ⚠ or ✖ (a clean job adds nothing).
- S  A photometry run's ⚠ and ✖ lines are its findings and travel with the result: the settings file saved
     beside a report lists them, and the report's NOTES gives their count ("N findings from the run, see the
     settings file"), only for the night that run measured.
- S  Skipped frames are a ⚠ finding only when more than 10 % of the night was skipped; a few skips are a plain
     note. A comp left out of the whole night is ⚠; out of part of the night is a plain note.
- T  Plain notes now: grazing geometry and an uncertain ephemeris in the fit notes, and Multi-night's "another
     planet" / "same night" rows. "No ephemeris found" is ⚠.
- S  Smaller fixes: number boxes (aperture, site) name the box with a bad entry; disk errors on save and export
     are said in words (the AAVSO exoplanet report save gave a generic error box before); an empty Lights folder
     is no longer blamed on Blink; the dark question words the pedestal by bias; a missing color band is named;
     link buttons keep the status line; Multi-night's ready line keeps its notes.

New in 2.3.5 (safety and bugs, from the 14 Nov 2026 message review; with the same stars every measured number is
the same as in 2.3.0, except the comp-choice check when a comp is missing in some frames; S = shared by every mode,
V = Variables, T = Transits; GitHub issue numbers in brackets)
- S  Safe default buttons: every "... anyway?" question now has No (or Stop / Cancel / These frames only) as the
     button Enter presses, so a stray Enter never does the risky thing. Some questions now have buttons that say
     what they do: the site questions ("My site from now on" / "These frames only"), calibrating with unreadable
     files or flats at mixed camera angles, a clipped donut aperture ("Use r = ... and run" sets the suggested
     aperture for you), and a new question when the reference frame has too few stars to align the others.
- S  Two-star plate solve [80]: a solve that lined up only two catalog stars is now asked about on automatic
     solves too (it was taken unseen), with "Not sure: discard it" as the default.
- S  The header's plate solution puts the target away from the Target marker: asked "Move the Target marker
     there?" (Keep is the default), on every solve.
- V  A night held back for its flip step [81]: automatic saves (notes, sent marks, a removed or added night)
     are written again, without that night; a night it replaced keeps its earlier version in the file (until the
     comps or catalog magnitudes change: then, as before, nothing is written until Save series). The series line
     says "... is held (flip step), not in the file". "Note ... saved." is only said when it was.
- T  Comp-choice check [88]: a comp missing in some frames (off the frame edge) made every refit lose those
     frames, so the check reported a wrong range and a false caution. The refits now use the same frames as the
     main fit (the comps present, on the night's scale, as the photometry does). The note gives the depth with
     all comps and the points used beside the range, and the files call the spread a diagnostic.
- T  A chosen comp missing in part of the night is named on the Transit page before the fit, and in the fit's
     notes and reports (it changes the ensemble partway through the night).
- S  Photometry image: the small key inside the image (suggested comp / AAVSO sequence) is gone; the legend
     column beside the image already names both.
- S  Load series onto an image that still carries markers from another run: a slot whose name the series changes
     loses its old marker (2.3.4 renamed the series' comps and check after the stars under them), and a series of
     another field leaves the image alone (2.3.4 dropped its comps as "not on this frame"); both are placed after
     the solve on the series' own lights.
- V  Time of max/min: when the elements' predicted windows miss (old elements), the night's own extremum is
     measured, with a note that the elements may be off by part of a cycle.
- S  Self-test [83]: it now ends with "Self-test passed", "N checks failed" or "could not run (setup failed)"
     (it used to say "Done." even after a failure); its exit code says so too.
- S  Windows setup [83] works like the Mac and Linux one: ready-made packages only (it never compiles), Python
     3.13, 3.12, 3.11 tried first, then the next Python when one has no ready-made packages, and the real reason
     said (no internet, no ready-made copies for that Python yet, no pip).
- S  Mac and Linux setup: a setup cut off part way no longer leaves a lock to delete by hand; with no screen
     (Linux) it stops with the reason instead of a Tk error.

New in 2.3.4 (with the same stars, every measured number is the same as in 2.3.0; the suggested comps and the
Comp health window's night offsets can differ; S = shared by every mode, V = Variables, T = Transits; GitHub
issue numbers in brackets)
- S  A series night is now solve -> Run: after the solve, a loaded series places its target, its comps and its
     check star from their sky positions, keeping the series' names and magnitudes ("placed after the solve ...;
     magnitude ... kept as loaded"). A star not on tonight's frame says so in its row. Loading a series onto an
     already-solved image (say after New reduction) solves it again at once.
- S  Markers follow a new reference frame [74]. After frames are rejected in Blink and Calibrate is pressed
     again, the target, comp, check and variable-star marks move to the first kept frame, on either side of a
     meridian flip. When that frame is across the flip, the log and the step line say the image is turned 180
     degrees from before and the markers moved with their stars. A Binning change in the same Calibrate is
     handled too.
- S  Tighter suggested comps (S1-S4): color first (B-V within 0.3 of the target, counted twice as much as
     brightness; up to 0.6 only fills in, and says so), the target's measured B-V when the series has it, raw peak
     under 75% of the linear limit, well inside the frame (3 x the sky-out radius from the edges). Each S-line
     says why the star was picked.
- S  A comp or check click a few pixels off a bright star, next to a much fainter catalog star you cannot see,
     now centers on and names the bright star (it could take the faint star's name and magnitude).
- S  The Stars panel's x buttons and V magnitude header stay visible when the panel is narrow.
- V  Comp health puts each star on its own zero point and picks the reference stars night by night [75]: a star
     missing from part of one night no longer fakes a night offset (as much as 0.05 mag) in all the others.
- T  The transit-fit CSV says rel_flux_err is the scaled error, adds a rel_flux_err_raw column, and gives S, the
     raw reduced chi-square and beta on a "# Errors:" line [73].

New in 2.3.3 (every measured number on a good catalog answer is the same as in 2.3.0; S = shared by every mode,
V = Variables)
- S  Impossible catalog answers are now rejected. On 10 Nov 2026, with CDS down, a VizieR mirror (CfA) sent a
     damaged copy of APASS (every star V 0-2, B 999999), and SHOBS-P used and saved it: comps and checks got V
     values near 0.6. Such an answer (two stars brighter than V 4, more than 10 brighter than V 6, most stars
     brighter than V 6, or mostly 99.999 / 999999 placeholders) is now never used or saved: the log says so in
     one line and the next mirror (CDS, CfA, then Cape Town) is asked. A copy saved earlier from a damaged answer
     is ignored and asked again. A 99.999 / 999999 placeholder in a single row is no magnitude.
     IF YOU RAN SHOBS-P ON 10 NOV 2026 WITH CDS DOWN: redo the comp step (catalog V, B-V, comp suggestions and the
     AAVSO report's comp magnitudes may have used the damaged values; transit depths and times did not).
- S  New-version check: at start SHOBS-P asks GitHub (once a day at most, in the background, nothing about you is
     sent, nothing downloaded) whether a newer release is out, and says so at the right of the status bar; click
     it for what's new and the release page. Off with "Check for new versions at start" on the Credits page. For
     an email at each release: on GitHub, Watch -> Custom -> Releases (or the feed
     https://github.com/SHOBS-S/SHOBS-P/releases.atom).
- S  The Export window says what it wrote (rows and file), and why when it could not write.
- S  The log's "Rejected frames" line lists each frame once with its own label (a "#1" could show twice).
- S  Frames from another site with no elevation in the header: the status line says "Elevation not in the
     header — type it on the Input page" (it was only in the log).
- V  Time of max/min: the window lists the star's saved times, and Elements from saved times fills Period (the
     one last used) and Epoch (the first saved maximum or minimum) in one click.

New in 2.3.2 (screen and file changes only: every measured number is the same as in 2.3.0; S = shared by every
mode, T = Transits, V = Variables, M = Mac)
- S  A site typed for someone else's frames is no longer saved as your own as you type it. When you leave the Site
     boxes, or press Scan folders, Calibrate or Run photometry, a site far from your saved one is asked about once:
     Yes saves it (with the Optics values typed with it) as yours; No uses it for these frames only and your saved
     setup stays as it was. Small corrections at your own site are saved without a question. Loading a series
     never saves its optics or telescope aperture as yours.
- S  A fresh install starts with Focal length and Pixel size empty, like the Site boxes.
- S  Build masters and calibrate runs the Scan folders checks first when the Lights folder was not scanned (after a
     restart): mono or color camera, Bayer pattern, site and optics from the header. Results differ from 2.3.0 only
     where skipping the scan had set the camera wrong (a mono camera debayered as RGGB).
- S  More room for the Photometry image: the "Wheel to zoom, drag to pan ... Pop out" line, the "Small image?" line
     and the page's "wheel: zoom" hint are gone (Pop out is in the View box; the pop-out window keeps its hint); the
     Aperture line sits one line under the Target line, with the Stack and Measured-with lines beside the View box
     instead of under it (on its own line too, when the window is narrow); the Points box (Per frame / Stacked) is
     on the Stack row, after the Stack button; and the legend is a column at the left of the image instead of a row
     under it.
- S  A check star with no catalog name is named by its position (J020351.8+464115), not "check".
- S  Planet alias names show their accents (Umbäässa, not the HTML code).
- T  The transit fit always waits for Fit transit (it no longer starts by itself after a run, Use comps, a night
     change or an opened report); the page says "Set the detrend and press Fit transit." Trim and refit and Clear
     trim still refit, since pressing them asks for a fit.
- T  Plot bins box beside credible bands: Auto (as before: 10 minutes, or 3 frames' spacing on sparse frames), 5,
     10, 15 or 30 minutes. A bin needs at least 3 frames, and the legend names the real width ("13-minute bins").
     Display only: the fit, red-noise beta and rms per 10-min bin use every frame as before.
- T  Free shape column: a/R*, b or T14 that ran away on their own say "not constrained" too (a/R* or T14 more than
     25 % above or below the published value, b more than 0.3 off, or an a/R* error over half its value), not only
     a runaway depth. A wide error on b alone is normal and not flagged.
- T  The corner plot carries the fit's set number (..._transit_2_corner.png), whether Save corner plot... or Save
     plot PNG... comes first; saved again for the same fit it replaces that fit's corner plot (no _corner_2 copy).
- T  The status bar names the saved exoplanet report; Open AAVSO Exoplanet Database... is on the Results row only.
- V  Camera angles within 10 degrees of each other are one pier side (was 5): 30 and 37-38 degrees, as the solve
     reports them from night to night, are no longer listed as two sides. With Pier side as segments ticked, the
     plots, period search and Export... of such a campaign line up those nights as one side (AAVSO reports and the
     stored points are unchanged).
- V  The WebObs upload button is on the Results row only, not also at the end of the status bar.
- M  Create shortcut.command makes SHOBS-P.app with the SHOBS-P logo in Applications and a SHOBS-P link on the
     Desktop; the app starts SHOBS-P through Terminal, whose window goes to the Dock while SHOBS-P runs and comes
     back when it closes (the first setup, and the first start of a new version, stay in view); opening the app
     while SHOBS-P runs says it is already running.
- M  The window opens at a size that fits between the menu bar and the Dock (it was too big on an iMac).
- M  Python 3.14 is the Python to install on a Mac (3.13.17, the last 3.13 with a Mac installer, works too).
- S  README.txt wording: the spare nearest the check's brightness.

New in 2.3.1 (screen and file changes only: every measured number is the same as in 2.3.0; S = shared by every
mode, T = Transits, V = Variables)
- S  Telescope aperture follows the telescope: when the lights' header gives no aperture, SHOBS-P remembers which
     aperture each telescope (TELESCOP, INSTRUME, focal length) was measured with. Lights from a telescope you have
     measured before offer its aperture; lights from another telescope than the last ones ask whether the box's
     value is right (it sets the scintillation part of the error bars). It only asks: the box is never changed
     without a Yes, and an answer is not asked again for the same telescope and value. Each night records the box's
     aperture when it was measured ("Telescope aperture box when the night was measured" in the settings file; the
     Scintillation line says what the report's error bars used).
- S  The Photometry image's title says "Monochrome" for a mono camera (it said "Debayered (luminance)" on
     MicroObservatory frames), or the channel for color images.
- S  Star catalogs down: when the solve cannot lock because Gaia, APASS or Tycho-2 did not answer (or Gaia sent no
     stars), the pop-up and the log say which catalog did not answer and to Solve again later, instead of asking
     you to check RA/Dec, focal length and pixel size.
- S  Stars near the frame edge: a spare near the edge is only a log line now (it is measured, not used). The comps
     in use and the check star still get the warning, now in the same box as the frames left out (one pop-up, not
     two). A check star that leaves the frame in some frames says in which, and names the spare nearest its brightness
     that stayed farther in all night, to pick as the check next time. Marking a check near the edge names a green
     ring (S1, S2 ...) farther in.
- V  Variables reports get a settings file too: <report>_settings.txt beside the AAVSO report, night by night:
     aperture and sky radii, binning, comps and check measured, frames skipped and left out, calibration, gain,
     telescope aperture, stacking, and the version that measured it; plus the report's comps, check, scintillation
     and line-up options.
- V  One night too short for a period search (under two cycles of even the shortest period searched, e.g. a 50-min
     eVscope night): the Period box says just that ("Too short for a period search ...") with no best peak and no
     warnings; the fold and periodogram say it too. A longer night that is still short of two cycles of its best
     peak keeps "No reliable period yet", without the day-alias and search-edge marks.
- T  The transit settings file also says the scintillation setting and the telescope aperture the night used.

New in 2.3.0 (S = shared by every mode, T = Transits, V = Variables, D = Discovery; GitHub issue numbers in brackets)
- S  Stacking when comps are weak [#54]: after a run, the Photometry page's Stack row compares the comp ensemble's
     noise with the target's and suggests a stack size N ("Comps are weak (comp noise 4.7x the target's per frame).
     Stack 20 frames ..."): the smallest N whose stacked comp noise is at most half the target's single-frame noise,
     capped so a stack never blurs the signal (Transits 1/5 of ingress, Variables 1/50 of the period, Discovery
     5 min; 2 or 5 min when nothing is known), never fewer than 10 points, with an optional precision goal in ppt.
     Stack makes sigma-clipped means of N calibrated frames (whole-pixel shifts from the measured drift, never
     across a meridian flip or a gap; 32-bit; kept in ~/.shobs_p_cache/stacks) and runs the same photometry (or the
     field scan) on them. The Points box on the Stack row switches Per frame / Stacked; "Results use: ..." says
     which. Reports, the settings record and the series carry the stack size and effective exposure.
- S  Comps off the frame edge [#50]: a comp whose aperture or sky ring leaves the frame is left out of that frame
     only (the comparison is rebuilt from the comps present, on the night's scale, so no step); a comp missing in
     most of a night is left out of the whole night. Skipped frames and left-out comps are listed on the Photometry
     page, in a box after the run and in the settings file ("Frames skipped at photometry"). When Use comps drops
     the comp that caused skips, "Measure skipped frames" measures just those frames.
- S  Dark flats box (Input page): darks at the flats' exposure, taken off the flats; with no bias they stand in for
     it, so Bias can stay empty. Dark flats in the Flat folder are found (IMAGETYP or name) and never stacked into
     the master flat; warnings when darks are scaled with no bias and no dark flats. Dark flats in the Bias box
     still work as before.
- S  Camera-binned frames [#53]: SHOBS-P tells from the sky's noise whether the camera summed or averaged its binned
     pixels, and counts bin^2 x EGAIN electrons per ADU when it averaged. Error bars on such frames (many CMOS
     cameras at bin 2 or 3) are no longer about 2x too large. Unbinned cameras are unchanged.
- S  On-sky log format version 2 [#55]: electrons per image unit for every star (gain, binning, superpixel and
     flat included), so SHOBS-FLUX's zero points match SHOBS-P's.
- S  Alt-az night with a ~180 degree turn between two frames: a warning that it looks like a meridian flip and the
     Mount box should say German equatorial; the settings file's Comps row lists only what the night measured.
- T  Meridian flip step in the transit fit [#8]: on a flip night the fit tests a flux step at the flip and keeps it
     only at Delta BIC 10 or more; a kept step is fitted with the transit (result line, table row Flip step (ppt),
     plot line, notes, reports). Multi-night fits do the same per night.
- T  Planet lookup from the host star [#51]: typing the star in Star ID keeps the busy bar on through the star, its
     planet list and the planet; the ephemeris boxes no longer show "looking up..."; a clear line when no planet is
     found.
- T  Tonight's transits and the Transit planner are removed [#52], with their windows, CSV exports and the
     downloaded planet list (~/.shobs_p_transit_catalog.csv can be deleted).
- T  Save corner plot... is in the Transit fit page's Results row (it was Corner plot... in the tools row).

New in 2.2.21 (S = shared by every mode, T = Transits, V = Variables, D = Discovery; GitHub issue numbers in brackets)
- S  Site time zone [#22]: every local time is shown in the observing site's own zone for that night, labelled
     "Local time (UTC-5)", and typed local times are read in it. Existing settings keep the computer's zone.
- S  When a service is down [#21]: SHOBS-P keeps the last good answer from SIMBAD, VSX, the AAVSO sequence (VSP), the
     NASA Exoplanet Archive, the TESS TOI table and ExoClock, and uses it when the live service does not answer,
     saying so plainly ("SIMBAD from cache (fetched 12 Oct 2026); the live service did not answer (503)."). Live
     answers always win. "Clear cached catalogs" is on the Credits page.
- S  VSX while CDS is down [#48]: the variable-star check asks VizieR (CDS, then CfA), then AAVSO's own VSX service,
     then the cache; when VSX cannot be reached it says "VSX not reached" instead of leaving it out. VSX and SIMBAD
     are asked at the same time, so a dead CDS costs one wait.
- S  Saving a report no longer rewrites the series with the Input page's site and observer code: the series keeps its
     own, and SHOBS-P asks when they differ; the status line says when the series file was updated.
- S  Save field image refuses when the Photometry frame is not of the series' target (it used another star's frame).
- S  Typing or pasting a folder path updates the file count (it took Browse before).
- S  New reduction clears the old "Photometry done in ..." line; the notes check knows GCVS names (SZ Lyn, V1441 Cas).
- V  After Save AAVSO report, a slow or timed-out AAVSO chart no longer replaces the "Saved ... upload to AAVSO WebObs"
     line and the Open AAVSO WebObs offer.
- T  TESS TOI status [#32]: at planet lookup, the planet's TOI and disposition, e.g. "TOI-1234.01 - PC (planet
     candidate) - consider uploading to ExoFOP-TESS (coordinate with TFOP SG1)", with a link to its ExoFOP page.
- T  ExoClock priority: at planet lookup, "ExoClock: HIGH priority (2 recent observations)" or "Not on ExoClock's
     list", beside Save for ExoClock, with a link to the planet's ExoClock page.
- T  Fit the series' nights... [#44] on the Transit fit Results row: fits the open Transits series' nights together (2 or
     more nights), built from the series' own points; the ephemeris used is shown and saved; a typed alternative
     ephemeris is kept with the series. The Multi-night window opens with its nights table showing.
- T  Corner plot sizes itself to the window.

New in 2.2.20 (S = shared by every mode, T = Transits, V = Variables; GitHub issue numbers in brackets)
- S  One busy bar for every wait: a green back-and-forth bar with words at the left end of the bottom status strip
     ("Photometry... 12 of 38, about 1:20 left", "Fitting the transit: MCMC step... 1,200 of 3,000"). The small
     bars, ticking "Looking up... 8 s" lines, text spinners and filling bars are gone; the status line keeps the
     result (lines start with a check mark, a cross or a warning sign). The Multi-night window has its own bar.
- S  Field image: the frame is shown as shot, filling the picture, with N and E arrows; the subtitle wraps; a
     smoother background. A sequence ring next to the target (HD 219134 is itself an AAVSO sequence star) is no
     longer drawn.
- S  New reduction resets the Output page notes [#46]; saving a report whose notes name a star that is not in this
     reduction asks first.
- S  Linux and Mac setup [#33]: tries Python 3.13, 3.12, 3.11 before newer ones, installs ready-made packages only
     (no compiler prompt on a Mac), and moves on to the next Python when one has no ready-made packages yet;
     clearer messages when no Python works or the internet is down.
- S  SIMBAD and VizieR lookups fall back to the IDIA (Cape Town) mirrors when CDS does not answer (as in SHOBS-FLUX
     and SHOBS-SCHED); a SIMBAD that just failed is asked last for 10 minutes, so lookups stay quick.
- V  No-AUID warning: when VSX knows the star but has no AUID, the Output page says WebObs will reject the report
     and how to request one.
- T  Save for ExoClock and Go to ExoClock [#47] on the Transit fit page: the upload file (JD_UTC at mid-exposure,
     raw relative flux, error) and ExoClock_info.txt with what to pick on the upload form.
- T  Multi-night window: plots get the free height (drag the divider) or Pop out; one legend outside the panels;
     night labels in the margin; no overlapping ticks or clipped titles; a Corner plot of the joint fit.
- T  Transit-fit CSV carries airmass and the flip segment [#45]; Multi-night warns when some nights have no
     airmass (their Tc may shift) and offers "Fit every night against time only"; the Single-night Tc column is
     filled for CSV rows. Like the single-night fit, the multi-night fit does not fit a flip step.
- T  Corner plot window: the title no longer clips or runs into the top panel.

New in 2.2.19.1 (one addition; nothing on screen changes)
- S: each reduction now leaves a small on-sky log for SHOBS-FLUX (the companion app that characterizes your camera
  and telescope): one JSON file per reduction in the SHOBS data folder (.shobs\onsky in your user folder) with the
  setup, the aperture, and per frame the time, airmass, focus, pier side, FWHM, sky and each star's flux, catalog
  magnitude and brightest pixel. SHOBS-FLUX learns your system's zero point, extinction and seeing from these.
  Written in the background after the points are made; a problem is only logged and never stops the reduction.
  The site is never written. Set the environment variable SHOBS_ONSKY_OFF=1 to turn it off.

New in 2.2.19 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables;
GitHub issue numbers in brackets)
- S  Defocused (donut) stars are centered on their light, not on the bright side of the ring [#30]. SHOBS-P
     decides once per run whether the field is defocused; then every star is centered on its light centroid,
     Suggest sizes the aperture to hold 95 % of the light, Run warns when the aperture would clip the ring, and the
     Log reports how much each aperture jittered. In-focus fields are measured exactly as before.
- S  After a meridian flip the comp and check apertures land on their stars again [#24]: flipped frames are checked
     on up to 15 stars' centers. When the frame the stars were marked on is rejected in Blink, the first kept frame
     becomes the reference. A night whose flip step looks like an aperture problem (the check star steps too, or
     comp and check jump together) is not saved to the series without asking; "No" keeps the file as it was until
     Save series.
- S  Target not on the first frame [#9]: SHOBS-P steps forward to the first frame that holds it, uses that as the
     reference, skips the frames that miss it and lists them ("not on the frame in 5 of 142 images (frames 1-5)").
- S  Linear limit [#16]: a "linear ADU" box beside the saturation level (empty = no change). A comp or target whose
     raw peak nears it gets a caution when you pick it, the run counts the frames over it, and Comp health has an
     "Over linear limit" column.
- S  New reduction [#20]: a New reduction button on the Input page, and when the lights are another star SHOBS-P
     asks "These frames are DY Peg, not BL Cam. Start a new reduction?". The old series (save offered), Use comps
     choice, target, comps, check, watch stars and rejected frames are cleared, so one star's comps are never applied
     to another's night. The Input page also warns when the dark's exposure differs from the lights'.
- S  Calibration frames found in the Lights folder (for example MicroObservatory darks) are offered for use instead
     of being skipped [#38]; dark-flats are never taken as flats.
- S  The Photometry page's comps follow Use comps [#34]: markers and the comp box show the comps in use; the others
     are still measured as spares, and choosing the original set puts them back.
- S  Suggested comps are thick green rings labeled S1, S2... with a line each in the star panel; AAVSO sequence
     stars are thin dashed cyan rings with their V label; a small key on the image [#15].
- S  Small images at 125-150 % display scaling [#10]: the Log gives up lines to let a small frame (MicroObservatory)
     grow, and a "Pop out" hint appears when the image is still small.
- S  AAVSO sequence (VSP) requests go to apps.aavso.org, retry in the background (2, 5, 15 s) without holding up the
     solve, and say exactly what happened ("did not answer (503 from apps.aavso.org)") [#11].
- S  Save field image [#28]: the reference frame, N up and E left, compass, scale bar, target/comps/check with their
     apertures, saved beside a report (with the AAVSO chart of the same field when VSP answers).
- S  "Measured with r 8, sky 14-22 px" under the Photometry options; it turns orange when the boxes no longer match
     the photometry ("run photometry again to apply it") [#41].
- S  Newer MicroObservatory files are recognized (site, focal length and frame size), so their site and optics are
     never saved as yours [#37]. Saved names typed with an extension in the middle (...txt.2.txt) are tidied, never
     overwrite a file, and every file of one save (report, CSV, PNG, corner plot, settings, field image) shares its
     number [#42].
- S  Busy indicator on the Star ID and planet lookups (service named, seconds counting); focal length, pixel size
     and a clear mount type from your own headers are remembered when the setting is empty.
- S  Aperture cautions: r larger than 2.5 x FWHM carried over from another target, or too small for a donut; the
     near-edge note says how far in a star must be. Suggest works without a check star and in Discovery.
- T  Multi-night transit analysis [#18] (Multi-night... on the Transit fit page): load several nights of one planet
     (AAVSO exoplanet reports, SHOBS-P fit CSVs, the night on the page); one joint fit with a shared shape and
     per-night Tc, baseline and detrending; a timing table with O-C against the input ephemeris, a typed alternative
     (for example Exoplanet Watch's) and the nights' own updated ephemeris (with its covariance); O-C diagram,
     stacked light curve, and an ExoClock-ready timing CSV.
- T  Tc against the ephemeris [#29]: the predicted Tc for the epoch with its uncertainty, O-C in minutes and in
     sigma, on the page, in the report notes and in the fit CSV (correct for epochs before T0 too).
- T  Corner plot... [#31]: the MCMC posterior of every fitted parameter, with a warning when one piles up against
     its allowed range ("the error bar is not a measurement"); saved beside the transit PNG. Credible bands (68 % and
     95 %) shaded around the fitted curve (tick box to hide them). Tc is bounded only by the data span, never by a
     window around the prediction.
- T  #BINNING in reports is the camera's binning (MicroObservatory 2x2); SHOBS-P's processing bin goes in #NOTES
     [#27]. The report notes and a <name>_settings.txt record the reduction settings (aperture, sky, bins, comps,
     check, frames left out, detrending, calibration, gain) so a result can be reproduced [#40], and the gain and
     where it came from are shown [#39].
- T  Legend under the plot (never on the data); a runaway free-shape fit says "not constrained"; "Both" detrending
     that absorbs the transit says so and which single trend detects it.
- D  Saturation is judged on the raw pixels on every frame (clipped on 2 or more frames = saturated) [#25].
     Crowding is the share of a neighbor's light that falls in the aperture: 1 % or more leaves the star out,
     0.2 % or more gives a "blended neighbor" caution [#26].
- D  Output: a selected candidate can be unselected (click again, Ctrl+click or Escape) [#13]; Hide known variables
     hides them from the list, the plot and the image [#14]; click or drag on the scatter plot and Mark on image
     [#12]. Drifting stars say "no period (drift)".
- V  Period search starts at 0.02 d (was 0.05) and warns when the VSX or marked period is outside the range, with a
     one-click wider search; short periods are searched on every point when bins are too coarse [#19].
- V  Output heading and Series box name the star (and its AUID); Remove night lists dates; Save light-curve CSV runs
     in the background with a spinner.
- S  Linux and Mac launchers [#23, #33]: run_linux.sh and run_selftest.sh (Linux, with an optional applications-menu
     entry), Start SHOBS-P.command and Run self-test.command (Mac). Like Windows they find a working Python 3.11+ with
     Tk and keep SHOBS-P's own environment (~/.local/share/SHOBS-P or ~/Library/Application Support/SHOBS-P).

New in 2.2.18.1 (install fix; no change to the program itself)
- S  The start files find Python by testing it, not by trusting the Windows "py" launcher. Create shortcuts.bat,
     Run self-test.bat and run_windows.bat now share setup_python.ps1: it tries py -3, python and python3 on the PATH
     and the usual python.org, Anaconda and Miniconda folders (even when they are not on the PATH), and uses the
     first Python 3.11 or newer whose SSL and Tkinter work. A PC with the py launcher but no Python registered with
     it (for example with Anaconda) used to stop at "No installed Python found!".
- S  SHOBS-P now keeps its own Python environment in %LOCALAPPDATA%\SHOBS-P\python-env, made from the Python it
     found, so your own Python (and Anaconda's base environment) is left as it is. It is shared by every SHOBS-P
     version, so later updates download nothing new unless requirements.txt changes (the first run after updating
     from 2.2.18 sets it up once). If a separate environment does not work with that Python, SHOBS-P uses it
     directly (with Anaconda, its packages then go to your user folder). Run Create shortcuts.bat once after updating.

New in 2.2.18 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  Alt-az mounts and derotators, not only German equatorial mounts: a Mount box (German equatorial / Alt-az) in
     the Optics box, remembered; the headers decide only when they are clear (a flip or both pier sides = German;
     a mount keyword, or a derotator named in the headers with an alt-az telescope = alt-az). On alt-az nights
     there are no flip segments, the pier side shows "-", alignment follows the field's rotation, and the
     planners warn about the zenith keyhole (above 85 degrees) instead of a meridian flip. Flats: a German mount
     compares rotator angles modulo 180 degrees as before; an alt-az camera turned between flats and lights is
     asked about; on a derotator one caution line explains what flats can and cannot correct.
- S  Markers a few px off a star: comp and check clicks out on a star's wing now center on the star, and before
     every run the Log warns when a marker would be measured off its star (the cause of the faint check and comp
     on two HD 219134 nights).
- S  Color images that were already debayered (3-channel RGB FITS/XISF): SHOBS-P asks which channel to measure
     (green TG, red TR, blue TB or luminance CV), skips the debayer and calibration for them, and records the
     channel per night (a series flags nights in different channels).
- S  Monochrome cameras without flats: the lights' sky is checked for a color mask; when it cannot tell, SHOBS-P
     asks "Color or monochrome camera?" instead of keeping the last Bayer pattern.
- S  Focal length, pixel size and observer code are remembered between sessions (like the site); your FITS header
     still fills empty boxes, and a series' or another telescope's values are never saved as yours.
- S  The Catalog mag column in Use comps is editable (comps, spares and check): every point that used that comp
     shifts by the change, without reducing again.
- S  Keep questions after transmission loss have clear buttons, "Use these points" / "Leave them out"; each answer
     goes to the Log with the night and time.
- S  Every Log line is also written to .shobs_p.log with the date and time (rotated past 5 MB); tracebacks kept.
- S  Closing the window with unsaved series work asks to save it first.
- S  Credits page: "How to cite SHOBS-P" with a Copy button.
- S  Clear selected in Watch mode removes the selected watch star.
- S  The Input boxes and the Photometry View box wrap instead of hiding their boxes in a narrow window.
- S  A bad Master file choice says "Calibration failed:" and is logged. Self-test: no drive paths (sample transit
     reports go in a selftest_reports folder next to selftest.py). US spelling throughout; messages no longer
     name old version numbers.
- V  The duplicate-report warning moved from saving to the upload buttons (Open AAVSO WebObs..., Open AAVSO
     Exoplanet Database..., Open ExoFOP...): opening the upload page marks the report's nights "sent" (a Sent column
     in the night table; double-click a night to unmark it) and warns before a night goes twice. Transits too.
- V  Period search boxes refit on Enter or when a changed box is left. "Run in Transits mode instead?" now asks
     Variables-only users too (the target's planets are looked up). AAVSO's spelling of the Star ID is applied only
     after the report is saved.
- V  After the automatic target marker the pick moves to Comps (Variables and Transits), unless you picked a step.
- T  The Transit page also saves a fit CSV (time, flux, error, model, residual, flag; trimmed points flagged) with the
     same number as the other files of that save. The planner and Tonight's transits share their defaults
     (altitude 30 degrees, Sun -18 degrees).
- D  Discovery has its own period range in Scan settings (remembered), and the watch list survives a restart.

New in 2.2.17 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  Sloan g', r', i' filters (GitHub #6), for monochrome cameras: FILTER spellings like g', gp, sdss g, Sloan g,
     "Astrodon Sloan g'" are read as SG / SR / SI (z' and u' too); the Filter box offers them. Comp and check
     magnitudes come in that band: the AAVSO sequence when it has it, then APASS DR9 g'r'i', then Gaia DR3
     (synthetic SDSS photometry, else the Gaia DR3 relations from G and BP-RP, put on the primed system), each with
     its source. Reports say FILT SI (exoplanet reports #FILTER=SI, as EXOTIC does); transit fits use Sloan limb
     darkening (Claret 2004). B-V / V-R color calibration is skipped (one band). Changing the filter by hand after a
     solve fetches comps in the new band; a night in another band added to a series keeps its own magnitudes.
     Field solves on narrow fields retry with stars inside the frame (stricter acceptance on the retry).
- S  Error bars in electrons: each point's photon and sky noise now uses the camera gain (EGAIN in the header),
     binning, the superpixel debayer and the flat (the CCD equation). Before 2.2.17 one image unit was treated as
     one electron and 0.005 mag was added to every point, so long exposures had error bars about 1.9x too big
     (transit fits with chi-squared 0.27-0.44; now about 1). Without EGAIN the gain is estimated from the sky; the
     log shows both and warns when they disagree. Nights reduced before 2.2.17 keep their old error bars (a caution
     says which; run photometry on them again for consistent errors).
- S  Pop-out image window: Target / Comps / Check / Watch buttons in the pop-out too (kept in step with the page),
     the zoom buttons move into it, and "Go back"; the page button reads "Bring back" while the image is out.
- S  Compass: both N and E stay inside the image for every rotation and flip.
- S  Blink shows each frame's own number from its file name (Frame 222) and its time; Reject and Keep are separate
     buttons (Reject on a rejected frame no longer restores it); a "Rejected frames" list with Show and Keep this
     one. The same frame numbers are used in the log and in a new last "frame" column of the light-curve CSV.
- V  Periods and airmass: before a period is called significant, the nightly means are checked against each night's
     airmass, and a second false-alarm probability counts nights (for periods longer than about two nights it
     tests the nightly means alone). A peak that follows the airmass, or that a few nights carry, is shown as
     "not significant". A long period now needs about 8-10 nights to be called significant. "Airmass-corrected
     night means" shows the trend on the plot (plot only, never in reports).
- T  Comp health... and Use comps... on the Transit fit page; after Use comps the transit is refitted by itself.
     The comp cautions in the notes link to Comp health.
- T  Trim and refit: From/To times (or drag across the plot) leave out a stretch without reducing again; several
     spans; Clear trim brings the points back. Trimmed spans are grayed on the plot and named in the notes, the
     AAVSO exoplanet report NOTES, the ExoFOP fit file and the PNG.
- T  An opened report names the program that wrote it ("Fitting a SHOBS-P 2.2.16 report", "an EXOTIC 4.3.2
     report"); JD_UTC and HJD reports are converted to BJD_TDB (or warned when they cannot be).
- T  ExoFOP package folder named ExoFOP_<planet>_<tag>, with only the light-curve CSV, fit file and plot inside (no
     AAVSO report copy). The transit report, PNG and CSV of one save share one number.
- T  The chi-squared warning now says what it means: much below 1 = error bars too big (gain), much above 1 = noise
     the model leaves out.

New in 2.2.16 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  Bigger Photometry image (GitHub #2): zoom buttons (- + Fit) in the View box, and "Pop out" moves the image into
     its own window you can make as large as you like (a second monitor works; the window remembers its place).
     Closing it puts the image back on the page.
- S  Faster solve: each field's catalog answers are kept on disk for 30 days (proper motions reapplied), so solving
     the same field again is quick. The status line shows each catalog as it arrives (AAVSO, APASS, Gaia ...) and
     stars can be marked once the sequence and APASS are in; Gaia's deep half finishes in the background. Answers a
     server cut short are used but not kept.
- S  Photometry step strip: "1 Solving..." while it works, "1 Solved" when done, "1 Not solved" (amber, pointing to
     Solve again) when it failed.
- S  Typed comp/check names: while a typed name waits for Enter the slot says "press Enter to find and mark this
     star"; Enter always gives a check-mark or warning line.
- S  A new target or field clears the old one: loading a series of another star (or new lights of another field, or
     a mode switch that changes the target) clears the old target, comps C1-C10, check, magnitudes, suggestions,
     spares, session watch stars and slot notes. When only names can be compared you are asked (No keeps what is
     marked). Comp names without a marker are never saved into a series.
- S  Suggest apertures: the bold headline shows exactly what "Use these aperture sizes" will set; when the best size
     is at the edge of the tried range, 2.6 and 3.0 x FWHM are tried too; the sky ring starts at least 1.5 x FWHM
     outside the aperture.
- S  Telescope name: a mount name in the TELESCOP header ('EQMod Mount' from the ASIAIR) is ignored; a new Telescope
     box in Optics names your telescope (else "0.36 m, f 2900 mm" from the Optics box).
- S  Color-fit failures no longer stop the photometry run (the night is kept; the log says the color fit failed).
- S  Series hints on the Input page; "Close series" also on the Output page.
- V  Light-curve y-axis from the used points: flagged points far off scale show as small amber x at the edge ("N
     flagged off scale" in the title) instead of flattening the curve. Same for the check panel and Discovery curves.
- V  The check-star panel follows the night zoom (same hours axis and night, its own sigma).
- V  The planet-transit question names the series and night it is about.
- T  Leave-one-comp-out check after each transit fit: each comp is left out in turn and the fit redone. The spread is
     reported as a systematic (comp choice) in the notes and the ExoFOP fit file. A comp is named in a caution only
     when leaving it out moves the depth or Tc beyond the statistical error and beyond its own noise, and it is the
     odd one out; with 2 comps no comp is ever named.
- T  ExoFOP package: a folder only (no zip); a second save with nothing changed is skipped.

New in 2.2.15 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  Photometry page tips (GitHub #3): a step strip "1 Solve -> 2 Target -> 3 Comps -> 4 Check -> Run" shows where you
     are; Hide tips / Show tips. Once the image is solved and the target's RA/Dec are known, the Target marker is put
     on the target by itself (centerd like a click; never moves a marker you placed; not placed when no star is there
     or the RA/Dec are only the field center). Without a solve the tip says "click the target".
- S  Display stretch on Blink and Photometry (GitHub #1): linear, log or asinh with black and white points (Stretch
     controls; Reset). Display only: the measured data never change. Remembered per page.
- S  Series line at the top of the Input page: "Series: X.cvseries - 8 nights, last 13-14 Oct" or "No series loaded -
     this run will be a single night", with Load series... and Close series. Closing, loading another series or
     switching modes over unsaved points offers a save first; nothing of a closed series is carried into the next.
- S  Upload links: "Open AAVSO WebObs..." (Variables) and "Open AAVSO Exoplanet Database..." (Transits) on the Results
     rows; after a report save the status line names the file and offers the upload page.
- S  Night table flag "dew/haze?" (the log keeps "transmission loss (dew/haze?)"); the Output cautions include the
     ensemble zero-point warning; Use comps says how many magnitudes fainter than the target a widened-window spare is.
- V  Planet transits in a campaign: when the Star ID has transiting planets (NASA Exoplanet Archive, most precise
     ephemeris), every frame is checked against each planet's predicted transit (T14 plus the ephemeris uncertainty,
     in BJD_TDB when the RA/Dec are known). The log and night table say "N frames fall in planet b's transit" and
     you are asked once per night whether to flag them ("transit", left out like cloud; Planet transits... changes
     the answer). Nights of a loaded series are checked too. Planet-transit frames never go into an AAVSO report.
- V  Clicking a night in the night table zooms the light curve to that night (hours from its first point, y fitted to
     its points; click again for the whole series); the other nights' means fade with their points; the PNG saved
     while zoomed is that night's plot.
- V  Pier sides grouped: camera angles within 5 degrees are one side and their 180-degree partners the other (29 and
     30 degrees are one side), in the Side column, the pier-side caution, Pier side as segments and Comp health.
- T  "Open ExoFOP..." beside the ExoFOP package opens the target's ExoFOP-TESS page (TOI or TIC), with a one-time note
     on how uploads work. The package's fit file gives the telescope/camera from the headers and Optics box, the
     pixel scale in "/px, the aperture radius in arcsec, and the coverage (Full / Ingress / Egress / Partial / None).

New in 2.2.14 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  One star, one name per series: a comp, check, watch star or spare that is a series star (by any catalog name,
     a variable's name, within 4", or the same pixel) takes the series' name AND catalog magnitude when a night is
     added, whatever tonight's catalogs call it; the add-night question and the log list each change. Loading a series
     drops a session watch star that is the same star under another name. Also after a canceled run.
- S  Colors from one catalog per star: B-V from the AAVSO sequence or APASS when it has both bands (Gaia for stars
     brighter than APASS's V 10), else Gaia's synthetic photometry; V-R from Gaia. The panel and the color log name
     the catalog. The magnitude itself still comes from the AAVSO sequence first.
- S  Deeper Gaia: the frame's own box down to G 19 (VizieR), with Gaia's synthetic B/V/R for the brighter stars;
     every clickable star gets a magnitude in Milky Way fields. Circles and labels are capped so the image stays fast.
- S  Spares: a click on a blue diamond adopts that spare (name, V, colors); spares far from their catalog position
     are dropped; spares from a widened window say how many magnitudes fainter than the target they are.
- S  A comp with no catalog magnitude is flagged when it is marked; an AAVSO report with a check star named only
     'check' asks for its name; typed names in comp/check slots say what happened in the slot's hint and the log
     (keypad Enter works, catalog prefixes and spacing do not matter, APASS/2MASS J-names are found on the frame).
- S  Watch stars box fills after Load series; 'already watching' highlights the row.
- S  Save series keeps one version back: the file as it was before this session's first save becomes X_prev.cvseries.
- S  Wrong-mode guard: Transits mode on a known variable with no transit in the lights (or the reverse) asks whether to
     run in the other mode; planet hosts (VSX type EP) do not count as variables.
- S  Transmission loss vs cloud: when every measured star fades together, smoothly, with a flat sky (dew, haze), the
     frames are labeled 'transmission loss (dew/haze?)' and can be kept (default: left out) with their error bars
     raised by the star-to-star scatter measured in that stretch. Patchy or fast cloud stays 'cloud'. Points that sit
     far off right at the edge of a cloud run are flagged 'cloud edge'.
- S  Pop-up windows (Suggest apertures, Use comps, Export) open wide enough for their contents at any display scaling.
- V  Time of maximum / minimum with O-C ('Time of max/min...' on the Output page): local polynomial with a red-noise
     aware bootstrap error, Kwee-van Woerden and a Fourier fit as cross-checks, HJD and BJD, O-C against VSX or typed
     elements, saved to a times CSV next to the series that grows into an O-C diagram.
- V  Pier side for campaigns: each night's side is recorded (ROTATOR, PIERSIDE or the flip), a Side column in the night
     table, 'Pier side as segments' lines the two sides up, and Comp health shows each star's step between sides.
- V  Output: no legend on the light curve (a symbol key in the title instead); the clicked night stands out on the
     phase plot; a check star without a catalog magnitude is plotted instrumentally; 'Bin N' and wrapped comps in the
     Series box; the JD axis says 'JD - 2461326' instead of an offset; the light-curve CSV has positions for every comp;
     a warning when the comp ensemble moves the night's level against the comps nearest the target's brightness.
- T  The fit's rms per point and per 10-minute bin under the verdict and in the PNG (GitHub #5); the usable-point count
     follows the data and shows the points in the fit (#7); no check-star question in Transits mode (#4); the Planet
     box looks the planet up by itself.

New in 2.2.13 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  One star list from every catalog. The image solves itself when the Photometry page opens (header plate solution
     or a catalog solve), and the AAVSO sequence, Gaia DR3, APASS DR9 and Tycho-2 are fetched together and merged:
     click any star and its ID and magnitude fill in, whichever catalog's circles are shown. The Catalog box is now
     'Circles' (display only); 'Label chart' / 'Solve field' is 'Solve again'. Proper motions are applied to the
     night's date, so high proper-motion stars (HD 219134, about 55" from its J2000 place) match. A catalog that does
     not answer within 45 s costs only its own stars, and the log says so. Fields with no AAVSO sequence show APASS
     (or Gaia) circles when the Circles box says AAVSO sequence.
- S  AAVSO sequence stars are always circled (cyan, with the chart label), suggested first as comps, and set the
     Chart box to the chart ID when one is used as a comp or check (a chart ID typed by hand is kept). In AAVSO
     reports a sequence comp or check is named by its AUID (the series and the panel keep the catalog name). A note
     in the log, once, when other comps are used while sequence stars are on the frame.
- S  Type a name (any catalog's, a variable's, or a SIMBAD name) or RA/Dec in an empty comp or check slot and press
     Enter: the marker goes on that star, or the status bar says it is off the frame. One empty comp slot is always shown
     after the last one. Typing in a slot that already has a marker only changes its name.
- S  Watch stars: a star typed by RA/Dec takes its catalog name, and a star already watched (by position or by any of
     its catalog names) is not added twice.
- S  Binning changed after Calibrate: said at once ('run Calibrate again'); the solve keeps using the image's own
     binning. Loading a series reduced at another binning asks before switching.
- S  Lights scanned: a folder pointing at two places (e.g. two targets saved under one plan name) is described, and
     SHOBS-P offers to use only the frames near the target (the others are set aside as rejected; Blink brings them
     back). A FITS OBJECT naming another object than the target gives a warning, unless it is another spelling or
     (looked up) another name of the same star; when the frames do point at the target it is only a log note.
- S  Masters are saved in a 'SHOBS-P masters' subfolder of the calibration folder, so other programs that take every
     FITS file in the folder never pick them up. Masters saved beside the frames by 2.2.8-2.2.12 are still found and
     moved into the subfolder the first time they are reused.
- S  Photometry image: a new image (calibration, binning, channel) always opens showing the whole frame; star labels
     stay inside the image; small N and E arrows in the least crowded corner (from the solution; 'orientation unknown
     until the image is solved' before that), shown with Show labels.
- V  Comp health window: click a table row to highlight that star's curve (thicker, others faded, bold in the legend);
     axis labels and dates are no longer cut off at any window size; the legend sits in a column right of the plot;
     table columns fit their contents, with a horizontal scroll bar only when they do not fit.
- T  The published depth the fit is compared with is (Rp/R*)^2 from the same Archive entry; when the Archive's listed
     depth disagrees with it a note says so (HAT-P-23 b: listed 1.05%, (Rp/R*)^2 1.37%). The table, plot and verdict
     use the same value.
- T  When the cloud flag removes all the baseline before ingress or after egress, the caution says so (how many frames,
     when), and 'Refit with flagged frames (errors x2)' fits again with them, clearly labeled as including them.
- T  Meridian flip in the transit: a fit with a step at the flip, fitted together with the transit, is built and
     validated but switched off in this version (more test nights first). When it is switched on, a flip with no
     out-of-transit baseline on one side gives 'Inconclusive' (the timing is not trusted either).

New in 2.2.12 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery, V = Variables)
- S  Files carry the time they were made as a military Date Time Group in Zulu (e.g. 121153Z OCT 26): on plot
     PNGs, as a '# Created' first line in CSV files, in the transit fit text of the ExoFOP package, and as a '#'
     comment line in AAVSO Extended and exoplanet reports (AAVSO's format allows comment lines; they are kept in
     the archive and ignored on upload). Tools reading the CSVs should skip lines that start with '#'.
- S  Mac: the side panels scroll with a trackpad (small wheel steps were rounded to nothing), and the fonts fall
     back to Helvetica Neue and Menlo, so the Series and Period boxes still line up. Linux wheels scroll too.
- V D Periodograms gray out periods longer than about half the data span, labeled 'longer than the data can
     test'. The search still runs there (a series of several nights can test them).
- D  Typical-scatter curve: a running median over stars within half a magnitude, leaving out stars that already
     stand well above it, so the bright end follows the bright stars (they no longer sit under the curve, which
     hid bright variables). No line is drawn across magnitude ranges with no stars.
- D  Faint end: frames where a star is not detected (net flux under 3x the sky noise) are left out of its light
     curve and scatter, so non-detections no longer read as drops to 18-20 mag. With Faintest magnitude blank, the
     scan stops where the field's typical scatter reaches 0.25 mag (shown as a dashed line and in the log).
- D  Field scan table: columns sized to what they hold (Star / position no longer cuts Gaia IDs; VSX no longer
     takes half the width).
- T  The verdict shows once, above the plot; its copy is gone from the notes on the right and from the notes in
     the saved PNG.
- T  MCMC progress names the phase: 'MCMC burn-in 600 of 1,000', then 'MCMC step 1,200 of 3,000' (the second count
     now matches the MCMC menu).
- T  Saved transit PNG: long verdicts wrap to the page (measured, not estimated), and notes are printed in full.
- T  An EXOTIC report without an ephemeris: SHOBS-P looks the ephemeris up (NASA Exoplanet Archive, most precise
     one), or reads EXOTIC's inits file beside the report, before fitting (the fit waits for it). The
     lowest point is only the fit's starting guess and is never shown as a published time. The O − C line says
     where the ephemeris came from, is shown even when the ephemeris has no stated uncertainty (with a caution),
     and flags an ephemeris whose uncertainty swamps the fit's.
- T  Variable View with only an EXOTIC report loaded: 'Variable View not available from an EXOTIC report.' (it shows
     SHOBS-P's own photometry; the report has only its final light curve).

New in 2.2.11 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery)
- S  Monochrome cameras: when the lights carry no Bayer keyword, SHOBS-P looks at a raw flat. With no color mask
     (its 2x2 pixel planes agree to within 1%) it sets the Bayer pattern to MONO and says so in the log; a pattern
     you picked by hand is kept. A color mask while MONO is set gives a caution.
- S  On MONO the Calibrate page's Channel box becomes a Filter box: V, B, R, Clear (CV) and the imaging filters
     (TG, TR, TB). It fills from the FITS FILTER keyword, or set it by hand when the header has none; the AAVSO
     filter code and the comps' band follow it. (I and Sloan filters are not offered: the comp catalogs carry only
     B, V and R.) 'Apply channel to the preview' is hidden on MONO.
- S  Blink: 0.25 s/frame added.
- S  Input page: 'Write demo FITS set' is now 'Try it with sample data…'.
- T  Transit fit page: the parameter table fills the strip under the plot; notes and cautions, when there are
     any, take a third on the right. The old hint sentence is gone (the plot says what to do). The empty space
     above the plot is gone: the banner and verdict take a line only when they say something, and the plot keeps
     room for a title only when it has one.
- T  No transit predicted during the data: the page shows the night's light curve (relative flux against hours
     from the first point) with an arrow note to the nearest predicted transit, instead of an empty frame.
- T  Tonight's transits: After and End by take 2300 or 23:00 (also 23.00, 23, 130 for 01:30).

New in 2.2.10 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery)
- T  Transit fit page: the plot is the page. It fills the width and height, with margins just big enough for its
     labels. The verdict sits above the plot; the parameter table and the notes run in a strip under it (as on
     the Field scan page). The table's columns are as wide as their contents, with no sideways scroll bar.
- T  The progress bar shows only while a fit runs; its message stays until you pick another night or report.
- T  Saved plot PNGs and the ExoFOP plot keep their usual 8 x 5.4 in shape, whatever the plot's size on screen.
- S  The status bar keeps its room when the window is short (its second line was cut off at the bottom edge).

New in 2.2.9 (S = shared by every mode, M = one mode only, T = Transits, D = Discovery)
- S  Input page: "Site and optics" is split in two. Site holds latitude, longitude and elevation; Optics holds
     aperture, focal length, pixel size and binning, with the scintillation checkbox and the aperture hint.
- S  Scan files fills Site and Optics from the FITS header (FOCALLEN, XPIXSZ, APTDIA or FOCRATIO, and the site
     keywords including OBSGEO-B/L/H). Empty boxes are filled quietly; when the header disagrees with what you typed
     (more than 0.01 deg, 30 m or 2%) it asks once, and a declined value is not asked again. Binning is never taken
     from XBINNING; a binned XPIXSZ is divided by XBINNING for the Pixel size box. With your Site boxes still empty
     it asks whether the header's site is yours before saving it.
- S  Frames from another observer (site more than 50 km from yours): SHOBS-P asks, then borrows their site and
     optics for the run and says so in the log. Your own values are kept and come back with your next folder of
     your own frames. A borrowed aperture is never saved as yours.
- S  Unistellar eVscope frames are recognized: 450 mm focal length, 2.9 um pixels and 114 mm aperture fill what
     their headers lack. When a frame shows too few stars to label (very short exposures), Label chart stacks up to
     30 frames first; when it still fails it says why (too few stars; the scale comes from the Optics box).
- S  Noise note after photometry: when scintillation is more than twice the photon noise, the log says so, gives
     both numbers and how much longer the exposures could be before the target reaches 75% of saturation.
- S  Adding a night warns separately when it comes from other equipment (telescope / camera), another observer
     (the header's OBSERVER), or used another telescope's site and optics.
     Such nights are best kept as their own series.
- S  Photometry page: a "View" box on the right, under the Catalog row, holds Show variables, Show apertures,
     Show catalog stars, Show labels, Candidates only (Discovery only) and Fit view.
- S  Switching mode keeps you on the page you were on.
- S  Output page titles: "Output – Variability", "Output – Transit fit", "Output – Field scan".
- T  When no transit is predicted during the data, Run photometry warns before starting, and the Transit fit page
     says how far away the nearest predicted transit is instead of fitting. A manual fit asks "Fit anyway?". The
     plot axis never stretches beyond the data and the transit window.
- T  The save buttons moved into a "Results" row below the plot.
- D  The Output page shows an empty Field scan frame before a scan (its Results row already there, as on the
     other modes' Output pages), and a "Results" row with Save plot PNG, Save
     CSV (every star: position, magnitude, scatter, candidate flags), Export candidates CSV and Export all light
     curves CSV.

New in 2.2.8 (S = shared by every mode, M = one mode only)
- S  Calibration masters are saved and reused. Each master SHOBS-P builds is written into the folder its raw frames
     came from (SHOBS-P_master_flat_bin2.fits, SHOBS-P_master_dark_bin2_0.75s.fits, SHOBS-P_master_bias_bin2.fits)
     and stays there. The next run on the same folder uses it instead of stacking again, as long as the raw frames
     (names, sizes, times, count), the binning and the bias/dark it was built with are unchanged; otherwise it is
     rebuilt and replaced. "Rebuild masters" on the Calibrate page forces a fresh stack. Masters are never stacked
     as frames, and a read-only folder only means the master is not saved. Bias/Dark/Flat also take one master file
     ("Master file…"), but only masters SHOBS-P built (their scaling and normalization are known); PixInsight and
     other masters are refused with a plain message. Before use a master is checked against the lights (size and
     binning must match; Bayer pattern, gain, offset, temperature, flat rotator angle and flat age are cautions),
     the log says which masters were used ("using saved master flat from 1–2 Oct (51 frames)"), and the night's
     setup record in the series keeps it.
- S  Star size (FWHM) is measured on bright, unsaturated, isolated stars with a Gaussian fit, not on the marked
     stars in a fixed 12 px circle. Faint or crowded stars had measured 3x too big (MicroObservatory CoRoT-1:
     10.5 px for 2-3 px stars), so Suggest... proposed apertures that swallowed neighbors. The aperture check before
     photometry and the aperture test's seeing column use the same measurement; a faint target gets a note
     suggesting 1.2-1.5 x FWHM.
- S  Clicking a star centers the marker on the star nearest the click, not on whatever is brightest nearby: a
     brighter neighbor a few pixels away no longer pulls the marker (and the aperture) onto itself. With no star at
     the click the marker stays where you clicked and the status line says so. Every frame of the photometry run
     centers the same way.
- S  The Suggest apertures window grows to show the test results when they arrive (it scrolls if the screen is
     too small).
- S  The Photometry page's right-hand panel (Stars and Watch stars) scrolls when it does not fit, for example with
     ten comps; the mouse wheel scrolls it while the pointer is over it, and the image keeps its wheel zoom. The
     comps' status lines are kept in full.
- S  A comp clicked before Label chart now fills C1 (the first slot without a marker), even when C1 still holds a
     name from another night; Label chart then corrects a leftover name that belongs to a different star
     ("Comp 1 name updated from ... to ..."). A single comp other than C1 is labeled "Comp C2" in the legend.
- S  Adding a night: a comp or check labeled from another catalog (Gaia DR3 tonight, TYC in the series) is
     recognized as the same star by sky position (3"). It takes the series' name and catalog magnitude, the night
     is re-derived with that magnitude (Gaia's V and Tycho's V differ), and the log says so. Only stars that really
     differ are warned about. Comp health counts a star under both of its names as one star, every night.
- S  Period result: when nothing is significant (false-alarm probability above 1%, or one night carries it) the
     Output page, the saved PNG and the summary say so first: "No significant period: the star looks constant at
     this precision (scatter ... per point, ... night to night)", and the fold is titled "Best peak (not
     significant)".
- S  AAVSO reports: the default note follows the camera ("Monochrome camera; not transformed" for MONO, "OSC
     reduced; not transformed" for color); a note you typed is kept. MicroObservatory frames give latitude and
     longitude but no elevation: the telescope's (Mt. Hopkins, about 2340 m) is used, never your own.
- S  Suggested comps for a faint target are about 1 mag brighter (0.3 fainter to 2 brighter), not equally faint:
     a comp as faint as the target adds as much noise as the target.
- M  Transits: the fit notes say when the comparison stars, not the target, set the noise (the target is much
     steadier against the check star than against the comps), and suggest brighter comps.

New in 2.2.7 (S = shared by every mode, M = one mode only)
- S  Nights are named the way observers say them: "K2-113 b · night of 5–6 Oct 2026" in the Transit fit night box,
     the Output per-night table (the JD moves to its own column), the night-by-night plots, Comp health and the
     series messages. The date is your local evening (from the site longitude), so a night past midnight stays one
     night. Series files still use the JD underneath, so older series open unchanged.
- S  Flips the alignment cannot see: when the camera rotator leaves its angle during a flip and comes back to it
     (ROTATOR 360 → 180 → 360), the images look unflipped, but the light path has changed. The frames after the
     rotator's excursion now start the "after flip" segment (rejected frames' headers count too).
- M  Transits: Save plot PNG on the Transit fit page: the plot as shown, with the planet, the data source, the
     verdict, the results table and the notes above it. Works for fits of EXOTIC reports too.
- M  Transits: opening an EXOTIC/AAVSO report clears the previous plot at once and fits the report by itself. A
     banner says which report is being fitted, and that your own photometry is kept: choose its night, or Close
     report, to go back. The Input page says so too, and is not changed by the report. A new photometry run or a
     loaded series closes a report left open, so the page never fits the wrong data.
- M  Transits: a report with no OBSDATE (EXOTIC 4.3.1) takes the date of its first point, in the header and the
     file name.
- M  Transits: looking up a planet whose star differs from the Star ID (a target left from another planet) replaces
     the Star ID and RA/Dec and says so. Looking up a Star ID also finds its planets: one transiting planet fills
     the Planet box; several open the chooser, transiting planets first and the others marked "does not transit".
- M  Transits: when the depth is far from the published one and the night gives a reason (a jump at an in-transit
     gap that fits nearly as well, or a one-sided baseline), the verdict reads "Timing usable; depth unreliable"
     in amber, and saved reports carry the note. The depth note no longer blames a neighbor for a deeper dip.
- M  Transits: ephemeris references with accented names read properly (Kabáth, not Kab&aacute;th).
- M  Discovery: select rows in the field-scan table (several with Ctrl or Shift) and the button marks only those
     on the image ("Mark 3 selected on image"); with none selected it marks all candidates.
- M  Discovery: a new caution, "noise begins at flip (or after a gap): check", for a star that is quiet on one side
     of a flip or gap and scattered on the other (it moves the candidate to the dim "check first" style).

New in 2.2.6 (S = shared by every mode, M = one mode only)
- M  Transits: the planet lookup finds a planet under any of its names. It first asks the NASA Exoplanet Archive's
     own alias service which name the Archive uses now, so KOI-217 b, Kepler-71 b, KOI-217.01 and TOI-4426 b all
     find the same planet, as do TrES-3b, "wasp 12 b", EPIC and TIC numbers. (2.2.5 turned KOI-217 b into
     Kepler-71 b, a name the Archive's planet table no longer uses, and found nothing.) The Input page says what the
     name resolved to and the planet's other names. A star with several planets (HD 219134) asks which one.
- S  Star ID lookup: a planet name typed as the Star ID (TrES-3 b) now finds its star: SHOBS-P tries SIMBAD's
     spelling (TrES-3b) and then the host star.

New in 2.2.5 (S = shared by every mode, M = one mode only)
- S  Up to 10 comparison stars. Pick "Comps (C1–C10)" on the Photometry page and click stars one after another:
     each click adds the next comp (C1, C2 … C10), numbered on the image. Right-click a comp to remove it; the next
     click fills the free number. Clear selected removes the last comp. The Stars panel lists every comp in use
     with its catalog magnitude, color and variable check. The comps are averaged as an error-weighted ensemble
     (as Use comps does); spares, Use comps and Comp health work as before. With two or more comps the AAVSO report
     is an ensemble (CNAME ENSEMBLE, CMAG na), and AAVSO requires a check star then: SHOBS-P warns if there is none.
     Series saved by 2.2.4 and earlier open with their comps as C1 and C2. The image legend shows one entry for
     the comps (for example "Comps C1–C4").
- S  One naming pattern for result files, modeled on the Transits report:
       AAVSO_<star>_<filter>_<date>_SHOBS-P.txt
       <star>_<filter>_<date>_SHOBS-P_lightcurve.csv   and   ..._lightcurve.png
     for example AAVSO_HD_219134_TG_06-OCT-2026_SHOBS-P.txt. The date is the UTC date of the first point saved; a
     save spanning several nights shows the first and last (16-SEP-2026_to_06-OCT-2026). The three files of one save
     share one number when a second set is saved (_2). The ExoFOP package keeps its own name.
- S  The target is looked up by itself: type the Star ID and press Enter (or click elsewhere), and RA, Dec and the
     VSX period fill in. A failed lookup is a note in the status line, not a pop-up. Look up again forces a refresh.
- S  The aperture and sky ring are drawn around the target, comps and check at the sizes in the boxes, and redraw
     as you type new sizes. "Show apertures" turns them off. In the Suggest… window the button now reads "Use these
     aperture sizes", and the window says the stars it lists were only measured for their size.
- S  Overlay switches on the Photometry image: "Show catalog stars" hides the catalog circles and their labels
     (the labeling stays, so magnitudes, comps and the variable check still work); "Show variables" now hides the
     red circles of labeled variables as well as the red ×.
- S  Blink: the "REJECTED" title above the image is no longer cut off (and is bold red).
- M  Discovery: candidate marks on the image say which candidates matter. Bold magenta: possible new variable (not
     in VSX/SIMBAD, nothing to check first). Dim: known variable, or a candidate with a "Check first" note. Light
     gray: unchecked (no sky positions, so no catalog check). Hover over a mark for the reason.
- M  Discovery: "Candidates only" next to Watch/Exclude hides everything but the scan candidates, watch stars and
     excluded stars; turning it off brings back exactly what was shown before.
- M  Discovery: "Hide known variables" on the field-scan results takes the candidates already in VSX/SIMBAD off the
     plot and the table. The others keep their numbers, so #7 in the table is still mark 7 on the image.

New in 2.2.4 (S = shared by every mode, M = one mode only)
- S  Site latitude, longitude and elevation start blank for a new user (Input page, Site and optics) and are
     remembered once typed, in the settings file on this PC (.shobs_p_settings.json in your user folder). They are no
     longer written into the program, so a shared copy of SHOBS-P carries nobody's location. After updating, type
     your site once. The transit fit and planner ask for the site if it is blank (it is needed for BJD times).

New in 2.2.3 (S = shared by every mode, M = one mode only)
- S  Telescope aperture is typed in millimetres (356 for a 14-inch). An aperture saved by 2.2.2 in centimetres is
     converted once on start (a value under 100 was centimetres; a larger one was already millimetres). A red note
     under the box warns when the number looks like centimetres, inches or metres by mistake.
- S  Save plot PNG puts the summary above the plots, laid out as on the Output page: the Series, Period and Color
     boxes side by side, the per-night table under them, the spread line and any cautions, then the plots.
- S  Blink is fast: frames are read once in the background and kept as small pictures, so blinking only swaps
     pictures. A Speed box on the Blink page offers 0.5, 1 or 2 s per frame (1 s to start; it is remembered).
- S  Series checks: adding a night (or a saved series) warns when it was reduced differently from the nights already
     there: binning, aperture or sky radii, comparison stars, check star. Each night's settings are now stored in
     the series (series saved before 2.2.3 hold only the binning, so only that is compared for their nights).
- S  Markers stay honest: when the binning changes, every marker (target, comps, check, watch stars, variable-star
     ×) moves to the same star on the new image instead of keeping the old pixel positions. A name left in the
     Stars panel with no marker on the image says so ("not marked on this image"). Before photometry the app
     stops if a marker is off the image, asks if there is no star under one, and offers to clear names that have
     no marker.
- S  The Photometry image fills its area as soon as the page opens (it could start small in the top-left corner
     until the mouse wheel redrew it); the Blink and Output plots get the same fix.
- S  Zoom and pan stay put when a marker is placed or cleared, labels are drawn, or the panel updates. Only a new
     image (new calibration or binning) starts again from the whole frame.
- S  Save series always asks for the folder and name. It starts where the open series lives (or where a series was
     last saved or loaded), with its name filled in, so saving back to the same file is one click. The AAVSO
     report, CSV and PNG still go straight to the Input page's output folder.
- S  Scintillation error with spare comps: the error follows the comps actually averaged for each point. Changing
     comps with Use comps also re-derives the photon-noise part of the error for the new ensemble (stored per star
     from 2.2.3 on; a spare's is scaled from the nearest-in-brightness comp). Nights saved before 2.2.3 keep their
     old photon error, with the scintillation part using the new comp count.
- S  Flat camera angle: every flat is checked, not only the first. A Flat folder holding flats from two camera
     angles is caught (readings 180° apart are the same camera position across a meridian flip and are not counted
     as different), as before when the flats and lights differ.
- S  Saturation on pre-calibrated frames (already dark-subtracted and flat-divided by other software): their values
     are not camera counts, so the raw limit cannot be used. A star whose core is flat-topped is flagged sat (target)
     or compsat (comps) instead: the pixels within 2% of the peak must make up a fifth of the star's half-maximum
     area (an unclipped star has about 3%), tested color by color on a color camera. Clearly clipped cores are
     caught at any star width; a core clipped only slightly below its true peak can pass.
- S  One save, one number: the AAVSO report, CSV and PNG saved for the same results share the same _2, _3 … number,
     so the three files of one save always match.
- M  Variables: period sanity checks. A best period within 5% of 1, 1/2 or 1/3 day (solar or sidereal) is marked
     "near a day alias" with a caution, and the search is repeated with each night left out: when one night alone
     carries the period ("depends on JD… alone"), the Period box and cautions say so. Both checks show what an offset
     between nights can fake.
- S  Edge warning: after photometry, a comp, spare or check star that came within 3× the outer sky radius of the
     frame edge, or sat where the master flat is under 85% of the center, is named in a warning and the log.
- S  One star under two catalog names (Tycho-2 and APASS, say) is recognized by position (within 3″) when both
     names carry coordinates. Use comps shows it as one row ("TYC … = APASS …") counted on the nights of both, and
     the ensemble uses whichever name was measured on each night. Comps picked from a labeled chart carry
     coordinates from 2.2.3 on.
- S  Highlighted night: with a night highlighted in a series, Save AAVSO report and Save light-curve CSV ask whether
     to save just that night (file names end in _JD…) or the whole series; Save plot PNG saves the view on screen.
     Each AAVSO report is noted in the series, and a report that repeats nights already saved in a report of the
     other kind (the night's own, or the whole series) warns that uploading both would put them in AAVSO twice.
- Self-test: double-click "Run self-test.bat" in the program folder. It checks this copy with your own Python
  (Astropy, photutils, Tkinter): the 2.2.3 helpers, a period search, the transit regression on your AAVSO exoplanet
  reports when it finds them on W:, and that the window opens. It changes no data; the log goes to
  selftest_log.txt (and Downloads\SHOBS-P_selftest_log.txt).
- Compatibility: everything above works with a monochrome camera, with frames that have no plate solution, and with
  frames that have no RA/Dec in the header; the flat-angle, saturation and coordinate checks simply skip what the
  headers do not carry.

New in 2.2.2 (S = shared by every mode, M = one mode only)
- S  The Output folder starts empty each time the app opens, like the frame folders. Once chosen it holds for the
     whole session.
- S  Pop-up windows (Export, Comp health, Use comps, Watch stars, field scan, transit planner …) open at the size
     their contents need, up to 90% of the screen. Their buttons stay in view; if the screen is short, the body
     scrolls.
- S  CSV files and reports are written in plain ASCII, so Excel shows the header lines correctly (no "â€“").
- S  The segment column says "before flip", "after flip" or "no flip".
- S  Scintillation in the error bars: type the telescope aperture once (Input page, Site and optics; it is
     remembered; in mm from 2.2.3) and each point's error gains the atmospheric-twinkling term for its airmass and exposure time,
     using the Elevation box. It applies to the Output plots, AAVSO reports, CSVs, exports and the transit fit, and
     the export header and fit text say whether it was used. Untick "Include scintillation" to leave it out.
     Points with no airmass (no RA/Dec and no site) keep their plain error. Young (1967); Osborn et al. (2015).
- S  Spare comps in a thin field: if fewer than 3 stars pass the checks, the brightness window widens (up to 4 mag
     fainter than the comps) until 3 do, and the log lists why the others were turned away (crowded, near the
     edge, known variable, very red, near saturation …). Reduce a night again to get the extra spares.
- M  Variables/Transits: Comp health on a single night shows each star through the night (binned, with the meridian
     flip marked) and judges it there: steady, noisier than the others, or a jump at the flip. A Flip step column
     is added, the table fits (with a sideways scrollbar if needed), and Use comps shows each star's scatter.
- M  Discovery: two cautions in a "Check first" column, on the plot title and in the candidates CSV: "near
     saturation" (the star's peak reached 80% of the saturation level in some frame) and "change begins at flip"
     (or after a gap). The light curve marks flips and gaps with a dashed line.

New in 2.2.1 (S = shared by every mode, M = one mode only)
Labeling and comps
- S  Label chart always aims the catalog where the header's plate solution says the frame points, so a target left
     over from another star cannot send it to the wrong sky. If the target is not in the frame at all, the chart
     is placed from the solution alone and the log says so.
- S  Wrong field: when new lights point far from the Input page's target, SHOBS-P asks to clear the old target,
     comps, and check star, and looks up the header's OBJECT name instead ("HD 219134 b" → HD 219134). The same
     star on a new night asks nothing. Input page: a Clear target button beside Lookup RA/Dec.
- S  A comp, comp 2, or check star marked before Label chart gets its ID and magnitude from the labeled star
     under it (typed names are never replaced).
- S  Suggested comps (green rings) are chosen by brightness and color (B−V near the target's), are always
     measured as spares, and so can be picked later in Use comps. A comp whose B−V differs from the target's by
     more than 0.5 gets a warning. When no field star is near the target's brightness (a V 5.6 star), the
     brightness note says "closest available" instead of warning.
- S  A legend under the Photometry image lists the markers on it now; Show labels hides the magnitude text on a
     crowded field.
Calibration and files
- S  Rotator angles are compared ignoring a meridian flip (30° and 210° are the same camera position on a German
     mount); flips are logged as flips, real rotator moves as moves.
- S  PixInsight XISF files are read (uncompressed, zlib, zlib with byte shuffle). Frames PixInsight already
     calibrated (_c) are recognized: calibrated flats are used as they are, without subtracting bias again. A folder
     with no readable images (raw camera files, TIFF …) is reported instead of skipped quietly.
- S  With an output folder, saves no longer open a dialog; the status bar says what was saved where.
- S  Monochrome cameras with filter wheels: the AAVSO filter (V, B, R, I, Sloan, clear) and the comps' band come
     from the FITS FILTER keyword.
Transits
- M  Three verdicts: ✓ Transit detected, ⚠ Inconclusive (the dip beats a flat line but a plain jump at a gap
     explains it as well; Tc may be usable, the depth is not), ✗ No transit measured. An inconclusive report says
     so in its notes.
- M  "Variable View" (bottom right of the Transit fit page) and "Transit View" (bottom right of the Variables page).
Discovery
- M  The Target/Comp/Check line is hidden; the scan settings fit their panel; a "Most stars to measure" setting
     (800 by default) replaces the old 400-star limit, and the log says when the limit is reached.
- M  With no candidates, the ten nearest misses are listed (~1, ~2 …). Saturated stars are gray × in the scatter
     plot, marked in their light-curve title, and never the star shown first.
- M  "Known variables measured…" lists every VSX/SIMBAD variable in the frame with the scatter measured for it.
- M  (also the Variables field scan) Each star's light curve is lined up across a meridian flip or rotator move
     before its scatter is measured, which lowers the noise floor on flip nights.

New in 2.2 (all modes; S = shared by every mode, M = one mode only)
All modes
- S  Input page: an Output folder. Every Save button (reports, light curves, plots, CSVs, the ExoFOP package,
     credits) writes there without asking; a file already there is never overwritten (a new copy gets _2, _3 …).
     Leave it empty to be asked each time. A series saves back to its own file once it has one. (2.2.2: the folder
     is no longer remembered between sessions.)
- S  Input page: a ✕ (clear) button beside each folder's Browse button.
- S  Input page: the "Comparison and check stars" note is gone (they are chosen on the Photometry page).
- S  No Debayer step. Steps are Input, Blink, Calibrate, Photometry, Output. The Bayer pattern and channel are on the
     Calibrate page; when calibration finishes, the first light is debayered and the Photometry page opens.
     "Apply channel to the preview" re-debayers it if you change the channel.
- S  Photometry image: the mouse wheel zooms around the cursor, dragging pans, and Fit view shows the whole frame
     again. A click without dragging still marks a star; the view is kept while you mark stars.
- S  Plate solutions in the FITS header (TAN, with SIP distortion terms; ASIAIR, NINA, SharpCap and others write
     them) are used directly by Label chart / Solve field: no target and no star-pattern search needed. The triangle
     search is still there for frames without one.
- S  Calibrate warns before building masters when the darks are far from the lights' exposure (more than 3x either
     way: 0.75 s darks for 120 s lights are scaled x160, which multiplies the dark's noise and pattern into every
     light), and offers bias only for that run. It also warns when the flats were taken at another rotator angle
     than the lights (ROTATOR in the header), and logs any rotator change during the lights.
- S  Comp guidance: after Label chart, labeled stars within about 1 mag of the target (not variable, not
     saturated) get green rings and are listed in the log. A comp more than 1.5 mag brighter or fainter than the
     target gets a warning beside it.
Transits
- M  The fit runs by itself when the Transit fit page opens on fresh photometry (Cancel stops it).
- M  A fit is cleared as soon as the photometry, the comps, or the planet change, so an old fit can no longer be
     saved by mistake.
- M  "Light-curve details, comps, check star (Variables view)" sits at the left of the button rows, and that page has
     "◀ Back to transit fit". "Save light-curve CSV…" is on the Transit fit page too. The page no longer runs past
     the edge of a scaled (125–150%) screen.
- M  The verdict also fails (No transit measured) when the depth is more than 3x the published depth (or under a
     third of it) and more than 3σ away, or when a plain jump at the night's largest gap (20 min or more) fits as
     well as the transit (a mount problem or rotator move can fake a dip). Checked on K2-113 b, 6 Oct 2026: the
     bright-comp reductions fail, as they should.
- M  Gap note: a real gap between frames inside the transit is reported separately from time not covered at the
     start or end of the data ("the data end 40 min before the fitted egress").
- M  Planet lookup uses the published ephemeris with the smallest predicted uncertainty tonight (all of the NASA
     Exoplanet Archive's entries for the planet), not only the composite table's. The Input page says which.
- M  A warning when the per-point error bars are far larger than the real scatter (reduced χ² under 0.3), which
     usually points at calibration.
Discovery
- M  No Target block on the Input page; a Field center box appears only when the lights' headers neither carry a
     plate solution nor say where the telescope pointed.
- M  Photometry page: no Target / Comp / Check buttons. The field is solved as soon as calibration finishes (from the
     header's plate solution when there is one); catalog stars are circled and known variables marked. The panel
     shows the field (scale, center, stars, magnitude range, saturated stars, known variables) and the scan settings
     (faintest magnitude, detection threshold, candidate level, leave out crowded stars). The catalog defaults to
     APASS DR9 (an AAVSO sequence only covers charted variables).
- M  Scan magnitudes are put on the catalog's scale automatically: an ensemble zero point from every labeled,
     non-variable, unsaturated star (sigma-clipped; untransformed).
- M  Click a star to Watch it (always measured and listed, with its light curve) or Exclude it (left out of the
     scan); right-click the marker to undo. Both are listed in the panel.
Variables
- M  RA and Dec are also shown in hours-minutes-seconds and degrees-arcminutes-arcseconds on the Input page.
- M  Star ID spelling: "hd219134" suggests "HD 219134" (also TYC, HIP, BD, GCVS names like "rr lyr"), on the Input
     page and again before an AAVSO report is saved.
- M  On a single night shorter than two cycles of the best period, the fold and the periodogram are grayed out with
     a note, and the period is marked "not reliable".

New in 2.1 (Transits)
- Input page, Planet group (Transits mode): type the planet (TrES-3 b, KOI-217 b, TOI-2046 b) and press Lookup.
  It asks the NASA Exoplanet Archive (TOIs not yet there: ExoFOP) for period, T0, duration, depth, Rp/R*, a/R*,
  impact parameter, and the star's temperature, and fills RA/Dec and Star ID if they are empty. Every value can be
  typed or changed. Site and optics gains Elevation (m) for exoplanet reports.
- Output page in Transits mode is the Transit fit page. Pick a night, press Fit transit:
  1. Least-squares fit with the published a/R* and impact parameter as Gaussian priors (a/R* at least ±3%, b at
     least ±0.04), broad limb-darkening priors from the star's temperature, and airmass detrending (on by default;
     a time slope is optional).
  2. Error bars scaled so the reduced chi-square is 1, then by the red-noise beta (correlated noise).
  3. MCMC every time (Quick 1,500, Standard 3,000, or Thorough 8,000 steps; 20 walkers), for the values and
     uncertainties. The Standard run takes well under a minute.
  4. A free-shape fit (no priors on a/R* and b) as a check.
  The table lists SHOBS-P, the free shape, the published values, and EXOTIC's results when a report is loaded.
  Orange notes flag a fit that pulls more than 3σ from the published shape, a grazing geometry, a one-sided
  baseline, a gap inside the transit, a missed transit, O − C against the ephemeris, red noise, and a depth that
  differs from the published one.
- Open AAVSO exoplanet report (EXOTIC)…: refits the light curve in an EXOTIC report and shows EXOTIC's numbers
  beside SHOBS-P's, with both models on the plot. On the TrES-3 b (4 Sep 2026) and KOI-217 b (9 Sep 2026) reports,
  SHOBS-P's Tc agrees with EXOTIC's within the errors, and its Rp/R* stays near the published value where EXOTIC's
  ran large (0.19 vs 0.357 for TrES-3 b; 0.132 vs 0.174 for KOI-217 b).
- Tonight's transits… (Transit fit page, and next to Lookup on the Input page): every known transiting planet
  whose whole transit plus the baseline is in the dark (Sun below −18° by default) with the star above the
  altitude limit (30°), V 9–13.5, depth at least 0.5%. After / End by (24-hour local time, e.g. 23:00) limit the
  window. Double-click a row to make it the planet (switches to Transits, fills the Input page, runs Lookup).
  The planet list comes from the NASA Exoplanet Archive and is saved and refreshed weekly. "Same search on
  Swarthmore…" opens the Swarthmore Transit Finder with the same site and limits, to compare.
- Transit planner…: transits in the next N days from the site, with local ingress/mid/egress times, the target's
  altitude, the Sun, the Moon, the ephemeris uncertainty at that date, and whether the baseline fits ("full",
  "transit only", "partial"). Export CSV.
- Nearby-binary (NEB) check…: every labeled neighbor within 2.5′, the eclipse depth it would need to make the
  signal, and a verdict. "Watch the neighbors that need checking" adds them as watch stars; after a transit night is
  measured and fitted, each is cleared (or not) from its measured drop at the transit time.
- Save ExoFOP package…: a folder and a .zip with the light curve (CSV), the fit and ExoFOP notes (text), the plot,
  and an AAVSO exoplanet report. Save AAVSO exoplanet report… writes the report alone (EXOTIC's #TYPE=EXOPLANET
  format; check AAVSO's current instructions before uploading).
- Light-curve details (Variables view) opens the usual Output page for the same series.

New in 2.0.1
- Each variable is marked once: a labeled star that is a known variable gets a red circle only; variables that are not
  labeled stars get a red ×. "Show variables" (next to the color checkbox) hides or shows the red ×s.
- Comps, comp 2, and the check star are checked against VSX and SIMBAD by where they are marked, so the check works
  whatever catalog the chart was labeled with tonight (for example comps picked from Tycho-2, chart labeled with Gaia).
- Wider Star ID boxes in the star panel.
- Watch stars: "Add a star…" takes a name (V1441 Cas, NSV 14464, TYC 4006-946-1, a labeled Gaia ID) or RA Dec
  (23 13 48.1 +57 07 34, or degrees). It looks on the labeled chart, then in the field's known variables, then asks
  SIMBAD and VSX. A star clicked with Watch that is not a catalog star now keeps its sky position, so it is found
  again on later nights after the image is solved.
- Aperture test: each scatter has a ± (bootstrap), and a "lowest" column says how often that aperture stays lowest
  when the frames are resampled. Only 80% or more counts as a clear winner; otherwise it says "no clear winner" and
  keeps the suggested 1.8 × FWHM. The target's scatter has its own ± and lowest column. "60 frames (slower, surer)"
  runs the test on twice as many frames.
- Tables (Output summary, watch stars, Comp health, field scan) size their columns to fit the headings and the
  Windows display scaling.
- Period at the edge: when the best period sits at the end of the search range (within 10% of the max, or 5% of the
  min) the Output page cautions that the true period may lie outside it; the field scan marks it "(edge)".
- Switching modes lands on the Photometry page: always for Discovery, and for Variables and Transits when a frame
  is already loaded.
- Field scan: "Known variables in the field…" lists every VSX and SIMBAD variable in the frame and what the scan saw
  for each (a candidate, more scatter than normal, steady tonight, or not measured). Click one to see its light curve;
  Watch selected follows it from then on.
- Input page subtitle updated: comparison, check, and watch stars are picked on the Photometry page.

New in 2.0
- The three modes above, with mode-colored frames and a banner on every page.
- Comparison and check stars moved to the Photometry page, in a panel beside the image: ID, magnitude, catalog
  B-V (✓), a warning for very red stars (B-V > 1.5), and a variable-star check. Clear a star with its ✕.
- Variable-star check: the solve also asks AAVSO VSX and SIMBAD (one query per field) for known and suspected
  variables. They are marked with a red × on the image, labeled stars on them get red circles, and hovering says
  what they are (for example "SIMBAD LP? long-period variable candidate"). Clicking one as a comp or check asks
  first. Flagged stars are never picked as spare comps or used in the color fit.
- Watch stars: pick Watch and click a star to follow it. It is measured every frame, found again on later nights after
  the solve, and has its own light curve (Watch light curves…, also on the Photometry page). Spares in Comp health
  and stars in a field scan can be watched with one button; a watched spare's earlier measurements count at once.
- Suggest… (next to the aperture sizes): measures the star size (FWHM) and proposes r = 1.8 × FWHM, a sky ring from
  the larger of r + 3 and 3.2 × FWHM, with four times the aperture's area. It warns about neighbors in or near the
  aperture. "Test 4 apertures on 30 frames" measures real frames and picks the size with the lowest check-star scatter.
- Output summary as a table: Series, Period, and Color boxes, one row per night (date, points, mean ± error, target
  and check scatter, flip step, B-V, flags, note), the spread of nightly means, and cautions in orange. Click a night
  to highlight it on the plots; click it again to show all.
- SHOBS-P icon in the title bar and taskbar, and Create shortcuts.bat.

New in 1.8.1
- Clear a marked star: right-click its marker on the Photometry image, or pick its role and press "Clear selected".
  Clearing a comp, comp 2, or check also empties its Star ID and magnitude on the Input page and forgets its stored
  catalog colors.
- Hover on the Photometry image: point at any marker or labeled star to see its name, catalog magnitudes (and B-V),
  and pixel position. Spare comps from the last run are drawn as small blue diamonds and named on hover.
- Comp health takes SUSPECT stars out of the reference and measures again, so one drifting star no longer makes the
  steady ones look as if they drift the opposite way. The window lists the stars it left out.
- Comp health shows each star's pixel position and its distance from the target (the distance does not change with
  framing or the meridian flip). Spare positions are recorded from 1.8.1 on.

New in 1.8
- Name: Shiloh Hill Observatory – Photometry (SHOBS-P).
- Spare comps and "Use comps…" (Output page). Each run also measures up to 8 labeled stars near the comps'
  brightness ("spares", listed in the log). Comp health shows them with the comps, and Use comps… lets you choose
  any set of comps and spares as the comparison; every point is re-derived from the stored measurements, with no
  re-reduction, and "Back to the original comps" undoes it. Nights reduced before 1.8 have no spares, but their
  comps can still be dropped.
- Line up flip only (Output page): moves each night's after-flip points onto that night's before-flip level and
  leaves the nights alone, so slow night-to-night changes survive. The summary always lists each night's flip step.
- Period from: the period search can use 5, 10 (default), or 30-minute bins instead of every frame, so each night
  counts by the hours observed rather than the number of frames, and the false-alarm probability is no longer
  inflated by thousands of correlated frames.
- Hover over any point on the Output plots (raw points, nightly bins, check star, fold, periodogram) to see its value,
  time, night, flag, and file.
- Color calibration: the fit weights each field star by its measured noise, leaves out stars noisier than 0.08 mag,
  uses only frames that pass QC (sat, drift, cloud), and is marked NOT USED when the weighted scatter exceeds 0.15 mag.
  The field scan uses the same fit and leaves clouded frames out. The summary lists B-V per night.
- The solve logs how many stars each catalog gave (and any catalog that did not answer) and how many
  labeled stars have B, V, and R. If "Also measure R and B" is ticked but B-V cannot be calibrated, the app says so
  before the run starts.
- Cancel buttons for calibration, photometry, and the field scan. A canceled run adds nothing.
- Series safety: answering No when adding a night starts a new series and no longer overwrites the loaded file.
  Reducing a night that is already in the series offers to replace it.
- The light-curve CSV has each star's pixel position per frame (target, comps, check), to see where a star sat on
  the sensor each night.
- Pick buttons on the Photometry page match their marker colors and reset to Target for a new night. Comp health's
  table no longer clips its rows.

New in 1.7
- Binning fix. Binning (Input page) now bins only same-color pixels, so the frame stays a color (Bayer) mosaic and
  the red, green, and blue channels stay separate. Before 1.7, binning 2 or 4 averaged a red, two green, and a blue
  pixel together before the debayer: every channel was really a clear-like blend, the filter code (TG, TR, TB)
  did not match the light measured, and B-V came out equal to the comps' catalog color. Re-reduce any night that
  was binned in an earlier version. Loading such a series names those nights, and the Output summary repeats it.
  Binning 1 was never affected.
- Live log and progress bar on the Photometry page: the last few log lines, frame count, elapsed time, and time
  left, for photometry runs and field scans. "Hide log" folds the log away.
- Scatter per night: the Output summary lists each night's robust scatter (1.4826 x MAD) for the target and the
  check star.
- Color calibration. With "Also measure R and B" ticked and the chart labeled from Gaia DR3 (B, V, R) or APASS DR9
  (B, V), the labeled field stars are measured in each channel on about 25 frames. Their catalog colors against
  their instrumental colors give a straight line, B-V = a + k x (instrumental color); outliers (variables,
  blends, bad catalog colors) are rejected. The fit, its scatter, and the number of stars go in the log, and the
  target's B-V and V-R are put on the catalog scale. A fit is not used when the stars span less than 0.3 mag in
  color or the slope is far from 1. Field stars near saturation or with a close neighbor are left out.
  The color term k belongs to the camera and optics, so a good fit is saved and reused on nights without enough
  labeled stars (then anchored on the comps' catalog colors). The summary says which method each color used.
  Field scans use the same fit for every star's B-V. Magnitudes are still untransformed (TRANS=NO).
- If the camera itself binned the frames (XBINNING > 1), the log notes that some capture programs mix the colors
  when binning a color sensor.

New in 1.6
- Binning (Output page, "Bin"): one averaged point per night, or per 60/30/15/10 minutes, drawn over the raw
  points with honest error bars (the larger of the scatter-based error and the typical point error / sqrt(n)).
- Mark periods: type any periods in days, comma separated (catalog values, planet candidates). They are drawn on the
  periodogram and the power at each one is reported. Period search limits can go out as far as the data support.
- Comp health (Output page): each comparison star and the check star are measured against the others, frame by
  frame, so clouds and airmass cancel. A star whose nightly level wanders is marked SUSPECT. Needs three stars
  (two comps and a check) to say which one moved, and per-comp data saved from 1.6 on (re-reduce older nights).
- Export... : time as JD (UTC), HJD (UTC), or BJD_TDB; magnitude or relative flux; every point or binned; extra
  columns of your choice. Setups can be saved by name. The file header records the target, comps, processing
  choices, and night notes.
- Add series file... merges a saved series into the open one (it warns if the comps differ).
- Night notes... attaches a note to a night ("pre-calibrated by other software", "thin cirrus after 02:00").
  Notes are saved with the series, marked * in the legend, and written to the CSV and exports.
- Bias, dark, flat, and master files found in the Lights folder are skipped (by name or IMAGETYP) and listed in
  the log. Master files are always skipped. If most of the folder is labeled bias/dark/flat, the capture software
  saved the night's lights with the wrong image type, so they are all kept as lights and the log says so (1.6.1).
- The check-star zero point weights every night equally, so one long night no longer sets the level for the
  rest. A checkbox turns the check-star correction off to compare.
- The Credits page Back button returns to the page you came from. The sidebar filter-code text is gone.
  Pre-calibrated frames show "peak (pre-calibrated file; not camera counts)" in the log.

New in 1.5
- Pre-calibrated frames. If the lights already look calibrated (a _CAL style file name, floating-point pixels, or
  calibration keywords in the header), Calibrate says why and offers to skip bias, dark, and flat. The raw
  saturation check is turned off for those frames, because their values are no longer camera counts.
- Cloud flag. A frame is flagged "cloud" when the comparison stars' light falls more than the set percentage
  (default 20) below that night's median: dew, cloud, haze, twilight. Set the percentage on the Output page and
  press Apply; every night in the series is re-flagged at once. Flagged points show as gray x marks and are left
  out of the period search and the AAVSO report while "Leave flagged points out" is ticked.
- Time axis. The light-curve and check-star plots can show JD, UTC, or local time (Output page). Data, CSV, and
  reports stay in JD.
- Color (opt-in). Tick "Also measure R and B" on the Photometry page. Each frame is also measured in the green,
  red, and blue channels, and the Output page reports B-V and V-R with a rough temperature and spectral class.
  Real B-V needs comps picked from a catalog with B, V, and R (Gaia DR3 has all three; APASS and Tycho-2 have
  B and V). Without them, only the color difference from the comps is shown. The channels are untransformed, so
  treat the numbers as approximate.
- Field scan (opt-in, "Scan field for variables" on the Photometry page). Measures every star in the frame on every
  frame, with the same calibration, alignment, and aperture, and plots scatter against brightness. Constant stars
  form a band; a star that scatters at least 3 times more than stars of its brightness is listed as a candidate,
  with its light curve and periodogram. Once the image is solved, each star gets RA/Dec and is checked against VSX:
  "KNOWN" or "not in VSX - possible new variable". Export the candidate list (ready to start a VSX submission) or
  every star's light curve. A candidate is a lead, not a discovery: confirm it on another night, and rule out a
  blend with a nearby star or a bad pixel. Stars closer together than about two aperture radii are measured as one.
- Credits and sources page (sidebar), with each source's own acknowledgement wording. "Save credits as text" writes
  the list for a paper or report.

AAVSO report
Extended format (TYPE=Extended, DATE=JD, OBSTYPE=CCD, DELIM=comma). Filter follows the channel: TG, TR, TB, or CV.
TRANS is NO, MTYPE is STD. With one comp, CMAG and KMAG are instrumental; with two or more comps CNAME=ENSEMBLE,
CMAG=na and KMAG is the check star's calculated (standard) magnitude. CNAME and KNAME are at most 20 characters
(the full name goes in NOTES).
GROUP is na; the night and any QC flag go in NOTES. The app warns if the observer code, chart ID, or star ID is
blank. Confirm the observer code, chart ID, and comparison magnitude before uploading with WebObs. Not transformed.

Multi-night series
Save series writes a .cvseries file with every point and the settings; it auto-saves after each later run.
Load series, reduce the new night with the same comp, comp 2, and check stars, and choose Yes to add it.
Remove night... (Output page) drops one night so you can redo it. Line up segments removes night-to-night and
meridian-flip offsets for transit-style work.

Demo
"Try it with sample data…" (Input page) builds a small synthetic night with a 0.12 d variable and fills in every field.
Calibrate, apply the debayer, then Run photometry.

Notes
Binning 2 keeps ASI2600-size frames quick (1.7 and later bin same-color pixels only). Coordinates are on the
binned, debayered image. If you change binning, rebuild the masters. "raw sat ADU" is checked on the raw frame. Chart labeling needs the right focal length and pixel size.
A single night cannot pin down a long period; the Output page warns under 1.5 cycles.

History
2.4.0  Gaia DR4 and its constancy check; gain from the night's sky; one edge rule for comps; Discovery's
       suspects, Outside data and Check neighbors; the exact transit model; the Fable review's fixes (true-median
       masters, the observing-night key, the site required, green buttons, HJD periods). Results change: see above.
2.3.6  Messages (numbers as 2.3.5): one ⚠ / ✖ / ✔ vocabulary, plain notes plain; leveled log and job
       summary; findings in reports and settings files; skipped frames ⚠ only above 10 % of the night (#79).
2.3.5  Safety and bugs (numbers as 2.3.0 except the comp-choice check with a part-time comp): safe default
       buttons; two-star solve asked always (#80); held flip-step night no longer blocks saves (#81);
       comp-choice check on the main fit's frames (#88); self-test result and Windows setup (#83).
2.3.4  UI only (numbers as 2.3.0): series comps/check placed after the solve; markers follow a new
       reference frame after a Blink reject (#74); Comp health zero points (#75); fit CSV error columns (#73);
       tighter suggested comps (color, linear limit, edge); Stars panel clear buttons always visible.
2.3.3  Damaged catalog answers rejected (APASS); new-version check; Export window feedback;
       Rejected frames listed once each; elevation note; Time of max/min starts from saved times.
2.3.2  UI only (numbers as 2.3.0): typed site for other frames not saved as yours; fit waits for Fit transit;
       Plot bins; Free shape a/R*, b, T14 runaway; corner plot named with its set; pier sides within 10 degrees;
       Calibrate runs the Scan folders checks; roomier Photometry image; Mac app and window size.
2.3.1  UI only (numbers as 2.3.0): Telescope aperture follows the telescope; Monochrome title; catalog
       outage named; edge pop-up for comps/check only, with a better check star; Variables settings file;
       short-night period search.
2.3.0  Stacking when comps are weak (#54); comps off the frame edge and Measure skipped frames (#50); Dark flats box;
       camera-binned gain (#53); on-sky log v2 (#55); alt-az flip warning; transit flip step (#8); planet lookup
       from the host star (#51); Tonight's transits and Transit planner removed (#52); Save corner plot.
2.2.21 Site time zone (#22); cached lookups when a service is down (#21); VSX while CDS is down (#48); TESS TOI status
       (#32) and ExoClock priority; Fit the series' nights (#44); series keeps its own site.
2.2.20 One busy bar; field image as shot; New reduction notes (#46); Mac/Linux Python choice (#33); IDIA mirrors; no-AUID
       warning; ExoClock (#47); Multi-night plots, corner plot and airmass in the fit CSV (#45).
2.2.19.1 On-sky log for SHOBS-FLUX (one JSON file per reduction in .shobs\onsky); shared shobs_profile.py.
2.2.19 Donut (defocused) centering (#30); comp/check after a flip and reference from the first kept frame (#24);
       target not on the first frame (#9); linear limit (#16); New reduction and the next star's state (#20);
       calibration frames in the Lights folder (#38); comps follow Use comps (#34); S1 rings and dashed sequence
       rings (#15); small images at 125 % (#10); VSP on apps.aavso.org with retries (#11); field image (#28);
       multi-night transit analysis (#18); Tc O-C (#29); corner plot, prior-bound flag and credible bands (#31);
       camera #BINNING (#27); newer MicroObservatory files (#37); gain and settings record (#39, #40); aperture
       applied label (#41); save names (#42); Discovery raw saturation and flux-leak crowding (#25, #26), Output
       selection, Hide known, Mark on image (#12-#14); period search from 0.02 d (#19); Linux and Mac launchers
       (#23, #33).
2.2.18.1 Install fix: Python found by testing it; SHOBS-P's own environment.
2.2.18 Alt-az mounts and derotators; markers centered from a star's wing and a pre-run marker check; RGB
       pre-calibrated frames; mono detection from the lights; remembered optics and observer code; editable
       comp catalog magnitudes; Keep-question buttons; timestamped log file; save prompt on close; duplicate
       warning at the upload buttons; transit fit CSV; Discovery period range and watch list kept; How to cite;
       US spelling.
2.2.17 Sloan g' r' i' filters (#6); error bars in electrons (camera gain, binning, debayer, flat; no 0.005 floor);
       airmass check and night-counting FAP before a period is called significant; pop-out image controls; compass
       labels inside the image; Blink frame numbers, Reject/Keep and rejected list; Comp health and Use comps on the
       Transit fit page; trim and refit; report program named; ExoFOP_<planet> package; chi-squared wording.
2.2.16 Pop-out and zoom for the Photometry image (#2); catalog cache and per-catalog progress; three-state
       solve step; a new target clears the old field; Suggest apertures headline; telescope name; color-fit guard;
       leave-one-comp-out check on transit fits; ExoFOP package as a folder; light-curve y from used points; check
       panel follows the night zoom; series hints and Close series on Output.
2.2.15 Photometry tips and automatic target marker (#3); display stretch (#1); Input-page series line with Close
       series; AAVSO and ExoFOP upload links; ExoFOP fit-file equipment, scale and coverage; planet transits flagged
       in Variables campaigns; night click zooms the light curve; pier sides grouped within 5 degrees; dew/haze? flag;
       zero-point warning in the cautions; fainter-than-target in Use comps.
2.2.14 One star one name (and magnitude) per series; one-catalog colors; deeper Gaia; spares adopted on click;
       transmission loss vs cloud; time of maximum with O-C; pier side for campaigns; Output title key, instrumental
       check, Bin N, zero-point warning; Save series keeps _prev; wrong-mode guard; transit rms line and point count.
2.2.13 One star list from every catalog, auto-solve, typed stars, AAVSO sequence first; target check on
       scanned lights; masters subfolder; compass and fit view; Comp health window; transit depth reference and
       cloud-flagged baseline.
2.2.12 DTG stamp on files; Mac trackpad and fonts; periodogram shading; Discovery scatter curve, faint end and
       table columns; verdict once; MCMC phases; PNG wrap; ephemeris for EXOTIC reports; report-only Variable View.
2.2.11 Mono cameras found from the flat, Filter box on MONO; 0.25 s blink; sample-data button; Transit fit
       table fills the strip, no empty band, light curve when no transit is predicted; HHMM times.
2.2.10 Transit fit page: plot first, table and notes in a strip under it; progress bar only while
       fitting; status bar no longer cut off.
2.2.9  Site and Optics boxes; site and optics from the FITS header (and borrowed for another observer's
       frames, then restored); Unistellar headers and stacked solve; scintillation note; equipment/observer
       warning; View box; mode switch keeps the page; no-predicted-transit check; Results rows; Field scan saves.
2.2.8  Calibration masters saved beside their frames and reused; star size from bright isolated stars;
       nearest-star centering; same star under two catalog names when adding a night and in comp health; plain
       'No significant period'; report note follows the camera; MicroObservatory elevation; scrolling star panel;
       comp-noise warning (Transits).
2.2.7  Night names; hidden-flip detection; Transit PNG; report handling (auto fit, banner, closes on new data);
       Star ID finds planets; depth-unreliable verdict; Discovery mark selected and noise-at-flip caution.
2.2.6  Planet lookup through the Exoplanet Archive's alias service (any name; KOI-217 b fixed); planet names as
       Star ID.
2.2.5  Up to 10 comps (ensemble reports); one file-name pattern with dates; automatic target lookup; aperture
       rings with a switch; Show catalog stars; Discovery candidate styles, Candidates only, Hide known; blink title.
2.2.4  Site starts blank and is remembered in the settings file, not the program (ready to share publicly).
2.2.3  Aperture in mm; PNG with the summary header; fast blink with a speed control; series setting checks; markers
       rescale with binning and stay in sync with the Stars panel; plots fill on first show; zoom kept; Save series
       asks; scintillation follows the comps in use; every flat's angle checked; saturation on pre-calibrated
       frames; one number per save; period alias and leave-one-night-out checks; edge warning; one star under two
       catalog names; save a highlighted night, with duplicate-report warnings.
2.2.2  Output folder starts empty; pop-ups fit their contents; ASCII CSVs and reports; segment wording;
       scintillation in the error bars; more spares in thin fields; one-night comp health with the flip marked;
       Discovery cautions for near-saturated stars and changes that start at a flip.
2.2.1  Labeling follows the header plate solution; wrong-field check and Clear target; comps filled after Label
       chart; color-aware comp suggestions kept as spares; image legend and Show labels; meridian-flip-aware rotator
       check; XISF and PixInsight-calibrated frames; quiet saves to the output folder; filter-wheel filters for
       monochrome cameras; inconclusive transit verdict; Variable View / Transit View; Discovery near-misses,
       saturated-star marking, star limit setting, and flip alignment in the scan.
2.2.0  Output folder, clear buttons, no Debayer step, wheel zoom, header plate solutions, dark-scaling and rotator
       warnings, comp guidance; Transits: automatic fit, stale-fit clearing, depth and step-at-gap checks in the
       verdict, gap wording, most precise ephemeris, error-bar check, page fits the screen; Discovery: target-free
       Photometry page with auto-solve, catalog zero point, watch and exclude; Variables: sexagesimal display,
       star-name spelling, grayed period panels on short single nights.
2.1.8  Tonight's transits: every known transiting planet observable whole on a night (dark, altitude,
       baseline, V range, depth, Moon, meridian, and an After / End by window); double-click to use it. Same search
       on the Swarthmore Transit Finder with one button.
2.1.7  Field solving: Label chart works without a target, from the FITS header pointing (or a typed field
       center), by matching star triangles; it also rescues a failed target-anchored match. Saturated stars are kept
       out of field-scan candidates. Candidate marks can be cleared; stale variable-check text clears with new folders.
2.1.6  Transit verdict (no transit measured: flat line about as good, ΔBIC < 10, or Tc unpinned), grayed
       numbers and an export guard; resizable results panel, EXOTIC column only with a report; aperture check before
       a photometry run.
2.1.5  Label chart: match tolerance about 3" of sky at any plate scale, and when the target marker is on a
       neighbor, the stars near the click are tried as the target (the marker moves to the one that locks).
2.1.4  MicroObservatory frames: one question sets the telescope's site, optics (560 mm), and camera on the
       Input page; your own setup comes back when you scan your own lights.
2.1.3  MicroObservatory: Label chart uses the telescope's own plate scale (no superpixel for monochrome
       frames), and the header's west-positive longitude is read correctly.
2.1.2  Monochrome cameras (Bayer pattern MONO) and MicroObservatory frames: local-time DATE-OBS with a UTC
       offset, no debayer, 12-bit saturation, the telescope's site offered for airmass and BJD.
2.1.1  Planet lookup fixed (the Archive rejected two columns), and survey names in any spelling (Wasp-12 b).
2.1    Transits: planet lookup, transit fit with MCMC and red noise, EXOTIC report comparison, planner, NEB
       check, ExoFOP package, AAVSO exoplanet report.
2.0.1  Single variable marks and Show variables, comp vetting by position, Add a star, aperture test with
       uncertainties, fitted table columns, period-edge caution, mode landing page, known variables in a scan.
2.0    Three modes (Variables, Transits preview, Discovery), comp panel with VSX/SIMBAD vetting, watch stars,
       aperture suggestion, tabular Output summary, icon and shortcuts.
1.8.1  Clear a marked star, hover on the Photometry image, Comp health second pass and star positions.
1.8    Spare comps and Use comps, flip-only line-up, binned period search, hover values, weighted color fit,
       catalog band report, cancel, series safety, star positions in the CSV, renamed SHOBS-P.
1.7    Bayer-preserving binning (fixes mixed colors), live log and progress bar, scatter per night, color
       calibration from field stars.
1.6    Binning by night, mark periods, comp health, export with HJD/BJD, add series file, night notes, master and
       mislabeled-frame handling (1.6.1).
1.5    Pre-calibrated frame warning, cloud flag, time axis, color from channels, field scan, credits page.
1.4.x  Remove night; same-star guard; different-stars warning; grouped Input page; button rows always visible;
       alignment that handles rotation, diffraction spikes, and meridian flips; raw-frame saturation check;
       meridian-flip segments; Gaia fallback through VizieR; catalog choice for chart labeling.
1.1-1.3 First working release: AAVSO report columns fixed, NaN flat fixed, VSX lookup fixed, check-star zero point
       fixed, chart labeling, frame alignment, normal-size window.

CREDITS AND SOURCES
-------------------
Quoted sentences are the acknowledgements each source asks for. Please include them when you publish results.

SOFTWARE

Astropy
  Used for: FITS input, time and Julian Dates, coordinates and airmass, units, sigma clipping, Lomb-Scargle.
  "This work made use of Astropy: a community-developed core Python package and an ecosystem of tools and resources for astronomy." Astropy Collaboration 2013, A&A 558, A33; 2018, AJ 156, 123; 2022, ApJ 935, 167.
  https://www.astropy.org

photutils
  Used for: Aperture photometry, sky annuli, centroids, FWHM and elongation.
  Bradley, L. et al., photutils: an Astropy package for detection and photometry of astronomical sources. Zenodo, doi:10.5281/zenodo.596036.
  https://photutils.readthedocs.io

ccdproc
  Used for: Bias, dark, and flat calibration.
  Craig, M. et al., ccdproc: CCD data reduction software. Zenodo, doi:10.5281/zenodo.1069648.
  https://ccdproc.readthedocs.io

NumPy
  Used for: Array math throughout.
  Harris, C. R. et al. 2020, Nature 585, 357.
  https://numpy.org

SciPy
  Used for: Star detection filters.
  Virtanen, P. et al. 2020, Nature Methods 17, 261.
  https://scipy.org

Matplotlib
  Used for: All plots and image displays.
  Hunter, J. D. 2007, Computing in Science & Engineering 9, 90.
  https://matplotlib.org

CATALOGS AND SERVICES

Gaia DR3 (ESA)
  Used for: Comparison stars, positions, proper motions, Johnson V/B/R synthetic photometry, field stars for color calibration.
  "This work has made use of data from the European Space Agency (ESA) mission Gaia, processed by the Gaia Data Processing and Analysis Consortium (DPAC). Funding for the DPAC has been provided by national institutions, in particular the institutions participating in the Gaia Multilateral Agreement." Gaia Collaboration, Prusti et al. 2016, A&A 595, A1; Gaia Collaboration, Vallenari et al. 2023, A&A 674, A1; Gaia Collaboration, Montegriffo et al. 2023, A&A 674, A33 (synthetic photometry).
  https://www.cosmos.esa.int/gaia

APASS (AAVSO)
  Used for: Comparison stars, Johnson B and V and Sloan g', r', i' (2.2.17), field stars for B-V calibration.
  "This research was made possible through the use of the AAVSO Photometric All-Sky Survey (APASS), funded by the Robert Martin Ayers Sciences Fund and NSF AST-1412587." Henden, A. A. et al. 2016, VizieR II/336.
  https://www.aavso.org/apass

Tycho-2
  Used for: Bright comparison stars.
  Høg, E. et al. 2000, A&A 355, L27.
  https://cdsarc.cds.unistra.fr/viz-bin/cat/I/259

AAVSO VSX
  Used for: Target lookup, catalog periods, and the known-variable check of comparison stars, spares, watch stars, and field scans.
  Watson, C. L., Henden, A. A. & Price, A. 2006, Society for Astronomical Sciences Annual Symposium 25, 47.
  https://vsx.aavso.org

AAVSO Variable Star Plotter
  Used for: AAVSO comparison-star sequences and chart IDs.
  American Association of Variable Star Observers.
  https://app.aavso.org/vsp/

SIMBAD (CDS)
  Used for: Target coordinates and proper motion; known and suspected variables (object types) used to vet comparison stars, spares, and field scans (TAP service); name lookup for Add a star (watch stars).
  "This research has made use of the SIMBAD database, CDS, Strasbourg Astronomical Observatory, France." Wenger, M. et al. 2000, A&AS 143, 9.
  https://simbad.cds.unistra.fr

NASA Exoplanet Archive
  Used for: Planet lookup in Transits mode: period, T0, duration, depth, Rp/R*, a/R*, impact parameter, host star (Planetary Systems Composite table, TAP service).
  "This research has made use of the NASA Exoplanet Archive, which is operated by the California Institute of Technology, under contract with the National Aeronautics and Space Administration under the Exoplanet Exploration Program." Akeson, R. L. et al. 2013, PASP 125, 989.
  https://exoplanetarchive.ipac.caltech.edu

ExoFOP (TESS)
  Used for: Lookup of TESS Objects of Interest not yet in the Exoplanet Archive; the ExoFOP package is laid out for its time-series uploads.
  "This research has made use of the Exoplanet Follow-up Observation Program (ExoFOP; DOI: 10.26134/ExoFOP5) website, which is operated by the California Institute of Technology, under contract with the National Aeronautics and Space Administration under the Exoplanet Exploration Program."
  https://exofop.ipac.caltech.edu/tess/

VizieR (CDS)
  Used for: Access to APASS, Tycho-2, Gaia DR3, and VSX.
  "This research has made use of the VizieR catalogue access tool, CDS, Strasbourg Astronomical Observatory, France (DOI : 10.26093/cds/vizier)." Ochsenbein, F. et al. 2000, A&AS 143, 23.
  https://vizier.cds.unistra.fr

METHODS

Lomb-Scargle periodogram
  Used for: Period search.
  Lomb, N. R. 1976, Ap&SS 39, 447; Scargle, J. D. 1982, ApJ 263, 835; VanderPlas, J. T. 2018, ApJS 236, 16.

Gaia G, BP-RP to Johnson V
  Used for: V for Gaia stars when the ESA archive is unavailable.
  Riello, M. et al. 2021, A&A 649, A3.

Gaia G, BP-RP to SDSS g, r, i, z
  Used for: Sloan magnitudes for Gaia stars without synthetic SDSS photometry (no value outside each relation's color range).
  Gaia DR3 documentation, section 5.5.1 (Carrasco, J. M. & Bellazzini, M.), Tables 5.8 and 5.10; Riello, M. et al. 2021, A&A 649, A3.
  https://gea.esac.esa.int/archive/documentation/GDR3/Data_processing/chap_cu5pho/cu5pho_sec_photSystem/cu5pho_ssec_photRelations.html

Gaia DR3 synthetic SDSS photometry
  Used for: Sloan magnitudes of Gaia stars (Gaia Synthetic Photometry Catalogue).
  Gaia Collaboration, Montegriffo, P. et al. 2023, A&A 674, A33.

SDSS to primed Sloan system
  Used for: Puts SDSS-system magnitudes on the primed g', r', i', z' system of APASS and AAVSO sequences.
  Tucker, D. L. et al. 2006, Astron. Nachr. 327, 821.

Sloan limb darkening
  Used for: Quadratic limb-darkening coefficients for transit fits in Sloan filters.
  Claret, A. 2004, A&A 428, 1001 (VizieR J/A+A/428/1001, table 4).

Tycho BT, VT to Johnson B, V
  Used for: Johnson magnitudes for Tycho-2 stars.
  ESA 1997, The Hipparcos and Tycho Catalogues, ESA SP-1200.

HJD and BJD_TDB
  Used for: Heliocentric and barycentric times in exports (computed with Astropy).
  Eastman, J., Siverd, R. & Gaudi, B. S. 2010, PASP 122, 935.

B-V to temperature
  Used for: Approximate temperature from color.
  Ballesteros, F. J. 2012, EPL 97, 34008.

Color transformation
  Used for: Color terms that put the OSC channel colors on the Johnson B-V and V-R scales, fitted to field stars with catalog colors.
  Henden, A. A. & Kaitchuck, R. H. 1982, Astronomical Photometry (Van Nostrand Reinhold).

Luminance weights
  Used for: Clear (CV) channel from an OSC frame.
  ITU-R Recommendation BT.601.

Transit light curve
  Used for: Transit model: the exact formula for a planet crossing a star with quadratic limb darkening (any geometry, grazing included), written for SHOBS-P; its elliptic integrals by Bulirsch's method.
  Mandel, K. & Agol, E. 2002, ApJ 580, L171; Bulirsch, R. 1969, Numer. Math. 13, 305; Seager, S. & Mallen-Ornelas, G. 2003, ApJ 585, 1038 (durations).

Limb-darkening parametrization
  Used for: q1, q2 sampling that keeps the stellar profile physical; broad priors near V-band values for the star's temperature.
  Kipping, D. M. 2013, MNRAS 435, 2152; Claret, A. 2000, A&A 363, 1081.

MCMC sampler
  Used for: Affine-invariant ensemble sampler (stretch move), written for SHOBS-P, for every transit fit.
  Goodman, J. & Weare, J. 2010, Comm. App. Math. Comp. Sci. 5, 65; Foreman-Mackey, D. et al. 2013, PASP 125, 306.

Red noise (time-averaging beta)
  Used for: Transit error bars scaled for correlated noise.
  Pont, F., Zucker, S. & Queloz, D. 2006, MNRAS 373, 231; Winn, J. N. et al. 2008, ApJ 683, 1076.

Sun position
  Used for: Approximate BJD_TDB of a report's times when the report has no site (low-precision formulae).
  U.S. Naval Observatory & HM Nautical Almanac Office, The Astronomical Almanac (low-precision formulae).

EXOTIC and Exoplanet Watch
  Used for: SHOBS-P reads EXOTIC's AAVSO exoplanet reports to compare fits, and writes the same report format (and uses its filter names, e.g. SI for Sloan i'). No EXOTIC code is used.
  Zellem, R. T. et al. 2020, PASP 132, 054401. EXOTIC is developed by Exoplanet Watch, a citizen science project managed by NASA's Jet Propulsion Laboratory.
  https://exoplanets.nasa.gov/exoplanet-watch/

FITS World Coordinate System
  Used for: Plate solutions written in the FITS header (TAN projection), used to place catalog stars without a target.
  Greisen, E. W. & Calabretta, M. R. 2002, A&A 395, 1061; Calabretta, M. R. & Greisen, E. W. 2002, A&A 395, 1077.
  https://fits.gsfc.nasa.gov/fits_wcs.html

SIP distortion convention
  Used for: Optical distortion terms in header plate solutions.
  Shupe, D. L. et al. 2005, ASP Conf. Ser. 347, 491.

Scintillation noise
  Used for: The atmospheric twinkling term added to each point's error bar (2.2.2), from the telescope aperture, airmass, exposure time and site elevation.
  Young, A. T. 1967, AJ 72, 747; Osborn, J. et al. 2015, MNRAS 452, 1707 (modified Young approximation).

CCD equation
  Used for: Each point's photon and sky noise in electrons (camera gain EGAIN, binning, debayer and flat accounted for), including the sky-level error term.
  Merline, W. J. & Howell, S. B. 1995, Experimental Astronomy 6, 163.

False-alarm probability
  Used for: Periodogram FAP; for long periods a night-counting check (permutation test on the nightly means) so a few nights cannot look significant.
  Baluev, R. V. 2008, MNRAS 385, 1279.

Bootstrap resampling
  Used for: Uncertainties and the 'clear winner' test in the aperture test (frames resampled with replacement, the same frames for every aperture).
  Efron, B. 1979, Annals of Statistics 7, 1.

Kwee-van Woerden method
  Used for: Times of maximum and minimum (Variables Output, Time of max/min…): the branches folded about trial times, with its error estimate; checked against a local polynomial with bootstrap errors and a Fourier series at the catalog period, and O−C against VSX elements.
  Kwee, K. K. & van Woerden, H. 1956, Bull. Astron. Inst. Netherlands 12, 327.

Asinh stretch
  Used for: Display stretch on the Blink and Photometry images (asinh option; display only).
  Lupton, R. H., Gunn, J. E. & Szalay, A. S. 1999, AJ 118, 1406.

Median absolute deviation
  Used for: Robust scatter of light curves in the aperture test, comp health, and field scans.
  Hampel, F. R. 1974, JASA 69, 383; Rousseeuw, P. J. & Croux, C. 1993, JASA 88, 1273.

AAVSO Extended File Format
  Used for: Variable-star report files.
  American Association of Variable Star Observers.
  https://www.aavso.org/aavso-extended-file-format
