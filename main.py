"""Sandbox entrypoint: copy the bind receipt to the output directory."""
import os
import shutil
from pathlib import Path


def main() -> None:
    # The receipt sits beside this file in the repo (and at /bot in sandbox).
    src = Path(__file__).resolve().with_name("PREDICTED.json")
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output")
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out_dir / "PREDICTED.json")


if __name__ == "__main__":
    main()
