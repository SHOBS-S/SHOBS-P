# 26. Credits and how to cite SHOBS-P

SHOBS-P stands on a great deal of other people's work: Python libraries, star catalogs, online services and
published methods. When you publish results made with it, please credit those sources, and SHOBS-P itself.

## The Credits and sources page

To see every source SHOBS-P uses:

1. Click **Credits and sources** at the bottom of the sidebar.
2. At the top, **How to cite SHOBS-P** shows the suggested citation for the version you are running. Click **Copy**
   to put it on the clipboard (the status line says **Citation copied to the clipboard.**). See "How to cite SHOBS-P"
   below.
3. Read the list under it. It has three parts:
   - **SOFTWARE**: Astropy, photutils, ccdproc, NumPy, SciPy, Matplotlib and tzfpy (2.4.0: the site's time zone
     from its latitude and longitude; MIT License. Its time zone boundaries come from timezone-boundary-builder,
     built from OpenStreetMap data, © OpenStreetMap contributors, under the Open Database License (ODbL)).
   - **CATALOGS AND SERVICES**: Gaia DR4 and DR3 (with a link to ESA's DR4 page, whose papers to cite), APASS, Tycho-2, AAVSO VSX, the AAVSO Variable Star Plotter, SIMBAD,
     the NASA Exoplanet Archive (planet values and TESS TOI status), ExoFOP, ExoClock (planet priorities), the
     surveys **Outside data…** asks (ZTF light curves from IRSA, TESS Quick-Look Pipeline light curves from MAST, the
     ATLAS variable-star catalog, and Gaia DR4's variability tables and epoch photometry; 2.4.0), the ARI Heidelberg
     copy of Gaia DR4 (asked when ESA's archive does not answer) and VizieR.
   - **METHODS**: the published methods behind the period search, the color transformations, the transit model,
     the MCMC sampler, the red-noise estimate, the error bars, the gain measured from the night's sky (2.4.0; see
     below), the timing methods, the Sun's position (for the approximate BJD_TDB of a report that has no site) and
     more.

   From 2.4.0 the transit model is the exact formula for quadratic limb darkening of Mandel & Agol (2002, ApJ 580,
   L171), written for SHOBS-P, with its elliptic integrals worked out by Bulirsch's method (1969, Numer. Math. 13,
   305). Earlier versions added up 200 thin rings of the star to get the same curve.

   For each source the page says what SHOBS-P uses it for and gives the reference. Sentences in quotes are the
   acknowledgements each source asks for, in its own words.
4. To keep a copy, click **Save credits as text…**. It writes `SHOBS-P_credits.txt` (into the Output folder if one is
   set), with the citation at the top.
5. Click **Back** to return to the step you came from.

![The Credits and sources page](img/26-credits-page.png)

The status strip's second line is a short version of the same credits, always on screen.

### What to include in a paper or article

Include the quoted acknowledgement and reference of each source your result actually used. For example:

- any result: Astropy, photutils, NumPy, and the catalogs your comparison stars came from (the Photometry page says
  which catalog each magnitude came from);
- a light curve with comparison stars from the AAVSO sequence: the AAVSO Variable Star Plotter;
- a transit fit: the NASA Exoplanet Archive (for the planet's parameters) and the transit and limb-darkening
  methods; ExoClock too if you used its priority list or ephemeris;
- a field scan: VSX and SIMBAD (for the known-variable check); ZTF, TESS QLP, ATLAS and Gaia DR4 when you quote what
  **Outside data…** found.

When in doubt, include the whole list from the saved text file in an appendix or a data note.

From 2.4.0 the list ends with **SHOBS apps**: SHOBS-FLUX (its camera profile's linear limit, saturation and bench
gain) and SHOBS-DATA (its library folder and the night's quality check), the two sister apps whose files SHOBS-P reads.
SHOBS-P works fully without either.

An AAVSO report or an ExoFOP upload does not need these credits; they are for published work.

## How to cite SHOBS-P

SHOBS-P is archived on Zenodo. Each release has its own DOI, so you can cite the exact version you used. One DOI
always points to the latest version:

**DOI: [10.5281/zenodo.23417063](https://doi.org/10.5281/zenodo.23417063)**

The suggested citation, exactly as the Credits page shows it (and copies with **Copy**):

> Armbrust, J. W., and Shiloh Hill Observatory, SHOBS-P: Shiloh Hill Observatory Photometry, version 2.4.0, Zenodo,
> doi:10.5281/zenodo.23417063 (all versions)

"(all versions)" says the DOI is the concept DOI, which always leads to the newest release; SHOBS-SCHED, SHOBS-FLUX and
SHOBS-DATA cite themselves and each other in the same form.

The version in it is always the one you are running.

In BibTeX:

```bibtex
@software{shobs_p,
  author    = {Armbrust, John W. and {Shiloh Hill Observatory}},
  title     = {{SHOBS-P: Shiloh Hill Observatory Photometry}},
  version   = {2.4.0},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.23417063},
  url       = {https://doi.org/10.5281/zenodo.23417063}
}
```

Always give the version you used. It is at the bottom of the sidebar (**Version 2.4.0**), in the citation on the
Credits page, and in the `#SOFTWARE=SHOBS-P 2.4.0` line of every AAVSO report SHOBS-P writes.

To cite one specific release rather than the latest, open the DOI above. The Zenodo page lists every version with
its own DOI; use the one for your version.

### CITATION.cff

The program's GitHub repository contains a file **CITATION.cff** with the same information in a standard,
machine-readable form: title, authors (John W. Armbrust and Shiloh Hill Observatory), version, release date, DOI, license and a short
description. On the repository's GitHub page, the **Cite this repository** button (in the right-hand sidebar) turns
it into an APA or BibTeX reference you can copy. Reference managers such as Zotero can read it too.

## License

SHOBS-P is free software under the GNU General Public License, version 3 or later. You may use it, share it and
change it under that license's terms. It comes with no warranty. The full text is in the **LICENSE** file in the
program folder.

## Ideas from other observers

- **Gain from the night's sky** (2.4.0): fitting a smooth background, masking the stars, and taking the read noise
  from the darks first, so the camera gain can be measured when the headers give none, is **Mike Fitzgerald's**
  idea (EXOTIC, Exoplanet Watch), from the November 2026 discussion of Joanna Puszkarska's WASP-50 b MicroObservatory
  night. SHOBS-P adds the difference of neighbouring frames and a photon-transfer check (Janesick 2007). See "The
  gain behind the error bars" in [8. Photometry basics](08-photometry-basics.md).

## How SHOBS-P was made

SHOBS-P was designed, tested and checked against real observations at Shiloh Hill Observatory. Most of the code was
written with the help of an AI assistant (Anthropic's Claude), working to the observatory's specifications and
checked against its data.

Bug reports, questions and ideas are welcome on the project's GitHub Issues page (see
[24. Troubleshooting](24-troubleshooting.md)).

---

Previous: [25. Glossary](25-glossary.md) · Next: [27. How SHOBS-P chooses comps and measures the gain](27-how-comps-and-gain-are-chosen.md)
