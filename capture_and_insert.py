#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
capture_and_insert.py

moomoo 証券アプリのアドバンテスト(6857)「注文・約定分析」円グラフを
1クリックでキャプチャし、Google スライドの1枚に最大5枚（5営業日分）
自動配置するツール。

使い方:
    python3 capture_and_insert.py              # 通常実行（キャプチャ→貼付）
    python3 capture_and_insert.py --calibrate  # キャプチャ範囲を対話選択して保存
    python3 capture_and_insert.py --auth        # 認証だけ済ませる（token.json 生成）
    python3 capture_and_insert.py --dry-run     # キャプチャのみ。アップロード/貼付しない

macOS 専用（screencapture コマンドを使用）。
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

import config

# Google API 系は実行時にだけ import する（--calibrate / --dry-run は不要なため）。


# ===========================================================================
# 基本ユーティリティ
# ===========================================================================
def _abs(path):
    """config 内の相対パスをスクリプトのある場所基準の絶対パスに直す。"""
    if os.path.isabs(path):
        return path
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, path)


def log(msg):
    print(f"[capture] {msg}")


def die(msg, code=1):
    print(f"[capture][ERROR] {msg}", file=sys.stderr)
    sys.exit(code)


# ===========================================================================
# 状態管理（state.json）
# ===========================================================================
def load_state():
    """
    state.json を読み込む。無ければ初期状態を返す。
    構造:
        {
            "presentation_id": "...",   # 現在使用中のプレゼンID
            "current_slide_id": "...",  # 現在貼り付け中のスライドのID
            "filled": 0,                # 現在のスライドに貼った枚数 (0..SLIDES_PER_PAGE)
            "uploaded": [               # アップロード済みファイルの履歴（自動削除用）
                {"file_id": "...", "date": "2026-06-20"}
            ]
        }
    """
    path = _abs(config.STATE_FILE)
    if not os.path.exists(path):
        return {
            "presentation_id": "",
            "current_slide_id": "",
            "filled": 0,
            "uploaded": [],
        }
    with open(path, "r", encoding="utf-8") as f:
        state = json.load(f)
    # 後方互換: 欠けているキーを補う
    state.setdefault("presentation_id", "")
    state.setdefault("current_slide_id", "")
    state.setdefault("filled", 0)
    state.setdefault("uploaded", [])
    return state


def save_state(state):
    path = _abs(config.STATE_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    log(f"state.json を更新しました (filled={state['filled']})")


# ===========================================================================
# レイアウト計算（1スライドに最大5枚: 上段3 + 下段2 中央寄せ）
# ===========================================================================
def compute_cell(slot_index):
    """
    slot_index (0..4) に対する「セル（画像＋ラベルを収める枠）」の
    左上座標とサイズを EMU で返す。
    返り値: dict(x, y, width, height, image_height, label_y)
        width        : セル幅
        height       : セル全高（画像 + ラベル）
        image_height : 画像に使える高さ（ラベル分を除く）
        label_y      : 日付ラベルの上端 y
    """
    W = config.PAGE_WIDTH_EMU
    H = config.PAGE_HEIGHT_EMU
    mx = config.MARGIN_X_EMU
    mt = config.MARGIN_TOP_EMU
    mb = config.MARGIN_BOTTOM_EMU
    gx = config.GAP_X_EMU
    gy = config.GAP_Y_EMU
    label_h = config.LABEL_HEIGHT_EMU

    # 2行分の高さ
    row_h = (H - mt - mb - gy) // 2
    image_h = row_h - label_h

    # セル幅は上段3枚を基準に決める（下段も同じ幅で中央寄せ）
    avail_w = W - 2 * mx - 2 * gx
    cell_w = avail_w // 3

    if slot_index < 3:
        # 上段 3 枚
        col = slot_index
        x = mx + col * (cell_w + gx)
        y = mt
    else:
        # 下段 2 枚（中央寄せ）
        col = slot_index - 3
        total_w = 2 * cell_w + gx
        start_x = (W - total_w) // 2
        x = start_x + col * (cell_w + gx)
        y = mt + row_h + gy

    return {
        "x": x,
        "y": y,
        "width": cell_w,
        "height": row_h,
        "image_height": image_h,
        "label_y": y + image_h,
    }


def fit_image_in_box(box_w, box_h, img_w, img_h):
    """
    画像をボックス内にアスペクト比を保って収め、中央寄せした
    実際の (x_offset, y_offset, width, height) を EMU で返す。
    img_w/img_h は実画素サイズ。0 以下なら box をそのまま使う。
    """
    if img_w <= 0 or img_h <= 0:
        return 0, 0, box_w, box_h
    scale = min(box_w / img_w, box_h / img_h)
    w = int(img_w * scale)
    h = int(img_h * scale)
    x_off = (box_w - w) // 2
    y_off = (box_h - h) // 2
    return x_off, y_off, w, h


# ===========================================================================
# キャプチャ（macOS screencapture）
# ===========================================================================
def ensure_macos():
    if sys.platform != "darwin":
        die("このツールは macOS 専用です（screencapture コマンドが必要）。")


def capture_region(out_path):
    """
    config.CAPTURE_REGION の固定座標で画面をキャプチャして out_path に保存。
    """
    ensure_macos()
    r = config.CAPTURE_REGION
    region = f"{r['x']},{r['y']},{r['width']},{r['height']}"
    # -x: 効果音なし, -R: 矩形指定
    cmd = ["screencapture", "-x", "-R", region, out_path]
    log(f"キャプチャ実行: {region}")
    subprocess.run(cmd, check=True)
    if not os.path.exists(out_path):
        die("キャプチャに失敗しました（ファイルが生成されませんでした）。")


def trim_whitespace(path):
    """
    Pillow で周囲の余白（背景色）をトリミングする。失敗しても致命的でない。
    返り値: (width, height) トリミング後の画素サイズ。
    """
    try:
        from PIL import Image, ImageChops
    except ImportError:
        log("Pillow 未インストールのためトリミングをスキップします。")
        return None

    img = Image.open(path).convert("RGB")
    # 左上 1px の色を背景色とみなし、その差分から bbox を求める
    bg = Image.new("RGB", img.size, img.getpixel((0, 0)))
    diff = ImageChops.difference(img, bg)
    bbox = diff.getbbox()
    if bbox:
        img = img.crop(bbox)
        img.save(path)
        log(f"トリミング完了: {img.size[0]}x{img.size[1]}")
    return img.size


def do_calibrate():
    """
    screencapture -i で対話的に範囲を選択させ、その座標を config.py に保存する。

    screencapture -i は選択範囲の座標を返さない仕様のため、撮影した画像の
    ピクセルサイズから width/height を算出し（Retina 換算込み）、左上座標
    (x, y) だけはプロンプトで入力してもらう半自動方式とする。
    """
    ensure_macos()
    log("円グラフ部分をドラッグで選択してください（Esc でキャンセル）。")

    tmp = _abs(os.path.join(config.CAPTURE_DIR, "_calibrate.png"))
    os.makedirs(os.path.dirname(tmp), exist_ok=True)

    # -i 対話選択。撮影された画像のピクセルサイズから width/height を得る。
    subprocess.run(["screencapture", "-i", "-x", tmp], check=True)
    if not os.path.exists(tmp):
        die("キャリブレーションがキャンセルされました。")

    try:
        from PIL import Image
        with Image.open(tmp) as im:
            px_w, px_h = im.size
    except ImportError:
        die("Pillow が必要です: pip install Pillow")

    # Retina 環境では画像ピクセルが論理ポイントの2倍になることがある。
    # 論理ポイント = ピクセル / backingScaleFactor。簡易に係数を取得。
    scale = _backing_scale_factor()
    pt_w = int(round(px_w / scale))
    pt_h = int(round(px_h / scale))

    log(f"選択範囲のサイズ: {pt_w} x {pt_h} ポイント（scale={scale}）")
    log("左上座標は手動入力してください（screencapture -i は座標を返さないため）。")
    try:
        x = int(input("  左上 X 座標 (ポイント): ").strip())
        y = int(input("  左上 Y 座標 (ポイント): ").strip())
    except (ValueError, EOFError):
        die("座標の入力が不正です。")

    _write_capture_region(x, y, pt_w, pt_h)
    log("config.py の CAPTURE_REGION を更新しました。")
    log(f"  -> x={x}, y={y}, width={pt_w}, height={pt_h}")


def _backing_scale_factor():
    """
    キャプチャ画像のピクセル/論理ポイント比。
    Retina ディスプレイでは screencapture の出力が論理ポイントの2倍に
    なるため、選択範囲サイズの換算に使う。
    環境変数 CAPTURE_SCALE で上書き可能（非 Retina は 1）。
    """
    try:
        return float(os.environ.get("CAPTURE_SCALE", "2.0"))
    except ValueError:
        return 2.0


def _write_capture_region(x, y, w, h):
    """config.py の CAPTURE_REGION ブロックを書き換える。"""
    path = _abs("config.py")
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    new_block = (
        "CAPTURE_REGION = {\n"
        f'    "x": {x},\n'
        f'    "y": {y},\n'
        f'    "width": {w},\n'
        f'    "height": {h},\n'
        "}"
    )
    pattern = r"CAPTURE_REGION\s*=\s*\{[^}]*\}"
    new_src, n = re.subn(pattern, new_block, src, count=1, flags=re.DOTALL)
    if n == 0:
        die("config.py 内に CAPTURE_REGION が見つかりませんでした。")
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_src)


# ===========================================================================
# Google 認証
# ===========================================================================
def get_services():
    """
    OAuth 認証し、(slides_service, drive_service) を返す。
    token.json があれば再利用、無ければブラウザ認証。
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    token_path = _abs(config.TOKEN_FILE)
    creds_path = _abs(config.CREDENTIALS_FILE)

    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, config.SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            log("トークンを更新します。")
            creds.refresh(Request())
        else:
            if not os.path.exists(creds_path):
                die(
                    f"{config.CREDENTIALS_FILE} がありません。"
                    " Google Cloud Console で OAuth クライアント(デスクトップ)を作成し、"
                    " ダウンロードしたファイルをこの名前で置いてください。"
                )
            flow = InstalledAppFlow.from_client_secrets_file(creds_path, config.SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_path, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        log("token.json を保存しました。")

    slides = build("slides", "v1", credentials=creds)
    drive = build("drive", "v3", credentials=creds)
    return slides, drive


# ===========================================================================
# Drive アップロード / 共有 / 自動削除
# ===========================================================================
def upload_image(drive, local_path):
    """
    画像を Drive にアップロードし「リンクを知っている全員が閲覧可」に設定。
    返り値: (file_id, public_url)
    """
    from googleapiclient.http import MediaFileUpload

    file_metadata = {"name": os.path.basename(local_path)}
    if config.DRIVE_FOLDER_ID:
        file_metadata["parents"] = [config.DRIVE_FOLDER_ID]

    media = MediaFileUpload(local_path, mimetype="image/png", resumable=False)
    f = (
        drive.files()
        .create(body=file_metadata, media_body=media, fields="id")
        .execute()
    )
    file_id = f["id"]

    # リンクを知っている人のみ閲覧可
    drive.permissions().create(
        fileId=file_id,
        body={"type": "anyone", "role": "reader"},
    ).execute()

    # Slides API から参照できる直リンク
    public_url = f"https://drive.google.com/uc?export=view&id={file_id}"
    log(f"Drive アップロード完了: {file_id}")
    return file_id, public_url


def cleanup_old_uploads(drive, state):
    """AUTO_DELETE_DAYS より前の画像を Drive から削除する（任意機能）。"""
    days = getattr(config, "AUTO_DELETE_DAYS", 0)
    if not days:
        return
    cutoff = datetime.date.today() - datetime.timedelta(days=days)
    keep = []
    for item in state.get("uploaded", []):
        try:
            d = datetime.date.fromisoformat(item["date"])
        except (ValueError, KeyError):
            keep.append(item)
            continue
        if d < cutoff:
            try:
                drive.files().delete(fileId=item["file_id"]).execute()
                log(f"自動削除: {item['file_id']} ({item['date']})")
            except Exception as e:  # 既に消えている等は無視
                log(f"自動削除に失敗（無視）: {item['file_id']} ({e})")
        else:
            keep.append(item)
    state["uploaded"] = keep


# ===========================================================================
# Slides 操作
# ===========================================================================
def get_page_size(slides, presentation_id):
    """プレゼンのページサイズ(EMU)を返す。取得できなければ config 既定値。"""
    pres = slides.presentations().get(presentationId=presentation_id).execute()
    size = pres.get("pageSize", {})
    w = size.get("width", {}).get("magnitude")
    h = size.get("height", {}).get("magnitude")
    if w and h:
        return int(w), int(h)
    return config.PAGE_WIDTH_EMU, config.PAGE_HEIGHT_EMU


def create_presentation(slides):
    """新規プレゼンを作成し presentation_id を返す。"""
    body = {"title": config.PRESENTATION_TITLE}
    pres = slides.presentations().create(body=body).execute()
    pid = pres["presentationId"]
    log(f"プレゼンを新規作成しました: {pid}")
    return pid


def get_first_slide_id(slides, presentation_id):
    pres = slides.presentations().get(presentationId=presentation_id).execute()
    return pres["slides"][0]["objectId"]


def add_blank_slide(slides, presentation_id):
    """空白スライドを末尾に追加し、その objectId を返す。"""
    import uuid

    slide_id = "slide_" + uuid.uuid4().hex[:12]
    requests = [
        {
            "createSlide": {
                "objectId": slide_id,
                "slideLayoutReference": {"predefinedLayout": "BLANK"},
            }
        }
    ]
    slides.presentations().batchUpdate(
        presentationId=presentation_id, body={"requests": requests}
    ).execute()
    log(f"新規スライドを追加しました: {slide_id}")
    return slide_id


def insert_image_to_slot(slides, presentation_id, slide_id, slot_index,
                          image_url, date_str, page_w, page_h, img_px):
    """
    slot_index の位置に画像を貼り、その下に日付ラベルを追加する。
    page_w/page_h: 実際のページサイズ(EMU)。img_px: (w,h) 画素サイズ or None。
    """
    import uuid

    # 実ページサイズに合わせてセルをスケール（config は16:9基準のため）
    sx = page_w / config.PAGE_WIDTH_EMU
    sy = page_h / config.PAGE_HEIGHT_EMU

    cell = compute_cell(slot_index)
    box_x = int(cell["x"] * sx)
    box_y = int(cell["y"] * sy)
    box_w = int(cell["width"] * sx)
    box_h = int(cell["image_height"] * sy)
    label_y = int(cell["label_y"] * sy)
    label_h = int(config.LABEL_HEIGHT_EMU * sy)

    img_w_px, img_h_px = (img_px if img_px else (0, 0))
    off_x, off_y, draw_w, draw_h = fit_image_in_box(box_w, box_h, img_w_px, img_h_px)

    image_id = "img_" + uuid.uuid4().hex[:12]
    text_id = "txt_" + uuid.uuid4().hex[:12]

    requests = [
        {
            "createImage": {
                "objectId": image_id,
                "url": image_url,
                "elementProperties": {
                    "pageObjectId": slide_id,
                    "size": {
                        "width": {"magnitude": draw_w, "unit": "EMU"},
                        "height": {"magnitude": draw_h, "unit": "EMU"},
                    },
                    "transform": {
                        "scaleX": 1, "scaleY": 1,
                        "translateX": box_x + off_x,
                        "translateY": box_y + off_y,
                        "unit": "EMU",
                    },
                },
            }
        },
        {
            "createShape": {
                "objectId": text_id,
                "shapeType": "TEXT_BOX",
                "elementProperties": {
                    "pageObjectId": slide_id,
                    "size": {
                        "width": {"magnitude": box_w, "unit": "EMU"},
                        "height": {"magnitude": label_h, "unit": "EMU"},
                    },
                    "transform": {
                        "scaleX": 1, "scaleY": 1,
                        "translateX": box_x,
                        "translateY": label_y,
                        "unit": "EMU",
                    },
                },
            }
        },
        {"insertText": {"objectId": text_id, "text": date_str}},
        {
            "updateTextStyle": {
                "objectId": text_id,
                "style": {
                    "fontSize": {
                        "magnitude": config.DATE_LABEL_FONT_SIZE_PT,
                        "unit": "PT",
                    }
                },
                "fields": "fontSize",
                "textRange": {"type": "ALL"},
            }
        },
        {
            "updateParagraphStyle": {
                "objectId": text_id,
                "style": {"alignment": "CENTER"},
                "fields": "alignment",
                "textRange": {"type": "ALL"},
            }
        },
    ]

    slides.presentations().batchUpdate(
        presentationId=presentation_id, body={"requests": requests}
    ).execute()
    log(f"スロット {slot_index} に画像と日付ラベル({date_str})を配置しました。")


# ===========================================================================
# メイン処理
# ===========================================================================
def run(dry_run=False):
    today = datetime.date.today()
    date_label = today.strftime(config.DATE_LABEL_FORMAT)

    # --- キャプチャ ---
    capture_dir = _abs(config.CAPTURE_DIR)
    os.makedirs(capture_dir, exist_ok=True)
    out_path = os.path.join(capture_dir, f"chart_{today.isoformat()}.png")

    capture_region(out_path)
    img_px = trim_whitespace(out_path)

    if dry_run:
        log(f"--dry-run: キャプチャのみ完了 -> {out_path}")
        return

    # --- 認証 ---
    slides, drive = get_services()

    # --- 状態読込 ---
    state = load_state()

    # --- プレゼンID 決定（両対応: 既存 config 優先、無ければ state、無ければ新規）---
    presentation_id = config.PRESENTATION_ID or state.get("presentation_id") or ""
    if not presentation_id:
        presentation_id = create_presentation(slides)
        state["presentation_id"] = presentation_id
        state["current_slide_id"] = get_first_slide_id(slides, presentation_id)
        state["filled"] = 0
    else:
        state["presentation_id"] = presentation_id

    # --- 自動削除（任意機能） ---
    cleanup_old_uploads(drive, state)

    # --- 現在のスライドが満杯なら新規スライド ---
    if state["filled"] >= config.SLIDES_PER_PAGE:
        state["current_slide_id"] = add_blank_slide(slides, presentation_id)
        state["filled"] = 0

    if not state.get("current_slide_id"):
        # config で既存IDを指定したが state が空の場合: 先頭スライドを使う
        state["current_slide_id"] = get_first_slide_id(slides, presentation_id)

    slot_index = state["filled"]

    # --- アップロード ---
    file_id, public_url = upload_image(drive, out_path)
    state.setdefault("uploaded", []).append(
        {"file_id": file_id, "date": today.isoformat()}
    )

    # --- ページサイズ取得 & 挿入 ---
    page_w, page_h = get_page_size(slides, presentation_id)
    insert_image_to_slot(
        slides, presentation_id, state["current_slide_id"],
        slot_index, public_url, date_label, page_w, page_h, img_px,
    )

    # --- 状態更新 ---
    state["filled"] += 1
    save_state(state)

    log("完了しました。")
    log(f"  プレゼン: https://docs.google.com/presentation/d/{presentation_id}/edit")


def main():
    parser = argparse.ArgumentParser(description="moomoo 円グラフ自動キャプチャ→Slides 集約")
    parser.add_argument("--calibrate", action="store_true",
                        help="キャプチャ範囲を対話選択して config.py に保存")
    parser.add_argument("--auth", action="store_true",
                        help="認証だけ実行して token.json を生成")
    parser.add_argument("--dry-run", action="store_true",
                        help="キャプチャのみ。アップロード/貼付は行わない")
    args = parser.parse_args()

    if args.calibrate:
        do_calibrate()
        return
    if args.auth:
        get_services()
        log("認証が完了しました（token.json）。")
        return

    run(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
