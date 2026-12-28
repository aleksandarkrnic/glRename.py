import json
import os
import re
import struct
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

GLB_MAGIC = 0x46546C67  # "glTF"
CHUNK_JSON = 0x4E4F534A  # "JSON"
CHUNK_BIN = 0x004E4942   # "BIN\0"

SECTIONS = [
    "nodes",
    "meshes",
    "materials",
    "textures",
    "images",
    "animations",
    "skins",
    "cameras",
    "buffers",
]


def app_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_preset_path() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        folder = Path(base) / "glRename"
    else:
        folder = app_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "last_preset.json"


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def match_name(raw_name: str, targets: list[str]) -> str | None:
    if not raw_name or not targets:
        return None

    no_num = re.sub(r"(?:[._-]+\d+)+$", "", raw_name.strip())
    n_raw = norm(raw_name)
    n_no_num = norm(no_num)

    for t in targets:
        nt = norm(t)
        if nt and (n_raw == nt or n_no_num == nt):
            return t

    best = None
    best_len = -1
    for t in targets:
        nt = norm(t)
        if nt and (nt in n_raw or nt in n_no_num):
            if len(nt) > best_len:
                best_len = len(nt)
                best = t
    return best


def rename_gltf_dict(data: dict, targets: list[str], report: list[str]) -> dict:
    for section in SECTIONS:
        items = data.get(section)
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            old = item.get("name")
            if not isinstance(old, str) or not old.strip():
                continue
            new = match_name(old, targets)
            if new and new != old:
                item["name"] = new
                report.append(f"{section}[{i}]: '{old}' -> '{new}'")
    return data


def process_gltf(src: Path, dst: Path, targets: list[str], report: list[str]) -> None:
    data = json.loads(src.read_text(encoding="utf-8"))
    data = rename_gltf_dict(data, targets, report)
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def process_glb(src: Path, dst: Path, targets: list[str], report: list[str]) -> None:
    raw = src.read_bytes()
    if len(raw) < 12:
        raise ValueError("Neispravan GLB fajl.")

    magic, version, _ = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError("Nepodrzana GLB verzija.")

    offset = 12
    json_data = None
    bin_chunk = None

    while offset + 8 <= len(raw):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        chunk_bytes = raw[offset : offset + chunk_len]
        offset += chunk_len

        if chunk_type == CHUNK_JSON:
            json_data = json.loads(chunk_bytes.decode("utf-8").rstrip(" \t\r\n\x00"))
        elif chunk_type == CHUNK_BIN:
            bin_chunk = chunk_bytes

    if json_data is None:
        raise ValueError("GLB nema JSON deo.")

    json_data = rename_gltf_dict(json_data, targets, report)
    new_json = json.dumps(json_data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    new_json += b" " * ((-len(new_json)) % 4)

    out_chunks = bytearray()
    out_chunks += struct.pack("<II", len(new_json), CHUNK_JSON)
    out_chunks += new_json

    if bin_chunk is not None:
        padded_bin = bin_chunk + (b"\x00" * ((-len(bin_chunk)) % 4))
        out_chunks += struct.pack("<II", len(padded_bin), CHUNK_BIN)
        out_chunks += padded_bin

    header = struct.pack("<III", GLB_MAGIC, version, 12 + len(out_chunks))
    dst.write_bytes(header + out_chunks)


class GlRenameApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("glRename")
        self.geometry("680x550")

        self.in_var = tk.StringVar()
        self.out_var = tk.StringVar()

        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)

        preset_bar = ttk.Frame(frame)
        preset_bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(preset_bar, text="Preset:").pack(side="left", padx=(0, 6))
        ttk.Button(preset_bar, text="Sacuvaj preset...", command=self.save_preset_dialog).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(preset_bar, text="Ucitaj preset...", command=self.load_preset_dialog).pack(side="left")

        ttk.Label(frame, text="Input folder (.glb / .gltf):").grid(row=1, column=0, sticky="w")
        r1 = ttk.Frame(frame)
        r1.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        r1.columnconfigure(0, weight=1)
        ttk.Entry(r1, textvariable=self.in_var).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(r1, text="Browse...", command=self.pick_in).grid(row=0, column=1)

        ttk.Label(frame, text="Output folder:").grid(row=3, column=0, sticky="w")
        r2 = ttk.Frame(frame)
        r2.grid(row=4, column=0, sticky="ew", pady=(0, 8))
        r2.columnconfigure(0, weight=1)
        ttk.Entry(r2, textvariable=self.out_var).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(r2, text="Browse...", command=self.pick_out).grid(row=0, column=1)

        hdr = ttk.Frame(frame)
        hdr.grid(row=5, column=0, sticky="ew")
        hdr.columnconfigure(0, weight=1)
        ttk.Label(hdr, text="Spisak imena (jedno po redu):").grid(row=0, column=0, sticky="w")
        ttk.Button(hdr, text="Ucitaj .txt...", command=self.load_txt).grid(row=0, column=1)

        self.names_box = scrolledtext.ScrolledText(frame, height=9, wrap="word")
        self.names_box.grid(row=6, column=0, sticky="nsew", pady=(4, 8))

        act = ttk.Frame(frame)
        act.grid(row=7, column=0, sticky="ew", pady=(0, 6))
        act.columnconfigure(0, weight=1)
        self.bar = ttk.Progressbar(act, mode="determinate")
        self.bar.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.btn = ttk.Button(act, text="Rename", command=self.start)
        self.btn.grid(row=0, column=1)

        ttk.Label(frame, text="Log:").grid(row=8, column=0, sticky="w")
        self.log_box = scrolledtext.ScrolledText(frame, height=9, state="disabled", wrap="word")
        self.log_box.grid(row=9, column=0, sticky="nsew", pady=(4, 0))

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(6, weight=1)
        frame.rowconfigure(9, weight=1)

        self.load_preset_file(default_preset_path(), silent=True)

    def current_preset(self) -> dict:
        names = [
            line.strip()
            for line in self.names_box.get("1.0", "end").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        return {
            "input_folder": self.in_var.get().strip(),
            "output_folder": self.out_var.get().strip(),
            "names": names,
        }

    def apply_preset(self, data: dict) -> None:
        self.in_var.set(str(data.get("input_folder", "")))
        self.out_var.set(str(data.get("output_folder", "")))
        names = data.get("names", [])
        if isinstance(names, list):
            self.names_box.delete("1.0", "end")
            self.names_box.insert("1.0", "\n".join(str(x) for x in names))

    def save_preset_file(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.current_preset(), ensure_ascii=False, indent=2), encoding="utf-8")

    def load_preset_file(self, path: Path, silent: bool = False) -> None:
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.apply_preset(data)
        except Exception as exc:
            if not silent:
                messagebox.showerror("Greska", f"Ne mogu da ucitam preset: {exc}")

    def save_preset_dialog(self) -> None:
        p = filedialog.asksaveasfilename(
            title="Sacuvaj preset",
            defaultextension=".json",
            initialfile="glrename_preset.json",
            filetypes=[("JSON preset", "*.json"), ("All files", "*.*")],
        )
        if p:
            path = Path(p)
            self.save_preset_file(path)
            self.save_preset_file(default_preset_path())
            self.log(f"Preset sacuvan: {path}")

    def load_preset_dialog(self) -> None:
        p = filedialog.askopenfilename(
            title="Ucitaj preset",
            filetypes=[("JSON preset", "*.json"), ("All files", "*.*")],
        )
        if p:
            path = Path(p)
            self.load_preset_file(path, silent=False)
            self.save_preset_file(default_preset_path())
            self.log(f"Preset ucitan: {path}")

    def pick_in(self) -> None:
        p = filedialog.askdirectory()
        if p:
            self.in_var.set(p)

    def pick_out(self) -> None:
        p = filedialog.askdirectory()
        if p:
            self.out_var.set(p)

    def load_txt(self) -> None:
        p = filedialog.askopenfilename(filetypes=[("Text", "*.txt"), ("All", "*.*")])
        if p:
            self.names_box.delete("1.0", "end")
            self.names_box.insert("1.0", Path(p).read_text(encoding="utf-8", errors="ignore"))

    def log(self, msg: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def start(self) -> None:
        in_dir = Path(self.in_var.get().strip())
        out_dir = Path(self.out_var.get().strip())
        targets = self.current_preset()["names"]

        if not in_dir.exists():
            messagebox.showerror("Greska", "Input folder ne postoji.")
            return
        if not out_dir.name:
            messagebox.showerror("Greska", "Izaberi Output folder.")
            return
        if not targets:
            messagebox.showerror("Greska", "Spisak imena je prazan.")
            return

        self.save_preset_file(default_preset_path())

        self.btn.configure(state="disabled")
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        threading.Thread(target=self.worker, args=(in_dir, out_dir, targets), daemon=True).start()

    def worker(self, in_dir: Path, out_dir: Path, targets: list[str]) -> None:
        files = sorted(list(in_dir.rglob("*.glb")) + list(in_dir.rglob("*.gltf")))
        self.after(0, lambda: self.bar.configure(maximum=max(len(files), 1), value=0))

        out_dir.mkdir(parents=True, exist_ok=True)
        report_lines: list[str] = []

        for idx, src in enumerate(files, start=1):
            rel = src.relative_to(in_dir)
            dst = out_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            item_report: list[str] = []
            try:
                if src.suffix.lower() == ".gltf":
                    process_gltf(src, dst, targets, item_report)
                else:
                    process_glb(src, dst, targets, item_report)
                line = f"[OK] {rel} ({len(item_report)} izmena)"
                report_lines.append(line)
                report_lines.extend(f"  {r}" for r in item_report)
                self.after(0, lambda m=line: self.log(m))
            except Exception as e:
                line = f"[ERR] {rel}: {e}"
                report_lines.append(line)
                self.after(0, lambda m=line: self.log(m))
            self.after(0, lambda v=idx: self.bar.configure(value=v))

        report_file = out_dir / "rename_report.txt"
        report_file.write_text("\n".join(report_lines), encoding="utf-8")

        def done() -> None:
            self.log(f"\nGotovo. Izvestaj: {report_file}")
            self.btn.configure(state="normal")
            messagebox.showinfo("Gotovo", f"Obradjeno fajlova: {len(files)}")

        self.after(0, done)


if __name__ == "__main__":
    GlRenameApp().mainloop()
