# 4. Before your first night

A few minutes of setup makes every later night quicker: tell SHOBS-P where you observe and with what, and take
calibration frames it can use. This chapter covers what to set once, which camera settings matter, and how to
organize your folders.

## Enter your site

Your site is needed for airmass, for accurate (BJD) times, and for the scintillation part of the error bars. Without
it, AAVSO reports show the airmass as `na`.

1. Go to the **Input** page (**1 Input** in the sidebar).
2. In the **Site** box, type:
   - **Latitude (°, north +)**: decimal degrees, north positive (for example `40.0`).
   - **Longitude (°, east +)**: decimal degrees, **east positive, west negative**. Observers in the Americas type a
     negative number (for example `-100.0`).
   - **Elevation (m)**: meters above sea level. It is used in exoplanet reports and for scintillation.
   - **Time zone**: the site's time zone, as a name such as `America/New_York` or `Europe/Madrid`. It starts as
     this computer's own zone, so if the telescope is where the computer is, leave it alone. Change it when the
     site is somewhere else (a remote or hosted telescope). Type part of a city name (for example `Phoenix`) to
     narrow the list, then pick the zone.
3. That's all. SHOBS-P remembers these values on this computer from now on.

Every local time SHOBS-P shows (Blink, the Output page, the Trim boxes) is the
site's clock time in this zone, with that night's daylight saving, and is labeled with its offset from UTC, for
example **Local time (UTC−4)** before the US change on 1 Nov 2026 and **Local time (UTC−5)** after it. Times you type
(Trim **from** and **to**) are read as the site's clock too. UTC, JD and BJD times in reports
and files do not depend on the time zone.

> **Tip:** If your capture program writes the site into the FITS headers (keywords such as `SITELAT` and `SITELONG`),
> SHOBS-P uses that site for those frames when you press **Scan folders** and your Site boxes are empty, and the
> **Setup for these frames** box on the Input page says so (from 2.4.0). Nothing is saved as yours until you press
> **Save as my setup** there, because the frames may come from someone else's telescope. Press it once on your own
> frames and the site, optics and mount are yours from then on (SHOBS-SCHED reads them too).

## Enter your optics

In the **Optics** box on the Input page:

| Box | What to type | Why it matters |
|---|---|---|
| **Telescope** | Your telescope's name, for example "0.25 m Newtonian". | Goes into reports. Leave it blank to use the FITS header's name (often the mount's name, so typing your own is better). Remembered. |
| **Telescope aperture (mm)** | The clear aperture in millimeters. | Used for the scintillation error. Remembered, and remembered per telescope (see below). |
| **Focal length (mm)** | The effective focal length, with any reducer. | With the pixel size, gives the plate scale the solve needs. Remembered. |
| **Pixel size (µm)** | Your camera's pixel size. | As above. Remembered. |
| **Binning** | 1, 2 or 4. | SHOBS-P's own binning (see below). Usually 1. |
| **Mount** | **German equatorial** or **Alt-az**. | Meridian flips, pier sides and the flats-angle check depend on it (see below). Remembered. |

**Frames from more than one telescope.** The aperture is a property of the telescope, not of the night. When the
lights' header does not give the aperture, SHOBS-P remembers which aperture you measured each telescope with (it
knows a telescope by the header's TELESCOP, INSTRUME and focal length). When you scan lights:

- from a telescope you measured before with another aperture, it sets that aperture without asking (2.4.0) and the
  log says so: *"Telescope aperture set to 203 mm, as last used with … (the box said 152 mm)."* Type another value in
  the box if that one is wrong; it is used from the next run, and a value you typed for these lights is never
  replaced when you scan them again. (This sets the scintillation part of the error bars.)
- from another telescope than the last frames you measured, it asks for this telescope's aperture: *"These lights
  come from …, another telescope than the last frames you measured (…). The Telescope aperture box still says
  152 mm from those frames. Type this telescope's aperture in mm …, or press OK if 152 mm is right."* Type the
  number and press **OK** (2.4.0; before, a Yes/No question). **Cancel** puts the cursor in the box. The **Setup for
  these frames** box on the Input page shows where the aperture in use comes from, for example *aperture 152 mm
  (still from the last frames, …: check it)*.

Apart from that one case (a telescope it already knows), the box changes only when you press OK or type a new
value, and the same question is not asked again for the same telescope and value. Each night records the box's aperture when it was measured (the settings file's
**Telescope aperture box when the night was measured** line). The error bars use the box's value when the report is
saved; the settings file's **Scintillation** line says which.

Leave **Include scintillation (atmospheric twinkling) in the error bars** ticked. It makes the error bars match the
real scatter, especially for bright stars and short exposures.

> **Tip:** A new install starts with **Focal length (mm)** and **Pixel size (µm)** empty. If your capture program
> writes `FOCALLEN` and `XPIXSZ` into the headers, **Scan folders** fills them in for these frames while the boxes are
> empty, and the **Setup for these frames** box lists any of your own values that differ from the header's. A value
> filled from a header is not saved until you press **Save as my setup** (from 2.4.0; before, it was saved without
> asking); a value you type is saved as always. If your headers don't have them, type them before you solve: with
> neither the boxes nor a plate solution in the header, the solve stops and says the boxes are empty. Once set, both are
> remembered. Wrong values are the most common reason a solve fails, so check them once. Optics read from a loaded
> series or from another telescope's frames are never saved as yours.

**About Binning.** Leave your camera unbinned (bin 1) when you capture, and use this box if you want bigger pixels.
SHOBS-P bins only pixels of the same color, so the colors of an OSC camera stay separate. Some capture programs mix
red, green and blue when they bin a color sensor; SHOBS-P notes this in the log when it sees camera-binned color
frames. (MicroObservatory frames come binned 2×2 by design, and a monochrome camera has no colors to mix, so neither
gets the note.)

## Your camera's linear limit

Every camera's response bends before it saturates: above a certain level, a pixel collects fewer counts than the light
deserves, so a bright star reads too faint. On some cameras this starts well below full scale. If you know your camera's linear limit (from its data sheet, or from a linearity test), type it in raw ADU in
the **linear ADU** box beside **raw sat ADU** on the Photometry page. SHOBS-P remembers it. If you have measured your
camera with SHOBS-FLUX, you don't need to type it: from 2.4.0 SHOBS-P takes it from the SHOBS-FLUX camera profile each
time it scans your lights (chapter 8, "Linear ADU").

With the box filled, SHOBS-P checks each star's brightest raw pixel against it: when you pick a comparison star or the
target (chapter 8), when it measures every frame (the log counts the frames over the limit for each star), and in Comp
health (chapter 11). Leave the box empty if you don't know the limit; then only the saturation level is checked, as
before.

## Your observer code

If you report to the AAVSO, type your observer code in **Observer code** (the **AAVSO report** box on the Input
page). SHOBS-P remembers it between sessions, and it is also saved in every series file.

## Color (OSC) or monochrome camera

### Color (one-shot-color) cameras

SHOBS-P needs to know the color pattern of your sensor (the "Bayer pattern": RGGB, BGGR, GRBG or GBRG).

- Most capture programs write it into the FITS header (`BAYERPAT`). SHOBS-P reads it when you press **Scan folders**
  and the status line says, for example, **Bayer pattern from header: RGGB**.
- If your headers don't say, choose it on the **Calibrate** page under **Bayer pattern**. Your camera's manual or your
  capture program's settings give it.

You then choose which color to measure with **Channel** on the Calibrate page:

| Channel | AAVSO filter code | Comparison-star magnitudes |
|---|---|---|
| **green** (the normal choice) | TG | V |
| **red** (suits red stars, such as red dwarfs) | TR | R |
| **blue** | TB | B |
| **luminance** (all colors together) | CV | V |

### Monochrome cameras

Set **Bayer pattern** to **MONO** on the Calibrate page. SHOBS-P does this by itself when it finds no color mask in
your raw flats. Without flats, it looks at the sky background of the lights instead. That test needs either bias or
dark frames on the Input page (they tell it the camera's pedestal) or a fairly bright sky. If it still cannot tell,
SHOBS-P asks once for those lights: **Color or monochrome camera?**, with the buttons **Color camera** and
**Monochrome camera**. Your answer counts as a pattern you picked by hand.

With **MONO**, the **Channel** box becomes **Filter**. SHOBS-P reads the filter from the FITS `FILTER` keyword, so
with a filter wheel each night is labeled correctly by itself. If your headers have no filter, choose it in the
**Filter** box (SHOBS-P remembers that choice). A photometric V, B or R filter can be named with its system in the header,
in either order: `Johnson V`, `Bessell V`, `V (Bessell)`, `Cousins R`, `Johnson-Cousins R`. From 2.4.0 *Bessell* is read with two l's (the
correct spelling) as well as with one, and brackets around any part of a name do not matter; before, `Bessell V` was reported as Clear (CV). A bare `R` or `B` is taken for an
imaging filter (TR, TB), so name a photometric R or B in full. The choices are:

- **V (Johnson V)**, **B (Johnson B)**, **R (Cousins R)**
- **Clear / L (CV)**
- **Green imaging (TG)**, **Red imaging (TR)**, **Blue imaging (TB)**
- **Sloan g′ (SG)**, **Sloan r′ (SR)**, **Sloan i′ (SI)**, **Sloan z′ (SZ)**, **Sloan u′ (SU)**

**Sloan filters.** SHOBS-P understands the usual ways capture programs spell Sloan filters in the header, such as
`g'`, `gp`, `sdss g`, `Sloan g` or `Astrodon Sloan g'`. The comparison stars then get magnitudes in the same band:
from the AAVSO sequence when it has that band, otherwise APASS or Gaia. Sloan u′ has few catalog stars, so expect fewer
comparison stars to choose from.

### Color images that are already debayered

Some programs save lights that are already debayered and calibrated: color images with three channels (red, green and
blue). SHOBS-P finds these when you press **Scan folders** and asks once per lights folder which channel to measure:
**Green (TG)** (closest to V; the usual choice), **Red (TR)**, **Blue (TB)** or **Luminance (CV)** (all three combined,
as a clear filter).

For these lights SHOBS-P:

- sets **Bayer pattern** to **MONO** and does not debayer them again;
- treats them as pre-calibrated: the bias, dark and flat entries are not used for them;
- shows the channel in the **Filter** box on the Calibrate page. To measure another channel, pick **Green imaging
  (TG)**, **Red imaging (TR)**, **Blue imaging (TB)** or **Clear / L (CV)** there. This cannot be changed while a step
  is running.

Each night of a series remembers its channel, and SHOBS-P tells you when you add a night measured in another channel.
Color (B−V) is not measured on these images, because one channel is measured per run.

**Filters SHOBS-P cannot use.** Johnson/Cousins I, H-alpha and other narrowband filters have no catalog magnitudes
here. Frames taken through them are reported as clear (CV) with V comparison magnitudes, and the log says so.

## Calibration frames

SHOBS-P uses bias, darks, dark flats and flats. Each is optional (a missing one is skipped, and the log says so), but a
good flat matters most for precise photometry.

**Bias frames**
- The shortest exposure your camera allows, with the same gain, offset and temperature as your lights.
- 20 to 50 frames is plenty.

**Dark frames**
- The **same exposure** as your lights, at the same gain, offset and sensor temperature.
- SHOBS-P scales a dark to the lights' exposure if it must, but if the darks are more than 3 times shorter or longer
  than the lights, it asks whether to leave the dark out. Scaling a dark up also scales up its noise.
- The Input page tells you as soon as you choose the folders when the darks' exposure differs from the lights', so
  you can pick the right darks before you calibrate (chapter 5).
- 10 to 30 frames.

**Flat frames**
- Taken through the same optics, the same filter, the same focus, and **with the camera in the same rotation on the
  telescope** as the lights.
- Exposed to roughly a third to half of full scale, not saturated.
- 20 to 50 frames. You do not need separate darks for the flats if you have bias frames: SHOBS-P takes the bias (and
  the dark, scaled to the flats' exposure) out of each flat before combining them.
- Fresh is best. Dust moves. SHOBS-P adds a caution to the log when a saved master flat is more than 30 days from the
  lights.

**Dark flats** (optional)
- Darks taken at the **flats' exposure** (same gain, offset and temperature), with the telescope covered.
- Many capture programs offer them instead of bias frames. Put them in the **Dark flats** row on the Input page
  (chapter 5): SHOBS-P takes them off the flats, and with no bias frames they also stand in for the bias (the camera's
  offset), so the **Bias** row can stay empty.
- With no bias and no dark flats, a dark scaled to another exposure scales the camera's offset too, and the
  calibration is off. SHOBS-P warns about this. Either add bias frames or dark flats, or take darks at the lights'
  exposure.
- 10 to 30 frames.
### Flats and the camera's rotation

Dust shadows and vignetting from the optics in front of the camera turn with the camera. A flat taken with the camera
turned to another angle corrects the wrong pattern, often by about 1%: enough to fake or hide a shallow transit.

So **take flats with the camera in the same rotation as the lights**. If your capture program writes the rotator angle
into the header (`ROTATOR` or a similar keyword), SHOBS-P checks this for you:

- If the flats and lights were taken at angles more than 10° apart (5° on an alt-az mount), it asks before
  calibrating. Smaller differences are usually plate-solve wobble, not a turned camera.
- If the Flat folder mixes flats from different angles, it asks too, because one master flat built from all of them
  matches none of them exactly.

**A meridian flip does not need new flats.** On a German equatorial mount, the rotator reading changes by 180° at the
flip, but the camera has not turned on the telescope. SHOBS-P compares rotator angles modulo 180°, so readings of 30°
and 210° are the same camera position, and the same flats fit both sides of the flip. You only need new flats when the
camera or rotator is actually turned to a new angle on the telescope.

> **Caution:** If your rotator really turns the camera 180° during the night (rather than the mount flipping), the
> flats fit only one side. SHOBS-P tells a flip from a turn using the `PIERSIDE` keyword when your headers have it.

### Alt-az mounts and derotators

An alt-az mount never flips, so set **Mount** to **Alt-az** in the Optics box. SHOBS-P then shows no flip segments,
lets the frame alignment follow the field rotation, and uses the alt-az rules for flats:

- **Without a derotator**, the rotator reading is the camera's angle on the telescope. Readings 180° apart are a real
  turn, not a flip. If the flats and lights are more than 5° apart, SHOBS-P asks before calibrating.
- **With a derotator**, the camera turns against the optics all night anyway. Flats then fully correct dust on the
  filter, window and sensor whatever their angle, so SHOBS-P writes one caution in the log and never asks.

SHOBS-P also reads the mount from the lights' headers. It trusts them only with clear evidence (for example a
`PIERSIDE` that changes sides, a mount-type keyword, or a derotator's smooth drift, also one that slows, stops and
turns back once during the night, from 2.4.0); otherwise the **Mount** box
decides. The hint under the box says what the headers show, and the log says which mount was used.

### Saved masters

The first time you calibrate, SHOBS-P builds a master bias, dark and flat and saves each in a subfolder called
`SHOBS-P masters` inside the bias, dark or flat folder. The next time you use the same folder, it reuses the master
instead of stacking the frames again, as long as the frames, the binning and the bias and dark they were built with
have not changed. This saves a lot of time when you use one set of darks or flats for many nights.

- To force a fresh stack, tick **Rebuild masters (ignore saved ones)** on the Calibrate page.
- You can also point a calibration box at one saved master file with **Master file…** on the Input page.
- Masters made by other programs (PixInsight and others) are not accepted, because how they were scaled and
  normalized is not known. Give SHOBS-P the raw frames instead.

## A folder layout that works well

SHOBS-P reads one folder per kind of frame. Any layout works, but this one keeps things simple:

```
C:\Astro\
  Calibration\
    Bias_gain100\
    Darks_gain100_-10C_120s\
    Darks_gain100_-10C_60s\
  SZ Lyn\
    2026-10-14\
      Lights\
      Flats\
    2026-10-21\
      Lights\
      Flats\
    Reports\
  TrES-3 b\
    2026-09-04\
      Lights\
      Flats\
    Reports\
```

Why this works:

- **Bias and darks in a shared Calibration folder**, named by what makes them match (gain, temperature, exposure).
  They don't change from night to night, so one set serves many nights and its saved master is reused.
- **Flats go with the night they were taken.** Flats record that night's focus, dust and camera angle, so each
  night's flats sit in a **Flats** folder next to its **Lights**. The master flat SHOBS-P builds is saved in that
  folder's `SHOBS-P masters` subfolder, so it stays with the night too. If a night has no usable flats of its own,
  point the Flats box at another night's Flats folder taken at the same camera angle (SHOBS-P checks the angle and
  the flats' age and tells you if they don't match).
- **One night, one field, one Lights folder.** Keep each night's lights of one target in their own folder. SHOBS-P can
  sort out a folder that holds two fields (it asks), but it is quicker not to need that.
- **Calibration frames that end up in a Lights folder** are never measured as lights, so a capture program that
  saves everything together still works. When the matching Bias, Dark or Flat box is empty, SHOBS-P offers to use
  them (chapter 7). Dark-flats are never taken as flats.
- **A Reports folder per target** to use as the **Output** folder: every Save button then writes there without asking,
  and never overwrites a file.

---

Previous: [3. A tour of the window](03-tour-of-the-window.md) · Next: [5. Input](05-input.md)
