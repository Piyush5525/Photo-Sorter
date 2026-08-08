import shutil
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from model import CATEGORIES, DEFAULT_CATEGORY, classify_image

BASE_DIR = Path(__file__).resolve().parent
SORTED_DIR = BASE_DIR / "sorted_images"
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}


def ensure_folders() -> None:
    SORTED_DIR.mkdir(parents=True, exist_ok=True)
    for category in [*CATEGORIES, DEFAULT_CATEGORY]:
        (SORTED_DIR / category).mkdir(parents=True, exist_ok=True)


def unique_path(directory: Path, filename: str) -> Path:
    target = directory / filename
    if not target.exists():
        return target

    stem, suffix = target.stem, target.suffix
    while True:
        candidate = directory / f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
        if not candidate.exists():
            return candidate


class ImageSorterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AI Image Sorter (Desktop)")
        self.root.geometry("780x460")

        self.selected_files: list[str] = []
        self._build_ui()

    def _build_ui(self) -> None:
        top_frame = ttk.Frame(self.root, padding=12)
        top_frame.pack(fill="x")

        ttk.Label(
            top_frame,
            text="Select images and click 'Sort Images' to organize into folders.",
        ).pack(anchor="w", pady=(0, 8))

        button_frame = ttk.Frame(top_frame)
        button_frame.pack(fill="x")

        ttk.Button(button_frame, text="Choose Images", command=self.choose_images).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(button_frame, text="Sort Images", command=self.sort_images).pack(
            side="left"
        )
        ttk.Button(button_frame, text="Clear", command=self.clear_results).pack(
            side="left", padx=(8, 0)
        )

        self.status_var = tk.StringVar(value="No files selected.")
        ttk.Label(top_frame, textvariable=self.status_var).pack(anchor="w", pady=(10, 0))

        table_frame = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        table_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            table_frame,
            columns=("file", "status", "category", "destination"),
            show="headings",
        )
        self.tree.heading("file", text="File")
        self.tree.heading("status", text="Status")
        self.tree.heading("category", text="Category")
        self.tree.heading("destination", text="Destination")
        self.tree.column("file", width=220)
        self.tree.column("status", width=90, anchor="center")
        self.tree.column("category", width=120, anchor="center")
        self.tree.column("destination", width=300)
        self.tree.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")

    def choose_images(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Choose image files",
            filetypes=[
                ("Image Files", "*.jpg *.jpeg *.png *.bmp *.gif *.webp"),
                ("All Files", "*.*"),
            ],
        )
        if not paths:
            return
        self.selected_files = list(paths)
        self.status_var.set(f"{len(self.selected_files)} file(s) selected.")

    def sort_images(self) -> None:
        if not self.selected_files:
            messagebox.showinfo("No Files", "Please choose images first.")
            return

        ensure_folders()
        self.clear_results(keep_status=True)

        sorted_count = 0
        skipped_count = 0

        for file_path_str in self.selected_files:
            file_path = Path(file_path_str)
            suffix = file_path.suffix.lower()

            if suffix not in ALLOWED_EXTENSIONS:
                skipped_count += 1
                self.tree.insert(
                    "",
                    "end",
                    values=(file_path.name, "skipped", "-", "Unsupported file type"),
                )
                continue

            category = classify_image(str(file_path))
            destination_dir = SORTED_DIR / category
            destination = unique_path(destination_dir, file_path.name)

            try:
                shutil.copy2(file_path, destination)
                sorted_count += 1
                self.tree.insert(
                    "",
                    "end",
                    values=(file_path.name, "sorted", category, str(destination)),
                )
            except Exception as exc:
                skipped_count += 1
                self.tree.insert(
                    "",
                    "end",
                    values=(file_path.name, "skipped", category, f"Copy failed: {exc}"),
                )

        self.status_var.set(
            f"Done. Sorted: {sorted_count}, Skipped: {skipped_count}. Output: {SORTED_DIR}"
        )

    def clear_results(self, keep_status: bool = False) -> None:
        for row in self.tree.get_children():
            self.tree.delete(row)
        if not keep_status:
            self.status_var.set("No files selected.")
            self.selected_files = []


def main() -> None:
    ensure_folders()
    root = tk.Tk()
    app = ImageSorterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
