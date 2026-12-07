"""Astral Age Sprint entrypoint (make.fun program/v1).

Copies the pre-rendered 8-still sheet (keyframes.jpg, made from video.mp4
with the kit's exact ffmpeg commands) to the output path the grader
expects and prints that path. Standard library only.
"""

import os
import shutil


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    out = os.path.join(out_dir, "entry.png")
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "keyframes.jpg")
    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(src, out)
    # The sheet is 1004x886 and well under the 1 MiB gate cap; the copy
    # is byte-identical to the sheet the team can rebuild from video.mp4.
    print(out)


if __name__ == "__main__":
    main()
