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

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    DND_FILES = None
    TkinterDnD = None
    HAS_DND = False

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


def get_common_parent(paths: list[Path]) -> Path | None:
    if not paths:
        return None
    if len(paths) == 1:
        return paths[0].parent
    try:
        common = Path(os.path.commonpath([str(p.parent) for p in paths]))
        return common
    except ValueError:
        return None


def collect_from_folder(folder: Path, max_depth: int | None) -> list[Path]:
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

    _walk(folder, 0)
    return collected


def collect_entries(source_items: list[Path], max_depth: int | None) -> list[tuple[Path, Path]]:
    """Returns a deduplicated list of (actual_file_path, display_relative_path)."""
    entries: list[tuple[Path, Path]] = []
    seen: set[Path] = set()

    single_folder = len(source_items) == 1 and source_items[0].is_dir()
    common_parent = None if single_folder else get_common_parent(source_items)

    for item in source_items:
        if item.is_file():
            resolved = item.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)

            if common_parent and item.is_relative_to(common_parent):
                rel_path = item.relative_to(common_parent)
            else:
                rel_path = Path(item.name)
            entries.append((item, rel_path))

        elif item.is_dir():
            folder_files = collect_from_folder(item, max_depth)
            for file_path in folder_files:
                resolved = file_path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)

                if single_folder:
                    rel_path = file_path.relative_to(item)
                elif common_parent and file_path.is_relative_to(common_parent):
                    rel_path = file_path.relative_to(common_parent)
                else:
                    rel_path = Path(item.name) / file_path.relative_to(item)
                entries.append((file_path, rel_path))

    return entries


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
        self.root.title("Files & Folders to Markdown Converter")
        self.root.geometry("680x670")
        self.root.minsize(560, 580)

        self.source_items: list[Path] = []
        self.dest_var = tk.StringVar()
        self.filename_var = tk.StringVar()
        self._last_auto_filename = ""

        self.same_parent_var = tk.BooleanVar(value=True)
        self.unlimited_depth_var = tk.BooleanVar(value=True)
        self.depth_var = tk.StringVar(value="1")
        self.status_var = tk.StringVar(value="Ready. Add files or folders to begin.")

        self.last_output_file: Path | None = None
        self.last_output_dir: Path | None = None
        self.is_running = False

        self._build_ui()

    def _build_ui(self) -> None:
        main_frame = ttk.Frame(self.root, padding=16)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # --- Step 1: Source Files & Folders ---
        ttk.Label(main_frame, text="Step 1: Source Files & Folders", font=("", 10, "bold")).pack(anchor=tk.W)

        dnd_hint = (
            "Drag & drop files or folders into the list below, or use the buttons."
            if HAS_DND
            else "Tip: Install 'tkinterdnd2' to enable drag & drop."
        )
        ttk.Label(main_frame, text=dnd_hint).pack(anchor=tk.W, pady=(2, 4))

        list_frame = ttk.Frame(main_frame)
        list_frame.pack(fill=tk.BOTH, expand=False, pady=(0, 6))

        self.source_listbox = tk.Listbox(list_frame, height=5, selectmode=tk.EXTENDED)
        self.source_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        list_scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.source_listbox.yview)
        list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.source_listbox.configure(yscrollcommand=list_scroll.set)

        if HAS_DND and DND_FILES is not None:
            drop_register = getattr(self.source_listbox, "drop_target_register", None)
            dnd_bind = getattr(self.source_listbox, "dnd_bind", None)
            if drop_register and dnd_bind:
                drop_register(DND_FILES)
                dnd_bind("<<Drop>>", self._on_drop)

        btn_row = ttk.Frame(main_frame)
        btn_row.pack(fill=tk.X, pady=(0, 12))

        self.add_folder_btn = ttk.Button(btn_row, text="Add Folder...", command=self._add_folder)
        self.add_folder_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.add_files_btn = ttk.Button(btn_row, text="Add Files...", command=self._add_files)
        self.add_files_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.remove_btn = ttk.Button(btn_row, text="Remove Selected", command=self._remove_selected)
        self.remove_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.clear_btn = ttk.Button(btn_row, text="Clear All", command=self._clear_sources)
        self.clear_btn.pack(side=tk.LEFT)

        # --- Step 2: Destination Folder & Filename ---
        ttk.Label(main_frame, text="Step 2: Destination & Filename", font=("", 10, "bold")).pack(anchor=tk.W)

        self.same_parent_chk = ttk.Checkbutton(
            main_frame,
            text="Save next to source (recommended)",
            variable=self.same_parent_var,
            command=self._toggle_dest_mode,
        )
        self.same_parent_chk.pack(anchor=tk.W, pady=(4, 4))

        dest_row = ttk.Frame(main_frame)
        dest_row.pack(fill=tk.X, pady=(0, 6))

        self.dest_entry = ttk.Entry(dest_row, textvariable=self.dest_var, state="disabled")
        self.dest_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        self.dest_btn = ttk.Button(dest_row, text="Browse...", command=self._browse_dest, state="disabled")
        self.dest_btn.pack(side=tk.RIGHT)

        name_row = ttk.Frame(main_frame)
        name_row.pack(fill=tk.X, pady=(0, 12))

        ttk.Label(name_row, text="Output filename:").pack(side=tk.LEFT, padx=(0, 8))

        self.filename_entry = ttk.Entry(name_row, textvariable=self.filename_var)
        self.filename_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # --- Step 3: Subfolder Depth ---
        ttk.Label(main_frame, text="Step 3: Subfolder Depth (for folders)", font=("", 10, "bold")).pack(anchor=tk.W)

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

        ttk.Label(depth_row, text="(0 = top level only)").pack(side=tk.LEFT)

        # --- Convert Button ---
        self.convert_btn = ttk.Button(main_frame, text="Convert to Markdown", command=self._start_conversion)
        self.convert_btn.pack(fill=tk.X, ipady=4, pady=(0, 12))

        # --- Progress & Status ---
        self.progress = ttk.Progressbar(main_frame, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(main_frame, textvariable=self.status_var).pack(anchor=tk.W, pady=(0, 8))

        # --- Log Output ---
        self.log_box = scrolledtext.ScrolledText(main_frame, height=8, state="disabled", wrap=tk.WORD)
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

    def _add_paths(self, paths: list[Path]) -> None:
        existing = {p.resolve() for p in self.source_items}
        added = 0

        for p in paths:
            if not p.exists():
                continue
            resolved = p.resolve()
            if resolved in existing:
                continue
            existing.add(resolved)
            self.source_items.append(p)
            prefix = "[Folder]" if p.is_dir() else "[File]"
            self.source_listbox.insert(tk.END, f"{prefix} {p}")
            added += 1

        if added > 0:
            self._update_default_dest()
            self._update_default_filename()

    def _on_drop(self, event: tk.Event) -> None:
        if self.is_running:
            return
        raw_data = getattr(event, "data", "")
        if not raw_data:
            return
        dropped_paths = [Path(p) for p in self.root.tk.splitlist(raw_data)]
        self._add_paths(dropped_paths)

    def _add_folder(self) -> None:
        initial = str(self.source_items[-1].parent) if self.source_items else get_default_browse_dir()
        selected = filedialog.askdirectory(
            title="Select a folder to add",
            initialdir=initial,
        )
        if selected:
            self._add_paths([Path(selected)])

    def _add_files(self) -> None:
        initial = str(self.source_items[-1].parent) if self.source_items else get_default_browse_dir()
        selected = filedialog.askopenfilenames(
            title="Select one or more files to add",
            initialdir=initial,
        )
        if selected:
            self._add_paths([Path(p) for p in selected])

    def _remove_selected(self) -> None:
        selection = list(self.source_listbox.curselection())
        for idx in reversed(selection):
            self.source_listbox.delete(idx)
            del self.source_items[idx]
        self._update_default_dest()
        self._update_default_filename()

    def _clear_sources(self) -> None:
        self.source_listbox.delete(0, tk.END)
        self.source_items.clear()
        self._update_default_dest()
        self._update_default_filename()

    def _update_default_dest(self) -> None:
        if not self.same_parent_var.get():
            return
        if not self.source_items:
            self.dest_var.set("")
            return
        common = get_common_parent(self.source_items)
        self.dest_var.set(str(common if common else self.source_items[0].parent))

    def _update_default_filename(self) -> None:
        current = self.filename_var.get().strip()
        if current and current != self._last_auto_filename:
            return

        if not self.source_items:
            self.filename_var.set("")
            self._last_auto_filename = ""
            return

        suggested = f"{self._get_output_stem(self.source_items)}.md"
        self.filename_var.set(suggested)
        self._last_auto_filename = suggested

    def _toggle_dest_mode(self) -> None:
        if self.same_parent_var.get():
            self.dest_entry.configure(state="disabled")
            self.dest_btn.configure(state="disabled")
            self._update_default_dest()
        else:
            self.dest_entry.configure(state="normal")
            self.dest_btn.configure(state="normal")

    def _toggle_depth_mode(self) -> None:
        if self.unlimited_depth_var.get():
            self.depth_spinbox.configure(state="disabled")
        else:
            self.depth_spinbox.configure(state="normal")

    def _browse_dest(self) -> None:
        initial = self.dest_var.get().strip() or get_default_browse_dir()
        selected = filedialog.askdirectory(
            title="Select destination folder for Markdown",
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
        self.source_listbox.configure(state=state)
        self.add_folder_btn.configure(state=state)
        self.add_files_btn.configure(state=state)
        self.remove_btn.configure(state=state)
        self.clear_btn.configure(state=state)
        self.same_parent_chk.configure(state=state)
        self.filename_entry.configure(state=state)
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

    def _get_output_stem(self, source_items: list[Path]) -> str:
        if len(source_items) == 1:
            item = source_items[0]
            return sanitize_filename(item.name if item.is_dir() else item.stem)

        common = get_common_parent(source_items)
        if common and common.name:
            return sanitize_filename(common.name)
        return "combined_selection"

    def _start_conversion(self) -> None:
        if self.is_running:
            return

        if not self.source_items:
            messagebox.showerror("Missing Input", "Please add at least one file or folder.")
            return

        dst_text = self.dest_var.get().strip()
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

        items_snapshot = list(self.source_items)
        output_dir = Path(dst_text)

        raw_filename = self.filename_var.get().strip()
        if raw_filename.lower().endswith(".md"):
            raw_filename = raw_filename[:-3]
        base_stem = sanitize_filename(raw_filename) if raw_filename else self._get_output_stem(items_snapshot)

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
            args=(items_snapshot, output_dir, base_stem, max_depth),
            daemon=True,
        )
        worker.start()

    def _run_conversion(
        self,
        source_items: list[Path],
        output_dir: Path,
        base_stem: str,
        max_depth: int | None,
    ) -> None:
        try:
            entries_to_process = collect_entries(source_items, max_depth)

            total = len(entries_to_process)
            if total == 0:
                self.root.after(0, self._finish_empty)
                return

            output_dir.mkdir(parents=True, exist_ok=True)
            combined_path = get_unique_output_path(output_dir, base_stem, ".md")

            md = MarkItDown()
            converted_entries: list[tuple[Path, str]] = []
            failed_entries: list[tuple[Path, str]] = []

            for idx, (file_path, rel_path) in enumerate(entries_to_process, start=1):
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
            title_name = base_stem if len(source_items) > 1 else source_items[0].name
            sources_summary = (
                f"`{source_items[0]}`"
                if len(source_items) == 1
                else f"{len(source_items)} selected items"
            )

            guide_lines = [
                f"# Combined Overview: {title_name}",
                "",
                "## How to Read This File",
                "",
                "- **Structure:** This file combines converted documents into a single Markdown file.",
                "- **Sections & Origin:** Each section starts with a heading (`## File: ...`) showing the file name or relative path.",
                "- **Dividers:** A horizontal rule (`---`) separates adjacent files so their contents stay clearly distinct.",
                "- **Headings Within Content:** Any headings (`#`, `##`, ...) already present inside a converted file belong to the currently open file section until the next `## File:` heading.",
                "- **Failed Files:** Files that could not be converted are listed at the bottom under *Unconverted Files*.",
                "",
                "### Export Summary",
                f"- **Sources:** {sources_summary}",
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
        messagebox.showinfo("No Files Found", "No files were found in the selected items.")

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
    root = TkinterDnD.Tk() if (HAS_DND and TkinterDnD is not None) else tk.Tk()
    MarkItDownApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()