# 7. Calibrate

Calibration removes the camera's own signature from your lights: the bias pedestal, dark current, and the uneven
illumination and dust shadows that the flat records. SHOBS-P builds a master bias, dark, dark flat and flat (from the
rows you filled in), calibrates the first light so you can see it, and then moves on to the Photometry page by itself.

![The Calibrate page after a successful calibration, with the log filled](img/07-calibrate-done.png)

## Calibrate a night

1. Go to **3 Calibrate** in the sidebar (or press **Next: Calibrate** on the Blink page).
2. Check the **Camera and channel** box:
   - **Color camera**: **Bayer pattern** shows your sensor's pattern (RGGB, BGGR, GRBG or GBRG), and **Channel** is
     usually **green**.
   - **Monochrome camera**: **Bayer pattern** shows **MONO**, and **Filter** shows the filter (from the FITS header,
     or the one you chose).
   - **Color images that are already debayered** (three channels): **Bayer pattern** shows **MONO**, and **Filter**
     shows the channel you chose when you scanned the folders (see "Already-debayered color images" below).

   The two gray lines to the right say what will be reported, for example "AAVSO filter code TG" and "Green
   channel, V comps". Chapter 4 explains the choices.
3. Press **Build masters and calibrate**.
4. Watch the log, and the busy bar at the bottom of the window (chapter 3). Its words follow the steps: first
   **Calibrate: reading the frames' headers… 120 of 300** (from 2.4.0; a few seconds on a network drive, at once
   when they were read before; **Cancel** calls the calibration off), then **Building calibration masters…**, then
   for example **Building calibration masters: median-combining 40 bias frames…** (and the same for the darks and
   flats), then **Calibrating the first light…**. Building masters from scratch can take a few minutes for a
   hundred full frames; reusing saved masters takes seconds. The window stays usable meanwhile.
5. When it is done, SHOBS-P switches to the **Photometry** page by itself and starts solving the image. The status
   bar says **Calibrated and debayered. The image is being solved; …**

You normally do not need **Next: Photometry**: a successful calibration takes you there.

To stop a calibration, press **Cancel**. SHOBS-P stops after the current frame, and any masters you had before are
left unchanged. **Cancel** is grayed while nothing is running (from 2.4.0; hovering says *Nothing is running.*), and
so is **Cancel run** on the Photometry page.

## What happens

1. **The plan.** Before the masters are built, one log line says how the lights and flats will be calibrated, for
   example *"Calibration: lights = light − dark (the darks match the lights' exposure, so no bias is needed); flats =
   flat − dark flat."* Indented notes and ⚠ warnings may follow it (see "Dark flats" below). From 2.4.0 the Input
   page shows the same sentence under the Frames box as soon as the folders are filled (*Plan: lights = …*, chapter
   5), with a short ⚠ line under it when something is wrong.
2. **Masters.** For each of bias, dark, dark flat and flat, SHOBS-P either reuses the master it saved last time, or
   median-combines the raw frames into a new one and saves it in the `SHOBS-P masters` subfolder of that folder. The
   log says which, for example "Using saved master flat …" or "Median-combining 30 flat frames".
3. **Each light** is then calibrated as (light − bias − dark) / flat, with the dark scaled to the light's exposure.
   Without bias frames, the dark flats take the bias's place (below).
4. **The first light** is calibrated and split into its colors (for a color camera), and shown on the Photometry page.
   The other lights are calibrated the same way, one by one, when you run photometry.

The log ends with lines such as:

    Masters ready: bias n=51 saved master, dark n=20 exp=120s, flat n=30
    Preview debayered: green from RGGB, 3120×2080 px. Star positions are on this image.

The line beside the buttons (**No preview yet.** before the first calibration, and again when the Lights or Flat
folder changes) then shows the picture you will work
on, for example "Preview: green from RGGB → 3120×2080 (superpixel)".

**Why the picture is half size (color cameras).** SHOBS-P combines each 2×2 group of the color mask into one pixel
(a "superpixel"), so each color keeps its own pixels and is never mixed with its neighbors. The calibrated image is
therefore half the width and height of the raw frame. This is normal.

## Masters and reusing them

SHOBS-P reuses a saved master as long as nothing it was built from has changed: the same frames (names, sizes, dates
and count), the same **Binning**, and the same bias and dark underneath it. Change any of these and the master is
rebuilt and replaced.

- **Rebuild masters (ignore saved ones)**: tick this to force a fresh stack, for example if you replaced some frames
  and are not sure SHOBS-P noticed.
- **Binning**: masters are made for one binning. If you change **Binning** on the Input page, calibrate again; the
  masters for the other binning stay on disk for later. From 2.4.0 the status line says so at once (*Binning changed
  from 1 to 2: the masters were built at bin 1. Calibrate again to rebuild them at bin 2, or set Binning back to
  1.*), and **Run photometry**, **Scan field** and **Stack** are grayed until you calibrate again or set **Binning**
  back (the masters in use are kept, marked with their bin).
- **One master file**: on the Input page, **Master file…** points a row at one master SHOBS-P built earlier, instead
  of a folder of frames.

**What 2.4.0 changes in your masters.** Three things can change the numbers you get from frames you reduced before:

- *True median for 9 to 15 frames (and other counts that are not a multiple of 8).* Big stacks are combined in batches
  of up to 8 frames. Before 2.4.0 the last batch could be short, so with 9 to 15 frames the last frames counted at up
  to half weight and a cosmic ray in them was not rejected. 2.4.0 makes the batches equal. A master saved by an older
  SHOBS-P from such a count is rebuilt once, and so is every master built on it (a dark on that bias, a flat on that
  bias or dark). The log says why, for example *The saved master bias is not used: built with the older batch median
  (rebuilt once).* Counts of 1 to 8, 16, 24 … are not affected.
- *Binning 2 or more.* Each master now records whether it was binned for a monochrome or a color sensor, so a master
  made before 2.4.0 at Binning 2 or more is rebuilt once (*made before the sensor type was stamped*), and a master
  for the other kind of sensor is never used.
- *A Dark folder with several exposures.* When the darks in one folder have different exposure times, only the group
  nearest the lights' exposure makes the master dark (the group with the most frames when the lights' exposure is
  not known; a group of fewer than 3 falls to the next nearest). The log says which: *The Dark folder holds darks of
  2 exposures: the 20 at 120 s (the lights' exposure) make the master dark; the others (10 at 60 s) are left out.*
  Before, all of them were stacked into one master.

Before using a master, SHOBS-P checks it against the lights. A master of the wrong size or binning cannot be used, and
calibration stops with a message ending "Pick the matching frames, or tick Rebuild masters." Smaller differences are
noted as cautions in the log: a different Bayer pattern, gain, offset, a sensor temperature more than 3 °C apart, a
flat taken at another rotator angle, or a flat more than 30 days from the lights.

From 2.4.0 the commonest cause of a wrong-size master is gone: when the lights come from another camera than the last
lights, the Bias, Flat and Dark flats boxes left over from that camera are emptied before calibration (and Dark,
unless its frames have these lights' size and exposure), and the Input page says so in a plain line. See "Lights from
another camera" in [5. Input](05-input.md). Calibrate itself runs the same check when the Lights folder was not
scanned yet.

## Dark flats

Dark flats are darks taken at the flats' exposure. Many capture programs offer them in place of bias frames. Put them
in the **Dark flats** row on the Input page (chapter 5). The row is optional: with bias, darks and flats and no dark
flats, nothing changes.

What SHOBS-P does with them:

- **Flats**: each flat becomes flat − dark flat, exactly.
- **No bias frames**: the dark flats also stand in for the bias (the camera's zero-exposure offset).
  - With darks that match the lights' exposure, the lights become light − dark exactly, with no warning.
  - With darks that must be scaled, the lights become light − dark flat − (dark − dark flat) × t_light / t_dark, so
    only the darks' own signal is scaled. The log says so in a note under the "Calibration:" line.
  - The log line "No bias frames. That step is skipped." does not appear when dark flats are given.
- **Bias and dark flats both given**: the dark flats are used for the flats, and the bias for the lights and darks.
  The log says *"Bias and dark flats are both given: …"*.
- **Flats that are already calibrated** (for example PixInsight `_c` files): the dark flats are not used, and the log
  says so.

The master is saved as `SHOBS-P masters/SHOBS-P_master_darkflat_bin<b>_<exp>s.fits` in the dark-flat folder and reused
like the other masters; **Master file…** on the row takes this file. A master flat built with dark flats is reused only
with the same dark flats. The log says, for example, "Median-combining 15 dark flat frames" and "Saved master dark flat
in the dark flat folder's 'SHOBS-P masters' subfolder: …", or "Using saved master dark flat …".

**Dark flats in the Flat folder.** Some programs save the dark flats beside the flats. SHOBS-P knows a dark flat by
its IMAGETYP header ('Dark Flat', 'DARKFLAT', 'Flat Dark', 'FLATDARK', 'Dark-Flat', 'dark_flat' and the like, in any
case) or, with no IMAGETYP, by "darkflat" or "flatdark" in the file name. Such frames are never stacked into the master
flat. With the Dark flats row empty, they are used as the dark flats: *"4 dark flats found in the Flat folder (IMAGETYP
or name): used as the dark flats, and left out of the master flat."* Blink's **Flats** view leaves them out too
(chapter 6).

**Dark flats in the Bias row.** The older way, dark flats put in the **Bias** row, still works exactly as before. When
the Bias row's frames say they are dark flats (IMAGETYP), the log adds a note that the **Dark flats** row is now the
place for them.

**No bias and no dark flats.** A dark scaled to another exposure also scales the camera's offset it holds, so the wrong
amount of offset comes off. SHOBS-P warns about it on the Input page (chapter 5) and in the log, for example:

- *"⚠ Darks can't be scaled correctly without bias or dark flats. The darks (110 s) are scaled ×0.5 to the lights
  (55 s), and the camera's offset (pedestal) inside them is scaled too, … Add bias frames or dark flats, or use 55 s
  darks."*
- *"⚠ The flats (0.5 s) get the master dark (55 s) scaled ×0.00909, and with no bias that scales the camera's offset
  too, so the wrong amount of offset comes off and the master flat is wrong. Put dark flats (darks at the flats'
  exposure) in the Dark flats box, or add bias frames."*

And when the dark flats do not match the flats: *"⚠ The dark flats are 2 s and the flats 0.5 s. Dark flats should
match the flats' exposure; … Take dark flats at 0.5 s."*

## 12- and 14-bit cameras and the gain

Many cameras read 12 or 14 bits, and the driver scales the values up to fill a 16-bit file: a 12-bit camera's values
step by 16 (0, 16, 32, …), a 14-bit camera's by 4. EGAIN in the header is the gain of the camera's **own** ADU, so
each stored ADU of such a file holds EGAIN ÷ 16 (or ÷ 4) electrons. Since 2.4.0 SHOBS-P reads the step from the first
raw light and divides EGAIN by it; the log's **Photon noise:** line then adds, for example, *"The frames step by 16 ADU
(12-bit camera scaled to 16 bits), so the header EGAIN 0.243 (per the camera's own ADU) is divided by 16."* Before
2.4.0 EGAIN was used as it is, and such a camera's photon-noise error bars came out 4 times too small (12-bit) or
2 times too small (14-bit); reduce those nights again for the right error bars. A true 16-bit camera (step 1), and
frames calibrated by other software, are not affected.

## Camera binning and the gain

SHOBS-P works out each point's error bar from the photons it collected, so it needs to know how many electrons one
image unit holds. It starts from the camera gain in the headers (EGAIN, in electrons per ADU).

When the **camera** binned the frames (XBINNING above 1), that is not the whole story. EGAIN is the gain of one native
pixel, and capture programs write the same value at every binning. Some cameras (CCDs) **sum** the binned pixels,
and then EGAIN is right as it is. Many CMOS cameras **average** them instead: a stored ADU of a 3×3-binned frame then
holds 9 × EGAIN electrons. Used as it is, EGAIN would make the error bars about 2–3 times too big (and the transit
fit's reduced χ² well under 1).

SHOBS-P tells the two apart from the sky's own noise. Since 2.4.0 it measures the gain from the night's sky (see "The
gain behind the error bars" in [8. Photometry basics](08-photometry-basics.md)); when that is not possible it uses the
one-frame estimate on the reference frame, a lower limit, as before. The log's **Photon noise:** line then adds one
sentence, for example:

- *"The camera binned 3x3 and averaged the binned pixels (the sky's noise says so), so each stored ADU holds 9 x
  EGAIN electrons: about 6.91 electrons per image unit."*
- *"The camera binned 2x2 and summed the binned pixels (the sky's noise says so): EGAIN is used as it is."*
- With no sky estimate: *"The camera binned 3x3; with no sky estimate SHOBS-P cannot tell whether it summed (EGAIN as
  it is, used) or averaged (9 x EGAIN) the binned pixels. If the Transit fit's reduced chi-square is well under 1, the
  camera averaged."*

The Transit fit's settings record then says, for example, *"Gain 0.768 e-/ADU (header EGAIN); camera bin 3x3
averaged, so 6.91 e- per stored ADU used (from the sky's noise)"*. SHOBS-P's own **Binning** box (processing bin) was
already handled correctly, and unbinned cameras, mono or color, are not affected at all. Nights reduced before 2.3.0
keep their old error bars until you reduce them again. With the 2.4.0 measurement the choice is surer: the one-frame
estimate is a lower limit, so a camera that averaged could, on a faint sky, look as if it had summed.

## Changing the channel

To measure another color of a color camera, choose it in **Channel** and press **Apply channel to the preview**. The
image is split again with the new color and you go back to the Photometry page. Nothing is recalibrated, so this is
quick. The image is solved again, because it is a new picture. **Apply channel to the preview** is grayed until the
frames are calibrated (2.4.0), and **Build masters and calibrate** is grayed while a job runs and while the **Lights**
box on the Input page is empty or names a single file instead of a folder (hover over it for the reason: *Choose the
Lights folder on the Input page first.*, or *The Lights box names a file: choose the folder that holds the lights on
the Input page.*).

## Already-debayered color images

When the lights are color images that another program already debayered and calibrated, SHOBS-P skips the debayer and
the calibration for them. The log says **These lights are color images (already debayered and calibrated): the bias,
dark and flat entries are not used for them.** No question is asked.

The **Filter** box chooses the channel: **Green imaging (TG)**, **Red imaging (TR)**, **Blue imaging (TB)** or
**Clear / L (CV)** (luminance). From 2.4.0 the box lists only these four while such lights are loaded. Pick another
one and press **Build masters and calibrate** again to see it in the preview; when the comps' band changed with it
(for example to or from a Sloan band), that calibration solves the image again by itself so the comps get magnitudes
in the new band. While a step is running the **Filter** box is grayed (the channel cannot change under a running
step). The **Bayer pattern** box is grayed and shows **MONO** for these lights, because a pattern would debayer them a
second time; hover over it to see why.

## Questions you may be asked

These questions appear before the masters are built. Each one explains what **Yes** and **No** do.

**Calibration frames in the Lights folder.** Some downloads (MicroObservatory's, for example) put the darks in with
the lights. When bias, dark or flat frames are found in the Lights folder and the matching row on the Input page is
empty, SHOBS-P asks, for example:

> 2 dark frames (60 s) are in the Lights folder, and the Dark box is empty.
>
> Use them as darks? (Yes: used for this run; the files stay where they are. No: the run goes on without them.)

When most of a folder is labeled bias, dark or flat, SHOBS-P takes them all for lights that were saved with the wrong
frame type. Las Cumbres Observatory frames are the exception (2.4.0): the observatory's own label is trusted.

The answer to the question is kept for that folder, so you are asked once. Frames you rejected in Blink stay out. Dark-flats are never
taken as flats (or as darks). A master made by another program in the Lights folder is not used, and the log says why.

**The darks don't match the lights' exposure.** If the darks are more than 3 times shorter or longer than the lights,
SHOBS-P asks (the Input page already warned you, chapter 5):

- **Yes**: calibrate without the dark this time (bias only). A cooled camera's dark current is usually tiny, and the
  bias still removes the pedestal.
- **No**: use these darks anyway, scaled.
- **Cancel**: stop, so you can choose darks closer to the lights' exposure.

**The flats were taken at another camera angle.** If your headers record the rotator angle and the flats differ from
the lights by more than 10° (5° on an alt-az mount), SHOBS-P asks whether to calibrate with them anyway. **No** stops, so you can pick flats
taken at the lights' angle or clear the **Flat** row. On a German equatorial mount a meridian flip does not count as a
different angle (chapter 4).

On an **alt-az** mount without a derotator there is no flip, so readings 180° apart are a real turn; SHOBS-P asks when
the flats and lights are more than 5° apart. With a derotator it never asks: the log says **Flats taken with the
derotator at sky angle …, lights at …°. That is fine: …**

**The Flat folder holds flats from more than one camera angle.** From 2.4.0 SHOBS-P builds the master flat only
from the flats taken at the lights' angle (a meridian flip counts as the same angle) and says so in the log:
*"Flats: 20 of 40 used for the master flat, the ones taken at the lights' camera angle (30°). Left out: 2° (20
files)."* Nothing is asked. A night that used to be calibrated with all the flats can come out a little
different. Only when fewer than 3 flats match the lights' angle does it ask, as before: **Stop** (the default)
stops so you can take or pick flats at the lights' angle; **Use all these flats** goes on.

**The lights look already calibrated.** If the lights were calibrated by another program (file names with `cal` or
PixInsight's `_c`, floating-point pixels, or calibration keywords in the header), SHOBS-P uses them as they are: the
bias, dark and flat are skipped, so nothing is taken out twice or divided in twice, and the log says why (from 2.4.0;
before, it asked each time, and the answer was always Yes). To calibrate them anyway, tick **Calibrate anyway** beside
**Build masters and calibrate** and press it again.

**Some files can't be read.** If a folder holds files SHOBS-P cannot read (RAW, TIFF, JPEG), it lists them, says which
step would be lost (for example *no flat would be applied*), and asks **Calibrate anyway?** with **Stop** as the
default and **Calibrate without them**. If no light can be read, it stops.

## Messages in the log

You may see these after calibration. None stops you; they explain what SHOBS-P noticed.

- **"Calibration: lights = …; flats = …"**: how the lights and flats are calibrated, from the rows you filled in (see
  "Dark flats" above). Any ⚠ under it says what to add.
- **"Flats look already calibrated …: used as they are"**: your flats came from another program already calibrated;
  SHOBS-P does not subtract bias, dark or dark flats from them again.
- **"Meridian flip before frame 222 (30° to 210°) …"**: the rotator reading changed by 180° at a flip. The same flats
  fit both sides. Each star may show a small step at the flip; SHOBS-P lines this up later.
- **"The camera rotator moved during these lights …"**: the camera really turned during the night. One set of
  flats can only match one angle, so expect steps in the light curve there. On an alt-az mount every change over 2°
  counts as a move, never as a flip.
- **"Mount: Alt-az …"** (written when you scan the folders): which mount is used for these lights, and whether it came
  from the headers or the **Mount** box.
- **"⚠ Zenith keyhole: 3 of the 10 frames taken above 85° altitude are smeared … frames 19–21."** (from the
  photometry run, from 2.4.0): on an alt-az mount the field went above 85°, where the mount turns too fast to
  track, and the named frames show it. It is said only when frames up there really are smeared; the altitude
  alone gives no line any more. Look at those frames on the Blink page and reject the bad ones.
- **"The camera binned these frames (XBINNING=2) …"**: your color camera did the binning. Some capture
  programs mix red, green and blue when they bin a color sensor; capture unbinned and set **Binning** in SHOBS-P
  instead. (Not shown for MicroObservatory frames, which are binned by design, or for a monochrome camera.)
- **"The lights carry a plate solution in their FITS headers: Solve uses it directly."**: good news; the solve will
  be quick.
- **"⚠ The FITS FILTER is 'Ha', which SHOBS-P cannot calibrate …"**: see chapter 4, "Filters SHOBS-P cannot
  use".

## When calibration fails

A window says what went wrong. It starts **Calibration failed:**, and the same line goes into the log. The most
common messages:

| Message | What to do |
|---|---|
| **No light frames found: the Lights folder is empty (or holds no FITS files), or every frame is rejected in Blink.** | Check the **Lights** row on the Input page, that the frames are FITS or XISF, and the Blink page. (With the **Lights** box itself empty the button is grayed instead.) |
| **The masters do not fit these lights: …** | A master of another size or binning, or (at Binning 2 or more) a master you chose that was binned for the other kind of sensor (monochrome or color). Pick the matching calibration frames, set **Binning** back, or tick **Rebuild masters (ignore saved ones)**. |
| **… is not a master SHOBS-P built.** | A row points at another program's master. Choose the folder of raw frames instead. |
| **… is a master dark, not a master flat.** (or similar) | A row points at the wrong kind of master. Pick the right one with **Master file…**. |

The full details are always in the log on this page.

> **Caution:** A monochrome camera that writes no Bayer keyword and has no flats is detected from the lights' sky
> background, which needs bias or dark frames (or a bright sky). If SHOBS-P still cannot tell, it asks **Color or
> monochrome camera?** when you press **Scan folders**. If you skipped the scan, **Build masters and calibrate** runs
> its checks first (from 2.3.2), so the question comes then; still check that **Bayer pattern** says **MONO** before
> calibrating, or every frame is split as if it had a color mask.

**A color camera set to MONO** (from 2.4.0). When the flat (or, without flats, the lights' sky background) shows a
color mask while **Bayer pattern** says **MONO**, **Build masters and calibrate** stops before it builds anything and
asks:

> The flat shows a color mask (its 2x2 pixel planes differ by 38%), but the Bayer pattern is MONO.
>
> Calibrating a color camera as monochrome gives wrong photometry: the colors are never separated.
>
> Which camera took these frames?

- **Color camera (RGGB)** sets the pattern to RGGB and goes on. Check that RGGB is your camera's pattern in the Camera
  box; pick the right one and calibrate again if it is not.
- **It is monochrome** keeps MONO and goes on. You are not asked again for this Lights folder.
- **Cancel** (the default) stops, so you can pick the pattern yourself.

When the frames were binned in the camera, the question adds that a color sensor binned 2x2 also looks like this.
Before 2.4.0 this was only a ⚠ line in the log, and the calibration went on as monochrome.

---

Previous: [6. Blink](06-blink.md) · Next: [8. Photometry page basics](08-photometry-basics.md)
