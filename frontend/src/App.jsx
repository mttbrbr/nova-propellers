import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { api, apiFetch as fetch, download } from './backend.js';
import EngineeringWorkspace from './workspaces/EngineeringWorkspace.jsx';
import StudiesWorkspace from './workspaces/StudiesWorkspace.jsx';
import StructureWorkspace from './workspaces/StructureWorkspace.jsx';
import DroneWorkspace from './workspaces/DroneWorkspace.jsx';
import MarineWorkspace from './workspaces/MarineWorkspace.jsx';
import WindWorkspace from './workspaces/WindWorkspace.jsx';
import PropellerWorkspace from './workspaces/PropellerWorkspace.jsx';
import SectionNote from './workspaces/SectionNote.jsx';
import ProjectTypeChooser, { PROJECT_TYPES } from './shell/ProjectTypeChooser.jsx';
import { toggleFullscreen } from './lib/fullscreen.js';
import SettingsWorkspace from './workspaces/SettingsWorkspace.jsx';
import IntegrationsWorkspace from './workspaces/IntegrationsWorkspace.jsx';
import { RotorAnalysisStage, RotorGeometryStage, RotorResultsStage, RotorSizingStage, familyLabel, requirementDefaults } from './stages/RotorStages.jsx';
import DesignSheet, { useTargets } from './shell/DesignSheet.jsx';
import RunCard from './shell/RunCard.jsx';
import RunChooser from './shell/RunChooser.jsx';
import { formatValue } from './lib/blade.js';
import BlockWorkflows from './workspaces/BlockWorkflows.jsx';
import ComparisonsWorkspace from './workspaces/ComparisonsWorkspace.jsx';
import RotorSweep from './stages/RotorSweep.jsx';
import { Button, Notice } from './ui/controls.jsx';
import { request as backendRequest } from './backend.js';
import useExecutionMonitor from './useExecutionMonitor.js';
import AppHeader, { stages } from './shell/AppHeader.jsx';
import WorkspaceRail from './shell/WorkspaceRail.jsx';
import { SheetStage } from './shell/StageLayout.jsx';
import SizingStage from './stages/SizingStage.jsx';
import GeometryStage from './stages/GeometryStage.jsx';
import AnalysisStage from './stages/AnalysisStage.jsx';
import ResultsStage from './stages/ResultsStage.jsx';
import LibraryWorkspace from './stages/LibraryWorkspace.jsx';
import { forgetProject } from './lib/preferences.js';

const initial = {
  project_name: 'New propeller', propeller_type: 'traditional', diameter_mode: 'manual',
  thrust_target: 10, disk_loading: 220, diameter: 0.25, rpm: 5000, blades: 2,
  airfoil: 'NACA 4412', geometry_method: 'bezier',
};
const bezierDefaults = (diameter) => ({
  chord_points: [
    { x: 0, y: diameter * .105 }, { x: .32, y: diameter * .115 },
    { x: .72, y: diameter * .065 }, { x: 1, y: diameter * .018 },
  ],
  twist_points: [{ x: 0, y: 34 }, { x: .33, y: 25 }, { x: .72, y: 14 }, { x: 1, y: 7 }],
});
const stageIds = stages.map((stage) => stage.id);
const geometryFields = ['propeller_type', 'diameter', 'blades', 'airfoil', 'geometry_method', 'geometry_parameters', 'airfoil_assignments'];
const geometryKeyOf = (source) => JSON.stringify(Object.fromEntries(geometryFields.map((key) => [key, source?.[key] ?? null])));
const activeRun = (record) => Boolean(record) && ['queued', 'running', 'cancelling'].includes(record.state);

// Key-order independent JSON, used to tell whether a rotor run matches the current inputs.
const sortedValue = (value) => Array.isArray(value) ? value.map(sortedValue) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, sortedValue(value[key])])) : value;
const stableJson = (value) => JSON.stringify(sortedValue(value ?? null));

async function post(endpoint, body) {
  const response = await fetch(api(endpoint), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.detail || `HTTP error ${response.status}`);
  }
  return response;
}

// The System, Power and Dynamics sections: their own pages for drone and marine projects, a note for the others.
const SECTION_PHASES = ['system', 'power', 'dynamics', 'acoustics'];
const PROJECT_TYPES_KEY = 'nova.projectTypes';
function readProjectTypes() {
  try { return JSON.parse(localStorage.getItem(PROJECT_TYPES_KEY) || '{}') || {}; } catch { return {}; }
}
function writeProjectType(id, type) {
  try { localStorage.setItem(PROJECT_TYPES_KEY, JSON.stringify({ ...readProjectTypes(), [id]: type })); } catch { /* storage unavailable */ }
}

function App() {
  const [phase, setPhase] = useState('library');
  const [lastStage, setLastStage] = useState('sizing');
  const [inputs, setInputs] = useState(initial);
  const [bezier, setBezier] = useState(bezierDefaults(initial.diameter));
  const [laguerre, setLaguerre] = useState({
    chord_coefficients: [.02625, .0195, -.01125, -.0045],
    twist_coefficients: [34, 25, -8, 1],
  });
  const [airfoils, setAirfoils] = useState(['NACA 4412']);
  const [coordinateAirfoils, setCoordinateAirfoils] = useState([]);
  const [useAirfoilLoft, setUseAirfoilLoft] = useState(false);
  const [bezierProfileAssignments, setBezierProfileAssignments] = useState(['', '', '', '']);
  const [laguerreProfileAssignments, setLaguerreProfileAssignments] = useState([
    { radial_fraction: 0, airfoil: '' },
    { radial_fraction: 1, airfoil: '' },
  ]);
  const [loftPreview, setLoftPreview] = useState(null);
  const [computationalMethods, setComputationalMethods] = useState([]);
  const [sizing, setSizing] = useState(null);
  const [model, setModel] = useState('bemt');
  const [designMode, setDesignMode] = useState('direct');
  const [inverseSolver, setInverseSolver] = useState('bemt');
  const [inverseResult, setInverseResult] = useState(null);
  // Live preview of the editable geometry (Geometry and Analysis stages).
  const [canonical, setCanonical] = useState(null);
  const [mesh, setMesh] = useState(null);
  const [stlUrl, setStlUrl] = useState('');
  const [geometryStamp, setGeometryStamp] = useState('');
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const previewSequence = useRef(0);
  // The execution currently shown in Results; frozen with its own geometry.
  const [analyses, setAnalyses] = useState([]);
  const [resultGeometry, setResultGeometry] = useState(null);
  const [resultMesh, setResultMesh] = useState(null);
  const [resultStlUrl, setResultStlUrl] = useState('');
  const [resultContext, setResultContext] = useState(null);
  const [resultStamp, setResultStamp] = useState('');
  const [reportModel, setReportModel] = useState('');
  const resultViewGeneration = useRef(0);
  const [station, setStationValue] = useState(0.7);
  const [selectedPoint, setSelectedPoint] = useState({ curve: 'chord', index: 1 });
  const [projects, setProjects] = useState([]);
  const [selectedProject, setSelectedProject] = useState(null);
  const [libraryTab, setLibraryTab] = useState('projects');
  const [studyRequest, setStudyRequest] = useState(null);
  const [compareModels, setCompareModels] = useState([]);
  const [selectedAirfoil, setSelectedAirfoil] = useState('NACA 4412');
  const [airfoilDetail, setAirfoilDetail] = useState(null);
  const [airfoilForm, setAirfoilForm] = useState({ name: '', family: 'custom', source: 'user', notes: '' });
  const [airfoilEdit, setAirfoilEdit] = useState({ family: '', source: '', notes: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [savedId, setSavedId] = useState(null);
  const workbench = useRef(null);
  const [executionStamp, setExecutionStamp] = useState('');
  const [guidedCompatible, setGuidedCompatible] = useState(true);
  const [activeProjectId, setActiveProjectId] = useState(null);
  const [studyExecution, setStudyExecution] = useState(null);
  const [selectedStudyRun, setSelectedStudyRun] = useState(null);
  const [externalExecution, setExternalExecution] = useState(null);
  const [integrationDraft, setIntegrationDraft] = useState({});
  const [workspaceContext, setWorkspaceContext] = useState(null);
  const [slots, setSlots] = useState({});
  // Rotor family of the open simulation. The air propeller uses the native
  // propeller pipeline; the other families use rotor-engine simulations whose
  // specification is edited in the same four Design stages.
  const [rotorFamily, setRotorFamily] = useState('propeller');
  // Project type (chosen when a project is created): decides the sections of the rail. Kept in the browser per
  // project id, since the native project schema has no field for it; a project without one follows its rotor family.
  const [projectType, setProjectType] = useState('propeller');
  const [typeChooser, setTypeChooser] = useState(false);
  const [droneVehicle, setDroneVehicle] = useState(null);
  const pendingType = useRef(null);
  const [rotorCatalog, setRotorCatalog] = useState(null);
  const [rotorSpecs, setRotorSpecs] = useState({});
  const [rotorRun, setRotorRun] = useState(null);
  // Design sheet: which sections are open; the active view is `phase`.
  const [sheetTargets, sheetRef] = useTargets();
  // Run always asks which models to execute; the choice is applied, then the run starts.
  const [runChooser, setRunChooser] = useState(false);
  const [pendingRun, setPendingRun] = useState(null);
  const [blockCatalog, setBlockCatalog] = useState(null);
  const [blockSeed, setBlockSeed] = useState(null);
  const slotCallbacks = useRef({});
  // Stable callback refs: each named slot element is handed to the controller.
  const slotRef = useCallback((name) => {
    if (!slotCallbacks.current[name]) {
      slotCallbacks.current[name] = (element) => setSlots((current) => current[name] === element ? current : { ...current, [name]: element });
    }
    return slotCallbacks.current[name];
  }, []);
  const setStation = useCallback((value) => setStationValue(Math.min(1, Math.max(0, Number(value) || 0))), []);
  const trackExternalExecution = useCallback((record) => setExternalExecution((previous) => {
    if (!record || (activeRun(previous) && record.id !== previous.id)) return previous;
    return record;
  }), []);
  const trackStudyExecution = useCallback((record) => setStudyExecution((previous) => {
    if (!record || (activeRun(previous) && record.id !== previous.id)) return previous;
    return record;
  }), []);

  const payload = useMemo(() => ({
    project_name: inputs.project_name, propeller_type: inputs.propeller_type,
    thrust_target: inputs.thrust_target, rpm: inputs.rpm, diameter: inputs.diameter,
    blades: inputs.blades, airfoil: inputs.airfoil, geometry_method: inputs.geometry_method,
    geometry_parameters: inputs.geometry_method === 'bezier' ? bezier : laguerre,
    airfoil_assignments: useAirfoilLoft ? (inputs.geometry_method === 'bezier'
      ? bezier.chord_points.map((point, index) => ({ radial_fraction: point.x, airfoil: bezierProfileAssignments[index] || '' }))
      : laguerreProfileAssignments) : [],
  }), [inputs, bezier, laguerre, useAirfoilLoft, bezierProfileAssignments, laguerreProfileAssignments]);
  const geometryKey = geometryKeyOf(payload);
  const geometryCurrent = Boolean(canonical) && geometryStamp === geometryKey;
  const set = (key, value) => setInputs((current) => ({ ...current, [key]: value }));
  useEffect(() => {
    backendRequest('/v1/rotors/catalog').then(setRotorCatalog).catch(() => {});
    backendRequest('/v1/blocks/catalog').then(setBlockCatalog).catch(() => {});
  }, []);
  // The design sheet also hosts lenses that are not stages (Sweep for rotor-engine families).
  const designViews = rotorFamily === 'propeller' ? stageIds : [...stageIds, 'sweep'];
  useEffect(() => { if (phase === 'sweep' && rotorFamily === 'propeller') setPhase('results'); }, [phase, rotorFamily]);
  const rotorSpec = rotorFamily === 'propeller' || !rotorCatalog ? null : rotorSpecs[rotorFamily]
    || { ...rotorCatalog.defaults[rotorFamily], requirements: { ...requirementDefaults[rotorFamily] } };
  const setRotorSpec = (spec) => setRotorSpecs((all) => ({ ...all, [rotorFamily]: spec }));
  const rotorStale = Boolean(rotorRun && rotorSpec && stableJson(rotorRun.inputs?.spec) !== stableJson(rotorSpec));
  const chooseFamily = (family) => { if (family !== rotorFamily) { setRotorFamily(family); setRotorRun(null); } };
  const openRotor = useCallback((spec) => {
    setRotorRun(null);
    if (!spec) { setRotorFamily('propeller'); return; }
    setRotorFamily(spec.kind); setRotorSpecs((all) => ({ ...all, [spec.kind]: spec }));
  }, []);
  const run = async (action) => {
    setBusy(true); setError('');
    try { await action(); } catch (caught) { setError(caught.message); } finally { setBusy(false); }
  };
  const refresh = () => fetch(api('/propellers')).then((r) => r.ok ? r.json() : []).then(setProjects).catch(() => {});
  const refreshAirfoils = () => fetch(api('/airfoils')).then((r) => r.json()).then((rows) => {
    setAirfoils(rows.map((row) => row.name));
    const available = rows.filter((row) => row.has_coordinates).map((row) => row.name);
    setCoordinateAirfoils(available);
    setBezierProfileAssignments((current) => bezier.chord_points.map((_, index) =>
      available.includes(current[index]) ? current[index] : available[Math.min(index, available.length - 1)] || ''
    ));
    setLaguerreProfileAssignments((current) => current.map((assignment, index) => ({
      ...assignment,
      airfoil: available.includes(assignment.airfoil) ? assignment.airfoil : available[Math.min(index, available.length - 1)] || '',
    })));
  });

  useEffect(() => {
    refreshAirfoils().catch(() => {});
    fetch(api('/computational-methods')).then((r) => r.json()).then(setComputationalMethods).catch(() => {});
    refresh();
    // Bootstrap once; later refreshes are triggered explicitly after database changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!selectedAirfoil) return;
    fetch(api(`/airfoils/${encodeURIComponent(selectedAirfoil)}`)).then((response) => response.ok ? response.json() : null)
      .then((detail) => {
        setAirfoilDetail(detail);
        if (detail) setAirfoilEdit({ family: detail.family, source: detail.source, notes: detail.notes });
      }).catch(() => setAirfoilDetail(null));
  }, [selectedAirfoil]);

  const clearPreview = () => {
    previewSequence.current += 1;
    setMesh((current) => { current?.dispose(); return null; });
    setStlUrl((current) => { if (current) URL.revokeObjectURL(current); return ''; });
    setCanonical(null); setGeometryStamp(''); setPreviewError(''); setPreviewBusy(false);
  };
  const clearResult = () => {
    resultViewGeneration.current += 1;
    setAnalyses([]); setResultGeometry(null); setResultContext(null); setResultStamp('');
    setResultMesh((current) => { current?.dispose(); return null; });
    setResultStlUrl((current) => { if (current) URL.revokeObjectURL(current); return ''; });
  };

  // Regenerate the preview shortly after geometry edits; stale responses are dropped.
  const generatePreview = useCallback(async (body, key) => {
    const sequence = ++previewSequence.current;
    setPreviewBusy(true);
    try {
      const result = await (await post('/geometries', body)).json();
      const blob = await (await post('/geometries/stl', body)).blob();
      const parsed = new STLLoader().parse(await blob.arrayBuffer());
      if (sequence !== previewSequence.current) { parsed.dispose(); return; }
      setMesh((current) => { current?.dispose(); return parsed; });
      setStlUrl((current) => { if (current) URL.revokeObjectURL(current); return URL.createObjectURL(blob); });
      setCanonical(result.geometry); setGeometryStamp(key); setSavedId(null); setPreviewError('');
    } catch (caught) {
      if (sequence === previewSequence.current) setPreviewError(caught.message);
    } finally {
      if (sequence === previewSequence.current) setPreviewBusy(false);
    }
  }, []);
  useEffect(() => {
    // The design sheet keeps every stage at hand, so the preview follows edits in any of them; the drone and propeller
    // sections use the blade too, so a project opened straight into one of them (e.g. back from an optimisation) gets it.
    const bladeSections = SECTION_PHASES.includes(phase) || phase === 'structure';
    if (!(stageIds.includes(phase) || bladeSections) || rotorFamily !== 'propeller' || geometryStamp === geometryKey) return undefined;
    const timer = window.setTimeout(() => generatePreview(payload, geometryKey), geometryStamp ? 350 : 0);
    return () => window.clearTimeout(timer);
    // The geometry key captures every field that changes the generated blade.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, geometryKey, geometryStamp, rotorFamily]);

  const estimate = () => run(async () => {
    const result = await (await post('/sizing/actuator-disk', {
      thrust_target: inputs.thrust_target, disk_loading: inputs.disk_loading,
    })).json();
    setSizing(result); set('diameter', result.diameter_m); setBezier(bezierDefaults(result.diameter_m));
  });

  const optimizeGeometry = () => run(async () => {
    const result = await workbench.current.optimize(inverseSolver, inverseSolver === 'vlm' ? 100 : 180);
    setInverseResult(result);
  });
  const applyInverseResult = () => {
    if (!inverseResult) return;
    setBezier(inverseResult.geometry_parameters);
    set('geometry_method', 'bezier');
    setInverseResult(null);
  };

  const setBezierPointCount = (curve, requestedCount) => {
    const count = Math.max(2, Math.min(10, Number(requestedCount) || 2));
    const key = `${curve}_points`;
    const previous = bezier[key];
    if (count === previous.length) return;
    const sample = (x) => {
      const right = previous.findIndex((point) => point.x >= x);
      if (right <= 0) return previous[0].y;
      const left = right - 1;
      const weight = (x - previous[left].x) / Math.max(previous[right].x - previous[left].x, 1e-9);
      return previous[left].y * (1 - weight) + previous[right].y * weight;
    };
    const points = Array.from({ length: count }, (_, index) => {
      const x = index / (count - 1);
      return { x, y: sample(x) };
    });
    setBezier({ ...bezier, [key]: points });
    if (curve === 'chord') {
      setBezierProfileAssignments(points.map((point) => {
        const nearest = previous.reduce(
          (best, candidate, index) => Math.abs(candidate.x - point.x) < best.distance ? { index, distance: Math.abs(candidate.x - point.x) } : best,
          { index: 0, distance: Infinity },
        );
        return bezierProfileAssignments[nearest.index] || coordinateAirfoils[0] || '';
      }));
    }
    setInverseResult(null);
  };

  const importDatFile = (file) => run(async () => {
    const content = await file.text();
    const name = file.name.replace(/\.dat$/i, '');
    const result = await (await post('/airfoils/import-dat', { name, content })).json();
    await refreshAirfoils();
    setSelectedAirfoil(result.airfoil.name);
    setLibraryTab('airfoils');
  });

  const previewLoft = () => run(async () => {
    const assignments = inputs.geometry_method === 'bezier'
      ? bezier.chord_points.map((point, index) => ({ radial_fraction: point.x, airfoil: bezierProfileAssignments[index] || '' }))
      : laguerreProfileAssignments;
    const result = await (await post('/airfoils/loft', { assignments, radial_fraction: 0.5, method: 'linear' })).json();
    setLoftPreview(result.coordinates);
  });

  const addLaguerreProfileStation = () => {
    if (laguerreProfileAssignments.length >= 10) return;
    const sorted = [...laguerreProfileAssignments].sort((a, b) => a.radial_fraction - b.radial_fraction);
    const gaps = sorted.slice(0, -1).map((item, index) => sorted[index + 1].radial_fraction - item.radial_fraction);
    const index = gaps.indexOf(Math.max(...gaps));
    const radial_fraction = (sorted[index].radial_fraction + sorted[index + 1].radial_fraction) / 2;
    setLaguerreProfileAssignments([...sorted, { radial_fraction, airfoil: sorted[index].airfoil || coordinateAirfoils[0] || '' }]
      .sort((a, b) => a.radial_fraction - b.radial_fraction));
    setLoftPreview(null);
  };
  const updateLaguerreProfileStation = (index, patch) => {
    setLaguerreProfileAssignments((current) => current.map((assignment, itemIndex) => itemIndex === index ? { ...assignment, ...patch } : assignment)
      .sort((a, b) => a.radial_fraction - b.radial_fraction));
    setLoftPreview(null);
  };

  const receiveResult = async (result, snapshot, runId, stamp, caseIndex = null, runContext = null) => {
    const generation = ++resultViewGeneration.current;
    setResultContext({ runId, run: runContext, simulationName: runContext?.simulation_name || (caseIndex != null ? 'Parameter study' : 'Unassigned execution'),
      simulationRevision: runContext?.simulation_revision, models: [...new Set(result.analyses.map((a) => a.model))], rpm: snapshot.rpm, caseIndex, studyCase: runContext?.study_case });
    setResultStamp(stamp);
    setResultGeometry(result.geometry);
    setAnalyses(result.analyses); setReportModel(result.analyses[0]?.node_id || result.analyses[0]?.model || '');
    setSavedId(null);
    setResultMesh((current) => { current?.dispose(); return null; });
    setResultStlUrl((current) => { if (current) URL.revokeObjectURL(current); return ''; });
    if (!result.geometry) return;
    const response = await fetch(api(caseIndex == null ? `/v1/runs/${runId}/stl` : `/v1/runs/${runId}/cases/${caseIndex}/stl`));
    const blob = await response.blob();
    const buffer = await blob.arrayBuffer();
    if (generation !== resultViewGeneration.current) return;
    setResultMesh(new STLLoader().parse(buffer));
    setResultStlUrl(URL.createObjectURL(blob));
  };
  const openDraft = (stored) => {
    clearResult(); clearPreview();
    setDesignMode('direct'); setLoftPreview(null);
    setInputs((current) => ({ ...current, ...stored }));
    if (stored.geometry_method === 'bezier') setBezier(stored.geometry_parameters);
    if (stored.geometry_method === 'laguerre') setLaguerre(stored.geometry_parameters);
    setUseAirfoilLoft(Boolean(stored.airfoil_assignments?.length));
    if (stored.airfoil_assignments?.length) {
      setBezierProfileAssignments(stored.airfoil_assignments.map((a) => a.airfoil));
      setLaguerreProfileAssignments(stored.airfoil_assignments);
    }
    setSizing(null); setInverseResult(null); setSelectedProject(null); setSavedId(null);
  };

  const save = () => run(async () => {
    const result = await (await post('/projects', {
      project_name: inputs.project_name, inputs: payload, geometry: canonical, analyses,
    })).json();
    setSavedId(result.id); refresh();
  });

  const open = (id) => run(async () => {
    const detail = await (await fetch(api(`/propellers/${id}`))).json();
    workbench.current?.reset();
    setSizing(null); setInverseResult(null); setDesignMode('direct'); clearPreview();
    const stored = detail.payload;
    setInputs((current) => ({ ...current, ...stored, project_name: detail.project_name }));
    if (stored.geometry_method === 'bezier') setBezier(stored.geometry_parameters);
    if (stored.geometry_method === 'laguerre') setLaguerre(stored.geometry_parameters);
    if (stored.airfoil_assignments?.length) {
      setUseAirfoilLoft(true);
      if (stored.geometry_method === 'bezier') {
        const sorted = [...stored.airfoil_assignments].sort((a, b) => a.radial_fraction - b.radial_fraction);
        setBezierProfileAssignments(sorted.map((assignment) => assignment.airfoil));
      } else {
        setLaguerreProfileAssignments(stored.airfoil_assignments);
      }
    } else {
      setUseAirfoilLoft(false);
    }
    setSavedId(id); setSelectedProject(detail);
  });

  const remove = async (id) => { await fetch(api(`/propellers/${id}`), { method: 'DELETE' }); refresh(); };
  const createAirfoil = () => run(async () => {
    const response = await post('/airfoils', {
      name: airfoilForm.name, family: airfoilForm.family, source: airfoilForm.source,
      notes: airfoilForm.notes, camber: 0, thickness: 0.12,
    });
    const detail = await response.json();
    setAirfoils((current) => [...new Set([...current, detail.name])].sort());
    setSelectedAirfoil(detail.name); setAirfoilForm({ name: '', family: 'custom', source: 'user', notes: '' });
  });
  const updateAirfoil = () => run(async () => {
    const response = await fetch(api(`/airfoils/${encodeURIComponent(selectedAirfoil)}`), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: selectedAirfoil, ...airfoilEdit, camber: airfoilDetail.camber, thickness: airfoilDetail.thickness }),
    });
    if (!response.ok) throw new Error('Airfoil update failed');
    const updated = await response.json();
    setAirfoilDetail((current) => ({ ...current, ...updated }));
  });
  const deleteAirfoil = () => run(async () => {
    const response = await fetch(api(`/airfoils/${encodeURIComponent(selectedAirfoil)}`), { method: 'DELETE' });
    if (!response.ok) throw new Error('Airfoil deletion failed');
    const remaining = airfoils.filter((name) => name !== selectedAirfoil);
    setAirfoils(remaining); setSelectedAirfoil(remaining[0] || ''); setAirfoilDetail(null);
    await refreshAirfoils();
  });

  const workspace = stageIds.includes(phase) || phase === 'sweep' ? 'design' : phase === 'integrations' ? 'settings' : phase;
  const go = (target) => {
    let id = target === 'design' ? lastStage : target;
    if (!guidedCompatible && ['sizing', 'geometry', 'analysis'].includes(id)) id = 'workflow';
    if (stageIds.includes(id)) setLastStage(id);
    setPhase(id);
  };
  const onSection = (id) => go(id);
  const openWorkflow = (workflow) => { setBlockSeed({ workflow, nonce: Date.now() }); go('workflow'); };
  // An optimum applied (from the workflow or from the advice kept in a section): reopen the version holding it (a new
  // one when the run version was locked) and its section.
  const appliedOptimum = async (out) => {
    const projectId = workbench.current?.projectId();
    if (projectId) await workbench.current.openProjectById(projectId, out.simulation_id);
    if (out.origin?.view) go(out.origin.view);
  };
  const sectionLinks = { onOpenWorkflow: openWorkflow, onShowWorkflow: () => go('workflow'), onApplied: appliedOptimum };
  const chooseModel = (value) => { setModel(value); workbench.current?.setModel(value); };
  const resetProject = async () => {
    if (!await workbench.current?.guard()) return false;
    workbench.current?.reset();
    openDraft({ ...initial, geometry_parameters: bezierDefaults(initial.diameter), airfoil_assignments: [] });
    setModel('bemt'); setGuidedCompatible(true); setLastStage('sizing'); setPhase('sizing');
    return true;
  };
  const newProject = () => setTypeChooser(true);
  const createProject = async ({ type, vehicle }) => {
    setTypeChooser(false);
    if (!await resetProject()) return;
    const chosen = PROJECT_TYPES.find((t) => t.id === type);
    chooseFamily(chosen.family);
    setProjectType(type); pendingType.current = type;
    setDroneVehicle(type === 'drone' ? vehicle : null);
    if (type === 'drone' || type === 'marine') setPhase('system');
    else if (type === 'workflow') setPhase('workflow');
  };

  useEffect(() => {
    if (!activeProjectId) return;
    const stored = readProjectTypes();
    if (pendingType.current) {  // a project created with a type was just saved
      writeProjectType(activeProjectId, pendingType.current); pendingType.current = null; return;
    }
    setProjectType(stored[activeProjectId] || (rotorFamily === 'propeller' ? 'propeller' : rotorFamily));
    // the rotor family of an opened project is set by the workspace controller in the same update
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProjectId]);

  useExecutionMonitor(studyExecution, setStudyExecution, setError);
  useExecutionMonitor(externalExecution, setExternalExecution, setError);

  const nativeRun = activeRun(studyExecution) ? studyExecution : activeRun(externalExecution) ? externalExecution : workspaceContext?.activeRun;
  const runActive = activeRun(nativeRun);
  const runDisabled = busy || Boolean(workspaceContext?.busy) || !workspaceContext?.ready;
  const defaultSimulation = (geometryDefinition) => openDraft({ ...initial, project_name: inputs.project_name, ...(geometryDefinition || Object.fromEntries(geometryFields.map((key) => [key, payload[key]]))) });
  const executeRun = (main = model, extra = []) => run(async () => {
    await workbench.current.execute();
    // Extra models run on the same frozen simulation after the main run.
    if (extra.length) trackStudyExecution(await workbench.current.solverComparison([main, ...extra]));
  });
  const handleRun = () => {
    if (runActive || runDisabled) return;
    // Customized graphs carry their own analysis nodes; they run as configured.
    if (rotorFamily === 'propeller' && !guidedCompatible) { executeRun(); return; }
    setRunChooser(true);
  };
  const confirmRun = (selection) => {
    setRunChooser(false);
    if (rotorFamily === 'propeller') {
      const [main, ...extra] = selection;
      chooseModel(main); setCompareModels(extra);
      setPendingRun({ kind: 'propeller', main, extra });
    } else if (rotorFamily === 'vawt') {
      setRotorSpec({ ...rotorSpec, method: selection[0] });
      setPendingRun({ kind: 'vawt', method: selection[0] });
    } else {
      setPendingRun({ kind: 'rotor' });
    }
  };
  // Start only once the chosen model reached the workspace controller.
  useEffect(() => {
    if (!pendingRun) return;
    if (pendingRun.kind === 'propeller' && model !== pendingRun.main) return;
    if (pendingRun.kind === 'vawt' && rotorSpec?.method !== pendingRun.method) return;
    const next = pendingRun;
    setPendingRun(null);
    executeRun(next.main, next.extra || []);
    // executeRun reads the latest controller through its ref.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingRun, model, rotorSpec]);
  const openSavedProject = (id, simulationId = null) => { workbench.current?.openProjectById(id, simulationId); go('design'); };
  const compareProjects = (ids) => { setStudyRequest({ type: 'design', projectIds: ids, nonce: Date.now() }); go('studies'); };
  const deleteProjects = async (ids) => {
    for (const id of ids) {
      await fetch(api(`/v2/projects/${id}`), { method: 'DELETE' });
      forgetProject(id);
    }
    if (ids.includes(workbench.current?.projectId())) {
      workbench.current.reset();
      openDraft({ ...initial, geometry_parameters: bezierDefaults(initial.diameter), airfoil_assignments: [] });
      setModel('bemt'); setGuidedCompatible(true);
    }
    await workbench.current?.refresh();
  };
  const handleCancel = () => run(() => nativeRun.study || nativeRun.comparison || nativeRun.external_job
    ? fetch(api(`/v1/runs/${nativeRun.id}/cancel`), { method: 'POST' }) : workbench.current.cancel());
  const handleSave = () => { if (!runDisabled) workbench.current?.save(); };

  // Keyboard shortcuts; handlers are read through a ref so the listener is installed once.
  const shortcuts = useRef({});
  useEffect(() => { shortcuts.current = { handleRun, handleSave, go, phase, designViews, setStation, station }; });
  useEffect(() => {
    const onKey = (event) => {
      const actions = shortcuts.current;
      const typing = event.target.closest?.('input, select, textarea, [role="slider"]');
      const workflowScreen = actions.phase === 'workflow'; // the block editor owns Ctrl+Enter and Ctrl+S there
      if (event.key === 'F11') { event.preventDefault(); toggleFullscreen().catch(() => {}); }
      else if ((event.ctrlKey || event.metaKey) && event.key === ',') { event.preventDefault(); actions.go('settings'); }
      else if (workflowScreen && (event.ctrlKey || event.metaKey) && ['enter', 's'].includes(event.key.toLowerCase())) return;
      else if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { if (actions.designViews.includes(actions.phase)) { event.preventDefault(); actions.handleRun(); } }
      else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); actions.handleSave(); }
      else if (event.altKey && ['1', '2', '3', '4'].includes(event.key)) { event.preventDefault(); actions.go(stageIds[Number(event.key) - 1]); }
      else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'p') { event.preventDefault(); window.dispatchEvent(new Event('nova:open-project-picker')); }
      else if (!typing && ['ArrowLeft', 'ArrowRight'].includes(event.key) && ['geometry', 'results'].includes(actions.phase)) {
        event.preventDefault();
        actions.setStation(Math.round((actions.station + (event.key === 'ArrowRight' ? 0.05 : -0.05)) * 100) / 100);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  // Opening Results without a loaded run shows the latest run of the simulation.
  const latestRun = workspaceContext?.lastRun;
  useEffect(() => {
    if (phase !== 'results' || !latestRun) return;
    if (rotorFamily === 'propeller' ? !analyses.length : !rotorRun) workbench.current?.openRun(latestRun);
  }, [phase, analyses.length, latestRun, rotorFamily, rotorRun]);

  const exportResultStl = () => {
    if (!resultStlUrl) return;
    const link = document.createElement('a'); link.href = resultStlUrl; link.download = 'nova_result_geometry.stl'; link.click();
  };

  // ---- Design workspace: every stage mounted in the design sheet --------------
  const rotorMode = rotorFamily !== 'propeller';
  const stageElements = rotorMode ? (rotorSpec ? {
    sizing: <RotorSizingStage family={rotorFamily} spec={rotorSpec} setSpec={setRotorSpec} catalog={rotorCatalog}
      projectName={inputs.project_name} onProjectName={(v) => set('project_name', v)} onContinue={() => go('geometry')} />,
    geometry: <RotorGeometryStage family={rotorFamily} spec={rotorSpec} setSpec={setRotorSpec} catalog={rotorCatalog} onContinue={() => go('analysis')} />,
    analysis: <RotorAnalysisStage family={rotorFamily} spec={rotorSpec} setSpec={setRotorSpec} catalog={rotorCatalog} onRun={handleRun} runDisabled={runDisabled || runActive} />,
    results: <RotorResultsStage family={rotorFamily} run={rotorRun} stale={rotorStale}
      runs={(workspaceContext?.simulationRuns || []).filter((r) => r.simulation_kind === 'rotor')} onRun={handleRun} runDisabled={runDisabled || runActive} onNavigate={go} />,
  } : null) : {
    sizing: <SizingStage inputs={inputs} set={set} sizing={sizing} onEstimate={estimate} busy={busy} onContinue={() => go('geometry')} />,
    geometry: <GeometryStage g={{
      inputs, set, airfoils, coordinateAirfoils, bezier, setBezier, laguerre, setLaguerre, designMode, setDesignMode, setBezierPointCount,
      useAirfoilLoft, setUseAirfoilLoft, bezierProfileAssignments, setBezierProfileAssignments, laguerreProfileAssignments, updateLaguerreProfileStation,
      removeLaguerreStation: (index) => setLaguerreProfileAssignments((current) => current.filter((_, itemIndex) => itemIndex !== index)),
      addLaguerreProfileStation, previewLoft, loftPreview, setLoftPreview, inverseSolver, setInverseSolver, inverseResult, optimize: optimizeGeometry,
      applyInverse: applyInverseResult, clearInverse: () => setInverseResult(null), methods: computationalMethods, busy, slotRef,
      preview: { canonical, mesh, busy: previewBusy, error: previewError, stlUrl }, published: workspaceContext?.geometry, station, setStation, selectedPoint, setSelectedPoint,
    }} />,
    analysis: <AnalysisStage a={{
      // Guided workflows have a single analysis node driven by the local model state.
      inputs, set, model, chooseModel, setCorrection: (key, value) => workbench.current?.setCorrection(key, value), methods: computationalMethods, context: workspaceContext, slotRef, station,
      preview: { canonical, mesh, busy: previewBusy }, openRun: (record) => workbench.current?.openRun(record), onRun: handleRun, runDisabled: runDisabled || runActive,
      onCompare: () => { setStudyRequest({ type: 'solver', nonce: Date.now() }); go('studies'); }, compareModels, setCompareModels,
    }} />,
    results: <ResultsStage r={{
      analyses, context: workspaceContext, resultContext, station, setStation, reportModel, setReportModel, resultGeometry, resultMesh, previewMesh: mesh, resultStlUrl,
      openRun: (record) => workbench.current?.openRun(record), exportCsv: (id) => run(() => download(`/v1/runs/${id}/results.csv`, 'performance.csv')), exportStl: exportResultStl,
      onRun: handleRun, runDisabled: runDisabled || runActive, onNavigate: go, projectName: inputs.project_name,
    }} />,
  };

  const short = (value, digits = 3) => value == null || Number.isNaN(Number(value)) ? '—' : formatValue(Number(value), digits);
  const timeOf = (record) => record?.created_at ? new Date(record.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
  const lastPropellerRun = workspaceContext?.lastRun;
  const propellerPerformance = lastPropellerRun?.result?.analyses?.[0]?.performance;
  const rotorBest = rotorRun?.result?.curve?.optimum;
  const rotorResult = rotorRun?.result?.analysis;
  let sections;
  if (rotorMode && rotorSpec) {
    const g = rotorSpec.geometry, op = rotorSpec.operating || {}, req = rotorSpec.requirements || {};
    const activeCorrections = Object.values(rotorSpec.corrections || {}).filter((v) => v && v !== 'none').length;
    const turbineFamily = rotorFamily === 'hawt' || rotorFamily === 'vawt';
    sections = [
      ['sizing', 'Sizing', `${familyLabel[rotorFamily]} · ${rotorFamily === 'marine' ? `Tₑ ${short((req.effective_thrust_n || 0) / 1000)} kN at ${short(req.ship_speed_m_s)} m/s` : `${short((req.rated_power_w || 0) / 1000)} kW at ${short(req.rated_wind_m_s)} m/s`}`, 'ok'],
      ['geometry', 'Geometry', rotorFamily === 'vawt' ? `R ${short(g.radius_m)} · H ${short(g.height_m)} · c ${short(g.chord_m)} m · ${g.blades} blades`
        : rotorFamily === 'marine' ? `Ø ${short(g.diameter_m)} m · Z ${g.blades} · AE/A0 ${short(g.area_ratio)} · P/D ${short(g.pitch_ratio)}`
          : `R ${short(g.radius_m)} m · ${g.blades} blades · ${rotorSpec.section?.name || ''}`, 'ok'],
      ['analysis', 'Analysis', `${rotorFamily === 'vawt' ? (rotorCatalog?.vawt_methods.find((m) => m.id === rotorSpec.method)?.label.split(' (')[0] || rotorSpec.method) : ({ lifting_line: 'Lifting line', lifting_surface: 'Lifting surface' }[rotorSpec.method] || 'BEMT')} · ${activeCorrections} corrections · ${turbineFamily ? `${short(op.velocity_m_s)} m/s · λ ${short(op.tip_speed_ratio)}` : `${short(op.rpm)} rpm · J ${short(op.advance_ratio)}`}`, 'ok'],
      ['results', 'Results', rotorRun ? `Run ${timeOf(rotorRun)} · ${rotorBest ? `${rotorBest.quantity === 'CP' ? 'Cp' : 'η'} max ${short(rotorBest.value)}` : rotorRun.state}${rotorStale ? ' · out of date' : ''}` : 'Not run yet', rotorRun ? (rotorStale ? 'warn' : 'ok') : 'muted'],
    ];
  } else {
    const asset = workspaceContext?.selectedAsset;
    sections = [
      ['sizing', 'Sizing', `Air propeller · Ø ${short(inputs.diameter)} m · T ${short(inputs.thrust_target)} N`, Number(inputs.diameter) > 0 ? 'ok' : 'warn'],
      ['geometry', 'Geometry', `${inputs.geometry_method === 'bezier' ? 'Bézier' : 'Laguerre'} · ${inputs.blades} blades · ${inputs.airfoil}${previewError ? ' · preview error' : ''}`,
        previewError ? 'err' : geometryCurrent ? 'ok' : 'muted'],
      ['analysis', 'Analysis', `${[model, ...compareModels.filter((id) => id !== model)].map((id) => id.toUpperCase()).join(' + ')}${model === 'bemt' ? ` · ${Object.values(workspaceContext?.corrections || { a: 'prandtl', b: 'prandtl' }).filter((v) => v !== 'none').length} corrections` : ''} · ${short(inputs.rpm, 4)} rpm · ${asset ? asset.filename : 'no polars selected'}`,
        model === 'bemt' && !asset ? 'warn' : 'ok'],
      ['results', 'Results', lastPropellerRun ? `Run ${timeOf(lastPropellerRun)} · T ${short(propellerPerformance?.thrust_n)} N${workspaceContext?.lastRunStale ? ' · out of date' : ''}` : 'Not run yet',
        lastPropellerRun ? (workspaceContext?.lastRunStale ? 'warn' : 'ok') : 'muted'],
    ];
  }
  if (rotorMode) sections.push(['sweep', 'Sweep', 'Vary one input and read the response', 'muted']);
  sections = sections.map(([id, label, summary, tone], index) => ({ id, label, summary, tone, key: String(index + 1), noInputs: id === 'sweep' }));
  const runCard = phase === 'results' ? null : rotorMode
    ? <RunCard when={rotorRun ? timeOf(rotorRun) : ''} stale={rotorStale} onOpen={rotorRun ? () => go('results') : null} onRun={handleRun} runDisabled={runDisabled || runActive}
      metrics={rotorResult ? (rotorFamily === 'hawt' || rotorFamily === 'vawt'
        ? [['Power', short(rotorResult.performance.power_w, 4), 'W'], ['Cp', short(rotorResult.coefficients.CP)], ['Cp max', short(rotorBest?.value)]]
        : [['Thrust', short(rotorResult.performance.thrust_n, 4), 'N'], ['KT', short(rotorResult.coefficients.KT)], ['η', short(rotorResult.coefficients.efficiency)]]) : null} />
    : <RunCard when={timeOf(lastPropellerRun)} stale={workspaceContext?.lastRunStale} staleDetail={workspaceContext?.changedSinceRun?.join(', ')}
      onOpen={lastPropellerRun ? () => go('results') : null} onRun={handleRun} runDisabled={runDisabled || runActive}
      metrics={propellerPerformance ? [['Thrust', short(propellerPerformance.thrust_n, 4), 'N'], ['Power', short(propellerPerformance.power_w, 4), 'W'], ['FoM', short(propellerPerformance.efficiency)]] : null} />;
  const adoptSweep = (path, value) => {
    const [group, key] = path.split('.');
    setRotorSpec({ ...rotorSpec, [group]: { ...rotorSpec[group], [key]: value } });
    go(group === 'geometry' ? 'geometry' : 'analysis');
  };

  const sweepLens = phase === 'sweep' && rotorMode && rotorSpec && rotorCatalog
    ? <RotorSweep key={rotorFamily} family={rotorFamily} spec={rotorSpec} catalog={rotorCatalog} presets={blockCatalog?.constraint_presets}
      targets={{ content: sheetTargets.content, side: sheetTargets.side }} onAdopt={adoptSweep}
      onOpenWorkflow={(workflow) => { setBlockSeed({ workflow, nonce: Date.now() }); go('workflow'); }} /> : null;
  // A finished run opens its results only while the Rotor section is on screen: a user who moved to another page while it
  // ran stays there (the run is saved and its card links to the results).
  const showRunResults = () => { const now = shortcuts.current.phase ?? phase; if (designViews.includes(now)) go('results'); };
  const lockNotice = <Notice role="status" action={<Button className="!h-7 !px-2.5" disabled={runDisabled || runActive} onClick={() => workbench.current?.newVersion()}>New version</Button>}>
    Version {workspaceContext?.version || ''} has been run, so its geometry is locked. You can still run it with other speeds or models; a new version copies this geometry and unlocks editing.</Notice>;
  const sheetStages = designViews.includes(phase) && stageElements ? stageIds.map((id) => <SheetStage key={`${rotorFamily}-${id}`} stage={id} active={phase === id} lock={workspaceContext?.simulationLocked && (id === 'sizing' || id === 'geometry') ? lockNotice : null}
    targets={{ inputs: sheetTargets[`inputs:${id}`], content: sheetTargets.content, side: sheetTargets.side }}>{stageElements[id]}</SheetStage>) : null;
  let body;
  if (designViews.includes(phase)) body = !stageElements
    ? <div className="grid flex-1 place-items-center text-[13px] text-nv-muted">Loading rotor models…</div>
    : <DesignSheet sections={sections} active={phase} onSection={onSection} targetRef={sheetRef} runCard={runCard} />;
  else if (phase === 'comparisons') body = <ComparisonsWorkspace onOpenRun={(record) => run(async () => {
    await workbench.current?.openProjectById(record.project_id, record.simulation_id);
    workbench.current?.openRun(record); go('results');
  })} />;
  // an external simulation (PyWake, OpenFAST) keeps its case editor in the Workflow section; the others use the block canvas
  else if (phase === 'workflow' && ['pywake', 'openfast'].includes(workspaceContext?.kind)) body = <div ref={slotRef('graph')} className="flex min-h-0 flex-1 flex-col overflow-auto" />;
  else if (phase === 'workflow') body = <BlockWorkflows seed={blockSeed} onOpenSettings={() => go('settings')} onApplied={appliedOptimum} />;
  else if (phase === 'structure' && projectType === 'drone') body = <DroneWorkspace key={workspaceContext?.simulation?.id || 'none'} context={workspaceContext}
    view="structure" canonical={canonical || workspaceContext?.geometry} airfoil={inputs.airfoil} initialVehicle={droneVehicle} onOpenPropeller={() => go('design')}
    {...sectionLinks} />;
  else if (phase === 'structure') body = <StructureWorkspace context={workspaceContext} />;
  else if (SECTION_PHASES.includes(phase) && projectType === 'drone') body = <DroneWorkspace key={workspaceContext?.simulation?.id || 'none'} context={workspaceContext}
    view={phase} canonical={canonical || workspaceContext?.geometry} airfoil={inputs.airfoil} initialVehicle={droneVehicle} onOpenPropeller={() => go('design')}
    {...sectionLinks} />;
  else if (SECTION_PHASES.includes(phase) && phase !== 'acoustics' && projectType === 'marine') body = <MarineWorkspace key={workspaceContext?.simulation?.id || 'none'} context={workspaceContext}
    view={phase} {...sectionLinks} />;
  else if (SECTION_PHASES.includes(phase) && (projectType === 'hawt' || (projectType === 'vawt' && phase !== 'acoustics'))) body = <WindWorkspace key={workspaceContext?.simulation?.id || 'none'}
    context={workspaceContext} view={phase} {...sectionLinks} />;
  else if (SECTION_PHASES.includes(phase) && projectType === 'propeller') body = <PropellerWorkspace key={workspaceContext?.simulation?.id || 'none'}
    context={workspaceContext} view={phase} canonical={canonical || workspaceContext?.geometry} airfoil={inputs.airfoil} />;
  else if (SECTION_PHASES.includes(phase)) body = <SectionNote projectType={projectType} section={phase}
    onOpenTemplate={(id) => backendRequest(`/v1/blocks/templates/${id}`).then(openWorkflow).catch((e) => setError(e.message))} />;
  else if (phase === 'studies') body = <StudiesWorkspace projectId={activeProjectId} projectControls={workbench} methods={computationalMethods} studyRequest={studyRequest}
    onOpenSource={(record) => { workbench.current?.openProjectById(record.project_id, record.simulation_id); go('analysis'); }}
    configurationBusy={busy || workspaceContext?.busy || !workspaceContext?.ready} selectedRun={selectedStudyRun} activeStudy={studyExecution} onExecutionChange={trackStudyExecution}
    onInverseDesign={() => { setDesignMode('inverse'); go('geometry'); }}
    onInspect={(result, snapshot, runId, index, runContext) => { receiveResult(result, snapshot, runId, `study:${runId}:${index}`, index, runContext).catch((e) => setError(e.message)); go('results'); }} />;
  else if (phase === 'settings') body = <SettingsWorkspace onOpenLegacy={() => go('integrations')} />;
  else if (phase === 'integrations') body = <div className="min-h-0 flex-1 overflow-auto"><IntegrationsWorkspace activeExecution={externalExecution} onExecutionChange={trackExternalExecution} draft={integrationDraft} onDraftChange={setIntegrationDraft} /></div>;
  else body = <LibraryWorkspace l={{
    tab: libraryTab, setTab: setLibraryTab, methods: computationalMethods,
    currentProjectId: activeProjectId, openProject: openSavedProject, compareProjects, deleteProjects, newProject,
    exportProject: (row) => run(() => download(`/v2/projects/${row.id}/archive`, `${row.name}.nova`)),
    importProject: (file) => workbench.current?.importArchive(file),
    configure: (id) => { if (guidedCompatible) chooseModel(id); go('analysis'); },
    airfoils, selectedAirfoil, setSelectedAirfoil, airfoilDetail, airfoilForm, setAirfoilForm, airfoilEdit, setAirfoilEdit,
    importDat: importDatFile, createAirfoil, updateAirfoil, deleteAirfoil, busy,
    projects, selectedProject, open, remove, save, savedId, geometryCurrent,
    downloadStl: (item) => run(() => download(`/propellers/${item.id}/stl`, `${item.project_name}.stl`)),
  }} />;

  return <div className="flex min-h-screen flex-col bg-nv-canvas text-nv-ink xl:h-screen xl:overflow-hidden">
    <AppHeader context={workspaceContext} projectSlot={slotRef('projectSelector')} simulationSlot={slotRef('simulationSelector')} manageSlot={slotRef('manage')} menuSlot={slotRef('menu')}
      onSave={handleSave} saveDisabled={runDisabled} run={runActive ? nativeRun : null} onRun={designViews.includes(phase) ? handleRun : null} onCancel={handleCancel} runDisabled={runDisabled}
      onNewProject={newProject} onCloseProject={resetProject} onOpenSettings={() => go('settings')} onToggleFullscreen={() => toggleFullscreen().catch(() => {})} projectActionsDisabled={busy || Boolean(workspaceContext?.busy)} />
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <WorkspaceRail workspace={workspace} onSelect={go} projectType={projectType} />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {phase === 'results' && analyses.length > 0 && resultStamp && executionStamp && resultStamp !== executionStamp && !resultStamp.startsWith('study:') &&
          <p className="m-0 border-b border-nv-warn/30 bg-nv-warn/10 px-6 py-2 text-xs text-nv-warn-ink">These results belong to an earlier configuration; the current inputs have changed since this run.</p>}
        {body}
        {sheetStages}
        {sweepLens}
      </div>
    </div>
    <EngineeringWorkspace ref={workbench} inputs={payload} model={model}
      onResult={receiveResult} onOpen={openDraft} onProjectChange={setActiveProjectId} onConfigChange={setExecutionStamp} onCompatibility={setGuidedCompatible} onAdvanced={() => setPhase('workflow')}
      onNewDraft={defaultSimulation} onContextChange={setWorkspaceContext} onLoadedModel={setModel} onShowResults={showRunResults}
      onShowStudies={(record) => { setSelectedStudyRun(record || null); go('studies'); }} onBrowseProjects={() => { setLibraryTab('projects'); go('library'); }} uiBusy={busy} slots={slots}
      rotorFamily={rotorFamily} rotorSpec={rotorSpec} onRotorOpen={openRotor} onRotorResult={(record) => { setRotorRun(record); showRunResults(); }} />
    {typeChooser && <ProjectTypeChooser initial={projectType} onCancel={() => setTypeChooser(false)} onConfirm={(choice) => createProject(choice).catch((e) => setError(e.message))} />}
    {runChooser && <RunChooser family={rotorFamily} title={workspaceContext?.simulationName || inputs.project_name}
      methods={(computationalMethods.length ? computationalMethods : [{ id: 'bemt', name: 'BEMT', fidelity: 'preliminary' }, { id: 'llt', name: 'LLT', fidelity: 'preliminary' },
        { id: 'vlm', name: 'VLM', fidelity: 'experimental' }, { id: 'bem', name: 'BEM', fidelity: 'experimental' }]).filter((m) => m.role !== 'sizing_reference' && m.id !== 'actuator_disk')}
      vawtMethods={rotorCatalog?.vawt_methods || []} polarsMissing={rotorFamily === 'propeller' && !workspaceContext?.selectedAsset}
      initial={rotorFamily === 'propeller' ? [model, ...compareModels.filter((id) => id !== model)] : rotorFamily === 'vawt' ? [rotorSpec?.method] : ['bemt']}
      onCancel={() => setRunChooser(false)} onConfirm={confirmRun} />}
    <div className="pointer-events-none fixed bottom-4 left-4 z-50 flex w-[min(440px,calc(100vw-32px))] flex-col gap-2 md:left-[72px]">
      <div ref={slotRef('notices')} className="pointer-events-auto flex flex-col gap-2" />
      {error && <div role="alert" className="pointer-events-auto flex items-start gap-3 rounded-lg border border-nv-err/40 bg-nv-panel px-3.5 py-2.5 text-[13px] text-nv-err-ink shadow-xl shadow-black/40">
        <span className="flex-1">{error}</span><button type="button" aria-label="Dismiss error" className="text-nv-muted hover:text-nv-ink" onClick={() => setError('')}>×</button></div>}
    </div>
  </div>;
}

export default App;
