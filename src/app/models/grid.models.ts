export interface Bus {
  id: string;
  name: string;
  x: number;
  y: number;
  base_kv: number;
  type: 'slack' | 'pq' | 'pv';
  v_mag?: number;
  v_ang?: number;
  lat?: number;
  lng?: number;
  substation_id?: string;
  substation_name?: string;
  sc_ka?: number;
  sc_mva?: number;
  vm_a?: number;
  vm_b?: number;
  vm_c?: number;
  va_a?: number;
  va_b?: number;
  va_c?: number;
  imbalance_percent?: number;
}

export interface Generator {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
  v_set_pu: number;
}

export interface Load {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
}

export interface GeoCoordinate {
  lat: number;
  lng: number;
}

export interface Line {
  id: string;
  from_bus: string;
  to_bus: string;
  name: string;
  r_pu: number;
  x_pu: number;
  length_km: number;
  max_i_ka?: number;
  df?: number;
  parallel?: number;
  max_loading_percent?: number;
  coordinates?: GeoCoordinate[];
  solved_p_flow?: number;
  solved_q_flow?: number;
  solved_loading_percent?: number;
}

export interface Transformer {
  id: string;
  from_bus: string;
  to_bus: string;
  name: string;
  r_pu: number;
  x_pu: number;
  tap: number;
  sn_mva?: number;
  df?: number;
  parallel?: number;
  max_loading_percent?: number;
  coordinates?: GeoCoordinate[];
  solved_p_flow?: number;
  solved_q_flow?: number;
  solved_loading_percent?: number;
}

export interface ProjectData {
  buses: Bus[];
  generators: Generator[];
  loads: Load[];
  lines: Line[];
  transformers: Transformer[];
}

export interface Project {
  id: string;
  name: string;
  description: string;
  updatedAt: string;
  createdAt: string;
  data: ProjectData;
}

export interface BusSimulationResult {
  id: string;
  v_mag: number;
  v_ang: number;
  sc_ka?: number;
  sc_mva?: number;
  vm_a?: number;
  vm_b?: number;
  vm_c?: number;
  va_a?: number;
  va_b?: number;
  va_c?: number;
  imbalance_percent?: number;
}

export interface SimulationResult {
  losses_mw: number;
  residual: number;
  busResults: BusSimulationResult[];
  lineResults?: { id: string; p_flow: number; q_flow: number; loading_percent?: number }[];
  transformerResults?: { id: string; p_flow: number; q_flow: number; loading_percent?: number }[];
}
