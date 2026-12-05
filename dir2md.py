from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
from markitdown import MarkItDown, UnsupportedFormatException, FileConversionException

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    DND_FILES = None
    TkinterDnD = None
    HAS_DND = False

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build"}

def get_resource_path(relative_path: str) -> Path:
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base_path / relative_path

# --- Color Palette (Light, Dark) ---
BG_WINDOW = ("#F3F4F6", "#18181B")
BG_SURFACE = ("#FFFFFF", "#232327")
BG_INPUT = ("#FFFFFF", "#27272A")
BG_INPUT_DISABLED = ("#E5E7EB", "#1F1F23")
BG_DROPZONE = ("#F8FAFC", "#1E1E22")
BG_ROW_SELECTED = ("#DBEAFE", "#1E3A5F")
BORDER_SUBTLE = ("#D4D4D8", "#3F3F46")
BORDER_DISABLED = ("#E4E4E7", "#2E2E32")
TEXT_PRIMARY = ("#18181B", "#F4F4F5")
TEXT_MUTED = ("#52525B", "#A1A1AA")
TEXT_DISABLED = ("#9CA3AF", "#52525B")
ACCENT_BLUE = ("#2563EB", "#3B9EFF")
ACCENT_BLUE_HOVER = ("#1D4ED8", "#2589EB")
PROGRESS_COLOR = ("#10B981", "#34D399")
PROGRESS_TRACK = ("#E2E8F0", "#2D2D32")
BTN_SECONDARY = ("#E4E4E7", "#323236")
BTN_SECONDARY_HOVER = ("#D4D4D8", "#3F3F46")
BTN_DISABLED_FG = ("#EBECEF", "#26262A")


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
        return Path(os.path.commonpath([str(p.parent) for p in paths]))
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


if HAS_DND and TkinterDnD is not None:
    class AppRoot(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)
else:
    AppRoot = ctk.CTk


class MarkItDownApp:
    def __init__(self, root: ctk.CTk) -> None:
        self.root = root
        self.root.title("Files & Folders to Markdown Converter")
        self.root.geometry("720x720")
        self.root.minsize(580, 560)
        self.root.configure(fg_color=BG_WINDOW)

        icon_path = get_resource_path("icon.ico")
        if icon_path.exists():
            try:
                self.root.iconbitmap(str(icon_path))
                self.root.after(250, lambda p=str(icon_path): self.root.iconbitmap(p))
            except Exception:
                pass

        self.source_items: list[Path] = []
        self.selected_indices: set[int] = set()
        self.row_frames: list[ctk.CTkFrame] = []
        self.theme_buttons: dict[str, ctk.CTkButton] = {}

        detected_mode = ctk.get_appearance_mode()
        self.current_theme = detected_mode if detected_mode in ("Dark", "Light") else "Light"

        self.dest_var = tk.StringVar()
        self.filename_var = tk.StringVar()
        self._last_auto_filename = ""

        self.same_parent_var = tk.BooleanVar(value=True)
        self.unlimited_depth_var = tk.BooleanVar(value=True)
        self.depth_var = tk.StringVar(value="1")
        self.status_var = tk.StringVar(value="Add files or folders to begin.")

        self.last_output_file: Path | None = None
        self.last_output_dir: Path | None = None
        self.is_running = False

        self._build_ui()
        self._register_dnd(self.root)

    def _register_dnd(self, widget: object) -> None:
        if not (HAS_DND and DND_FILES is not None):
            return
        drop_register = getattr(widget, "drop_target_register", None)
        dnd_bind = getattr(widget, "dnd_bind", None)
        if drop_register and dnd_bind:
            drop_register(DND_FILES)
            dnd_bind("<<Drop>>", self._on_drop)

    def _build_ui(self) -> None:
        main_frame = ctk.CTkFrame(self.root, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=22, pady=18)

        # --- Header Row (Source Files & Folders + Dark/Light Theme Switcher) ---
        header_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            header_row,
            text="Source Files & Folders",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        theme_pill = ctk.CTkFrame(
            header_row,
            fg_color=BTN_SECONDARY,
            corner_radius=8,
        )
        theme_pill.pack(side="right")

        for mode in ("Dark", "Light"):
            btn = ctk.CTkButton(
                theme_pill,
                text=mode,
                width=58,
                height=24,
                corner_radius=6,
                border_width=0,
                font=ctk.CTkFont(size=12),
                command=lambda m=mode: self._change_theme(m),
            )
            btn.pack(side="left", padx=2, pady=2)
            self.theme_buttons[mode] = btn
        self._update_theme_buttons()

        # --- Dropzone / Item List Container ---
        self.drop_container = ctk.CTkFrame(
            main_frame,
            height=124,
            corner_radius=12,
            fg_color=BG_DROPZONE,
            border_width=2,
            border_color=BORDER_SUBTLE,
        )
        self.drop_container.pack(fill="x", pady=(0, 10))
        self.drop_container.pack_propagate(False)

        self.empty_state_frame = ctk.CTkFrame(self.drop_container, fg_color="transparent")
        self.empty_state_frame.place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(
            self.empty_state_frame,
            text="📁",
            font=ctk.CTkFont(size=26),
        ).pack(pady=(0, 4))

        dnd_text = (
            "Drag & drop files or folders here, or use the buttons below"
            if HAS_DND
            else "Use the buttons below to add files or folders (install 'tkinterdnd2' for drag & drop)"
        )
        ctk.CTkLabel(
            self.empty_state_frame,
            text=dnd_text,
            font=ctk.CTkFont(size=13),
            text_color=TEXT_MUTED,
        ).pack()

        self.items_scroll = ctk.CTkScrollableFrame(
            self.drop_container,
            fg_color="transparent",
            corner_radius=8,
        )

        # --- Action Buttons for Sources ---
        btn_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        btn_row.pack(fill="x", pady=(0, 14))

        self.add_folder_btn = ctk.CTkButton(
            btn_row,
            text="Add Folder",
            command=self._add_folder,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            text_color="#FFFFFF",
            text_color_disabled="#FFFFFF",
            corner_radius=8,
            height=32,
            width=110,
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.add_folder_btn.pack(side="left", padx=(0, 8))

        self.add_files_btn = ctk.CTkButton(
            btn_row,
            text="Add Files",
            command=self._add_files,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            text_color="#FFFFFF",
            text_color_disabled="#FFFFFF",
            corner_radius=8,
            height=32,
            width=105,
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.add_files_btn.pack(side="left", padx=(0, 8))

        self.remove_btn = ctk.CTkButton(
            btn_row,
            text="Remove Selected",
            command=self._remove_selected,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            corner_radius=8,
            height=32,
            width=130,
            font=ctk.CTkFont(size=13),
        )
        self.remove_btn.pack(side="left", padx=(0, 8))

        self.clear_btn = ctk.CTkButton(
            btn_row,
            text="Clear All",
            command=self._clear_sources,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            corner_radius=8,
            height=32,
            width=90,
            font=ctk.CTkFont(size=13),
        )
        self.clear_btn.pack(side="left")

        # --- Destination & Filename ---
        ctk.CTkLabel(
            main_frame,
            text="Destination & Filename",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(anchor="w", pady=(0, 6))

        self.same_parent_chk = ctk.CTkCheckBox(
            main_frame,
            text="Save next to source (recommended)",
            variable=self.same_parent_var,
            command=self._toggle_dest_mode,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            checkbox_width=20,
            checkbox_height=20,
            corner_radius=5,
            font=ctk.CTkFont(size=13),
        )
        self.same_parent_chk.pack(anchor="w", pady=(0, 8))

        dest_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        dest_row.pack(fill="x", pady=(0, 8))

        self.dest_entry = ctk.CTkEntry(
            dest_row,
            textvariable=self.dest_var,
            placeholder_text="Destination path...",
            height=34,
            corner_radius=8,
            font=ctk.CTkFont(size=13),
        )
        self.dest_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.dest_btn = ctk.CTkButton(
            dest_row,
            text="Browse...",
            command=self._browse_dest,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            corner_radius=8,
            height=34,
            width=95,
            font=ctk.CTkFont(size=13),
        )
        self.dest_btn.pack(side="right")

        name_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        name_row.pack(fill="x", pady=(0, 14))

        ctk.CTkLabel(
            name_row,
            text="Output filename:",
            font=ctk.CTkFont(size=13),
            text_color=TEXT_PRIMARY,
        ).pack(side="left", padx=(0, 10))

        self.filename_entry = ctk.CTkEntry(
            name_row,
            textvariable=self.filename_var,
            placeholder_text="Output filename (e.g. combined.md)",
            height=34,
            corner_radius=8,
            fg_color=BG_INPUT,
            border_color=BORDER_SUBTLE,
            font=ctk.CTkFont(size=13),
        )
        self.filename_entry.pack(side="left", fill="x", expand=True)

        # --- Subfolder Depth ---
        ctk.CTkLabel(
            main_frame,
            text="Subfolder Depth",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(anchor="w", pady=(0, 6))

        depth_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        depth_row.pack(fill="x", pady=(0, 14))

        self.unlimited_depth_chk = ctk.CTkCheckBox(
            depth_row,
            text="All subfolders (unlimited)",
            variable=self.unlimited_depth_var,
            command=self._toggle_depth_mode,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            checkbox_width=20,
            checkbox_height=20,
            corner_radius=5,
            font=ctk.CTkFont(size=13),
        )
        self.unlimited_depth_chk.pack(side="left", padx=(0, 18))

        self.max_depth_label = ctk.CTkLabel(
            depth_row,
            text="Max depth:",
            font=ctk.CTkFont(size=13),
        )
        self.max_depth_label.pack(side="left", padx=(0, 6))

        self.depth_minus_btn = ctk.CTkButton(
            depth_row,
            text="-",
            width=28,
            height=28,
            corner_radius=6,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            command=lambda: self._step_depth(-1),
        )
        self.depth_minus_btn.pack(side="left", padx=(0, 4))

        self.depth_entry = ctk.CTkEntry(
            depth_row,
            textvariable=self.depth_var,
            width=44,
            height=28,
            corner_radius=6,
            justify="center",
        )
        self.depth_entry.pack(side="left", padx=(0, 4))

        self.depth_plus_btn = ctk.CTkButton(
            depth_row,
            text="+",
            width=28,
            height=28,
            corner_radius=6,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            command=lambda: self._step_depth(1),
        )
        self.depth_plus_btn.pack(side="left", padx=(0, 10))

        self.depth_hint_label = ctk.CTkLabel(
            depth_row,
            text="(0 = top level only)",
            font=ctk.CTkFont(size=12),
        )
        self.depth_hint_label.pack(side="left")

        # --- Convert Button ---
        self.convert_btn = ctk.CTkButton(
            main_frame,
            text="Convert to Markdown",
            command=self._start_conversion,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            text_color="#FFFFFF",
            text_color_disabled="#FFFFFF",
            corner_radius=8,
            height=40,
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.convert_btn.pack(fill="x", pady=(0, 12))

        # --- Progress & Status ---
        self.progress = ctk.CTkProgressBar(
            main_frame,
            height=10,
            corner_radius=5,
            progress_color=PROGRESS_COLOR,
            fg_color=PROGRESS_TRACK,
        )
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(
            main_frame,
            textvariable=self.status_var,
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        ).pack(anchor="w", pady=(0, 8))

        # --- Post-Conversion Actions (packed bottom-first so they never disappear on resize) ---
        action_row = ctk.CTkFrame(main_frame, fg_color="transparent")
        action_row.pack(side="bottom", fill="x")

        self.open_folder_btn = ctk.CTkButton(
            action_row,
            text="Open Output Folder",
            command=self._open_output_folder,
            state="disabled",
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            corner_radius=8,
            height=32,
            font=ctk.CTkFont(size=13),
        )
        self.open_folder_btn.pack(side="left", padx=(0, 8))

        self.open_file_btn = ctk.CTkButton(
            action_row,
            text="Open Markdown File",
            command=self._open_output_file,
            state="disabled",
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            text_color_disabled=TEXT_DISABLED,
            corner_radius=8,
            height=32,
            font=ctk.CTkFont(size=13),
        )
        self.open_file_btn.pack(side="left")

        # --- Log Output ---
        self.log_box = ctk.CTkTextbox(
            main_frame,
            height=80,
            corner_radius=10,
            fg_color=BG_SURFACE,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(size=12),
            state="disabled",
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, pady=(0, 10))

        # Apply initial grayed-out states
        self._toggle_dest_mode()
        self._toggle_depth_mode()

    def _update_theme_buttons(self) -> None:
        for mode, btn in self.theme_buttons.items():
            if mode == self.current_theme:
                btn.configure(
                    fg_color=ACCENT_BLUE,
                    hover_color=ACCENT_BLUE_HOVER,
                    text_color="#FFFFFF",
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=BTN_SECONDARY_HOVER,
                    text_color=TEXT_PRIMARY,
                )

    def _change_theme(self, choice: str) -> None:
        self.current_theme = choice
        ctk.set_appearance_mode(choice.lower())
        self._update_theme_buttons()

    def _step_depth(self, delta: int) -> None:
        try:
            current = int(self.depth_var.get().strip())
        except ValueError:
            current = 0
        self.depth_var.set(str(max(0, min(50, current + delta))))

    def _update_idle_status(self) -> None:
        if self.is_running:
            return
        if not self.source_items:
            self.status_var.set("Add files or folders to begin.")
        else:
            self.status_var.set(f"{len(self.source_items)} item(s) selected. Ready to convert.")

    def _refresh_source_list(self) -> None:
        for frame in self.row_frames:
            frame.destroy()
        self.row_frames.clear()

        if not self.source_items:
            self.items_scroll.pack_forget()
            self.empty_state_frame.place(relx=0.5, rely=0.5, anchor="center")
            return

        self.empty_state_frame.place_forget()
        self.items_scroll.pack(fill="both", expand=True, padx=6, pady=6)

        for idx, path in enumerate(self.source_items):
            is_selected = idx in self.selected_indices
            row_bg = BG_ROW_SELECTED if is_selected else BG_SURFACE

            row = ctk.CTkFrame(self.items_scroll, fg_color=row_bg, corner_radius=6, height=30)
            row.pack(fill="x", pady=2, padx=2)
            self.row_frames.append(row)

            badge_text = "FOLDER" if path.is_dir() else "FILE"
            badge_color = ACCENT_BLUE if path.is_dir() else BTN_SECONDARY
            badge_text_color = "#FFFFFF" if path.is_dir() else TEXT_PRIMARY

            badge = ctk.CTkLabel(
                row,
                text=badge_text,
                width=54,
                height=20,
                corner_radius=4,
                fg_color=badge_color,
                text_color=badge_text_color,
                font=ctk.CTkFont(size=10, weight="bold"),
            )
            badge.pack(side="left", padx=(6, 8), pady=4)

            path_lbl = ctk.CTkLabel(
                row,
                text=str(path),
                anchor="w",
                font=ctk.CTkFont(size=12),
                text_color=TEXT_PRIMARY,
            )
            path_lbl.pack(side="left", fill="x", expand=True, pady=4)

            remove_one_btn = ctk.CTkButton(
                row,
                text="✕",
                width=24,
                height=22,
                corner_radius=4,
                fg_color="transparent",
                hover_color=BTN_SECONDARY_HOVER,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(size=12),
                command=lambda i=idx: self._remove_single(i),
            )
            remove_one_btn.pack(side="right", padx=(4, 4))

            for w in (row, badge, path_lbl):
                w.bind("<Button-1>", lambda _e, i=idx: self._toggle_row_selection(i))

    def _toggle_row_selection(self, idx: int) -> None:
        if self.is_running:
            return
        if idx in self.selected_indices:
            self.selected_indices.remove(idx)
        else:
            self.selected_indices.add(idx)
        self._refresh_source_list()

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
            added += 1

        if added > 0:
            self._refresh_source_list()
            self._update_default_dest()
            self._update_default_filename()
            self._update_idle_status()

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

    def _remove_single(self, idx: int) -> None:
        if self.is_running or idx >= len(self.source_items):
            return
        del self.source_items[idx]
        self.selected_indices.clear()
        self._refresh_source_list()
        self._update_default_dest()
        self._update_default_filename()
        self._update_idle_status()

    def _remove_selected(self) -> None:
        if not self.selected_indices:
            return
        for idx in sorted(self.selected_indices, reverse=True):
            if idx < len(self.source_items):
                del self.source_items[idx]
        self.selected_indices.clear()
        self._refresh_source_list()
        self._update_default_dest()
        self._update_default_filename()
        self._update_idle_status()

    def _clear_sources(self) -> None:
        self.source_items.clear()
        self.selected_indices.clear()
        self._refresh_source_list()
        self._update_default_dest()
        self._update_default_filename()
        self._update_idle_status()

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

    def _apply_dest_visual_state(self, active: bool) -> None:
        if active:
            self.dest_entry.configure(
                state="normal",
                fg_color=BG_INPUT,
                text_color=TEXT_PRIMARY,
                border_color=BORDER_SUBTLE,
            )
            self.dest_btn.configure(state="normal", fg_color=BTN_SECONDARY)
        else:
            self.dest_entry.configure(
                state="disabled",
                fg_color=BG_INPUT_DISABLED,
                text_color=TEXT_DISABLED,
                border_color=BORDER_DISABLED,
            )
            self.dest_btn.configure(state="disabled", fg_color=BTN_DISABLED_FG)

    def _apply_depth_visual_state(self, active: bool) -> None:
        if active:
            self.max_depth_label.configure(text_color=TEXT_PRIMARY)
            self.depth_hint_label.configure(text_color=TEXT_MUTED)
            self.depth_entry.configure(
                state="normal",
                fg_color=BG_INPUT,
                text_color=TEXT_PRIMARY,
                border_color=BORDER_SUBTLE,
            )
            self.depth_minus_btn.configure(state="normal", fg_color=BTN_SECONDARY)
            self.depth_plus_btn.configure(state="normal", fg_color=BTN_SECONDARY)
        else:
            self.max_depth_label.configure(text_color=TEXT_DISABLED)
            self.depth_hint_label.configure(text_color=TEXT_DISABLED)
            self.depth_entry.configure(
                state="disabled",
                fg_color=BG_INPUT_DISABLED,
                text_color=TEXT_DISABLED,
                border_color=BORDER_DISABLED,
            )
            self.depth_minus_btn.configure(state="disabled", fg_color=BTN_DISABLED_FG)
            self.depth_plus_btn.configure(state="disabled", fg_color=BTN_DISABLED_FG)

    def _toggle_dest_mode(self) -> None:
        if self.same_parent_var.get():
            self._apply_dest_visual_state(False)
            self._update_default_dest()
        else:
            self._apply_dest_visual_state(True)

    def _toggle_depth_mode(self) -> None:
        self._apply_depth_visual_state(not self.unlimited_depth_var.get())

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
        self.log_box.insert("end", message + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.add_folder_btn.configure(state=state)
        self.add_files_btn.configure(state=state)
        self.remove_btn.configure(state=state)
        self.clear_btn.configure(state=state)
        self.same_parent_chk.configure(state=state)
        self.filename_entry.configure(state=state)
        self.unlimited_depth_chk.configure(state=state)
        self.convert_btn.configure(
            state=state,
            text="Convert to Markdown" if enabled else "Converting...",
        )

        if enabled:
            self._apply_dest_visual_state(not self.same_parent_var.get())
            self._apply_depth_visual_state(not self.unlimited_depth_var.get())
        else:
            self._apply_dest_visual_state(False)
            self._apply_depth_visual_state(False)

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
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        self.progress.set(0)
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
        self.progress.set(current / total if total > 0 else 0)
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
    ctk.set_appearance_mode("system")
    ctk.set_default_color_theme("blue")
    root = AppRoot()
    MarkItDownApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()