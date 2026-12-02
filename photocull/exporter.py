"""导出筛选结果清单为 CSV。"""
from __future__ import annotations

import csv
from pathlib import Path


def export_csv(rows, path):
    """rows: list[dict]，键为列名。写到 path（UTF-8-BOM，Excel 友好）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if rows:
        fields = list(rows[0].keys())
    else:
        fields = []
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return str(path)
