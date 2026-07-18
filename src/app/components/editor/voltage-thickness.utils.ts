export const MIN_VOLTAGE_THICKNESS_SCALE = 0.65;
export const NEUTRAL_VOLTAGE_THICKNESS_SCALE = 1;
export const MAX_VOLTAGE_THICKNESS_SCALE = 1.4;

export interface VoltageThicknessDomain {
  minKv: number | null;
  maxKv: number | null;
}

function validNominalKv(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

export function createVoltageThicknessDomain(
  values: Iterable<number | null | undefined>,
): VoltageThicknessDomain {
  let minKv = Number.POSITIVE_INFINITY;
  let maxKv = Number.NEGATIVE_INFINITY;

  for (const value of values) {
    if (!validNominalKv(value)) continue;
    minKv = Math.min(minKv, value);
    maxKv = Math.max(maxKv, value);
  }

  return Number.isFinite(minKv) && Number.isFinite(maxKv)
    ? { minKv, maxKv }
    : { minKv: null, maxKv: null };
}

export function voltageThicknessScale(
  nominalKv: number | null | undefined,
  domain: VoltageThicknessDomain,
): number {
  if (
    !validNominalKv(nominalKv) ||
    !validNominalKv(domain.minKv) ||
    !validNominalKv(domain.maxKv) ||
    domain.maxKv <= domain.minKv
  ) {
    return NEUTRAL_VOLTAGE_THICKNESS_SCALE;
  }

  const denominator = Math.log(domain.maxKv) - Math.log(domain.minKv);
  if (!Number.isFinite(denominator) || denominator <= 0) {
    return NEUTRAL_VOLTAGE_THICKNESS_SCALE;
  }

  const interpolation = (Math.log(nominalKv) - Math.log(domain.minKv)) / denominator;
  const clampedInterpolation = Math.min(1, Math.max(0, interpolation));
  return MIN_VOLTAGE_THICKNESS_SCALE +
    clampedInterpolation * (MAX_VOLTAGE_THICKNESS_SCALE - MIN_VOLTAGE_THICKNESS_SCALE);
}
