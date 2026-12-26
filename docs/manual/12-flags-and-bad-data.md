# 12. Flags and bad data

Not every frame deserves to be in your light curve. A passing cloud, a saturated star or a dewed-up corrector can each make points that are not the star. SHOBS-P *flags* such points rather than deleting them. Flagged points stay in the series, are drawn as gray **×** on the plots, and are left out of the period search and the AAVSO report. You can always change your mind.

This chapter explains each flag, how to change the cloud limit, the dew/haze question, frames taken during a planet transit, how to trim a bad stretch by hand, and pier-side steps.

## Leaving flagged points out

On the Output page, the box **Leave flagged points out (sat, drift, cloud)**, in the **Points** row, is ticked by default. (Before 2.4.0 its label spelled out the rest, which is now its tooltip: flagged points are left out of the period and the report, and planet-transit frames never go in a report.) Leave it ticked.

If you untick it, flagged points go into the period search and the AAVSO report too, each with its flag word in the report's notes. Planet-transit frames stay out of reports either way, and points you trimmed ("Trim a bad stretch" below) stay out of everything either way.

The light-curve CSV (**Save light-curve CSV**) always contains every point, flagged or not, with its flag word, so you can study the flagged points elsewhere.

## The flags

The night table's **Flags** column counts them per night, for example `12 cloud, 3 sat`.

| Shown as | Meaning | What to do |
|---|---|---|
| `sat` | The target's peak reached the saturation level (**raw sat ADU** on the Photometry page) | Shorter exposures next time, or slight defocus. Check that **raw sat ADU** fits your camera. (Frames over the **linear ADU** limit are not flagged; the log and Comp health count them, chapter 8.) |
| `compsat` | A comp's peak reached the saturation level | Choose a fainter comp. |
| `drift` | The target was found farther from its expected position than the aperture radius | Often trailing, wind or a bad alignment. Look at those frames in Blink. |
| `noflux` | No light measured for the target | Usually a frame with no stars (cloud, dome). |
| `cloud` | The comps' light fell more than the cloud limit below the night's median | See below. |
| `smeared` | The comps' light fell like a cloud's, but the target's star in that frame is much wider (1.4 × the night's usual FWHM) or longer than wide (over 1.25 and 1.2 × the night's usual) (nights measured with 2.4.0 or later) | Tracking, guiding or wind spread the light out of the aperture: it was not cloud. Look at the frames on the Blink page. Left out like the cloud frames. |
| `cloud edge` | A point just next to a cloud run, far off the night's level | Left out with the cloud frames. |
| `sky ring cut` | The target's sky ring (out to the **sky-out** radius) runs past the frame edge on this frame, so its sky would be measured on part of the ring (nights measured with 2.4.0 or later; the flag word in the light-curve CSV is `ringcut`). The share of the ring on the frame is kept with the point, and the run's Log names the frames: *⚠ … sky ring runs past the frame edge in N of M frames (frames 31–37; as little as 62 % of the ring on the frame) …*. A frame where the ring only grazes the edge reads *under 1 % of the ring off the frame*. Comp health and the steadiest-spare pick still use these frames (the comps were measured fine). | The field drifted toward the edge: center the target better on the next night (a smaller **sky-out** radius also helps). Unticking **Leave flagged points out** puts these frames back, as for any flag; on the Transit fit page **Refit with flagged frames** puts them back (chapter 17), with a caution. The same edge rule leaves a comp out of the whole night (chapter 8); the target cannot be left out, so its frames are flagged one by one. |
| `dew/haze?` | All stars faded together, smoothly, with a flat sky | See "Dew and haze" below. |
| `in planet b transit` | The frame falls in a known planet's predicted transit | See "Planet transits" below. |
| `trimmed` | You left the point out with **Trim** (from 2.4.0) | See "Trim a bad stretch" below. **Clear trim** puts the night's trimmed points back. |
| `nocomp` | None of the comps chosen with **Use comps…** was measured on this frame. (From 2.4.0 a night has one comp set: a comp missing from any frame is left out of the whole night, so a frame is never measured with only part of the set; chapter 8.) | See chapter 11. |

## Cloud

A cloud dims all the stars, but not quite equally: the target and comps pass under the cloud's edge at slightly different times. So SHOBS-P flags frames where the comps' light drops too far below the night's median.

The limit is the box **Cloud flag: more than … % below the night's median** in the **Points** row (it compares the comps' light with the night's median). The default is 20.

To change it:

1. Type a new percentage in the box.
2. Press **Apply**.

The flags of every night are worked out again. A lower number is stricter (more frames flagged). A higher number keeps more frames but lets more cloud-affected points in. On a night with thin, uniform cirrus, a higher limit can save useful data; on a night with patchy cloud, a lower one cleans up the light curve. Watch the check-star plot as you change it: the right limit is the one that keeps the check star flat.

The limit is saved with the series.

## Dew and haze (transmission loss)

Not all lost light is cloud. When dew forms on the optics, or a uniform haze comes over, *every* star fades by the same amount, slowly and smoothly, and the sky does not brighten. Differential photometry handles that well: the magnitudes stay right, only the noise grows.

SHOBS-P looks for such stretches. It calls them **transmission loss (dew/haze?)**: the question mark is because it cannot be sure that a smooth cloud bank is not to blame.

### The Keep question after a run

When a night has such a stretch, SHOBS-P asks after photometry:

> N frames of … lost light (…, down to 0.94 mag), but every measured star (comps, check, spares) faded by the same amount, smoothly, with a flat sky: transmission loss (dew/haze?), not cloud.
>
> Use these points in the light curve, or leave them out?
>
> “Use these points”: they go into the light curve with larger error bars (0.012 mag added for the scatter measured in that stretch).
> “Leave them out” (the default; also Escape or closing this window): they stay flagged, like cloud.

![The Keep question after a run with dew at the end of the night](img/12-transmission-keep.png)

- **Use these points** keeps the points. Their error bars grow with the light lost: each frame's photon error comes from its own (reduced) light, and scintillation is a share of the light that arrives. Each kept point also gets the extra star-to-star scatter measured in that stretch (the amount the question names), so the errors stay honest even if it was a smooth cloud bank.
- **Leave them out** (the default; also Escape or closing the window) leaves them flagged, like cloud.

If you are unsure, choose **Leave them out**. You can change it later. Each answer is written to the log in one line with the night (the log file adds the time), for example "…: transmission loss (dew/haze?) points left out, flagged (asked after photometry)." or "…: transmission loss (dew/haze?) points kept (asked after photometry): errors follow the reduced light plus the star-to-star scatter there."

If only one star was measured, SHOBS-P cannot tell dew from cloud, so it does not ask: the points are left out, and the log says so.

### Changing your answer later

1. Press **Transmission loss…**. With a night chosen in the night table, that night is used. With several such
   nights and none chosen, a small window asks which night (from 2.4.0; you no longer have to click the night table
   first): pick it in the **Night** box and press **Choose this night**.
2. The message says how many frames, when, how deep, and whether they are now used in the light curve or left out. Answer the question again with **Use these points** or **Leave them out**.

Your answer is saved with the series. If no night has transmission loss at the current cloud limit, SHOBS-P says so.

## Planet transits in a variable's frames

Some variable-star targets host transiting planets (HD 219134, for example). During a transit the star dims a little for reasons that have nothing to do with its variability. SHOBS-P follows a simple rule for such campaigns: **no data while a planet transits**.

In Variables mode, after each run and after **Load series…**, SHOBS-P looks up the Star ID's transiting planets at the NASA Exoplanet Archive, in the background. If frames fall inside a predicted transit, it asks:

> Tonight's run (…):
> 5–6 Oct 2026: 9 frames fall in planet b's transit (frames 05:02–05:25 local time (UTC−4); transit 05:17–06:14 ±1 min).
>
> Leave those frames out (flagged "transit", like cloud)?

- **Yes** (the default) flags those frames `transit`. They stay in the series but never go in a report.
- **No** keeps them.

The message also says what was assumed, for example **T14 not published; 2.4 h assumed**, or **plus 15 min for JD vs BJD** when the target's RA/Dec are not known (the window is widened to be safe).

Nothing is said if the star has no known transiting planet, if no frame falls in a transit, or if the archive cannot be reached.

To check or change it later:

1. Press **Planet transits…**. If several nights have transit frames and none is chosen in the night table, a small
   window asks which night (from 2.4.0): pick it and press **Choose this night**.

If no night has been checked yet, the button runs the check on every night. Your answer is saved in the series file at once.

## Trim a bad stretch

*New in 2.4.0.* Use Trim when part of a night is clearly bad and no flag caught it: trailed frames, a short burst
of cirrus, a tracking jump. Before 2.4.0 the only way was to reject those frames one by one in Blink and run
photometry again.

Trim works on **one night at a time**, and a night must be chosen first. Until then the Trim boxes and buttons in
the **Points** row are gray, dragging on the plot does nothing, and their tooltip says *Choose a night in the night
table first: Trim works on one night at a time.* This holds even when the series has only one night: click it
first.

To trim a stretch:

1. On the Output page, click the night in the night table. The light curve zooms to it and the Trim controls wake
   up.
2. Drag across the light curve from the start to the end of the bad stretch. The **from** and **to** boxes fill with
   the site's local times, and the status line says how many points are inside.
   Or type the times yourself: the site's local clock time (`0042` or `00:42`, in the **Time zone** of the Site box
   on the Input page) or a full JD (`2461329.699`, or `61329.699`). Leave **from** empty to trim from the night's
   start, or **to** empty to trim to its end. Nothing else is accepted: a bare number such as `0.45` or `23` could be
   a clock time or part of a JD, so SHOBS-P asks you to type it one of those two ways instead of guessing.
3. Click **Trim** (or press Enter in either box). **Trim** stays grayed until the span can be trimmed (from 2.4.0): with
   both boxes empty, with a box it cannot read, with no points in the span, or when the trim would leave too few
   points. The words beside the boxes, and the button's tooltip, say which. A **to** time before the **from** time is
   the same span the other way round, and is trimmed as meant.

The trimmed points show as faint gray **×** in a gray band labeled *trimmed*, and the night table's **Flags** column
counts them (`12 trimmed`). Nothing is deleted: the points stay in the series with the flag word `trim`. They are
left out of the period search, the fold, **Time of max/min…**, the AAVSO report, the watch-star light curves and the
comp check, whether **Leave flagged points out** is ticked or not. The light-curve CSV still holds every point,
with `trim` in its flag column. The AAVSO report's NOTES on that night's rows record each trimmed span (JD, the
site's local times and their UTC offset, and the number of points), and so does the report's settings file.

Each **Trim** adds another span to the night. A span only ever trims the chosen night's points, even if the times
you typed run past the night. **Clear trim** puts the chosen night's trimmed points back; other nights keep theirs.
There is no trim across a whole series: choose each night in turn.

A trim belongs to its night and is **saved with the series**. When the series has a file, Trim and Clear trim
write it at once; reopen the series and the trims are still there. If you measure the night again (Run photometry
and add it to the series in place of the old one), the night keeps its trims as long as their points are still
there. If the new measurement has so few good points that the old trims would leave under 20, the trims are
dropped, every point of the night is back in, and a ⚠ in the Findings list says so: trim the night again if it
still needs it.

A trim must leave at least 20 usable points in the night (Trim is grayed, and says how many would be left, until
the span is small enough). To drop a whole night, use **Remove night…** instead.
When the night has both per-frame and stacked points (the **Points** switch, chapter 8), the trim must leave 20
usable points either way, because the trim stays with the night whichever you show: 30 frames left can be only 6
stacks.

> **Caution:** Trim bad data, not inconvenient data. Trim a stretch because you know what went wrong in those
> frames (look at them in Blink), never because the points disagree with the period or the shape you expect.

## Pier side and meridian flips

After a meridian flip, the camera sees the field rotated by 180°. Each star now falls on a different part of the sensor and the flat. Small flat-field errors can then make a step in the light curve at the flip, even though the star did not change.

SHOBS-P finds the flip in each night (from the frames' ROTATOR or PIERSIDE header, or from the image itself) and rings points after the flip with **○** in the light curve. With ROTATOR readings, camera angles within 10° of each other count as one pier side (30° and 37° are one side, 210° and 217° the other), since the angle a solve or the camera software reports can wander a few degrees from night to night without the camera being turned. The **Flip/re-center step** column shows each night's step, with ⚠ when it is large.

**On a variable star (Variables mode, 2.4.0)** the step is never the difference of the target's own medians before
and after (a pulsation at its minimum right after a re-center read as a step of +0.045 ⚠ on GSC 03308-00462 30 Nov).
Where the check star has points on both sides, the step is the **check star's**: it is reduced against the same comps,
so it carries the same instrument step but none of the target's own changes; the cell then says *(check)*, for example
*re-center +0.031 (check)*. Elsewhere the step is read on the target. Both are read **right at the boundary**: a
straight line through the last 8 points before it and one through the first 8 after it, both read at the boundary,
so a star (or a check) that only brightens or fades smoothly across it shows no step. When a side bends within those
8 points (a fast, large pulsation), no step is read there at all. The step counts only when it stands out of its own
noise (3 sigma, more when a side has few points); otherwise the cell says *(check, within its noise)* or *(within the noise)*, with no ⚠, the night is
not held back from the auto-save for it, and **Line up flip/re-center only** does not move that part against the one
before it.

You have three ways to take steps out. Each is a checkbox on the Output page. They affect the plots, the period search and **Export…** files. They do not change the stored points or the AAVSO report.

- **Line up flip/re-center only (keep nights)** shifts the after-flip part of each night to match its before-flip part, and the part after each re-center to match the part before it (see "A re-center without a flip" below). Night-to-night changes are kept. Use it for one night, or when flips happen at different times each night.
- **Pier side as segments** lines up all the frames taken on one pier side with all the frames on the other, across the whole series. Use it for a campaign where every night has a flip. If the pier side is unknown on some nights (no ROTATOR, no PIERSIDE, no flip), those nights are left as they are, and a caution says so.
- **Line up segments (nights, flips, re-centers)** sets every night, every flip segment and every re-center segment to the same level. It removes *all* night-to-night changes, including real ones. Use it only to search for a period much shorter than a night.

If more than one is ticked, **Line up segments** wins over **Pier side as segments**, which wins over **Line up flip/re-center only**. (Before 2.4.0 that box read **Line up flip only (keep nights)**.)

An alt-az mount has no meridian flips and no pier sides, so there is nothing to line up: the **Side** column shows **—**, and **Pier side as segments** says **the mount is alt-az (no pier sides).**

When a series of two or more nights has nights on both pier sides and neither **Pier side as segments** nor **Line up segments** is ticked (a single night with a flip gets no caution: its step is in the night table's **Flip/re-center step** column), a caution tells you how much each side reads against the other and suggests **Pier side as segments**. On a star that changes within a night (a short period against the night's length) the offset read from the light curve means little, so from 2.4.0 that line is a plain note with no ⚠.

The two pier sides of one camera angle are 180° apart. Any other difference means the camera was turned between
nights. From 2.4.0 SHOBS-P says so: **The camera was turned between nights (91° on 1 night, 44° on 1 night): each
angle needs its own flats.** This is a note, not a pier-side caution, and the way to deal with it is a set of flats
for each angle. Leave **Pier side as segments** off for such nights: it would also level the nights against each
other, and that takes out a real change of the star between them. If it is ticked (and **Line up segments**
is not), the note gets a ⚠ and says this.

### A re-center without a flip

Some mounts stop at the meridian, re-center the target and carry on **on the same pier side** (the ROTATOR reading stays the same all night). No flip happened, but the field has moved, so every star sits on other pixels from there on, and the same small flat-field errors can make a step in the light curve.

From 2.4.0 SHOBS-P finds this in each run. A re-center is a **new position of the field that holds**:

- The field moves by **at least 20″ and at least 10 pixels** between one measured frame and the next, with no flip there. Both limits must be passed, so ordinary drift and small dithers split nothing. (The pixels are those of the stored frame.)
- The field then **stays at the new position for at least 5 measured frames**. Those frames, and the ones after them, become a new segment, just like the frames after a flip. One frame that registers far off, or a few frames away and back, is not a re-center: those frames stay in the segment around them, and the numbers are the same as if nothing had moved. No re-center segment ever has fewer than 5 frames.
  A move that held for fewer than 5 frames (at the end of the night, say) is not a segment of its own: from 2.4.0
  one plain line says so, *The pointing moved at frames 95–97 (64″) but held for fewer than 5 frames …*, so you
  know those frames sit on other pixels.
- If the field later **comes back to where an earlier segment was** (within the same limits, on the same side of a flip), those frames rejoin that earlier segment. They do not start a new one. So a mount that moves away and back gives two segments, not three.

The move at a meridian flip itself is the flip, not a re-center.

**SHOBS-P needs the plate scale for this.** It comes from the solve, or else from the Optics boxes on the Input page. When neither gives a scale, re-centers are not looked for at all (pixels alone cannot tell a dither from a re-center), and the status line says so at the end of the run: *Re-centers were not looked for: no plate scale is known (solve the image, or fill the Optics boxes on the Input page).* Solve the image or fill the boxes, and run the night again.

You see a re-center in three places:

- The Log names the two frames and the size of the move: *Re-center: the pointing moved by 64″ (237 px) between 20 and 21 with no meridian flip …* When the field came back to an earlier position, the line ends *… back to where it was earlier in the night. The frames from there on rejoin that earlier segment.*
- The light curve has a **dashed purple line** where it happened; the plot's title key says **┆ re-center**.
- The **Flip/re-center step** column shows its step, for example `re-center +0.050 ⚠`. The ⚠ comes with a step over 0.02 mag, as for a flip.
- With a series open, a night whose re-center step looks like an aperture problem (the check star steps too, or with
  no check star a step far beyond the night's scatter) is **not saved into the series by itself**: SHOBS-P asks
  first, exactly as for a flip step (chapter 9, "This night's meridian-flip step is …"; from 2.4.0).

**Line up flip/re-center only (keep nights)** takes the step out and keeps the nights against each other; **Line up segments** lines the segment up with everything else. A step needs at least 5 used points on each side; with fewer it is not measured (the column shows **—**) and nothing is moved. This can happen when most of a segment's frames are flagged. The same holds for **Line up segments** and the **Check-star correction**: a re-center segment with fewer than 5 points to go by is not lined up by itself; it moves together with the segment before it. In the light-curve CSV the `segment` column of such a night reads, for example, `no flip / before re-center` and `no flip / after re-center` (`after re-center 2` after a second one). The words name the segment: frames that came back to the first position read `before re-center` again.

A re-center is found while the frames are measured. Nights already in a series made before 2.4.0 are not looked at again: run such a night again to get its segment. A frame added later with **Measure skipped frames** joins the segment its own position puts it in (the nearest segment within the limits, on its side of the flip). When that cannot be told (the night was loaded from a saved series, or the frame sits at none of the night's positions), it joins the segment of the frame before it. A stack never spans a re-center.

> **Caution:** As with a flip, on a star that changes a lot within a night the "step" read at a re-center is partly the star changing. A mount that dithers by 20″ or more and then holds each position for 5 frames or more makes a segment of every new position: do not tick the line-up boxes on such a night.

### When the flip step is the apertures, not the star

A step can also come from the apertures landing beside their stars after the flip. SHOBS-P checks each flipped frame's alignment on up to 15 stars' own centers, so this is rare now. After each run it also compares how the comp and check apertures moved at the flip. When they were off their stars together while the target's was not, the log says so:

> ⚠ After the meridian flip the C1 and check apertures were off their stars by about (+3.1, −2.4) px together, while the target's was not: an aperture-placement error at the flip, not a change in the stars …

The check star then looks normal and hides the problem. The line ends with what to do: reject the frames on one side of the flip on the Blink page and run each side on its own. (The light-curve CSV's `comp1_x`/`comp1_y` and `check_x`/`check_y` columns show where the apertures sat.)

Such a night, or one whose check star steps along with the target, is not saved into an open series without asking (chapter 9, "After the run"). A step the check star and comps do not share is taken as the star's, and the series is saved as usual.

> **Caution:** On a star that changes a lot within a night, a "flip step" read from the target's light curve is mostly the star changing. SHOBS-P warns you in that case. Look at **Comp health…** instead: it shows each comp's step at the flip (chapter 11).

## Stars near the frame edge

After a run, SHOBS-P may warn that a comp or the check star sat **near the frame edge or a weak part of the flat**. Such stars can drift out of the good part of the image as the night goes on. The warning says how far in a star must be, for example "comes within 9 px of the frame edge (stars at least 66 px in are safe)". Choose other stars next time if you can. From 2.4.0 no box comes up after the run: the warning is a line in the Log and on the **Findings** list, beside the frames skipped and the comps left out of the night (chapter 8).

When the **check star** leaves the frame in some frames, those frames have no check value. The line says which frames, and it names the spare nearest the check's brightness that stayed farther in all night, for example "check APASS J175240.3+373049 reaches the frame edge (stars at least 66 px in are safe): … The check star was off the frame in 19 frames (194-195, 197-213), which have no check value. A better check star stays farther in: TYC 2620-391-1 (V 12.20), 0.9 mag brighter than APASS J175240.3+373049, at least 194 px in all night (measured as a spare). Pick it as the check next time."

A **spare** near the edge is not shown at all (2.4.0): spares are measured but not used, so there is nothing to do.
The line goes only to the log file (`.shobs_p.log`), for troubleshooting.

## Frames without the target

When the first frames of a night miss the target (the telescope still settling, for example), SHOBS-P makes the first frame that holds it the reference (chapter 8). The run then skips every frame on which the target is off the frame or too near its edge, and lists them at the end: "SZ Lyn not on the frame in 5 of 142 images (frames 1–5); those frames were skipped." When that is more than a fifth of the night, the line starts with ⚠ and adds a hint: a run of frames at the start points to the pointing, scattered ones to tracking or clouds.

When the target is not on the solved reference frame at all, SHOBS-P says how far off it is (from 2.4.0):

- **More than about one field width away**: one line, for example *"✖ The frames are centered at 06:52:08 +18:12:51, 26.4° from ATO J103.0204-08.2002 (06:52:05 −08:12:01). The target isn't in this night's frames. Check the telescope's target coordinates (and the target on the Input page)."* The telescope was sent somewhere else (a wrong entry in its plan, for example). Nothing in these frames can be measured for that target, and rejecting frames in Blink does not help. SHOBS-P says this only when the headers of the night's other frames point away from the target too. When a later frame's header points at the target (the first frame was taken while the telescope was still moving), or the other headers carry no pointing, it looks at the next frames instead, and the log says how far off this one is: *"… (this frame is centered 2.1° from the target, which lies to the north); looking for it on the next 10 frames…"*.
- **Just off the edge**: the log says how far and which way, for example *"… is not on this frame by its plate solution (the target is 4′ beyond the north edge); looking for it on the next 10 frames…"*. If a later frame holds it, that frame becomes the reference as described above.
- **On the frame, but no star there**: *"Target: no star where the plate solution puts …; click the target."*

Even before the solve, when Calibrate has made the reference frame, SHOBS-P compares the pointing in the frame's header (RA/DEC, and the OBJECT name) with the target on the Input page. More than a field apart (and never for less than 1°), the log says so once. The field is worked out from the Optics boxes the same way as the field image's scale (binning and a color camera's 2×2 superpixel included), and a header whose coordinates are for the date rather than J2000 (its EQUINOX says so) is brought to J2000 first: *"⚠ The frame's header says the telescope pointed at 06:52:08 +18:12:51 (OBJECT …), 26.4° from … on the Input page."*

## A frame that cannot be read

A light frame that is damaged or was cut short while it was saved or copied is skipped. The reason is in plain words: *"skipped Light_0037.fit: not a readable FITS file (damaged or cut short)"*. It is said once in the log and once in the report's settings file (*Frames skipped at photometry*), and the Photometry page's skipped-frames line counts it. Other reasons you may see: *an empty file (0 bytes: the save or the copy did not finish)*, *the file is no longer there (moved, renamed or deleted)*, *the file can't be opened (in use by another program, or no permission)*, *the file can't be read (disk or network error)*, *not enough memory to read this frame*, or *could not be read (the error does not show whether the file or the work on it was at fault)*. The FITS library's own wording is kept in the log file only (chapter 24). Copy the frame again from the camera or the capture computer if you still have it; otherwise leave it out.

## Centering of defocused stars

On a defocused (donut) field, the log reports after each run how much each aperture's center jittered from frame to frame, for example "Centering (defocused stars): frame-to-frame jitter of each aperture's center (rms): target 0.12 px, C1 0.15 px, …". Over 0.5 px the line says so, with a ⚠ when a larger aperture is advised: the aperture cuts a different part of the donut each time, which adds noise the comps do not cancel. Try a larger aperture (**Suggest…**). When your aperture is already as large as the one Suggest… gives, the line says so instead: type a larger one if the light curve is noisier than it should be, and keep it for every night of the series.

![The Output page light curve with cloud-flagged points shown as gray crosses](img/12-flagged-points.png)

---

Previous: [11. Check your comparison stars](11-check-your-comparison-stars.md) · Next: [13. Look for a period](13-look-for-a-period.md)
