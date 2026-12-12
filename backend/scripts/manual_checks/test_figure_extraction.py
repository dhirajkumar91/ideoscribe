"""
Manual check: detect figures in one PDF and print what was found.
Nothing is written to the database; crops go to a folder you choose.

Usage (from backend/):
    python scripts/manual_checks/test_figure_extraction.py downloads/<file>.pdf [--save-dir out/]
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from figure_extraction.captions import guess_figure_type  # noqa: E402
from figure_extraction.detector import detect_figures  # noqa: E402
from figure_extraction.pipeline import build_search_text  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("--save-dir", help="Write each crop here as PNG.")
    args = parser.parse_args()

    figures = detect_figures(args.pdf, render=True)
    print(f"{len(figures)} figures in {Path(args.pdf).name}\n")

    save_dir = Path(args.save_dir) if args.save_dir else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    for index, figure in enumerate(figures, start=1):
        figure_type, confidence = guess_figure_type(figure.get("caption"))
        print(f"#{index}  page {figure['page_number']}  {figure['source']}  "
              f"{figure.get('image_width')}x{figure.get('image_height')} px  "
              f"type={figure_type} ({confidence})")
        print(f"    caption: {figure.get('caption') or '-'}")
        for sentence in figure.get("referenced_by") or []:
            print(f"    cited:   {sentence}")
        search_text = build_search_text({**figure, "figure_type": figure_type})
        print(f"    searchable: {'yes' if search_text else 'no (no caption or citation)'}")
        if save_dir and figure.get("png"):
            path = save_dir / f"fig{index}_p{figure['page_number']}.png"
            path.write_bytes(figure["png"])
            print(f"    saved:   {path}")
        print()


if __name__ == "__main__":
    main()
