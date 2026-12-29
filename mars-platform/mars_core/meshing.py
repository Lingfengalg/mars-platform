"""点集窄带与正交轮廓共用的 Surface Nets。输入必须有外部正值保护带。"""

import numpy as np

def _untangle(field):
    """避免四个面共用一条棱。仅让极小的、对角接触的弱占据退出窄带，不跨孔补面。"""
    f = field.copy()
    # 精确穿过格点会让相邻单元的质心重合；统一给内外两侧留微小裕度。
    f[np.abs(f) < 0.002] = np.where(f[np.abs(f) < 0.002] < 0, -0.002, 0.002)
    for _ in range(16):
        changed = False
        for axis in range(3):
            grid = np.moveaxis(f, axis, 0)
            a, b = grid[:, :-1, :-1] < 0, grid[:, 1:, :-1] < 0
            c, d = grid[:, 1:, 1:] < 0, grid[:, :-1, 1:] < 0
            ijk = np.argwhere((a == c) & (b == d) & (a != b))
            if len(ijk):
                cells = ijk[:, None, :] + np.array([(0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)])
                vals = grid[tuple(cells.transpose(2, 0, 1))]
                weakest = np.where(vals < 0, vals, -np.inf).argmax(axis=1)
                idx = cells[np.arange(len(ijk)), weakest]
                grid[tuple(idx.T)] = 0.08
                changed = True
        if not changed:
            break
    return f


def surface_net(field: np.ndarray):
    """每个跨越等值面的网格单元取一个顶点；每条穿面棱关联四个单元，按朝外方向连接。"""
    field = _untangle(field)
    shape = np.asarray(field.shape) - 1
    sums = np.zeros((*shape, 3), dtype=np.float64)
    counts = np.zeros(shape, dtype=np.uint8)
    crossed = []
    unit = np.eye(3, dtype=np.int32)
    for axis in range(3):
        e, u, v = unit[[axis, (axis + 1) % 3, (axis + 2) % 3]]
        a = np.moveaxis(field, axis, 0)
        inside = a < 0
        mask = np.moveaxis(inside[:-1] != inside[1:], 0, axis)
        start = np.argwhere(mask)
        left = field[tuple(start.T)]
        right = field[tuple((start + e).T)]
        pt = start + (left / (left - right))[:, None] * e
        cells = [start - u - v, start - v, start, start - u]
        for cell in cells:
            idx = tuple(cell.T)
            sums[idx] += pt
            counts[idx] += 1
        crossed.append((cells, left < 0))
    active = counts > 0
    ids = np.zeros(shape, dtype=np.int32)
    ids[active] = np.arange(active.sum())
    vertices = sums[active] / counts[active, None]
    chunks = []
    for cells, outward in crossed:
        quads = np.stack([ids[tuple(c.T)] for c in cells], axis=1)
        quads[~outward] = quads[~outward, ::-1]
        chunks.extend([quads[:, (0, 1, 2)], quads[:, (0, 2, 3)]])
    return vertices, np.concatenate(chunks)
