#!/usr/bin/env node
// Seed a FRESH Home Assistant instance into a deterministic, network-free demo-only state:
//   1. onboarding (admin/password)
//   2. add the demo config entries (one per persona) via the config-flow REST API
//   3. complete each entry's OPTIONS flow (selects the watch — without this NO entities are created)
//   4. enable the disabled-by-default card entities (alarms/silents/message/xcoin/buttons/…)
//   5. trigger a functions refresh so alarm/silent/chat data populates
//   6. build a per-watch dashboard ("Xplora Demo") with all the bundled cards
// No real Xplora login is ever performed (ADR 0009) — the demo swap keys off the email sentinel.
//
// This is the shared fixture recipe for browser e2e: the Playwright `globalSetup` imports
// `seedDemoHa`; it also runs standalone as a CLI:
//   node tests/e2e/seed-demo.mjs [baseUrl]     # default $HA_URL or http://localhost:8123
//
// Prerequisites (caller's job): HA already running and FRESH (onboarding not done), with the
// integration discoverable (`<config>/custom_components/xplora_watch`). Node 18+ (fetch) / 22+ (WebSocket).

import { PERSONAS, slug } from "./demo-personas.mjs";

const DEFAULT_URL = process.env.HA_URL || "http://localhost:8123";
const OWNER = { name: "E2E Admin", username: "admin", password: "password", language: "en" };
const CRED_DEFAULTS = { password: "demo", language: "en", timezone: "Europe/Berlin", userlang: "en-GB" };
const DASHBOARD = { title: "Xplora Demo", url_path: "xplora-demo", icon: "mdi:watch" };
// The device name is "{ward} Watch ({alias})" (entity.py); recover the alias from the trailing
// "(…)" so each view's path can be keyed on the JS-owned alias, not the Python-owned ward name.
const aliasFromDeviceName = (name) => (/\(([^)]+)\)\s*$/.exec(name) || [])[1];

export async function seedDemoHa(baseUrl = DEFAULT_URL) {
  const base = baseUrl.replace(/\/$/, "");
  const clientId = `${base}/`;
  let token = null;
  let ownerTokens = null; // full /auth/token response — reused by the e2e harness to authenticate the browser

  async function req(method, path, { json, form } = {}) {
    const headers = {};
    let body;
    if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
    if (form !== undefined) { headers["Content-Type"] = "application/x-www-form-urlencoded"; body = new URLSearchParams(form).toString(); }
    if (token) headers["Authorization"] = `Bearer ${token}`;
    const res = await fetch(`${base}${path}`, { method, headers, body });
    const text = await res.text();
    let data; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    return { status: res.status, ok: res.ok, data };
  }
  const fail = (msg, extra) => { throw new Error(extra !== undefined ? `${msg}\n${JSON.stringify(extra, null, 2)}` : msg); };

  // Open one authenticated WebSocket session and run `fn(call)` against it (call(type, extra) → result).
  function withWs(fn) {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(`${base.replace(/^http/, "ws")}/api/websocket`);
      let id = 0; const pending = new Map();
      const timer = setTimeout(() => { try { ws.close(); } catch {} reject(new Error("ws timeout")); }, 90000);
      const call = (type, extra = {}) => new Promise((res, rej) => { const mid = ++id; pending.set(mid, { res, rej }); ws.send(JSON.stringify({ id: mid, type, ...extra })); });
      ws.addEventListener("message", async (ev) => {
        const m = JSON.parse(ev.data);
        if (m.type === "auth_required") return ws.send(JSON.stringify({ type: "auth", access_token: token }));
        if (m.type === "auth_invalid") { clearTimeout(timer); ws.close(); return reject(new Error("ws auth invalid")); }
        if (m.type === "auth_ok") { try { const r = await fn(call); clearTimeout(timer); ws.close(); resolve(r); } catch (e) { clearTimeout(timer); ws.close(); reject(e); } return; }
        if (m.type === "result") { const p = pending.get(m.id); if (p) { pending.delete(m.id); m.success ? p.res(m.result) : p.rej(new Error(JSON.stringify(m.error))); } }
      });
      ws.addEventListener("error", () => { clearTimeout(timer); reject(new Error("ws error")); });
    });
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // --- 1. onboarding ----------------------------------------------------------------------------
  const steps = await req("GET", "/api/onboarding");
  if (steps.status === 404) fail("onboarding endpoint missing — HA not ready?", steps);
  if ((Array.isArray(steps.data) ? steps.data : []).some((s) => s.step === "user" && s.done))
    fail("HA is not fresh — the 'user' onboarding step is already done. Seed against an empty config dir.", steps.data);
  const u = await req("POST", "/api/onboarding/users", { json: { client_id: clientId, ...OWNER } });
  if (!u.ok || !u.data?.auth_code) fail("onboarding/users failed", u);
  const t = await req("POST", "/auth/token", { form: { grant_type: "authorization_code", code: u.data.auth_code, client_id: clientId } });
  if (!t.ok || !t.data?.access_token) fail("token exchange failed", t);
  token = t.data.access_token;
  ownerTokens = t.data; // { access_token, refresh_token, expires_in, token_type } — for browser auth
  console.log("✓ owner created + token acquired (admin/password)");
  for (const step of ["core_config", "analytics"]) await req("POST", `/api/onboarding/${step}`, { json: {} });
  await req("POST", "/api/onboarding/integration", { json: { client_id: clientId, redirect_uri: `${base}/?auth_callback=1` } });
  console.log("✓ onboarding complete");

  // --- 2. add the demo entries via the config flow (one per persona) ----------------------------
  for (const { email, alias } of PERSONAS) {
    const start = await req("POST", "/api/config/config_entries/flow", { json: { handler: "xplora_watch", show_advanced_options: false } });
    if (!start.ok) fail(`flow start failed for ${email} (is the integration discoverable via <config>/custom_components?)`, start);
    const flowId = start.data.flow_id;
    if (start.data.type === "menu") {
      const m = await req("POST", `/api/config/config_entries/flow/${flowId}`, { json: { next_step_id: "user_email" } });
      if (m.data?.step_id !== "user_email") fail(`menu→user_email failed for ${email}`, m);
    }
    const cred = await req("POST", `/api/config/config_entries/flow/${flowId}`, { json: { email, ...CRED_DEFAULTS } });
    if (cred.data?.step_id !== "alias") fail(`credentials step did not advance to alias for ${email}`, cred);
    const created = await req("POST", `/api/config/config_entries/flow/${flowId}`, { json: { account_alias: alias } });
    if (created.data?.type !== "create_entry") fail(`entry not created for ${email}`, created);
    console.log(`✓ added demo entry: ${alias.padEnd(8)} (${email})`);
  }

  // --- 3. complete each entry's OPTIONS flow (selects the watch → creates entities) -------------
  const entries = (await withWs((call) => call("config_entries/get"))).filter((e) => e.domain === "xplora_watch");
  for (const e of entries) {
    const start = await req("POST", "/api/config/config_entries/options/flow", { json: { handler: e.entry_id, show_advanced_options: true } });
    if (!start.ok || start.data?.step_id !== "init") fail(`options flow start failed for ${e.title}`, start);
    const input = {};
    for (const f of start.data.data_schema || []) if (f.default !== undefined) input[f.name] = f.default;
    // Pin "refresh on card render" off rather than trusting the default: with it on, a card's own
    // refresh could merge with a test's button press and skew the multi-watch timing check.
    if ("refresh_on_card_render" in input) input.refresh_on_card_render = false;
    const done = await req("POST", `/api/config/config_entries/options/flow/${start.data.flow_id}`, { json: input });
    if (done.data?.type !== "create_entry") fail(`options flow submit failed for ${e.title}`, done);
    console.log(`✓ options set (watch selected): ${e.title}`);
  }
  await sleep(4000); // let the entries reload and create entities

  // --- 4. enable disabled-by-default entities, then 5. build dashboards -------------------------
  const { built: summary, expectUpdateBtns } = await withWs(async (call) => {
    const reg = (await call("config/entity_registry/list")).filter((e) => e.platform === "xplora_watch");
    for (const e of reg.filter((e) => e.disabled_by)) await call("config/entity_registry/update", { entity_id: e.entity_id, disabled_by: null });
    // The Update button is disabled-by-default (EntityCategory.CONFIG), so enabling it above reloads
    // its entry to instantiate it. A card's Reload button only appears once that state is live, so
    // count them here and (below) wait for every one to load before returning.
    const expectUpdateBtns = reg.filter((e) => e.entity_id.startsWith("button.") && /_watch_update_/.test(e.entity_id)).length;
    const devices = await call("config/device_registry/list");
    const devName = Object.fromEntries(devices.map((d) => [d.id, d.name_by_user || d.name]));
    const byDevice = {};
    for (const e of reg) (byDevice[e.device_id] ||= []).push(e.entity_id);
    const pick = (ids, re) => ids.find((id) => re.test(id));
    const views = [], built = [];
    // Multi-watch personas: every device shares the persona's alias, so a per-device view would
    // repeat the same path. Collect their devices here and build ONE combined view below.
    const multiWatch = Object.fromEntries(PERSONAS.filter((p) => p.multiWatch).map((p) => [p.alias, []]));
    for (const [devId, ids] of Object.entries(byDevice)) {
      const name = devName[devId] || devId;
      const anchor = pick(ids, /^device_tracker\./) || pick(ids, /_message/) || pick(ids, /_last_update/) || ids[0];
      const multi = multiWatch[aliasFromDeviceName(name)];
      if (multi) { multi.push({ name, anchor }); continue; }
      const alarms = pick(ids, /_alarms/), silents = pick(ids, /_silents/), message = pick(ids, /_message/);
      const cards = [
        { type: "custom:xplora-watch-overview-card", entity: anchor },
        { type: "custom:xplora-watch-map-card", entity: anchor },
        { type: "custom:xplora-watch-actions-card", entity: anchor },
      ];
      if (alarms) cards.push({ type: "custom:xplora-watch-card", entity: alarms, title: "Alarms" });
      if (silents) cards.push({ type: "custom:xplora-watch-card", entity: silents, title: "Silent times" });
      if (message) cards.push({ type: "custom:xplora-watch-chat-card", entity: message, title: "Chat" });
      // Path keyed on the alias (JS-owned) so specs navigate by role without depending on the ward
      // name; falls back to a name-derived slug if the "(alias)" suffix is ever missing. Title stays
      // the friendly device name.
      const alias = aliasFromDeviceName(name);
      const path = alias && PERSONAS.some((p) => p.alias === alias) ? slug(alias) : slug(name);
      views.push({ title: name, path, cards });
      built.push(`${name} (${cards.length} cards)`);
    }
    // One view per multi-watch persona: an overview card + a map card per watch, in name order.
    for (const [alias, watches] of Object.entries(multiWatch)) {
      if (!watches.length) continue;
      watches.sort((a, b) => a.name.localeCompare(b.name));
      const cards = watches.flatMap(({ anchor }) => [
        { type: "custom:xplora-watch-overview-card", entity: anchor },
        { type: "custom:xplora-watch-map-card", entity: anchor },
      ]);
      views.push({ title: alias, path: slug(alias), cards });
      built.push(`${alias} (${watches.length} watches, ${cards.length} cards)`);
    }
    try { await call("lovelace/dashboards/create", { ...DASHBOARD, mode: "storage", show_in_sidebar: true, require_admin: false }); } catch {}
    await call("lovelace/config/save", { url_path: DASHBOARD.url_path, config: { title: DASHBOARD.title, views } });
    return { built, expectUpdateBtns };
  });
  console.log(`✓ enabled card entities + built dashboard "${DASHBOARD.title}": ${summary.join(", ")}`);

  // Wait for the enable-triggered entry reloads to settle: every watch's Update button must have a
  // live state, or a card's Reload button won't render and the browser specs would race the reload.
  await withWs(async (call) => {
    const deadline = Date.now() + 60000;
    let live = 0;
    while (Date.now() < deadline) {
      live = (await call("get_states")).filter((s) => s.entity_id.startsWith("button.") && /_watch_update_/.test(s.entity_id)).length;
      if (live >= expectUpdateBtns) return live;
      await sleep(500);
    }
    fail(`only ${live} Update-button states appeared; expected ${expectUpdateBtns}`);
  });
  console.log(`✓ ${expectUpdateBtns} Update button(s) live (reload controls ready)`);

  // --- 6. trigger a functions refresh so alarms/silents/chat populate (best-effort) -------------
  await withWs(async (call) => {
    const states = await call("get_states");
    const buttons = states.map((s) => s.entity_id).filter((id) => /^button\..*refresh_functions/.test(id));
    for (const entity_id of buttons) { try { await call("call_service", { domain: "button", service: "press", service_data: {}, target: { entity_id } }); } catch {} }
    return buttons.length;
  }).catch(() => {});

  // --- verify -----------------------------------------------------------------------------------
  const verify = await withWs(async (call) => {
    const ce = (await call("config_entries/get")).filter((e) => e.domain === "xplora_watch");
    const dashes = await call("lovelace/dashboards/list");
    return { entries: ce.length, loaded: ce.filter((e) => e.state === "loaded").length, hasDashboard: dashes.some((d) => d.url_path === DASHBOARD.url_path) };
  });
  const expected = PERSONAS.length;
  if (verify.entries !== expected || verify.loaded !== expected)
    fail(`expected ${expected} loaded entries, got ${verify.loaded}/${verify.entries}`);
  if (!verify.hasDashboard) fail(`dashboard "${DASHBOARD.url_path}" was not created`);
  console.log(`✓ VERIFIED: ${expected} demo entries loaded, dashboard "${DASHBOARD.url_path}" present, zero real accounts`);
  return { entries: verify.entries, dashboard: DASHBOARD.url_path, baseUrl: base, ownerTokens };
}

// CLI entrypoint.
if (import.meta.url === `file://${process.argv[1]}`) {
  seedDemoHa(process.argv[2])
    .then((r) => console.log(`\n✓ Demo-only HA seeded (dashboard: /${r.dashboard}).`))
    .catch((err) => { console.error(`\n✗ ${err.message}`); process.exit(1); });
}
