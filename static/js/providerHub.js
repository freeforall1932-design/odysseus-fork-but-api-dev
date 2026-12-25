// static/js/providerHub.js
// Providers · Auto pool · Council, in one modal with three tabs.
//
//   Connect  pick a provider, paste a key, the model list is fetched, tick the ones you want.
//            Saving goes through the EXISTING POST /api/model-endpoints (key encryption and the model
//            picker are unchanged) and, optionally, adds the models to the Auto pool.
//   Auto     the saved pool + the router model. Exposes window.odysseusAuto for chat.js.
//   Council  several models (or several personas of one model) work a question and a chair merges.
//
// Everything is built with createElement/textContent, never innerHTML, so model names, provider
// messages and model output cannot inject markup. Pure helpers are exported for tests.

// --------------------------------------------------------------------------- pure helpers
export function h(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') node.className = v;
    else if (k === 'dataset') Object.assign(node.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
    else if (k === 'value') node.value = v;
    else if (k === 'checked') node.checked = !!v;
    else if (k === 'disabled') node.disabled = !!v;
    else node.setAttribute(k, v === true ? '' : String(v));
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

export function formatCtx(n) {
  if (!n || n <= 0) return '';
  if (n >= 1e6) return `${+(n / 1e6).toFixed(1)}M ctx`;
  if (n >= 1000) return `${Math.round(n / 1000)}k ctx`;
  return `${n} ctx`;
}

export function filterModels(models, { query = '', freeOnly = false } = {}) {
  const q = String(query || '').trim().toLowerCase();
  return (models || []).filter((m) => (!freeOnly || m.free === true) && (!q || `${m.id} ${m.name || ''}`.toLowerCase().includes(q)));
}

export function toPoolEntries(endpointId, models, selectedIds) {
  const want = new Set(selectedIds);
  return (models || []).filter((m) => want.has(m.id)).map((m) => ({
    endpoint_id: endpointId, model: m.id, label: m.name || m.id, tags: [],
    free: m.free ?? null, context_length: m.context_length ?? null, vision: m.vision ?? null, tools: m.tools ?? null,
  }));
}

export function mergePool(existing, additions, max = 60) {
  const base = Array.isArray(existing) ? existing : [];
  const seen = new Set(base.map((e) => `${e.endpoint_id}::${e.model}`));
  const pool = [...base];
  let skipped = 0;
  for (const a of additions || []) {
    const key = `${a.endpoint_id}::${a.model}`;
    if (seen.has(key)) continue;
    if (pool.length >= max) { skipped += 1; continue; }
    seen.add(key);
    pool.push(a);
  }
  return { pool, added: pool.length - base.length, skipped };
}

export const refOf = (e) => `${e.endpoint_id}::${e.model}`;

// Team tab (Track A6): pure helpers, exported for tests.
export const TEAM_ROLES = [
  { key: 'architect', label: 'Architect' },
  { key: 'implementer', label: 'Implementer' },
  { key: 'reviewer', label: 'Reviewer' },
];

export function teamRoleLabel(key) {
  const role = TEAM_ROLES.find((r) => r.key === key);
  return role ? role.label : String(key || '');
}

export function teamEventState(events, ev) {
  const state = { roles: {}, merged: '', status: '', round: 0, maxRounds: 0, used: 0, limit: 0, verdict: '' };
  const apply = (e) => {
    if (!e) return;
    if (e.type === 'start') { state.used = e.calls || state.used; state.limit = e.max_calls || state.limit; state.maxRounds = e.max_revisions || state.maxRounds; }
    else if (e.type === 'role_done') state.roles[e.role] = e.text || '';
    else if (e.type === 'role_failed') { state.roles[e.role] = `Failed: ${e.message || ''}`; state.status = 'failed'; }
    else if (e.type === 'revision') { state.round = e.round || 0; state.maxRounds = e.max_rounds || state.maxRounds; }
    else if (e.type === 'budget') { state.status = 'budget'; state.used = e.used || state.used; state.limit = e.limit || state.limit; }
    else if (e.type === 'done') {
      state.merged = e.merged || ''; state.status = e.stopped === 'budget' ? 'budget' : 'done';
      state.verdict = e.verdict || ''; state.used = e.calls || state.used; state.limit = e.limit || state.limit;
      state.round = e.revisions || state.round;
    } else if (e.type === 'error') state.status = `error: ${e.message || ''}`;
    if (e.used) state.used = e.used;
  };
  for (const e of events || []) apply(e);
  apply(ev);
  return state;
}

// A7 — one compact line for the run's budget/verdict, or '' when nothing to say.
export function teamBudgetLine(state) {
  if (!state) return '';
  const parts = [];
  if (state.limit) parts.push(`calls ${state.used || 0}/${state.limit}`);
  if (state.round) parts.push(`revision ${state.round}${state.maxRounds ? `/${state.maxRounds}` : ''}`);
  if (state.verdict) parts.push(state.verdict);
  if (state.status === 'budget') parts.push('stopped at call cap');
  return parts.join(' · ');
}

// Hermes run pane (Track E4): pure helpers, exported for tests.
// One row per harness event so the pane stays a dumb renderer.
export function hermesStepRow(ev) {
  if (!ev) return null;
  if (ev.type === 'step') {
    return { kind: 'step', label: `step ${ev.step || ''}`.trim(), text: ev.text || '', cls: '' };
  }
  if (ev.type === 'tool') {
    const name = ev.name || 'tool';
    return {
      kind: 'tool',
      label: `${name}${ev.ok ? '' : ' — failed'}`,
      text: ev.ok ? (ev.output || '') : (ev.error || 'failed'),
      cls: ev.ok ? 'ok' : 'err',
    };
  }
  if (ev.type === 'compact') {
    return { kind: 'compact', label: 'compacted', text: `${ev.chars || 0} chars in transcript`, cls: '' };
  }
  if (ev.type === 'done') {
    return { kind: 'done', label: 'done', text: ev.final || '', cls: 'ok' };
  }
  if (ev.type === 'error') {
    return { kind: 'error', label: 'stopped', text: ev.message || '', cls: 'err' };
  }
  return null;
}

// Running counters shown above the log: steps, tool calls, caps.
export function hermesRunState(state, ev) {
  const next = { steps: 0, toolCalls: 0, maxSteps: 0, maxToolCalls: 0, status: '', compactions: 0 };
  Object.assign(next, state || {});
  const apply = (e) => {
    if (!e) return;
    if (e.type === 'start') {
      next.maxSteps = e.max_steps || next.maxSteps;
      next.maxToolCalls = e.max_tool_calls || next.maxToolCalls;
      next.status = 'running';
    } else if (e.type === 'step') { next.steps = e.step || next.steps; }
    else if (e.type === 'tool') { next.toolCalls += 1; }
    else if (e.type === 'compact') { next.compactions = e.compactions || next.compactions; }
    else if (e.type === 'done') {
      next.status = 'done';
      next.steps = e.steps || next.steps;
      next.toolCalls = e.tool_calls || next.toolCalls;
      next.compactions = e.compactions || next.compactions;
    } else if (e.type === 'error') { next.status = 'error'; }
  };
  apply(ev);
  return next;
}

// "3/12 steps · 2/20 tool calls · 1 compaction" — or '' before a run starts.
export function hermesBudgetText(state) {
  if (!state || !state.status) return '';
  const parts = [
    `${state.steps || 0}/${state.maxSteps || 0} steps`,
    `${state.toolCalls || 0}/${state.maxToolCalls || 0} tool calls`,
  ];
  if (state.compactions) parts.push(`${state.compactions} compaction${state.compactions === 1 ? '' : 's'}`);
  return parts.join(' · ');
}

// The pacing/degraded summary from /api/hermes/status, as one line.
export function hermesStatusText(status) {
  if (!status) return '';
  const parts = [];
  if (status.degraded) parts.push('llm_core fallback (no litellm)');
  else if (status.litellm && status.litellm.ok) parts.push(`litellm ${status.litellm.version}`);
  if (typeof status.nvidia_key_count === 'number') parts.push(`${status.nvidia_key_count} NVIDIA key${status.nvidia_key_count === 1 ? '' : 's'}`);
  if (status.openrouter_configured) parts.push(`OpenRouter ${status.openrouter_daily_cap || 50}/day`);
  const pacing = status.app_pacing || {};
  if (pacing.enabled === false) parts.push('pacing off');
  return parts.join(' · ');
}

// Track E3 — map a "Build my council" payload onto the pane's member rows.
// Only refs the pane can still resolve are kept, and the chair comes back only
// if it is in the pool. Returns {members, chair, chairFallbacks, note}.
export function councilFromBuild(built, pool) {
  const refs = new Set((pool || []).map((e) => refOf(e)));
  const members = [];
  const seen = new Set();
  for (const m of (built && built.members) || []) {
    if (!m || !m.ref || !refs.has(m.ref) || seen.has(m.ref)) continue;
    seen.add(m.ref);
    const fallbacks = (m.fallbacks || []).filter((r) => refs.has(r) && r !== m.ref);
    members.push({ ref: m.ref, persona: m.persona || '', fallbacks });
  }
  const chair = built && built.chair && refs.has(built.chair) ? built.chair : '';
  const chairFallbacks = ((built && built.chair_fallbacks) || []).filter((r) => refs.has(r) && r !== chair);
  const bits = [];
  if (built && built.note) bits.push(built.note);
  if (built && built.rpm && built.rpm.single_endpoint) bits.push(built.rpm.note);
  return { members, chair, chairFallbacks, note: bits.filter(Boolean).join(' ') };
}

// Track E3 — one line of RPM cost for a council before it runs. With distinct
// endpoints the calls spread; with one endpoint they queue behind one key's
// limit, so the line says so instead of only counting calls.
export function councilCostText(calls, members) {
  const refs = (members || []).map((m) => m && m.ref).filter(Boolean);
  if (!refs.length) return '';
  const endpoints = new Set(refs.map((r) => r.split('::')[0]));
  const base = `${calls} call${calls === 1 ? '' : 's'}`;
  if (endpoints.size === 1) {
    return `${base} on one endpoint — they queue behind one key's limit (paced per key).`;
  }
  return `${base} across ${endpoints.size} endpoints — paced per key, so they can run in parallel.`;
}

// Chatbox AI returns one catalog spanning several gateway protocols. Group the
// ticked models the same way the server does, so each gateway becomes its own
// endpoint (OpenAI-compatible and Anthropic-compatible today).
export function connectGroups(discovery, selectedIds) {
  const selected = new Set(selectedIds || []);
  const variants = Array.isArray(discovery?.variants) ? discovery.variants : [];
  if (variants.length) {
    return variants
      .map((v) => ({
        api_style: v.api_style,
        label: v.label || '',
        base_url: v.base_url || '',
        model_ids: (v.model_ids || []).filter((id) => selected.has(id)),
      }))
      .filter((g) => g.model_ids.length && g.base_url);
  }
  const models = (discovery?.models || []).filter((m) => selected.has(m.id) && m.supported !== false);
  const ids = models.map((m) => m.id);
  return ids.length ? [{ api_style: 'openai', label: '', base_url: discovery?.base_url || '', model_ids: ids }] : [];
}

function shortNumber(n) {
  if (!Number.isFinite(n)) return '';
  if (Math.abs(n) >= 1e6) return `${+(n / 1e6).toFixed(1)}M`;
  if (Math.abs(n) >= 1e3) return `${+(n / 1e3).toFixed(1)}k`;
  return `${Math.round(n * 10) / 10}`;
}

// "Quota 12.3k/50k · 34 images left · valid until 2026-11-30" — plain text,
// built from server-provided numbers only.
export function licenseQuotaText(summary) {
  const s = summary || {};
  const q = s.quotas || {};
  const parts = [];
  if (Number.isFinite(q.unified_limit) && q.unified_limit > 0) {
    const used = Number.isFinite(q.unified_used) ? q.unified_used : Math.max(0, q.unified_limit - (q.remaining_unified || 0));
    parts.push(`Quota ${shortNumber(used)}/${shortNumber(q.unified_limit)}`);
  } else if (Number.isFinite(q.remaining_unified)) {
    parts.push(`Quota ${shortNumber(q.remaining_unified)} left`);
  }
  if (Number.isFinite(q.remaining_images) && q.remaining_images > 0) parts.push(`${shortNumber(q.remaining_images)} images left`);
  if (Number.isFinite(q.expansion_pack_remaining) && q.expansion_pack_remaining > 0) parts.push(`+${shortNumber(q.expansion_pack_remaining)} bonus`);
  if (s.expires_at) parts.push(`until ${String(s.expires_at).slice(0, 10)}`);
  else if (s.status) parts.push(String(s.status));
  return parts.join(' · ');
}

// Chatbox AI gateway hosts (mirrors src.chatbox_ai.KNOWN_API_ORIGINS; the
// backend re-checks authoritatively, including any env-configured origin).
// Pooled Chatbox licenses would rotate without their Instance-Id seat
// header, so the key-pool card hides those endpoints (B9).
const CHATBOX_HOSTS = new Set([
  'api.chatboxai.app', 'chatboxai.app', 'api.ai-chatbox.com', 'api.chatboxapp.xyz',
]);

export function isChatboxEndpointUrl(baseUrl) {
  try {
    const u = new URL(baseUrl || '');
    return (u.protocol === 'http:' || u.protocol === 'https:')
      && CHATBOX_HOSTS.has(u.hostname.toLowerCase());
  } catch (_) {
    return false;
  }
}

// One line per pooled credential: "sk-abc…1234 · backup · cooling 42s (429)".
// Health text is built only from server numbers, never from error bodies.
export function poolKeyLabel(key) {
  if (!key) return '';
  const parts = [key.masked || ''];
  if (key.label && key.label !== 'primary') parts.push(key.label);
  if (key.cooling_down) parts.push(`cooling ${Number(key.cooldown_seconds || 0)}s${key.last_status ? ` (${key.last_status})` : ''}`);
  else if (key.successes) parts.push('ok');
  else if (key.failures) parts.push(`${key.failures} failure${key.failures === 1 ? '' : 's'}`);
  if (!key.persisted) parts.push('primary');
  return parts.filter(Boolean).join(' · ');
}

// Incremental parser for text/event-stream. Returns the parsed events and the unfinished remainder.
export function parseSseChunk(buffer, chunk) {
  const parts = (buffer + chunk).split('\n\n');
  const rest = parts.pop();
  const events = [];
  for (const part of parts) {
    for (const line of part.split('\n')) {
      if (!line.startsWith('data:')) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      if (payload === '[DONE]') { events.push({ type: '__done__' }); continue; }
      try { events.push(JSON.parse(payload)); } catch (_) { /* ignore a malformed frame */ }
    }
  }
  return { events, rest };
}

// --------------------------------------------------------------------------- api
async function api(path, { method = 'GET', json, form } = {}) {
  const init = { method, credentials: 'same-origin', headers: {} };
  if (json !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(json); }
  if (form) init.body = form;
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch (_) { /* not JSON */ }
  if (!res.ok) {
    const detail = data && (data.detail || data.error || data.message);
    const err = new Error(typeof detail === 'string' ? detail : `Request failed (HTTP ${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function notify(msg) {
  try { if (window.showToast) window.showToast(msg); } catch (_) { /* toast is optional */ }
}

// --------------------------------------------------------------------------- Auto state (used by chat.js)
const LS = { enabled: 'odysseus.auto.enabled', keepLocal: 'odysseus.auto.keepLocal' };
const lsGet = (k) => { try { return localStorage.getItem(k) === '1'; } catch (_) { return false; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v ? '1' : '0'); } catch (_) { /* private mode */ } };

export const auto = {
  enabled: () => lsGet(LS.enabled),
  keepLocal: () => lsGet(LS.keepLocal),
  setEnabled: (v) => {
    const value = !!v; lsSet(LS.enabled, value);
    if (typeof document !== 'undefined') document.querySelectorAll('[data-auto-setting="enabled"]').forEach((el) => { el.checked = value; });
  },
  setKeepLocal: (v) => {
    const value = !!v; lsSet(LS.keepLocal, value);
    if (typeof document !== 'undefined') document.querySelectorAll('[data-auto-setting="keepLocal"]').forEach((el) => { el.checked = value; });
  },
  last: null,
  // Never throws. Returns { route } to use for this send, { blocked, message } to stop it, or {} to carry on
  // with the model the user picked. With keep-local on, a failure BLOCKS the send instead of falling through.
  async pick(message, { hasImage = false, needsTools = false } = {}) {
    try {
      const d = await api('/api/auto/route', { method: 'POST', json: {
        message: String(message || '').slice(0, 20000), keep_local: auto.keepLocal(),
        has_image: !!hasImage, needs_tools: !!needsTools,
      } });
      auto.last = d;
      window.dispatchEvent(new CustomEvent('odysseus:auto-picked', { detail: d }));
      notify(`Auto → ${d.label}${d.reason ? ` · ${d.reason}` : ''}`);
      return { route: { model: d.model, endpoint_id: d.endpoint_id, endpoint_url: '' } };
    } catch (err) {
      if (auto.keepLocal()) return { blocked: true, message: `Keep-local is on, so this message was not sent. ${err.message}` };
      notify(`Auto could not pick a model (${err.message}). Using the selected model.`);
      return {};
    }
  },
  // Keep chat.js' send path small and centralized: approval replies bypass Auto, while a failed
  // keep-local decision stops the send instead of silently using the currently selected cloud model.
  async beforeSend(message, route, isApproval = false, taskFlags = {}) {
    if (isApproval || !route || !auto.enabled()) return false;
    const result = await auto.pick(message, taskFlags);
    if (result.blocked) {
      try {
        if (window.showToast) window.showToast(result.message);
        else if (typeof window.alert === 'function') window.alert(result.message);
      } catch (_) { /* a notification failure must not fall through to a cloud send */ }
      return true;
    }
    if (result.route) Object.assign(route, result.route, { source: 'auto' });
    return false;
  },
};

// shared pool store
const poolStore = {
  data: null,
  async load() { this.data = await api('/api/auto/pool'); return this.data; },
  async save(pool, settings) { const r = await api('/api/auto/pool', { method: 'PUT', json: { pool, settings } }); await this.load(); return r; },
};
const labelFor = (e) => `${e.label || e.model}  [${e.local ? 'offline' : 'cloud'}${e.free ? ', free' : ''}]`;

// --------------------------------------------------------------------------- styles
function injectCss() {
  if (document.getElementById('odysseus-hub-css')) return;
  const css = `
.hub-content{width:min(860px,94vw);max-height:88vh;display:flex;flex-direction:column;color:var(--fg)}
.hub-content .hidden{display:none !important}
.hub-tabs{display:flex;gap:4px;padding:0 14px;border-bottom:1px solid var(--border)}
.hub-tab{background:none;border:0;border-bottom:2px solid transparent;color:var(--fg-muted);padding:8px 12px;cursor:pointer;font:inherit}
.hub-tab.active{color:var(--fg);border-bottom-color:var(--accent)}
.hub-body{overflow:auto;padding:14px 16px;flex:1}
.hub-row{display:flex;flex-direction:column;gap:4px;margin-bottom:10px}
.hub-row>label,.hub-label{font-size:.85em;color:var(--fg-muted)}
.hub-inline{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
.hub-input{width:100%;box-sizing:border-box;padding:7px 9px;border-radius:6px;border:1px solid var(--border);background:var(--panel);color:var(--fg);font:inherit}
select.hub-input{width:auto;min-width:160px;max-width:100%}
textarea.hub-input{min-height:84px;resize:vertical}
.hub-btn{padding:7px 12px;border-radius:6px;border:1px solid var(--border);background:var(--panel);color:var(--fg);cursor:pointer;font:inherit}
.hub-btn.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.hub-btn:disabled{opacity:.5;cursor:default}
.hub-note,.hub-status{font-size:.85em;color:var(--fg-muted);margin:4px 0}
.hub-status.err{color:var(--color-error,var(--red))}
.hub-status.ok{color:var(--fg)}
.hub-link{font-size:.85em;color:var(--accent)}
.hub-list{border:1px solid var(--border);border-radius:6px;max-height:300px;overflow:auto;margin:8px 0}
.hub-model{display:flex;gap:8px;align-items:center;padding:5px 8px;border-bottom:1px solid var(--border);cursor:pointer;flex-wrap:wrap}
.hub-model:last-child{border-bottom:0}
.hub-model-name{font-weight:500}
.hub-model-id{font-size:.8em;color:var(--fg-muted)}
.hub-badge{font-size:.72em;padding:1px 6px;border-radius:9px;border:1px solid var(--border);color:var(--fg-muted)}
.hub-badge.free{color:var(--accent);border-color:var(--accent)}
.hub-badge.local{color:var(--fg);background:var(--panel)}
.hub-card{border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin:8px 0;background:var(--panel)}
.hub-card summary{cursor:pointer;font-weight:500}
.hub-card.final{border-color:var(--accent)}
.hub-pre{white-space:pre-wrap;word-break:break-word;margin:6px 0 0;font:inherit}
.hub-members .hub-inline select{flex:1}
`;
  document.head.append(h('style', { id: 'odysseus-hub-css' }, css));
}

// --------------------------------------------------------------------------- Connect tab
function connectPane() {
  const st = { presets: [], preset: null, discovery: null, selected: new Set(), userPickedProvider: false, keyUsedForProvider: '' };
  const provSel = h('select', { class: 'hub-input', 'aria-label': 'Provider' });
  const keyInput = h('input', { class: 'hub-input', type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: 'Paste your API key', 'aria-label': 'API key' });
  const urlInput = h('input', { class: 'hub-input', type: 'text', placeholder: 'http://host:port/v1', 'aria-label': 'Base URL' });
  const urlRow = h('div', { class: 'hub-row hidden' }, h('label', {}, 'Base URL (OpenAI-compatible)'), urlInput);
  const keyLabel = h('label', {}, 'API key');
  const keyRow = h('div', { class: 'hub-row' }, keyLabel, keyInput);
  const keyLink = h('a', { href: '#', target: '_blank', rel: 'noopener noreferrer', class: 'hub-link hidden' }, 'Get a key');
  const note = h('div', { class: 'hub-note' });
  const fetchBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Fetch models');
  const status = h('div', { class: 'hub-status', role: 'status' });
  const chatboxBox = h('div', { class: 'hidden', dataset: { pane: 'chatbox-license' } });
  const search = h('input', { class: 'hub-input', type: 'search', placeholder: 'Search models', 'aria-label': 'Search models' });
  const freeOnly = h('input', { type: 'checkbox', 'aria-label': 'Free only' });
  const freeLabel = h('label', { class: 'hidden' }, freeOnly, ' Free only');
  const listBox = h('div', { class: 'hub-list' });
  const count = h('span', { class: 'hub-note' });
  const selShown = h('button', { class: 'hub-btn', type: 'button' }, 'Select shown');
  const selFree = h('button', { class: 'hub-btn hidden', type: 'button' }, 'Select all free');
  const selNone = h('button', { class: 'hub-btn', type: 'button' }, 'Clear');
  const addPool = h('input', { type: 'checkbox', checked: true, 'aria-label': 'Add to Auto pool' });
  const connectBtn = h('button', { class: 'hub-btn primary', type: 'button', disabled: true }, 'Connect');
  const result = h('div', { class: 'hub-status', role: 'status' });
  const unsupportedNote = h('div', { class: 'hub-note hidden' });
  const modelsBox = h('div', { class: 'hidden' },
    h('div', { class: 'hub-inline' }, search, freeLabel, selShown, selFree, selNone, count), unsupportedNote, listBox,
    h('div', { class: 'hub-inline' }, h('label', {}, addPool, ' Also add to the Auto pool'), connectBtn));

  const say = (el, text, cls = '') => { el.textContent = text; el.className = `hub-status ${cls}`.trim(); };
  let fetchGeneration = 0;
  let chatboxStatus = null;

  // Chatbox AI is subscription-backed: show plan/quota/expiry and a way to
  // unlink, instead of leaving the user to guess what their license covers.
  function renderChatboxStatus(data) {
    chatboxStatus = data || { configured: false };
    chatboxBox.textContent = '';
    const configured = !!chatboxStatus.configured;
    const summary = chatboxStatus.summary || {};
    const quotaText = licenseQuotaText(summary);
    const line = h('div', { class: 'hub-inline' },
      badge(configured ? (summary.plan || chatboxStatus.plan || 'active') : 'not linked', configured ? 'free' : ''),
      chatboxStatus.masked_key ? h('span', { class: 'hub-model-id' }, chatboxStatus.masked_key) : null,
      quotaText ? h('span', { class: 'hub-note' }, quotaText) : null,
      chatboxStatus.instance_name ? badge(chatboxStatus.instance_name, 'local') : null);
    const actions = h('div', { class: 'hub-inline' });
    if (configured) {
      const refreshBtn = h('button', { class: 'hub-btn', type: 'button' }, 'Refresh usage');
      refreshBtn.addEventListener('click', async () => {
        refreshBtn.disabled = true;
        say(status, 'Refreshing Chatbox AI usage…');
        await refreshChatboxStatus(true);
        refreshBtn.disabled = false;
      });
      const unlinkBtn = h('button', { class: 'hub-btn', type: 'button' }, 'Unlink license');
      unlinkBtn.addEventListener('click', async () => {
        if (typeof window.confirm === 'function' && !window.confirm('Unlink this Chatbox AI license from Odysseus?')) return;
        unlinkBtn.disabled = true;
        try {
          const r = await api('/api/providers/chatbox/deactivate', { method: 'POST' });
          renderChatboxStatus({ configured: false });
          const disabled = r && r.disabled_endpoints ? ` ${r.disabled_endpoints} endpoint${r.disabled_endpoints === 1 ? '' : 's'} disabled.` : '';
          say(status, r && r.warning
            ? `License unlinked here, but Chatbox AI said: ${r.warning}${disabled}`
            : `Chatbox AI license unlinked.${disabled}`, r && r.warning ? 'err' : 'ok');
          notify('Chatbox AI license unlinked');
        } catch (err) { say(status, err.message, 'err'); }
        finally { unlinkBtn.disabled = false; }
      });
      actions.append(refreshBtn, unlinkBtn);
    }
    chatboxBox.append(
      h('details', { class: 'hub-card', open: true },
        h('summary', {}, configured ? (summary.name || 'Chatbox AI license') : 'Chatbox AI license'),
        line,
        chatboxStatus.detail_error && chatboxStatus.detail_error.message
          ? h('div', { class: 'hub-note' }, chatboxStatus.detail_error.message) : null,
        h('div', { class: 'hub-note' },
          configured
            ? 'One license backs this whole server. Claude models use Chatbox’s Anthropic gateway; Gemini and Responses models are listed but cannot be called from Odysseus yet.'
            : 'Paste your license key from chatboxai.app, then Fetch models. Activation binds this server as one device.'),
        actions));
    chatboxBox.classList.remove('hidden');
  }

  async function refreshChatboxStatus(refresh = false) {
    try {
      const d = await api(`/api/providers/chatbox/status${refresh ? '?refresh=true' : ''}`);
      renderChatboxStatus(d);
      if (refresh) say(status, d.configured ? 'Chatbox AI usage refreshed.' : 'No Chatbox AI license is linked.', 'ok');
      return d;
    } catch (err) {
      if (refresh) say(status, err.message, 'err');
      return null;
    }
  }

  function applyPreset() {
    fetchGeneration += 1; // discard any in-flight response for the previous provider
    fetchBtn.disabled = false;
    const p = st.presets.find((x) => x.id === provSel.value) || null;
    st.preset = p;
    st.discovery = null; st.selected = new Set();
    modelsBox.classList.add('hidden');
    say(result, '');
    updateCount();
    if (!p) return;
    const showUrl = p.id === 'custom' || p.local;
    urlRow.classList.toggle('hidden', !showUrl);
    urlInput.value = p.local ? p.base_url : '';
    keyRow.classList.toggle('hidden', !p.needs_key && p.local);
    const isChatbox = p.id === 'chatboxai';
    keyLabel.textContent = isChatbox ? 'License key' : 'API key';
    keyInput.placeholder = isChatbox
      ? 'Paste your Chatbox AI license key'
      : (p.needs_key ? 'Paste your API key' : 'API key (optional)');
    keyLink.classList.toggle('hidden', !p.key_url);
    if (p.key_url) keyLink.href = p.key_url;
    note.textContent = p.note || '';
    chatboxBox.classList.toggle('hidden', !isChatbox);
    if (isChatbox) {
      renderChatboxStatus(chatboxStatus || { configured: false });
      refreshChatboxStatus(false);
    } else {
      chatboxBox.textContent = '';
      chatboxStatus = null;
    }
    say(status, '');
  }

  function updateCount() {
    const total = st.discovery ? st.discovery.models.length : 0;
    count.textContent = `${st.selected.size} selected of ${total}`;
    connectBtn.disabled = st.selected.size === 0;
    connectBtn.textContent = st.selected.size ? `Connect ${st.selected.size} model${st.selected.size === 1 ? '' : 's'}` : 'Connect';
  }

  function invalidateDiscovery() {
    fetchGeneration += 1;
    st.discovery = null;
    st.selected = new Set();
    modelsBox.classList.add('hidden');
    updateCount();
  }

  const badge = (text, cls = '') => h('span', { class: `hub-badge ${cls}`.trim() }, text);
  function renderList() {
    listBox.textContent = '';
    const all = st.discovery ? st.discovery.models : [];
    const shown = filterModels(all, { query: search.value, freeOnly: freeOnly.checked });
    for (const m of shown.slice(0, 200)) {
      const supported = m.supported !== false;
      const cb = h('input', { type: 'checkbox', checked: st.selected.has(m.id), disabled: !supported, 'aria-label': `Select ${m.id}` });
      cb.addEventListener('change', () => { if (cb.checked) st.selected.add(m.id); else st.selected.delete(m.id); updateCount(); });
      listBox.append(h('label', { class: 'hub-model', title: m.id }, cb, h('span', { class: 'hub-model-name' }, m.name || m.id),
        m.name && m.name !== m.id ? h('span', { class: 'hub-model-id' }, m.id) : null,
        m.free === true ? badge('free', 'free') : null, m.local ? badge('offline', 'local') : null,
        m.api_style === 'anthropic' ? badge('claude') : null,
        m.api_style === 'google' || m.api_style === 'openai-responses' ? badge('not supported') : null,
        m.vision ? badge('vision') : null, m.tools ? badge('tools') : null, m.reasoning ? badge('reasoning') : null,
        m.context_length ? badge(formatCtx(m.context_length)) : null));
    }
    if (shown.length > 200) listBox.append(h('div', { class: 'hub-note' }, `Showing the first 200 of ${shown.length}. Type in the search box to narrow it down.`));
    if (!shown.length) listBox.append(h('div', { class: 'hub-note' }, 'No models match.'));
    updateCount();
  }

  async function fetchModels() {
    const preset = st.preset;
    if (!preset) return;
    const apiKey = keyInput.value.trim();
    const baseUrl = urlInput.value.trim();
    if (apiKey) st.keyUsedForProvider = preset.id;
    const generation = ++fetchGeneration;
    fetchBtn.disabled = true; say(status, 'Fetching models…'); modelsBox.classList.add('hidden'); say(result, '');
    st.discovery = null; st.selected = new Set(); updateCount();
    try {
      const d = await api('/api/providers/models', { method: 'POST', json: { provider: preset.id, api_key: apiKey, base_url: baseUrl } });
      // Provider/key/URL can change while the request is in flight. Never show stale models
      // or allow them to be connected with a different provider's credentials.
      if (generation !== fetchGeneration || st.preset?.id !== preset.id || keyInput.value.trim() !== apiKey || urlInput.value.trim() !== baseUrl) return;
      st.discovery = d; st.selected = new Set();
      // Small catalogs: tick everything callable. Big ones (OpenRouter): the user chooses.
      const supported = d.models.filter((m) => m.supported !== false);
      if (supported.length <= 15) supported.forEach((m) => st.selected.add(m.id));
      freeLabel.classList.toggle('hidden', !d.free_count); selFree.classList.toggle('hidden', !d.free_count);
      freeOnly.checked = false; search.value = '';
      const unsupportedCount = Array.isArray(d.unsupported)
        ? d.unsupported.reduce((sum, item) => sum + ((item.model_ids || []).length), 0) : 0;
      unsupportedNote.textContent = unsupportedCount
        ? `${unsupportedCount} model${unsupportedCount === 1 ? '' : 's'} use a Chatbox gateway Odysseus cannot call yet (Gemini native / OpenAI Responses). They stay listed but cannot be selected.`
        : '';
      unsupportedNote.classList.toggle('hidden', !unsupportedCount);
      const extra = [];
      if (d.key_info && d.key_info.is_free_tier === true) extra.push('free-tier key');
      if (d.free_count) extra.push(`${d.free_count} free`);
      if (d.key_info && d.key_info.provider === 'chatboxai') {
        renderChatboxStatus({
          configured: true,
          masked_key: d.key_info.masked_key,
          summary: d.key_info.summary || {},
          instance_name: d.key_info.instance_name,
          detail_error: d.key_info.license_detail_error,
        });
        const plan = d.key_info.summary && d.key_info.summary.plan;
        if (plan) extra.push(`${plan} plan`);
      }
      say(status, `${d.label}: ${d.count} model${d.count === 1 ? '' : 's'}${extra.length ? ` (${extra.join(', ')})` : ''}.`, 'ok');
      modelsBox.classList.remove('hidden'); renderList();
    } catch (err) {
      if (generation === fetchGeneration) say(status, err.message, 'err');
    } finally {
      if (generation === fetchGeneration) fetchBtn.disabled = false;
    }
  }

  async function connect() {
    const p = st.preset; const d = st.discovery; const ids = [...st.selected];
    if (!p || !d || !ids.length) return;
    const generation = fetchGeneration;
    const apiKey = keyInput.value.trim();
    const addToPool = addPool.checked;
    connectBtn.disabled = true; say(result, 'Connecting…');
    try {
      const groups = p.id === 'chatboxai' ? connectGroups(d, ids) : [];
      if (p.id === 'chatboxai' && !groups.length) {
        say(result, 'Those models use a gateway Odysseus does not support yet. Pick at least one OpenAI or Claude model.', 'err');
        return;
      }
      const created = [];
      if (groups.length) {
        // One endpoint per gateway protocol. The generic save route probes an
        // "api" endpoint; skip that (Chatbox's /models is not a catalog) and
        // rely on the pinned catalog fetched above.
        for (const g of groups) {
          const form = new FormData();
          form.append('name', g.api_style === 'anthropic' ? `${p.label} · Claude` : p.label);
          form.append('base_url', g.base_url);
          form.append('api_key', apiKey);
          form.append('endpoint_kind', 'auto');
          form.append('skip_probe', 'true');
          form.append('model_refresh_mode', 'manual');
          form.append('pinned_models', JSON.stringify(g.model_ids));
          form.append('require_models', 'false');
          const ep = await api('/api/model-endpoints', { method: 'POST', form });
          created.push({ ep, ids: g.model_ids });
        }
      } else {
        const form = new FormData();
        form.append('name', p.label.replace(/\s*\(local\)$/, ''));
        form.append('base_url', d.base_url);
        form.append('api_key', apiKey);
        form.append('endpoint_kind', d.local ? 'local' : (p.id === 'custom' ? 'auto' : 'api'));
        form.append('pinned_models', JSON.stringify(ids));
        form.append('require_models', 'false');
        const ep = await api('/api/model-endpoints', { method: 'POST', form });
        created.push({ ep, ids });
      }
      const modelCount = created.reduce((sum, c) => sum + c.ids.length, 0);
      let msg = created.length === 1
        ? `Connected ${p.label}: ${modelCount} model${modelCount === 1 ? '' : 's'} added to the model picker.`
        : `Connected ${p.label}: ${modelCount} models across ${created.length} endpoints (Claude uses the Anthropic gateway).`;
      if (addToPool) {
        const cur = await poolStore.load();
        let pool = cur.pool;
        let added = 0;
        let skipped = 0;
        for (const c of created) {
          const merged = mergePool(pool, toPoolEntries(c.ep.id, d.models, c.ids), cur.max_pool || 60);
          pool = merged.pool;
          added += merged.added;
          skipped += merged.skipped;
        }
        await poolStore.save(pool, cur.settings);
        msg += ` ${added} added to the Auto pool${skipped ? ` (${skipped} skipped: pool is full)` : ''}.`;
      }
      if (generation === fetchGeneration && st.preset?.id === p.id && keyInput.value.trim() === apiKey) {
        keyInput.value = '';   // the key now lives, encrypted, on the server only
        st.keyUsedForProvider = '';
        st.selected.clear();
        st.discovery = null;
        modelsBox.classList.add('hidden');
        updateCount(); // require a fresh discovery before any subsequent save
      }
      try { if (window.modelsModule && window.modelsModule.refreshModels) await window.modelsModule.refreshModels(true); } catch (_) { /* picker refresh is best effort */ }
      say(result, msg, 'ok'); notify(`Connected ${p.label}`);
    } catch (err) { say(result, err.message, 'err'); } finally { updateCount(); }
  }

  let guessTimer = null;
  keyInput.addEventListener('input', () => {
    st.keyUsedForProvider = '';
    invalidateDiscovery();
    clearTimeout(guessTimer);
    const v = keyInput.value.trim();
    if (st.userPickedProvider || v.length < 6) return;
    guessTimer = setTimeout(async () => {
      try {
        const { candidates } = await api('/api/providers/guess', { method: 'POST', json: { api_key: v } });
        if (st.userPickedProvider || keyInput.value.trim() !== v) return;
        if (candidates.length === 1 && provSel.value !== candidates[0] && st.presets.some((p) => p.id === candidates[0])) { provSel.value = candidates[0]; applyPreset(); }
        else if (candidates.length > 1) note.textContent = `This key looks like one from: ${candidates.join(' or ')}. Pick the provider above.`;
      } catch (_) { /* guessing is a convenience only */ }
    }, 250);
  });
  urlInput.addEventListener('input', invalidateDiscovery);
  provSel.addEventListener('change', () => {
    st.userPickedProvider = true;
    clearTimeout(guessTimer);
    if (st.keyUsedForProvider && st.keyUsedForProvider !== provSel.value) keyInput.value = '';
    st.keyUsedForProvider = '';
    applyPreset();
  });
  fetchBtn.addEventListener('click', fetchModels);
  keyInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') fetchModels(); });
  search.addEventListener('input', renderList);
  freeOnly.addEventListener('change', renderList);
  selShown.addEventListener('click', () => { filterModels(st.discovery?.models, { query: search.value, freeOnly: freeOnly.checked }).filter((m) => m.supported !== false).slice(0, 200).forEach((m) => st.selected.add(m.id)); renderList(); });
  selFree.addEventListener('click', () => { (st.discovery?.models || []).filter((m) => m.supported !== false && m.free === true).forEach((m) => st.selected.add(m.id)); renderList(); });
  selNone.addEventListener('click', () => { st.selected.clear(); renderList(); });
  connectBtn.addEventListener('click', connect);

  // --------------------------------------------------------------- key pool
  // One provider, several keys. The server rotates on 401/402/403/429, so a
  // quota-exhausted key never ends a chat; this panel is where the extra keys
  // are added and where the cooldowns are visible.
  const keysBox = h('details', { class: 'hub-card' },
    h('summary', {}, 'API key rotation (pool)'));
  const keysEpSel = h('select', { class: 'hub-input', 'aria-label': 'Endpoint for key pool' });
  const keysArea = h('div', {});
  const keysStatus = h('div', { class: 'hub-status', role: 'status' });
  const keysInput = h('input', { class: 'hub-input', type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: 'Paste the extra API key', 'aria-label': 'Extra API key' });
  const keysLabel = h('input', { class: 'hub-input', type: 'text', placeholder: 'Label (optional)', 'aria-label': 'Key label' });
  const keysPriority = h('input', { class: 'hub-input', type: 'number', min: '-1000', max: '1000', step: '1', placeholder: '0', title: 'Lower is tried first; equal priorities rotate least-recently-used', 'aria-label': 'Key priority' });
  const keysAddBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Add key');
  const keysResetBtn = h('button', { class: 'hub-btn', type: 'button' }, 'Reset cooldowns');
  let keyEndpoints = [];

  function sayKeys(text, cls = '') { keysStatus.textContent = text; keysStatus.className = `hub-status ${cls}`.trim(); }

  function renderPoolStatus(data) {
    keysArea.textContent = '';
    const keys = (data && data.keys) || [];
    if (!keys.length) {
      keysArea.append(h('div', { class: 'hub-note' }, 'This endpoint has no key yet.'));
      return;
    }
    keysArea.append(h('div', { class: 'hub-note' },
      `${data.healthy_count} of ${data.key_count} usable${data.rotation_ready ? '' : ' — add a second key to enable rotation'}.`));
    for (const key of keys) {
      const row = h('div', { class: 'hub-model' },
        h('span', {}, poolKeyLabel(key)),
        key.persisted ? h('input', {
          class: 'hub-input', type: 'number', min: '-1000', max: '1000', step: '1',
          value: String(key.priority ?? 0),
          style: 'width: 5.5em',
          title: 'Priority — lower is tried first',
          'aria-label': `Priority for ${key.masked || 'key'}`,
          onchange: async (ev) => {
            const next = parseInt(ev.target.value, 10);
            if (!Number.isFinite(next)) { ev.target.value = String(key.priority ?? 0); return; }
            try {
              await api(`/api/providers/keys/${encodeURIComponent(key.id)}`, { method: 'PATCH', json: { priority: next } });
              await loadPoolStatus();
            } catch (err) { sayKeys(err.message, 'err'); }
          },
        }) : null,
        key.persisted ? h('button', {
          class: 'hub-btn', type: 'button',
          onclick: async () => {
            if (!window.confirm('Remove this key from the pool?')) return;
            try { await api(`/api/providers/keys/${encodeURIComponent(key.id)}`, { method: 'DELETE' }); await loadPoolStatus(); }
            catch (err) { sayKeys(err.message, 'err'); }
          },
        }, 'Remove') : null);
      keysArea.append(row);
    }
  }

  async function loadPoolStatus() {
    const endpointId = keysEpSel.value;
    if (!endpointId) { keysArea.textContent = ''; return; }
    try { renderPoolStatus(await api(`/api/providers/keys?endpoint_id=${encodeURIComponent(endpointId)}`)); }
    catch (err) { sayKeys(err.message, 'err'); }
  }

  async function loadPoolEndpoints() {
    try {
      const listing = await api('/api/model-endpoints');
      const rows = Array.isArray(listing) ? listing : (listing.endpoints || []);
      // Chatbox AI endpoints are excluded until pooled licenses can carry
      // their own Instance-Id seat header (B9); the backend rejects adds too.
      keyEndpoints = rows.filter((e) => e && e.id && !isChatboxEndpointUrl(e.base_url));
      const previous = keysEpSel.value;
      keysEpSel.textContent = '';
      for (const ep of keyEndpoints) keysEpSel.append(h('option', { value: ep.id }, ep.name || ep.id));
      if (previous && keyEndpoints.some((e) => e.id === previous)) keysEpSel.value = previous;
      await loadPoolStatus();
      if (!keyEndpoints.length && rows.some((e) => e && e.id)) {
        keysArea.append(h('div', { class: 'hub-note' },
          'Chatbox AI endpoints cannot pool keys yet — each license needs its own activated Instance-Id.'));
      }
    } catch (err) { sayKeys(`Could not load endpoints: ${err.message}`, 'err'); }
  }

  keysEpSel.addEventListener('change', () => { sayKeys(''); loadPoolStatus(); });
  keysAddBtn.addEventListener('click', async () => {
    const endpointId = keysEpSel.value;
    const apiKey = keysInput.value.trim();
    if (!endpointId) { sayKeys('Connect a provider first.', 'err'); return; }
    if (!apiKey) { sayKeys('Paste the extra key first.', 'err'); return; }
    keysAddBtn.disabled = true;
    try {
      const d = await api('/api/providers/keys', {
        method: 'POST',
        json: {
          endpoint_id: endpointId, api_key: apiKey, label: keysLabel.value.trim(),
          priority: keysPriority.value.trim() === '' ? 0 : (parseInt(keysPriority.value, 10) || 0),
        },
      });
      keysInput.value = ''; keysLabel.value = ''; keysPriority.value = '';
      renderPoolStatus(d.pool);
      sayKeys('Key added. Requests rotate to it when the first one is rate-limited.', 'ok');
    } catch (err) { sayKeys(err.message, 'err'); }
    finally { keysAddBtn.disabled = false; }
  });
  keysResetBtn.addEventListener('click', async () => {
    const endpointId = keysEpSel.value;
    if (!endpointId) return;
    try {
      await api(`/api/providers/keys/reset?endpoint_id=${encodeURIComponent(endpointId)}`, { method: 'POST' });
      await loadPoolStatus();
      sayKeys('Cooldowns cleared.', 'ok');
    } catch (err) { sayKeys(err.message, 'err'); }
  });

  keysBox.append(
    h('div', { class: 'hub-note' }, 'Extra keys for one provider. When a key runs out of quota or hits a rate limit, Odysseus retries the same turn on the next key — the conversation, tools and memory stay exactly where they were.'),
    h('div', { class: 'hub-row' }, h('label', {}, 'Provider endpoint'), keysEpSel),
    keysArea,
    h('div', { class: 'hub-row' }, h('label', {}, 'Additional key'), keysInput),
    h('div', { class: 'hub-row' }, h('label', {}, 'Label'), keysLabel),
    h('div', { class: 'hub-row' }, h('label', {}, 'Priority'), keysPriority),
    h('div', { class: 'hub-inline' }, keysAddBtn, keysResetBtn),
    keysStatus);

  const el = h('section', { class: 'hub-pane', dataset: { pane: 'connect' } },
    h('div', { class: 'hub-note' }, 'Pick a provider, paste its API key, and the available models are fetched for you. No URLs to copy.'),
    h('div', { class: 'hub-row' }, h('label', {}, 'Provider'), provSel), keyRow, urlRow,
    h('div', { class: 'hub-inline' }, fetchBtn, keyLink), chatboxBox, note, status, modelsBox, result, keysBox);

  return {
    el,
    async onShow() {
      if (st.presets.length) return;
      loadPoolEndpoints();
      try {
        st.presets = (await api('/api/providers/presets')).presets;
        provSel.textContent = '';
        for (const p of st.presets) provSel.append(h('option', { value: p.id }, p.label));
        applyPreset();
      } catch (err) { say(status, `Could not load providers: ${err.message}`, 'err'); }
    },
  };
}

// --------------------------------------------------------------------------- Auto tab
function autoPane() {
  const enabled = h('input', { type: 'checkbox', checked: auto.enabled(), 'aria-label': 'Use Auto for new messages', dataset: { autoSetting: 'enabled' } });
  const keepLocal = h('input', { type: 'checkbox', checked: auto.keepLocal(), 'aria-label': 'Keep this machine only', dataset: { autoSetting: 'keepLocal' } });
  const routerSel = h('select', { class: 'hub-input', 'aria-label': 'Router model' });
  const defaultSel = h('select', { class: 'hub-input', 'aria-label': 'Default model' });
  const keepDefault = h('input', { type: 'checkbox', 'aria-label': 'Keep local by default' });
  const listBox = h('div', { class: 'hub-list' });
  const saveBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Save pool');
  const status = h('div', { class: 'hub-status', role: 'status' });
  let pool = [];
  const say = (text, cls = '') => { status.textContent = text; status.className = `hub-status ${cls}`.trim(); };

  function fillSelect(sel, current, blank) {
    sel.textContent = '';
    sel.append(h('option', { value: '' }, blank));
    for (const e of pool) sel.append(h('option', { value: refOf(e) }, labelFor(e)));
    sel.value = pool.some((e) => refOf(e) === current) ? current : '';
  }

  function renderPool() {
    listBox.textContent = '';
    if (!pool.length) listBox.append(h('div', { class: 'hub-note' }, 'The pool is empty. Use the Connect tab and keep “Also add to the Auto pool” ticked.'));
    pool.forEach((e, i) => {
      const tags = h('input', { class: 'hub-input', type: 'text', value: (e.tags || []).join(', '), placeholder: 'tags: code, fast, reasoning', 'aria-label': `Tags for ${e.model}` });
      tags.addEventListener('change', () => { e.tags = tags.value.split(',').map((t) => t.trim()).filter(Boolean); });
      const rm = h('button', { class: 'hub-btn', type: 'button', 'aria-label': `Remove ${e.model}` }, 'Remove');
      rm.addEventListener('click', () => { pool.splice(i, 1); renderPool(); fillSelect(routerSel, routerSel.value, '(none: use pool order)'); fillSelect(defaultSel, defaultSel.value, '(first in pool)'); });
      listBox.append(h('div', { class: 'hub-model' }, h('span', { class: 'hub-model-name' }, e.label || e.model),
        h('span', { class: 'hub-model-id' }, e.endpoint_name || ''), h('span', { class: `hub-badge ${e.local ? 'local' : ''}` }, e.local ? 'offline' : 'cloud'),
        e.free ? h('span', { class: 'hub-badge free' }, 'free') : null, e.available === false ? h('span', { class: 'hub-badge' }, 'endpoint removed') : null, tags, rm));
    });
  }

  enabled.addEventListener('change', () => auto.setEnabled(enabled.checked));
  keepLocal.addEventListener('change', () => auto.setKeepLocal(keepLocal.checked));
  saveBtn.addEventListener('click', async () => {
    saveBtn.disabled = true;
    try {
      const r = await poolStore.save(pool, { router_ref: routerSel.value, default_ref: defaultSel.value, keep_local_default: keepDefault.checked });
      say(`Saved ${r.saved} model${r.saved === 1 ? '' : 's'}${r.dropped ? ` (${r.dropped} dropped)` : ''}.`, 'ok');
      await load();
    } catch (err) { say(err.message, 'err'); } finally { saveBtn.disabled = false; }
  });

  async function load() {
    try {
      const d = await poolStore.load();
      pool = d.pool.map((e) => ({ ...e }));
      fillSelect(routerSel, d.settings.router_ref, '(none: use pool order)');
      fillSelect(defaultSel, d.settings.default_ref, '(first in pool)');
      keepDefault.checked = !!d.settings.keep_local_default;
      enabled.checked = auto.enabled(); keepLocal.checked = auto.keepLocal();
      renderPool();
    } catch (err) { say(err.message, 'err'); }
  }

  const el = h('section', { class: 'hub-pane hidden', dataset: { pane: 'auto' } },
    h('div', { class: 'hub-note' }, 'Auto sends each message to the best model in your pool. A small router model (cloud or offline) makes the pick; if it is down, the default model is used.'),
    h('div', { class: 'hub-inline' }, h('label', {}, enabled, ' Use Auto for new messages'), h('label', {}, keepLocal, ' Keep-local: only offline models, and the router must be offline too')),
    h('div', { class: 'hub-row' }, h('label', {}, 'Router model'), routerSel),
    h('div', { class: 'hub-row' }, h('label', {}, 'Default model (when the router is unavailable)'), defaultSel),
    h('div', { class: 'hub-inline' }, h('label', {}, keepDefault, ' Keep-local by default for council runs')),
    listBox, h('div', { class: 'hub-inline' }, saveBtn), status);
  return { el, onShow: load };
}

// --------------------------------------------------------------------------- Council tab
const PERSONAS = [['', 'No persona'], ['researcher', 'Researcher'], ['logician', 'Logician'], ['contrarian', 'Contrarian'], ['builder', 'Builder']];
const MODES = [['debate', 'Debate: members revise after reading each other'], ['fanout', 'Fan-out: independent answers, chair merges'], ['verify', 'Verify: a worker drafts, the council reviews it']];

function councilPane() {
  let pool = [];
  let members = [];
  let chairFallbacks = [];
  let abort = null;
  const modeSel = h('select', { class: 'hub-input', 'aria-label': 'Council mode' }, MODES.map(([v, t]) => h('option', { value: v }, t)));
  const rounds = h('select', { class: 'hub-input', 'aria-label': 'Rounds' }, [1, 2, 3].map((n) => h('option', { value: n, ...(n === 2 ? { selected: true } : {}) }, `${n} round${n > 1 ? 's' : ''}`)));
  const chairSel = h('select', { class: 'hub-input', 'aria-label': 'Chair model' });
  const workerSel = h('select', { class: 'hub-input', 'aria-label': 'Worker model' });
  const workerRow = h('div', { class: 'hub-row hidden' }, h('label', {}, 'Worker (drafts the answer the council will verify; an offline model is typical)'), workerSel);
  const skillSel = h('select', { class: 'hub-input', 'aria-label': 'Skill' }, h('option', { value: '' }, 'No skill'));
  const scopeSel = h('select', { class: 'hub-input', 'aria-label': 'Skill scope' }, h('option', { value: 'chair' }, 'Skill: chair only (final voice)'), h('option', { value: 'all' }, 'Skill: every member'));
  const keepLocal = h('input', { type: 'checkbox', 'aria-label': 'Keep local' });
  const question = h('textarea', { class: 'hub-input', placeholder: 'What should the council work on?', 'aria-label': 'Question' });
  const membersBox = h('div', { class: 'hub-members' });
  const addMember = h('button', { class: 'hub-btn', type: 'button' }, 'Add member');
  const buildBtn = h('button', { class: 'hub-btn', type: 'button', title: 'Pick distinct models from your pool and fill the seats for you' }, 'Build my council');
  const estimate = h('div', { class: 'hub-note' });
  const runBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Run council');
  const status = h('div', { class: 'hub-status', role: 'status' });
  const out = h('div', { class: 'hub-out' });
  const say = (text, cls = '') => { status.textContent = text; status.className = `hub-status ${cls}`.trim(); };
  const nameOf = (ref) => { const e = pool.find((x) => refOf(x) === ref); return e ? (e.label || e.model) : ref.split('::')[1] || ref; };

  function fill(sel, keep, blank) {
    sel.textContent = '';
    if (blank) sel.append(h('option', { value: '' }, blank));
    for (const e of pool) sel.append(h('option', { value: refOf(e) }, labelFor(e)));
    if (keep && pool.some((e) => refOf(e) === keep)) sel.value = keep;
  }

  function renderMembers() {
    membersBox.textContent = '';
    members.forEach((m, i) => {
      const ms = h('select', { class: 'hub-input', 'aria-label': `Member ${i + 1} model` });
      for (const e of pool) ms.append(h('option', { value: refOf(e) }, labelFor(e)));
      ms.value = m.ref; ms.addEventListener('change', () => { m.ref = ms.value; });
      const ps = h('select', { class: 'hub-input', 'aria-label': `Member ${i + 1} persona` }, PERSONAS.map(([v, t]) => h('option', { value: v }, t)));
      ps.value = m.persona; ps.addEventListener('change', () => { m.persona = ps.value; });
      const rm = h('button', { class: 'hub-btn', type: 'button', 'aria-label': `Remove member ${i + 1}` }, 'Remove');
      rm.addEventListener('click', () => { members.splice(i, 1); renderMembers(); refreshEstimate(); });
      membersBox.append(h('div', { class: 'hub-inline' }, ms, ps, rm));
    });
    addMember.disabled = members.length >= 8 || !pool.length;
  }

  let estTimer = null;
  function refreshEstimate() {
    clearTimeout(estTimer);
    estTimer = setTimeout(async () => {
      if (!members.length) { estimate.textContent = ''; return; }
      try {
        const p = await api('/api/council/plan', { method: 'POST', json: { mode: modeSel.value, members: members.length, rounds: Number(rounds.value) } });
        estimate.textContent = `About ${p.calls} model calls, roughly ${p.x_single_call}× the tokens of one answer (rough estimate). ${councilCostText(p.calls, members)}`;
      } catch (_) { estimate.textContent = ''; }
    }, 150);
  }

  function addCard(title, text, { open = false, cls = '', tag = '' } = {}) {
    const card = h('details', { class: `hub-card ${cls}`.trim(), ...(open ? { open: true } : {}) }, h('summary', {}, title, tag ? h('span', { class: 'hub-badge' }, tag) : null), h('pre', { class: 'hub-pre' }, text || ''));
    out.append(card); return card;
  }

  function onEvent(ev) {
    if (ev.type === 'start') {
      say(`${ev.mode} · ${ev.members.length} members · about ${ev.estimate.calls} calls`);
    } else if (ev.type === 'draft') {
      addCard(`Worker draft · ${nameOf(ev.ref)}`, ev.text, { open: true, tag: ev.ok ? '' : 'no draft' });
    } else if (ev.type === 'member') {
      const fellBack = ev.ok && ev.answered_ref && ev.answered_ref !== ev.ref;
      const tag = ev.refused ? 'declined'
        : (!ev.ok ? `failed${ev.error ? ` (${ev.error})` : ''}` : (fellBack ? `fallback: ${nameOf(ev.answered_ref)}` : ''));
      addCard(`${ev.name} · round ${ev.round}`, ev.text || '(no answer)', { open: ev.round === 1 && ev.ok, tag });
    } else if (ev.type === 'chair') {
      const fellBack = ev.answered_ref && ev.answered_ref !== ev.ref;
      const tag = ev.refused ? 'declined' : (fellBack ? `fallback: ${nameOf(ev.answered_ref)}` : '');
      const card = addCard('Final answer (chair)', ev.text, { open: true, cls: 'final', tag });
      const copy = h('button', { class: 'hub-btn', type: 'button' }, 'Copy');
      copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(ev.text); copy.textContent = 'Copied'; } catch (_) { copy.textContent = 'Copy failed'; } });
      card.append(copy);
    } else if (ev.type === 'error') {
      say(ev.message, 'err');
    } else if (ev.type === 'done') {
      say(`Done: ${ev.calls} calls, ${ev.answered} answered${ev.declined ? `, ${ev.declined} declined` : ''}${ev.failed ? `, ${ev.failed} failed` : ''}.`, 'ok');
    }
  }

  async function run() {
    if (abort) { abort.abort(); return; }                       // second click = Stop
    const q = question.value.trim();
    if (!q) { say('Type a question first.', 'err'); return; }
    if (!chairSel.value) { say('Pick a chair model.', 'err'); return; }
    if (!members.length) { say('Add at least one member.', 'err'); return; }
    if (modeSel.value === 'verify' && !workerSel.value) { say('Verify mode needs a worker model.', 'err'); return; }
    out.textContent = ''; say('Running…');
    abort = new AbortController(); runBtn.textContent = 'Stop';
    const body = { question: q, mode: modeSel.value,
      members: members.map((m) => ({ ref: m.ref, persona: m.persona || undefined, fallbacks: m.fallbacks || [] })),
      chair: chairSel.value, chair_fallbacks: chairFallbacks,
      rounds: Number(rounds.value), worker: modeSel.value === 'verify' ? workerSel.value : '', skill: skillSel.value, skill_scope: scopeSel.value, keep_local: keepLocal.checked };
    try {
      const res = await fetch('/api/council/run', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: abort.signal });
      if (!res.ok) { let d = null; try { d = await res.json(); } catch (_) { /* no body */ } throw new Error(typeof (d && d.detail) === 'string' ? d.detail : `HTTP ${res.status}`); }
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const parsed = parseSseChunk(buf, dec.decode(value, { stream: true }));
        buf = parsed.rest; parsed.events.forEach(onEvent);
      }
    } catch (err) { if (err.name === 'AbortError') say('Stopped.'); else say(err.message, 'err'); }
    finally { abort = null; runBtn.textContent = 'Run council'; }
  }

  async function buildCouncil() {
    buildBtn.disabled = true;
    try {
      const built = await api('/api/council/build', { method: 'POST', json: {
        members: Math.max(1, members.length || 4), mode: modeSel.value,
        rounds: Number(rounds.value), keep_local: keepLocal.checked } });
      const applied = councilFromBuild(built, pool);
      if (!applied.members.length) { say('The pool has no usable model for a council yet. Connect a provider first.', 'err'); return; }
      members = applied.members;
      if (applied.chair) chairSel.value = applied.chair;
      chairFallbacks = applied.chairFallbacks;
      renderMembers(); refreshEstimate();
      say(applied.note || `Built ${members.length} seats.`, 'ok');
    } catch (err) { say(err.message, 'err'); } finally { buildBtn.disabled = false; }
  }

  buildBtn.addEventListener('click', buildCouncil);
  modeSel.addEventListener('change', () => { workerRow.classList.toggle('hidden', modeSel.value !== 'verify'); rounds.classList.toggle('hidden', modeSel.value !== 'debate'); refreshEstimate(); });
  rounds.addEventListener('change', refreshEstimate);
  addMember.addEventListener('click', () => { if (pool.length) { members.push({ ref: refOf(pool[members.length % pool.length]), persona: '' }); renderMembers(); refreshEstimate(); } });
  runBtn.addEventListener('click', run);

  const el = h('section', { class: 'hub-pane hidden', dataset: { pane: 'council' } },
    h('div', { class: 'hub-note' }, 'A council is separate calls, not one mind: each member is its own request, and the app pastes their answers into each other’s next prompt. The same model can sit in several seats, each with a different persona.'),
    h('div', { class: 'hub-label' }, 'Members'), membersBox, h('div', { class: 'hub-inline' }, addMember, buildBtn),
    h('div', { class: 'hub-inline' }, modeSel, rounds), workerRow,
    h('div', { class: 'hub-row' }, h('label', {}, 'Chair (writes the final answer; does not vote)'), chairSel),
    h('div', { class: 'hub-inline' }, skillSel, scopeSel, h('label', {}, keepLocal, ' Keep-local: offline models only')),
    question, estimate, h('div', { class: 'hub-inline' }, runBtn), status, out);

  return {
    el,
    onHide() { if (abort) abort.abort(); },
    async onShow() {
      try {
        const d = await poolStore.load();
        pool = d.pool.filter((e) => e.available !== false);
        fill(chairSel, chairSel.value, ''); fill(workerSel, workerSel.value, '(pick a worker)');
        if (!chairSel.value && pool.length) chairSel.value = refOf(pool[0]);
        const local = pool.find((e) => e.local); if (local && !workerSel.value) workerSel.value = refOf(local);
        keepLocal.checked = auto.keepLocal() || !!d.settings.keep_local_default;
        if (!members.length && pool.length) {
          const base = pool.slice(0, 3); const personas = ['researcher', 'logician', 'contrarian'];
          members = Array.from({ length: Math.max(3, base.length) }, (_, i) => ({ ref: refOf(base[i % base.length]), persona: personas[i] }));
        }
        members = members.filter((m) => pool.some((e) => refOf(e) === m.ref));
        renderMembers(); refreshEstimate();
        if (!pool.length) say('The pool is empty. Connect a provider first and keep “Also add to the Auto pool” ticked.', 'err');
        else if (status.className.includes('err')) say('');
      } catch (err) { say(err.message, 'err'); }
      try {
        const s = await api('/api/skills');
        const names = (s.skills || []).map((x) => x && x.name).filter(Boolean);
        const keep = skillSel.value;
        skillSel.textContent = ''; skillSel.append(h('option', { value: '' }, 'No skill'));
        for (const n of names) skillSel.append(h('option', { value: n }, n));
        skillSel.value = names.includes(keep) ? keep : '';
      } catch (_) { /* skills are optional */ }
    },
  };
}

// --------------------------------------------------------------------------- Team tab (Track A6)
function teamPane() {
  let roles = TEAM_ROLES.map((r) => ({ ...r, enabled: true }));
  let abort = null;
  const task = h('textarea', { class: 'hub-input', placeholder: 'What should the team build?', 'aria-label': 'Team task' });
  const rolesBox = h('div', { class: 'hub-members' });
  const runBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Run team');
  const status = h('div', { class: 'hub-status', role: 'status' });
  const out = h('div', { class: 'hub-out' });
  const say = (text, cls = '') => { status.textContent = text; status.className = `hub-status ${cls}`.trim(); };

  function renderRoles() {
    rolesBox.textContent = '';
    roles.forEach((r) => {
      const box = h('input', { type: 'checkbox', checked: r.enabled, 'aria-label': `Role ${r.label}` });
      box.addEventListener('change', () => { r.enabled = box.checked; });
      rolesBox.append(h('div', { class: 'hub-inline' }, h('label', {}, box, ` ${r.label}`)));
    });
  }

  function addCard(title, text, { open = false } = {}) {
    const card = h('details', { class: 'hub-card', ...(open ? { open: true } : {}) }, h('summary', {}, title), h('pre', { class: 'hub-pre' }, text || ''));
    out.append(card); return card;
  }

  let budget = { used: 0, limit: 0, round: 0, maxRounds: 0, verdict: '' };
  const budgetLine = () => { const line = teamBudgetLine({ ...budget, status: '' }); status.dataset.budget = line; return line; };

  function onEvent(ev) {
    if (ev.type === 'start') {
      budget = { used: 0, limit: ev.max_calls || 0, round: 0, maxRounds: ev.max_revisions || 0, verdict: '' };
      say(`Running ${ev.roles.length} roles…`);
    } else if (ev.type === 'role_start') {
      if (ev.used) budget.used = ev.used;
      if (ev.limit) budget.limit = ev.limit;
      if (ev.revision) budget.round = ev.revision;
    } else if (ev.type === 'role_done') {
      const title = ev.revision ? `${teamRoleLabel(ev.role)} · revision ${ev.revision}` : teamRoleLabel(ev.role);
      addCard(title, ev.text, { open: true });
    } else if (ev.type === 'revision') {
      budget.round = ev.round || budget.round;
      budget.maxRounds = ev.max_rounds || budget.maxRounds;
      say(`Reviewer asked for changes — revision ${ev.round}/${ev.max_rounds}…`);
    } else if (ev.type === 'budget') {
      budget.used = ev.used || budget.used; budget.limit = ev.limit || budget.limit;
      say(ev.message || 'Call cap reached.', 'warn');
    } else if (ev.type === 'role_failed') say(ev.message, 'err');
    else if (ev.type === 'done') {
      budget.used = ev.calls || budget.used; budget.limit = ev.limit || budget.limit;
      budget.round = ev.revisions || budget.round; budget.verdict = ev.verdict || '';
      const card = addCard('Merged result', ev.merged, { open: true, cls: 'final' });
      const copy = h('button', { class: 'hub-btn', type: 'button' }, 'Copy');
      copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(ev.merged); copy.textContent = 'Copied'; } catch (_) { copy.textContent = 'Copy failed'; } });
      card.append(copy);
      say(`Done${ev.verdict ? ` · ${ev.verdict}` : ''}${ev.stopped === 'budget' ? ' (call cap)' : ''}.`, 'ok');
    } else if (ev.type === 'error') say(ev.message, 'err');
    if (ev.used || ev.limit) budgetLine();
  }

  async function run() {
    if (abort) { abort.abort(); return; }
    const q = task.value.trim();
    if (!q) { say('Type a task first.', 'err'); return; }
    const picked = roles.filter((r) => r.enabled).map((r) => r.key);
    if (!picked.length) { say('Pick at least one role.', 'err'); return; }
    out.textContent = ''; say('Running…');
    abort = new AbortController(); runBtn.textContent = 'Stop';
    try {
      const res = await fetch('/api/team/run', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ task: q, roles: picked }), signal: abort.signal });
      if (!res.ok) { let d = null; try { d = await res.json(); } catch (_) { /* no body */ } throw new Error(typeof (d && d.detail) === 'string' ? d.detail : `HTTP ${res.status}`); }
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const parsed = parseSseChunk(buf, dec.decode(value, { stream: true }));
        buf = parsed.rest; parsed.events.forEach(onEvent);
      }
    } catch (err) { if (err.name === 'AbortError') say('Stopped.'); else say(err.message, 'err'); }
    finally { abort = null; runBtn.textContent = 'Run team'; }
  }

  runBtn.addEventListener('click', run);
  renderRoles();

  const el = h('section', { class: 'hub-pane hidden', dataset: { pane: 'team' } },
    h('div', { class: 'hub-note' }, 'The team runs architect → implementer → reviewer over one shared brief, with every artifact saved to memory. A REVISE verdict sends the work back to the implementer for up to two rounds; the run stops at its call cap and tells you why.'),
    h('div', { class: 'hub-label' }, 'Roles'), rolesBox,
    task, h('div', { class: 'hub-inline' }, runBtn), status, out);

  return {
    el,
    onHide() { if (abort) abort.abort(); },
    async onShow() {
      try {
        const d = await api('/api/team/roles');
        if (Array.isArray(d.roles) && d.roles.length) {
          roles = d.roles.map((r) => ({ key: r.key, label: r.label, enabled: true }));
          renderRoles();
        }
      } catch (_) { /* roles are optional; defaults already shown */ }
    },
  };
}

// --------------------------------------------------------------------------- Hermes run pane (Track E4)
function hermesPane() {
  let abort = null;
  let state = {};
  const task = h('textarea', { class: 'hub-input', placeholder: 'What should the harness do? It can read, write and run commands in the workspace.', 'aria-label': 'Hermes task' });
  const groupSel = h('select', { class: 'hub-select', 'aria-label': 'Model tier' },
    h('option', { value: 'hermes-tier-c' }, 'Tier C — fast tools / JSON'),
    h('option', { value: 'hermes-tier-a' }, 'Tier A — reasoning (slower)'),
    h('option', { value: 'hermes-tier-b' }, 'Tier B — vision / documents'));
  const stepsIn = h('input', { class: 'hub-input', type: 'number', min: '1', max: '40', value: '12', 'aria-label': 'Max steps', title: 'Model turns before it stops' });
  const toolsIn = h('input', { class: 'hub-input', type: 'number', min: '1', max: '60', value: '20', 'aria-label': 'Max tool calls', title: 'Tool calls before it stops' });
  const runBtn = h('button', { class: 'hub-btn primary', type: 'button' }, 'Run harness');
  const status = h('div', { class: 'hub-status', role: 'status' });
  const summary = h('div', { class: 'hub-note' });
  const out = h('div', { class: 'hub-out' });
  const say = (text, cls = '') => { status.textContent = text; status.className = `hub-status ${cls}`.trim(); };

  function addRow(row) {
    if (!row) return null;
    const card = h('details', { class: 'hub-card', ...(row.kind === 'done' ? { open: true } : {}) },
      h('summary', { class: row.cls ? `hub-${row.cls}` : '' }, row.label),
      h('pre', { class: 'hub-pre' }, row.text || ''));
    out.append(card);
    out.scrollTop = out.scrollHeight;
    return card;
  }

  function onEvent(ev) {
    state = hermesRunState(state, ev);
    summary.textContent = hermesBudgetText(state);
    const row = hermesStepRow(ev);
    if (row) addRow(row);
    if (ev.type === 'start') say('Running…');
    else if (ev.type === 'done') say('Done.', 'ok');
    else if (ev.type === 'error') say(ev.message || 'Stopped.', 'err');
    else if (ev.type === 'tool') say(`${ev.name} ${ev.ok ? 'ok' : 'failed'}`, ev.ok ? '' : 'err');
  }

  async function run() {
    if (abort) { abort.abort(); return; }
    const q = task.value.trim();
    if (!q) { say('Describe the task first.', 'err'); return; }
    out.textContent = ''; state = {}; summary.textContent = '';
    say('Starting…');
    abort = new AbortController(); runBtn.textContent = 'Stop';
    try {
      const res = await fetch('/api/hermes/run', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task: q, group: groupSel.value, max_steps: Number(stepsIn.value) || 12, max_tool_calls: Number(toolsIn.value) || 20 }),
        signal: abort.signal,
      });
      if (!res.ok) {
        let d = null; try { d = await res.json(); } catch (_) { /* no body */ }
        throw new Error(typeof (d && d.detail) === 'string' ? d.detail : `HTTP ${res.status}`);
      }
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const parsed = parseSseChunk(buf, dec.decode(value, { stream: true }));
        buf = parsed.rest; parsed.events.forEach((ev) => { if (ev.type !== '__done__') onEvent(ev); });
      }
    } catch (err) { if (err.name === 'AbortError') say('Stopped.'); else say(err.message, 'err'); }
    finally { abort = null; runBtn.textContent = 'Run harness'; }
  }

  runBtn.addEventListener('click', run);

  const el = h('section', { class: 'hub-pane hidden', dataset: { pane: 'hermes' } },
    h('div', { class: 'hub-note' }, 'The harness runs a ReAct loop in the workspace: it reads, writes and runs commands, one tool call per turn, paced so it cannot trigger provider rate limits. Every step is logged below.'),
    summary,
    h('div', { class: 'hub-label' }, 'Task'), task,
    h('div', { class: 'hub-inline' }, groupSel,
      h('label', { title: 'Model turns before it stops' }, 'Steps ', stepsIn),
      h('label', { title: 'Tool calls before it stops' }, 'Tools ', toolsIn)),
    h('div', { class: 'hub-inline' }, runBtn), status, out);

  return {
    el,
    onHide() { if (abort) abort.abort(); },
    async onShow() {
      try {
        const d = await api('/api/hermes/status');
        const line = hermesStatusText(d);
        if (line) summary.textContent = line;
        if (d && d.degraded) say('litellm is not installed — running on the llm_core fallback (slower, no tiers).', 'err');
      } catch (err) { say(err.message, 'err'); }
    },
  };
}

// --------------------------------------------------------------------------- hub shell
let hub = null;
function ensureHub() {
  if (hub) return hub;
  injectCss();
  const panes = { connect: connectPane(), auto: autoPane(), council: councilPane(), team: teamPane(), hermes: hermesPane() };
  const titles = { connect: 'Connect', auto: 'Auto pool', council: 'Council', team: 'Team', hermes: 'Hermes' };
  const btns = {};
  const root = h('div', { id: 'hub-modal', class: 'modal hidden' });
  const close = () => {
    for (const pane of Object.values(panes)) { try { if (pane.onHide) pane.onHide(); } catch (_) { /* closing must always work */ } }
    root.classList.add('hidden');
  };
  function show(id) {
    for (const [k, p] of Object.entries(panes)) { p.el.classList.toggle('hidden', k !== id); btns[k].classList.toggle('active', k === id); btns[k].setAttribute('aria-selected', String(k === id)); }
    panes[id].onShow();
  }
  for (const id of Object.keys(panes)) btns[id] = h('button', { class: 'hub-tab', type: 'button', role: 'tab', dataset: { tab: id }, onclick: () => show(id) }, titles[id]);
  root.append(h('div', { class: 'modal-content hub-content', role: 'dialog', 'aria-label': 'Providers, Auto and Council', style: 'background:var(--bg)' },
    h('div', { class: 'modal-header' }, h('h4', {}, 'Providers · Auto · Council · Team · Hermes'), h('button', { class: 'close-btn', type: 'button', 'aria-label': 'Close', onclick: close }, '✖')),
    h('div', { class: 'hub-tabs', role: 'tablist' }, Object.values(btns)),
    h('div', { class: 'modal-body hub-body' }, Object.values(panes).map((p) => p.el))));
  root.addEventListener('click', (e) => { if (e.target === root) close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !root.classList.contains('hidden')) close(); });
  document.body.append(root);
  hub = { root, show, close, open(tab = 'connect') { root.classList.remove('hidden'); show(tab); } };
  return hub;
}

// --------------------------------------------------------------------------- entry points
function mountPickerControls() {
  const menu = document.getElementById('model-picker-menu');
  if (!menu || menu.querySelector('[data-hub-mounted]')) return;
  const addBtn = document.getElementById('model-picker-add-models-btn');
  if (addBtn) {
    const keyBtn = h('button', { type: 'button', class: 'model-picker-action-btn', id: 'model-picker-connect-btn', title: 'Connect a provider with an API key', 'aria-label': 'Connect a provider with an API key', dataset: { hubMounted: '1' } }, 'API key');
    keyBtn.addEventListener('click', (e) => { e.stopPropagation(); ensureHub().open('connect'); });
    addBtn.insertAdjacentElement('afterend', keyBtn);
  }
  const list = document.getElementById('model-picker-list');
  const enabled = h('input', { type: 'checkbox', checked: auto.enabled(), 'aria-label': 'Auto mode', dataset: { autoSetting: 'enabled' } });
  const keep = h('input', { type: 'checkbox', checked: auto.keepLocal(), 'aria-label': 'Keep local', dataset: { autoSetting: 'keepLocal' } });
  enabled.addEventListener('change', () => auto.setEnabled(enabled.checked));
  keep.addEventListener('change', () => auto.setKeepLocal(keep.checked));
  const poolBtn = h('button', { type: 'button', class: 'hub-btn', title: 'Edit the Auto pool' }, 'Pool');
  poolBtn.addEventListener('click', (e) => { e.stopPropagation(); ensureHub().open('auto'); });
  const councilBtn = h('button', { type: 'button', class: 'hub-btn', title: 'Open the council' }, 'Council');
  councilBtn.addEventListener('click', (e) => { e.stopPropagation(); ensureHub().open('council'); });
  const teamBtn = h('button', { type: 'button', class: 'hub-btn', title: 'Open the agent team' }, 'Team');
  teamBtn.addEventListener('click', (e) => { e.stopPropagation(); ensureHub().open('team'); });
  const hermesBtn = h('button', { type: 'button', class: 'hub-btn', title: 'Open the Hermes harness (paced tool loop)' }, 'Hermes');
  hermesBtn.addEventListener('click', (e) => { e.stopPropagation(); ensureHub().open('hermes'); });
  const row = h('div', { class: 'hub-inline', style: 'padding:6px 10px;border-bottom:1px solid var(--border);font-size:.85em', dataset: { hubMounted: '1' } },
    h('label', { title: 'Let the router pick a model for each message' }, enabled, ' Auto'), h('label', { title: 'Offline models only' }, keep, ' Keep local'), poolBtn, councilBtn, teamBtn, hermesBtn);
  if (list) list.insertAdjacentElement('beforebegin', row); else menu.append(row);
}

export function init() {
  injectCss();
  mountPickerControls();
}

if (typeof window !== 'undefined') {
  window.odysseusAuto = auto;
  window.odysseusHub = { open: (tab) => ensureHub().open(tab), close: () => hub && hub.close() };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
}
