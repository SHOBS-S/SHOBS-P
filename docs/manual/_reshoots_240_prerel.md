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
| any shot showing a bright comp's catalog V, source line or label (HD 219134 fields) | 08 / 10 | a star brighter than G 10 (or left out of the DR4 GSPC) now reads DR3's synthetic V, source line *(Johnson from Gaia DR3 GSPC)*, notes *from Gaia DR3* | CHECK; reshoot if a shot shows such a star |
