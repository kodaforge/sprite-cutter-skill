#!/usr/bin/env python3
"""
Extract sprites from a chroma-keyed sheet (single solid color background).

Pipeline:
  1. Auto-detect background color from corners.
  2. Pick a per-channel discriminator that maximally separates fg from bg.
  3. Compute alpha + color decontamination so AA edges have no key-color tint.
  4. Connected-component label, filter, group into rows, save with tight crop.

Usage:
  python extract.py <input.png> [--out DIR] [--key auto|magenta|green|cyan|blue|yellow|red]
                    [--lo N] [--hi N] [--mask-thresh F] [--min-pixels N] [--pad N]

Defaults work for AI-generated UI sheets on saturated single-color backgrounds.
Tune --lo down (toward 0 or negative) if you see colored fringes.
Tune --mask-thresh up (toward 0.7) if neighboring sprites get bridged.
"""
from __future__ import annotations
import argparse, json, math, os, shutil, sys
from PIL import Image
import numpy as np

try:
    from scipy import ndimage
except ImportError:
    print("scipy not found. Install with: pip3 install scipy", file=sys.stderr)
    sys.exit(2)


# --- Step 1: detect background color from corners --------------------------

def detect_bg(img: np.ndarray) -> np.ndarray:
    """Median of corner patches. Robust to occasional pixel noise."""
    H, W, _ = img.shape
    s = max(4, min(H, W) // 100)
    corners = np.concatenate([
        img[:s, :s].reshape(-1, 3),
        img[:s, -s:].reshape(-1, 3),
        img[-s:, :s].reshape(-1, 3),
        img[-s:, -s:].reshape(-1, 3),
    ])
    return np.median(corners, axis=0)


# --- Step 2: choose discriminator function --------------------------------
#
# For any saturated key color, we want a scalar m where m is HIGH for the
# background and LOW for foreground colors. Channel-specific discriminators
# (e.g. min(R,B)-G for magenta) give much better separation than a generic
# vector projection — saturated red on magenta would only score 0.4×
# under a dot-product, but scores ~0 under min(R,B)-G.

def pick_discriminator(bg: np.ndarray, override: str | None = None):
    """Return a function img(H,W,3) -> m(H,W) where bg pixels score high."""
    presets = {
        'magenta': (lambda im: np.minimum(im[..., 0], im[..., 2]) - im[..., 1], 'min(R,B)-G'),
        'green':   (lambda im: im[..., 1] - np.maximum(im[..., 0], im[..., 2]), 'G-max(R,B)'),
        'cyan':    (lambda im: np.minimum(im[..., 1], im[..., 2]) - im[..., 0], 'min(G,B)-R'),
        'blue':    (lambda im: im[..., 2] - np.maximum(im[..., 0], im[..., 1]), 'B-max(R,G)'),
        'yellow':  (lambda im: np.minimum(im[..., 0], im[..., 1]) - im[..., 2], 'min(R,G)-B'),
        'red':     (lambda im: im[..., 0] - np.maximum(im[..., 1], im[..., 2]), 'R-max(G,B)'),
    }
    if override and override != 'auto':
        if override not in presets:
            raise ValueError(f"unknown --key {override}; choose from {list(presets)}")
        f, name = presets[override]
        return f, name, override

    R, G, B = bg
    mean = (R + G + B) / 3.0
    THRESH = 30.0
    high = [i for i, v in enumerate([R, G, B]) if v > mean + THRESH]
    low = [i for i, v in enumerate([R, G, B]) if v < mean - THRESH]

    # Match against known key color patterns.
    sig = (tuple(sorted(high)), tuple(sorted(low)))
    table = {
        ((0, 2), (1,)): 'magenta',
        ((1,), (0, 2)): 'green',
        ((1, 2), (0,)): 'cyan',
        ((2,), (0, 1)): 'blue',
        ((0, 1), (2,)): 'yellow',
        ((0,), (1, 2)): 'red',
    }
    key = table.get(sig)
    if key is None:
        raise ValueError(f'Background {tuple(bg)} is not a saturated key. Use the UI connected-key/matting workflow.')
    f, name = presets[key]
    return f, name, key


# --- Step 3: alpha + color decontamination --------------------------------

def keyed_rgba(img_f: np.ndarray, bg: np.ndarray, disc, lo: float, hi: float):
    if not np.isfinite([lo, hi]).all() or hi <= lo:
        raise ValueError('key thresholds require finite hi > lo')
    m = disc(img_f).astype(np.float32)
    alpha = np.clip((hi - m) / (hi - lo), 0.0, 1.0)
    a3 = alpha[..., None]
    safe = np.where(a3 < 0.02, 1.0, a3)
    fg = np.clip((img_f - (1 - a3) * bg) / safe, 0, 255)
    rgba = np.concatenate([fg, alpha[..., None] * 255], axis=-1).astype(np.uint8)
    return rgba, alpha


# --- Step 4: connected components + grouping ------------------------------

def find_components(alpha: np.ndarray, mask_thresh: float, min_pixels: int):
    labels, n = ndimage.label((alpha > mask_thresh).astype(np.uint8))
    comps = []
    for i in range(1, n + 1):
        ys, xs = np.where(labels == i)
        if len(ys) < min_pixels:
            continue
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        if (y1 - y0) < 12 or (x1 - x0) < 12:
            continue
        comps.append({'id': i, 'y0': y0, 'y1': y1, 'x0': x0, 'x1': x1})
    return labels, comps


def group_rows(comps):
    """Cluster components into rows by y-center, then sort within row by x0."""
    comps = sorted(comps, key=lambda c: (c['y0'] + c['y1']) / 2)
    rows, cur, last_yc = [], [], None
    for c in comps:
        yc = (c['y0'] + c['y1']) / 2
        h = c['y1'] - c['y0']
        # Adaptive row gap: tall elements tolerate more y offset within a row
        if last_yc is None or abs(yc - last_yc) < max(h * 0.6, 30):
            cur.append(c)
            last_yc = float(np.mean([(x['y0'] + x['y1']) / 2 for x in cur]))
        else:
            rows.append(cur); cur = [c]; last_yc = yc
    if cur:
        rows.append(cur)
    for r in rows:
        r.sort(key=lambda c: c['x0'])
    return rows


# --- Step 5: tight crop with neighbor isolation ---------------------------

def crop_one(rgba, labels, comp, pad: int, *, with_geometry=False, ownership=None):
    H, W = rgba.shape[:2]
    py0 = max(0, comp['y0'] - pad); py1 = min(H, comp['y1'] + pad + 1)
    px0 = max(0, comp['x0'] - pad); px1 = min(W, comp['x1'] + pad + 1)
    crop = rgba[py0:py1, px0:px1].copy()

    # Only keep alpha belonging to this component (dilated to preserve AA edge).
    # The dilation reclaims AA pixels that fell below mask_thresh — without
    # this you get visible flat-cut edges where the soft alpha got chopped.
    sub = labels[py0:py1, px0:px1]
    # Nearest labelled owner for soft AA pixels, excluding every other label.
    # Independent dilation alone copies a neighbour when sprites are <3px apart.
    if ownership is None:
        _, nearest = ndimage.distance_transform_edt(labels == 0, return_indices=True)
        ownership = labels[tuple(nearest)]
    owner = ownership[py0:py1, px0:px1]
    keep = ndimage.binary_dilation(sub == comp['id'], iterations=3) & (owner == comp['id'])
    crop[..., 3] = np.where(keep, crop[..., 3], 0)

    # Re-tighten to actual visible alpha.
    a = crop[..., 3]
    ys, xs = np.where(a > 4)
    if len(ys) == 0:
        return None
    ty0, ty1 = max(0, ys.min() - 1), min(crop.shape[0], ys.max() + 2)
    tx0, tx1 = max(0, xs.min() - 1), min(crop.shape[1], xs.max() + 2)
    result = crop[ty0:ty1, tx0:tx1]
    result[result[..., 3] == 0, :3] = 0
    if with_geometry:
        return result, [int(px0 + tx0), int(py0 + ty0), int(result.shape[1]), int(result.shape[0])]
    return result


# --- Step 6: contact sheet preview ----------------------------------------

def build_contact_sheet(out_dir: str, manifest: list, cell: int = 200, width: int = 1600):
    cols = max(1, width // cell)
    rows_n = math.ceil(len(manifest) / cols)
    sheet = Image.new('RGBA', (cols * cell, rows_n * cell), (60, 60, 70, 255))
    for idx, m in enumerate(manifest):
        im = Image.open(os.path.join(out_dir, m['name'])).convert('RGBA')
        w, h = im.size
        s = min((cell - 12) / w, (cell - 12) / h, 1.0)
        if s < 1:
            im = im.resize((int(w * s), int(h * s)), Image.LANCZOS)
        cx = (idx % cols) * cell + (cell - im.width) // 2
        cy = (idx // cols) * cell + (cell - im.height) // 2
        sheet.alpha_composite(im, (cx, cy))
    sheet.save(os.path.join(out_dir, '_contact_sheet.png'))


# --- Quality check --------------------------------------------------------

def edge_residual(out_dir: str, key: str) -> tuple[float, str]:
    """Worst-case key-color residual on AA edges across all outputs.
    Should be ≈ 0 for a clean extraction; anything above ~10 means tune --lo down."""
    import glob
    presets = {
        'magenta': lambda rgb: np.minimum(rgb[:, 0], rgb[:, 2]) - rgb[:, 1],
        'green':   lambda rgb: rgb[:, 1] - np.maximum(rgb[:, 0], rgb[:, 2]),
        'cyan':    lambda rgb: np.minimum(rgb[:, 1], rgb[:, 2]) - rgb[:, 0],
        'blue':    lambda rgb: rgb[:, 2] - np.maximum(rgb[:, 0], rgb[:, 1]),
        'yellow':  lambda rgb: np.minimum(rgb[:, 0], rgb[:, 1]) - rgb[:, 2],
        'red':     lambda rgb: rgb[:, 0] - np.maximum(rgb[:, 1], rgb[:, 2]),
    }
    if key not in presets:
        return 0.0, ''
    f = presets[key]
    worst, worst_name = 0.0, ''
    for p in sorted(glob.glob(os.path.join(out_dir, 'r*.png'))):
        a = np.array(Image.open(p))
        rgb = a[..., :3].astype(int)
        alpha = a[..., 3]
        mask = (alpha > 4) & (alpha < 240)
        if mask.sum() == 0:
            continue
        m = f(rgb[mask])
        mx = float(m.max())
        if mx > worst:
            worst, worst_name = mx, os.path.basename(p)
    return worst, worst_name


# --- Main ------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('--out', default=None, help='output dir (default: <input>_sprites)')
    ap.add_argument('--key', default='auto',
                    choices=['auto', 'magenta', 'green', 'cyan', 'blue', 'yellow', 'red'])
    ap.add_argument('--lo', type=float, default=0.0,
                    help='discriminator value below which alpha=1 (lower = more AA edges go through decontam, fewer fringes)')
    ap.add_argument('--hi', type=float, default=None,
                    help='discriminator value above which alpha=0 (default: m_bg - 25)')
    ap.add_argument('--mask-thresh', type=float, default=0.55,
                    help='alpha threshold for component labelling; raise to 0.65+ if sprites bridge')
    ap.add_argument('--min-pixels', type=int, default=400)
    ap.add_argument('--pad', type=int, default=4)
    ap.add_argument('--no-clean', action='store_true', help='legacy flag; outputs are never recursively deleted')
    args = ap.parse_args()

    src = args.input
    out = args.out or os.path.splitext(src)[0] + '_sprites'

    if os.path.isdir(out) and os.listdir(out):
        raise ValueError('Output directory is not empty; choose a new staging directory to preserve earlier assets.')

    img = np.array(Image.open(src).convert('RGB')).astype(np.float32)
    H, W, _ = img.shape

    bg = detect_bg(img)
    disc, disc_name, key = pick_discriminator(bg, args.key)
    m_bg = float(disc(bg.reshape(1, 1, 3))[0, 0])
    hi = args.hi if args.hi is not None else m_bg - 25.0

    print(f"[bg] color={tuple(int(v) for v in bg)} key={key} discriminator={disc_name}")
    print(f"[params] m_bg={m_bg:.1f} lo={args.lo:.1f} hi={hi:.1f} mask_thresh={args.mask_thresh}")

    rgba, alpha = keyed_rgba(img, bg, disc, args.lo, hi)
    labels, comps = find_components(alpha, args.mask_thresh, args.min_pixels)
    if not comps:
        raise ValueError('No sprites found; inspect key colour, thresholds and semantic grouping.')
    os.makedirs(out, exist_ok=True)
    rows = group_rows(comps)
    print(f"[components] {len(comps)} kept across {len(rows)} rows: {[len(r) for r in rows]}")

    manifest = []
    _, nearest = ndimage.distance_transform_edt(labels == 0, return_indices=True)
    ownership = labels[tuple(nearest)]
    for ri, row in enumerate(rows, 1):
        for ci, c in enumerate(row, 1):
            extracted = crop_one(rgba, labels, c, args.pad, with_geometry=True, ownership=ownership)
            if extracted is None:
                continue
            crop, source_bounds = extracted
            name = f'r{ri:02d}_c{ci:02d}.png'
            Image.fromarray(crop).save(os.path.join(out, name))
            manifest.append({
                'name': name, 'row': ri, 'col': ci,
                'bbox_in_sheet': [c['x0'], c['y0'], c['x1'], c['y1']],
                'source_asset_bounds': source_bounds,
                'source_asset_bounds_format': 'xywh',
                'alpha_edge_contact': bool(np.any(crop[0,:,3] > 4) or np.any(crop[-1,:,3] > 4)
                                           or np.any(crop[:,0,3] > 4) or np.any(crop[:,-1,3] > 4)),
                'output_size': [int(crop.shape[1]), int(crop.shape[0])],
            })

    with open(os.path.join(out, 'manifest.json'), 'w') as f:
        json.dump({'source': os.path.abspath(src), 'key': key, 'bg': [int(v) for v in bg],
                   'count': len(manifest), 'sprites': manifest}, f, indent=2, ensure_ascii=False)

    build_contact_sheet(out, manifest)

    worst, worst_name = edge_residual(out, key)
    print(f"[qa] worst edge residual = {worst:.1f}" + (f" at {worst_name}" if worst_name else ""))
    if worst > 10:
        print(f"[qa] >10 indicates fringing; consider --lo {args.lo - 30:.0f} or lower")
    print(f"[done] {len(manifest)} sprites -> {out}")


if __name__ == '__main__':
    main()
