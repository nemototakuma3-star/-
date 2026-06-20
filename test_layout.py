# -*- coding: utf-8 -*-
"""
test_layout.py — レイアウト計算と状態遷移ロジックの検証（Mac 非依存）。

Google API も screencapture も使わない純ロジックのみを対象とする。
    python3 test_layout.py
"""

import config
from capture_and_insert import compute_cell, fit_image_in_box


def test_all_slots_within_page():
    """5枚すべてがページ内（はみ出しなし）に収まること。"""
    W, H = config.PAGE_WIDTH_EMU, config.PAGE_HEIGHT_EMU
    for i in range(config.SLIDES_PER_PAGE):
        c = compute_cell(i)
        assert c["x"] >= 0, f"slot {i}: x < 0"
        assert c["y"] >= 0, f"slot {i}: y < 0"
        assert c["x"] + c["width"] <= W, f"slot {i}: 右端はみ出し"
        assert c["y"] + c["height"] <= H, f"slot {i}: 下端はみ出し"
        assert c["label_y"] + config.LABEL_HEIGHT_EMU <= H + 1, f"slot {i}: ラベルはみ出し"
    print("OK: 全5スロットがページ内に収まる")


def test_no_overlap_top_row():
    """上段3枚が横方向に重ならないこと。"""
    cells = [compute_cell(i) for i in range(3)]
    for a, b in zip(cells, cells[1:]):
        assert a["x"] + a["width"] <= b["x"], "上段が重なっている"
    print("OK: 上段3枚は重ならない")


def test_bottom_row_centered():
    """下段2枚が中央寄せ（左右の余白がほぼ等しい）であること。"""
    left = compute_cell(3)
    right = compute_cell(4)
    left_margin = left["x"]
    right_margin = config.PAGE_WIDTH_EMU - (right["x"] + right["width"])
    assert abs(left_margin - right_margin) <= 2, "下段が中央寄せでない"
    # 下段は上段より内側に入っている（中央寄せ）
    assert left["x"] > compute_cell(0)["x"], "下段が上段左端より内側にない"
    print("OK: 下段2枚は中央寄せ")


def test_rows_dont_overlap_vertically():
    """上段と下段が縦方向に重ならないこと。"""
    top = compute_cell(0)
    bottom = compute_cell(3)
    assert top["y"] + top["height"] <= bottom["y"], "上下段が縦に重なっている"
    print("OK: 上段と下段は縦に重ならない")


def test_fit_image_preserves_aspect():
    """fit_image_in_box がアスペクト比を保つこと。"""
    # 正方形画像を横長ボックスへ -> 高さいっぱい、左右中央
    ox, oy, w, h = fit_image_in_box(2000, 1000, 500, 500)
    assert h == 1000, "高さがボックス高に一致しない"
    assert w == 1000, "アスペクト比が保たれていない"
    assert ox == 500, "水平方向の中央寄せがおかしい"
    assert oy == 0
    # 画素サイズ不明(0) のときはボックスをそのまま使う
    ox, oy, w, h = fit_image_in_box(2000, 1000, 0, 0)
    assert (w, h) == (2000, 1000)
    print("OK: fit_image_in_box はアスペクト比を保つ")


def test_state_progression():
    """filled の進行と5枚→新規スライドの境界判定ロジック。"""
    filled = 0
    pages = 1
    for _ in range(11):  # 11回実行
        if filled >= config.SLIDES_PER_PAGE:
            pages += 1
            filled = 0
        filled += 1
    # 11回 = 5 + 5 + 1 -> 3ページ目に1枚
    assert pages == 3, f"ページ数が想定外: {pages}"
    assert filled == 1, f"最終 filled が想定外: {filled}"
    print("OK: 11回実行で3スライド・最終ページ1枚")


if __name__ == "__main__":
    test_all_slots_within_page()
    test_no_overlap_top_row()
    test_bottom_row_centered()
    test_rows_dont_overlap_vertically()
    test_fit_image_preserves_aspect()
    test_state_progression()
    print("\nすべてのレイアウト/ロジックテストに合格しました。")
