import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

import { expect, test } from "@playwright/test";

import { personaByRole, viewPath } from "./demo-personas.mjs";

// Browser e2e: two watches on ONE account, refreshed at the same time, must never show each other's
// values. Demo account only, never a real login (ADR 0009): the "Siblings" persona owns two watches
// ("Ella" and "Finn") whose checked values all differ, so a mix-up can't hide behind equal numbers.
//
// Why record EVERY published state and not just the final one: a refresh that finishes last used to
// write back its own (stale) copy of all watches, which could overwrite a wrong value with an older
// right one. An end-state check would then pass while the user had already seen the wrong numbers.
//
// The race window is the coordinator's 1s locate-poll sleep (LOCATE_POLL_DELAYS): both demo watches
// answer the locate request, so each refresh waits there and the two refreshes overlap.

const STORAGE_STATE = resolve(dirname(fileURLToPath(import.meta.url)), "../../.e2e-ha/storage-state.json");
const ALIAS = personaByRole("siblings").alias;
// The per-watch fields compared across the two watches: [label, entity role, how to read the value].
const FIELDS = [
  ["steps", "step_day", (s) => s.state],
  ["xcoin", "xcoin", (s) => s.state],
  ["unread count", "message", (s) => s.state],
  ["alarms", "alarms", (s) => s.state],
  ["silent times", "silents", (s) => s.state],
  ["imei", "tracker", (s) => s.attributes.imei],
  ["address", "tracker", (s) => s.attributes.address],
  ["poi", "tracker", (s) => s.attributes.poi],
];

/** @type {import('@playwright/test').BrowserContext} */
let context;
/** @type {import('@playwright/test').Page} */
let page;

test.beforeAll(async ({ browser }) => {
  context = await browser.newContext({ storageState: STORAGE_STATE });
  page = await context.newPage();
  await page.goto(viewPath("siblings"));
  await expect(page.locator("home-assistant")).toBeAttached();
});

test.afterAll(async () => {
  await context?.close();
});

// The two sibling watches, each as { name, ids: { role: entity_id } }, grouped by the entity's
// device (hass.entities[eid].device_id) and keyed by the integration's `xplora_role` attribute
// (ADR 0005) -- never parsed out of the entity_id. Empty until the frontend has loaded HA's states,
// entity and device registries.
async function siblingWatches() {
  return page.evaluate((alias) => {
    const hass = document.querySelector("home-assistant")?.hass;
    if (!hass?.states || !hass.entities || !hass.devices) return [];
    const watches = {};
    for (const [eid, st] of Object.entries(hass.states)) {
      const role = st.attributes?.xplora_role;
      const devId = hass.entities[eid]?.device_id;
      const dev = devId && hass.devices[devId];
      if (!role || !dev || !(dev.name_by_user || dev.name || "").endsWith(`(${alias})`)) continue;
      const w = (watches[devId] ||= { name: dev.name_by_user || dev.name, ids: {} });
      // Domain-qualified for the Update button (a sensor could share a role name with a button).
      w.ids[eid.startsWith("button.") ? `button:${role}` : role] = eid;
    }
    return Object.values(watches).sort((a, b) => a.name.localeCompare(b.name));
  }, ALIAS);
}

test("Siblings view shows an overview card and a map card for each watch", async () => {
  await expect(page.locator("xplora-watch-overview-card")).toHaveCount(2);
  await expect(page.locator("xplora-watch-map-card")).toHaveCount(2);
});

test("two watches refreshed together never show each other's values", async () => {
  // Wait for both watches: run alone (or retried), nothing earlier has waited for the frontend to
  // load HA's registries, so reading them right after the page attaches could find nothing yet.
  await expect
    .poll(async () => (await siblingWatches()).length, { message: `expected two "(${ALIAS})" watches` })
    .toBe(2);
  const [a, b] = await siblingWatches();
  const roles = [...new Set([...FIELDS.map(([, role]) => role), "last_update", "button:update"])];
  for (const w of [a, b]) for (const role of roles)
    expect(w.ids[role], `${w.name} has no "${role}" entity`).toBeTruthy();

  // Starting values, read straight from HA's state machine.
  const start = await page.evaluate((watches) => {
    const hass = document.querySelector("home-assistant").hass;
    return watches.map((w) => Object.fromEntries(Object.entries(w.ids).map(([role, eid]) => [role, hass.states[eid]])));
  }, [a, b]);
  const startOf = (i) => Object.fromEntries(FIELDS.map(([label, role, read]) => [label, read(start[i][role])]));
  const [startA, startB] = [startOf(0), startOf(1)];
  // The test only means something if the two watches differ on every field.
  for (const [label] of FIELDS) {
    for (const [w, v] of [[a, startA[label]], [b, startB[label]]])
      expect(v && v !== "unknown" && v !== "unavailable", `${w.name} has no ${label} (${v})`).toBeTruthy();
    expect(startA[label], `${a.name} and ${b.name} share the same ${label}`).not.toEqual(startB[label]);
  }
  // Firmware is shown on the device page, not in a state, so it is only compared here.
  const firmware = await page.evaluate((ids) => {
    const hass = document.querySelector("home-assistant").hass;
    return ids.map((eid) => hass.devices[hass.entities[eid].device_id].sw_version);
  }, [a.ids.tracker, b.ids.tracker]);
  expect(firmware[0], `${a.name} and ${b.name} show the same firmware`).not.toEqual(firmware[1]);

  // With "refresh on card render" on, the map cards' own refresh could merge with the presses below
  // and make the timing check meaningless; the seeder pins it off.
  for (const [w, s] of [[a, start[0]], [b, start[1]]])
    expect(s.tracker.attributes.refresh_on_card_render, `${w.name} has "refresh on card render" on`).toBe(false);

  // Record every state HA publishes from now on, over the frontend's own authenticated connection.
  await page.evaluate(async () => {
    const hass = document.querySelector("home-assistant").hass;
    window.__xwStates = [];
    window.__xwUnsub = await hass.connection.subscribeEvents((ev) => {
      const s = ev.data.new_state;
      if (s) window.__xwStates.push({ entity_id: s.entity_id, state: s.state, attributes: s.attributes });
    }, "state_changed");
  });

  // Press both Update buttons at the same moment. Each call returns once its refresh is done; keep
  // how long each took.
  const pressMs = await page.evaluate(async (ids) => {
    const hass = document.querySelector("home-assistant").hass;
    return Promise.all(
      ids.map(async (entity_id) => {
        const t0 = performance.now();
        await hass.callService("button", "press", {}, { entity_id });
        return performance.now() - t0;
      }),
    );
  }, [a.ids["button:update"], b.ids["button:update"]]);

  // Both presses have returned, so both refreshes are done; keep listening briefly for late writes.
  await page.waitForTimeout(1500);
  const recorded = await page.evaluate(() => {
    window.__xwUnsub?.();
    return window.__xwStates;
  });

  // The recording was live during both refreshes (it caught each watch's last-update write).
  for (const w of [a, b])
    expect(recorded.some((s) => s.entity_id === w.ids.last_update), `the recording caught nothing from ${w.name}'s refresh`).toBe(true);

  // No published state of one watch ever carried the other watch's value. Collect every one, so a
  // failure names all the mixed-up fields, not just the first.
  const foreign = [];
  for (const [label, role, read] of FIELDS) {
    for (const [own, other, otherStart] of [[a, b, startB], [b, a, startA]]) {
      const shown = recorded.filter((s) => s.entity_id === own.ids[role]).map(read);
      if (shown.includes(otherStart[label])) foreign.push(`${own.name} showed ${other.name}'s ${label} (${otherStart[label]})`);
    }
  }
  expect(foreign, foreign.join("; ")).toEqual([]);

  // ...and that is not vacuous: both refreshes published a new last-update time, and they overlapped:
  // each one took over 1s (the locate-poll wait), yet they finished less than 1s apart.
  const after = await page.evaluate((ids) => {
    const hass = document.querySelector("home-assistant").hass;
    return ids.map((eid) => hass.states[eid].attributes.last_update_time);
  }, [a.ids.last_update, b.ids.last_update]);
  const before = [start[0].last_update.attributes.last_update_time, start[1].last_update.attributes.last_update_time];
  expect(after[0], `${a.name}'s refresh published no new last-update time`).not.toEqual(before[0]);
  expect(after[1], `${b.name}'s refresh published no new last-update time`).not.toEqual(before[1]);
  const [tA, tB] = after.map((t) => new Date(t).getTime());
  expect(Number.isFinite(tA) && Number.isFinite(tB), "last_update_time is not a timestamp").toBe(true);
  for (const [w, ms] of [[a, pressMs[0]], [b, pressMs[1]]])
    expect(ms, `${w.name}'s refresh took under 1s, so finishing close together proves no overlap`).toBeGreaterThanOrEqual(1000);
  expect(Math.abs(tA - tB), "the two refreshes did not overlap").toBeLessThan(1000);
});
