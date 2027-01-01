# 8. Photometry page basics

The Photometry page is where you choose which stars to measure and then measure them on every frame. This chapter
covers what works the same in every mode: the automatic solve, the image view, marking stars, apertures, and running
photometry, and stacking frames when the comparison stars are weak. Choosing good comparison stars for a variable is
in chapter 9; transits are in chapters 16 and 17; Discovery's **Scan field** is in chapter 20.

![The Photometry page, solved, with the target marked and the Comps step next](img/08-photometry-solved.jpg)

## The page at a glance

From top to bottom:

- **The tools row.** On the left, what a click on the image does: **● Target**, **● Comps (C1–C10)**, **● Check**,
  **● Watch**, and **Clear selected**. On the right: **Circles**, **Solve again** and the green **Run photometry**
  button.
- **The options row.** On the left, one line under the Target line, the aperture boxes **Aperture r**, **sky in** and
  **sky out**, the **Suggest…** button, **raw sat ADU**, **linear ADU**, and **Also measure R and B (color index;
  slower)**. On the right, the **View** box. Under the aperture boxes, beside the View box, these lines appear only
  when they have something to say (when the window is narrow and the View box moves to a line of its own, they go on
  that line, left of the View box, if they fit there):
  - **The Stack row** (after the first run only): a suggestion line, then **Stack N** [box] **frames   Precision
    goal** [box] **ppt per point (optional)**, the **Stack** button and the small **Points** box (see "Stacking when
    comps are weak" below).
  - **The "Measured with" line**: after a run, a gray line says what the photometry was measured with (see
    "Apertures" below).
  - An orange line when the run skipped frames or left a comp out of some frames (see "Comps near the frame edge"
    below).
- **The step strip**: what is done and what to do next.
- **The image** on the left, with its legend in a column at its left, and the **Stars** and **Watch stars** panels on the right.
- **The run row**: a gray line with the last run's summary (for example "Photometry done in 1:52. 38 points."),
  **Cancel run**, and **Show log** / **Hide log**. The log is hidden at first (from 2.4.0); **Show log** puts it
  under this row, and your choice is remembered. The summary goes once it no longer describes the page (from 2.4.0):
  you marked, moved or cleared a star, changed the aperture, or the comp survey started. While a run is going, its progress is on the busy bar at the bottom
  of the window (chapter 3).
- **Back** and **Next: Output** at the bottom.

In Discovery mode the page is called **Photometry: field scan**, the left of the tools row reads **Click a star to**
**● Watch it** / **✕ Exclude it**, and **Scan field** replaces **Run photometry**.

## The image solves itself

You don't need to press anything to solve the image. As soon as the page opens with a freshly calibrated image,
SHOBS-P:

1. works out where the frame points: from the plate solution in the FITS header if there is one, otherwise from the
   target's RA and Dec on the Input page (or the header's pointing), and matches the star pattern;
2. asks every catalog at once (the AAVSO comparison-star sequence, Gaia, APASS and Tycho-2) and merges them into
   one list of stars;
3. checks the field against VSX and SIMBAD for known and suspected variables;
4. places the **Target** marker on your target, if the Input page gives its position.

### Which Gaia release (from 2.4.0)

Gaia Data Release 4 (DR4) came out on 2 December 2026. From 2.4.0 SHOBS-P asks **Gaia DR4** for new work, and
keeps **Gaia DR3** where your earlier work used it:

- **New work** (no series open, after **Close series** or **New reduction**) uses Gaia DR4. Its stars are named *Gaia DR4 …*, and their positions are moved
  for proper motion from DR4's own epoch (2017.5; DR3's is 2016.0).
- **A series keeps its release.** A series made before 2.4.0 was made with DR3, so opening it switches the catalogs
  to DR3, and the Log says so (*Gaia DR3 is used for catalog magnitudes from now on (HD219134.cvseries was made
  with it); new work uses Gaia DR4.*). Its comparison magnitudes stay as they were. **Close series** or **New reduction**
  goes back to DR4. A night run for another star while a DR3 series is open starts a new series that is DR3 too
  (tonight was solved with DR3), and the Log says so; to have it DR4, Close series first, then solve and run.
- **Faint stars still come from DR3.** Below about G 17 SHOBS-P asks the VizieR copy of Gaia, which has no DR4 yet;
  those stars stay *Gaia DR3 …*, and their magnitudes are credited to DR3 (in the star's source line, the settings
  file and a report's notes), never to DR4. A DR3 star at the place of a DR4 star (within 1″) is the same star, and
  the DR4 entry is kept. (DR4 numbers its stars afresh, so the two releases are matched by position, never by
  number.) The circles of both are drawn when the **Circles** box says Gaia, and the legend names both
  (*Gaia DR4 + DR3 star*).
- **When the Gaia archive refuses the DR4 query** (it answers, but not for DR4), its DR3 is asked at once, so the
  night still has Gaia's B, V and R.
- **When the ESA archive is busy or does not answer,** SHOBS-P first asks a copy of Gaia DR4 kept at ARI Heidelberg
  (one of ESA's partner data centers), so the night stays DR4. That copy has no synthetic photometry, so every V is
  worked out from G and BP−RP (as the DR3 fallback's always was), and it has no G spreads, so a star DR4 flags
  variable without a named class only fills in. The catalog line in the Log says so (*… (the ESA Gaia archive did not
  answer: Gaia DR4 from the ARI Heidelberg mirror, V from G and BP−RP for every star; the archive is asked again at the
  next solve)*). Such an answer is never kept, so the next solve asks ESA again, unless the archive is being left
  alone after it was busy or did not answer in time (see below); then the next solves go to the mirror at once.
- **When the ESA archive is slow** (2.4.0; on 15 Dec 2026 it took 32–106 s for a 28′ field), the solve does not wait
  past its usual deadline: it goes on with Gaia DR3 from VizieR for now, and the catalog timing line says so
  (*Gaia DR3 used for now in place of Gaia DR4 (… stars, after … s) (Gaia DR4 has not answered yet after … s (the ESA
  archive is slow); its stars are put to use by themselves when they come)*). The archive is still asked, in the
  background, for up to 2½ minutes. When it answers, its stars are kept for the field and the image is solved again
  by itself from that saved copy, with nothing to press and nothing asked twice; the Log says how many stars came with
  Gaia's own V (*Gaia DR4 (the ESA archive) answered after the solve, 52 s after it was asked: 1,232 stars, 966 of them
  with Gaia's own V. Kept for this field; they are put to use now, by themselves.*). From then on the field's DR4 stars
  come from the saved copy, so later solves do not wait at all. While one such ask is out, a solve of the same field
  does not ask again: it takes that ask's stars when they come (*… still answering an earlier ask for this field …*).
  If the archive still does not answer, Gaia stays DR3 for now and the archive is left alone like a busy one (below);
  the image is solved again by itself when it may be asked. (An image is solved again by itself at most three times
  for catalogs that did not answer, these solves after a hold included; then at the next solve.)
- **When neither answers** (the archive refused, is held, or did not answer even in the background), the night uses DR3 instead, and the catalog timing line in the Log says so
  (*Gaia DR3 used tonight in place of Gaia DR4 (7,174 stars, after 25.6 s) (Gaia DR4 did not answer (…))*; the seconds are the wait for the archive). Such an answer is not kept as the field's DR4 stars. An archive that did not answer in time is left alone like a busy one (below), so the next solves do not wait for it again.
  When the archive says it is **busy** (too many requests, as on DR4's release day), it is left alone for 5
  minutes (30 when it is busy again within 2 hours), and from 2.4.0 the same holds when it did not answer in time:
  every solve in that time asks the ARI Heidelberg mirror at once (DR4), else takes DR3 from VizieR, instead of
  waiting on the archive again, and the image is solved again by itself when the archive may be asked.
- DR4's V comes from its synthetic Johnson-Cousins photometry where DR4 has it; for fainter stars it is worked out
  from G and BP−RP with the DR3 relation, and the star's source line says *(V from G, DR3 relation)*. A synthetic V
  comes before APASS, a V worked out from G after it (see *Which magnitude a star gets*, below).
- Gaia marks each synthetic magnitude as inside or outside the color and brightness range it validated. A magnitude
  outside it is still used, and the star's source line says *outside Gaia's validated range*.
- DR4 left out synthetic B for many blue stars (BP−RP under 0.5; a known DR4 issue). Such a star takes its B from
  its own Gaia DR3 entry, and its B is named *Gaia DR3*. On a test field this was 2 stars in 736.
- Gaia DR4 calls some stars' G photometry unreliable. Such a star is never a suggested comp or check (chapter 27).
- Gaia DR4 lists some single stars twice, a few hundredths of an arcsecond apart. Two entries that close, of nearly
  the same brightness, are counted as one star, not added up as a pair.

- **When the release changes with a solved image on the page,** its stars come off at once, so a click never puts
  one release's star into a series made with the other. Opening a series has that image solved again when you next open
  the Photometry page (*Series loaded. The image on the Photometry page is still the last frames' …*), or leaves it alone when it is another field. Close series
  and New reduction solve it again by themselves; the Log says *Solving again by itself: the stars on the image came
  from the other Gaia release (Gaia DR4 now).* **Add series file…** warns when the file was made with the other
  release; with no series open yet, the file's release becomes the series'.

Which release a night used is kept with the night in the series, and both settings files say it (*Gaia release
(this series): DR4*, or *(new work)* with no series open, and per night *Gaia release: DR4*). A DR4 night's
release is DR4 even when some of its comps are faint DR3 stars; their magnitudes say *Gaia DR3* where they are
listed.

While it works, the busy bar at the bottom of the window (chapter 3) says what the solve is doing. It starts with,
for example, **Solving: fetching AAVSO, Gaia, APASS and Tycho stars (…′ field, V band)…**, then ticks off each catalog
as it answers: **Solving: fetching catalogs: AAVSO ✓ APASS ✓ Tycho ✓ Gaia…**. When Gaia DR4 was asked and Gaia DR3 answered instead, Gaia shows **→ DR3** there, not a tick. After **Load series** on an image that was already solved (on any page, the Output page too), the same bar reads **Placing the series' stars (the image is solved again): fetching catalogs: …**. On a hard field you may also see
**Solving: only N stars on this frame, stacking M frames to find more…**, **Solving: no lock at the target marker,
trying N nearby stars as the target…** or **Solving the field from star patterns…**. You can start marking stars once
the AAVSO sequence and APASS are in; Gaia's faint stars finish in the background.

The first label of the step strip shows how it went: **1 Solving…**, **✓ 1 Solved** or **1 Not solved**.

When solved, the title over the image reads, for example, "Solved · AAVSO chart X12345ABC 43/60 matched rotation
12.3° …", and a small yellow **N** and **E** compass appears in a corner. Before a solve, the corner says
**N/E: orientation unknown until the image is solved**.

**Solve again** repeats the solve, for example after a catalog did not answer, or after you corrected the focal
length. It is grayed until the frames are calibrated, and while a job runs (2.4.0; hover over it to see why).

**When only two catalog stars line up.** On a sparse field (a small frame, or a short exposure) the catalogs may have
only two stars on the frame, and two stars can line up by chance. SHOBS-P then asks, on every solve (also the one that
runs by itself when the page opens): *"The catalogs have only 2 stars here, and both lined up … Are they on real
stars?"* Look at the circles. **On real stars: keep the solve** keeps it; **Not sure: discard it** (the default) drops
the solve and any markers it placed, so nothing is measured at the wrong spots. Then **Solve again**, or click the
stars and type their magnitudes.

**When the header's plate solution disagrees with the Target marker.** If the FITS header carries a plate solution
and it puts your target well away from the Target marker, SHOBS-P asks **Move the Target marker to where the plate
solution puts …?** **Keep it where it is** is the default; **Move it there** moves the marker.

**When the AAVSO sequence is slow.** The AAVSO chart server (VSP, at apps.aavso.org) sometimes answers late or not at
all. SHOBS-P does not hold up the solve for it: it asks again in the background a few times, and the log says exactly
what happened, for example "AAVSO sequence did not answer (503 from apps.aavso.org); asking again in the background
(…)". If it answers later, SHOBS-P uses it by itself: the log says *"AAVSO sequence answered after the solve, …:
… sequence stars; they are put to use now, by themselves."* and the frame is solved again with them (nothing is asked
twice). You do not need to press anything.

**When the target is not on the first frame.** Sometimes the first frames miss the target, for example while the
telescope was still settling. If the plate solution puts the target off the first frame, SHOBS-P looks at the next
frames (up to 10) for the first one that holds it, without solving each one (the busy bar says, for example,
**Looking for SZ Lyn on the next frames… 3 of 10**). That frame becomes the reference: the
image is solved again and the Target marker placed. The log says, for example, "Target: SZ Lyn is on frame 6 (…), not
on frames 1–5. Frame 6 is the reference now; the run skips the 5 frames without SZ Lyn and lists every frame that
misses it." If it cannot find the target, the log says to reject the frames without it in Blink and calibrate again.

> **Tip:** A solve needs only a rough idea of where the frame points: the target's name looked up on the Input page
> is enough. Frames without a plate solution or RA/Dec in their headers are fine.

### When the image is not solved

The automatic solve stays quiet when it fails: the step strip shows **1 Not solved** and the log says why. Press
**Solve again** to see the full explanation in a window. The usual causes:

| What you see | What to do |
|---|---|
| **Solve needs to know roughly where the frame is: …** | Your headers give no position and the Input page has no RA/Dec. Type the target's name on the Input page and press Enter (or, in Discovery, the field center), then **Solve again**. |
| **Not solved: the star catalogs did not answer.** with *"Gaia DR4 (HTTP 503) and APASS DR9 (no stars came back) did not answer: a catalog service outage …"* | A catalog server is down (not your settings). **Solve again** in a few minutes. Meanwhile you can mark stars and type comp and check magnitudes by hand. |
| **Not solved: the catalog stars did not lock onto this frame.** (an error box; the numbers are at its end) | Usually wrong optics. Check **Focal length (mm)**, **Pixel size (µm)** and **Binning** on the Input page; the window shows the plate scale it used. Also check that the **Target** marker is on your star. If the optics are right and no target is marked, click your target on the image (**Target**), then **Solve again**: a marked target needs fewer matching stars. |
| "Only N stars were found on this frame" (in the same window) | Very short exposures or a small telescope. Mark the stars by hand and type their names and magnitudes. |
| **Not solved: the catalog request failed.** | The internet or a catalog server was down. **Solve again** later. |

You can still mark stars on an image that is not solved; their names and magnitudes fill in as soon as a solve
succeeds. Or type the magnitudes yourself.

### The Circles box

Every catalog is always used. The **Circles** box only chooses whose circles are drawn on the image: **AAVSO
sequence**, **Gaia DR4** (or **Gaia DR3** for a series made with it), **APASS DR9** or **Tycho-2**. Where a field has no AAVSO sequence (most exoplanet hosts), SHOBS-P draws another
catalog's circles instead, and the legend says so.

## The image view

### Zoom and pan

- **Mouse wheel** over the image zooms in and out around the pointer.
- **Drag** with the left mouse button to pan.
- In the **View** box: **−** and **+** zoom around the middle of the view, and **Fit** shows the whole frame.

Zoom and pan stay as they are while you mark stars or change the display. Only a new image (a new calibration, binning
or channel) goes back to the whole frame.

On a trackpad without a wheel, use **−**, **+** and **Fit**, or pop the image out.

### Pop out the image

Press **Pop out** in the **View** box to put the image in its own window, which you can make as large as you like or
move to a second monitor. The window has the same **● Target**, **● Comps (C1–C10)**, **● Check**, **● Watch** and
**Clear selected** controls, and **Zoom**, **−**, **+**, **Fit** and **Go back**. The **+** and **−** keys also zoom
there.

**Small image?** On a small frame (MicroObservatory's, for example), or with Windows display scaling at 125 % or 150 %,
the image area can get short and wide. SHOBS-P then gives the image room first: the log under it, when it is shown,
shrinks (down to 3 lines). If the image is still small, press **Pop out** in the View box, or **Hide log**. (Up to 2.3.1 a line under
the image said so; from 2.3.2 that line is gone, so the image gets its height.)

While the image is out, the page shows **Image is in its own window (Bring back in the View box).** and the **Pop out**
button reads **Bring back**. The image comes back when you press **Go back** or **Bring back**, close the window,
start a run, switch modes or leave the Photometry page. SHOBS-P remembers where you put the window.

![The popped-out image window on its own](img/08-popout-window.jpg)

### What you can show

The **View** box has four switches:

- **Show variables (red ○ ×)**: known and suspected variables from VSX and SIMBAD. A red circle is a catalog star
  that is a variable; a red × is a variable with no catalog circle.
- **Show apertures**: the measuring circle and sky ring around each marked star.
- **Show catalog stars**: the catalog circles.
- **Show labels**: the labels next to circles, and the compass.

(Discovery adds **Suspects only**; see chapter 20.)

Under the switches are the same **Stretch**, **black**, **white** and **Reset** controls as on the Blink page
(chapter 6). They change only the display.

### What the marks mean

The legend at the left of the image (one entry per line) lists only the marks drawn right now. The most common:

| Mark | Meaning |
|---|---|
| Orange **+** with **T** | the target |
| Green **+** with **C1**, **C2** … | comparison stars |
| Blue **+** with **K** | the check star |
| Solid, dashed and dotted rings around a marked star | the aperture, and the inner and outer edges of the sky ring |
| Thin dashed cyan ring with a number | an AAVSO sequence star; the number is its V magnitude without the decimal point (91 = V 9.1) |
| Yellow circle | a star of the catalog chosen in **Circles** |
| Thick green ring with **S1**, **S2** … | a suggested comparison star |
| Thick blue ring with **CK** (2.4.0) | the suggested check star |
| Small light-blue diamond | a spare comparison star SHOBS-P picked |
| Cyan diamond with **W** | a watch star |
| Orange shaded band along the frame's edges (Variables and Transits, from 2.4.0) | where a comparison or check star would be left out of the night: its sky ring runs past the frame edge on some frame. It follows the night's drift once Calibrate has read it (wider on the side the field drifts toward) and the **sky out** box. Before the drift is known, an orange dashed line also marks the advised margin, 3 × the sky-out radius in from the edge. Pick comps inside it and the edge notes below never come up. |

Hold the pointer over any star to see a small box with its name, catalog magnitudes, color and pixel position, and
a warning if it is a known variable.

Suggested comps and AAVSO sequence stars are easy to mix up on a busy field: the legend names both, the suggested comp
as a thick solid ring labeled S1, S2 … and the sequence star as a thin dashed ring labeled with its V (91 = V 9.1).
(Before 2.3.5 a second, smaller key on the image itself repeated these two entries.)

## The step strip

The step strip under the options row shows your progress: **1 Solve → 2 Target → 3 Comps → 4 Check → Run**
(Discovery: **1 Solve → 2 Scan field**). Done steps get a ✓. The line under it says what to do now, for example
**Solved. Pick Target and click the target star.** and finally **Ready: Run photometry.** While **Run photometry**
(in Discovery, **Scan field**) is grayed, the line says why instead, for example **Not ready: The masters were built
at bin 1: Calibrate again (or set Binning back to 1).** (from 2.4.0; it changes as soon as you fix it).

**Hide tips** hides the strip once you know your way around; **Show tips** brings it back. SHOBS-P remembers your
choice.

## Mark the stars

You mark stars by choosing what a click means (**● Target**, **● Comps (C1–C10)**, **● Check** or **● Watch**), then
clicking the star on the image.

![The Stars panel on a loaded series: target, two comparison stars and the check star placed after the solve, magnitudes kept as loaded](img/08-stars-panel.png)

### The target

If the Input page knows your target's position, SHOBS-P puts the **Target** marker on it after the solve, and the log
says "Target: marker placed on … Click with Target to move it if it is not your star." Check it is the right star.

In Variables and Transits mode, the click choice then moves on to **● Comps (C1–C10)** by itself, and the log adds
"Next: click the comparison stars (Comps is picked)." If you already picked a choice yourself on this image, SHOBS-P
leaves it alone.

To place or move it by hand: choose **● Target** and click the star.

The target's name in the **Stars** panel is the **Star ID** from the Input page. Clicking does not change it.

### Comparison stars and the check star

1. Choose **● Comps (C1–C10)** and click a comparison star. It becomes **Comp 1** (C1 on the image). Click more stars
   to add Comp 2, Comp 3 and so on, up to ten.
2. Choose **● Check** and click a check star: a steady star that is not one of the comps. It tests whether the comps
   are behaving.

Each click snaps the marker onto the star nearest to where you clicked. For comps and the check star, SHOBS-P also
finds the star from a little further out, so a click that is a few pixels off still lands on the star's center. The
status line says, for example, " Centered on the star (2.3 px from the click)." If there is no star there, it says
" No star found right at the click; the marker is where you clicked." Watch for that one.

**How names and magnitudes fill in.** On a solved image, clicking a comp or the check star fills its row in the
**Stars** panel: the star's name and its catalog magnitude in the band you are
measuring (the column header says which, for example **V magnitude**). AAVSO sequence magnitudes are used first, then
Gaia's synthetic photometry (Gaia DR4, then DR3), then APASS, then Gaia's V worked out from G and BP−RP, then Tycho-2
(see *Which magnitude a star gets*, below).

**Which magnitude a star gets (from 2.4.0).** The order goes by where each magnitude came from, not only by the
catalog:

1. **The AAVSO comparison-star sequence**: vetted values, and what AAVSO's reports expect.
2. **Gaia's synthetic photometry** (Johnson-Cousins B, V, R, I worked out from Gaia's own spectra; DR4 first, then
   DR3). Gaia DR4's catalog of it starts at G 10, so on a DR4 night a star brighter than G 10 gets DR3's synthetic
   B, V, R, I instead, as Gaia's own paper advises (Bellazzini et al. 2026); its source is named *Gaia DR3* and its
   line says *(Johnson from Gaia DR3 GSPC)*. DR3's answer is kept, so later solves use it too. A star fainter than
   G 10 that DR4 left out on purpose (its quality checks: variable, a close neighbor, too few measures) is not given
   DR3's value, which for such stars is often blended with the neighbor's light: it takes the places below.
3. **APASS DR9**: real Johnson B and V, but uneven from field to field, poorer for faint stars and in crowded fields,
   and it saturates brighter than about V 10.
4. **Gaia's V worked out from G and BP−RP**: for stars Gaia has no spectra for (mostly the fainter ones), and on a
   night when the ESA Gaia archive does not answer (its mirror and the VizieR copy have no synthetic photometry), so a
   new comp may take APASS's V on such a night and Gaia's on the next. The star's source line says *(V from G …)*.
   A star whose G photometry Gaia DR4 calls unreliable takes this place too.
5. **Tycho-2**, converted to Johnson.

Checked against 579 Landolt standard stars, Gaia DR3's synthetic V was off by about 0.008 mag (typical scatter) at G
10–14, against 0.016–0.019 for APASS, and it stayed good for the brightest and the reddest stars, where APASS
saturates (G 10 and brighter: Gaia 0.005, APASS 0.030 with 9 % of the stars off by more than 0.1 mag). A synthetic
magnitude Gaia marks as outside the range it validated keeps its place in this order; its source line says *outside
Gaia's validated range*. B, R and I go in the same order, and so does a star's **B−V** color (both bands from one
catalog, as before: Gaia's synthetic B and V first, then APASS's). The Sloan bands (u′g′r′i′z′) keep the order they
had: the sequence, APASS, Gaia, Tycho-2.

What this changes: a **new** comp with no sequence value, its B−V, the circle labels, the suggestions' distances in
magnitude, and the magnitudes of a Discovery field scan (they are tied to the labeled stars) may read a few hundredths
of a magnitude different from 2.3. A series keeps the magnitudes it already has for its comps. Clicking a comp or the
check of a series made with APASS values will often show *Series uses … (APASS DR9); Gaia DR4 says …* in its row
and the **Series magnitudes…** button (chapter 10): that is expected after 2.4.0; **Keep series value** keeps the
series on one zero point. The comp's B−V on such a night is tonight's (it may now be Gaia's), which can differ from
earlier nights' by a few hundredths; in a color-transformed magnitude that is well under 0.01 mag.

**The magnitudes your earlier series uses (from 2.4.0).** When you start a new series of a star you already have one for
(with another camera, say), tonight's catalogs can give a comp a slightly different magnitude than that series uses, and
the two light curves would sit a few hundredths apart. SHOBS-P looks for a series named for the star in every folder whose name ends in *Series*
beside the night folders, or one folder deeper (`HD219134\Series`, `HD219134\MM Series`, `HD219134\MC\Series`), one
and two folders above your lights' folder. Of several it takes the biggest; copies (*_prev*, *_backup*, *_BETA*) and
anything called *TEST* are left out, and so is a series in another band. When it uses another magnitude for a comp or
check you marked, that star's row says *your series HD_219134v2.3.0 uses 8.728*, and the button **Use my series'
magnitudes** appears beside **Use suggested comps**; hold the pointer over it for the list. One press puts them in the
boxes. Nothing is taken by itself, and the earlier file is not changed.

**Which name a star gets (from 2.4.0).** A star usually has several names, one per catalog. SHOBS-P shows one, always
in the same order of preference: its AAVSO identifier (AUID) or chart label when it is an AAVSO sequence star, then its
Tycho name (TYC), then its Gaia name (DR4 or DR3), then its APASS name. So the name no longer depends on which catalog answered
first that night. A star an open series already knows keeps the series' name: the series knows its stars by sky
position, and tonight's catalog name for the same star (within about 1″) is only another name for it.

**The name goes by brightness, not just by the nearest catalog position (from 2.4.0).** When the catalog star nearest
to your marker is not right under it, SHOBS-P compares how bright the star reads on the image with each nearby catalog
star's magnitude. A faint catalog star you cannot even see can therefore no longer give its name and magnitude to the
bright star beside it. The log says so, for example "Comp 1 at (420, 60): named by brightness: the star reads about V
12.6, and 000-BBB-127 is 12.65; the nearer catalog position is Gaia DR3 … (17.98, 7.5 px away), too faint to be this
star." If no catalog star near the marker fits the star's brightness, SHOBS-P takes no name and no magnitude from a
neighbor and says "… No name or magnitude was taken from it; type them, or pick another star." A catalog star right
under the marker is always taken, as before.

If the check star has no catalog name (for example when a catalog did not answer), SHOBS-P
names it by its sky position when you press **Run photometry**, the way APASS names its stars, for example
`J020351.8+464115`. The log says so, and that name goes into the series, the reports and the settings file instead
of a bare "check" (a night added to a series whose check was saved as "check" before 2.3.2 keeps the series' name). The line under each row gives one verdict for the star (from 2.4.0). A star that passes every test reads, in green,
*"✓ good comp: B−V 0.71 (APASS DR9), +0.3 mag from the target, not a known or suspected variable (VSX + SIMBAD)   V
from APASS DR9"*. A star with a problem shows **one** ⚠ with the worst reason in full, then *also:* with its other
problems in short plain words, then the plain notes and where the magnitude came from, for example *"⚠ raw peak
41,200 ADU is over the linear limit (36,000): … — pick a fainter comp.   also: only 12 px from the frame edge   B−V
0.71 (APASS DR9)   V from APASS DR9"*. When the box holds another number than the catalog's (typed by you, or the
series' own), the end reads *"V 12.340 as entered; APASS DR9 has 12.367"* (from 2.4.0). Worst first: a known variable (the line is red), over the linear limit, the
frame edge, no catalog magnitude in this band, a color far from the target's. Before 2.4.0 each problem had its own
⚠, in no order. The checks behind the verdict:

- its color (B−V) and a note if it is very red;
- how much brighter or fainter than the target it is, with a note if it is more than about 1 magnitude away;
- "not a known or suspected variable (VSX + SIMBAD)", or a red ⚠ if it is one;
- with a **linear ADU** set, a caution when the star's brightest raw pixel is over or near the linear limit, for
  example "⚠ raw peak 41,200 ADU is over the linear limit (36,000): the camera's response bends there, so this star
  reads too faint — pick a fainter comp." (for the target: "— shorter exposures or more defocus");
- for a comp or check star near the frame edge, how far in a star must be, for example "⚠ only 12 px from the frame
  edge: its sky ring (out to 22 px) needs the star at least 27 px in, with room for drift — pick a star further in".
  For the check star it also names a suggested comp ring farther in, for example "…; S2 (TYC 3089-883-1) is farther
  in and would make a good check". A star that is clear of that but still inside 3 × the sky-out radius gets a
  shorter line ("⚠ 40 px from the frame edge: stars at least 66 px in … stay clear of the edge and the weakest part
  of the flat") only while the night's drift has not been checked. Once it has (2.4.0), a star that keeps its sky
  ring on the frame all night gets no edge line at all.
- (2.4.0) for a comp or check star that is fine on this frame but **drifts toward or off the edge later in the
  night**, the frames where it happens, for example "drifts toward the frame edge later in the night: 60 px in on
  this frame, but only 32 px on frame #2; stars at least 36 px in all night (3 × the sky-out radius) stay clear of
  the edge and the weakest part of the flat" (a plain note: the sky ring stays on the frame all night, so the star
  is measured in every frame), or "⚠ drifts off the frame later in the night: it is off the frame
  edge on frames 61–84, so it is not measured there — pick a star further in". When only some of the night's frames
  were checked (big frames), the line says so: "(checked on 8 of the night's 300 lights)". See "How S1–S4 are chosen" below for how the drift is found.

**Suggested comparison stars** are drawn as thick green rings labeled **S1**, **S2** …: up to four catalog stars close
to the target in color and brightness, not variable, not near saturation or the linear limit, well inside the frame,
AAVSO sequence stars first. They are good first choices. Under the **Stars** panel, one line per suggestion says what
it is and why, for example "S1 = … V 11.20 (AAVSO sequence 112): 0.3 mag fainter than the target, B−V 0.62 (target
0.60, measured), raw peak 18,400 ADU (51% of the linear limit)", and "— now C2" once you use it. Chapter 9 says more
about choosing comps.

**Use suggested comps (2.4.0).** Under the suggestion lines, the **Use suggested comps** button marks S1–S4 as Comp 1,
Comp 2 … and the suggested check star (**CK**, below) as the Check, in one press. It only fills **empty** boxes: a
star you typed or clicked yourself is never replaced, and an S star that is already marked is skipped. The Log and
the status line list what it marked (*✔ Suggested comps marked: Comp 1 = …; Check = …*), and the pick buttons above
the image move on to **Check** (or to the next step still empty), as they move from **Target** to **Comps** after the
solve; not when you have chosen a pick button yourself on this image. The button is grayed, with the
reason when you hover over it, while the comp survey is still reading the night (busy bar), when the survey has no
comps to suggest, when the rings come from the catalogs only (the survey could not read the night: pick those by hand
if you want them), on a loaded series that already has its comps, and once everything it would load is marked.

**The suggested check star, CK (2.4.0).** The comp survey also picks the night's best **check star**: a thick ring in
the Check color (blue) labeled **CK**, with its own line under the S lines (*CK = …: steady 2.1 mmag on 37 frames,
0.4 mag fainter than the target, isolated, inside the frame edge all night, below the linear limit with room to
spare*). It is the steadiest star of the night that is not one of S1–S4, within 1 mag of the target (and within 0.3
in B−V when both colors are known), with no catalog star inside its sky ring (stars more than 3 mag fainter than it
are ignored: they add under 7 % of its light), at least two sky-ring radii from the target, its brightest raw pixel
under 75 % of the linear limit on every frame read (when a linear limit is set), inside the frame edge all night, and
not already a comp or a Watch star, and not left out by the Gaia DR4 constancy check (a star DR4 calls possibly
variable is the check only when no star it calls constant passes; the CK line then says what DR4 says). When no star passes, the line says so plainly (*No check star suggested: …*) and
Check stays empty: pick one by hand, or leave it empty. **Use suggested comps** also skips any S star that is on the
Watch list.

#### How S1–S4 are chosen

In short, a suggested comp is:

- **not a known or suspected variable** (VSX and SIMBAD) and **constant in Gaia DR4** (stars DR4 shows clearly
  varying are never suggested; those it calls only possibly variable fill in last);
- **isolated**: no catalog star less than 3 mag fainter close enough for its light to reach the comp's aperture;
- **near the target in color** (within 0.3 in B−V; color counts twice as much as brightness) and **in brightness**
  (within 1 mag; for a faint target 0.5 to 2 mag brighter);
- **linear**: its brightest raw pixel under 90 % of the **linear ADU** on every frame read;
- **inside the frame all night**: at least 3 × the sky-out radius from every edge on every frame, not only the one
  on the page;
- **steady tonight**: once the image is solved and the target placed, the **comp survey** measures the candidates on
  about every 10th frame of the night (the busy bar counts the frames: *Choosing comps from the night's frames…*).
  A star that scatters like a variable, is noisy beside the other suggested comps, or drifts through the night is
  left out; on a Transits
  night with a meridian flip the set is chosen so the target's own step at the flip is small.

Nothing is suggested while the survey reads; its set comes up when it is done, and each S line says what the night's
frames showed (for example *…, steady 2.1 mmag on 30 frames*). Pressing **Run photometry** first calls the survey
off. A loaded series' own comps come first when they pass tonight. When nothing passes you get *⚠ No good comp here
tonight: …*: pick the steadiest you can by hand and check **Comp health** after the run.

The survey starts on the Photometry page. When the solve ends after you have gone on to the Output page, nothing is read there: the
survey starts when you go back.

The survey only changes which stars are **suggested**; the photometry is the same, and **Use comps…** and Comp
health (chapter 11) stay as the safety net. What a suggestion cannot know yet is how steady the star is over many
nights: that shows in **Comp health…**. Every rule in full, with its numbers, is in
[27. How SHOBS-P chooses comps and measures the gain](27-how-comps-and-gain-are-chosen.md).

**Variables are caught.** If you click a known or suspected variable as a comp or check star, SHOBS-P asks whether to
use it anyway. **No** removes the marker.

**The check star is never a comp.** If a comp and the check star turn out to be the same star (the same catalog
name, or markers within about 2″ of each other on a solved image; 2 pixels before the solve), SHOBS-P says so at
once, in a box and on the star's line in the Stars panel, for example *"⚠ Comp 2 and the check star are the same star
(Comp 2: 0.3″ apart). The check star tests the comps, so it can't also be one of them. …"*. This catches a position
or name typed into the wrong row as well as a click. Clear one of the two markers (✕ in the Stars panel, or
right-click it) and pick another star. Until then **Run photometry** refuses, with the same words.
If the two have the same name but their markers are clearly apart (10″ or more; 10 px before the solve), they are two
stars that share a name (catalogs sometimes repeat a label), or one marker is on the wrong star: SHOBS-P then says
*"⚠ Comp 2 and the check star have the same name (Comp 2: …, but the markers are 30″ apart). They look like two
different stars, but the results would not tell them apart. …"*. Type another name in one of the boxes (its catalog
number, for example), or clear the marker that is on the wrong star and pick again. **Run photometry** waits for that
too.

### Place a star by name

You can also type a star instead of clicking it:

1. Click in the empty name box of a comp row (its line reads **type a name or RA/Dec and press Enter, or click the
   star**) or the Check row.
2. Type a name, for example an AAVSO identifier, `TYC 4006-1310-1`, a Gaia ID, or a position such as
   `23 13 48.1 +57 07 34`.
3. Press **Enter**. SHOBS-P finds the star on the image, places the marker and fills in the magnitude.

The image must be solved for this to work.

A star the open series already knows is placed from the series' own saved sky position, so it is found even when
tonight's catalogs do not have that name (a catalog that did not answer).

**Centered like a click.** A marker placed from a name or a position starts where the plate solution puts the star,
then is centered on the star itself. Near the frame edge the solution can be several pixels out, so from 2.4.0
SHOBS-P looks further when the first try fails (out to 3 × the star width, or the aperture radius) and takes the
brightest star there, as long as no other catalog star of similar brightness is that close. Because the marker then
moved further than the normal rule allows, the row carries a ⚠ and the line is in the Findings panel: "⚠ Comp 4:
… Centered on the star 6.8 px from the catalog position by a wider search — more than the normal centering allows
(22 px from the top edge). Check it is the right star." Look at the marker once; if it is on the right star there is
nothing more to do.

Two things stop the wider search from landing on a neighbor. For a star of the open series, only tonight's catalog
star at the series' saved position (within about 1″) counts as that star: any other catalog star of similar
brightness within reach is another star, and the marker is not moved. And the star found must have the brightness
the series has for it, read through the field's zero point: within 0.75 mag for the wider search (a neighbor 1.2
magnitudes brighter is not taken). When the image has no field zero point (too few catalog stars, or they
disagree), the brightness cannot be checked, so the wider search does not move the marker at all. In each of these
cases the marker stays where the position falls and SHOBS-P says it could not be centered (next paragraph). The
normal centering, and the naming of a star you click, are as before.

**When it cannot be centered, SHOBS-P says so.** The marker stays at the catalog position and the row, the status
line, the Log and the Findings panel all say, for example, "⚠ Comp 4 APASS J185609.9+692057 is at the catalog position
(300, 29), not centered on a star: no star could be centered within 11 px of it; it is 29 px from the top edge. Click
the star to center it." Do that before you run: a marker beside its star measures the star's wing, and the light curve
can show steps that are not real.

**Not on this frame.** A position that falls off the frame is said with the position: "… is not on this frame: its
position (18h 56m 09.9s +69° 20′ 57″) falls at (250, -40), 40 px beyond the top edge."

### Remove a mark

- **Right-click** a marker on the image to clear it.
- Or press **✕** at the end of its row in the **Stars** panel (it clears the marker, the name and the magnitude).
- Or press **Clear selected**: it clears the marker of the current choice (for Comps, the last one you placed). With
  **● Watch** chosen, it stops watching the star selected in the **Watch stars** list (or, with none selected, the
  watch star you added last on this frame).

To replace a comparison star, remove it first and then click the new one; clicks in Comps mode always add.

**Comps follow Use comps.** When you choose a subset of comps with **Use comps…** (chapter 11), the comp rows and
markers on this page change to the comps in use. The others are not lost: they are still measured on every frame as
spares (small diamonds), and choosing the original set again puts them back where they were. The log says, for
example, "Photometry comps now match Use comps: C1 …, C2 …; … still measured as spare".

### Watch stars

**● Watch** adds a star you want to follow without using it as a comparison star, for example a suspected variable in
the field. Watch stars are measured on every run and get their own light curves on the Output page. Use **Add a
star…** in the **Watch stars** box to add one by name, and **Remove selected** to stop watching it. **Add a star…**
also takes an RA/Dec, or a J-name such as `APASS J024812.2+505255`, whose position it reads from the name (2.4.0).

**Watch stars that went astray (2.4.0).** Before each run on a solved frame, each watch star's spot is checked against
its own star in the solved image's catalogs (by name, or within 5″ of its position). A spot more than 2 apertures from
that star, with no star on it, while the star is there (the field was lined up to a new reference frame, say), is put
back on the star, and the Log names it (*Watch stars put back on their stars (their spots had strayed onto empty
sky): …*). A spot that sits on a star is never moved. In the **Watch stars** window, a night whose measurements are
more than 2.5 mag fainter than the star's other nights (with 3 nights or more) is not plotted and is named in the
plot's title as possibly a wrong spot (HD 219134 12 Nov: TYC 4006-1310-1 read 5 mag faint, its aperture on sky). A
star that really fades that far (a Mira near minimum) would be named the same way, so **Export watch light curves
CSV…** and the Transit page keep every night. A night much brighter is kept: a variable can brighten.

## Apertures

SHOBS-P measures each star inside a circle (the aperture) and estimates the sky from a ring around it. The three
boxes are in pixels on the calibrated image:

- **Aperture r**: the radius of the measuring circle.
- **sky in**, **sky out**: the inner and outer radius of the sky ring.

The rings are drawn on the image as you type, so you can see whether a neighbor star falls inside them.

**What was measured.** After a run, a gray line under the aperture boxes says what the photometry was measured with, for
example "Measured with r 8, sky 14–22 px (Bin 1)". If you then change the aperture, sky or **Binning** boxes, the line
changes to: "Aperture changed (now r 6, …): run photometry again to apply it." The new sizes are used only by the
next run.

**Aperture kept from another target.** The aperture boxes keep their values from the last target on the same
camera. On a new image, a plain note (status line and log) says when they don't fit these stars: an aperture larger
than 2.5 × the stars' FWHM (it adds sky noise and neighbors), or, on defocused stars, one that clips the donut. Each
note says what **Suggest…** would give. When you change the boxes (by hand or with **Suggest…**) and the new sizes
still do not fit, the note is said again in the new numbers, without "(kept from before)". From 2.4.0 it is a note,
not a ⚠ on the Findings list: **Run photometry** asks about the aperture when it matters, and that question is the
one place that needs an answer.

**A new camera (2.4.0).** When the lights come from another camera than the last ones, the boxes are not kept: they
go back to 8, 14 and 22 px and, on the first calibrated image, are set to what **Suggest…** proposes for these stars
(*"Aperture set for the new camera's frames: r 4.1, sky 8–12 px (stars' FWHM 2.3 px). Suggest… shows the detail and
can test other sizes."*). **raw sat ADU** and **linear ADU** are set for the new camera too. A box you typed in, or
that a loaded series filled, after the last night is left as it is. See "Lights from another camera" in
[5. Input](05-input.md).

**The comp survey's aperture trial (2.4.0).** The comp survey (see "How S1–S4 are chosen") also measures its frames
with a few other apertures: 1.0, 1.2, 1.5, 1.8, 2.2 and 2.5 × the stars' FWHM, each with its own sky ring. It judges
them on the stars most like the target in brightness (within 0.75 mag, else the five nearest), each against the other
candidates. When one aperture scatters at least 10 % less than the one in the boxes, SHOBS-P sets it and says so in
the Log, with the whole trial: *Aperture trial on 30 of the night's frames, 6 stars like the target: r 2.6: 14.1 mmag,
r 3.1: 12.5 mmag, r 4.6: 17.2 mmag, …. r 3.1, sky 7–10 px scatters 27% less than r 4.6 (12.5 mmag against 17.2 mmag),
so it is set (Suggest… shows the FWHM rule's sizes).* This matters most for faint stars on a bright sky, where a
smaller aperture collects less sky noise (a MicroObservatory WASP-43 b night: r 3 gave half the scatter of the
suggested 4.6). It is never set on a loaded series (its nights keep one aperture), when this target has a series
file named for it in its **Series** folder beside the night folders (load the series first; the line names the
file and its aperture), when fewer than three stars within 0.75 mag of the target could be judged and the five nearest are more than 1 mag
brighter or fainter than it (a bright target is photon-rich, so what suits faint stars need not suit it; the line says
how far they are), on defocused stars (the 95 % light rule decides), or when you changed the boxes while the survey
ran; then the same line ends *… not set because a series is open and its nights keep one aperture. Type it in the
Aperture boxes to use it.* When no aperture is clearly
better, nothing is said and the boxes stay.

### Defocused stars (donuts)

Many transit observers defocus on purpose, so each star becomes a ring (a "donut"). SHOBS-P decides once per run
whether the field is defocused. If it is, the log says, for example, "Defocused stars (donuts, about 24 px across; rings
on 12 of 15 test stars): each star is centered on its light centroid, not on the bright side of its ring."

A night can sit near the limit: soft donuts whose rings show on some frames and not on others. From 2.4.0 SHOBS-P then
also compares two centers of up to 15 bright stars, the brightest spot and the middle of the light. When they are clearly
apart the frame counts as defocused, whatever the number of rings. A single trailed frame can look like that too, so up to
four more frames across the night are then asked, and at least half of all of them must agree (*…; 3 of 5 frames asked
across the night say so*). Before, such a night was centered on the
brightest spots, a few pixels off, and a tight aperture cut off a changing part of each star: more scatter, with nothing
said. The comp survey, the aperture test and the run all use the same answer.

On a defocused field:

- the image is solved on one position per star, the middle of its light, not on the bright knots of each ring (from
  2.4.0). Before, the knots counted as separate stars: a strongly defocused field could stay **Not solved** with the
  right optics, and the catalog stars sat several pixels off theirs;
- every star is centered on the middle of its light, the same way on every frame;
- **Suggest…** sizes the aperture to hold 95 % of the star's light (never smaller than the donut), instead of using
  the FWHM, which means little on a donut;
- **Run photometry** asks first when the aperture would clip the ring (see the questions below);
- after the run, the log reports how much each aperture's center jittered from frame to frame (the rms, in pixels),
  with a caution over 0.5 px.

A donut's own second bright spot is not reported as *another star inside the aperture* (from 2.4.0). For a real
neighbor the note says how bright it is and how much light it adds (*V 12.31, 3.6 mag fainter, adds 4 %*). In-focus fields are
measured exactly as before.

### Let SHOBS-P suggest the sizes

1. Press **Suggest…**. SHOBS-P measures the star size (FWHM) on bright, isolated stars and opens the **Suggested
   apertures** window. (On defocused stars it measures the radius that holds 95 % of the light instead.)
2. Read the bold line: the suggested **Aperture r** (1.8 × FWHM, or the 95 % light radius on donuts) and sky ring.
   Notes below it warn about neighbors inside a marked star's aperture.
3. Optional, but worth it on a new setup: press **Test 4 apertures on 30 frames** (or **60 frames (slower, surer)**).
   SHOBS-P measures real frames with four aperture sizes and tells you which gave the least scatter on the check star,
   for example "Clear winner: r = 4.8 …" or "No clear winner: … Keep the suggested r = 5.8". The test needs at least
   one comp, and ideally a check star. Without a check star it judges on the target, and says so ("⚠ No check star:
   judging on the target, which may truly vary …"). In Discovery, which has no comps, it uses bright, isolated,
   unsaturated field stars instead. While the test runs, the busy bar counts the frames, for example **Aperture
   test… 12 of 30**.
4. Press **Use these aperture sizes**. The boxes are filled and the window closes.

![The Suggested apertures window after a 30-frame test](img/08-suggest-apertures.png)

> **Tip:** Use the same aperture sizes for every night of a series. SHOBS-P reminds you of this when you set them.

### Raw sat ADU

**raw sat ADU** is the level at which your camera saturates, in the units of the **raw** frame (for most 16-bit
cameras, about 60000 or a little more). SHOBS-P checks every star's peak on the raw frame against it and flags
saturated frames. Set it to your camera's real full-well value if you know it. From 2.4.0 it follows the **saturation** in your SHOBS-FLUX camera profile in the same way as **linear ADU** below (every time the lights are scanned, unless you typed a value for these lights or a loaded series set it), with the same small gray word beside the box (**from SHOBS-FLUX** or **set here**), so SHOBS-P and SHOBS-DATA judge saturation at the same level. The Log says when the profile changed it: *Raw sat ADU 60,931 from the SHOBS-FLUX profile for this camera (was 60,000).*

### Linear ADU

**linear ADU** is your camera's linear limit, in raw units (chapter 4). From 2.4.0 it comes from your **SHOBS-FLUX
camera profile** whenever there is one for these lights' camera, gain, offset and binning (on a color camera, the
channel you measure), every time the lights are scanned, not only when the camera changes. The small gray word beside
the box says where the number came from: **from SHOBS-FLUX**, **set here** (you typed it), or nothing (empty, or set
before 2.4.0). A number you type wins for those lights until you scan other lights. The Log says when the profile
changed the box: *Linear ADU 60,931 from the SHOBS-FLUX profile for this camera (measured 2026-11-09); it was
40,000.* SHOBS-P only reads profiles; it never writes them, and it works the same without SHOBS-FLUX. Leave the box
empty if you don't know the limit and have no profile; nothing changes then. With a value set below **raw sat ADU**, SHOBS-P cautions when you pick a star whose raw peak is over or
near it (see "Comparison stars and the check star" above). From 2.4.0 a comp that goes over it in any frame is left
out of that whole night, with a plain note naming it ("Comps near the frame edge" below); for the target and the check
star the run counts the frames over it ("⚠ Linear limit 36,000 ADU: raw peak at or above it in … frames …"). Comp
health shows an **Over linear limit** column and says so in the verdict (chapter 11).

### How a star's peak, sky and pixels are read (2.4.0)

- **Raw peak.** The saturation and linear-limit tests use the star's brightest raw pixel. From 2.4.0 a lone bright
  pixel next to a star, whose neighbors are dark (a hot pixel or a cosmic ray), does not count as the star's peak;
  a clipped star still counts, because it always has several pixels at the limit. Before, one hot pixel beside a
  star flagged every frame *sat*, or put a good comp out for the night.
- **Sky level on frames with no flat.** The sky under a star is the median of its sky ring. When the frame has no
  flat its pixel values are whole numbers, and a plain median of whole numbers can only be a whole or half number.
  From 2.4.0 SHOBS-P interpolates the median within its step on such frames, so the sky follows the real level and the
  error bars hold. Flat-fielded frames are not affected.
- **Dead pixels.** A pixel with no value (a dead pixel in the master flat, or a frame that came calibrated) inside an
  aperture is filled from the pixels around it, and SHOBS-P says so when you mark the star and after the run
  (chapter 23). Before 2.4.0 its light was left out without a word.
- **Catalog stars on the image.** From 2.4.0 the solve places catalog stars by the tangent-plane projection a
  telescope makes, or through the frames' own plate solution when the header has one. Before, a flat approximation
  put stars up to several pixels off toward the corners of a far-north or far-south field, or of a wide one.
  Fields at high declination and wide fields also solve more easily now.

### Color

**Also measure R and B (color index; slower)** measures the comps and target in the other colors too, so SHOBS-P can
work out color terms. It makes the run slower; leave it off unless you need colors. It is grayed for a mono camera
(from 2.4.0), which has one channel, so B−V and V−R cannot be measured from one run.

## Run photometry

1. Check the step strip says **Ready: Run photometry.**
2. Press **Run photometry**. It is grayed (2.4.0) until the masters are built (Calibrate page), while the aperture
   boxes are not in order (see below), until the Site box has a latitude and longitude (or **Site unknown** is ticked,
   chapter 5), until at least one comp is marked and every comp has a magnitude and its own name, and while a job
   runs; hover over it to see the first thing missing.
3. Answer any questions (below).
4. Watch the busy bar at the bottom of the window. It says **Photometry on 300 lights…**, then counts the frames
   with the time left, for example **Photometry… 120 of 300, about 3:15 left**. The log shows one line per frame with
   the target's magnitude, the star size and how far the frame moved. When the run ends, the gray line beside
   **Cancel run** says how long it took, for example **Photometry done in 1:52. 38 points.**

Every frame is calibrated, lined up with the first one (through shifts, small rotations and meridian flips), and
measured. On an alt-az mount (the **Mount** box on the Input page, or clear evidence in the headers) there are no
flips: the alignment follows the field rotation instead, and the log says how far the field turned, for example
"Field rotation: the field turned by 12.4° on the sensor through the night (alt-az mount); the apertures followed it."
If the field turns by more than 5° on a German equatorial mount, the log suggests setting **Mount** to **Alt-az**. The
other way round, when **Mount** is **Alt-az** but the field turns by about 180° between two frames, that is a
meridian flip, and from 2.4.0 SHOBS-P treats it as one: the frames on the other side of it become the flip segment,
as on a German equatorial mount, and the log says so in a plain note (*"The field turned by 180° between frames 314a
and 1b: a meridian flip. …"*). Nothing has to be set and run again. An alt-az field turns smoothly, well under a
degree per frame, so ordinary field rotation never sets this off, not even across a long gap or near the zenith.
Frames that cannot be lined up (cloud, trailing) are skipped
and listed in the log. When the run is done, SHOBS-P switches to the Output page.

After a meridian flip, SHOBS-P checks the alignment of each flipped frame on up to 15 stars' own centers, so the comp
and check apertures land on their stars again. If the frame you marked the stars on was rejected in Blink, the first
kept frame becomes the reference (chapter 6). Frames that miss the target are skipped and listed at the end, for
example "SZ Lyn not on the frame in 5 of 142 images (frames 1–5); those frames were skipped."

To stop, press **Cancel run**. Nothing is added: the gray line beside **Cancel run** says, for example, "Photometry
done in 0:12. Canceled; nothing was added."

### The gain behind the error bars

Each point's error bar counts the photons the star and the sky gave, so SHOBS-P needs the camera gain: how many
electrons one image unit holds. When the headers give it (EGAIN, written by NINA, ASIAIR, SharpCap, MaxIm and most
other capture programs), that is used. When they don't (MicroObservatory frames, some older software), SHOBS-P
**measures the gain from the night's own sky** at the start of the run, from pairs of neighboring frames (a few
seconds; the log says *"Measuring the gain from the night's sky (24 frame pairs)…"*). Darks at the lights' exposure
in the **Dark** folder make that measurement better: they give the read noise. The background model and source mask
it uses are **Mike Fitzgerald's idea** (EXOTIC).

The log's **Photon noise** line says which gain was used and where it came from, for example *"Photon noise: the
headers give no EGAIN (camera gain in e-/ADU), so the gain is measured from the night's sky: 39.3 electrons per image
unit (from 24 frame pairs, 38.9-39.4; …)."* It changes only the size of the error bars, never the magnitudes.

- **When the night cannot measure it** (too few frames, clouds, a sky too faint against the read noise), a SHOBS-FLUX
  camera profile's bench gain is used if there is one (below), else the gain the sky measured on earlier nights with
  the same camera, and the line says so. A camera never measured before
  falls back on an estimate from one frame's sky (a lower limit: error bars on the safe, large side), or on
  1 e-/ADU.
- **With EGAIN in the headers**, the night's sky is measured as a check. Between 1.5 and 2 times apart a ⚠ says which
  way EGAIN looks wrong and EGAIN is still used; over 2 times apart the sky's gain is used instead.
- **Stacks**: photometry on stacks measures the gain on the single frames that went into the stacks (a stack is
  their sum: the same gain).
- **SHOBS-FLUX**: with a camera profile for this camera at the same gain setting, offset and binning, the log adds a
  plain note comparing the profile's bench gain and read noise with the night's. With no EGAIN and no measurement
  from tonight's sky, the profile's gain is the one used (before the remembered sky gain).

How the measurement works, step by step, is in
[27. How SHOBS-P chooses comps and measures the gain](27-how-comps-and-gain-are-chosen.md).

### Comps near the frame edge

When the field drifts during the night, a comparison star near the edge can slide partly off the frame.

**One edge rule (from 2.4.0).** A comp is not measured in a frame where **any part of its sky ring runs past the
frame edge** (the star is closer to the edge than the sky ring's outer radius). A sky ring cut by the edge gives a
wrong sky level, so the star would read wrong even with all of its light on the frame. The same test is used
everywhere: the Stars panel's note when you mark the comp, a comp click (refused when the ring is past the edge on
the image), each frame of the run, the night's one comp set below, the end-of-run line, Use comps… with a spare, and
the field scan (chapter 20). A comp also counts as missing from a frame when it has no light above the sky there.
A clipped comp is never measured, so it cannot leak into the results. (Before this rule a comp was still measured
with up to half of its sky ring off the frame; on HAT-P-32 b, 19 Oct, such a comp moved the fitted Tc by a minute.)

**One comp set per night (from 2.4.0).** A comp that is missing from **any** frame of the night is left out of the
**whole night**. So is a comp whose raw peak reaches the **Linear limit** (the SHOBS-FLUX linear ADU, Photometry
page) in any frame. Every frame of the night is then measured with the same comps, from the first frame to the
last, so the light curve cannot step when a comp leaves the frame. (2.3.x kept such a comp in the frames where it
was measured and tied it to the others. Nights with a part-night comp therefore come out a little different in
2.4.0.)

- **The check star** off the edge, or with its sky ring past the edge (the one edge rule above, from 2.4.0): that
  frame has no check value, and the frame is kept.
- **Spares and watch stars** off the edge are simply not measured in that frame. They never cost a frame.
- **The target** off the edge: the frame is skipped, and listed.
- **Every comp lost** in a frame: the frame is skipped, with the reason *"every comp lost (off the frame edge)"*.

After the run, a line under the "Measured with" line lists what happened, for example:

- *"⚠ 16 frames skipped: every comp lost (off the frame edge) (frames 25–40)."*
- *"C3 left out of the whole night: its sky ring runs past the frame edge in 14 of 40 frames; frames 27–40."* and
  *"The night uses C1, C2 in every frame."* A plain note: nothing to do. (A comp that also left the frame
  altogether reads *"missing from 14 of 40 frames (off the frame or its edge)"*.)
- *"C2 left out of the whole night: over the linear limit in 3 frames."*
- A comp that gives no light above the sky on one frame (a cloud) stays in the night's set; that one frame gets
  no comparison (2.4.0).
- *"⚠ That leaves only C1 for the night. Add a comp that stays on the frame and under the linear limit all night
  (a spare comp with Use comps…, Output page), then press Run photometry."* The ⚠ comes only when fewer than two
  comps are left.
- *"⚠ check star left out of 18 frames (off the frame edge; frames 23–40); no check value there. …"*

For the check star the line names a spare that stayed farther in all night, to pick as the check next time. Its ⚠
(and the advice) is kept for a check star that missed more than 10 % of the night's frames; at 10 % or less the
line is a plain note, like a few skipped frames. A night reduced before 2.4.0 keeps its old lines (*"⚠ C3 left out
of 14 frames …; those frames use the other comps. …"*) until it is reduced again.

No box comes up after the run (from 2.4.0). The same lines go in the log, each with its night; the ⚠ lines also go
on the **Findings** list, which opens by itself when the run has something for you to look at (chapter 3). They
also travel with the result: the settings file lists them and the report's notes say how many there were. A comp or
check that only came near the edge and was measured in every frame (its sky ring never ran past the edge) gets a
plain log line, no ⚠.

### Measure skipped frames

A comp that leaves the frame (or is clipped, or has no flux) is left out of the night, and the other comps carry
every frame, so a single edge comp does not cost frames. A frame is skipped only when **every** comp was
lost in it, for example on a one-comp night when that comp drifts off the edge, or when all the comps sit near the same
edge.

Skipped frames stay skipped when you later drop the comps that caused them with **Use comps…** (chapter 11): Use comps
recalculates the measured points, it does not measure the skipped frames. When that night's frames are in the Lights
folder and its image is loaded, the line is a plain note (2.4.0): *"N frames were skipped because of …, which is no
longer a comp: Measure skipped frames measures them with the comps in use."*, with a **Measure skipped frames** button
at the right of that line. After **Use comps…** **Apply** the status line says it too, with the same button beside it,
so you can press it from the Output page. Nothing is measured until you press it. When the frames are not here, the
line keeps its ⚠: *"⚠ N frames were skipped because of …, which is no longer a comp — Run photometry again to measure
them."*

**Measure skipped frames** measures only those frames, with the comps now in use, and adds them to the night (this
changes the night's points). On a night that shows stacked points it first switches to **Points: Per frame** and drops
that night's stacks (press **Stack** again afterwards); the button's hover note says so. An open
series with a file is saved automatically; in Transits mode the old fit is cleared (press **Fit transit** to fit again). It needs that night's Lights folder
on the Input page and its image loaded; otherwise a box explains this and says to use **Run photometry**. Once the
frames are back, the line and the button go away. The button is grayed while a job runs.

### Questions it may ask

You will not see most of these on most nights. Each window explains its choices.

- **The aperture is much larger (or smaller) than the stars.** Common after switching telescopes. **No** stops so you
  can press **Suggest…**; the window says what it would use.
- **Defocused stars: the aperture clips the ring.** On a defocused field, an aperture smaller than the donut loses a
  different part of the ring in every frame. The question gives the smallest safe r and what **Suggest…** would use.
  **Use r = … and run** (the default) sets those sizes and runs; **Run as is** keeps yours; **Cancel** stops.
- **There is no star under a marker.** A marker on blank sky. **No** (the default) stops so you can move it.
- **Too few stars to align the frames.** When the reference frame shows fewer than 3 stars (clouds, bad focus), the
  other frames cannot be aligned to it, and the apertures would not follow any drift. **Stop** (the default) lets you
  check the frame or reject it in Blink, so another frame becomes the reference; **Run without alignment** goes on.
- **Names without markers.** A comp or check row has a name but no marker on this image (left from an earlier run).
  **Stop to mark them** (the default) lets you click the stars; **Run without them (names cleared)** clears those
  names and runs. (From 2.4.0 two answers; the row itself shows a plain hint, *no marker on this image: click the
  star, or ✕ to clear the name*.)
- **Stars of the series without a marker (from 2.4.0).** A comp or check of the open series that the solve could not
  place would not be measured tonight. **Go on without them** (the default) runs and keeps their names, so the series
  keeps its stars; **Clear those names and go on** takes them out; **Stop, so I can mark them** lets you click them.
  A series star that is simply off tonight's frame is not asked about: the log notes "Not on this frame tonight, so
  not measured (their names stay): …".
- **Wrong mode.** In Transits mode with no transit of the planet predicted during the lights (or with no planet
  entered and a target that looks like a variable star), SHOBS-P asks once, with three buttons (from 2.4.0):
  **Switch to Variables mode**, **Run in Transits mode anyway**, **Cancel** (the default). In Variables mode, when the **Planet (Transits)** box holds a planet of
  this star, or the target is a known planet host (SHOBS-P looks its planets up in the NASA Exoplanet Archive after the
  Star ID lookup), and a transit is predicted during your frames, it offers **Run in Transits mode instead?** (not
  asked while a Variables series is open). **Yes** fills in the planet and runs in Transits mode. Answer the question rather than canceling: the series and
  reports are kept per mode.
- **An ensemble without a check star** (Variables mode, two or more comps, no check): AAVSO requires a check star for
  ensemble reports. **Continue without one?**
- **Color can't be calibrated.** **Also measure R and B** is ticked but too few catalog stars have colors. **Run anyway
  with uncalibrated color?**
- **The open series is in another mode.** SHOBS-P offers to switch modes so the night can be added to it.

**A marker off its star.** Before the run, SHOBS-P checks that each marker sits on its star's center. If one would be
measured beside the star (so it would read faint), the log says, for example, "⚠ Check marker at (512.0, 340.5) is
6.2 px from the center of the star there (…)". From 2.4.0 each such marker is listed in the Findings panel (the
status line no longer points at the log for it), and near the frame edge the line says
how far the marker is from the edge ("…; the marker is 22 px from the top edge"). The run always goes on (SHOBS-P
never refuses to run for this); if that is not what you meant, clear the marker, zoom in and click the star again.

Some problems stop the run with a message instead, for example **Mark at least one comparison star (Comps, then click
the star)**, or two markers on the same star. Fix what it says and press **Run photometry** again.

**The aperture boxes are checked as you type** (2.4.0). **Aperture r**, **sky in** and **sky out** must be numbers
with r < sky in < sky out. A box that breaks this turns pale red, and **Run photometry** (and **Scan field** in
Discovery) is grayed; hover over the button to see why, for example *The aperture sizes must be in order: Aperture r
< sky in < sky out (now 9, 8, 15 px).* or *sky out is not a number. Type a number in that box.*

If your **Site** boxes are empty, the log notes that there will be no airmass and no scintillation in the error bars.
Type your site once on the Input page to fix this for good.

### After the run

If a series is open in the same mode, the night is added to it, with a question first only when something needs weighing (chapter 10). Otherwise the night is
a single night. Either way, nothing is written to disk until you save, unless the open series is saved automatically
(the status line then names the file).

The run's results are on the Output page: the light curve for Variables (chapter 9), the transit fit for Transits
(chapter 17), or the scan results for Discovery (chapter 20).

## Stacking when comps are weak

The comparison stars set a floor under your error bars. When they are much fainter than the target, their noise, not
the target's, decides how good each point is. More comps help a little; brighter comps help most. When there are none,
SHOBS-P can **stack** the frames: it combines groups of N calibrated frames and measures the stacks. Each stacked
point then has about √N times less photon noise, at the cost of N times fewer points.

> **Caution:** A stack hides anything faster than itself. A stack of 20 one-minute frames cannot show a change that
> takes less than 20 minutes. SHOBS-P keeps its suggestion short enough for the signal you are after (below), but
> check it against your target.

### The suggestion line

After every per-frame run (or **Scan field** in Discovery) the **Stack row** appears under the aperture boxes, beside the View box. Its first
line says whether stacking would help. SHOBS-P compares the target's photon noise with the photon noise of the comp
ensemble, over every good frame, from the run's own error model. The log gets the numbers, for example *"Noise check
(per frame): target 5.4 mmag (SNR 202), comp ensemble 21.5 mmag (SNR 50; each comp 36, 35) over 60 frames; comp noise
4.01× the target's."*

The line reads (N and the numbers are examples):

- **The comps are weak** (a plain note): *"Comps are weak (comp noise 4.7× the target's per frame). Stack 20
  frames (60 s each) → comps SNR ~193; 200 frames → 10 points?"* It may add why N is what it is: *"Capped at 57 frames
  by the time resolution (1/50 of the 2.40-h period = 2.9 min); the comp rule wanted 100."*, *"Kept to 20 frames so the
  night still has at least 10 points."*, *"The 2 ppt goal is not met (about 2.6 ppt per point)."* or *"(3 frames left
  out of stacks: 2 sat, 1 cloud.)"*.
- **The comps are weak but the time cap allows no stacking**: *"Comps are weak (…), but the time resolution allows
  no stacking (…). Brighter comps, or longer exposures, would help."*
- **The comps are fine, but your precision goal is not reached per frame**: *"Per-frame points are about 3.1 ppt;
  your 2 ppt goal needs stacks of 3 frames (9 s each); …"*
- **The comps are fine** (gray): *"Comps are fine per frame: their noise is small beside the scintillation (about 20%
  of each point's error), so stacking is not needed. To stack anyway, type a number of frames in the Stack N box."*
  When the comps are quieter than the target itself, it says *"their noise is below the target's own (about …)"*
  instead.
- **Discovery** has no comps, so the line is never orange: *"Stacking (optional): stacks of 6 frames (18 s each); 60
  frames → 10 points. Time cap 5.0 min: a stack hides events faster than itself."*

![The Photometry page after a run with weak comps: the Stack row with the Points box, beside the View box](img/08-stack-row.png)

### How N is chosen

- **The comp rule** (the default): the smallest N at which a stack's comp-ensemble noise is no more than **half the
  target's noise in one frame**.
- **Precision goal** (optional, empty by default, in ppt per point): N grows until a stacked point's whole error,
  scintillation included, meets the goal.
- **The time cap**, so a stack does not blur the signal:
  - **Transits**: 1/5 of the ingress (or egress) time, from the planet on the Input page (its period, a/R\*, Rp/R\*
    and b, or T14);
  - **Variables**: 1/50 of the VSX period;
  - **Discovery**: 5 minutes;
  - with no planet or no period known: 2 minutes (Transits) or 5 minutes (Variables), and the line says this is *"a
    conservative default"*.
- **At least 10 points** are always left in the night.

The **Stack N** box fills in with the suggestion. If you type your own N, it is kept. Typing a precision goal fills
in the new suggestion. From 2.4.0 **Stack N** is a spin box: its arrows go from 2 (a stack needs at least two frames;
for no stacking choose **Points: Per frame**) up to the night's usable frames. A number outside that range, or
something that is not a number, is set to the nearest allowed value (or the suggestion) when you press **Stack**, and
the box shows the N used.

### Stack

Press **Stack**. It is grayed (2.4.0) until a per-frame run (or a scan) has points, without masters, and while a job
runs; hover over it to see why. It asks first only when it needs to:

- stacks longer than the time cap: *"Stacks of N frames last about …, longer than the time resolution allows (…): they
  may blur the signal. Stack anyway?"*;
- in Transits mode, fewer than 20 stacks: *"That makes only K stacked points; the transit fit needs 20 or more. Stack
  anyway?"*;
- in Discovery, fewer than 10 stacks stops with *"That makes only K stacks; a field scan needs at least 10. Use a
  smaller N: N = 4 is the largest that gives 10 or more."* (the message names the largest N that still works).

Then the busy bar shows two steps: **Stacking… k of K** (each stack is made), then **Photometry on K stacks…** (the
same photometry runs on the stacks; in Discovery, the field scan does). The log says what was done, for example:

    Stacking 200 frames into 10 stacks of up to 20 (sigma-clipped mean; whole-pixel shifts from the measured
    drift; never across a meridian flip or a gap).
    Stacks made: 200 frames → 10 stacks of 20 frames (effective exposure 40 s); 0.012% of the pixel values
    clipped (cosmic rays, satellite trails, hot pixels); shifts up to 2 px.
    Photometry on the stacks done: 10 points (stacks of 20 frames (effective exposure 40 s)), 0 flagged.
    Points: Stacked is selected; Per frame (on the Stack row) switches back.

When some stacks are short, the log adds *"The last stack of a run (before a flip, a gap, or the end) can be
partial."* When the field turned inside a stack (an alt-az mount), it adds a note on how far, for example *"The
field turned by up to 0.30° inside a stack (about 1.4 px at the frame's corners) …"*.

**The aperture on the stacks.** Stacked stars can be a little wider than in one frame. The log line *"Aperture check on
the stacks: …"* compares the stacks' star FWHM with one frame's and gives the suggested r for each. When the stacks'
stars are more than 15 % wider, the line starts with ⚠ and says to run **Suggest…** with **Points: Stacked**: the
aperture test then measures the stacks. If you choose a new aperture, press **Stack** again. The stacks are reused,
so only the photometry is redone.

After a stack run SHOBS-P goes to the Output page, with **Points: Stacked** selected.

### What goes into a stack

- Rejected frames (Blink) are not in the run, so not in a stack.
- Frames the per-frame run flagged (sat, compsat, drift, cloud and the other flags) are left out before stacking.
- Saturation is judged per exposure, so a sum of unsaturated frames stays linear.
- A stack never spans a meridian flip, a rotator move, a re-center (chapter 12; from 2.4.0), or a gap of more than 3 frame spacings. Each side of a flip is
  stacked on its own, so the last stack before a flip or gap can be short (partial).
- There is one way to combine: a sigma-clipped **mean** (a plain mean below 5 frames). The clip removes cosmic rays,
  satellite trails and hot pixels, and leaves alone starlight that only changes with the seeing. There is no median,
  no weighting and no drizzle.
- The frames are lined up by whole pixels, from the drift the run already measured (on a color camera, by whole 2×2
  color cells). Mono and color cameras both work, and no plate solution or header pointing is needed.
- Stacks are 32-bit floating point, so they have no 16-bit ceiling.
- Each stack records its mid-time (the mean of its frames' mid-times), its frame count N and its **effective
  exposure** (the sum of its frames' exposures).
- Stacks are kept in SHOBS-P's cache folder (`~/.shobs_p_cache/stacks`), never in your Lights folder. Only the newest
  set is kept, because each stack is a full frame.

### The Points box: Per frame or Stacked

Once a night has been stacked it has two sets of points. The **Points** box, on the Stack row after the **Stack**
button, chooses which set is the night's:

- **Per frame** and **Stacked** (grayed until there are stacks). Switching is instant. Both are grayed while a job
  runs (2.4.0): a switch would change the points under it.
- Under them, **Results use: Per frame** or **Results use: Stacked (20 frames)**. The Output page shows the same text
  at the end of its **View** row, after the **Airmass-corrected night means** box (empty until the night is stacked).

Everything after photometry uses the chosen set: the Output page, the period search and **Time of max/min**, **Comp
health…**, the AAVSO report and light-curve CSV, **Save series**, the transit fit and the ExoClock, EXOTIC and ExoFOP
files. A **Use comps…** choice is applied to whichever set is switched in. With a series file open, a switch saves
the series with the chosen set, as a run does. The series keeps only the chosen set.

When a series is loaded or closed, or the night is removed, the Points box goes back to **Per frame** and **Stacked**
grays out.

![The Stack row after Stack: the Points box with Stacked chosen](img/08-points-stacked.png)

### What the reports say

- **AAVSO report**: the NOTES get *"points are stacks of 40 frames (effective exposure 30 s)"*, after any notes you
  typed.
- **Light-curve CSV**: the exptime column holds the effective exposure, and the file and frame columns name the stack
  (stack_0003 is stack 3).
- **Transit fit**: the settings record says *"Stacking: stacks of 40 frames (effective exposure 30 s) (sigma-clipped
  mean, whole-pixel shifts, never across a flip)"*, and the fit uses the effective exposure (chapter 17).
- **Series file**: a stacked night carries its stack size and effective exposure (chapter 22).

---

Previous: [7. Calibrate](07-calibrate.md) · Next: [9. Reduce a variable-star night](09-reduce-a-variable-night.md)
