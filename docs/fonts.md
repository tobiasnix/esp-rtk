# Building the bundled fonts

The field app and sign-in page use RTK Sans (400/600), derived from Fira Sans
4.301, and RTK Mono (600), derived from Fira Code 6.002. The three WOFF2 files
are 30,776 bytes in total. Original attribution and OFL 1.1 notices are retained
in `fonts/OFL-Sans.txt`, `fonts/OFL-Code.txt` and the internal font name records.
The exact upstream Sans notice uses CRLF and trailing spaces; `.gitattributes`
preserves its bytes and treats that one notice as a binary diff. The license
hash checks remain mandatory. The RTK primary family names respect the Fira
reserved-name notice. See
`THIRD_PARTY.md` and `fonts/source-manifest.json` for exact provenance.

Normal `push.py . --build-only` builds use the committed fonts, perform no font
downloads and need no FontTools or Brotli. The board never needs these host tools,
source fonts, release archive or the source manifest.

For an explicit rebuild use CPython 3.13 on Linux x86-64 and a separate virtual
environment. Install the exact candidate wheels with hash checking:

```sh
python3.13 -m venv /tmp/rtk-font-build
/tmp/rtk-font-build/bin/python -m pip install --require-hashes -r requirements-fonts.txt
```

Prepare an explicit source-cache directory with these exact filenames:

- `FiraSans-Regular.ttf` and `FiraSans-SemiBold.ttf`: use each pinned raw source URL in the manifest.
- `Fira_Code_v6.2.zip`: use the pinned release URL in the manifest; extract its `ttf/FiraCode-SemiBold.ttf` member as `FiraCode-SemiBold.ttf` in the cache.
- `sans-license.txt` and `code-license.txt`: use each pinned license URL in the manifest.

Fetch these files yourself once. The builder never fetches sources or silently
uses a system font/cache. It verifies all hashes, archive/member identity,
exact output hashes, codepoints, family/weight, copyright/license records and
tabular digits. It stages and validates all outputs before atomically replacing
each destination. An input or generated-output validation failure replaces none.

```sh
/tmp/rtk-font-build/bin/python tools/build_fonts.py --source-cache /path/to/source-cache --check
/tmp/rtk-font-build/bin/python tools/build_fonts.py --source-cache /path/to/source-cache
```

`--check` compares fresh staged output with the committed font and notice bytes,
without rewriting them. `--output-dir` selects a scratch destination for a second
independent build. Two fresh processes reproduced the approved bytes on this
host. That evidence does not claim cross-platform or container reproducibility;
any supported environment must pass the same exact-hash check. CI remains manual
while automatic triggers are paused. No local Docker image verification is claimed.

The fixed Sans repertoire is U+0020–007E, U+00A0–00FF plus the punctuation and
scientific characters enumerated in the manifest (209 codepoints). Mono contains
32 codepoints for digits, units and signs. Uncovered text falls through the
complete system stacks. U+2212 is intentionally Mono-only; Greek, comparisons
and arrows intentionally fall through Mono to system fonts. Status symbols use
CSS/SVG geometry. The fonts have no hinting, so small text needs native browser
and device visual review. `font-display:swap` keeps text operable during slow or
failed loads, and font synthesis is disabled. Only the app preloads Sans 400;
the sign-in page uses the same CSS and adds no preload.

Font bytes must stay within 40,000 and canonical first-load assets within
320,000 bytes (JS 190,000; CSS 25,000; i18n 75,000). Browser/mock evidence cannot
replace the real AP cold-cache first-paint gate of at most three seconds for
both app and sign-in. The integrator owns that final device gate and the
font-versus-system-font decision before visual references are activated.
