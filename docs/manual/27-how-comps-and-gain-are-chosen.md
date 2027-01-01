# 27. How SHOBS-P chooses comps and measures the gain

This chapter is reference. [8. Photometry page basics](08-photometry-basics.md) says what you see and do; here are
the rules behind two things it does for you: the suggested comparison stars (S1–S4 and the check star CK) and the
camera gain behind the error bars. You never need to read this to reduce a night.

## How the suggested comps are chosen

### The catalog rules

A star is suggested only when it is:

- **Not a known or suspected variable** (VSX and SIMBAD), and labeled in a catalog with a magnitude in your band.
- **Constant in Gaia DR4:** see "The Gaia DR4 constancy check" below. Stars DR4 shows clearly varying are
  never suggested; stars it calls only possibly variable fill in last.
- **Isolated:** no catalog star (a known variable included) within the aperture radius plus two star widths
  (FWHM) that is less than 3 mag fainter: its light would reach the comp's aperture and its catalog magnitude would
  no longer match what is measured. (Another catalog's entry for the same star, under 1″ away, is not a neighbor.) This is the same rule the suggested check star has. The *Suggested comps* line
  names the stars of about the target's brightness it left out: *Left out as not isolated: … (a star 0.5 mag fainter
  2.8″ away adds light in its aperture).* Not applied to an established series (its comps are the record).
- **Brightness:** within 1 mag of the target (for a faint target, 0.5 to 2 mag brighter, about 1 mag brighter best).
- **Color first:** within 0.3 in B−V of the target, and color counts twice as much as brightness when they are
  ranked. The target's color is its **measured** B−V when the loaded series has nights with **Also measure R and B**,
  otherwise the catalog's (the line says which). When too few stars pass, stars up to 0.6 apart fill in, and their line
  says **the closest color left here (no more within 0.3)**. A star with no color in the catalogs only fills in (when the target's color is known), and its line says so.
- **Linear:** with a **linear ADU** set, the star's brightest raw pixel must stay under 90 % of it on every frame the
  comp survey read, the night's sharpest included (below). Before the survey is back (or with no survey: one light,
  no masters), the frame on the page alone is checked, at 75 %, so the sharpest frames have room.
- **Inside the frame all night:** at least 3 × the sky-out radius from every edge on **every frame of the
  night**, not only on the frame on the page. A star that the night's drift takes nearer the edge than that is
  **never** suggested, however short the field is: you then get fewer than four suggestions, and the Log says which
  stars were left out and how near the edge they come, for example "Only 3 comps suggested: 1 more star of the right
  brightness comes nearer the frame edge during the night than the 42 px a comp needs to stay clear: APASS
  J025600.7-110545 (6 px on frame 67). They are not suggested." The suggestions line ends with how far the field
  drifts, for example "All stay at least 36 px from the frame edge all night (the field drifts up to 78 px; checked
  on all 78 lights)."
  - **How the drift is found.** When the loaded series was measured on these lights, from its own frame positions
    (every frame; nothing is read), as long as it covers nearly all of them (95 %; not a run you canceled partway)
    and was measured at the **Binning** of the image on the page. Otherwise SHOBS-P reads the lights right after
    Calibrate, in the background, and lines up their stars with the frame on the page: **every** light when the
    frames are small, or 8 of them — the night's first and last and six between — for big frames. Measured times:
    about 7 seconds for a MicroObservatory night of 78 frames of 650 × 500 px, about 4 seconds for 8 of 300 frames of
    6248 × 4176 px (on a modest 2-core computer; a fast PC takes less, a slow or network drive more). Meanwhile the
    busy bar in the lower left says *Checking the night's drift… frame 3 of 8*, and any green rings already shown
    stay until the new ones are ready. It is done once per frame on the page. If the drift cannot be found at all
    (too few stars on the frame, or the lights cannot be read or lined up), the Log says *The night's drift could not
    be checked (…); only this frame's edge was checked.*, and the suggestions are checked on the frame on the page
    alone. With 8 frames checked, a frame in
    between can drift a little further (a sudden jump of the mount), which the margin of 3 × the sky-out radius
    covers in most cases; the lines say how many frames were checked.

### The Gaia DR4 constancy check

Gaia DR4 watched every star for about five and a half years and says which ones vary. SHOBS-P reads that for every
Gaia DR4 star on a new night (with the catalog answer, at the same time) and sorts the comp candidates in three:

- **Left out:** a star DR4 puts in a named class of variable star (an eclipsing binary, a long-period variable, a
  δ Scuti star, an RR Lyrae star and so on; whether it calls it *variable* or only *possibly variable*), or whose G brightness spread over those years (the middle half of its
  measurements, Gaia's *interquartile range*) is **20 mmag or more**, or one Gaia's binary tables call an
  *eclipsing* binary (it looks steady between eclipses), or whose G photometry Gaia itself calls unreliable, or one Gaia DR4 lists as a transit candidate. Such
  a star is never an S ring or the CK ring.
  The *Suggested comps* line names the ones of about the target's brightness: *Left out by the Gaia DR4 constancy
  check: … (variable, eclipsing binary, G spread 50 mmag).*
- **Fill in last:** a star DR4 calls *possibly variable*, or variable with spots (*solar-like*), *short-timescale*
  or no class, with a spread under 20 mmag. These are used only when the stars DR4 calls constant run short; their
  S line ends with a plain note, for example *Gaia DR4: variable, solar-like (starspots), G spread 8 mmag (too few
  stars Gaia calls constant are left)*. (Most of them vary by only a few mmag over years; on one night they usually
  behave, and the survey still measures them tonight like every other star.) They come after every color band of
  the constant stars, but before the *any color* fill of noisy nights (above), which only takes constant stars
  first too.
  One exception moves a star from *left out* to *fill in last*: a spread of 20 up to 100 mmag, no named class, and
  Gaia's own signs that the spread comes from the instrument (its G measurements follow the way the satellite
  scanned the star or the light of a neighbor in Gaia's small window, not time). The line then says *spread may be
  instrumental*. A spread of 100 mmag or more stays out: those are crowded or blended stars.
  A star in Gaia's binary tables that is not eclipsing (astrometric, spectroscopic, a resolved pair) keeps its place;
  its line says so in plain words, for example *in Gaia's binary tables (spectroscopic)*.
- **Constant:** everything else, including stars DR4 does not cover (the faint stars from DR3, or a night that used
  DR3), which are judged as before. *Constant* means Gaia saw no variation it could prove: DR4's own papers say its
  NON_VARIABLE stars still hold some low-amplitude δ Scuti stars, spotted stars and eclipsing binaries, so Comp health
  after the run is still worth a look.

Why tiered and not "any variable is out": in a typical 1° field (stars brighter than G 14) DR4 flags about a quarter
of the stars as variable, most of them spotted stars varying by 5 to 10 mmag. Leaving them all out would leave too few
comps on many fields.

**A star you pick yourself** that DR4 would leave out is kept, but its Stars panel line gets a ⚠ and the Log, the
status line and the Findings panel say so (*⚠ Comp 1 …: Gaia DR4: variable, eclipsing binary, G spread 50 mmag: a
varying comp shifts every measurement it touches; pick another (green rings) if you can.*). A star DR4 calls only
possibly variable (under 20 mmag, no named class) gets a plain note on its Stars panel line. The Findings entry goes
when you mark that slot again or clear it. **An established series** (one you opened, or saved) says nothing either
way and is not checked: its comps are the series' record. On a new night (until you save it as a series), a star the
check leaves out is never measured as a **spare** either (Comp health could otherwise offer it as a replacement); an
established series' spares are picked as before.

If DR4's variability details do not answer on a night (the catalog timing line in the Log says *Gaia DR4's
variability details did not answer …*), every star DR4 flags only fills in that night, and the answer is not kept,
so the next solve asks again. The same happens when the details answer leaves out a flagged star (cut short). The
details are asked at the same time as the stars and usually come back with them; SHOBS-P waits at most 8 seconds
longer for them. (When only some are missing, the Log says the details *were cut short*, and only those stars fill in.)

On a meridian-flip night the set chosen for its flip step never swaps a star DR4 calls constant for one it calls
possibly variable: such a set is chosen again among the constant stars, or the picks stay as they were.

**Close pairs.** Gaia lists some pairs of stars as two stars, well under an arcsecond apart (Gaia DR4 many more
than DR3: one test field had a pair 0.44″ apart that DR3 listed as one star). On a night both halves fall in one
aperture, so SHOBS-P counts Gaia stars closer than 2″ to each other as **one star**, in DR4 and DR3 alike: their light
added in every band both have, the brighter one's name (the other name still finds it), and a note on the star's
line in the Stars panel (*V from Gaia DR4 (with Gaia DR4 … 0.4″ away, counted as one)*). If either half varies in
DR4, the pair counts as varying for the constancy check. (In that field a suggested comp's own V, 14.18, was one half
of that pair, whose light together is about V 13.2.) An established series keeps the magnitudes it was saved
with.

Tycho-2 pairs closer than 2″ are counted as one star in the same way, so the sum is there on a night Gaia does not
answer too. TYC 4006-454-1 (V 7.109) and TYC 4006-454-2 (V 9.120), about 1″ apart, are one star of V 6.950, and the
Stars panel says *V from Tycho-2 (with TYC 4006-454-2 … away, counted as one)*. The sum from Gaia can differ by a few
hundredths (this pair: 7.006), because each catalog has its own V. Within a series keep one value for every night. A
pair that only one of the catalogs lists as two stars is summed in that catalog alone. When Tycho-2 has no blue
magnitude for the fainter star, it is taken to have the brighter one's color.

### The comp survey

The rules above use the catalog and the frame on the page. SHOBS-P also measures the candidates on the
**night's own frames** before you run, so S1–S4 are chosen on how the stars actually behaved tonight. You never press
anything: once the image is solved and the target is placed, the survey runs in the background and the busy bar in the
lower left counts the frames it reads: *Choosing comps from the night's frames… frame 20 (first pass)*, then
*frame 31 of 37* once the total can no longer change. On a Transits night with a meridian flip it counts without a
total while it looks for the flip (*frame 45 (at the meridian flip)*), because how many frames that takes is only
known as it reads them; the last pass, the baseline frames beside the transit, shows its total again (*frame 52 of
59*). Nothing is suggested while it
reads (no green rings); the Stars panel says so, where you pick the comps: *Suggested comps coming: reading the night,
frame 31 of 37. Wait for them, or pick your own.* The survey's own set comes up when it is done, in one *Suggested comps*
line. The catalog-and-this-frame picks appear only when the survey cannot run or fails (the
Log then says *the suggestions are from the catalog and this frame only*). A loaded series' comps stay in the boxes
as before. When **every** comp the series uses (and its check) is placed on the image, the survey is skipped: there
is nothing for it to suggest, no S rings are drawn, and **Run photometry** starts at once instead of waiting (the Log says *Comp survey
skipped: the loaded series' comps are all placed on this image, so Run photometry can start at once (Comp health
after the run shows how they did)*). If the survey was already reading when the last comp got its marker, pressing
**Run photometry** calls it off and runs. If you
press **Run photometry** while it is still reading and your comps **and** check star are marked, the run starts at once and
the survey is called off: there is nothing it could add. (**Check comps on the night's frames**, beside **Use suggested
comps**, reads the night later if you want it.) Without a check star, or without comps, the run waits: the button is
grayed and reads **Waiting for comps…**, and the run starts by itself when the survey is done (the
Log says *Run photometry waits for the comp survey to finish, then starts by itself.*). **Cancel run** calls the wait off
(the survey goes on; it only changes the suggestions).

**One reading, with every catalog's stars.** The survey waits until each catalog has answered or failed, because a catalog
that comes late brings new stars. (**Run photometry** pressed meanwhile waits too, as above.) It waits at most 90 seconds from the image's first solve, and the Stars panel says for
what: *Suggested comps coming: waiting for Gaia (the ESA archive).* After that it goes on with the stars it has, and the Log
names the catalog left out. A late answer still fills in names and magnitudes by itself, but the night is not read
again: solving again, by itself or with **Solve again**, keeps the survey (the stars are matched by their place on the
image). When the late catalog really has new stars of a comp's brightness, the button **New catalog stars: check comps
again** appears; press it to read the night with them. Your marked comps stay.

A night near the donut limit (chapter 8) is settled first, on up to four more frames (*looking at more frames, are the
stars defocused?*), so the survey, its trial apertures and the run go by one answer.

The survey is read once per frame on the page and target: when
you change the aperture afterwards it is not read again, it uses the nearest aperture it measured, and the
suggestions line says so (*measured at r 5.4, the nearest it tried*).

**Which frames.** About every 10th light (at least 8, at most 24), always the first and the last, the frame on the
page, then the frames either side of the two sharpest ones read (so the night's brightest peaks are seen), and on a
night with a meridian flip enough frames on each side of it, including the frames where it happened. Each is
calibrated with your masters and lined up like the run itself. For example, 36 of a night's 232 frames of
6248 × 4176 px (a 26-megapixel camera) are read in about 40 seconds from a data drive. Smaller frames are read more: as many as fit the pixels of 24 frames of 26 MP, at most 200, spread evenly; a MicroObservatory night (65 frames of 650 × 500) is read in full, so the survey's scatter is the whole night's, as Comp health measures it. (On 16 of such a night's 65 frames a faint comp measured 17 mmag; on all 65, 24 mmag.) A frame where most stars come out unmeasured (thin cloud, trailing) is set aside for the *not measured on frame …* test.

**What each candidate must pass** (a star that fails any of these is never suggested, however good it looks
otherwise):

- measured on **every** frame the survey read;
- not **over 90 % of the linear limit** on any of them (with a **linear ADU** set);
- not **scattering like a variable** tonight: more than 3 × the scatter of the stars of about its brightness, and more
  than 5 mmag. (A star a little noisier than that is ranked lower instead.)
- not **noisy beside the other suggested comps**: judged the way **Comp health** judges
  *SUSPECT: noisier than the others tonight*: each suggested comp's scatter against the median of the other suggested
  comps'. A comp over the night's noise floor (twice the scatter of the steadier quarter of the stars, between 7 and 10 mmag) **and** over 1.5 × that is left out, whatever its color, and its slot is filled again
  (from any color band), until none is noisy. It is also judged against the **spare** stars (the steady stars of about
  the target's brightness that were not picked, of any color, as Comp health measures them; the steadier quarter of
  them, with four or more), so a set filled mostly with faint
  stars, each looking normal beside the others, still gives way to steadier stars. A loaded series' comps are judged
  only beside the other comps, always with the 10 mmag floor (they are the record). When the noise test empties slots and the color bands have
  nothing steady left, the slots are filled from the steadiest stars of **any color**, reaching 0.3 mag further on
  the bright side; their S line says *the stars nearer in color are noisy or drift tonight, so the steadiest of any color*,
  and the comp box notes the color difference without a ⚠. On a night where nothing is noisy, a star outside the
  color bands is still never suggested. (On a very red target, B−V 1.33, every star within 0.6 in color may be faint,
  while the steady stars nearby are bluer.) Because the spare stars include the brighter ones, a comp fainter than the target that scatters over the night's floor usually gives way to a steadier star, whatever its color: on such fields noise, not color, decides the faint half of the window. On a meridian-flip night the set finally chosen for its flip step is
  judged again the same way. The 3 × test above compares a star with stars of its own brightness,
  so a faint star (photon noise twice the target's) passed it; this one compares it with the comps it would sit
  beside. When leaving one more out would leave fewer than three comps, it stays, and the suggestions line says so
  (*… is noisy, but kept: without it fewer than three would be left*). (On one
  MicroObservatory night: two faint, well color-matched stars filled S3 and S4 at half the target's SNR,
  and Comp health then called both SUSPECT; with them left out, a brighter, steadier star from the wider color band
  takes their place.) The survey reads fewer frames than the run, so its comparison allows for that (on 16 frames a comp must be about 1.8 × the others, not 1.5 ×, before it is left out), and Comp health can still, rarely, disagree.

- not **drifting through the night** (from 2.4.0): each suggested comp's steady drift against the other stars, from the
  first frame read to the last, with a jump at a meridian flip not counted. A comp that drifts more than 15 mmag, more
  than twice the steadier quarter of the stars, and more than 2.5 times its own error is left out and its slot filled
  again, like a noisy one, and it stays (the suggestions line says so) when fewer than three would be left. Comp health
  judges the whole night by the same rule, at 4 times the error (*SUSPECT: drifts … through the night*): the survey
  reads a part of the frames, so it asks for less certainty. A loaded series' comps are not judged. (The night that
  showed it, a 0.8 % transit: one suggested comp drifted 20 mmag in 3.9 hours. Its scatter, 9 mmag, was under the old
  fixed 10 mmag floor, and it hardly moved at the flip itself, so it passed both tests and spread the depth by
  ± 0.20 % between comps. A comp that drifts 12 mmag the way the target does helped that night, so the limit is not
  lower.)

The edge, brightness and color rules above still apply first, except that noise is judged **before** color: the
color bands (within 0.3, then 0.6) only order the steady stars, so a well color-matched but noisy star does not take
a slot from a steadier one. For a faint target, a narrow brightness window emptied by this test does not open the
fainter stars; the next color band fills in.

**How the rest are ranked.** By the night's own scatter first (each star against the other candidates, with clouds
and airmass cancelling as they do in the run), then by the brightness and color rules above. On a night with a
meridian flip, stars nearer the target rank a little higher: after the flip every star lands on the opposite side of
the sensor, so a flat or optics error that does not cancel shows up as a step, and it grows away from the center.

**Choosing the set on a flip night (Transits).** What matters is the step the *target* gets with a set of comps, so
SHOBS-P measures exactly that, the way the transit fit will. Once its every-10th frames show which side of the flip
each frame is on, the survey reads a few more frames to find the flip to the frame, then the 15 frames on each side of
it (on a 232-frame night, about 55 frames in all, some 20–30 seconds more; the steadiness ranking and the aperture
trial still use only the evenly spread frames). It then takes the target against each possible set (2 to 4 of the 8
best-ranked survivors) on **every frame it read away from ingress and egress**, before and after the flip, in transit
too, using the ephemeris and shape from the Input page. "Away from ingress and egress" means more than 10 minutes
(plus 3 × the ephemeris uncertainty) from them, where a small timing error changes the predicted dip fast; a typed T0
has no uncertainty, so 30 minutes more, and without the target's RA and Dec another 10 minutes (the frame times can
then be up to 8 minutes off BJD). Each star is centered on its own light in every frame read,
as the run centers it (first on the reference frame, then on each frame from there). Through those frames it fits
a level, the step at the flip and the transit's depth (the
depth is fitted, not taken from the catalog, as the fit fits it), so the number is a forecast of the step the fit
will find. It keeps the set with the lowest step for the target plus its own noise, so a set has to earn a smaller
step against noisier comps (a fourth comp is preferred over three when the rest is within half a mmag). The
suggestions line ends with, for example, *Chosen on 76 of the night's 232 frames (comp survey: steadiness, the
sharpest frames' peaks, every frame in view; 35 before and 41 after the meridian flip, so steady on both pier sides,
the target's flip step with these comps +6.2 ± 1.4 ppt (fitted as the transit fit finds it: level, step and depth
through the frames read on both sides of the flip, away from ingress and egress)).* The step is in the fit's own units
and sign (ppt of flux, + means brighter after the flip), so you can hold it against the *flip step* the fit reports.
Expect the two to agree within the forecast's ±; the forecast's ± is larger, as it reads a third of the frames.

Why measure the target and not the comps: on one transit night the four comps on their own stepped −63, −2, +26 and
+66 ppt at the flip and cancelled in the set, leaving the target +6.4 ppt, while three stars that agreed with each
other to 3 mmag gave the target a step of −26.5 mmag. Only the target's own step, measured the way the fit measures it,
tells which set is right. The stars are centered as the run centers them (a few tenths of a pixel moves the step by
about 1.5 ppt when the comps' own steps are that large) and the step is fitted with a free depth on every frame read
away from ingress and egress; on that night it gave +6.2 ppt against the fit's +6.4.

**When the target's step is not measured.** The set is then chosen on steadiness alone, and a star that jumps at the
flip against the other stars ranks lower. This happens when:
- the mode is not Transits (a variable target's own change would read as a step). The line says *…, the target's
  flip step is not measured (the target's own changes would read as a step outside Transits)*;
- the Input page has no ephemeris and shape (period, T0, Rp/R*, a/R*);
- the frames carry no times, or fewer than 3 frames away from ingress and egress could be read on a side of the flip
  (the line says *too few frames read away from ingress and egress on one side of the flip*);
- the flip falls at ingress or egress with no baseline beyond it (a night that ends in transit): a step after the
  flip then looks just like a deeper transit (*the flip is at ingress or egress with no baseline beyond it, so the
  step cannot be told from the depth*);
- the aperture boxes hold a size the survey did not measure (the step changes a lot with the aperture);

In Transits the line says *…, the flip step is left to the transit fit (the reason)*, and the transit fit's own flip
test handles it (chapter 17).

**A loaded series.** The series' own comps come first when they pass tonight, so the series keeps its comps from night
to night. A series comp that fails is named in the Log: *Series comp TYC … fails tonight: raw peak up to 62,100 ADU on
the sharpest frames (over the linear limit 60,931 on 6 of 30). It is not suggested; Comp health after the run shows
whether to keep it.*

**What the lines say.** Each S line adds what the night's frames showed, for example *…, steady 2.1 mmag on 30
frames, flip step +0.8 mmag (the target against this comp alone), raw peak 41,200 ADU on the sharpest (68% of the
linear limit)*; when the target's step is not measured, the flip step reads *(against the other stars)*. The stars left out are named once in the Log with the reason: *Left out by the comp survey: TYC …
(scatters 4.2 × the stars of its brightness tonight (18.3 mmag): it may vary); APASS … (not measured on frames 41, 42
of the 30 read).*

**Each comp steady on both pier sides.** On a Transits night with a meridian flip the survey also judges each
comp on its own: the target's flip step against that one comp. A comp that jumps more than ±10 ppt at the flip (and
by more than 3 times its own error) is left out, with the reason in the same Log line: *TYC 5936-2126-1 (jumps −58.7
ppt at the meridian flip on its own (the target against it alone; a comp should stay within ±10 ppt on both pier
sides))*. Without this, the set could be two stars that jump the opposite way and cancel: the set's step looks small,
but the result then rests on both of them. On one night the comps' own steps ran smoothly across the
frame from −59 ppt at one edge to +63 ppt at the other, and a set of one from each end moved the depth from 1.3 % to
over 3 % and Tc by about 55 minutes when either was left out. Stars in the target's own part of the frame stay under
10 ppt. When that, with the other tests (frame edge, linear limit, color), would leave fewer than three comps, the
steadiest of the stars that jump (smallest own step first, then the steadiest tonight) are let back, one at a time,
until there are three (or none is left), and the S line says so: *…; only 2 comp candidates pass every test (frame
edge, linear limit, color, own flip step within ±10 ppt), so the steadiest of the others is used too: TYC … (own step
+12.4 ppt)* (or *no comp candidate passes every test …*). A star let back only ever adds to the comps that passed; it
never pushes one of them out. With a series loaded nothing is let back: the series' comps are its record (a
campaign such as HD 219134 keeps the comps its first night chose), so the let-back is there to start a new series off
with three well-chosen comps.
Three, not two: with only two comps, each refit of the Robustness check that leaves one out rests on a single star,
and the two refits just mirror each other. The flip-step set choice then keeps all three rather than going back to
a pair. When nothing passes you get *⚠ No good comp here tonight: …* instead of four poor rings: pick the
steadiest you can by hand and check Comp health after the run.

The survey only changes which stars are **suggested**. The photometry itself is the same, and the comps you mark are
yours: **Use comps…** and Comp health (chapter 11) stay as the safety net.
  - With a single light (or an image from another field) only the frame on the page is checked.
- **AAVSO sequence stars** that pass come first, then other catalog stars.

What a suggestion cannot know yet is how steady the star is: that shows after the run, in **Comp health…**
(chapter 11).

## The camera gain

### How the gain is measured

Each point's error bar counts the photons the star and the sky gave, so SHOBS-P needs the camera gain: how many
electrons one image unit holds. When the headers give it (EGAIN, written by NINA, ASIAIR, SharpCap, MaxIm and most
other capture programs), that is used. When they don't (MicroObservatory frames, some older software), SHOBS-P
**measures the gain from the night's own sky** at the start of the run, before the frames are measured:

1. It takes up to 24 pairs of neighboring frames spread through the night (12 pairs on frames over 8 megapixels),
   calibrated just as the run calibrates them, and looks at a central part of each (about 360,000 pixels; a whole
   MicroObservatory frame).
2. On each frame it fits a smooth background (the sky with its gradients) and takes it off, then finds the stars and
   masks them with a few pixels to spare, together with saturated pixels and the edge. (A pixel counts as
   saturated when the RAW pixel under it is at or over the raw limit.) Where the sky itself comes
   within a few times its own noise of the saturation level, that sky is masked too (its brightest noise would be
   cut off and the gain would come out high).
3. It subtracts the two frames of each pair. The sky's photon noise is different in the two frames, but everything
   fixed on the sensor (hot pixels, each pixel's own sensitivity, the master dark and flat) is the same in both and
   cancels. Half the variance of the difference is then the sky's photon noise plus the read noise. As a check that
   what is left really is plain noise, SHOBS-P compares that variance with the one from differences of neighboring
   pixels: for plain noise the two agree, while a passing cloud, moonlight or other structure the background missed
   adds to the first and hardly to the second. Stars too faint to be masked that moved between the two frames (a
   crowded field that drifts) do the same. A pair where the first is more than 5 % larger is dropped, and the log
   says how many were (*"3 pairs dropped: the sky had structure the background model missed (cloud, moonlight, or
   faint stars that moved between the frames)"*). Frames that other software aligned or registered before SHOBS-P
   have been resampled, which makes neighboring pixels alike, so nearly every pair is dropped even on a clear night;
   when most pairs are dropped the line says the frames may be resampled or the field very crowded. This check is
   Mike Fitzgerald's too.
4. The read noise comes from two raw darks at the lights' exposure in the **Dark** folder: their difference holds
   exactly the noise the lights carry without light (read noise plus the dark current's noise). Without such darks,
   two bias frames give the read noise alone (the gain then comes out a little low, the safe side). Without either,
   the photon-transfer line (step 5) gives it.
5. Gain = sky level ÷ (variance − read noise²) for each pair. A pair counts only when its sky variance is at least
   twice the read noise² (the sky's noise at least as large as the read noise): on a fainter sky a small error in the
   read noise, for example darks a little warmer than the lights, would move the gain a lot, so SHOBS-P falls back
   instead and says *"the sky is too faint against the read + dark noise …"*. The night's value is the median, with
   the spread of the middle two thirds of the pairs, widened by how well the read noise itself is known. When the
   read noise comes from the photon-transfer line, the log gives the gain as *"… +/- … electrons per image unit"*,
   the line's own uncertainty, and the EGAIN check below uses that. As a cross-check, SHOBS-P fits a **photon-transfer line** (variance against sky
   level across the night: its slope is 1 ÷ gain, its intercept the read noise squared; Janesick 2007). It is
   shown only when the night's sky changed enough to pin the slope down to better than 15 %. **It is a cross-check
   only: the gain used is always the frame pairs' median.** When the two disagree (the
   photon-transfer value lies outside the pairs' middle two thirds and more than twice its own error from their
   median), the line adds a plain note: *"The two do not agree within their uncertainties. SHOBS-P uses the
   frame-pair value (33.6): each pair measures the gain at its own sky level, while the photon-transfer slope rests
   on the night's brightest and faintest skies and is pulled by anything the background model does not follow there
   (thin cloud, moonlight, twilight); so if the photon-transfer value is the right one, the error bars are a little
   large (the safe side)."* (On one MicroObservatory night: 33.6 against 47.3 ± 5.9.) Either
   way it changes only the size of the error bars, never the magnitudes, and the transit fit widens its error bars when
   the scatter is larger than they say.

The background model and source mask, and taking the read noise from the darks first, are **Mike Fitzgerald's idea**
(EXOTIC, November 2026).

The log's **Photon noise** line then says, for example (a MicroObservatory night):
*"Photon noise: the headers give no EGAIN (camera gain in e-/ADU), so the gain is measured from the night's sky:
39.3 electrons per image unit (from 24 frame pairs, 38.9-39.4; read + dark noise 1.16 units from the darks, about
45.4 e- per camera pixel). Method: background model and source mask, idea by Mike Fitzgerald. Photon-transfer check
across the night: 37.1 +/- 2.7 electrons per image unit (the sky level ranged 1.1x over the pairs)."*

When the gain cannot be measured (fewer than 4 frames, or no darks or bias frames and a sky that hardly changed),
SHOBS-P falls back to an older estimate: the sky level ÷ the sky's variance in the stars' sky rings
on one frame. Read noise, faint stars and the pixels' own pattern add variance to that, so it is a **lower limit**
(28.7 on the same night) and the error bars come out on the safe (large) side. The line then says *"…so the gain
comes from the sky's own noise on one frame (28.7 electrons per image unit, a lower limit: error bars on the safe
side). It could not be measured from the night's sky: …"* with the reason. Darks at the lights' exposure in the Dark
folder are the easiest way to get a measurement.

With EGAIN in the headers, EGAIN is used and the night's measurement is a check: the line adds, for example, *"The
night's sky measures … electrons per image unit (0.97 x that; from 24 frame pairs)."* When the two differ by more
than 1.5 times either way, and the measurement's own spread does not reach EGAIN's value, a caution goes to the
Findings list (see [23. Messages explained](23-messages-explained.md)). On frames the camera binned, the measurement
also tells whether the camera summed or averaged the binned pixels (see "Camera binning and the gain" in
[7. Calibrate](07-calibrate.md)).

If you use SHOBS-FLUX and it has a camera profile for this camera at the same gain setting, offset and binning, the
log adds a plain note comparing the profile's bench gain and read noise with the night's, for example *"SHOBS-FLUX
camera profile zwo-asi2600mc-air__g100__o50__bin1: gain 0.25 e-/ADU (measured); the night's sky gives 0.26 e-/ADU,
they agree (within 4 %)."*

From 2.4.0 the profile's bench gain is also **used** when the headers give no EGAIN and the night's own sky cannot
measure the gain: before the gain remembered from earlier nights and the one-frame lower limit. The order is EGAIN,
then tonight's sky, then the SHOBS-FLUX camera profile, then the remembered sky gain, then the one-frame lower limit,
then 1 e-/ADU. The log says *"… so the SHOBS-FLUX camera profile's gain is used: 0.25 e-/ADU (about 0.25 electrons per
image unit; profile zwo-asi2600mc-air__g100__o50__bin1, measured)."*, and the settings file and transit report NOTES
name it. Like every gain choice, it changes only the size of the error bars. Pre-calibrated frames never use it
(their values may have been rescaled).

If the measured gain comes out clearly under the one-frame lower limit (below), which should not happen, the line adds
a plain note: *"Note: this is under the one-frame lower limit (…), which should not happen; …"*. The frames then
change from one to the next by more than the sky's noise (thin clouds, a moving gradient, poor tracking). "Clearly"
allows for how the two are taken: the lower limit in the marked stars' sky rings (a few hundred pixels each), at the
stars' places on the flat, the measurement over the central part of the frame; so the note needs the measurement's
whole range more than 15 % under the limit, and more again when the flat changes much across the field.

**It follows the flat.** The measurement gives the electrons per image unit in the central part of the frame. With a
master flat that number changes across the field (after the flat, an image unit in a vignetted corner holds fewer
electrons than one in the bright center), so SHOBS-P turns the measurement into the camera's gain and works out each star's value
at its own place, as it does with EGAIN.

**Stacks.** A stack holds the sum of its frames, so each image unit of a stack holds as many electrons as an image unit
of a single frame. When you run photometry on stacks (the Stack step), the gain is therefore measured on the single
frames that went into the stacks, calibrated as single frames, just as the night's own run measures it; the line then
ends *"…, measured on the single frames that went into the stacks (a stack is their sum: the same gain)"*. If those
frames cannot be read (moved or deleted), it is measured on the stacks themselves, read as they are, with the darks'
read + dark noise added up over the frames in a stack (*"… read + dark noise 2.31 units per stack of 4 frames (from
the darks, added up over the 4 frames), about 45.4 e- per camera pixel in a single frame …, measured on the stacks
themselves"*: the units figure is already the stack's, the electrons figure a single frame's). This needs stacks that
say they hold the sum of their frames (SHOBS-P's own do). If the frames were read but the night's sky could not give
the gain (too faint against the read noise, for example), the stacks, which hold the same sky, are not tried: the
one-frame lower limit is used, and the reason starts *"on the single frames that went into the stacks, …"*. If neither
works, the one-frame lower limit is used and the line says why for both.

The measurement takes about 5 seconds on a MicroObservatory night (24 frame pairs) and about as long on 26-megapixel
frames (12 pairs, a central part of each frame), on a fast desktop computer; the log says
*"Measuring the gain from the night's sky (24 frame pairs)…"* when it starts. It runs at the start
of the run (the busy bar says **Photometry on … lights…** meanwhile), on a sample of frames, never as an extra pass
over the whole night. Frames it has to read whole (XISF, compressed FITS, stacks) get at most 12 pairs, as do frames
over 8 megapixels. **Measure skipped frames** measures the same frames as the night's own run, so the added
frames get the same gain.

**When a night cannot measure it.** Each night whose sky measures the gain leaves the value behind for
that camera (camera name, gain setting, offset and binning, and the telescope name, TELESCOP, when the header
gives one: every MicroObservatory telescope calls its camera "Main"), in the file `shobs_p_sky_gain.json` in the SHOBS data
folder. A later night with no EGAIN whose own sky cannot give the gain (too few frames, clouds, a sky too faint
against the read noise) then uses the remembered value, the median of the last nights (up to 12), and the log says
*"… so the gain the sky measured with this camera before is used: 0.26 e-/ADU (about 0.26 electrons per image unit;
the median of 3 nights, the last 2026-11-14). It comes from the nights reduced before this one, so a rerun after
other nights of this camera are reduced can give slightly different error bars."* That is the one case where the order
you reduce nights in matters: a night that measures its own gain never uses the remembered value, and the settings
file records which was used. A SHOBS-FLUX camera profile for the camera comes before the remembered value (above).
Only a camera never measured before falls back on the one-frame lower limit, or on 1 e-/ADU.

**When EGAIN is far off.** With EGAIN in the headers, the night's sky is still measured as a check. Up
to 1.5 times apart nothing is said; between 1.5 and 2 times a ⚠ line says which way EGAIN looks wrong, and EGAIN is
still used. Over 2 times apart, with the measurement's whole spread beyond that mark, the sky's gain is used for the
error bars and EGAIN is not: *"Photon noise: the header gives EGAIN 1 e-/ADU (about 1 electrons per image unit), but
the night's sky measures 0.26 (0.26 x that; …). That is over 2x off, so the sky's gain is used for the error bars
and EGAIN is not (…)."* This changes the size of that night's error bars, not its magnitudes.

---

Previous: [26. Credits and how to cite SHOBS-P](26-credits-and-citing.md) · Back to the [table of contents](README.md)
