# SPDX-License-Identifier: AGPL-3.0-only
"""The shipped app.js as program text before the build's indent strip (R-265 point 2); no test discovery.

push.py removes the leading whitespace of every app.js line as the last render step. Host tests that cut
declarations out of the bundle by their indentation (a top-level function ends at "\\n}\\n", members start
with "\\n  ") or hash such cut-outs read APP_JS_TEXT instead of the committed file: the same render without
that last step. tests/test_indent_strip.py proves with Acorn that it is token for token the committed
app.js (same tokens, comments and line count), and tests/test_build.py that the committed app.js is the
build of src/. What these tests prove of the program's behaviour (the declarations a cut contains, the
code they run) therefore holds for the shipped file by that token proof. Properties of the TEXT itself
do not carry over: hashes of cut-out function source (the pin probe, `Function.prototype.toString()`)
describe the text before the strip, and the shipped function source differs in its indentation.
"""
import atexit
import functools
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import push  # noqa: E402

APP_JS_TEXT = push.render_app_js(ROOT, strip_indent=False).decode("utf-8")


@functools.lru_cache(maxsize=None)
def app_js_text_path():
    """A temporary file with APP_JS_TEXT, for Node scripts that read the bundle from disk."""
    folder = tempfile.mkdtemp(prefix="app-source-")
    atexit.register(shutil.rmtree, folder, True)
    path = os.path.join(folder, "app.js")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(APP_JS_TEXT)
    return path
