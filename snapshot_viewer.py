"""
===========================================================
SNAPSHOT VIEWER (Gallery) - xem ảnh snapshots + ghi chú
===========================================================

MỤC TIÊU
- Hiển thị lần lượt (dạng danh sách cuộn) các ảnh snapshot đã lưu.
- Mỗi snapshot có ghi chú bên cạnh lấy từ events/events.jsonl.
- Có nút Reload để cập nhật ảnh mới (khi app detection đang chạy).

DỮ LIỆU ĐẦU VÀO
- Ảnh: snapshots/*.jpg
- Log: events/events.jsonl (mỗi dòng là 1 JSON event)

CÁCH CHẠY
  .\.venv\Scripts\python.exe .\snapshot_viewer.py

GHI CHÚ
- Cần Pillow (PIL) để hiển thị ảnh JPG trong Tkinter.
  Nếu thiếu: .\.venv\Scripts\python.exe -m pip install pillow
"""

import os
import json
import tkinter as tk
from tkinter import ttk, messagebox

# Pillow để đọc JPG và tạo thumbnail
try:
    from PIL import Image, ImageTk, ImageOps
except ImportError:
    raise SystemExit(
        "Thiếu Pillow. Cài bằng:\n"
        "  .\\.venv\\Scripts\\python.exe -m pip install pillow\n"
    )

# ====== CẤU HÌNH ======
EVENT_LOG_PATH = os.path.join("events", "events.jsonl")
SNAP_DIR = "snapshots"
THUMB_SIZE = (180, 120)   # thumbnail hiển thị trong list
# ======================


def safe_read_events(log_path: str):
    """
    Mục đích:
      Đọc file JSONL events và trả về list các event dict.
    Cách hoạt động:
      - Mỗi dòng là 1 JSON object.
      - Bỏ qua dòng lỗi format.
    """
    events = []
    if not os.path.exists(log_path):
        return events

    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                # bỏ qua dòng lỗi
                continue
    return events


def to_abs_path(p: str) -> str:
    """
    Mục đích:
      Chuẩn hoá đường dẫn snapshot:
      - Nếu path tương đối -> join với thư mục hiện tại.
      - Nếu đã tuyệt đối -> giữ nguyên.
    """
    if not p:
        return ""
    return p if os.path.isabs(p) else os.path.abspath(p)


class SnapshotViewer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Snapshot Viewer - Edge ROI Intrusion")
        self.geometry("980x640")

        # Giữ reference PhotoImage để ảnh không bị “mất”
        self._photo_refs = []

        # ====== Thanh điều khiển trên cùng ======
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")

        self.var_newest_first = tk.BooleanVar(value=True)

        ttk.Button(top, text="Reload", command=self.reload).pack(side="left")
        ttk.Checkbutton(top, text="Newest first", variable=self.var_newest_first,
                        command=self.reload).pack(side="left", padx=10)
        ttk.Button(top, text="Open snapshots folder", command=self.open_snapshots_folder).pack(side="left", padx=10)
        ttk.Button(top, text="Open events log", command=self.open_events_log).pack(side="left")

        ttk.Label(top, text="   (Click a row to open image)").pack(side="right")

        # ====== Khu vực cuộn (gallery) ======
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(container, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(container, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        # Frame thật để đặt các row (thumbnail + text)
        self.inner = ttk.Frame(self.canvas, padding=10)
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # scroll bằng chuột
        self.bind_all("<MouseWheel>", self._on_mousewheel)      # Windows
        self.bind_all("<Shift-MouseWheel>", self._on_mousewheel_fast)

        # load lần đầu
        self.reload()

    def _on_inner_configure(self, _event):
        """Mục đích: cập nhật vùng scroll khi inner frame thay đổi chiều cao."""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        """Mục đích: kéo giãn inner frame theo chiều ngang canvas để text không bị bó."""
        self.canvas.itemconfig(self.window_id, width=event.width)

    def _on_mousewheel(self, event):
        """Mục đích: cuộn dọc gallery bằng con lăn chuột."""
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_mousewheel_fast(self, event):
        """Mục đích: cuộn nhanh hơn khi giữ Shift."""
        self.canvas.yview_scroll(int(-3 * (event.delta / 120)), "units")

    def open_snapshots_folder(self):
        """Mục đích: mở thư mục snapshots trong File Explorer."""
        path = os.path.abspath(SNAP_DIR)
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def open_events_log(self):
        """Mục đích: mở file events.jsonl bằng app mặc định."""
        path = os.path.abspath(EVENT_LOG_PATH)
        if not os.path.exists(path):
            messagebox.showinfo("Info", f"Chưa có file log: {path}")
            return
        os.startfile(path)

    def clear_rows(self):
        """Mục đích: xoá UI cũ để vẽ lại khi reload."""
        for child in self.inner.winfo_children():
            child.destroy()
        self._photo_refs.clear()

    def reload(self):
        """
        Mục đích:
          Đọc lại log và render danh sách ảnh + ghi chú.
        Ghi chú:
          - Nếu không có log/ảnh, hiển thị thông báo.
        """
        self.clear_rows()

        events = safe_read_events(EVENT_LOG_PATH)

        # Lọc event có snapshot
        rows = []
        for e in events:
            snap = e.get("snapshot", "")
            snap_abs = to_abs_path(snap)
            if snap_abs and os.path.exists(snap_abs):
                rows.append((e, snap_abs))

        if self.var_newest_first.get():
            # ưu tiên sort theo ts_epoch nếu có
            rows.sort(key=lambda t: t[0].get("ts_epoch", 0), reverse=True)
        else:
            rows.sort(key=lambda t: t[0].get("ts_epoch", 0), reverse=False)

        if not rows:
            ttk.Label(self.inner, text="Chưa có snapshot nào. Hãy chạy app detection để tạo intrusion.",
                      font=("Segoe UI", 12)).pack(anchor="w", pady=10)
            return

        # Render từng row: thumbnail + text
        for idx, (e, snap_abs) in enumerate(rows, start=1):
            self._add_row(idx, e, snap_abs)

    def _add_row(self, idx: int, event: dict, snap_abs: str):
        """
        Mục đích:
          Tạo 1 dòng hiển thị:
            [thumbnail] + [ghi chú]
          Click dòng -> mở ảnh bằng app mặc định.
        """
        row = ttk.Frame(self.inner, padding=(6, 6, 6, 6))
        row.pack(fill="x", pady=6)

        # Thumbnail
        try:
            img = Image.open(snap_abs)
            img = ImageOps.exif_transpose(img)  # tránh xoay sai nếu có EXIF
            thumb = ImageOps.contain(img, THUMB_SIZE)
            photo = ImageTk.PhotoImage(thumb)
        except Exception as ex:
            photo = None
            thumb_err = ttk.Label(row, text=f"[Không đọc được ảnh]\n{ex}")
            thumb_err.pack(side="left", padx=(0, 12))
        else:
            self._photo_refs.append(photo)
            lbl_img = ttk.Label(row, image=photo)
            lbl_img.pack(side="left", padx=(0, 12))

        # Text note
        ts_local = event.get("ts_local", "N/A")
        persons = event.get("persons", "N/A")
        intr = event.get("roi_intrusions", "N/A")
        roi = event.get("roi", {})
        roi_text = f"ROI: x={roi.get('x','?')}, y={roi.get('y','?')}, w={roi.get('w','?')}, h={roi.get('h','?')}"

        note = (
            f"#{idx}\n"
            f"Time: {ts_local}\n"
            f"Persons: {persons} | ROI intrusions: {intr}\n"
            f"{roi_text}\n"
            f"File: {os.path.basename(snap_abs)}"
        )

        lbl_text = ttk.Label(row, text=note, justify="left")
        lbl_text.pack(side="left", fill="x", expand=True)

        # Click để mở ảnh
        def open_image(_evt=None):
            os.startfile(snap_abs)

        row.bind("<Button-1>", open_image)
        lbl_text.bind("<Button-1>", open_image)
        if photo is not None:
            # label ảnh chỉ bind nếu tạo được
            for child in row.winfo_children():
                child.bind("<Button-1>", open_image)


if __name__ == "__main__":
    app = SnapshotViewer()
    app.mainloop()