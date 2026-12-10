# Third-party code

Files that carry their own license notice are not relicensed by the
`SPDX-License-Identifier: AGPL-3.0-only` marking of the project code.

## `qr.js`

`qr.js` is a minified browser bundle of **QRCode for JavaScript** by
Kazuhiko Arase, Copyright (c) 2009. The implementation is under the MIT
license and comes from the package source `qrcode-terminal/vendor/QRCode`
as shipped with Debian.

Project: <https://github.com/kazuhikoarase/qrcode-generator>

License text:

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to
> deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
> sell copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
> FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
> IN THE SOFTWARE.

## `fonts/` — RTK Sans and RTK Mono

RTK Sans Regular/SemiBold are OFL 1.1 derivatives of Fira Sans release 4.3,
internal version 4.301, from bBoxType/FiraSans commit
`f54eeb3124c63fe9b5bcd36d09d1cd46788cd15e`. RTK Mono SemiBold is an OFL 1.1
derivative of Fira Code release 6.2, internal version 6.002, from tonsky/FiraCode
commit `eee6db993696aba61ff4eef03698e2987d79910c`.

The derivatives retain the original copyright, designer and license records.
Fira Sans reserves the name **Fira** in its internal copyright notice; the new
primary family, style, full, unique and PostScript names use **RTK Sans** and
**RTK Mono**. The filenames identify their upstream sources, and imply no
upstream endorsement. Modifications are fixed Unicode subsets, removal of
hinting and unused layout features, the primary name changes, and WOFF2 encoding.
Sans retains kerning, text ligatures, marks and tabular digits. Mono removes
programming ligatures and retains marks and tabular digits.

Original, unmodified license notices are [Sans OFL](fonts/OFL-Sans.txt) and
[Code OFL](fonts/OFL-Code.txt). Their differing upstream source and font copyright
records are retained, including the Fira reserved-name notice in the Sans font.
The [source manifest](fonts/source-manifest.json) records pinned URLs, versions,
all source, release archive, license and output SHA256 hashes, exact codepoints
and layout features. [Font build instructions](docs/fonts.md) describe the
explicit offline build and its pinned host dependencies. Font software and
notices are distributed under OFL 1.1, independently of the application license.
