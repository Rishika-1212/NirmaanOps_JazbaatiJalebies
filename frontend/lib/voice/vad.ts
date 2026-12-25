export function vadToRms(threshold: number): number {
  return 0.004 + Math.min(1, Math.max(0, threshold)) * 0.036;
}
