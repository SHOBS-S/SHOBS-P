# 11. Check your comparison stars

Every magnitude you report is measured against your comparison stars. If one of them is quietly variable, or sits on a dust shadow in the flat, it puts its own changes into your target's light curve. SHOBS-P gives you two tools to catch that and fix it without reducing any night again: **Comp health…** and **Use comps…**, both in the **Comps** group of the Output page.

## Spare comps: measured just in case

When the image is solved, each run also measures up to eight **spare comps**: catalog stars near your comps' brightness that are not known variables. You do not pick them. They show on the Photometry image as small light-blue diamonds (**◇ Spare comp** in the legend).

Spares cost nothing on the night, and they give you choices later. If a comp turns out bad after ten nights, you can swap in a spare that was measured on all ten.

If the field is thin, SHOBS-P widens the brightness window to find spares and says so in the log. Such spares can be much fainter than the target. Treat them with care (see below).

A spare is measured only when the image shows its star where the catalog puts it, or a star of the right brightness close by. In the corners of a wide field the catalog position can be off by most of the aperture; from 2.4.0 such a spare is centered on its star, or left out (the log counts it as *not found where the catalog puts it*). Before, it could be measured beside its star in some frames, and jump by half a magnitude.

## Comp health

**Comp health…** measures each comp, each spare and the check star against the average of the *other* stars in the same frame. Clouds and airmass affect all stars alike and cancel out. What remains is each star's own behavior.

1. On the Output page, press **Comp health…**.
2. The **Comparison star health** window opens with a plot and a table.

With two or more nights, the plot shows each star's nightly median, relative to its own overall median. A steady star is a flat line. Spares are drawn dashed. With only one night loaded, the plot shows each star through the night instead, and a purple dashed line marks a meridian flip.

Click a row in the table to highlight that star's curve.

![The Comparison star health window for a multi-night series, with some spares marked SUSPECT](img/11-comp-health.png)

### The table

| Column | Meaning |
|---|---|
| **Star** | The star's name |
| **Role** | comp, spare or check |
| **Night offset** | How far the star's nightly level moves (mag) |
| **Scatter in night** | The star's typical scatter within a night (mag) |
| **Drift in night** | Its steady drift from the start to the end of a night against the other stars (mag, + = fainter), a jump at a meridian flip not counted; the largest over the nights (from 2.4.0). **—** for a run under half an hour or 12 points |
| **Flip step** | Its jump at a meridian flip |
| **Both pier sides** | Whether it reads the same on both pier sides, over all nights with a flip |
| **Nights** | Nights it was measured |
| **Over linear limit** | Frames where its brightest raw pixel reached the **linear ADU** limit, for example `⚠ 12 of 99 frames` (chapter 8). Without a linear limit set, the column is **Over saturation** and counts against the saturation level. **—** for nights measured before 2.2.19, which kept no per-star peaks |
| **Pixel (x, y)** | Its median position on the frames |
| **From target** | Its distance from the target in pixels (does not change with framing) |
| **Verdict** | SHOBS-P's judgment |

### Verdicts

- **steady** — good. On one night: **steady tonight (one night)**.
- **steady on each side, but steps … at the flip (one night)** — it moves by more than 10 mmag at the meridian flip, too little (or too uncertain) to call it SUSPECT (from 2.4.0; before, the verdict said *steady tonight* while the pier-side column did not). Usable, but a spare that is steady on both sides is better.
- **SUSPECT: drifts … through the night** — one night only (from 2.4.0): it drifts steadily by more than 15 mmag from start to end, more than twice what the steadier quarter of the stars do, and by more than 4 times its own error. The scatter hardly shows this, and on a transit night it moves the depth and Tc. Often the flat or the star's color. Swap in a steady spare with **Use comps…**. (The number shown can end a little under 15 mmag: it is measured again once the other SUSPECT stars are out of the reference.) With several nights loaded the drift is shown in its column but not judged: the night-to-night verdict stands.
- **over the linear limit in 12 of 99 frames (left out of those nights)** — the star's brightest raw pixel reached the linear limit, where the camera's response bends, so it is not called steady whatever its scatter (from 2.4.0). A comp over the limit in any frame of a night is left out of that whole night (chapter 8). Without a linear limit set, the verdict reads **over the saturation level in …**. A SUSPECT verdict follows after a semicolon when the star also drifts or jumps.
- **SUSPECT: drifts night to night** — its level moves between nights more than the others'. Replace it.
- **SUSPECT: jumps … at the flip** — it changes at the meridian flip while the others do not. Often a flat-field problem at its position on one side of the pier.
- **SUSPECT: noisier than the others tonight** — scatter over the night's floor and over 1.5 × the other comps' typical scatter: perhaps a faint star, a close neighbor, or a bad pixel. The floor is twice the scatter of the steadier quarter of the night's stars, between 7 and 10 mmag (from 2.4.0; before, always 10, so a comp at 9 mmag beside others at 4 passed). From 2.4.0 the comp survey uses the same test (and compares each comp with the spare stars too) before it suggests S1–S4 (chapter 8), so Use suggested comps should not load a star that gets this verdict for noise, except when fewer than three steady comps exist (the suggestions line then says so) or, rarely, because the survey reads fewer frames than the run.
- **pair drifts; add a 3rd star to tell which** — with only two stars, SHOBS-P can see that they disagree but not which one is at fault. Add a spare or a third comp. (On one night the same pair reads **one night; steady pair** or **one night; pair jumps at the flip, add a 3rd star to tell which**.)
- **too few points** — not enough data to judge.

Each star is put on its own zero point before the others are averaged, and the stars that make up the reference are chosen night by night (a star in most of a night's frames counts for that night). From 2.3.4, a star missing from part of a night therefore no longer shifts the other stars' level for that night (before, a comp on half the frames of one night could fake a 0.05 mag night offset in all the others).

When a star is clearly SUSPECT, SHOBS-P leaves it out of the reference for the others and says so (**Left out of the reference so their drift does not echo in the steady stars: …**). Otherwise one bad star makes all the good ones look as if they drift the other way.

On an alt-az mount there are no pier sides or flips, so **Flip step** and **Both pier sides** have nothing to show. The pier-side line under the table names the stars that read the same on both sides of the pier (good comps for a campaign with meridian flips) and those that step at the flip. A star whose verdict is SUSPECT is not named among the good ones (from 2.4.0). If the target steps at the flip while steady comps do not, look at the field position (flat, a ghost, a bright star's halo) rather than the comps.

### Watch a spare

If a spare looks interesting, select its row and press **Watch selected spare**. It becomes a *watch star* with its own light curve (Output page, **Watch stars…**). Only spares can be added here: comps and the check star are already measured on every run, so from 2.4.0 the button is grayed until a spare's row is selected (its tooltip says why). A star is a comp or a Watch star, never both (chapter 10, "Comps you clear stay cleared").

## Use comps: change the comps without reducing again

SHOBS-P stores each comp's and spare's measurement in every frame. **Use comps…** recomputes every point of the series from a different set of comps, in seconds.

1. On the Output page, press **Use comps…**.
2. The **Comparison stars in use** window lists every comp and spare with its **Catalog mag**, **Nights measured** (for example `7 of 8`), **Night offset**, **Scatter in night** and **Comp health** verdict (SUSPECT in red). When a night has a meridian flip, a **Flip step** column (from 2.4.0) gives each star's jump against the other stars at the flip, for example `+65 mmag` (the largest over the nights; `—` when it could not be measured). Two comps that step opposite ways cancel while both are in use; leave one out and the Transit fit may need a flip step.
3. Tick the stars you want in the comparison. Untick a SUSPECT comp; tick a steady spare measured on every night.
4. Press **Apply**. It is grayed while no star is ticked (from 2.4.0), and, like **Back to the original comps**, while a
   step is running.

![The Comparison stars in use window for a ten-night series](img/11-use-comps.png)

The light curve, period and summary update. If the series has a file, it is saved with the new choice. The log lists the comps now in use, and nights you add later use the same choice.

The Photometry page follows the choice too: its comp rows and markers change to the comps in use. The comps you left out are still measured on every new night, as spares, so choosing them again later never leaves a night without them (chapter 8).

To return to the comps the nights were reduced with, open **Use comps…** again and press **Back to the original comps**, then **Apply**.

Things to know:

- Pick stars measured on **every** night, in every frame. From 2.4.0 each night has one comp set: a chosen comp that is missing from any frame of a night (off the frame edge), or over the linear limit in any frame, is left out of that whole night, and the log names it. A frame where a comp gave no light above the sky (a cloud) does not count: that frame alone gets no comparison. The linear limit used is the one on the page now, for every night of the series when you press **Use comps…** or remove a comp, so an older night from another camera can lose a comp by tonight's limit (the log names it). A night where a chosen star was never measured at all gets no magnitudes (flag `nocomp`), as before.
- **A series comp that is off tonight's frame.** From 2.4.0 the comp keeps its name and magnitude in its row (the row says **not on this frame tonight**) and is simply not measured that night; it is back the next night the frame holds it (chapter 10). Nights measured with different comp sets are compared here like any others.
- **A comp that drifted off the edge.** From 2.4.0 the suggested comps (green rings S1, S2 …) never include a star that the night's drift takes out of the safe edge margin (chapter 8, "How S1–S4 are chosen"), and a star you pick yourself says so on its Stars panel line. If a comp you picked did drift off the edge in some frames, the comp set changes partway through the night; untick it here to measure the whole night with the same comps.
- **Dropping a comp that cost frames.** If the run skipped frames because every comp was lost in them (for example a one-comp night whose comp drifted off the frame edge) and your new choice drops those comps, Use comps only recalculates frames that were measured. When that night's frames are in the Lights folder and its image is loaded, the status line says so in a plain line, for example *"Comps in use: C1, C2. 6 skipped frames can be measured now:"*, with a **Measure skipped frames** button beside it (2.4.0; the Photometry page's line has the same button). Nothing is measured until you press it; it then measures the skipped frames with the comps now in use and adds them to the night (on a stacked night it first switches to **Points: Per frame** and drops the stacks; its hover note says so). When the frames are not here, the line keeps its ⚠: *"⚠ N frames … were skipped because of …, which is no longer a comp — open that night's frames and Run photometry again to measure them."* (chapter 8).
- Every chosen star needs a catalog magnitude. If one has none, you get **No catalog magnitude for …**, which also says what to do: type its magnitude in the **Catalog mag** column, or untick the star. You can type
  one in its **Catalog mag** box (below).
- The check star cannot be a comp.
- Colors (B−V) stay tied to the comps each night was reduced with.
- Spares from a widened window are marked in the **Role** column with how much fainter than the target they are. Their noise can dominate the ensemble. Prefer comps within about a magnitude of the target.

### Correct a catalog magnitude

The **Catalog mag** column is editable, for every comp, every spare, and the check star (its row says **check (not a
comp)**). Use it when a star's catalog value is wrong, or when you want the value from another catalog than the
campaign's:

1. Type the new magnitude in the star's **Catalog mag** box.
2. Press **Apply**.

Every point that used that comp shifts by the change in its comps' catalog mean; nothing is measured again. The new
value is used for the whole series, the Photometry page's boxes for the same star follow, and an open series file is
saved. The log lists each change, for example "Catalog magnitudes changed for the whole series: … 8.711 → 8.728. 412
points re-derived (shift +0.0042 mag)." A box that does not hold a number gives **"…" is not a catalog magnitude**.

The Photometry page offers the same change when a catalog disagrees with the series: **Series magnitudes…** → **Use new value**, which also keeps a backup of the series file first (chapter 10, "The series' magnitudes win").

> **Tip:** Changing comps changes your magnitudes. Do it before you report, and report the whole series with one comp set. The AAVSO report names the comps actually in use.

## The ensemble zero-point warning

An ensemble of comps is only as good as its catalog magnitudes. If one comp's catalog magnitude is off, the whole ensemble shifts the target's level. SHOBS-P checks this: it compares the level your chosen comps give with the level from the comp(s) nearest the target's brightness, night by night.

When they differ by more than 0.025 mag, you see a caution on the Output page (and in **Comp health…**; on a Transits night it is a plain note instead, see below):

> ⚠ Ensemble zero point: the 4 comps in use put the target off the level the comp(s) nearest its brightness give (…) by more than 0.025 mag (…). Compare both sets in Use comps… before reporting.

The Log line names the comps that are far from the target's brightness and says which way, for example *In the chosen set 000-BMP-362 is more than 1 mag brighter than the target; comps far from the target's brightness can shift the zero point …* (before 2.4.0 it always said *Comps much fainter than the target*, even when the comp that moved the level was brighter).

**On a Transits night** this is a plain Log note, with no ⚠ and no Findings panel (from 2.4.0): *… the 3 chosen comps put the target 0.040 mag fainter than the comp(s) nearest its brightness (…) do. A plain note: a transit's depth and Tc are measured relative to the night's own level, so this changes neither.*

What to do:

1. Open **Use comps…**.
2. Try the set without the comp that is far from the target in brightness or color, and **Apply**.
3. Compare the light curves and the check star. Keep the set that gives the flatter check star and the smaller night-to-night spread (shown under the night table).

The caution does not stop you from reporting. It tells you the answer depends on the comps, which is worth knowing.

---

Previous: [10. Build a multi-night series](10-build-a-multi-night-series.md) · Next: [12. Flags and bad data](12-flags-and-bad-data.md)
