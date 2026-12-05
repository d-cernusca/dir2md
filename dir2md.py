from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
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


def collect_files(root_dir: Path, max_depth: int | None) -> list[Path]:
    collected: list[Path] = []

    def _walk(current_dir: Path, current_depth: int) -> None:
        try:
            entries = sorted(current_dir.iterdir(), key=lambda p: p.name.lower())
        except PermissionError:
            return

        for entry in entries:
            if entry.is_file():
                collected.append(entry)
            elif entry.is_dir():
                if entry.name in SKIP_DIRS:
                    continue
                if max_depth is None or current_depth < max_depth:
                    _walk(entry, current_depth + 1)

    _walk(root_dir, 0)
    return collected


def get_default_browse_dir() -> str:
    docs_dir = Path.home() / "Documents"
    if docs_dir.exists():
        return str(docs_dir)
    return str(Path.home())


def open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


class MarkItDownApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Folder to Markdown Converter")
        self.root.geometry("640x540")
        self.root.minsize(540, 470)

        self.source_var = tk.StringVar()
        self.dest_var = tk.StringVar()
        self.same_parent_var = tk.BooleanVar(value=True)
        self.unlimited_depth_var = tk.BooleanVar(value=True)
        self.depth_var = tk.StringVar(value="1")
        self.status_var = tk.StringVar(value="Ready. Please select a source folder.")

        self.last_output_file: Path | None = None
        self.last_output_dir: Path | None = None
        self.is_running = False

        self.source_var.trace_add("write", self._on_source_changed)
        self._build_ui()

    def _build_ui(self) -> None:
        main_frame = ttk.Frame(self.root, padding=16)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # --- Step 1: Source Folder ---
        ttk.Label(main_frame, text="Step 1: Source Folder", font=("", 10, "bold")).pack(anchor=tk.W)
        source_row = ttk.Frame(main_frame)
        source_row.pack(fill=tk.X, pady=(4, 12))

        self.source_entry = ttk.Entry(source_row, textvariable=self.source_var)
        self.source_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        self.source_btn = ttk.Button(source_row, text="Browse...", command=self._browse_source)
        self.source_btn.pack(side=tk.RIGHT)

        # --- Step 2: Destination Folder ---
        ttk.Label(main_frame, text="Step 2: Destination Folder", font=("", 10, "bold")).pack(anchor=tk.W)

        self.same_parent_chk = ttk.Checkbutton(
            main_frame,
            text="Save next to source folder (recommended)",
            variable=self.same_parent_var,
            command=self._toggle_dest_mode,
        )
        self.same_parent_chk.pack(anchor=tk.W, pady=(4, 4))

        dest_row = ttk.Frame(main_frame)
        dest_row.pack(fill=tk.X, pady=(0, 12))

        self.dest_entry = ttk.Entry(dest_row, textvariable=self.dest_var, state="disabled")
        self.dest_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        self.dest_btn = ttk.Button(dest_row, text="Browse...", command=self._browse_dest, state="disabled")
        self.dest_btn.pack(side=tk.RIGHT)

        # --- Step 3: Subfolder Depth ---
        ttk.Label(main_frame, text="Step 3: Subfolder Depth", font=("", 10, "bold")).pack(anchor=tk.W)

        depth_row = ttk.Frame(main_frame)
        depth_row.pack(fill=tk.X, pady=(4, 14))

        self.unlimited_depth_chk = ttk.Checkbutton(
            depth_row,
            text="All subfolders (unlimited)",
            variable=self.unlimited_depth_var,
            command=self._toggle_depth_mode,
        )
        self.unlimited_depth_chk.pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(depth_row, text="Max depth:").pack(side=tk.LEFT, padx=(0, 6))

        self.depth_spinbox = ttk.Spinbox(
            depth_row,
            from_=0,
            to=50,
            width=5,
            textvariable=self.depth_var,
            state="disabled",
        )
        self.depth_spinbox.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Label(depth_row, text="(0 = selected folder only)").pack(side=tk.LEFT)

        # --- Convert Button ---
        self.convert_btn = ttk.Button(main_frame, text="Convert to Markdown", command=self._start_conversion)
        self.convert_btn.pack(fill=tk.X, ipady=4, pady=(0, 12))

        # --- Progress & Status ---
        self.progress = ttk.Progressbar(main_frame, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(main_frame, textvariable=self.status_var).pack(anchor=tk.W, pady=(0, 8))

        # --- Log Output ---
        self.log_box = scrolledtext.ScrolledText(main_frame, height=9, state="disabled", wrap=tk.WORD)
        self.log_box.pack(fill=tk.BOTH, expand=True, pady=(0, 12))

        # --- Post-Conversion Actions ---
        action_row = ttk.Frame(main_frame)
        action_row.pack(fill=tk.X)

        self.open_folder_btn = ttk.Button(
            action_row,
            text="Open Output Folder",
            command=self._open_output_folder,
            state="disabled",
        )
        self.open_folder_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.open_file_btn = ttk.Button(
            action_row,
            text="Open Markdown File",
            command=self._open_output_file,
            state="disabled",
        )
        self.open_file_btn.pack(side=tk.LEFT)

    def _on_source_changed(self, *_: object) -> None:
        if self.same_parent_var.get():
            src = self.source_var.get().strip()
            self.dest_var.set(str(Path(src).parent) if src else "")

    def _toggle_dest_mode(self) -> None:
        if self.same_parent_var.get():
            self.dest_entry.configure(state="disabled")
            self.dest_btn.configure(state="disabled")
            self._on_source_changed()
        else:
            self.dest_entry.configure(state="normal")
            self.dest_btn.configure(state="normal")

    def _toggle_depth_mode(self) -> None:
        if self.unlimited_depth_var.get():
            self.depth_spinbox.configure(state="disabled")
        else:
            self.depth_spinbox.configure(state="normal")

    def _browse_source(self) -> None:
        initial = self.source_var.get().strip() or get_default_browse_dir()
        selected = filedialog.askdirectory(
            title="Step 1 of 2: Select source folder to convert",
            initialdir=initial,
        )
        if selected:
            self.source_var.set(selected)

    def _browse_dest(self) -> None:
        initial = self.dest_var.get().strip() or get_default_browse_dir()
        selected = filedialog.askdirectory(
            title="Step 2 of 2: Select destination folder for Markdown",
            initialdir=initial,
        )
        if selected:
            self.dest_var.set(selected)

    def _append_log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert(tk.END, message + "\n")
        self.log_box.see(tk.END)
        self.log_box.configure(state="disabled")

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.source_entry.configure(state=state)
        self.source_btn.configure(state=state)
        self.same_parent_chk.configure(state=state)
        self.unlimited_depth_chk.configure(state=state)
        self.convert_btn.configure(state=state)

        if enabled and not self.same_parent_var.get():
            self.dest_entry.configure(state="normal")
            self.dest_btn.configure(state="normal")
        else:
            self.dest_entry.configure(state="disabled")
            self.dest_btn.configure(state="disabled")

        if enabled and not self.unlimited_depth_var.get():
            self.depth_spinbox.configure(state="normal")
        else:
            self.depth_spinbox.configure(state="disabled")

    def _start_conversion(self) -> None:
        if self.is_running:
            return

        src_text = self.source_var.get().strip()
        dst_text = self.dest_var.get().strip()

        if not src_text:
            messagebox.showerror("Missing Input", "Please select a source folder.")
            return

        input_dir = Path(src_text)
        if not input_dir.is_dir():
            messagebox.showerror("Invalid Folder", "The selected source folder does not exist.")
            return

        if not dst_text:
            messagebox.showerror("Missing Output", "Please select a destination folder.")
            return

        max_depth: int | None = None
        if not self.unlimited_depth_var.get():
            try:
                max_depth = int(self.depth_var.get().strip())
                if max_depth < 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid Depth", "Max depth must be a whole number (0 or greater).")
                return

        output_dir = Path(dst_text)

        self.is_running = True
        self.last_output_file = None
        self.last_output_dir = None
        self.open_folder_btn.configure(state="disabled")
        self.open_file_btn.configure(state="disabled")
        self._set_controls_enabled(False)

        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", tk.END)
        self.log_box.configure(state="disabled")

        self.progress.configure(value=0, maximum=100)
        self.status_var.set("Scanning files...")

        worker = threading.Thread(
            target=self._run_conversion,
            args=(input_dir, output_dir, max_depth),
            daemon=True,
        )
        worker.start()

    def _run_conversion(self, input_dir: Path, output_dir: Path, max_depth: int | None) -> None:
        try:
            files_to_process = collect_files(input_dir, max_depth)

            total = len(files_to_process)
            if total == 0:
                self.root.after(0, self._finish_empty)
                return

            output_dir.mkdir(parents=True, exist_ok=True)
            base_stem = sanitize_filename(input_dir.name)
            combined_path = get_unique_output_path(output_dir, base_stem, ".md")

            md = MarkItDown()
            converted_entries: list[tuple[Path, str]] = []
            failed_entries: list[tuple[Path, str]] = []

            for idx, file_path in enumerate(files_to_process, start=1):
                rel_path = file_path.relative_to(input_dir)
                self.root.after(
                    0,
                    lambda i=idx, t=total, p=rel_path: self._update_progress(i, t, f"Converting ({i}/{t}): {p}"),
                )

                try:
                    result = md.convert(str(file_path))
                    content = result.text_content or ""
                    converted_entries.append((rel_path, content))
                    self.root.after(0, lambda p=rel_path: self._append_log(f"OK: {p}"))
                except (UnsupportedFormatException, FileConversionException, Exception) as e:
                    failed_entries.append((rel_path, str(e)))
                    self.root.after(0, lambda p=rel_path, err=e: self._append_log(f"Skipped/Error ({p}): {err}"))

            depth_label = "Unlimited" if max_depth is None else str(max_depth)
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
                f"- **Combined File:** `{combined_path.name}`",
                f"- **Max Subfolder Depth:** {depth_label}",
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
            self.root.after(
                0,
                lambda: self._finish_success(combined_path, output_dir, len(converted_entries), len(failed_entries)),
            )

        except Exception as e:
            self.root.after(0, lambda err=e: self._finish_error(str(err)))

    def _update_progress(self, current: int, total: int, status_text: str) -> None:
        self.progress.configure(maximum=total, value=current)
        self.status_var.set(status_text)

    def _finish_empty(self) -> None:
        self.is_running = False
        self._set_controls_enabled(True)
        self.status_var.set("No convertible files found.")
        messagebox.showinfo("No Files Found", "The selected source folder does not contain any files to convert.")

    def _finish_success(self, combined_path: Path, output_dir: Path, ok_count: int, fail_count: int) -> None:
        self.is_running = False
        self._set_controls_enabled(True)
        self.last_output_file = combined_path
        self.last_output_dir = output_dir
        self.open_folder_btn.configure(state="normal")
        self.open_file_btn.configure(state="normal")

        summary = f"Done! Converted: {ok_count} file(s), Failed: {fail_count} file(s)."
        self.status_var.set(summary)
        self._append_log(f"\nCombined file created: {combined_path}")
        messagebox.showinfo("Conversion Complete", f"{summary}\n\nSaved to:\n{combined_path}")

    def _finish_error(self, error_message: str) -> None:
        self.is_running = False
        self._set_controls_enabled(True)
        self.status_var.set("Error during conversion.")
        messagebox.showerror("Error", f"An unexpected error occurred:\n{error_message}")

    def _open_output_folder(self) -> None:
        if self.last_output_dir and self.last_output_dir.exists():
            open_path(self.last_output_dir)

    def _open_output_file(self) -> None:
        if self.last_output_file and self.last_output_file.exists():
            open_path(self.last_output_file)


def main() -> None:
    root = tk.Tk()
    MarkItDownApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()