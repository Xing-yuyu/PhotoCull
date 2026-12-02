"""连拍分组：按拍摄时间间隔把连续照片归为一组。"""
from __future__ import annotations


def group_bursts(seq, gap_seconds=2.0):
    """seq: 按时间排序的 [(index, epoch_seconds|None), ...]。

    返回 (groups, group_of)：
    - groups: 每个组的 index 列表（连续时间间隔 < gap 的归一组）
    - group_of: {index: group_id}
    """
    groups: list[list[int]] = []
    group_of: dict[int, int] = {}
    cur: list[int] = []
    last_t = None
    for idx, t in seq:
        if t is None:
            # 无时间戳：单独成组
            if cur:
                groups.append(cur)
                for i in cur:
                    group_of[i] = len(groups) - 1
                cur = []
            groups.append([idx])
            group_of[idx] = len(groups) - 1
            last_t = None
            continue
        if last_t is not None and (t - last_t) >= gap_seconds:
            if cur:
                groups.append(cur)
                for i in cur:
                    group_of[i] = len(groups) - 1
                cur = []
        cur.append(idx)
        last_t = t
    if cur:
        groups.append(cur)
        for i in cur:
            group_of[i] = len(groups) - 1
    return groups, group_of
