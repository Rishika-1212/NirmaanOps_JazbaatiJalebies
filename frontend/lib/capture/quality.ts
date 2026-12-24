/**
 * Quick checks on a small grey copy of the camera frame. They only advise: the
 * shutter always works, because a poor photo is better than none.
 */
export type CaptureHint = 'camera_more_light' | 'camera_less_glare' | 'camera_show_edges' | 'camera_hold_still';

export const SAMPLE_WIDTH = 160;
export const SAMPLE_HEIGHT = 120;

const DARK_MEAN = 55;
const GLARE_LEVEL = 250;
const GLARE_SHARE = 0.05;
const BLUR_VARIANCE = 45;
const PAGE_MIN_SHARE = 0.12;
const EDGE_TOUCH_SHARE = 0.55;

export interface FrameStats {
  mean: number;
  /** Share of pixels burnt out to white in tight clumps. */
  glare: number;
  /** Variance of the Laplacian; low means blurred or featureless. */
  sharpness: number;
  /** How many frame sides the bright page runs off. */
  sidesCutOff: number;
}

function toGrey(rgba: Uint8ClampedArray): Uint8Array {
  const grey = new Uint8Array(rgba.length / 4);
  for (let i = 0; i < grey.length; i += 1) {
    const o = i * 4;
    grey[i] = ((rgba[o] ?? 0) * 77 + (rgba[o + 1] ?? 0) * 150 + (rgba[o + 2] ?? 0) * 29) >> 8;
  }
  return grey;
}

/** Otsu: the level that best splits the frame into page and background. */
function splitLevel(grey: Uint8Array): number {
  const histogram = new Uint32Array(256);
  let total = 0;
  for (const value of grey) {
    histogram[value] = (histogram[value] ?? 0) + 1;
    total += value;
  }
  let below = 0;
  let belowSum = 0;
  let best = 0;
  let level = 128;
  for (let i = 0; i < 256; i += 1) {
    const count = histogram[i] ?? 0;
    below += count;
    belowSum += i * count;
    const above = grey.length - below;
    if (below === 0 || above === 0) continue;
    const gap = belowSum / below - (total - belowSum) / above;
    const between = below * above * gap * gap;
    if (between > best) {
      best = between;
      level = i;
    }
  }
  return level;
}

export function measureFrame(rgba: Uint8ClampedArray, width: number, height: number): FrameStats {
  const grey = toGrey(rgba);
  const at = (x: number, y: number): number => grey[y * width + x] ?? 0;

  let sum = 0;
  for (const value of grey) sum += value;

  let glare = 0;
  let lapSum = 0;
  let lapSquares = 0;
  let inner = 0;
  for (let y = 1; y < height - 1; y += 1) {
    for (let x = 1; x < width - 1; x += 1) {
      const c = at(x, y);
      const lap = 4 * c - at(x - 1, y) - at(x + 1, y) - at(x, y - 1) - at(x, y + 1);
      lapSum += lap;
      lapSquares += lap * lap;
      inner += 1;
      if (c >= GLARE_LEVEL && at(x - 1, y) >= GLARE_LEVEL && at(x + 1, y) >= GLARE_LEVEL) glare += 1;
    }
  }
  const lapMean = lapSum / inner;

  const level = splitLevel(grey);
  let bright = 0;
  for (const value of grey) if (value > level) bright += 1;
  let sidesCutOff = 0;
  if (bright / grey.length >= PAGE_MIN_SHARE) {
    const share = (length: number, read: (i: number) => number): number => {
      let count = 0;
      for (let i = 0; i < length; i += 1) if (read(i) > level) count += 1;
      return count / length;
    };
    const sides = [
      share(width, (i) => at(i, 1)),
      share(width, (i) => at(i, height - 2)),
      share(height, (i) => at(1, i)),
      share(height, (i) => at(width - 2, i)),
    ];
    sidesCutOff = sides.filter((side) => side > EDGE_TOUCH_SHARE).length;
  }

  return {
    mean: sum / grey.length,
    glare: glare / inner,
    sharpness: lapSquares / inner - lapMean * lapMean,
    sidesCutOff,
  };
}

/** The single most useful thing to fix. Light first: it causes the others. */
export function chooseHint(stats: FrameStats): CaptureHint | null {
  if (stats.mean < DARK_MEAN) return 'camera_more_light';
  if (stats.glare > GLARE_SHARE) return 'camera_less_glare';
  if (stats.sidesCutOff > 0) return 'camera_show_edges';
  if (stats.sharpness < BLUR_VARIANCE) return 'camera_hold_still';
  return null;
}
