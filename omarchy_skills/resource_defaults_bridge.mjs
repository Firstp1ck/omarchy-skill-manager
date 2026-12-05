// Private JSON-stdio adapter. The installed utility owns locking and all writes.
import { lstat, open, realpath } from 'node:fs/promises';
import { constants } from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const LIMIT = 262144;
const fail = (reason) => { const error = new Error(reason); error.reason = reason; throw error; };
const object = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const own = (v, k) => Object.hasOwn(v, k);
const canonical = (v) => JSON.stringify(v, (_, x) => object(x)
  ? Object.fromEntries(Object.keys(x).sort().map(k => [k, x[k]])) : x);
const hash = (v) => createHash('sha256').update(canonical(v)).digest('hex');
const equal = (a, b) => canonical(a) === canonical(b);

function decimal(token) {
  if (token.length > 128) fail('invalid-settings');
  const [, sign, whole, fraction = '', exponent = '0'] = token.match(/^(-?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/);
  const digits = (whole + fraction).replace(/^0+/, '');
  if (!digits) return '0';
  const trimmed = digits.replace(/0+$/, '');
  return sign + trimmed + 'e' + (BigInt(exponent) - BigInt(fraction.length) + BigInt(digits.length - trimmed.length));
}

// JSON.parse alone silently accepts duplicate object keys. Validate the token
// structure first so normalization cannot hide ambiguous profile metadata.
function parse(text) {
  const tokens = text.match(/"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}\[\],:]|\S/g) || [];
  let i = 0;
  function value(depth = 0) {
    if (depth > 64) fail('invalid-settings');
    const t = tokens[i++];
    if (t === '{') {
      const keys = new Set();
      if (tokens[i] === '}') { i++; return; }
      while (true) {
        const key = JSON.parse(tokens[i++]);
        if (typeof key !== 'string' || keys.has(key) || tokens[i++] !== ':') fail('invalid-settings');
        keys.add(key); value(depth + 1);
        const end = tokens[i++];
        if (end === '}') return;
        if (end !== ',') fail('invalid-settings');
      }
    }
    if (t === '[') {
      if (tokens[i] === ']') { i++; return; }
      while (true) {
        value(depth + 1);
        const end = tokens[i++];
        if (end === ']') return;
        if (end !== ',') fail('invalid-settings');
      }
    }
    if (t === undefined || /^[}\],:]$/.test(t)) fail('invalid-settings');
    const parsed = JSON.parse(t);
    if (typeof parsed === 'number' && (!Number.isFinite(parsed)
        || (Number.isInteger(parsed) && !Number.isSafeInteger(parsed))
        || decimal(t) !== decimal(JSON.stringify(parsed)))) fail('invalid-settings');
  }
  try {
    value();
    if (i !== tokens.length) fail('invalid-settings');
    return JSON.parse(text);
  } catch { fail('invalid-settings'); }
}

function identity(s) { return { dev: s.dev, ino: s.ino, uid: s.uid, mode: s.mode }; }
async function route(file, missing = false, directory = false) {
  if (typeof file !== 'string' || !path.isAbsolute(file) || path.normalize(file) !== file) fail('unsafe-path');
  const parts = file.split(path.sep).filter(Boolean);
  let current = path.parse(file).root;
  const parents = [];
  for (let i = 0; i < parts.length; i++) {
    current = path.join(current, parts[i]);
    let s;
    try { s = await lstat(current); }
    catch (e) {
      if (missing && e.code === 'ENOENT') return { parents, exists: false, missing: file.slice(current.length) ? current : file };
      fail('unsafe-path');
    }
    const last = i === parts.length - 1;
    if (s.isSymbolicLink() || (!s.isDirectory() && (!last || directory || !s.isFile()))) fail('unsafe-path');
    if (![0, process.getuid()].includes(s.uid) || (s.mode & 0o022)) fail('unsafe-path');
    if (last && !directory) {
      if (s.nlink !== 1) fail('unsafe-path');
      return { parents, exists: true, file: identity(s), size: s.size };
    }
    parents.push({ path: current, ...identity(s) });
  }
  if (directory) return { parents, exists: true };
  fail('unsafe-path');
}
async function read(file, maximum = LIMIT) {
  const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW);
  try {
    const s = await handle.stat();
    if (!s.isFile() || s.size > maximum) fail('read-limit');
    const buffer = Buffer.alloc(maximum + 1);
    let length = 0;
    while (length < buffer.length) {
      const result = await handle.read(buffer, length, buffer.length - length, null);
      if (!result.bytesRead) break;
      length += result.bytesRead;
    }
    if (length > maximum) fail('read-limit');
    try { return new TextDecoder('utf-8', { fatal: true }).decode(buffer.subarray(0, length)); }
    catch { fail('invalid-encoding'); }
  } finally { await handle.close(); }
}
async function installation(root) {
  if (root === null) {
    const entry = createRequire(import.meta.url).resolve('@firstpick/pi-utils/resource-management');
    root = path.dirname(path.dirname(await realpath(entry)));
  }
  await route(root, false, true);
  const manifest = path.join(root, 'package.json');
  const manifestRoute = await route(manifest);
  const manifestText = await read(manifest);
  const pkg = parse(manifestText);
  if (pkg.name !== '@firstpick/pi-utils' || pkg.version !== '0.3.3'
      || pkg.exports?.['./resource-management'] !== './src/resource-management.mjs') fail('unsupported-utility');
  const entry = path.join(root, 'src/resource-management.mjs');
  const entryRoute = await route(entry);
  const source = await read(entry);
  return { root, entry, manifest: hash(manifestText), manifest_route: manifestRoute, source: hash(source), route: entryRoute };
}
function profile(p) {
  if (!object(p) || !['global', 'model'].includes(p.scope)) fail('invalid-profile');
  if (p.scope === 'global') {
    if (Object.keys(p).some(k => k !== 'scope')) fail('invalid-profile');
  } else {
    for (const [key, limit] of [['provider', 160], ['model_id', 512]]) {
      if (typeof p[key] !== 'string' || !p[key] || p[key].trim() !== p[key]
          || p[key].length > limit || p[key].includes('\0')) fail('invalid-profile');
    }
    if (Object.keys(p).some(k => !['scope', 'provider', 'model_id'].includes(k))) fail('invalid-profile');
  }
  return p;
}
function names(v, utility) {
  if (v !== null && (!Array.isArray(v) || v.length > 1024)) fail('invalid-selection');
  if (!equal(utility.normalizeResourceNameList(v), v)) fail('invalid-selection');
  return v;
}
function field(defaults, p) {
  const selected = p.scope === 'global' ? defaults : defaults?.modelProfiles?.find(
    x => x.provider === p.provider && x.modelId === p.model_id);
  const result = { profile_present: !!selected, present: !!selected?.skills && own(selected.skills, 'enabledSkills'),
    value: selected?.skills?.enabledSkills ?? null };
  return { ...result, fingerprint: hash(result) };
}
function additions(before, after, prefix = []) {
  const result = [];
  if (!object(before) || !object(after)) {
    if (!equal(before, after)) fail('normalization-loss');
    return result;
  }
  for (const key of Object.keys(before)) if (!own(after, key)) fail('normalization-loss');
  for (const key of Object.keys(after)) {
    if (!own(before, key)) result.push({ path: [...prefix, key], after: after[key] });
    else if (object(before[key]) && object(after[key])) result.push(...additions(before[key], after[key], [...prefix, key]));
    else if (Array.isArray(before[key]) && Array.isArray(after[key]) && key === 'modelProfiles') {
      if (before[key].length !== after[key].length) fail('normalization-loss');
      before[key].forEach((v, i) => result.push(...additions(v, after[key][i], [...prefix, key, i])));
    } else if (!equal(before[key], after[key])) fail('normalization-loss');
  }
  return result;
}
async function snapshot(store, p, utility) {
  const storeRoute = await route(store, true);
  const text = storeRoute.exists ? await read(store) : null;
  const raw = text === null ? {} : parse(text);
  if (!object(raw) || (own(raw, 'resourceDefaults') && !object(raw.resourceDefaults))
      || (own(raw, 'version') && (!Number.isSafeInteger(raw.version) || raw.version < 0))) fail('invalid-settings');
  const normalized = utility.normalizeResourceDefaults(raw.resourceDefaults);
  const effects = additions(raw.resourceDefaults ?? {}, normalized, ['resourceDefaults']);
  if (!own(raw, 'resourceDefaults')) effects.splice(0, effects.length, { path: ['resourceDefaults'], after: normalized });
  if (!own(raw, 'version') || raw.version < 8) effects.push({ path: ['version'], after: 8 });
  // A version bump is the utility's documented structural effect.
  return { raw, normalized, effects, observation: {
    store, route: storeRoute, store_fingerprint: hash(text), version: { present: own(raw, 'version'), value: raw.version ?? null },
    profile: p, field: field(raw.resourceDefaults, p),
    global_field: field(raw.resourceDefaults, { scope: 'global' }),
    exact_model_override: p.scope === 'model' ? field(raw.resourceDefaults, p) : null,
    structural_effects: effects, effective: 'unknown', adoption: 'unknown', session_override: 'unknown',
  } };
}
function candidate(defaults, p, value, utility) {
  if (p.scope === 'global') return { ...defaults, skills: { ...defaults.skills, enabledSkills: value } };
  return { ...defaults, modelProfiles: utility.setExactModelProfile(defaults, p.provider, p.model_id, 'skills', value) };
}
function checkProjectedStore(state, next, utility) {
  // Match the pinned utility's document and formatting before its only writer
  // runs, so every permitted save remains readable for inspection/recovery.
  const projected = { ...state.raw, version: Math.max(8, state.raw.version ?? 0),
    resourceDefaults: utility.normalizeResourceDefaults(next) };
  if (Buffer.byteLength(JSON.stringify(projected, null, 2) + '\n') > LIMIT) fail('projected-store-limit');
}
function assertRemovalSafe(defaults, p, next) {
  if (p.scope !== 'model') return;
  const previous = defaults.modelProfiles.find(x => x.provider === p.provider && x.modelId === p.model_id);
  const retained = next.modelProfiles.find(x => x.provider === p.provider && x.modelId === p.model_id);
  if (previous && !retained) {
    // Removing a selection must not discard metadata that the utility associates
    // with the profile, including unknown tool/skill keys.
    if (Object.keys(previous).some(k => !['provider', 'modelId', 'tools', 'skills'].includes(k))
        || Object.keys(previous.tools).some(k => k !== 'enabledTools')
        || Object.keys(previous.skills).some(k => k !== 'enabledSkills')) fail('profile-metadata-loss');
  }
}

let writing = false;
async function main(request) {
  if (!object(request) || request.protocol !== 1 || !['inspect', 'prepare', 'apply', 'compensate'].includes(request.operation)) fail('invalid-request');
  const installed = await installation(request.package_root ?? null);
  if (request.expected_installation && !equal(installed, request.expected_installation)) fail('utility-drift');
  const utility = await import(pathToFileURL(installed.entry).href);
  for (const key of ['normalizeResourceDefaults', 'normalizeResourceNameList', 'setExactModelProfile',
    'preserveUnavailableResourceNames', 'updateResourceDefaults']) if (typeof utility[key] !== 'function') fail('unsupported-utility');
  const p = profile(request.profile);
  const state = await snapshot(request.store, p, utility);
  if (request.operation === 'inspect') return { ...state.observation, installation: installed };
  if (request.operation === 'prepare') {
    let desired = names(request.desired, utility);
    if (desired !== null && request.visible_names !== undefined) {
      names(request.visible_names, utility);
      if (!Array.isArray(request.visible_names) || desired.some(x => !request.visible_names.includes(x))) fail('invalid-selection');
      desired = utility.preserveUnavailableResourceNames(state.observation.field.value, request.visible_names, desired);
    } else if (desired !== null && state.observation.field.value?.some(x => !desired.includes(x))) {
      // Complete removal needs explicit acknowledgement; a partial catalog must
      // never silently erase unavailable saved names.
      if (request.allow_name_removal !== true) fail('name-removal-requires-scope');
    }
    const next = candidate(state.normalized, p, desired, utility);
    assertRemovalSafe(state.normalized, p, next);
    const before = state.observation.field;
    const after = field(next, p);
    if (!equal(after.value, desired) || (desired !== null && (!after.profile_present || !after.present))) fail('unrepresentable-selection');
    if (!equal(before, after)) {
      checkProjectedStore(state, state.normalized, utility);
      checkProjectedStore(state, next, utility);
    }
    const prerequisites = [];
    if (!state.observation.route.exists) prerequisites.push('existing-store-required');
    if (p.scope === 'global' && !before.present) prerequisites.push('canonical-global-field-required');
    if (p.scope === 'model' && before.profile_present && !before.present) prerequisites.push('canonical-model-field-required');
    return { protocol: 1, store: request.store, profile: p, installation: installed,
      parents: state.observation.route.parents, before, after,
      store_observation: { route: state.observation.route, fingerprint: state.observation.store_fingerprint,
        version: state.observation.version },
      structural_effects: state.effects,
      prerequisites, saved_default_only: true, effective: 'unknown', adoption: 'unknown' };
  }
  const m = request.mutation;
  if (!object(m) || m.protocol !== 1 || m.store !== request.store || !equal(m.profile, p)
      || !equal(m.installation, installed) || !Array.isArray(m.prerequisites) || m.prerequisites.length) fail('invalid-mutation');
  const restoring = request.operation === 'compensate';
  const expected = restoring ? m.after : m.before;
  const desired = restoring ? m.before : m.after;
  if ((p.scope === 'global' && !m.before.present)
      || (p.scope === 'model' && m.before.profile_present && !m.before.present)) fail('unrepresentable-restoration');
  names(desired.value, utility);
  if (!state.observation.route.exists) fail('existing-store-required');
  let changed = false;
  const lockRoute = await route(`${request.store}.lock`, true, true);
  if (lockRoute.exists) {
    // The utility inspects lock records. Reject redirected or special nodes
    // before handing it an existing directory. It remains the only lock owner.
    const { readdir } = await import('node:fs/promises');
    const entries = await readdir(`${request.store}.lock`);
    if (entries.length > 1024) fail('read-limit');
    for (const entry of entries) {
      const record = path.join(`${request.store}.lock`, entry);
      const recordRoute = await route(record);
      if (recordRoute.size > LIMIT) fail('read-limit');
    }
  }
  // Only this utility creates lock records or replaces the store. Re-read raw
  // validity and the selected fields while its callback holds the shared lock.
  await utility.updateResourceDefaults(async current => {
    const locked = await snapshot(request.store, p, utility);
    if (!locked.observation.route.exists) fail('existing-store-required');
    if (!equal(locked.observation.route.parents, m.parents)) fail('store-route-drift');
    if (!equal(locked.observation.field, expected)) fail('field-drift');
    if (!equal(locked.normalized, current)) fail('store-read-drift');
    const reinstalled = await installation(installed.root);
    if (!equal(installed, reinstalled)) fail('utility-drift');
    if (!locked.effects.every(e => m.structural_effects.some(x => equal(x, e)))) fail('structural-drift');
    if (equal(expected, desired)) return undefined;
    const next = candidate(current, p, desired.value, utility);
    assertRemovalSafe(current, p, next);
    if (!equal(field(next, p), desired)) fail('unrepresentable-restoration');
    if (!restoring) checkProjectedStore(locked, current, utility);
    checkProjectedStore(locked, next, utility);
    writing = true;
    changed = true;
    return next;
  }, request.store);
  return { outcome: changed ? (restoring ? 'compensated' : 'saved-default') : 'unchanged',
    field: desired, effective: 'unknown', adoption: 'unknown',
    structural_effects_may_remain: m.structural_effects.length > 0 };
}

try {
  let length = 0;
  const chunks = [];
  for await (const chunk of process.stdin) {
    length += chunk.length;
    if (length > LIMIT) fail('request-limit');
    chunks.push(chunk);
  }
  const result = await main(parse(Buffer.concat(chunks).toString('utf8')));
  const response = JSON.stringify({ ok: true, result });
  if (Buffer.byteLength(response) > LIMIT) fail('response-limit');
  process.stdout.write(response);
} catch (error) {
  process.stdout.write(JSON.stringify({ ok: false, reason: error.reason || 'utility-failed',
    outcome: writing ? 'unknown' : 'refused' }));
}
