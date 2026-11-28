"""Tkinter desktop app for FileSplit."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import core
from .core import MergePlan, SplitPlan


class App:
    def __init__(self, file_path: str | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("FileSplit")
        self.root.geometry("940x620")
        self.root.minsize(760, 480)

        self.file_var = tk.StringVar(value=file_path or "")
        self.out_var = tk.StringVar(value="")
        self.mode_var = tk.StringVar(value="size")
        self.value_var = tk.StringVar(value="100mb")
        self.folder_var = tk.StringVar(value="")

        self.plan: SplitPlan | None = None
        self.merge_plan: MergePlan | None = None

        self._build()
        self._refresh_parts()

    # ------------------------------------------------------------------ ui
    def _build(self) -> None:
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=8, pady=8)

        split_tab = ttk.Frame(nb, padding=8)
        nb.add(split_tab, text="Split")

        ttk.Label(split_tab, text="File:").grid(row=0, column=0, sticky="w")
        ttk.Entry(split_tab, textvariable=self.file_var, width=52).grid(row=0, column=1, sticky="we", padx=4)
        ttk.Button(split_tab, text="Browse…", command=self._browse_file).grid(row=0, column=2, padx=4)

        ttk.Label(split_tab, text="Output folder:").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(split_tab, textvariable=self.out_var, width=52).grid(row=1, column=1, sticky="we", padx=4, pady=4)
        ttk.Button(split_tab, text="Browse…", command=self._browse_out).grid(row=1, column=2, padx=4, pady=4)

        ttk.Label(split_tab, text="Mode:").grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(split_tab, text="By size", variable=self.mode_var, value="size",
                        command=self._mode_changed).grid(row=2, column=1, sticky="w")
        ttk.Radiobutton(split_tab, text="By number of parts", variable=self.mode_var, value="parts",
                        command=self._mode_changed).grid(row=2, column=2, sticky="w", padx=8)
        ttk.Radiobutton(split_tab, text="By lines", variable=self.mode_var, value="lines",
                        command=self._mode_changed).grid(row=2, column=3, sticky="w", padx=8)

        ttk.Label(split_tab, text="Value:").grid(row=3, column=0, sticky="w", pady=4)
        self.value_entry = ttk.Entry(split_tab, textvariable=self.value_var, width=16)
        self.value_entry.grid(row=3, column=1, sticky="w", padx=4, pady=4)
        self.hint_var = tk.StringVar(value="e.g. 100mb, 1gb, 500m")
        ttk.Label(split_tab, textvariable=self.hint_var).grid(row=3, column=2, columnspan=2, sticky="w")

        ttk.Button(split_tab, text="Preview", command=self._preview).grid(row=4, column=0, pady=6, sticky="w")
        ttk.Button(split_tab, text="Split", command=self._split).grid(row=4, column=1, sticky="w", padx=4)

        self.split_tree = self._make_tree(split_tab, row=5)
        self.split_status = tk.StringVar(value="Ready.")
        ttk.Label(split_tab, textvariable=self.split_status).grid(row=6, column=0, columnspan=4,
                                                                 sticky="w", pady=6)
        split_tab.columnconfigure(1, weight=1)

        merge_tab = ttk.Frame(nb, padding=8)
        nb.add(merge_tab, text="Merge")
        ttk.Label(merge_tab, text="Folder with parts:").grid(row=0, column=0, sticky="w")
        ttk.Entry(merge_tab, textvariable=self.folder_var, width=52).grid(row=0, column=1, sticky="we", padx=4)
        ttk.Button(merge_tab, text="Browse…", command=self._browse_folder).grid(row=0, column=2, padx=4)
        ttk.Button(merge_tab, text="Refresh", command=self._refresh_parts).grid(row=1, column=0, pady=6, sticky="w")
        ttk.Button(merge_tab, text="Merge", command=self._merge).grid(row=1, column=1, sticky="w", padx=4)
        self.merge_tree = self._make_tree(merge_tab, row=2)
        self.merge_status = tk.StringVar(value="Ready.")
        ttk.Label(merge_tab, textvariable=self.merge_status).grid(row=3, column=0, columnspan=3,
                                                                  sticky="w", pady=6)
        merge_tab.columnconfigure(1, weight=1)

        bar = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        ttk.Button(bar, text="Undo last run", command=self._undo).pack(side="right")

    def _make_tree(self, parent, row):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, columnspan=4, sticky="nsew", pady=6)
        parent.rowconfigure(row, weight=1)
        tree = ttk.Treeview(frame, columns=("name", "size", "status"), show="headings")
        tree.heading("name", text="File")
        tree.heading("size", text="Size")
        tree.heading("status", text="Status")
        tree.column("name", width=560)
        tree.column("size", width=110)
        tree.column("status", width=120)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return tree

    # ------------------------------------------------------------- actions
    def _browse_file(self):
        path = filedialog.askopenfilename()
        if path:
            self.file_var.set(path)

    def _browse_out(self):
        path = filedialog.askdirectory()
        if path:
            self.out_var.set(path)

    def _browse_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.folder_var.set(path)
            self._refresh_parts()

    def _mode_changed(self):
        mode = self.mode_var.get()
        if mode == "size":
            self.value_var.set("100mb")
            self.hint_var.set("e.g. 100mb, 1gb, 500m")
        elif mode == "parts":
            self.value_var.set("4")
            self.hint_var.set("how many parts")
        else:
            self.value_var.set("1000")
            self.hint_var.set("lines per part (text files)")

    def _preview(self):
        try:
            mode = self.mode_var.get()
            value = self.value_var.get().strip()
            kwargs = {}
            if mode == "size":
                kwargs["size"] = value
            elif mode == "parts":
                kwargs["parts"] = int(value)
            else:
                kwargs["lines"] = int(value)
            self.plan = core.plan_split(self.file_var.get(),
                                        out_dir=self.out_var.get() or None,
                                        mode=mode, **kwargs)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Error", str(exc))
            self.plan = None
            return
        self.split_tree.delete(*self.split_tree.get_children())
        for part in self.plan.parts:
            self.split_tree.insert("", "end", values=(part.path.name,
                                                      core.human_size(part.size),
                                                      part.status))
        self.split_status.set(f"{len(self.plan.parts)} part(s) planned")

    def _split(self):
        if not self.plan:
            self._preview()
        if not self.plan:
            return
        if not messagebox.askyesno("Confirm", f"Create {len(self.plan.parts)} part file(s)?"):
            return

        def worker():
            summary, journal = core.execute_split(self.plan)
            self.root.after(0, lambda: self._split_done(summary, journal))

        threading.Thread(target=worker, daemon=True).start()

    def _split_done(self, summary, journal):
        msg = f"created: {summary.get('created', 0)}   errors: {summary.get('error', 0)}"
        if journal:
            msg += f"\nundo: {journal}"
        messagebox.showinfo("Done", msg)
        self._preview()

    def _refresh_parts(self):
        folder = self.folder_var.get()
        if not folder:
            return
        parts = core.find_parts(folder)
        manifest = core.find_manifest(folder)
        self.merge_tree.delete(*self.merge_tree.get_children())
        for part in parts:
            self.merge_tree.insert("", "end", values=(part.name,
                                                     core.human_size(part.stat().st_size),
                                                     "part"))
        self.merge_status.set(f"{len(parts)} part(s) found"
                              + (f"   manifest: {manifest.name}" if manifest else ""))

    def _merge(self):
        folder = self.folder_var.get()
        parts = core.find_parts(folder)
        if not parts:
            messagebox.showinfo("Merge", "No parts found in that folder.")
            return
        try:
            self.merge_plan = core.plan_merge(parts, manifest=core.find_manifest(folder))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Error", str(exc))
            return
        if not messagebox.askyesno("Confirm", f"Merge into {self.merge_plan.out_path.name}?"):
            return

        def worker():
            summary, journal = core.execute_merge(self.merge_plan)
            self.root.after(0, lambda: self._merge_done(summary, journal))

        threading.Thread(target=worker, daemon=True).start()

    def _merge_done(self, summary, journal):
        msg = f"created: {summary.get('created', 0)}   errors: {summary.get('error', 0)}"
        if summary.get("verified"):
            msg += "\nverified: matches the original hash"
        if summary.get("mismatch"):
            msg += "\nWARNING: hash mismatch"
        if journal:
            msg += f"\nundo: {journal}"
        messagebox.showinfo("Done", msg)
        self._refresh_parts()

    def _undo(self):
        summary, used = core.undo()
        if not used:
            messagebox.showinfo("Undo", "No journal found.")
            return
        messagebox.showinfo("Undo", f"removed: {summary.get('removed', 0)}   "
                                    f"missing: {summary.get('missing', 0)}   errors: {summary.get('error', 0)}")

    def run(self):
        self.root.mainloop()


def main(file_path: str | None = None) -> None:
    App(file_path).run()


if __name__ == "__main__":
    main()
