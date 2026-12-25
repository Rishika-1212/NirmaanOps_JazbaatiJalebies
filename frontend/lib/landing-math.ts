/* Sums behind the public previews. Pure, so the page and tests share them. */

const CUBIC_M_PER_100_CUFT = 2.8317;
const SQ_M_PER_100_SQFT = 9.2903;

/** How many times larger a volume brass is than an area brass at this thickness. */
export function brassGap(thicknessMm: number): string {
  return (CUBIC_M_PER_100_CUFT / (SQ_M_PER_100_SQFT * (thicknessMm / 1000))).toFixed(1);
}

export type BrassUnit = "area" | "volume";

/** Material in one brass, in cubic metres. */
export function brassVolume(unit: BrassUnit, thicknessMm: number): number {
  return unit === "volume" ? CUBIC_M_PER_100_CUFT : SQ_M_PER_100_SQFT * (thicknessMm / 1000);
}

export const FRIDAY_BUFFER = 171_380;
export const SAMPLE_WAGE = 700;

export type ShockId = "ra" | "cement" | "rain";

export interface Shock {
  /** Friday cash under each option. */
  optionA: number;
  optionB: number;
  /** Profit difference of B over A. Not the same as the cash swing: a late
      bill moves a lot of cash between weeks but changes profit only a little. */
  pnl: number;
}

const cementIdle = 12 * SAMPLE_WAGE;
const cementTruck = 1_800;
const rainIdleAll = 30 * SAMPLE_WAGE;
const rainIdleRest = 12 * SAMPLE_WAGE + 2_400;

export const SHOCKS: Record<ShockId, Shock> = {
  ra: { optionA: -53_220, optionB: FRIDAY_BUFFER, pnl: 11_200 },
  cement: {
    optionA: FRIDAY_BUFFER - cementIdle,
    optionB: FRIDAY_BUFFER - cementTruck,
    pnl: cementIdle - cementTruck,
  },
  rain: {
    optionA: FRIDAY_BUFFER - rainIdleAll,
    optionB: FRIDAY_BUFFER - rainIdleRest,
    pnl: rainIdleAll - rainIdleRest,
  },
};

export const SHOCK_IDS = ["ra", "cement", "rain"] as const satisfies readonly ShockId[];

export function cashSwing(shock: Shock): number {
  return shock.optionB - shock.optionA;
}

export type PlanId = "starter" | "growth";

/** Per site, per month, before GST. */
export const PLAN_PRICE: Record<PlanId, number> = { starter: 3_999, growth: 6_999 };
const GST_RATE = 0.18;

export function withGst(amount: number): number {
  return Math.round(amount * (1 + GST_RATE));
}

export interface RoiInput {
  sites: number;
  workers: number;
  idleDays: number;
  dailyWage: number;
  planPriceExGst: number;
}

export function estimateRoi(input: RoiInput): { saved: number; cost: number; net: number } {
  const saved = input.sites * input.workers * input.idleDays * input.dailyWage;
  const cost = input.sites * input.planPriceExGst;
  return { saved, cost, net: saved - cost };
}
