# ===========================================================================================
# スクリプト名 : resize_and_crop_app.py
#
# 概要 : 画像の縦横比維持リサイズと中央基準カットを行う GUI アプリ。
#
#        ドラッグ＆ドロップ、ファイル選択、または Ctrl+V 貼り付けで PNG/JPG/JPEG 画像
#        （およびクリップボード上の画像データ）を指定し、横幅指定または倍率（%）指定による
#        リサイズと、中央基準のカットを実行して指定フォルダへ保存する
#        （同名ファイルが存在する場合は連番を付与して上書き防止）。
#
#        対象画像：ドラッグ＆ドロップ / ファイル選択ダイアログ / Ctrl+V 貼り付け
#        リサイズ：リサイズしない / 横幅指定（px・縦横比維持） / 倍率指定（%）
#        カット方法：カットしない / 上下均等（高さ指定） / 左右均等（横幅指定） /
#                    上下左右均等（横幅・高さ指定）
#        出力先：GUI で指定したフォルダに resized.png（重複時は resized(1).png...）として保存
#        設定保存：スクリプト（または exe）と同じフォルダの config.json に出力先を記録
#
#        出力例：
#        output_dir /
#         ├─ resized.png
#         └─ resized(1).png
#
# 処理の流れ :
#   1. config.json から前回保存した出力フォルダを読み込み（初回は空欄）、GUI を起動
#   2. ドラッグ＆ドロップ、「画像ファイルを選ぶ」、または Ctrl+V で対象画像と元サイズを表示
#   3. リサイズ方法（なし / 横幅 px / 倍率 %）とカット方法（なし / 上下 / 左右 / 上下左右）を指定
#   4. 「処理を実行して保存」を押下し、出力フォルダを作成（存在しなければ）してパスを保存
#   5. リサイズ・カットを順に適用し、resized.png（重複時は (1), (2)...）として保存
#   6. 完了ダイアログを表示し、「はい」選択時に出力フォルダを開く
#
# 備考 : ドラッグ＆ドロップは tkinterdnd2 利用時に対応 / クリップボードは Pillow ImageGrab を使用 /
#        リサイズは Image.LANCZOS を使用 / カットは中央基準で算出 /
#        出力フォルダは config.json に自動保存され次回以降入力不要
#
# ===========================================================================================

import json
import os
import sys
from PIL import Image, ImageGrab
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False


SUPPORTED_EXTS = (".png", ".jpg", ".jpeg")


def get_app_base_dir() -> str:
    """スクリプトまたはexeが置かれている基準ディレクトリを返す。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def load_config(config_path: str) -> dict:
    """設定ファイル（config.json）を読み込む。"""
    if not os.path.exists(config_path):
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(config_path: str, data: dict) -> None:
    """設定ファイル（config.json）へ保存する。"""
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def get_unique_output_path(output_dir: str, filename: str) -> str:
    """同名ファイルが存在する場合は resized(1).png のように連番を返す。"""
    candidate = os.path.join(output_dir, filename)
    if not os.path.exists(candidate):
        return candidate

    stem, ext = os.path.splitext(filename)
    counter = 1
    while True:
        numbered = os.path.join(output_dir, f"{stem}({counter}){ext}")
        if not os.path.exists(numbered):
            return numbered
        counter += 1


def clean_dropped_path(raw_data: str) -> str:
    """tkinterdnd2 のドロップ文字列から先頭パスを取り出し、{} を除去する。"""
    data = raw_data.strip()
    if data.startswith("{"):
        end_idx = data.find("}")
        if end_idx != -1:
            return data[1:end_idx]
    return data.split()[0] if data else ""


class ImageResizerCropperApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("画像リサイズ・カットツール")
        self.root.geometry("540x610")

        base_dir = get_app_base_dir()
        self.config_path = os.path.join(base_dir, "config.json")
        config = load_config(self.config_path)
        saved_output_dir = str(config.get("output_dir", "") or "")

        self.output_dir_var = tk.StringVar(value=saved_output_dir)
        self.selected_image_path: str | None = None
        self.source_image: Image.Image | None = None
        self.img_size: tuple[int, int] | None = None

        self.resize_mode_var = tk.StringVar(value="0")  # 0:なし, 1:横幅指定, 2:倍率(%)指定
        self.resize_width_var = tk.StringVar()
        self.resize_scale_var = tk.StringVar()

        self.cut_mode_var = tk.StringVar(value="0")  # 0:なし, 1:上下, 2:左右, 3:上下左右
        self.cut_single_var = tk.StringVar()
        self.cut_width_var = tk.StringVar()
        self.cut_height_var = tk.StringVar()

        self._build_ui()
        self.root.bind_all("<Control-v>", self._on_ctrl_v)
        self.root.bind_all("<Control-V>", self._on_ctrl_v)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _save_current_config(self):
        current = load_config(self.config_path)
        current["output_dir"] = self.output_dir_var.get().strip()
        save_config(self.config_path, current)

    def _on_close(self):
        self._save_current_config()
        self.root.destroy()

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        select_frame = ttk.LabelFrame(self.root, text="画像選択")
        select_frame.pack(fill="x", padx=10, pady=(28, 6))

        drop_text = (
            "画像をドラッグ＆ドロップ（または Ctrl + V で貼り付け）"
            if HAS_DND
            else "※ tkinterdnd2 未導入のためD&D無効（Ctrl + V 貼り付けは利用可能）"
        )
        self.drop_canvas = tk.Canvas(
            select_frame,
            height=48,
            bg="#f7f9fc",
            highlightthickness=0,
        )
        self.drop_canvas.pack(fill="x", padx=8, pady=(6, 4))

        border_id = self.drop_canvas.create_rectangle(
            2, 2, 10, 10,
            outline="#8899aa",
            width=2,
            dash=(6, 4),
        )
        text_id = self.drop_canvas.create_text(
            10, 10,
            text=drop_text,
            fill="#333333",
        )

        def _sync_drop_canvas(event):
            w, h = event.width, event.height
            self.drop_canvas.coords(border_id, 2, 2, max(4, w - 2), max(4, h - 2))
            self.drop_canvas.coords(text_id, w // 2, h // 2)

        self.drop_canvas.bind("<Configure>", _sync_drop_canvas)

        if HAS_DND:
            self.drop_canvas.drop_target_register(DND_FILES)
            self.drop_canvas.dnd_bind("<<Drop>>", self._on_drop)

        ttk.Button(select_frame, text="画像ファイルを選ぶ", command=self._choose_image_file).pack(
            fill="x", padx=8, pady=3
        )

        self.info_var = tk.StringVar(value="対象画像: 未選択")
        ttk.Label(select_frame, textvariable=self.info_var, font=("", 9, "bold")).pack(
            anchor="w", padx=8, pady=(4, 6)
        )

        # 2. リサイズ設定
        resize_frame = ttk.LabelFrame(self.root, text="リサイズ設定（縦横比維持・任意）")
        resize_frame.pack(fill="x", **pad)

        ttk.Radiobutton(
            resize_frame,
            text="リサイズしない",
            variable=self.resize_mode_var,
            value="0",
            command=self._update_resize_inputs,
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=3)

        ttk.Radiobutton(
            resize_frame,
            text="横幅を指定してリサイズ（縦横比維持）",
            variable=self.resize_mode_var,
            value="1",
            command=self._update_resize_inputs,
        ).grid(row=1, column=0, sticky="w", padx=8, pady=3)
        self.resize_width_entry = ttk.Entry(resize_frame, textvariable=self.resize_width_var, width=10)
        self.resize_width_entry.grid(row=1, column=1, padx=(4, 2), pady=3, sticky="w")
        ttk.Label(resize_frame, text="px").grid(row=1, column=2, padx=(0, 8), pady=3, sticky="w")

        ttk.Radiobutton(
            resize_frame,
            text="倍率を指定してリサイズ",
            variable=self.resize_mode_var,
            value="2",
            command=self._update_resize_inputs,
        ).grid(row=2, column=0, sticky="w", padx=8, pady=3)
        self.resize_scale_entry = ttk.Entry(resize_frame, textvariable=self.resize_scale_var, width=10)
        self.resize_scale_entry.grid(row=2, column=1, padx=(4, 2), pady=3, sticky="w")
        ttk.Label(resize_frame, text="%（例: 50, 150）").grid(row=2, column=2, padx=(0, 8), pady=3, sticky="w")

        self._update_resize_inputs()

        # 3. カット設定（5行構成）
        cut_frame = ttk.LabelFrame(self.root, text="カット設定（中央基準・任意）")
        cut_frame.pack(fill="x", **pad)

        # 1行目: カットしない
        ttk.Radiobutton(
            cut_frame,
            text="カットしない",
            variable=self.cut_mode_var,
            value="0",
            command=self._update_cut_inputs,
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=3)

        # 2行目: 上下を均等にカット(高さ指定) / 左右を均等にカット(横幅指定)
        ttk.Radiobutton(
            cut_frame,
            text="上下を均等にカット(高さ指定)",
            variable=self.cut_mode_var,
            value="1",
            command=self._update_cut_inputs,
        ).grid(row=1, column=0, sticky="w", padx=8, pady=3)

        ttk.Radiobutton(
            cut_frame,
            text="左右を均等にカット(横幅指定)",
            variable=self.cut_mode_var,
            value="2",
            command=self._update_cut_inputs,
        ).grid(row=1, column=1, sticky="w", padx=8, pady=3)

        # 3行目: カット後サイズ
        single_row = ttk.Frame(cut_frame)
        single_row.grid(row=2, column=0, columnspan=2, sticky="w", padx=24, pady=(2, 6))
        ttk.Label(single_row, text="カット後サイズ:").pack(side="left")
        self.cut_single_entry = ttk.Entry(single_row, textvariable=self.cut_single_var, width=10)
        self.cut_single_entry.pack(side="left", padx=(4, 4))
        ttk.Label(single_row, text="px").pack(side="left")

        # 4行目: 上下左右を均等にカット（横幅・高さ指定）
        ttk.Radiobutton(
            cut_frame,
            text="上下左右を均等にカット（横幅・高さ指定）",
            variable=self.cut_mode_var,
            value="3",
            command=self._update_cut_inputs,
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 2))

        # 5行目: 横幅(px:) 高さ(px:)
        both_row = ttk.Frame(cut_frame)
        both_row.grid(row=4, column=0, columnspan=2, sticky="w", padx=24, pady=(2, 6))
        ttk.Label(both_row, text="横幅(px):").pack(side="left")
        self.cut_width_entry = ttk.Entry(both_row, textvariable=self.cut_width_var, width=10)
        self.cut_width_entry.pack(side="left", padx=(4, 14))

        ttk.Label(both_row, text="高さ(px):").pack(side="left")
        self.cut_height_entry = ttk.Entry(both_row, textvariable=self.cut_height_var, width=10)
        self.cut_height_entry.pack(side="left", padx=4)

        self._update_cut_inputs()

        # 4. 出力フォルダ
        out_frame = ttk.LabelFrame(self.root, text="出力フォルダ")
        out_frame.pack(fill="x", **pad)

        ttk.Entry(out_frame, textvariable=self.output_dir_var, width=52).pack(
            side="left", padx=(8, 4), pady=6, fill="x", expand=True
        )
        ttk.Button(out_frame, text="選択", command=self._choose_output_dir).pack(
            side="left", padx=(0, 8), pady=6
        )

        # 5. 実行ボタン（余白領域の高さの中央に配置）
        action_frame = ttk.Frame(self.root)
        action_frame.pack(fill="both", expand=True, padx=10, pady=(4, 16))

        ttk.Button(action_frame, text="処理を実行して保存", command=self._run_process).pack(
            expand=True, ipadx=16, ipady=6
        )

    def _update_resize_inputs(self):
        mode = self.resize_mode_var.get()
        self.resize_width_entry.config(state="normal" if mode == "1" else "disabled")
        self.resize_scale_entry.config(state="normal" if mode == "2" else "disabled")

    def _update_cut_inputs(self):
        mode = self.cut_mode_var.get()
        single_state = "normal" if mode in ("1", "2") else "disabled"
        both_state = "normal" if mode == "3" else "disabled"

        self.cut_single_entry.config(state=single_state)
        self.cut_width_entry.config(state=both_state)
        self.cut_height_entry.config(state=both_state)

    def _choose_output_dir(self):
        initial = self.output_dir_var.get().strip() or os.getcwd()
        path = filedialog.askdirectory(initialdir=initial)
        if path:
            self.output_dir_var.set(path)
            self._save_current_config()

    def _choose_image_file(self):
        initial = os.path.dirname(self.selected_image_path) if self.selected_image_path else os.getcwd()
        path = filedialog.askopenfilename(
            initialdir=initial,
            filetypes=[("画像ファイル", "*.png *.jpg *.jpeg")],
        )
        if path:
            self._set_target_image(path)

    def _on_drop(self, event):
        path = clean_dropped_path(event.data)
        if not path:
            return
        if not path.lower().endswith(SUPPORTED_EXTS):
            messagebox.showwarning("非対応ファイル", "PNG / JPG / JPEG 画像をドロップしてください。")
            return
        self._set_target_image(path)

    def _on_ctrl_v(self, event):
        if isinstance(event.widget, (tk.Entry, ttk.Entry)):
            return
        self._paste_from_clipboard()
        return "break"

    def _paste_from_clipboard(self):
        try:
            clip = ImageGrab.grabclipboard()
        except Exception as e:
            messagebox.showerror("貼り付けエラー", f"クリップボードを読み込めませんでした:\n{e}")
            return

        if clip is None:
            messagebox.showinfo("クリップボードに画像なし", "クリップボードに画像または画像ファイルがありません。")
            return

        if isinstance(clip, Image.Image):
            img_copy = clip.copy()
            w, h = img_copy.size
            self.selected_image_path = None
            self.source_image = img_copy
            self.img_size = (w, h)
            self.info_var.set(f"対象画像: クリップボード画像  （サイズ: {w} × {h}）")
            return

        if isinstance(clip, list):
            for p in clip:
                if isinstance(p, str) and p.lower().endswith(SUPPORTED_EXTS) and os.path.exists(p):
                    self._set_target_image(p)
                    return

        messagebox.showwarning("非対応データ", "PNG / JPG / JPEG 画像をコピーしてから貼り付けてください。")

    def _set_target_image(self, path: str):
        try:
            with Image.open(path) as img:
                img_copy = img.copy()
            w, h = img_copy.size
            self.selected_image_path = path
            self.source_image = img_copy
            self.img_size = (w, h)
            self.info_var.set(f"対象画像: {os.path.basename(path)}  （サイズ: {w} × {h}）")
        except Exception as e:
            messagebox.showerror("読み込みエラー", f"画像を読み込めませんでした:\n{e}")

    def _run_process(self):
        if self.source_image is None:
            messagebox.showwarning("画像未選択", "処理対象の画像を選択、ドロップ、または貼り付けしてください。")
            return

        if self.selected_image_path and not os.path.exists(self.selected_image_path):
            messagebox.showwarning("ファイルが見つかりません", "選択された画像ファイルが存在しません。")
            return

        raw_out_dir = self.output_dir_var.get().strip()
        if not raw_out_dir:
            messagebox.showwarning("出力フォルダ未指定", "出力フォルダを指定してください。")
            return

        out_dir = os.path.abspath(os.path.normpath(raw_out_dir))
        os.makedirs(out_dir, exist_ok=True)
        self.output_dir_var.set(out_dir)
        self._save_current_config()

        try:
            img = self.source_image.copy()
            width, height = img.size

            # リサイズ
            resize_mode = self.resize_mode_var.get()
            if resize_mode == "1":
                new_width = int(self.resize_width_var.get().strip())
                if new_width <= 0:
                    raise ValueError("横幅は1以上の整数を指定してください。")
                scale = new_width / width
                new_height = max(1, int(height * scale))
                img = img.resize((new_width, new_height), Image.LANCZOS)
                width, height = img.size
            elif resize_mode == "2":
                percent = float(self.resize_scale_var.get().strip())
                if percent <= 0:
                    raise ValueError("倍率は0より大きい数値を指定してください。")
                scale = percent / 100.0
                new_width = max(1, int(width * scale))
                new_height = max(1, int(height * scale))
                img = img.resize((new_width, new_height), Image.LANCZOS)
                width, height = img.size

            # カット
            mode = self.cut_mode_var.get()
            if mode in ("1", "2"):
                cut_val = int(self.cut_single_var.get().strip())
                if cut_val <= 0:
                    raise ValueError("カット後サイズは1以上の整数を指定してください。")

                if mode == "1":
                    top = (height - cut_val) / 2
                    bottom = (height + cut_val) / 2
                    img = img.crop((0, top, width, bottom))
                elif mode == "2":
                    left = (width - cut_val) / 2
                    right = (width + cut_val) / 2
                    img = img.crop((left, 0, right, height))

            elif mode == "3":
                target_width = int(self.cut_width_var.get().strip())
                target_height = int(self.cut_height_var.get().strip())
                if target_width <= 0 or target_height <= 0:
                    raise ValueError("横幅・高さは1以上の整数を指定してください。")
                left = (width - target_width) / 2
                top = (height - target_height) / 2
                right = (width + target_width) / 2
                bottom = (height + target_height) / 2
                img = img.crop((left, top, right, bottom))

            output_path = get_unique_output_path(out_dir, "resized.png")
            img.save(output_path)
            saved_name = os.path.basename(output_path)
            source_label = (
                os.path.basename(self.selected_image_path)
                if self.selected_image_path
                else "クリップボード画像"
            )

            open_folder = messagebox.askyesno(
                "完了",
                f"「{source_label}」を\n「{saved_name}」として保存しました。\n\n出力フォルダを開きますか？\n({out_dir})",
            )
            if open_folder and sys.platform.startswith("win"):
                os.startfile(out_dir)

        except ValueError as e:
            messagebox.showerror("入力エラー", f"数値を正しく入力してください:\n{e}")
        except Exception as e:
            messagebox.showerror("処理エラー", f"処理中にエラーが発生しました:\n{e}")


def main():
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    ImageResizerCropperApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
