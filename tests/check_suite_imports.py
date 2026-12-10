# SPDX-License-Identifier: AGPL-3.0-only
"""Import each tracked test independently from scratch, with hardware disabled."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from source_checks import repository_files

REPO = Path(__file__).resolve().parents[1]


def main():
    modules = sorted(Path(name).stem for name in repository_files(str(REPO))
                     if name.startswith("tests/test") and name.endswith(".py") and name.count("/") == 1)
    environment = dict(os.environ, ESP_RTK_NO_DEVICE="1", PYTHONDONTWRITEBYTECODE="1")
    # Imported modules must not inherit the invoking hook/export checkout's
    # Git index. Their own Git fixtures establish an isolated environment.
    environment = {key: value for key, value in environment.items() if not key.startswith("GIT_")}
    failed = []
    with tempfile.TemporaryDirectory(prefix="esp-rtk-isolated-imports-") as directory:
        environment["TMPDIR"] = directory
        for module in modules:
            code = "import sys; sys.path.insert(0, %r); import %s" % (str(REPO / "tests"), module)
            result = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=directory,
                                    env=environment, capture_output=True, text=True, timeout=60)
            if result.returncode:
                failed.append(module)
                print("%s failed to import:\n%s" % (module, result.stderr), file=sys.stderr)
    print("Independent scratch imports: %d modules, %d failures" % (len(modules), len(failed)))
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
