from datetime import datetime
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog
from markitdown import MarkItDown, UnsupportedFormatException, FileConversionException

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build"}


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned or "combined_folder"


def get_unique_output_path(output_dir: Path, base_stem: str, suffix: str = ".md") -> Path:
    candidate = output_dir / f"{base_stem}{suffix}"
    if not candidate.exists():
        return candidate

    counter = 1
    while True:
        candidate = output_dir / f"{base_stem}{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def should_skip(file_path: Path, root_dir: Path) -> bool:
    rel_parts = file_path.relative_to(root_dir).parts
    return any(part in SKIP_DIRS for part in rel_parts)


def main() -> None:
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    print("Please select the source folder in the dialog...")
    input_path = filedialog.askdirectory(
        title="Select source folder to convert",
    )
    if not input_path:
        root.destroy()
        print("Cancelled: No source folder selected.")
        raise SystemExit

    input_dir = Path(input_path)
    parent_dir = str(input_dir.parent)

    print("Please select the destination folder in the dialog...")
    output_path = filedialog.askdirectory(
        title="Select destination folder for Markdown",
        initialdir=parent_dir,
    )
    if not output_path:
        root.destroy()
        print("Cancelled: No destination folder selected.")
        raise SystemExit

    root.destroy()

    output_dir = Path(output_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    base_stem = sanitize_filename(input_dir.name)
    combined_path = get_unique_output_path(output_dir, base_stem, ".md")
    combined_name = combined_path.name

    md = MarkItDown()
    converted_entries: list[tuple[Path, str]] = []
    failed_entries: list[tuple[Path, str]] = []

    for file_path in sorted(input_dir.rglob("*")):
        if not file_path.is_file():
            continue
        if should_skip(file_path, input_dir):
            continue

        rel_path = file_path.relative_to(input_dir)

        try:
            result = md.convert(str(file_path))
            content = result.text_content or ""
            converted_entries.append((rel_path, content))
            print(f"OK: {rel_path}")
        except (UnsupportedFormatException, FileConversionException, Exception) as e:
            failed_entries.append((rel_path, str(e)))
            print(f"Skipped/Error ({rel_path}): {e}")

    guide_lines = [
        f"# Combined Overview: {input_dir.name}",
        "",
        "## How to Read This File",
        "",
        "- **Structure:** This file combines converted documents from the source folder into a single Markdown file.",
        "- **Sections & Origin:** Each section starts with a heading (`## File: ...`) showing the relative path of the original file inside the source folder.",
        "- **Dividers:** A horizontal rule (`---`) separates adjacent files so their contents stay clearly distinct.",
        "- **Headings Within Content:** Any headings (`#`, `##`, ...) already present inside a converted file belong to the currently open file section until the next `## File:` heading.",
        "- **Failed Files:** Files that could not be converted are listed at the bottom under *Unconverted Files*.",
        "",
        "### Export Summary",
        f"- **Source Folder:** `{input_dir}`",
        f"- **Combined File:** `{combined_name}`",
        f"- **Generated At:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Successfully Converted:** {len(converted_entries)} file(s)",
        f"- **Failed:** {len(failed_entries)} file(s)",
        "",
        "---",
        "",
    ]

    body_parts: list[str] = []
    for rel_path, content in converted_entries:
        section = "\n".join([
            f"## File: `{rel_path.as_posix()}`",
            "",
            content.strip(),
            "",
            "---",
            "",
        ])
        body_parts.append(section)

    if failed_entries:
        body_parts.append("## Unconverted Files\n")
        for rel_path, err in failed_entries:
            body_parts.append(f"- `{rel_path.as_posix()}` – Error: {err}")
        body_parts.append("")

    combined_path.write_text("\n".join(guide_lines) + "\n".join(body_parts), encoding="utf-8")
    print(f"Combined file created: {combined_path}")
    print("Done.")


if __name__ == "__main__":
    main()