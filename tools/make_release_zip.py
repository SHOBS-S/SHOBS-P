"""Builds the SHOBS-P release zip (2.2.19, #23 / #33).

    python3 tools/make_release_zip.py [OUT.zip] [--src REPO] [--top clearv_photometry]

Zips the app files of the repository into one top folder (clearv_photometry/, as every release so far) and stores
Unix permissions with each file, so the Linux and Mac launchers (*.sh, *.command) stay executable when the zip is
unpacked with Archive Utility on a Mac or unzip on Linux (0755 for those, 0644 for the rest). Windows ignores them.

What goes in: the files git tracks (git is required), minus what is for developers only:
docs/, tools/, tests/ (unit tests, 2.2.20), .github/, .gitignore, .gitattributes, README.md (GitHub's page; README.txt is the one in the zip),
CITATION.cff, and run-time leftovers (__pycache__, *.pyc, selftest_log.txt, selftest_reports/, settings, logs).
The list of files is printed, so check it against the previous release before attaching the zip. It refuses to build
when an app file (*.py, *.sh, *.command, *.ps1, *.bat, requirements.txt) in the top folder is not tracked by git: a new
module left out of the zip would stop the shipped app with ModuleNotFoundError. Commit (or delete) it first.

2.4.0 beta (John 28 Nov 2026): --beta builds a beta copy for testers instead: top folder clearv_photometry_beta (so
unzipping it never replaces the release folder), the marker file BETA_MARKER at the top (the testers' terms, and
what the launchers check), BETA_BUILD = True baked into the zipped clearv_app.py (beta review M2: the app stays a
beta when the marker is lost), a beta section at the top of README.txt, and no Create shortcut(s) files (a beta
must never take over the release's icon). A release build refuses when git tracks the marker file.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import subprocess
import sys
import time
import zipfile

TOP_DIRS_OUT = {"docs", "tools", "tests", ".github", ".git", "selftest_reports", "__pycache__"}  # 2.2.20: + tests
FILES_OUT = {".gitignore", ".gitattributes", "README.md", "CITATION.cff", "selftest_log.txt", ".shobs_p_settings.json"}
PATTERNS_OUT = ("*.pyc", "*.log", "*.zip", "*~", ".DS_Store")
EXECUTABLE = ("*.sh", "*.command")


BETA_MARKER = "BETA - NOT FOR SUBMISSION.txt"   # the same name as clearv_app.BETA_MARKER
BETA_LEAVE_OUT = {"Create shortcuts.bat", "Create shortcut.command"}
BETA_TEXT = """SHOBS-P {version} BETA - NOT FOR SUBMISSION

This folder is a beta copy of SHOBS-P {version} for testing. It is not a release.

The one condition: nothing made with this beta goes to any data repository: not AAVSO (WebObs or the
AAVSO Exoplanet Database / Exoplanet Watch, or a VSX submission), not ExoFOP, not ExoClock. Use your SHOBS-P
2.3.6 release for anything you submit. In this copy the submission saves and upload pages are grayed out,
and its reports, CSVs, settings files and plots say "BETA - not for submission".

Keep 2.3.6 installed. Unzip this beta into its own folder (clearv_photometry_beta), never over 2.3.6.
Start it from this folder: run_windows.bat (Windows), "Start SHOBS-P.command" (Mac) or ./run_linux.sh (Linux).
It makes no Desktop or menu icon, so your SHOBS-P icon keeps starting 2.3.6. Run one version at a time.

The beta keeps its own settings (its first start copies your 2.3.6 settings), its own log
(.shobs_p_beta.log in your home folder: send it with a bug report), its own color term, and its own
calibration masters ("SHOBS-P masters (beta)" folders). It can open your series, but it never writes into
them: its changes go to NAME_BETA.cvseries beside them, which 2.3.6 cannot open. Times of maximum/minimum
go to NAME_BETA.csv the same way. Opening a release series in the beta just to look shows it as not saved
(the beta copy is not on disk yet), so Close or Load series offers to save it: say No if you only looked.
Your 2.3.6 release should never be pointed at a "SHOBS-P masters (beta)" folder or a NAME_BETA file.

The manual's screenshots are from 2.3.x. Where a picture and the screen differ, the text is right.

Please send findings, bugs and nits to John Armbrust (krossbow@nctv.com). Thank you for testing!
"""

BETA_README = """*** THIS IS A BETA COPY, NOT A RELEASE ***
Read "BETA - NOT FOR SUBMISSION.txt" in this folder first. Nothing made with this beta goes to any data
repository. This beta has no "Create shortcuts.bat" / "Create shortcut.command": start it with
run_windows.bat (Windows), "Start SHOBS-P.command" (Mac) or ./run_linux.sh (Linux) in this folder, and keep
your 2.3.6 release for submissions. The install steps below are for the release.

"""

APP_PATTERNS = ("*.py", "*.sh", "*.command", "*.ps1", "*.bat", "requirements.txt",
                "message_help.json",   # 2.4.0 (#102): the Findings panel's What to do words
                "shared_manifest.json")   # Fable review D4: the shared files' hashes (the self-test reads it)


def git_files(src: str, *extra: str) -> list[str] | None:
    """git ls-files in src (paths with forward slashes), or None when src is not a git checkout / git is missing."""
    try:
        out = subprocess.run(["git", "-C", src, "ls-files", "-z"] + list(extra), capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [n for n in out.decode("utf-8").split("\0") if n]


def untracked_app_files(src: str) -> list[str]:
    """Top-level files that look like part of the app but that git does not track (so would be left out)."""
    others = git_files(src, "--others", "--exclude-standard") or []
    return sorted(n for n in others if "/" not in n and any(fnmatch.fnmatch(n, p) for p in APP_PATTERNS))


def wanted(rel: str) -> bool:
    parts = rel.split("/")
    if parts[0] in TOP_DIRS_OUT or "__pycache__" in parts:
        return False
    name = parts[-1]
    if len(parts) == 1 and name in FILES_OUT:
        return False
    return not any(fnmatch.fnmatch(name, p) for p in PATTERNS_OUT)


def zip_manifest(src: str, names: list):
    """The shared_manifest.json a zip of `names` carries: the repository's, minus the rows of files the zip leaves
    out (a beta's Create shortcut(s) files). Returns (bytes, rows the zip still lacks); the bytes keep the
    repository's layout (2-space JSON, LF, final newline) so the file reads as sync_shared.py writes it."""
    import json
    with open(os.path.join(src, "shared_manifest.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    held = set(names)
    doc["files"] = [r for r in doc.get("files") or [] if r.get("file") not in BETA_LEAVE_OUT or r.get("file") in held]
    missing = [r.get("file") for r in doc["files"] if r.get("file") not in held]
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), missing


def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", default="SHOBS-P_release.zip", help="zip to write (default SHOBS-P_release.zip)")
    ap.add_argument("--src", default=here, help="the repository folder (default: the one this tool is in)")
    ap.add_argument("--top", default=None, help="top folder inside the zip (default clearv_photometry, or "
                    "clearv_photometry_beta with --beta)")
    ap.add_argument("--beta", action="store_true", help="a beta copy for testers (not a release)")
    args = ap.parse_args()
    if args.top is None:
        args.top = "clearv_photometry_beta" if args.beta else "clearv_photometry"

    src = os.path.abspath(args.src)
    tracked = git_files(src)
    if not tracked:
        print("%s is not a git checkout (or git is missing): the zip is built from git's list of files only." % src)
        return 2
    missing = untracked_app_files(src)
    if missing:
        for n in missing:
            print("PROBLEM: %s is not tracked by git, so it would be left out of the zip. Commit it (or delete it)." % n)
        return 1
    if BETA_MARKER in tracked:
        print("PROBLEM: git tracks %r: a release would be a beta. Remove it from git." % BETA_MARKER)
        return 1
    names = sorted(n for n in tracked if wanted(n) and os.path.isfile(os.path.join(src, n))
                   and not (args.beta and n in BETA_LEAVE_OUT))
    if "clearv_app.py" not in names:
        print("clearv_app.py is not in %s: is --src the SHOBS-P folder?" % src)
        return 2
    problems = []
    # independent review R3-4: never ship a shared file that fails the self-test's own check
    sys.path.insert(0, src)
    try:
        import shared_check
        for text in shared_check.check(src):
            print("PROBLEM: " + text + ": the zip's self-test would fail. Run the build kit's sync_shared.py on "
                  "this folder (shobs-build-kit), never edit the file here.")
            problems.append(text)
    except Exception as exc:
        print("PROBLEM: the shared-files check could not run (%s)" % exc)
        return 1
    if problems:
        return 1
    # kit sync (Fable K1-1): the zip's own manifest lists exactly the carried files the zip holds. A beta leaves out
    # the Create shortcut(s) files, so its shared_manifest.json drops their rows; otherwise every beta tester's
    # self-test would fail one check. The gate then runs against the zip's own file list (a release's too).
    manifest_bytes = None
    if "shared_manifest.json" in names:
        # Fable close-out review (minor 5): a release that lost a carried file is refused here too
        zipped, missing_rows = zip_manifest(src, names)
        if args.beta:
            manifest_bytes = zipped
        for row in missing_rows:
            problems.append("shared_manifest.json lists %s, which the zip does not hold" % row)
        if problems:
            for text in problems:
                print("PROBLEM: " + text)
            return 1
    # independent review R3-17: the README's title and the citation carry the app's version
    ver = None
    with open(os.path.join(src, "clearv_app.py"), encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("APP_VERSION = "):
                ver = line.split("=", 1)[1].strip().strip("\"'")
                break
    if ver and not args.beta:
        with open(os.path.join(src, "README.txt"), encoding="utf-8") as fh:
            first = fh.readline()
        with open(os.path.join(src, "CITATION.cff"), encoding="utf-8") as fh:
            cff = fh.read()
        if ver not in first:
            problems.append("README.txt's first line does not say %s" % ver)
        if 'version: "%s"' % ver not in cff:
            problems.append("CITATION.cff's version is not %s" % ver)
        if problems:
            for text in problems:
                print("PROBLEM: " + text + " (bump it for the release).")
            return 1
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        top = zipfile.ZipInfo(args.top + "/", date_time=time.localtime()[:6])
        top.create_system = 3
        top.external_attr = (0o40755 << 16) | 0x10  # a folder, rwxr-xr-x (+ the MS-DOS folder flag)
        zf.writestr(top, b"")
        if args.beta:
            import re
            with open(os.path.join(src, "clearv_app.py"), encoding="utf-8") as fh:
                m = re.search(r'^APP_VERSION = "([^"]+)"', fh.read(), re.M)
            text = BETA_TEXT.format(version=m.group(1) if m else "?").replace("\n", "\r\n")   # Notepad-friendly
            info = zipfile.ZipInfo(args.top + "/" + BETA_MARKER, date_time=time.localtime()[:6])
            info.create_system = 3
            info.external_attr = (0o100000 | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, text.encode("utf-8"))
            print("  0644 %s (beta marker)" % BETA_MARKER)
        for rel in names:
            path = os.path.join(src, rel)
            with open(path, "rb") as fh:
                data = fh.read()
            if args.beta and rel == "clearv_app.py":
                # beta review M2: baked in, so the copy stays a beta without its marker file
                import re as _re   # re-review N4: also in a CRLF checkout
                data, n = _re.subn(rb"\nBETA_BUILD = False(\r?\n)", rb"\nBETA_BUILD = True\1", data)
                if n != 1:
                    problems.append("clearv_app.py: the line 'BETA_BUILD = False' was not found exactly once")
            if manifest_bytes is not None and rel == "shared_manifest.json":
                data = manifest_bytes
            if args.beta and rel == "README.txt":
                crlf = b"\r\n" in data
                head = BETA_README.replace("\n", "\r\n" if crlf else "\n").encode("utf-8")
                data = head + data
            executable = any(fnmatch.fnmatch(rel.split("/")[-1], p) for p in EXECUTABLE)
            if executable and b"\r\n" in data:
                problems.append(rel + " has Windows (CRLF) line endings: bash cannot run it")
            info = zipfile.ZipInfo(args.top + "/" + rel, date_time=time.localtime(os.path.getmtime(path))[:6])
            info.create_system = 3  # Unix, so unzip and Archive Utility apply the permissions below
            info.external_attr = (0o100000 | (0o755 if executable else 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
            print("  %s %s" % ("0755" if executable else "0644", rel))
    print("%d files -> %s (top folder %s/)%s" % (len(names) + (1 if args.beta else 0), os.path.abspath(args.out),
                                                args.top, " BETA" if args.beta else ""))
    for p in problems:
        print("PROBLEM: " + p)
    if problems and args.beta:
        os.remove(args.out)   # re-review N4: a beta zip with a problem (e.g. not baked) is never left behind
        print("The beta zip was deleted because of the problem above.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
