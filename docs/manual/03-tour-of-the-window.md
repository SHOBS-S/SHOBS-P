# 3. A tour of the window

SHOBS-P has one main window. A sidebar on the left chooses the mode and the step; the page on the right is where you
work; a status strip along the bottom tells you what just happened.

![The SHOBS-P window, with the sidebar, banner, page area and status strip labeled](img/03-window-parts.png)

## The sidebar

From top to bottom:

1. **The program name** and a one-line description of the current mode.
2. **MODE**: three buttons, **Variables**, **Transits** and **Discovery**. The active one has a ▶ in front of it.
3. **STEPS**: five buttons, **1 Input**, **2 Blink**, **3 Calibrate**, **4 Photometry**, **5 Output**. The page you
   are on has a ● in front of it.
4. At the bottom: **Text size**, **Credits and sources**, and the version number (for example **Version 2.4.0**).

**Text size** (from 2.4.0) makes all of SHOBS-P's text and layout smaller or larger: **90 %**, **100 %** (normal),
**115 %**, **130 %** or **150 %**, on top of what your system's display scaling gives. It is saved with your settings, so
SHOBS-P starts at that size every day until you change it. A change applies the next time SHOBS-P starts: it asks
whether to restart now (**No** is the default, since a restart drops anything not saved). Use it when everything looks
tiny on a large screen run at its full resolution, common on a Mac with a big external display.

At a large Text size on a smaller screen a page can be taller than the window. The page then gets a scroll bar at its
right edge, and the mouse wheel or trackpad scrolls it (over a plot or the image the wheel keeps its own job, such as
zooming; scroll beside it, or drag the scroll bar). Plots keep a readable height: the page scrolls rather than
squeezing them. The sidebar scrolls the same way when the window is short, so **Text size** can always be reached to
set it back, and it widens with the Text size so its words are not cut off. On the Input page, when the **Site**,
**Optics** and **AAVSO report** boxes are too narrow for their short notes (*west is negative*, *for the scintillation
error* …) beside the entries, the notes move under their entries, and back beside them when there is room.

## The three modes and their colors

Each mode colors the whole window, so you can always see which one you are in:

| Mode | Color | Banner across the top |
|---|---|---|
| **Variables** | navy | VARIABLES · light curves, periods, color, and AAVSO reports |
| **Transits** | green | TRANSITS · transit fit (MCMC), nearby-binary check, and ExoFOP package |
| **Discovery** | plum | DISCOVERY · measure every star in the field and flag the ones that vary |

To switch modes, click another mode button. Things to know:

- **Your work carries over.** Calibrated frames and marked stars are kept, and you stay on the step you were on. The
  status line says, for example, **Transits mode. Calibrated frames and marked stars are kept.**
- **You cannot switch while something is running.** From 2.4.0 the mode buttons are grayed while a job runs (the
  busy bar says which); hover over one to see why. They come back when the job ends.
- **A series belongs to one mode.** If a Variables series is open and you switch to Transits (or the other way), SHOBS-P
  asks first. Switching closes the series in the program; the file on disk is not changed. If it has unsaved nights,
  you are offered a save first.

What changes between modes:

- **Input**: Variables and Transits have a **Target** box; Transits adds a **Planet (Transits)** box; Discovery has
  no target, only a field center when your headers do not give one.
- **Photometry**: Variables and Transits mark a target, comparison stars and a check star, then **Run photometry**.
  Discovery has **Scan field** instead.
- **Output**: Variables shows **Output – Variability**, Transits shows **Output – Transit fit**, Discovery shows
  **Output – Field scan**.

### How the two Output pages are laid out (from 2.4.0)

The Variables Output page and the Transit fit page arrange their controls the same way. Above the plot, the controls
sit in seven groups, one per job, each with a small gray label and a thin line between rows. **Comps** and
**Analysis** share one row (the **Analysis** label follows the comp buttons), so there are six rows. The groups are
the same, in the same order, on both pages:

| Group | Transit fit page | Variables Output page |
|---|---|---|
| **Data** | **Night**, **Open AAVSO exoplanet report (EXOTIC)…**, **Close report** | **Load series**, **Close series**, **Add series file…**, **Remove night…**, **Night notes…** |
| **Points** | **Trim** from/to, **Trim and refit**, **Clear trim**, **Refit with flagged frames** | **Leave flagged points out**, **Cloud flag** % and **Apply**, **Transmission loss…**, **Planet transits…**, **Trim** from/to, **Trim**, **Clear trim** |
| **Corrections** | **Detrend** (Auto (BIC), none, airmass, time slope, time curve (quadratic), or airmass with either), **meridian flip at the largest gap** | **Line up segments**, **Line up flip/re-center only**, **Pier side as segments**, **Check-star correction** |
| **Fit** | **MCMC**, **Fit transit**, **Cancel** | **Period search (days)**, **Period from**, **Refit period** |
| **Comps** | **Comp health…**, **Use comps…** | **Comp health…**, **Use comps…** |
| **Analysis** | **Nearby-binary (NEB) check…**, **Multi-night…**, **Fit the series' nights…** | **Watch stars…**, **Time of max/min…** |
| **View** | **credible bands**, **Plot bins** | **Time axis**, **Plot bins**, **Mark periods** and **Show**, **Airmass-corrected night means** |

- **Points** and **Corrections** hold the settings that feed the result. Hover over a row's label to read what the
  row is for.
- Only one button above the plot is colored: **Fit transit** on the Transit fit page, **Refit period** on the
  Variables page. It is the one that makes the result, and the only thing that makes a new one (from 2.4.0): the first
  fit after a photometry run, and the first period search of a series you open, run by themselves; after that a changed
  setting waits for the button, which then reads **Refit (settings changed)** while the earlier numbers are gray.
- **View** changes only how the plot is drawn. No number changes.
- Under the plot is the **save area** only: the **Results** row with the save buttons, the upload pages, and
  **Back** / **Transit View** / **Variable View**.
- On a narrow window a row wraps onto a second line, like text.

## The five steps

Every mode works through the same five steps:

| Step | What you do there |
|---|---|
| **1 Input** | Choose the folders of frames, name the target, check your site and optics. |
| **2 Blink** | Play through the raw frames and reject bad ones (trails, cloud, poor guiding). |
| **3 Calibrate** | Build master bias, dark and flat frames and calibrate the lights. |
| **4 Photometry** | The image is solved; mark the stars and measure every frame. |
| **5 Output** | Light curve, period search and reports; or the transit fit; or the field-scan results. |

You can click any step at any time; none is ever locked. Some steps also move you on by themselves: a successful
calibration goes straight to Photometry, and a finished photometry run goes straight to Output.

Most pages also have **Back** and **Next: …** buttons at the bottom.

Every button shows your click: while the mouse button is down it darkens and looks pushed in, so you can see
the click landed before the job starts. The button that starts a page's main job (**Run photometry**, **Fit**, **Save
AAVSO report** and the like) is green, as in the other SHOBS apps. A button that can't be used right now is grayed out
(the green ones turn a pale gray-green); clicking it does nothing. From 2.4.0 SHOBS-P grays a button until it can work instead of letting you press
it and then saying what to do first: **hover over a grayed button** and a small note says why it is grayed and what
to do, for example *Calibrate first (Calibrate page): the solve uses the calibrated image.* While a job runs, the
buttons that start a job or change the series (the mode buttons, **New reduction**, **Load series…**, **Close
series**, **Build masters and calibrate**, **Solve again**, **Run photometry**, **Scan field**, **Stack**, the
**Points** switch and others), the **Star ID** and **Planet** boxes and the **Filter** box are grayed; the note says
*Another step is running. This is available again when it finishes.* A lookup (Star ID, planet) or the background comp
survey is not a job: **Run photometry** stays live during them. With comps and a check star marked it starts at once;
otherwise it waits for the comp survey, grayed and reading **Waiting for comps…**, and starts by itself.

## Page titles and hints

Each page starts with its title in large type (for example **Calibrate**) and a short gray hint under it saying what
the page does. Smaller gray hints sit next to many boxes, for example "west is negative" beside the longitude.
Read them the first time; they answer most questions.

## The status strip

The bottom of the window has two lines:

- **The status line** shows the latest message: what just happened, or what to do next. A long message is
  cut to its outcome here and ends with *(more in the Log)* (2.4.0); the full text is always in the log (see below).
  Warnings (⚠, ✖) and lines that give a file's whole path are never cut. After you save a report, a button may appear beside the
  message that opens the matching upload page (for example the AAVSO's). It goes away with the next message. After
  **Use comps…** **Apply**, when frames skipped because of a comp no longer in use can be measured now, the button is
  **Measure skipped frames** (2.4.0): nothing is measured until you press it, and it stays until you do (or until there
  is nothing left to measure). Hover over it to see which night it measures.
- **The credits line** (dimmer) names the libraries and catalogs SHOBS-P is built on.

**A new version.** From 2.3.3, SHOBS-P asks GitHub at start whether a newer release is out (in the background, once
a day at most; nothing about you is sent and nothing is downloaded). When one is, a light-blue underlined note sits
at the right end of the status line, for example **SHOBS-P 2.3.4 is available: … — click for details**. Other
messages never replace it. Click it: the **New version** window lists what is new, with **Open release page** (the
zip and the user's manual are there; install it the way you installed this one, and your settings and series are
kept) and **Close**. A release without a list of highlights opens its release page straight away. To stop the check,
untick **Check for new versions at start (asks GitHub once a day; never downloads anything)** on the Credits page. For an email at each release, on GitHub choose
**Watch → Custom → Releases** on the SHOBS-P page (or follow `https://github.com/SHOBS-S/SHOBS-P/releases.atom`).

### The busy bar

Whenever SHOBS-P is working on something, a green bar slides back and forth at the left end of the status line,
with words beside it saying what it is doing. This is the one sign that SHOBS-P is busy, on every page. For example:

- *Looking up TOI-2046 at SIMBAD and VSX…* (a Star ID lookup on the Input page)
- *Looking up TrES-3's planets at the NASA Exoplanet Archive…* (the same lookup in Transits mode, finding the star's
  planets)
- *Building calibration masters: median-combining 40 bias frames…*
- *Solving: fetching catalogs: AAVSO ✓ APASS ✓ Tycho ✓ Gaia…*
- *Photometry… 12 of 38, about 1:20 left*
- *Stacking… 3 of 10* (stacking frames when the comps are weak, chapter 8)
- *Fitting the transit: MCMC step… 1,200 of 3,000*

A job with several steps keeps the same bar and changes the words. When SHOBS-P can count, the count is in the
words; the bar itself never fills up, it just keeps moving so you can see the program is alive. Jobs that take
less than about a quarter of a second never show the bar at all.

When the job ends, the bar and its words go, and the status line says how it went. Most result lines start with a
sign:

- **✔** it worked, for example *✔ TOI-2046 from SIMBAD: RA … h, Dec …°*;
- **✖** it did not, for example *✖ TOI-2046: SIMBAD and VSX did not answer within 60 s — type RA/Dec, or Look
  up again.*;
- **⚠** it worked, but look at something.

The moving bar is always green; its track and the strip around it take the mode's color (navy, green or plum). (The **Multi-night…** window of Transits mode has
its own bar in its lower left, chapter 17.)

![The status strip while photometry runs: the busy bar and its words at the left end](img/03-busy-bar.png)
*The busy bar during a photometry run.*

### Findings: what needs a look

From 2.4.0, every ⚠ and ✖ that SHOBS-P writes to the log also goes on a list called **Findings**, so you never have to dig for one in the log. While
anything is on it, an amber underlined link sits at the right end of the status line, for example **⚠ 3 to look at**
(**✖ …** when one of them is an error). Later messages never replace it. Click it, or click the status line when it
says *⚠ N things need a look (click to see them)*, to open the **Findings** window. After a photometry run that left a comp or the check out of more than 10 % of the night's frames, skipped more than 10 % of the night, or found a field turn or a zero-point problem, the window opens by itself (from 2.4.0; before, a warning box came up):

- one entry per finding: its ⚠ or ✖, the message itself, the time, and the step that found it (for example
  *Photometry on 165 lights*);
- **What to do**, for the messages listed in [23. Messages explained](23-messages-explained.md), in the same words as
  that chapter;
- an entry about a star you marked (for example *Check: 1 other star inside the aperture*) goes by itself when you mark
  another star in that slot, clear the slot, or change the aperture so that it no longer holds;
- **✓ Done** beside each entry takes it off the list; **Clear all** empties it; **Show log** shows the log (the
  Photometry page's or the Calibrate page's, when one of those pages is in front; from any other page, from 2.4.0,
  the Log opens in a window of its own and the page you are on stays where it is); **Close** closes the window and
  keeps the list.

Running a step again replaces that step's findings from last time, so the list is always about your latest runs; a
clean rerun clears them. A step you cancel leaves nothing on the list; a step stopped by an error leaves only its ✖,
which says why it stopped. **New reduction** (Input page) empties the list, as it clears the rest of the
last star's work. Plain notes never go on it: only
things that need a look, and probably an action. The log still keeps every line (chapter 22).

![The Findings window after a photometry run](img/03-findings.png)
*The Findings window: two cautions from a photometry run and a file that could not be saved.*

## The log

The Calibrate page has a large dark log box, and the Photometry page has a smaller copy of it under the image.
From 2.4.0 the Photometry page's copy starts hidden, so the image gets the room: the busy bar shows a run's progress
and the status line shows its messages, ⚠ and ✖ included. Press **Show log** on the run row to see it, and **Hide
log** to put it away; SHOBS-P remembers your choice for the next start. Every message SHOBS-P writes goes to the
log, shown or hidden, with more detail than the status line has room for. The log is the full record, for
troubleshooting (and for anyone you send it to); it is never the only place SHOBS-P tells you about a problem: those
are on the Findings list.

## Warnings, cautions and questions

SHOBS-P tells you about problems in a few ways, from mild to serious:

- **Notes** have no sign and are for your information. Most go to the log only; nothing needs doing.
- **Cautions** start with **⚠** and are printed in orange or red in the panels. They mean "this result may be
  affected; look at it, and probably act". SHOBS-P keeps ⚠ for that, so a ⚠ is worth reading. The program carries on.
  While a job runs, its ⚠ stays on the status line until the job ends; then the line names it, or says
  *⚠ N things need a look (click to see them)*. Every ⚠ and ✖ also goes on the **Findings** list (above), with what
  to do.
- **✖** means something stopped or failed (a step did not run, a file was not saved); **✔** means a step is done as
  you asked. See [23. Messages explained](23-messages-explained.md).
- **Questions** open a small window with **Yes** / **No** (sometimes **Cancel**). Each question explains both
  answers, for example:

  > Yes: calibrate without the dark this time (bias only). …
  > No: use these darks anyway.
  > Cancel: stop, and pick darks closer to the lights' exposure on the Input page.

  Read the whole question before answering: the right answer depends on your night, and the question says what
  each choice does.
- **Errors** open a window with only **OK**. Nothing was done; the message says what to fix.

![The Findings list after a photometry run: each caution says what to do](img/23-edge-caution.png)

While a job runs (calibration, photometry, a solve), the busy bar (above) says what it is doing, and the window stays
live (the pointer does not change). The buttons that would start a second job are grayed until it
ends (2.4.0; before, pressing one popped up **Another step is still running. Wait for it to finish.**).

## The Credits page

**Credits and sources** at the bottom of the sidebar opens a page listing every library, catalog, service and
published method SHOBS-P uses. The quoted sentences are the acknowledgements each source asks for: please include them
when you publish results made with SHOBS-P.

- **Save credits as text…** saves the list as `SHOBS-P_credits.txt`.
- **Clear cached catalogs** removes the catalog answers SHOBS-P has saved: the star catalogs for your fields and the
  last answer from each lookup (SIMBAD, VSX, the AAVSO sequence, the NASA Exoplanet Archive). It asks **Yes/No**
  first, and then says how many files were removed. Nothing else is touched (not your settings, site or data); the
  catalogs are fetched again the next time they are needed. See "When a service is down" in
  [24. Troubleshooting](24-troubleshooting.md).
- **Check for new versions at start** (on by default, from 2.3.3) turns the new-version check on or off (see
  "The status strip" above). It is saved at once.
- **Back** returns to the step you came from.

## What SHOBS-P remembers, and what it does not

SHOBS-P keeps a small settings file in your user folder (`C:\Users\<you>\.shobs_p_settings.json` on Windows,
`~/.shobs_p_settings.json` on Linux and the Mac). It is not in the program folder, so updates do not touch it.

**Remembered between sessions:**

- the mode you used last;
- your site: **Latitude**, **Longitude** and **Elevation**, once you type them;
- your **Telescope** name, **Telescope aperture (mm)**, **Focal length (mm)**, **Pixel size (µm)** and **Mount**, and
  the **Include scintillation** checkbox;
- your **Observer code**;
- the **linear ADU** box on the Photometry page (your camera's linear limit, chapter 8);
- the Blink **Speed** and the display **Stretch** on the Blink and Photometry pages;
- whether the Photometry tips are shown, and where you last put the popped-out image window;
- a monochrome **Filter** you picked by hand on the Calibrate page;
- the Discovery period range and watch list (chapters 20 and 21);
- for each other telescope whose frames you scanned, whether you chose **Use my own setup** for them (so SHOBS-P
  does not ask again; chapter 5);
- the folder you last used for series files;
- the last answer from each online lookup and the star catalogs for your fields (see **Clear cached catalogs**
  above), so a lookup or a solve still works while a service is down.

**Not remembered between sessions** (they start empty or at their defaults each time):

- all five folders on the Input page, including **Output**;
- the target (and the AAVSO chart ID, which SHOBS-P fills in after the solve; chapter 9);
- **Binning**, the **Bayer pattern** and the **Channel**;
- the aperture sizes, marked stars and rejected frames.

All of these except the folders are saved in a **series file** when you save a series, and come back when you load
it (chapter 10). That is why the Input page says "Settings are saved with the series". The folders you must choose
again each night.

To start over for another star without closing SHOBS-P, press **New reduction** on the Input page (chapter 5). It
clears everything that belongs to the old star; your folders, site and optics stay.

A new install starts with **Focal length (mm)** and **Pixel size (µm)** empty, like the Site boxes. While they are
empty, the lights' FITS headers fill them in for those frames, and the **Setup for these frames** box on the Input
page says so. Nothing read from a header is saved as yours until you press **Save as my setup** in that box (from
2.4.0), because the frames may come from someone else's telescope (chapter 4). A value you type is saved as always,
and is never replaced by a header's.

**Never stored anywhere unless you type it:** your site. SHOBS-P ships with the Site boxes empty, and it never saves
a site read from somebody else's frames as yours without asking you first. A site you type that is more than 50 km
from your saved one (or 100 m higher or lower) is not saved either until you answer **Yes** to SHOBS-P's question
(chapter 5). In the same way, the optics of a loaded series or of another telescope's frames are never saved as
yours.

---

Previous: [2. Installing and starting](02-installing-and-starting.md) · Next: [4. Before your first night](04-before-your-first-night.md)
