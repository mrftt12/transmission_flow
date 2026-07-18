export type HeatmapMode = 'off' | 'voltage' | 'line' | 'transformer';

export interface HeatmapStop {
  value: number;
  color: string;
  label: string;
}

export interface HeatmapScale {
  title: string;
  unit: string;
  stops: readonly HeatmapStop[];
}

const VOLTAGE_STOPS: readonly HeatmapStop[] = [
  { value: 0.9, color: '#2563EB', label: '0.90' },
  { value: 0.95, color: '#06B6D4', label: '0.95' },
  { value: 1, color: '#10B981', label: '1.00' },
  { value: 1.05, color: '#F59E0B', label: '1.05' },
  { value: 1.1, color: '#EF4444', label: '1.10' },
];

const LOADING_STOPS: readonly HeatmapStop[] = [
  { value: 0, color: '#0F766E', label: '0' },
  { value: 50, color: '#22C55E', label: '50' },
  { value: 80, color: '#FACC15', label: '80' },
  { value: 100, color: '#EF4444', label: '100' },
  { value: 120, color: '#D946EF', label: '120+' },
];

export const HEATMAP_SCALES: Readonly<Record<Exclude<HeatmapMode, 'off'>, HeatmapScale>> = {
  voltage: { title: 'BUS VOLTAGE', unit: 'p.u.', stops: VOLTAGE_STOPS },
  line: { title: 'LINE THERMAL LOADING', unit: '% rating', stops: LOADING_STOPS },
  transformer: { title: 'TRANSFORMER LOADING', unit: '% rating', stops: LOADING_STOPS },
};

export function finiteMetric(value: number | undefined | null): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function worstVoltageMetric(result: {
  v_mag?: number;
  vm_a?: number;
  vm_b?: number;
  vm_c?: number;
} | null | undefined): number | null {
  if (!result) return null;
  const phaseValues = [result.vm_a, result.vm_b, result.vm_c]
    .map(value => finiteMetric(value))
    .filter((value): value is number => value !== null);
  if (phaseValues.length > 0) {
    return phaseValues.reduce((worst, value) =>
      Math.abs(value - 1) > Math.abs(worst - 1) ? value : worst,
    );
  }
  return finiteMetric(result.v_mag);
}

export function heatmapColor(mode: Exclude<HeatmapMode, 'off'>, value: number): string {
  const stops = HEATMAP_SCALES[mode].stops;
  if (value <= stops[0].value) return stops[0].color;
  if (value >= stops[stops.length - 1].value) return stops[stops.length - 1].color;

  for (let index = 1; index < stops.length; index += 1) {
    const upper = stops[index];
    if (value <= upper.value) {
      const lower = stops[index - 1];
      const ratio = (value - lower.value) / (upper.value - lower.value);
      return interpolateHex(lower.color, upper.color, ratio);
    }
  }

  return stops[stops.length - 1].color;
}

export function heatmapGradient(mode: Exclude<HeatmapMode, 'off'>): string {
  const stops = HEATMAP_SCALES[mode].stops;
  const minimum = stops[0].value;
  const span = stops[stops.length - 1].value - minimum;
  return `linear-gradient(90deg, ${stops.map(stop => {
    const position = span > 0 ? ((stop.value - minimum) / span) * 100 : 0;
    return `${stop.color} ${position}%`;
  }).join(', ')})`;
}

function interpolateHex(from: string, to: string, ratio: number): string {
  const fromChannels = hexChannels(from);
  const toChannels = hexChannels(to);
  const channels = fromChannels.map((channel, index) =>
    Math.round(channel + (toChannels[index] - channel) * ratio),
  );
  return `#${channels.map(channel => channel.toString(16).padStart(2, '0')).join('').toUpperCase()}`;
}

function hexChannels(color: string): number[] {
  const normalized = color.replace('#', '');
  return [0, 2, 4].map(offset => Number.parseInt(normalized.slice(offset, offset + 2), 16));
}
