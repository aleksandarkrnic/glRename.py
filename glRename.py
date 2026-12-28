import json
import os
import re
import struct
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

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

TRANSLATIONS = {
    "en": {
        "title": "glRename",
        "preset_lbl": "Preset:",
        "save_preset": "Save preset...",
        "load_preset": "Load preset...",
        "input_lbl": "Input folder (.glb / .gltf):",
        "output_lbl": "Output folder:",
        "browse": "Browse...",
        "names_lbl": "Clean names list (one per line):",
        "load_txt": "Load .txt...",
        "rename": "Rename",
        "log_lbl": "Log:",
        "err_title": "Error",
        "err_no_input": "Input folder does not exist.",
        "err_no_output": "Choose an Output folder.",
        "err_no_names": "Names list is empty.",
        "err_preset_load": "Could not load preset: {exc}",
        "preset_saved": "Preset saved: {path}",
        "preset_loaded": "Preset loaded: {path}",
        "ok_line": "[OK] {rel} ({count} changes)",
        "err_line": "[ERR] {rel}: {exc}",
        "done_log": "\nDone. Report: {path}",
        "done_title": "Done",
        "done_msg": "Processed files: {count}",
        "save_preset_title": "Save preset",
        "load_preset_title": "Load preset",
        "color_tip": "Interface color",
    },
    "sr": {
        "title": "glRename",
        "preset_lbl": "Preset:",
        "save_preset": "Sacuvaj preset...",
        "load_preset": "Ucitaj preset...",
        "input_lbl": "Input folder (.glb / .gltf):",
        "output_lbl": "Output folder:",
        "browse": "Browse...",
        "names_lbl": "Spisak imena (jedno po redu):",
        "load_txt": "Ucitaj .txt...",
        "rename": "Rename",
        "log_lbl": "Log:",
        "err_title": "Greska",
        "err_no_input": "Input folder ne postoji.",
        "err_no_output": "Izaberi Output folder.",
        "err_no_names": "Spisak imena je prazan.",
        "err_preset_load": "Ne mogu da ucitam preset: {exc}",
        "preset_saved": "Preset sacuvan: {path}",
        "preset_loaded": "Preset ucitan: {path}",
        "ok_line": "[OK] {rel} ({count} izmena)",
        "err_line": "[ERR] {rel}: {exc}",
        "done_log": "\nGotovo. Izvestaj: {path}",
        "done_title": "Gotovo",
        "done_msg": "Obradjeno fajlova: {count}",
        "save_preset_title": "Sacuvaj preset",
        "load_preset_title": "Ucitaj preset",
        "color_tip": "Boja interfejsa",
    },
}


def app_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_preset_path() -> Path:
    base = os.environ.get("APPDATA")
    folder = Path(base) / "glRename" if base else app_data_dir()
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
        raise ValueError("Invalid GLB file.")

    magic, version, _ = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError("Unsupported GLB version.")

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
        raise ValueError("GLB has no JSON chunk.")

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


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (240, 240, 240)
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def luminance(hex_color: str) -> float:
    r, g, b = hex_to_rgb(hex_color)
    return 0.299 * r + 0.587 * g + 0.114 * b


def blend_hex(hex_color: str, factor: float) -> str:
    r, g, b = hex_to_rgb(hex_color)
    if factor >= 0:
        r = int(r + (255 - r) * factor)
        g = int(g + (255 - g) * factor)
        b = int(b + (255 - b) * factor)
    else:
        f = 1.0 + factor
        r = int(r * f)
        g = int(g * f)
        b = int(b * f)
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


class GlRenameApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.lang = "en"
        self.accent_color = "#16a34a"

        self.title(self.tr("title"))
        self.geometry("700x560")

        self.in_var = tk.StringVar()
        self.out_var = tk.StringVar()

        self.style = ttk.Style(self)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self._build_ui()
        self.load_preset_file(default_preset_path(), silent=True)
        self.apply_language()
        self.apply_theme_color(self.accent_color)

    def tr(self, key: str, **kwargs) -> str:
        text = TRANSLATIONS.get(self.lang, TRANSLATIONS["en"]).get(key, key)
        return text.format(**kwargs) if kwargs else text

    def _build_ui(self) -> None:
        self.main_frame = ttk.Frame(self, padding=10)
        self.main_frame.pack(fill="both", expand=True)
        frame = self.main_frame

        top_bar = ttk.Frame(frame)
        top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        top_bar.columnconfigure(3, weight=1)

        self.preset_lbl = ttk.Label(top_bar, text="")
        self.preset_lbl.grid(row=0, column=0, padx=(0, 6))
        self.save_preset_btn = ttk.Button(top_bar, text="", command=self.save_preset_dialog)
        self.save_preset_btn.grid(row=0, column=1, padx=(0, 6))
        self.load_preset_btn = ttk.Button(top_bar, text="", command=self.load_preset_dialog)
        self.load_preset_btn.grid(row=0, column=2)

        right_controls = ttk.Frame(top_bar)
        right_controls.grid(row=0, column=4, sticky="e")

        self.lang_btn = ttk.Button(right_controls, text="EN", width=5, command=self.toggle_language)
        self.lang_btn.pack(side="left", padx=(0, 6))

        self.color_swatch = tk.Canvas(
            right_controls,
            width=24,
            height=24,
            highlightthickness=1,
            highlightbackground="#666666",
            cursor="hand2",
        )
        self.color_swatch.pack(side="left")
        self.color_swatch.bind("<Button-1>", lambda _e: self.pick_theme_color())

        self.input_lbl = ttk.Label(frame, text="")
        self.input_lbl.grid(row=1, column=0, sticky="w")
        r1 = ttk.Frame(frame)
        r1.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        r1.columnconfigure(0, weight=1)
        ttk.Entry(r1, textvariable=self.in_var).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.browse_in_btn = ttk.Button(r1, text="", command=self.pick_in)
        self.browse_in_btn.grid(row=0, column=1)

        self.output_lbl = ttk.Label(frame, text="")
        self.output_lbl.grid(row=3, column=0, sticky="w")
        r2 = ttk.Frame(frame)
        r2.grid(row=4, column=0, sticky="ew", pady=(0, 8))
        r2.columnconfigure(0, weight=1)
        ttk.Entry(r2, textvariable=self.out_var).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.browse_out_btn = ttk.Button(r2, text="", command=self.pick_out)
        self.browse_out_btn.grid(row=0, column=1)

        hdr = ttk.Frame(frame)
        hdr.grid(row=5, column=0, sticky="ew")
        hdr.columnconfigure(0, weight=1)
        self.names_lbl = ttk.Label(hdr, text="")
        self.names_lbl.grid(row=0, column=0, sticky="w")
        self.load_txt_btn = ttk.Button(hdr, text="", command=self.load_txt)
        self.load_txt_btn.grid(row=0, column=1)

        self.names_box = scrolledtext.ScrolledText(frame, height=9, wrap="word", relief="flat", borderwidth=1)
        self.names_box.grid(row=6, column=0, sticky="nsew", pady=(4, 8))

        act = ttk.Frame(frame)
        act.grid(row=7, column=0, sticky="ew", pady=(0, 6))
        act.columnconfigure(0, weight=1)
        self.bar = ttk.Progressbar(act, mode="determinate", style="Accent.Horizontal.TProgressbar")
        self.bar.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.btn = ttk.Button(act, text="", command=self.start, style="Accent.TButton")
        self.btn.grid(row=0, column=1)

        self.log_lbl = ttk.Label(frame, text="")
        self.log_lbl.grid(row=8, column=0, sticky="w")
        self.log_box = scrolledtext.ScrolledText(frame, height=9, state="disabled", wrap="word", relief="flat", borderwidth=1)
        self.log_box.grid(row=9, column=0, sticky="nsew", pady=(4, 0))

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(6, weight=1)
        frame.rowconfigure(9, weight=1)

    def apply_language(self) -> None:
        self.title(self.tr("title"))
        self.preset_lbl.configure(text=self.tr("preset_lbl"))
        self.save_preset_btn.configure(text=self.tr("save_preset"))
        self.load_preset_btn.configure(text=self.tr("load_preset"))
        self.lang_btn.configure(text="EN" if self.lang == "en" else "SR")
        self.input_lbl.configure(text=self.tr("input_lbl"))
        self.output_lbl.configure(text=self.tr("output_lbl"))
        self.browse_in_btn.configure(text=self.tr("browse"))
        self.browse_out_btn.configure(text=self.tr("browse"))
        self.names_lbl.configure(text=self.tr("names_lbl"))
        self.load_txt_btn.configure(text=self.tr("load_txt"))
        self.btn.configure(text=self.tr("rename"))
        self.log_lbl.configure(text=self.tr("log_lbl"))

    def toggle_language(self) -> None:
        self.lang = "sr" if self.lang == "en" else "en"
        self.apply_language()
        self.save_preset_file(default_preset_path())

    def pick_theme_color(self) -> None:
        chosen = colorchooser.askcolor(color=self.accent_color, title=self.tr("color_tip"))
        if chosen and chosen[1]:
            self.accent_color = chosen[1]
            self.apply_theme_color(self.accent_color)
            self.save_preset_file(default_preset_path())

    def apply_theme_color(self, hex_color: str) -> None:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", hex_color):
            hex_color = "#16a34a"
        self.accent_color = hex_color

        self.color_swatch.delete("all")
        self.color_swatch.create_rectangle(0, 0, 24, 24, fill=hex_color, outline="")

        is_dark = luminance(hex_color) < 135
        bg = blend_hex(hex_color, -0.82) if not is_dark else blend_hex(hex_color, -0.78)
        panel_bg = blend_hex(hex_color, -0.72)
        fg = "#f3f4f6"
        border = blend_hex(hex_color, 0.25)
        btn_fg = "#ffffff" if luminance(hex_color) < 155 else "#111827"
        btn_hover = blend_hex(hex_color, -0.15 if not is_dark else 0.15)

        self.configure(bg=bg)
        self.style.configure("TFrame", background=bg)
        self.style.configure("TLabel", background=bg, foreground=fg)
        self.style.configure("TEntry", fieldbackground=panel_bg, foreground=fg, bordercolor=border)
        self.style.configure("TButton", background=panel_bg, foreground=fg, bordercolor=border)
        self.style.map("TButton", background=[("active", border)])
        self.style.configure("Accent.TButton", background=hex_color, foreground=btn_fg, bordercolor=border)
        self.style.map("Accent.TButton", background=[("active", btn_hover)])
        self.style.configure(
            "Accent.Horizontal.TProgressbar",
            troughcolor=panel_bg,
            background=hex_color,
            bordercolor=border,
        )

        for box in (self.names_box, self.log_box):
            box.configure(
                bg=panel_bg,
                fg=fg,
                insertbackground=fg,
                highlightbackground=border,
                highlightcolor=hex_color,
            )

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
            "language": self.lang,
            "theme_color": self.accent_color,
        }

    def apply_preset(self, data: dict) -> None:
        self.in_var.set(str(data.get("input_folder", "")))
        self.out_var.set(str(data.get("output_folder", "")))
        names = data.get("names", [])
        if isinstance(names, list):
            self.names_box.delete("1.0", "end")
            self.names_box.insert("1.0", "\n".join(str(x) for x in names))
        lang = str(data.get("language", "en")).lower()
        if lang in TRANSLATIONS:
            self.lang = lang
        color = str(data.get("theme_color", self.accent_color))
        if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            self.accent_color = color
        self.apply_language()
        self.apply_theme_color(self.accent_color)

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
                messagebox.showerror(self.tr("err_title"), self.tr("err_preset_load", exc=exc))

    def save_preset_dialog(self) -> None:
        p = filedialog.asksaveasfilename(
            title=self.tr("save_preset_title"),
            defaultextension=".json",
            initialfile="glrename_preset.json",
            filetypes=[("JSON preset", "*.json"), ("All files", "*.*")],
        )
        if p:
            path = Path(p)
            self.save_preset_file(path)
            self.save_preset_file(default_preset_path())
            self.log(self.tr("preset_saved", path=path))

    def load_preset_dialog(self) -> None:
        p = filedialog.askopenfilename(
            title=self.tr("load_preset_title"),
            filetypes=[("JSON preset", "*.json"), ("All files", "*.*")],
        )
        if p:
            path = Path(p)
            self.load_preset_file(path, silent=False)
            self.save_preset_file(default_preset_path())
            self.log(self.tr("preset_loaded", path=path))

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
            messagebox.showerror(self.tr("err_title"), self.tr("err_no_input"))
            return
        if not out_dir.name:
            messagebox.showerror(self.tr("err_title"), self.tr("err_no_output"))
            return
        if not targets:
            messagebox.showerror(self.tr("err_title"), self.tr("err_no_names"))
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
                line = self.tr("ok_line", rel=rel, count=len(item_report))
                report_lines.append(line)
                report_lines.extend(f"  {r}" for r in item_report)
                self.after(0, lambda m=line: self.log(m))
            except Exception as e:
                line = self.tr("err_line", rel=rel, exc=e)
                report_lines.append(line)
                self.after(0, lambda m=line: self.log(m))
            self.after(0, lambda v=idx: self.bar.configure(value=v))

        report_file = out_dir / "rename_report.txt"
        report_file.write_text("\n".join(report_lines), encoding="utf-8")

        def done() -> None:
            self.log(self.tr("done_log", path=report_file))
            self.btn.configure(state="normal")
            messagebox.showinfo(self.tr("done_title"), self.tr("done_msg", count=len(files)))

        self.after(0, done)


if __name__ == "__main__":
    GlRenameApp().mainloop()
