/** Maps the 0..1 sensitivity slider to an RMS floor; the middle suits arm's length. */
export function vadToRms(threshold: number): number {
  return 0.004 + Math.min(1, Math.max(0, threshold)) * 0.036;
}
