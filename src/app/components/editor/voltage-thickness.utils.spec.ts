import {
  MAX_VOLTAGE_THICKNESS_SCALE,
  MIN_VOLTAGE_THICKNESS_SCALE,
  NEUTRAL_VOLTAGE_THICKNESS_SCALE,
  createVoltageThicknessDomain,
  voltageThicknessScale,
} from './voltage-thickness.utils';

describe('voltage thickness scale', () => {
  it('interpolates monotonically in logarithmic voltage space', () => {
    const domain = createVoltageThicknessDomain([0.4, 22, 138]);

    expect(voltageThicknessScale(0.4, domain)).toBe(MIN_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(22, domain)).toBeGreaterThan(MIN_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(22, domain)).toBeLessThan(MAX_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(138, domain)).toBe(MAX_VOLTAGE_THICKNESS_SCALE);
  });

  it('clamps positive values outside the active network domain', () => {
    const domain = createVoltageThicknessDomain([4.16, 12.47]);

    expect(voltageThicknessScale(0.4, domain)).toBe(MIN_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(500, domain)).toBe(MAX_VOLTAGE_THICKNESS_SCALE);
  });

  it('uses the neutral scale for single-class, empty, and invalid inputs', () => {
    const singleClassDomain = createVoltageThicknessDomain([69, 69]);
    const emptyDomain = createVoltageThicknessDomain([Number.NaN, 0, -12]);

    expect(voltageThicknessScale(69, singleClassDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(undefined, singleClassDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(Number.POSITIVE_INFINITY, singleClassDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(0, singleClassDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(-4.16, singleClassDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
    expect(voltageThicknessScale(69, emptyDomain)).toBe(NEUTRAL_VOLTAGE_THICKNESS_SCALE);
  });
});
