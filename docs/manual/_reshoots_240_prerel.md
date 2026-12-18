# 2.4.0 pre-release fixes: screenshots

No screenshots are taken until 2.4.0 is complete (the 2.4.0 reshoot waits on JAAVSO #4101). Pre-release fixes of
13 Dec 2026: #138, #139, #140, the series-line wording, the catalog-fetch nits and the 12 Dec nits.

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any img/05-*.png or img/10-*.png showing the Input page's series line | 05 / 10 | *… After the run you'll be asked to add the night.* now reads *… The run adds the night (it asks only when something needs weighing).* | RESHOOT |
| any shot of the status line right after Load series | 10 / 23 | *… Reduce the new night: the run adds it; …* (was *… then choose Add; …*) | CHECK |
| any shot showing a frame's FWHM (the Photometry page's frame line, the Blink page, a seeing plot) | 08 / 09 | #139: the FWHM is the star's own size, no longer measured inside the aperture (usually a little different) | CHECK |
| any shot of the Log after a survey with an aperture trial | 08 / 23 | #138: *… not set because the stars it was judged on are … mag fainter …* or *… has a series on disk …* | CHECK |
| any img/08-*.png showing the Photometry page's options row | 08 | a small gray word beside **raw sat ADU** (*from SHOBS-FLUX* on John's PC; the box may read 60931) | RESHOOT |
| any shot of the Period box with a few far-apart nights | 13 | the verdict may read *⚠ Doubtful … the cycle count between them is open …* | CHECK |
| any shot of the night table or Log after a run with smeared frames | 09 / 12 | *smeared* flag and its Log line | CHECK |
| img/05-input-page.png (and any shot of the Output row with the box empty) | 05 | *empty: results go to the Output folder beside their night's Lights (…)* (was *… beside Lights …*) | RESHOOT |

## #135 (14 Dec 2026): which catalog magnitude a new comp gets

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any shot of the Stars panel or an S line showing a non-sequence comp's V and its source | 08 / 09 / 27 | the V and *(APASS DR9)* may now read *(Gaia DR4)* (Gaia's synthetic V comes before APASS), and B−V *(APASS DR9)* may read *(Gaia DR4)*; stars with only V from G still show APASS | CHECK |
| any shot of the circle labels on a solved image (no sequence) | 08 | labels are the star's best V, which may now be Gaia's synthetic V (a tenth may change) | CHECK |
| img/20-* Field scan summary hint | 20 | *(best of AAVSO, Gaia, APASS, Tycho per star)* (was *AAVSO, APASS, Gaia, Tycho*) | CHECK |

## #143 (15 Dec 2026): a slow Gaia archive is put to use late

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any Log shot with the catalog timing line | 08 / 23 | only when the archive was slow: *Gaia DR3 used for now in place of Gaia DR4* (was *… used tonight …*), and a later line *Gaia DR4 (the ESA archive) answered after the solve …*; an archive on time reads as before | CHECK (no change expected) |

## #144 (15 Dec 2026): DR3 synthetic Johnson for DR4 stars without it

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any shot showing a bright comp's catalog V, source line or label (HD 219134 fields) | 08 / 10 | a star brighter than G 10 now reads DR3's synthetic V, named *Gaia DR3*, source line *(Johnson from Gaia DR3 GSPC)* | CHECK; reshoot if a shot shows such a star |

## #145 (15 Dec 2026): robustness refits on a fit limit

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any Transit fit page shot with Robustness check notes or result line | 17 | a fit on a limit: notes *Inconclusive: the night as fitted runs to a limit …* with ⚠, result line *Robustness (inconclusive, fit on a limit): …*; any refit on a limit: *… On a fit limit (left out of the range and spread): …* | CHECK; reshoot if a shot shows a fit on a limit |

## #146 (15 Dec 2026): the target's sky ring cut by the frame edge

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| any Stars panel shot with the target near the frame edge | 07 / 08 | the target now gets a ⚠ when its sky ring runs past the edge on this frame or over the night | CHECK; reshoot if a shot shows such a target |
| any Output-page night table shot | 12 | a night measured again where the target's ring reached the edge counts *sky ring cut* in Flags | CHECK |
| any Log shot after a run | 08 / 23 | a *⚠ …'s sky ring runs past the frame edge in N of M frames …* line when it happened | CHECK |
| any Transit fit shot with the Points row or the notes | 17 / 18 | *Refit with flagged frames* also for sky-ring-cut frames; the *N frames left out of the fit: the target's sky ring …* note | CHECK |
| any Log shot with the *Photometry done: …* line | 08 / 12 | can end *…, N sky ring cut).* | CHECK |

## #147 (16 Dec 2026): known variables tied by brightness as well as position

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| img/20-field-scan-output.png (Field scan page: table's VSX column, orange known-variable squares, Hide known variables) | 20 | a star tied to a known variable by position only, where the brightness does not fit, is no longer marked known (its VSX column reads *not in VSX or SIMBAD*) | CHECK; reshoot if a shot shows such a star |
| any Known variables window shot | 20 | a refused variable reads *not measured: S…, N″ away, is a brighter/fainter star (…), so it was not taken for this one; the variable itself: …* | CHECK; reshoot if a shot shows one |

## #148 (16 Dec 2026): Time of max/min half-window

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| img/14-extremum.png (GSC 03308-00462, a measured maximum) | 14 | nothing for a night that times (the automatic window is unchanged); only refusals read differently | CHECK (no change expected) |

## #147/#148 build fixes (18 Dec 2026): Fable R2/R3, and John's 17 Dec additions (a)-(c)

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| img/20-field-scan-output.png (Field scan page: Best period column, periodogram title) | 20 / 21 | a star whose best peak lies in the gray zone (longer than half its run) reads *no period (longer than the data can test)* in Best period, and the periodogram title says so with the highest peak; a short run (the Auriga 16-17 Dec one, 0.087 d) shows it on most rows | RESHOOT if the shot's run is short enough for any listed star to show it, else CHECK |
| img/20-field-scan-output.png (VSX column) | 20 | two different VSX variables closer than the match radius, both measured, are now both KNOWN, each under its own name | CHECK; reshoot if a shot shows such a pair |
| any Known variables window shot | 20 | such a pair is two rows (one per star), each with its own scan star | CHECK; reshoot if a shot shows one |
| any Log or status-line shot with a catalog that did not answer | 08 / 23 | a server error inside a sentence has no stray '.' (*VizieR request failed, 138 s …*, was *failed., 138 s*) | CHECK; reshoot if a shot shows one |
| any Log shot of a second solve of the same field (target marked after a field solve) | 08 | the Gaia archive is no longer asked twice for one field: the second solve reads the first's answer (or waits for it) | CHECK |
| img/14-extremum.png | 14 | nothing for a night that times; the night-edge refusal now gives the whole night's count on the short side | CHECK (no change expected) |
