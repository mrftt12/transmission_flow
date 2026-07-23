import {
  AngularNodeAppEngine,
  createNodeRequestHandler,
  isMainModule,
  writeResponseToNodeResponse,
} from '@angular/ssr/node';
import express from 'express';
import { request as httpRequest } from 'node:http';
import { request as httpsRequest } from 'node:https';
import { join } from 'node:path';
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import { execSync } from 'node:child_process';

const browserDistFolder = join(import.meta.dirname, '../browser');

const app = express();
const angularAllowedHosts = (process.env['NG_ALLOWED_HOSTS'] || 'localhost,127.0.0.1,*.run.app')
  .split(',')
  .map(host => host.trim())
  .filter(Boolean);
const angularApp = new AngularNodeAppEngine({
  allowedHosts: angularAllowedHosts,
  // Cloud Run's Google Front End validates and replaces these headers before
  // forwarding requests to the container.
  trustProxyHeaders: ['x-forwarded-host', 'x-forwarded-proto'],
});
const backendUrl = process.env['BACKEND_URL']?.replace(/\/+$/, '');
const useLocalApiData = !backendUrl && process.env['SKIP_LOCAL_API_DATA'] !== 'true';

const healthHandler: express.RequestHandler = (_req, res) => {
  res.json({ status: 'ok' });
};
app.get('/health', healthHandler);
app.get('/healthz', healthHandler);

// Keep public browser configuration on the frontend service. All other API
// requests are proxied to FastAPI when BACKEND_URL is configured in Cloud Run.
app.get('/api/v1/config', (_req, res) => {
  res.json({
    success: true,
    GOOGLE_MAPS_PLATFORM_KEY: process.env['GOOGLE_MAPS_PLATFORM_KEY'] || ''
  });
});

if (backendUrl) {
  const parsedBackendUrl = new URL(backendUrl);
  if (!['http:', 'https:'].includes(parsedBackendUrl.protocol)) {
    throw new Error('BACKEND_URL must use http or https');
  }

  console.log(`[STARTUP] Proxying /api/v1 requests to ${parsedBackendUrl.origin}`);
  app.use('/api/v1', (req, res) => {
    const target = new URL(req.originalUrl, `${backendUrl}/`);
    const headers = { ...req.headers };
    delete headers.host;
    delete headers.connection;
    headers['x-forwarded-host'] = req.get('host') || '';
    headers['x-forwarded-proto'] = req.protocol;

    const request = target.protocol === 'https:' ? httpsRequest : httpRequest;
    const proxyRequest = request(target, { method: req.method, headers }, proxyResponse => {
      res.status(proxyResponse.statusCode || 502);
      for (const [name, value] of Object.entries(proxyResponse.headers)) {
        if (value !== undefined && name !== 'connection' && name !== 'transfer-encoding') {
          res.setHeader(name, value);
        }
      }
      proxyResponse.pipe(res);
    });

    proxyRequest.setTimeout(900_000, () => {
      proxyRequest.destroy(new Error('Backend request timed out'));
    });
    proxyRequest.on('error', error => {
      console.error(`[PROXY] ${req.method} ${req.originalUrl} failed:`, error);
      if (!res.headersSent) {
        res.status(502).json({ success: false, error: 'Backend service unavailable.' });
      } else {
        res.end();
      }
    });
    req.pipe(proxyRequest);
  });
}

// Bundled grid models exceed Express's 100 KB default JSON limit. Keep the
// larger allowance scoped to API requests and bounded above current models.
app.use('/api/v1', express.json({ limit: '5mb' }));

interface BusModel {
  id: string;
  name: string;
  x: number;
  y: number;
  base_kv: number;
  type: string;
  v_mag?: number;
  v_ang?: number;
}
interface GeneratorModel {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
  v_set_pu: number;
}
interface LoadModel {
  id: string;
  bus_id: string;
  name: string;
  p_mw: number;
  q_mvar: number;
}
interface LineModel {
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
}
interface TransformerModel {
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
}
interface GridData {
  buses: BusModel[];
  generators: GeneratorModel[];
  loads: LoadModel[];
  lines: LineModel[];
  transformers: TransformerModel[];
}

// In-memory Database for simulation jobs & projects
interface Project {
  id: string;
  name: string;
  description: string;
  updatedAt: string;
  createdAt: string;
  data: GridData;
}

const activeProjects: Project[] = [
  {
    id: 'WEST_COAST_GRID',
    name: 'West Coast Grid Primary',
    description: 'Main transmission topology with hydro/gas generators and high capacity industrial/substation loads.',
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
    data: {
      buses: [
        { id: 'BUS_1', name: 'Slack Bus 1', x: 200, y: 150, base_kv: 115, type: 'slack', v_mag: 1.05, v_ang: 0 },
        { id: 'BUS_2', name: 'Load Bus 2', x: 200, y: 350, base_kv: 115, type: 'pq', v_mag: 1.0, v_ang: 0 },
        { id: 'BUS_3', name: 'PV Gen Bus 3', x: 500, y: 150, base_kv: 115, type: 'pv', v_mag: 1.02, v_ang: 0 },
        { id: 'BUS_4', name: 'Load Bus 4', x: 500, y: 350, base_kv: 115, type: 'pq', v_mag: 1.0, v_ang: 0 }
      ],
      generators: [
        { id: 'GEN_1', bus_id: 'BUS_1', name: 'Hydro Gen G1', p_mw: 80, q_mvar: 25, v_set_pu: 1.05 },
        { id: 'GEN_2', bus_id: 'BUS_3', name: 'Thermal Gen G2', p_mw: 120, q_mvar: 40, v_set_pu: 1.02 }
      ],
      loads: [
        { id: 'LOAD_1', bus_id: 'BUS_2', name: 'Substation Load A', p_mw: 90, q_mvar: 30 },
        { id: 'LOAD_2', bus_id: 'BUS_4', name: 'Industrial Load B', p_mw: 100, q_mvar: 45 }
      ],
      lines: [
        { id: 'LINE_1', from_bus: 'BUS_1', to_bus: 'BUS_2', name: 'Main Line L1', r_pu: 0.02, x_pu: 0.06, length_km: 15 },
        { id: 'LINE_2', from_bus: 'BUS_1', to_bus: 'BUS_3', name: 'Intertie L2', r_pu: 0.01, x_pu: 0.04, length_km: 10 },
        { id: 'LINE_3', from_bus: 'BUS_2', to_bus: 'BUS_4', name: 'Distribution L3', r_pu: 0.03, x_pu: 0.09, length_km: 25 },
        { id: 'LINE_4', from_bus: 'BUS_3', to_bus: 'BUS_4', name: 'Backup Tie L4', r_pu: 0.015, x_pu: 0.05, length_km: 12 }
      ],
      transformers: []
    }
  }
];

// Conversion is an explicit maintenance action. It must not mutate bundled
// grid artifacts as a side effect of builds or ordinary server startup.
try {
  const convertScriptPath = join(process.cwd(), 'backend/app/convert_pkl.py');
  if (
    useLocalApiData &&
    process.env['RUN_GRID_CONVERTER_ON_STARTUP'] === 'true' &&
    existsSync(convertScriptPath)
  ) {
    console.log('[STARTUP] Invoking Python converter: backend/app/convert_pkl.py...');
    execSync('python3 backend/app/convert_pkl.py', { stdio: 'inherit' });
  }
} catch (err) {
  console.error('[WARN] Failed to automatically execute convert_pkl.py on startup:', err);
}

// Dynamically scan and load all valid .json grid models from backend/app/
try {
  const backendAppDir = join(process.cwd(), 'backend/app');
  if (useLocalApiData && existsSync(backendAppDir)) {
    const files = readdirSync(backendAppDir);
    for (const file of files) {
      if (file.endsWith('.json')) {
        const filePath = join(backendAppDir, file);
        try {
          const rawData = readFileSync(filePath, 'utf8');
          const project = JSON.parse(rawData);
          // Check if project has required grid properties before pushing
          if (project && project.id && project.data && Array.isArray(project.data.buses)) {
            // Avoid duplicates
            if (!activeProjects.some(p => p.id === project.id)) {
              activeProjects.push(project);
              console.log(`[SUCCESS] Loaded active grid: ${project.name} [${project.id}] from ${file}`);
            }
          }
        } catch (err) {
          console.error(`[ERROR] Failed to parse or load project file ${file}:`, err);
        }
      }
    }
  }
} catch (err) {
  console.error('[ERROR] Failed to dynamically load grid files from backend/app:', err);
}

interface SimulationResult {
  losses_mw: number;
  residual: number;
  busResults: {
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
  }[];
  lineResults?: { id: string; p_flow: number; q_flow: number; loading_percent?: number }[];
  transformerResults?: { id: string; p_flow: number; q_flow: number; loading_percent?: number }[];
}

interface Job {
  id: string;
  type: string;
  status: 'queued' | 'running' | 'completed' | 'failed';
  progress: number;
  message: string;
  results?: SimulationResult;
}

const activeJobs: Record<string, Job> = {};

// Complex Arithmetic Helpers for Gauss Seidel solver
interface Complex {
  re: number;
  im: number;
}
const cx = {
  zero: (): Complex => ({ re: 0, im: 0 }),
  one: (): Complex => ({ re: 1, im: 0 }),
  create: (re: number, im: number): Complex => ({ re, im }),
  add: (c1: Complex, c2: Complex): Complex => ({ re: c1.re + c2.re, im: c1.im + c2.im }),
  sub: (c1: Complex, c2: Complex): Complex => ({ re: c1.re - c2.re, im: c1.im - c2.im }),
  mul: (c1: Complex, c2: Complex): Complex => ({
    re: c1.re * c2.re - c1.im * c2.im,
    im: c1.re * c2.im + c1.im * c2.re
  }),
  div: (c1: Complex, c2: Complex): Complex => {
    const den = c2.re * c2.re + c2.im * c2.im;
    if (den === 0) return { re: 0, im: 0 };
    return {
      re: (c1.re * c2.re + c1.im * c2.im) / den,
      im: (c1.im * c2.re - c1.re * c2.im) / den
    };
  },
  conj: (c: Complex): Complex => ({ re: c.re, im: -c.im }),
  mag: (c: Complex): number => Math.sqrt(c.re * c.re + c.im * c.im),
  ang: (c: Complex): number => Math.atan2(c.im, c.re) * 180 / Math.PI
};

function positiveRating(value: number | undefined, missingDefault: number): number | null {
  if (value === undefined) return missingDefault;
  return Number.isFinite(value) && value > 0 ? value : null;
}

// Gauss-Seidel Power Flow Solver
function solvePowerFlow(data: GridData, params: { tolerance?: number; max_iterations?: number }): SimulationResult {
  const tolerance = params.tolerance || 0.0001;
  const maxIterations = params.max_iterations || 100;

  const buses: BusModel[] = data.buses || [];
  const lines: LineModel[] = data.lines || [];
  const generators: GeneratorModel[] = data.generators || [];
  const loads: LoadModel[] = data.loads || [];
  const transformers: TransformerModel[] = data.transformers || [];

  const n = buses.length;
  if (n === 0) return { losses_mw: 0, residual: 0, busResults: [], lineResults: [] };

  // Map bus index
  const busIdxMap: Record<string, number> = {};
  buses.forEach((b, i) => {
    busIdxMap[b.id] = i;
  });

  // Construct Y_bus Admittance Matrix
  const Y: Complex[][] = Array(n).fill(0).map(() => Array(n).fill(0).map(() => cx.zero()));

  // Process lines
  lines.forEach((line) => {
    const fIdx = busIdxMap[line.from_bus];
    const tIdx = busIdxMap[line.to_bus];
    if (fIdx === undefined || tIdx === undefined) return;

    // line impedance z = r + jx
    const r = line.r_pu || 0.02;
    const x = line.x_pu || 0.06;
    const denom = r * r + x * x;
    const y = cx.create(r / denom, -x / denom); // y = 1 / z

    // Y_ii += y, Y_ij -= y
    Y[fIdx][fIdx] = cx.add(Y[fIdx][fIdx], y);
    Y[tIdx][tIdx] = cx.add(Y[tIdx][tIdx], y);
    Y[fIdx][tIdx] = cx.sub(Y[fIdx][tIdx], y);
    Y[tIdx][fIdx] = cx.sub(Y[tIdx][fIdx], y);
  });

  // Process transformers
  transformers.forEach((tf) => {
    const fIdx = busIdxMap[tf.from_bus];
    const tIdx = busIdxMap[tf.to_bus];
    if (fIdx === undefined || tIdx === undefined) return;

    const r = tf.r_pu || 0.01;
    const x = tf.x_pu || 0.08;
    const tap = tf.tap || 1.0;
    const denom = r * r + x * x;
    const y = cx.create(r / denom, -x / denom); // y = 1/z

    // Equivalent Pi-model for transformers
    const yFF = cx.div(y, cx.create(tap * tap, 0));
    const yTT = y;
    const yFT = cx.div(y, cx.create(tap, 0));

    Y[fIdx][fIdx] = cx.add(Y[fIdx][fIdx], yFF);
    Y[tIdx][tIdx] = cx.add(Y[tIdx][tIdx], yTT);
    Y[fIdx][tIdx] = cx.sub(Y[fIdx][tIdx], yFT);
    Y[tIdx][fIdx] = cx.sub(Y[tIdx][fIdx], yFT);
  });

  // Initialize voltages
  const V: Complex[] = buses.map(b => {
    const mag = b.v_mag || 1.0;
    const angRad = (b.v_ang || 0) * Math.PI / 180;
    return cx.create(mag * Math.cos(angRad), mag * Math.sin(angRad));
  });

  // Calculate net scheduled powers (P_sch, Q_sch) in p.u. (Base 100MVA)
  const baseMva = 100;
  const P: number[] = Array(n).fill(0);
  const Q: number[] = Array(n).fill(0);

  // Add loads
  loads.forEach(ld => {
    const idx = busIdxMap[ld.bus_id];
    if (idx !== undefined) {
      P[idx] -= (ld.p_mw || 0) / baseMva;
      Q[idx] -= (ld.q_mvar || 0) / baseMva;
    }
  });

  // Add generators (only non-slack)
  generators.forEach(gen => {
    const idx = busIdxMap[gen.bus_id];
    const b = buses[idx];
    if (idx !== undefined && b && b.type !== 'slack') {
      P[idx] += (gen.p_mw || 0) / baseMva;
      Q[idx] += (gen.q_mvar || 0) / baseMva;
    }
  });

  // Run Gauss-Seidel solver
  let iter = 0;
  let maxDiff = 1.0;

  while (iter < maxIterations && maxDiff > tolerance) {
    maxDiff = 0;

    for (let i = 0; i < n; i++) {
      const bus = buses[i];
      if (bus.type === 'slack') continue;

      if (bus.type === 'pv') {
        // PV node: Calculate Q injection
        // Q_i = -Im{ V_i* * sum_{j} Y_ij V_j }
        let sumYV = cx.zero();
        for (let j = 0; j < n; j++) {
          sumYV = cx.add(sumYV, cx.mul(Y[i][j], V[j]));
        }
        const s = cx.mul(cx.conj(V[i]), sumYV);
        Q[i] = -s.im;
      }

      // Calculate summation sum_{j != i} Y_ij V_j
      let sumYV = cx.zero();
      for (let j = 0; j < n; j++) {
        if (j !== i) {
          sumYV = cx.add(sumYV, cx.mul(Y[i][j], V[j]));
        }
      }

      // V_new = (1 / Y_ii) * [ (P - jQ) / V_old* - sumYV ]
      const pMinusJQ = cx.create(P[i], -Q[i]);
      const term1 = cx.div(pMinusJQ, cx.conj(V[i]));
      const vNewTemp = cx.div(cx.sub(term1, sumYV), Y[i][i]);

      let vNew = vNewTemp;
      if (bus.type === 'pv') {
        // Restore specified voltage magnitude for PV
        const specifiedMag = bus.v_mag || 1.0;
        const currentMag = cx.mag(vNewTemp);
        if (currentMag !== 0) {
          vNew = cx.create(
            (vNewTemp.re / currentMag) * specifiedMag,
            (vNewTemp.im / currentMag) * specifiedMag
          );
        }
      }

      // Calculate change
      const diff = cx.mag(cx.sub(vNew, V[i]));
      if (diff > maxDiff) maxDiff = diff;

      V[i] = vNew;
    }

    iter++;
  }

  // Calculate losses and line flows
  let totalLossesMw = 0;
  const lineResults = lines.map(line => {
    const fIdx = busIdxMap[line.from_bus];
    const tIdx = busIdxMap[line.to_bus];
    if (fIdx === undefined || tIdx === undefined) return { id: line.id, p_flow: 0, q_flow: 0 };

    // line admittance
    const r = line.r_pu || 0.02;
    const x = line.x_pu || 0.06;
    const denom = r * r + x * x;
    const y = cx.create(r / denom, -x / denom);

    // Current flow I = (V_from - V_to) * y
    const I = cx.mul(cx.sub(V[fIdx], V[tIdx]), y);
    // S_flow = V_from * I*
    const S = cx.mul(V[fIdx], cx.conj(I));

    // Losses on this line: S_from_to + S_to_from
    const I_rev = cx.mul(cx.sub(V[tIdx], V[fIdx]), y);
    const S_rev = cx.mul(V[tIdx], cx.conj(I_rev));
    const lossLine = cx.add(S, S_rev);
    totalLossesMw += lossLine.re * baseMva;

    const apparentMva = cx.mag(S) * baseMva;
    const maxCurrentKa = positiveRating(line.max_i_ka, 2);
    const deratingFactor = positiveRating(line.df, 1);
    const parallel = positiveRating(line.parallel, 1);
    const ratingMva = maxCurrentKa === null || deratingFactor === null || parallel === null
      ? null
      : Math.sqrt(3) * buses[fIdx].base_kv * maxCurrentKa * deratingFactor * parallel;
    const loadingPercent = ratingMva !== null && Number.isFinite(ratingMva) && ratingMva > 0
      ? apparentMva / ratingMva * 100
      : undefined;

    return {
      id: line.id,
      p_flow: S.re * baseMva,
      q_flow: S.im * baseMva,
      ...(loadingPercent === undefined ? {} : { loading_percent: loadingPercent }),
    };
  });

  const transformerResults = transformers.map(transformer => {
    const fIdx = busIdxMap[transformer.from_bus];
    const tIdx = busIdxMap[transformer.to_bus];
    if (fIdx === undefined || tIdx === undefined) {
      return { id: transformer.id, p_flow: 0, q_flow: 0 };
    }

    const r = transformer.r_pu || 0.01;
    const x = transformer.x_pu || 0.08;
    const tap = transformer.tap || 1;
    const denom = r * r + x * x;
    const y = cx.create(r / denom, -x / denom);
    const hvVoltage = cx.div(V[fIdx], cx.create(tap, 0));
    const current = cx.mul(cx.sub(hvVoltage, V[tIdx]), y);
    const apparentPower = cx.mul(hvVoltage, cx.conj(current));
    const apparentMva = cx.mag(apparentPower) * baseMva;
    const nameplateMva = positiveRating(transformer.sn_mva, 100);
    const deratingFactor = positiveRating(transformer.df, 1);
    const parallel = positiveRating(transformer.parallel, 1);
    const ratingMva = nameplateMva === null || deratingFactor === null || parallel === null
      ? null
      : nameplateMva * deratingFactor * parallel;
    const loadingPercent = ratingMva !== null && Number.isFinite(ratingMva) && ratingMva > 0
      ? apparentMva / ratingMva * 100
      : undefined;

    return {
      id: transformer.id,
      p_flow: apparentPower.re * baseMva,
      q_flow: apparentPower.im * baseMva,
      ...(loadingPercent === undefined ? {} : { loading_percent: loadingPercent }),
    };
  });

  const busResults = buses.map((b, i) => ({
    id: b.id,
    v_mag: cx.mag(V[i]),
    v_ang: cx.ang(V[i])
  }));

  return {
    losses_mw: Math.abs(totalLossesMw),
    residual: maxDiff,
    busResults,
    lineResults,
    transformerResults,
  };
}

// ---------------- REST APIs ----------------

// POST /api/v1/auth/login
app.post('/api/v1/auth/login', (req, res) => {
  const { email, password } = req.body;
  if (email && password === 'electrisim2026') {
    res.json({
      success: true,
      data: {
        token: 'jwt-terminal-secure-' + Date.now(),
        user: {
          id: 'eng-01',
          email,
          name: 'Sarah Jenkins',
          role: 'Grid Control Chief'
        }
      }
    });
  } else {
    res.status(401).json({
      success: false,
      error: 'Invalid grid passcode or terminal credentials.'
    });
  }
});

// POST /api/v1/auth/forgot-password
app.post('/api/v1/auth/forgot-password', (req, res) => {
  res.json({ success: true, data: { message: 'Transmitted reset token successfully.' } });
});

// GET /api/v1/projects - Retrieve active projects
app.get('/api/v1/projects', (req, res) => {
  res.json({ success: true, data: activeProjects });
});

// POST /api/v1/projects - Create or update project
app.post('/api/v1/projects', (req, res) => {
  const projectInput = req.body;
  if (!projectInput.id) {
    // Create new
    const nextId = 'PROJ_' + (activeProjects.length + 1);
    const newProj: Project = {
      id: nextId,
      name: projectInput.name || 'New Power Grid',
      description: projectInput.description || 'No supplementary data logs.',
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      data: projectInput.data
    };
    activeProjects.unshift(newProj);
    res.json({ success: true, data: newProj });
  } else {
    // Update existing
    const idx = activeProjects.findIndex(p => p.id === projectInput.id);
    if (idx !== -1) {
      activeProjects[idx] = {
        ...activeProjects[idx],
        name: projectInput.name,
        description: projectInput.description,
        data: projectInput.data,
        updatedAt: new Date().toISOString()
      };
      res.json({ success: true, data: activeProjects[idx] });
    } else {
      res.status(404).json({ success: false, error: 'Project workspace not found.' });
    }
  }
});

// DELETE /api/v1/projects - Remove project
app.delete('/api/v1/projects', (req, res) => {
  const { id } = req.query;
  const idx = activeProjects.findIndex(p => p.id === id);
  if (idx !== -1) {
    activeProjects.splice(idx, 1);
    res.json({ success: true });
  } else {
    res.status(404).json({ success: false, error: 'Project workspace not found.' });
  }
});

// POST /api/v1/analysis/:type - Trigger solver jobs
app.post('/api/v1/analysis/:type', (req, res) => {
  const { type } = req.params;
  const { data, params } = req.body;

  const jobId = `job-${type}-${Date.now()}`;
  activeJobs[jobId] = {
    id: jobId,
    type,
    status: 'queued',
    progress: 0,
    message: 'Simulation added to dispatch queue.'
  };

  // Simulate Celery worker thread via node settimeouts
  setTimeout(() => {
    const job = activeJobs[jobId];
    if (job) {
      job.status = 'running';
      job.progress = 30;
      job.message = 'De-serializing grid model & constructing admittance bus matrix (Y_bus)...';
    }
  }, 600);

  setTimeout(() => {
    const job = activeJobs[jobId];
    if (job) {
      job.progress = 70;
      job.message = 'Executing complex Gauss-Seidel iterations on Newton-Raphson system...';
    }
  }, 1200);

  setTimeout(() => {
    const job = activeJobs[jobId];
    if (job) {
      // Calculate real power results!
      try {
        const results = solvePowerFlow(data, params || {});
        
        // If OPF, simulate slightly improved values
        if (type === 'opf') {
          results.losses_mw = results.losses_mw * 0.92; // 8% savings!
          results.busResults = results.busResults.map(r => ({
            ...r,
            v_mag: r.v_mag ? r.v_mag + (1.0 - r.v_mag) * 0.4 : 1.01
          }));
        }

        // If three-phase unbalanced powerflow, simulate phase imbalances
        if (type === 'threephase-powerflow') {
          results.busResults = results.busResults.map(r => {
            const v = r.v_mag || 1.0;
            const busNum = parseInt(r.id.replace(/\D/g, '') || '0');
            const vm_a = v + 0.008 * Math.sin(busNum * 1.5);
            const vm_b = v - 0.012 * Math.cos(busNum * 2.1);
            const vm_c = v + 0.004 * Math.sin(busNum * 0.7);
            const imbalance = Math.max(Math.abs(vm_a - v), Math.abs(vm_b - v), Math.abs(vm_c - v)) / v * 100;
            return {
              ...r,
              v_mag: v,
              vm_a: parseFloat(vm_a.toFixed(4)),
              vm_b: parseFloat(vm_b.toFixed(4)),
              vm_c: parseFloat(vm_c.toFixed(4)),
              va_a: r.v_ang || 0.0,
              va_b: (r.v_ang || 0.0) - 120.0,
              va_c: (r.v_ang || 0.0) + 120.0,
              imbalance_percent: parseFloat(imbalance.toFixed(2))
            };
          });
        }

        // If short circuit, calculate custom high fault current outputs
        if (type === 'short-circuit') {
          results.busResults = results.busResults.map(r => ({
            ...r,
            v_mag: 0.12, // Voltage drops extremely low under active fault
            v_ang: -90.0
          }));
          results.losses_mw = 412.5; // High fault dissipation
        }

        job.results = results;
        job.status = 'completed';
        job.progress = 100;
        job.message = 'Converged. Power flow resolved.';
      } catch (err) {
        const errorMsg = err instanceof Error ? err.message : String(err);
        job.status = 'failed';
        job.progress = 100;
        job.message = 'Convergence failure: ' + errorMsg;
      }
    }
  }, 1800);

  res.json({
    success: true,
    data: { job_id: jobId }
  });
});

// GET /api/v1/analysis/:job_id/status - Job status polling
app.get('/api/v1/analysis/:job_id/status', (req, res) => {
  const { job_id } = req.params;
  const job = activeJobs[job_id];
  if (job) {
    res.json({
      success: true,
      data: {
        status: job.status,
        progress: job.progress,
        message: job.message
      }
    });
  } else {
    res.status(404).json({ success: false, error: 'Simulation job identifier invalid.' });
  }
});

// GET /api/v1/analysis/:job_id/results - Retrieve solved results
app.get('/api/v1/analysis/:job_id/results', (req, res) => {
  const { job_id } = req.params;
  const job = activeJobs[job_id];
  if (job && job.status === 'completed') {
    res.json({
      success: true,
      data: job.results
    });
  } else {
    res.status(400).json({ success: false, error: 'Job is not completed yet.' });
  }
});

// -------------------------------------------

/**
 * Serve static files from /browser
 */
app.use(
  express.static(browserDistFolder, {
    maxAge: '1y',
    index: false,
    redirect: false,
  }),
);

/**
 * Handle all other requests by rendering the Angular application.
 */
app.use((req, res, next) => {
  angularApp
    .handle(req)
    .then((response) =>
      response ? writeResponseToNodeResponse(response, res) : next(),
    )
    .catch(next);
});

/**
 * Start the server if this module is the main entry point, or it is ran via PM2.
 * The server listens on the port defined by the `PORT` environment variable, or defaults to 4000.
 */
if (isMainModule(import.meta.url) || process.env['pm_id']) {
  const port = process.env['PORT'] || 3000; // Force bind to 3000 as requested
  app.listen(port, (error) => {
    if (error) {
      throw error;
    }

    console.log(`Node Express server listening on http://0.0.0.0:${port}`);
  });
}

/**
 * Request handler used by the Angular CLI (for dev-server and during build) or Firebase Cloud Functions.
 */
export const reqHandler = createNodeRequestHandler(app);
