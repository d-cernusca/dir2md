# dir2md

**Files & Folders to Markdown Converter** — a modern desktop app that converts folders and multiple files into a single, cleanly structured Markdown file using [MarkItDown](https://github.com/microsoft/markitdown).

Ideal for bundling project documentation, notes, PDFs, Office files, and code into one file for archiving or as context for AI/LLM assistants.

---

## Features

- **Files, Folders & Drag & Drop:** Add folders, multiple individual files, or drag and drop them directly into the app (duplicates are automatically skipped).
- **Smart Destination & Custom Filename:** Save next to the source automatically or choose a custom output folder, with an editable output filename and automatic overwrite protection.
- **Subfolder Depth Control:** Scan all subfolders or limit the maximum folder depth (`0` = top-level files only). Common build and dependency folders (`.git`, `node_modules`, `__pycache__`, `.venv`, `dist`, `build`, etc.) are automatically skipped.
- **Modern UI with Dark & Light Mode:** Built with `customtkinter`. Automatically matches your system theme on startup and lets you switch between Dark and Light mode anytime.
- **Live Progress & Quick Actions:** Non-blocking background conversion with a progress bar, live log output, and one-click buttons to open the output folder or generated `.md` file.
- **Structured Output:** Generates a single Markdown file containing a reading guide, export summary, clearly separated `## File: ...` sections, and a list of any unconverted files at the bottom.

---

## Download & Installation (Windows)

1. Go to the [**Releases**](https://github.com/d-cernusca/dir2md/releases) page.
2. Download the latest installer (`dir2md_Setup_1.0.0.exe`).
3. Run the installer and launch **dir2md** from the Start Menu (no Python installation or admin rights required).

---

## Run from Source

### Prerequisites
- Python 3.10 or newer

### Setup
```
bash
git clone https://github.com/d-cernusca/dir2md.git
cd dir2md
pip install -r requirements.txt
python dir2md.py
```

---

## Building the Executable & Installer

1. **Build the `.exe` with PyInstaller:**
   ```bash
   pip install pyinstaller
   python -m PyInstaller dir2md.spec
   ```
2. **Build the Windows Installer:**
   Open `installer.iss` in [Inno Setup](https://jrsoftware.org/isinfo.php) and compile it (`F9`). The installer will be created in `installer_output/`.

---

## License

This project is licensed under the **MIT License** — see the `LICENSE` file for details.  
Third-party package licenses are listed in `THIRD_PARTY_LICENSES.txt`.