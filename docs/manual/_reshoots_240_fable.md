# 2.4.0 Fable package review fixes (6 Dec 2026, build-240-fable)

Text updated in the chapters named. No shot taken (the 2.4.0 reshoot session waits for JAAVSO acceptance). Every shot
whose page changed is a RESHOOT (house rule: never reuse an image of a changed page).

| Shot | Chapter | What changed in it | Action |
|---|---|---|---|
| img/05-input-page.png (and any Input-page shot showing the Optics box) | 5, 4 | **Mount** is two radio buttons (German equatorial / Alt-az), not a drop-down (P1b-9); hints wrap to the card | RESHOOT |
| img/07-calibrate-*.png (any Calibrate-page shot) | 7 | the two long hints wrap to the window's width (P1b-7) | RESHOOT |
| img/13-period.png | 13 | Period box: **Best** now has a ± and **Basis** ends ", HJD" when RA/Dec and the site are known; the fold uses HJD (P3-10) | RESHOOT |
| img/14-extremum.png | 14 | Time of max/min: hint text above the boxes reworded (P3-12); result has a **timed on: …** line (P3-7); error smaller on nights with a period (P3-2) | RESHOOT |
| img/15-webobs-offer.png | 15 | status line after Save AAVSO report: *Saved … (it holds the night …) — upload to AAVSO WebObs with …* (P3-9) | RESHOOT |
| img/20-field-scan-output.png | 20 | header names the third test (a run of 3 points beyond 3σ, P4-1); **Suspect by** may read *run (dip, N points)*; Marks/Suspects/Checks buttons grey with a hover reason instead of a status-line message (P4-9); **Hide known variables** greyed when no VSX/SIMBAD check was made | RESHOOT |
| img/21-check-neighbors.png | 21 | no **Comps and check** group; map legend without "grey: comps, check" (P4-7); note reads *No measured star inside the aperture plus sky ring* and names a blended neighbor (P4-4); **Save to suspects file** greyed with a hover reason for a non-suspect (P4-9) | RESHOOT |
| img/21-outside-data.png (if shot) | 21 | the box: ✖ on a survey's line when it answered unreadably; half/twice-period support line; sky-coverage sentence (P4-2, P4-16, P4-17) | RESHOOT |
| img/20-discovery-photometry*.png (any shot showing **Known variables in the field…**) | 20 | button greyed with a hover reason until the field check has marked variables (P4-9) | CHECK |
| img/05-input-page.png | 5 | **Site unknown** tick box under the Site box (S-6); Output row says *empty: results go to the Output folder beside Lights (…)* when the box is empty (S-9) | RESHOOT |
| img/07-calibrate-*.png | 7 | **Calibrate anyway (lights that look already calibrated)** tick box beside Build masters and calibrate (S-8) | RESHOOT |
| img/08-photometry-page*.png (any Variables/Transits Photometry image) | 8 | orange shaded comp-safe band along the frame edges, and before the drift is read a dashed line at 3 × sky out (S-3) | RESHOOT |
| any shot showing Suggest…, Comp health…, Watch stars…, Save field image, Fit, NEB check…, Fit nights or Corner plot greyed | various | these buttons now grey with a hover reason when they cannot work (S-2) | CHECK |
| img/17-multinight-window.png | 17 | if the shot shows the window's busy bar: now house green, not pale beige (D10 / X-14) | CHECK |
| any status-strip shot taken right after a job | various | the status words return to the left edge after the busy bar hides (D10 / X-15) | CHECK |
| every shot showing a green final-action button: Run photometry, Scan field, Build masters and calibrate, Fit, Refit period, Save AAVSO report, Variable View / Transit View, Apply, Measure, Export…, Save plot PNG…, Save timing CSV…, Fit nights, Save to suspects file, Open release page, Choose this night | various | the final-action button is now house green, not orange (X-17) | RESHOOT |
| img/26-credits-page.png | 26 | new-version tick box reads *Check for new versions at start (asks GitHub once a day; never downloads anything)* (X-17); SHOBS-FLUX and SHOBS-DATA in the credits list (X-19) | RESHOOT |
