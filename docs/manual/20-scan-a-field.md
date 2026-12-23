# 20. Scan a field

Discovery mode measures every star in the field on every frame, and points out the ones that vary more than stars
of the same brightness. You need no target: any series of frames of one patch of sky, with calibration frames, will do.

A star the scan points out is a **Suspect**: a lead, not a discovery. A Suspect belongs to its one night: it lives
on that night's results only. Confirming it is up to you (chapter 21).

This chapter covers:

- setting up a field scan,
- the scan settings (faintest magnitude, detection threshold, the two Suspect levels),
- reading the scan table and plots,
- the kinds of suspect and the "check first" warnings,
- the night's suspects file and **Suspect again**.

[21. Check a suspect](21-check-a-suspect.md) covers what to do with a suspect next.

> **Tip:** A suspect is a lead, not a discovery. Most are explained by something ordinary: a bright neighbor, a
> bad pixel, saturation, a meridian flip. The scan tells you which to check first.

## Set up the scan

1. Click **Discovery** in the sidebar. The window turns plum.
2. On the Input page, choose the Bias, Dark, Flat and Lights folders and press **Scan folders**, as in any mode (see
   [5. Input](05-input.md)). There is no Target box in Discovery mode.
3. If the lights carry neither a plate solution nor the telescope's pointing in their headers, a box **Field center
   (only needed when the headers do not say)** appears. Type roughly where the frames point, in **RA (hours)** and
   **Dec (degrees)**. A few arcminutes off is fine. Your planetarium program or mount can tell you.
4. Make sure the **Optics** box (focal length, pixel size, binning) is right: the solve depends on the plate scale.
5. **Blink** the lights and reject the bad ones (see [6. Blink](06-blink.md)).
6. On the **Calibrate** page, press **Build masters and calibrate** (see [7. Calibrate](07-calibrate.md)).

When calibration ends, SHOBS-P opens the Photometry page and solves the field straight away.

## The Photometry page in Discovery mode

The page title is **Photometry: field scan**. The step strip shows **1 Solve → 2 Scan field**.

Once solved, catalog stars are circled and known variables (from VSX and SIMBAD) are marked with red circles or ×.
The **Circles** box defaults to **APASS DR9** in this mode, because an AAVSO sequence covers only charted
variables.

The **Field** box on the right sums up the solve: the plate scale and center, how many catalog stars were placed,
how many stars were detected, how many are saturated, and how many known or suspected variables lie in the frame.
Saturation is judged on the frame's raw pixels, where binning and calibration cannot hide a clipped core; the line
reads, for example, "3 saturated on this frame (raw pixels; measured, not suspects)." (It shows "…" for a moment
while the raw frame is read.)

![The Photometry page in Discovery mode after the solve](img/20-discovery-photometry.jpg)

If the solve fails, the step strip says **1 Not solved**. Check the field center on the Input page and the Optics
box, then press **Solve again** (top right). You can scan an unsolved field, but then:

- magnitudes are instrumental, not on a catalog scale,
- there is no check against VSX and SIMBAD, so every suspect is "unchecked",
- a suspect has no Gaia ID, so **Suspect again** cannot match it on another night,
- a typed **Faintest magnitude** is ignored.

### Apertures

The scan uses the **Aperture r**, **sky in** and **sky out** boxes, like photometry. Press **Suggest…** and then
**Use these aperture sizes** to set them from the field's seeing (see [8. Photometry page basics](08-photometry-basics.md)).
**Suggest…** works in Discovery too: its aperture test uses bright, isolated, unsaturated field stars, since there
are no comps. Also check **raw sat ADU**: saturated stars are measured but never listed as suspects.

### Watch or leave out stars

Above the image, **Click a star to** offers two choices:

- **● Watch it**: the star is always measured and listed in the scan (as a "W" row), with its own light curve and
  period search.
- **✕ Exclude it**: the star is left out of the scan, for example a star you know is a ghost or sits on a bad column.

Right-click a marker to undo. Both lists appear in the **Watched and excluded stars** box, where **Remove selected**
also undoes one. **Known variables in the field…** lists the known variables SHOBS-P found in the frame.

## The scan settings

The **Scan settings** box on the right holds:

| Setting | Default | What it does |
|---|---|---|
| **Faintest magnitude** | blank | The faintest catalog magnitude that can be a suspect. Blank: SHOBS-P stops where the field's typical scatter reaches 0.25 mag, and says where in the log. |
| **Detection threshold (σ)** | 5.0 | How far above the sky noise a star must be to be measured. Lower finds fainter stars, and more noise. |
| **Suspect at (× normal)** | 3.0 | How many times more than normal a star must scatter to be a suspect. |
| **or at (χ²ν × normal)** | 2.5 | The second test: how many times more than normal a star's scatter against its own error bars (χ²ν) must be. 0 or blank switches this test off. |
| **Most stars to measure** | 800 | The brightest stars first, up to this number. When the limit is reached, the scan's result says so (*Limits: brightest 800 measured …* on the status line, in the log's *Field scan done* line and at the start of the text above the table, from 2.4.0); raise it to go fainter. |
| **Period search (days)** | 0.02 to 20 | The period range of the suspects' periodograms. Remembered between sessions. (A range left at the old default, 0.05, moves to 0.02 once.) |
| **Leave out crowded stars (neighbor in the aperture or sky ring)** | on | Skip stars where a neighbor's light reaching the aperture is 1 % or more of the star's own. |

"Normal" means the typical scatter of stars of the same brightness in this field. A star at **× normal** 3 scatters
three times as much as its neighbors in magnitude. Saturated stars are measured but never listed as suspects. Stars
at the edge of the reference frame (where the sky ring would be cut) are not measured at all; a star that drifts to
the edge on later frames is measured and can be a suspect, with a caution (see "Stars at the frame edge" below).

### The three Suspect tests

A star is a suspect when it passes **any one** of three tests:

1. **× normal**: its scatter is at least 3 times the typical scatter of stars as bright. This is the scan's first test,
   and needs no error model.
2. **χ²ν × normal**: SHOBS-P predicts each star's error bar on each frame (photon noise from the camera gain, the sky
   noise in the aperture, that frame's zero-point error and, from 2.4.0, an error floor: see below) and works out
   the star's χ²ν: how much it scatters
   against its own error bars (1 = exactly as much as the error bars say). The star is then compared with stars as
   bright that night. At 2.5 or more, it is a suspect.
3. **A run of points** (from 2.4.0): three or more points in a row all lie more than 3 σ from the star's middle value
   on the same side (fainter: a dip, an eclipse; brighter: a flare), and together they are at least 0.01 mag off. σ
   here is the larger of the star's own scatter and its error bars. The **Suspect by** column then reads, for example,
   *run (dip, 5 points)*. Frames on which more than 5 % of the stars are that far off at once (a short pointing move
   that was not lined up, a cloud edge) are left out of this test: there every star is off together, which says
   nothing about any one of them. The Log then says *The run test left out N frames on which many stars were off
   together (…)*.

The first test is robust against outliers: anything on under about a quarter of the frames hardly moves it, so an
eclipse caught on a few frames does not raise **× normal**. The second test caps each point at 5 σ, so a few deep
points add only a little to χ²ν. The third test is there for exactly that case: an ingress or egress at the start or
end of the night, or a short eclipse in the middle of it. If you are after eclipsing stars, do not switch the second
test off, and check the suspects listed by a run on the image and in their light curves. A star whose scatter is
under 0.005 mag is judged by the third test only (the first two need at least that much scatter to mean anything);
the near-miss list (~1, ~2 …) leaves such stars out too.

The second test catches low-amplitude variables the first one misses. Its motivating case is S033 (APASS
J024812.2+505255), a δ Scuti star found by eye on 13–14 Nov 2026 at only 2.06 × normal (in 2.3.x, where the scan had
the first test only). With 2.4.0 (the error floor below in) it reads 4.3 χ²ν × normal on that night, so the second
test makes it a suspect. Because each star is judged
against stars as bright on the same night, a night whose error bars read a little low (a camera gain that is somewhat
off, haze) lifts every star alike and does not flood the list. One wild point (a cosmic ray, a satellite) counts at
most as a 5 σ point, so it cannot make a star a suspect by itself. From 2.4.0 the 5 σ is measured against the noise
stars as bright really show that night: each star's error bars are first widened by the χ²ν of its brightness
(never narrowed), then each point is capped.

**The error floor (from 2.4.0).** Photon and sky noise alone make the brightest stars' error bars far too small:
what really limits a bright star is the twinkling of the air (scintillation) and what the flat field leaves behind.
So every point's error bar now also holds the frame's scintillation (worked out from the **Telescope aperture**, the
frame's airmass and exposure and the site's elevation; the same formula as the Variables and Transits error bars)
and a flat-field floor of 0.003 mag. The Log says what was added, for example *"Scan errors: flat-field floor 0.003
mag and scintillation 0.0021 mag (median of 97 frames) added to every point's photon and sky noise."* Without a
telescope aperture, a site or a position for the field, the scintillation part is left out and the line says so.
Because each star is still compared with stars as bright, the floor changes a star's **χ²ν × normal** only a little;
a scan made again with 2.4.0 can still list a star or two more or fewer.

**Why 2.5.** The level was checked on two real nights of the S033 field (13–14 and 14–15 Nov 2026, 97 frames of
180 s each, about 710 ordinary stars a night: not saturated, not a known variable, under 2 × normal). Half of them
read under 1.0, 99 in 100 under 2.1, and stars that never come near a frame edge 199 in 200 under 2.1 on both nights.
At 2.5 the second test alone listed 7 and 3 ordinary stars (four of the first night's had drifted to the edge of the
frame). S033 read 4.3 and 5.9, and the field's known short-period variables 3.4 or more, on both nights. A higher
level (3.0) would have dropped only three ordinary stars from the first night and none from the second, and S033
reads as low as 2.7 to 3.0 on the first night, depending on which frames are in. So the level stays 2.5.

**Stars at the frame edge (2.4.0).** On the frames where a star's sky ring runs past the edge of the frame (the
field drifted it there), the second test leaves that star's points out: it is judged by its own errors only on the
frames where it is clear of the edge, about its own middle value there. A star clear of the edge on fewer than 10
frames, or on under a third of its frames, is not judged by this test at all. Its scatter, its light curve and the
3 × normal test keep every point. Such a
star gets the caution *at the frame edge on N frames (not judged by its own errors there): check its light curve*
in the **Check first** column. On the first S033 night, four of the seven ordinary stars the second test listed
were such edge stars.

On a short run the level rises by itself, because χ²ν scatters more from noise alone when there are few points: a
star needs at least 1 + 5 × √(2 / (n − 1)) on n points, which is 3.36 on 10 points and 2.89 on 15 (a scan of stacks
often has 10 to 30); from 24 points up the level stays 2.5. The header under the page title says *(more on short
runs)*.

Before 2.4.0 the error bars had no floor, so on the brightest stars they read low, and a bright star of low amplitude
could read under the level (each point was capped at 5 σ of the too-small error bar). The widening above and the
error floor together fix it. On the 13–14 Nov GSC 03308-00462 night the scan lists a few more bright stars than
before, which you review like any other suspect.

**Saturated** means the star's raw core reached **raw sat ADU** on 2 or more frames (or it was near saturation on the
reference frame). A star clipped on one frame only (a cosmic ray or a hot pixel can do that) is still a suspect,
with a caution. The log counts both.

**Crowded** is worked out from how much of each neighbor's light falls inside the star's aperture, using every
detected star and the catalog stars on the frame. At 1 % or more of the star's own light, the star is left out (when
the box is ticked). At 0.2 % or more, every star that is kept gets a **blended neighbor: check** caution: with the
box ticked that is a star between 0.2 % and 1 %; with it unticked, or for a watch star, any star at 0.2 % or more.

The **Period search (days)** range is Discovery's own; it does not change the Variables Output page's range. After a
scan, change a box and press **Enter** (or click into another box): the suspects' periods are searched again over
the new range, without scanning again. The busy bar says **Searching the suspects' periods over 0.02–20 d…**
meanwhile, and the status line then says **✔ Period search 0.02–20 d done.** Before a scan, the range is kept for the
next one.

## Run the scan

1. Press **Scan field** (top right). It is grayed (2.4.0) until the frames are calibrated, while the aperture boxes are
   not in order (chapter 8) and while a job runs; hover over it to see why. A settings box that is not a number stops
   the scan with a message that names the box, for example *Check the scan settings: Detection threshold (σ) is not
   a number. Type a number in that box.*
2. Wait. The busy bar at the bottom of the window (chapter 3) says **Scanning 412 stars in 38 frames…**, then
   counts the frames, for example **Field scan… 12 of 38, about 1:20 left**. Each frame is calibrated, aligned and
   every star measured, so a scan takes about as long as a photometry run with many stars. **Cancel run** stops it.
3. When the scan ends, SHOBS-P opens the Output step, now the **Output – Field scan** page, and the status line says
   *"Field scan: N suspect(s)."* The log says how many of them are suspects by their own error bars only.

Before measuring each star's scatter, SHOBS-P lines its light curve up across any meridian flip or rotator move,
so a flip cannot pass for a variable star. From 2.4.0 it does the same across a re-center: the field moved by at
least 20″ and 10 pixels between two frames with no flip, and stayed there for at least 5 frames (chapter 12; the
same test as a photometry run). The Log says how many and how far, and the text above the scan's table says, for
example, *Each star's light curve was lined up across 1 re-center first.* A move that held for fewer than 5 frames
(the end of the night, or one bad alignment) is not a segment; the Log says so in one plain line (*The pointing
moved at frames 95–97 (64″) but held for fewer than 5 frames …*). Without a plate scale (no solve, empty Optics
boxes) re-centers are not looked for, and the text above the scan's table says so. On an alt-az mount there are no flips: the frames are aligned following
the field rotation.

### Scan stacks of frames (optional)

After a scan, the Photometry page shows the same **Stack row** as the other modes (chapter 8, "Stacking when comps
are weak"). Discovery has no comps, so its line is never orange; it only offers stacking, for example *"Stacking
(optional): stacks of 6 frames (18 s each); 60 frames → 10 points. Time cap 5.0 min: a stack hides events faster than
itself."* Stacking lets fainter stars into the scan, but a stack of 5 minutes cannot show an eclipse or flare shorter
than that.

To scan the stacks, set **Stack N** and press **Stack**. SHOBS-P makes the stacks, then runs the field scan on them
instead of the single frames. A scan needs at least 10 stacks; with fewer, **Stack** says *"That makes only K stacks;
a field scan needs at least 10. Use a smaller N: N = 4 is the largest that gives 10 or more."* The per-frame scan is kept: the **Points** box (**Per frame** /
**Stacked**) on the Stack row switches between the two scans.

![The Discovery Photometry page with the optional Stacking line](img/20-discovery-stack-row.png)

## Read the Field scan page

The hint under the title sums up the scan: the number of stars and frames, how the magnitudes were calibrated (for
example *"on the catalog V … scale (zero point from n field stars, ± 0.012; untransformed)"*), and how many stars
are suspects, by either test. If none are, the ten nearest misses are listed as **~1**, **~2** and so on.

![The Field scan page after a scan](img/20-field-scan-output.png)

Under the table the buttons sit in labelled groups, as on the other Output pages:

| Group | Buttons |
|---|---|
| **Marks** | **Mark suspects on image**, **Mark on image**, **Hide known variables** |
| **Suspects** | **Watch selected star**, **Add as suspect**, **Remove added suspect**, **Known variables measured…** |
| **Checks** | **Check neighbors…**, **Outside data…** (from 2.4.0) |
| **Results** | the save and export buttons, and **Back** |

**Suspects** and **Checks** share one row; on a narrow window a group wraps onto a second line.

### The plots

- **Scatter vs brightness** (left): every star, scatter against magnitude, on a log scale. The blue line is the
  typical scatter. Suspects are red circles with their rank number; known variables are orange squares; saturated
  stars are gray ×. Click a point to see that star; click it again to clear the selection. You can also pick several
  stars on the plot (chapter 21).
- **The selected star's light curve** (top right): red for a suspect, blue otherwise. Dashed purple lines mark a
  flip, rotator move, re-center or gap.
- **Lomb-Scargle periodogram** (bottom right): the red line is the best period. Periods longer than about half the
  data span are grayed (*"longer than the data can test"*).

### The table

| Column | Meaning |
|---|---|
| **#** | Rank by how far the star stands over the nearer of the two Suspect levels. **~1, ~2** are near misses; **W** are watch stars. Stars you add by hand come last. |
| **Star / position** | SHOBS-P's label (`S012`), the catalog name if any, and RA/Dec when solved. |
| **Mag** | Magnitude on the catalog scale (or instrumental if unsolved). |
| **Scatter** | The star's scatter in magnitudes, robust against outliers. |
| **× normal** | Scatter divided by the typical scatter at that magnitude. |
| **χ²ν × normal** | The star's χ²ν against its own error bars, divided by the typical χ²ν at that magnitude that night. |
| **Suspect by** | Which test made it a suspect: **scatter**, **own errors**, **both**, or **by hand** (Add as suspect). |
| **Nights** | **Suspect again (N nights)** when the same star was a suspect on other nights of this field (N counts tonight). Empty the first time. |
| **Best period (d)** | The best Lomb-Scargle period. **no period (drift)** means the best peak sat at the long end of the search: a slow drift, not a period. **no period (longer than the data can test)** (from 2.4.0) means the best peak lies in the periodogram's gray zone, longer than half the star's run of data: the number would mean little (a 0.32 d "period" on a 2-hour run), so none is given; the suspects CSV leaves the period blank for it too. **at the short end: search shorter** means it sat at the short end. |
| **B−V** | Color, when measured. |
| **Check first** | Reasons to doubt the suspect (below). |
| **VSX** | **KNOWN (VSX): name type**, or **not in VSX or SIMBAD — possible new variable**. When VSX could not be reached it reads **VSX not reached — possible new variable** (only SIMBAD was checked; solve and scan again later). |

Click a row to draw that star. You can select several rows. Click the selected row again, or press **Esc**, to clear
the selection.

> **Tip:** The period search range comes from the **Period search (days)** boxes in **Scan settings** (0.02 to 20
> days by default). See "The scan settings" above. From 2.4.0 the search follows the known period: when a known
> variable in the list has a VSX period outside that range (or right at its edge), SHOBS-P searches that one star
> again over a range that holds its VSX period, and a plain line under the table says so, for example **Searched over
> a wider range to cover the VSX period: V1 0.9 d (0.02–1.1 d).** Only that star's **Best period** and periodogram
> change; the scan's range and the other stars stay as they are. A VSX period longer than half the scan (under two
> cycles) cannot be tested by any range; the line then reads **VSX period too long for this scan to test (under two
> cycles): …**. There is no ⚠ and no button any more.

### Check first

The **Check first** column lists warnings that often explain a suspect away:

- **near saturation: check linearity**: the star's peak came close to saturation in some frames.
- **clipped on 1 frame: check linearity**: the star's raw core reached saturation on one frame (or a few, for a star
  not counted as saturated).
- **blended neighbor: check**: a neighbor's light reaches the aperture (see "The scan settings").
- **Searched over a wider range to cover the VSX period: …** / **VSX period too long for this scan to test …**
  (a plain line under the table, from 2.4.0): see the Tip above.
- **change begins at flip: check** / **change begins at re-center: check** / **change begins after a gap: check**:
  the light curve changes level at a flip, rotator move, re-center or gap, which points at the instrument rather
  than the star.
- **noise begins at flip: check** / **noise begins at re-center: check** / **noise begins after a gap: check**: the
  same for a jump in noise.

### Add a suspect by hand

You may judge a star suspect by eye that neither test flagged (S033 itself was found that way). Click it on the
scatter plot (or pick several), then press **Add as suspect**. It joins tonight's suspects at the end of the list,
**Suspect by** reads **by hand**, its period is searched like the others', and it is kept in the night's suspects file
(below). A star that is already a suspect says *"Already a suspect."* To take a star you added by mistake off the
list, select its row and press **Remove added suspect**; the scan's own suspects cannot be removed (a new scan would
find them again).

### The Checks group: neighbors and outside data

The **Checks** group holds two tools for the selected star (from 2.4.0). Both report; neither changes a number.

Select a star and press **Check neighbors…** to see its light curve beside its close companions (inside
the aperture plus sky ring) and its look-alikes (stars within ±0.5 mag, nearest first), all from this night's scan,
with each one's power and amplitude at the suspect's period (the scan's own period when it found one). **Save to
suspects file** keeps the result in the night's suspects file (a suspect only). A suspect whose neighbors share its
signal is most likely instrumental. See [21. Check a suspect](21-check-a-suspect.md#check-the-neighbors).

Press **Outside data…** to ask ZTF, TESS, ATLAS and Gaia DR4 what they hold at the star's sky position. The answer says what
each survey found and whether it agrees with the star's period (the same period within 1 %). The star needs a
sky position (a solved field). Both buttons are gray until a star is selected. See
[21. Check a suspect](21-check-a-suspect.md#outside-data-ztf-tess-atlas-gaia).

### The suspect kinds

**Mark suspects on image** switches to the Photometry page and draws numbered squares on the suspects. With rows
selected in the table, it marks only those (**Mark N selected on image**). The style of each square says its kind;
hover over it for the reason:

- **Possible new variable** (bright magenta): not in VSX or SIMBAD, and nothing to check first. When Gaia DR4 flags
  the star as variable, the reason says so, for example *Gaia DR4: variable, short-timescale (Outside data gives its
  period)*. It stays a possible new variable: new means new to VSX, and **Outside data…** shows what Gaia found.
- **Known variable (VSX/SIMBAD)** (pale purple).
- **Suspect to check first** (tan): it has a **Check first** warning.
- **Unchecked (no sky positions)** (gray): the field was not solved.

Tick **Suspects only** in the **View** box to hide everything else on the image. Press the button again (now
**Clear suspect marks**) to remove the marks.


### Known variables

- **Known variables measured…** lists every VSX and SIMBAD variable in the frame and what the scan saw for each, in
  the column **In this scan**: **VARIED: a scan suspect**, **steady tonight, within the noise**, **somewhat more
  scatter than normal**, **measured on too few frames**, **saturated: clipped, so not usable tonight**, or **not
  measured: …** with the reason: *too near the frame edge*, *left out as crowded* (untick **Leave out crowded
  stars** to measure it), *left out by hand (Exclude)*, *fainter than the brightest N stars the scan measured* (raise
  **Most stars to measure**), or *not detected on the reference frame*. It is a quick way to see whether your setup
  catches the variables you know are there. From 2.4.0 each star has **one row**: when VSX and SIMBAD (or two VSX
  entries) list the same star, the row carries every name ("GSC 03308-00462 / ATO J041.8228+50.7518") and both
  sources, and the count above the table counts it once.
- **How a scan star is tied to a known variable** (from 2.4.0): by position **and** brightness. The star must sit
  within 2.5 × the seeing (FWHM) of the catalog position, at least 4″ and at most 8″ (never under 3 pixels), and its
  magnitude on the scan's catalog scale must fit the variable's range in VSX: no more than 1.5 mag brighter than its
  maximum, and no more than 1.5 mag fainter than its minimum. With no minimum in VSX, the faint side allows 1 mag
  more, from the maximum; with only a "fainter than" minimum (*<14.0*), the faint side is not tested. The 1.5 becomes
  3 mag when either the scan's band or VSX's is blue or red (B, U, I, Sloan u′ i′ z′, photographic) or the star is a
  red long-period variable (VSX type M, SR, SRA–SRD, SRS, L, LB, LC or LPV), whose G, r or R runs magnitudes brighter
  than its V. A VSX range in a band far from both (J, H, K, …), or with no band, and SIMBAD entries (which have no
  magnitude) are judged by position alone, as are saturated stars and a scan whose magnitudes have no catalog zero
  point (instrumental). Each catalog entry is judged by its own position and its own range: when VSX and SIMBAD list
  the same star, it is judged by its VSX range. When two different VSX variables sit closer together than that radius,
  each is judged on its own, and when both are measured each marks its own star (their row splits into two, one per
  star). Each known variable marks one scan star: its nearest one that fits. Before 2.4.0 any star within 8″ was
  taken: in a crowded field at 0.27″ per pixel that tied an r 18.8 EW (ZTF J051915.07+374302.0) to S286, a V 15.8 star
  5.4″ away, and the window called the EW "steady tonight". Now that row reads, for example, *not measured: S286, 5.4″
  away, is a brighter star (V 15.80; this variable is r 18.80 at its brightest), so it was not taken for this one; the
  variable itself: fainter than the brightest 800 stars the scan measured …*, and S286 keeps its own status in the
  table (it is not marked as known). The other way round matters more: a real new variable a few arcseconds from a
  much brighter or fainter VSX star is no longer labeled known.
- **Hide known variables** removes known variables from the table, the plot and the marks on the image, so the new
  ones stand out. From 2.4.0 it is ticked when the page opens, and the count stands beside it: *1 known variable
  hidden*. So an empty table with *2 known variables hidden* means the scan worked and found only stars already in the
  catalogs. Untick it to see them. A known star you added by hand stays listed. Their rank numbers are kept, so the table may jump from #1 to #3, matching the marks on the image.
  It also works when the field's variable-star check finishes after the scan.

## The night's suspects file and Suspect again

When the scan ends, SHOBS-P keeps the night's suspects beside its results, in the Input page's **Output** folder:
`<field>_<filter>_<date>_SHOBS-P_suspects.json`. It holds each suspect's label, its **Gaia ID** (DR3 or DR4, in the field `gaia_dr3` whichever the release; its lasting
name, when the field was solved with Gaia), position, magnitude, scatter, both test values, why it is a suspect and its
best period, and whether the scan was on the frames or on stacks. **Add as suspect** writes the file again, and so
does a new period search (Enter in the period boxes). A new scan of the same night replaces it, but the stars you
added by hand to the night's file come back as **by hand** suspects (the log names them, and any not found in the new
scan). The file always goes to the Output folder the scan started with. From 2.4.0 its name starts with the **field
folder's** name (the folder that holds the night folders, for example *GSC 03308-00462*), else the Star ID. The log says, for
example, *"10 suspect(s) kept in GSC_03308-00462_TG_14-NOV-2026_SHOBS-P_suspects.json; 1 were suspects on other
nights of this field too."*

For **Suspect again**, SHOBS-P reads the suspects files of the field's other nights: the night's Output folder sits in
its night folder, which sits in the field's folder (for example `W:\Variables\GSC 03308-00462\13Nov26\Output`), so the
other night folders of `GSC 03308-00462` are searched. The same star is matched by its Gaia ID (only between two IDs of the same release: DR4 numbers its stars afresh), or within 3″ when
one of the nights has no Gaia ID. A file of the same night (another filter's Output folder, or a copy) is never
counted as another night. Discovery still judges each night on its own: a repeat is a flag, never a test.

With no Output folder on the Input page, no file is written; the log says that **Suspect again** cannot be checked on
another night.

## Save the results

The **Results** row holds the buttons below. Before the first scan the page shows them grayed (2.4.0; hover over one:
*Scan the field first (Scan field on the Photometry page).*); they come live when a scan lands.

- **Save plot PNG…**: the three plots with a one-line summary, `<field>_<filter>_<date>_SHOBS-P_scan.png`
  (from 2.4.0 `<field>` is the field folder's name, the same as in the night's suspects file: the folder that holds
  the night's folder, as in `W:\Variables\<field>\<night>\Output`; otherwise `field`. A Star ID left over from
  another mode no longer names Discovery's files).
- **Save CSV…**: one row per measured star (position, magnitude, scatter, expected scatter, excess, excess χ²ν,
  suspect rank and kind, period, VSX name).
- **Export suspects CSV…**: one row per suspect, with both test values, why it is a suspect, its Gaia ID, how many
  nights it was a suspect, color and VSX period, `<field>_<filter>_<date>_SHOBS-P_scan_suspects.csv`.
- **Export all light curves CSV…**: every star's light curve, one row per star per frame,
  `<field>_<filter>_<date>_SHOBS-P_scan_lightcurves.csv`.
- **Back** returns to the Photometry page. (From 2.4.0 it is the only **Back** on this page; a second one under the
  Results row is gone.)

See [21. Check a suspect](21-check-a-suspect.md) for what to do with them.

---

Previous: [19. Reports](19-transit-reports.md) · Next: [21. Check a suspect](21-check-a-suspect.md)
