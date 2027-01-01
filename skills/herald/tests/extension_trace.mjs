// Dry trace of extension/background.js against an in-memory model of Chrome's
// tabs, windows and tab groups. Run: node skills/herald/tests/extension_trace.mjs
//
// It simulates what opening `<url>#herald`, or a dev server's
// `<url>?herald-group=NAME`, does (a new tab in the last focused window) and
// checks the worker's result after each open. It proves the logic,
// not the browser itself: the real behaviour needs the user's browser.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const SRC = fileURLToPath(new URL("../extension/background.js", import.meta.url));

function fakeChrome() {
  let nextId = 1;
  const windows = new Map(); // id -> {id, focused, type}
  const tabs = []; // ordered: {id, windowId, url, groupId, active, lastAccessed}
  const groups = new Map(); // id -> {id, windowId, title, color, collapsed}
  const listeners = { created: [], updated: [], startup: [], installed: [], focus: [] };
  const session = new Map(); // chrome.storage.session: outlives the worker, not the browser
  let lastFocused = null;
  let clock = 1000; // for tab.lastAccessed: set when a tab becomes active in its window
  const touch = (t) => { t.lastAccessed = clock++; };

  const tabGet = (id) => {
    const t = tabs.find((x) => x.id === id);
    if (!t) throw new Error("No tab with id: " + id);
    return t;
  };
  const snapshot = (t) => ({ ...t });
  const dropEmptyGroups = () => {
    for (const g of groups.values()) {
      const left = tabs.filter((t) => t.groupId === g.id);
      if (!left.length) groups.delete(g.id);
      else g.windowId = left[0].windowId;
    }
  };
  const dropEmptyWindows = () => {
    for (const w of windows.keys()) {
      if (!tabs.some((t) => t.windowId === w)) windows.delete(w);
    }
  };
  const setFocused = (id) => {
    for (const w of windows.values()) w.focused = w.id === id;
    lastFocused = id;
    listeners.focus.forEach((f) => f(id));
  };

  const chrome = {
    tabs: {
      async get(id) { return snapshot(tabGet(id)); },
      async query(q) {
        return tabs.filter((t) =>
          (q.groupId === undefined || t.groupId === q.groupId) &&
          (q.windowId === undefined || t.windowId === q.windowId)).map(snapshot);
      },
      async remove(id) {
        tabs.splice(tabs.indexOf(tabGet(id)), 1);
        dropEmptyGroups();
        dropEmptyWindows();
      },
      async update(id, props) {
        const t = tabGet(id);
        if (props.url !== undefined) {
          // A navigation: the browser reports it as an update of the tab.
          t.url = props.url;
          t.navigations = (t.navigations || 0) + 1;
          listeners.updated.forEach((f) => f(t.id, { url: props.url }, { ...t }));
        }
        if (props.active) {
          for (const o of tabs) if (o.windowId === t.windowId) o.active = o.id === id;
          touch(t);
        }
        return snapshot(t);
      },
      async move(id, { windowId }) {
        const t = tabGet(id);
        if (!windows.has(windowId)) throw new Error("No window with id: " + windowId);
        tabs.splice(tabs.indexOf(t), 1);
        t.windowId = windowId;
        t.groupId = -1;
        tabs.push(t);
        dropEmptyGroups();
        dropEmptyWindows();
      },
      async group({ tabIds, groupId, createProperties }) {
        const t = tabGet(tabIds);
        let g = groupId !== undefined ? groups.get(groupId) : null;
        if (groupId !== undefined && !g) throw new Error("No group with id: " + groupId);
        if (!g) {
          g = { id: nextId++, windowId: createProperties.windowId, title: "", color: "grey", collapsed: false };
          groups.set(g.id, g);
        }
        if (t.windowId !== g.windowId) throw new Error("Tab and group are in different windows");
        t.groupId = g.id;
        return g.id;
      },
      onCreated: { addListener: (f) => listeners.created.push(f) },
      onUpdated: { addListener: (f) => listeners.updated.push(f) },
    },
    windows: {
      WINDOW_ID_NONE: -1,
      async create({ tabId }) {
        const w = { id: nextId++, focused: false, type: "normal" };
        windows.set(w.id, w);
        const t = tabGet(tabId);
        t.windowId = w.id;
        t.groupId = -1;
        t.active = true;
        touch(t);
        dropEmptyGroups();
        dropEmptyWindows();
        setFocused(w.id);
        return { ...w };
      },
      async update(id, props) {
        if (!windows.has(id)) throw new Error("No window with id: " + id);
        if (props.focused) setFocused(id);
      },
      async getAll({ windowTypes } = {}) {
        return [...windows.values()].filter((w) => !windowTypes || windowTypes.includes(w.type)).map((w) => ({ ...w }));
      },
      onFocusChanged: { addListener: (f) => listeners.focus.push(f) },
    },
    storage: {
      session: {
        async get(key) { return session.has(key) ? { [key]: structuredClone(session.get(key)) } : {}; },
        async set(items) { for (const [k, v] of Object.entries(items)) session.set(k, structuredClone(v)); },
      },
    },
    tabGroups: {
      async query({ title }) { return [...groups.values()].filter((g) => g.title === title).map((g) => ({ ...g })); },
      async update(id, props) { Object.assign(groups.get(id), props); },
    },
    runtime: {
      onStartup: { addListener: (f) => listeners.startup.push(f) },
      onInstalled: { addListener: (f) => listeners.installed.push(f) },
    },
  };

  // Browser-side actions the trace drives.
  const user = {
    openWindow(url) {
      const w = { id: nextId++, focused: false, type: "normal" };
      windows.set(w.id, w);
      setFocused(w.id);
      const t = { id: nextId++, windowId: w.id, url, groupId: -1, active: true };
      touch(t);
      tabs.push(t);
      return w.id;
    },
    focus(id) { setFocused(id); },
    // What opening `<url>` does when the browser is running: a new tab in the
    // last focused window, created first and navigated second.
    launch(url) {
      if (lastFocused === null) return user.openWindow(url);
      const tab = { id: nextId++, windowId: lastFocused, url: "", groupId: -1, active: true };
      for (const o of tabs) if (o.windowId === tab.windowId) o.active = false;
      touch(tab);
      tabs.push(tab);
      listeners.created.forEach((f) => f({ ...tab, pendingUrl: url }));
      tab.url = url;
      listeners.updated.forEach((f) => f(tab.id, { url }, { ...tab }));
      return tab.id;
    },
    // What a Cmd-click, a middle-click or the page's window.open does: a new
    // tab beside its opener, in the opener's window and group, with
    // openerTabId set. herald's own tabs (the command line, the debug port)
    // have no opener.
    openFromPage(openerId, url) {
      const opener = tabGet(openerId);
      const tab = { id: nextId++, windowId: opener.windowId, url: "", groupId: opener.groupId, active: false, openerTabId: openerId };
      tabs.push(tab);
      listeners.created.forEach((f) => f({ ...tab, pendingUrl: url }));
      tab.url = url;
      listeners.updated.forEach((f) => f(tab.id, { url }, { ...tab }));
      return tab.id;
    },
    // A navigation inside an open tab (a hash route, a reload): no new tab,
    // only an update.
    navigate(id, url) {
      const tab = tabGet(id);
      tab.url = url;
      listeners.updated.forEach((f) => f(tab.id, { url }, { ...tab }));
    },
    // The user drags a tab out of its group.
    ungroup(id) {
      tabGet(id).groupId = -1;
      dropEmptyGroups();
    },
  };
  return { chrome, user, windows, tabs, groups, listeners, session };
}

function load(chrome) {
  const ctx = vm.createContext({ chrome, console, URL });
  vm.runInContext(readFileSync(SRC, "utf8") + "\n;globalThis.__drain = () => queue;", ctx);
  return ctx;
}

// The worker went idle and started again: a fresh copy of the script, nothing
// in memory, chrome.storage.session kept.
async function idle(env, ctx) {
  await ctx.__drain();
  for (const list of Object.values(env.listeners)) list.length = 0;
  return load(env.chrome);
}

// The extension reloaded or updated, or the browser restarted: the same, and
// chrome.storage.session cleared too.
async function reload(env, ctx) {
  const fresh = await idle(env, ctx);
  env.session.clear();
  return fresh;
}

const A = "file:///C:/cache/herald/s-aaaa.html#herald";
const B = "file:///C:/cache/herald/s-bbbb.html#herald";

function heraldState(env) {
  const g = [...env.groups.values()].filter((x) => x.title === "Herald Artifacts");
  const members = g.length ? env.tabs.filter((t) => t.groupId === g[0].id) : [];
  return { groups: g, members, windowsWithHerald: new Set(members.map((t) => t.windowId)) };
}

// Trace 1: Chrome already running with the user's work window.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const work = env.user.openWindow("https://mail.example/");

  env.user.launch(A);
  await ctx.__drain();
  let s = heraldState(env);
  assert.equal(s.groups.length, 1, "open A: one group");
  assert.equal(s.members.length, 1, "open A: A is grouped");
  assert.notEqual(s.groups[0].windowId, work, "open A: left the work window");
  assert.equal(env.tabs.filter((t) => t.windowId === work).length, 1, "open A: work window untouched");
  const heraldWin = s.groups[0].windowId;
  console.log("open A    -> window %d, group '%s', tabs %d", heraldWin, s.groups[0].title, s.members.length);

  env.user.focus(work); // the user goes back to work before the next page
  env.user.launch(B);
  await ctx.__drain();
  s = heraldState(env);
  assert.equal(s.groups.length, 1, "open B: still one group");
  assert.equal(s.members.length, 2, "open B: A and B grouped");
  assert.equal(s.groups[0].windowId, heraldWin, "open B: same herald window");
  assert.equal(env.windows.get(heraldWin).focused, true, "open B: herald window focused");
  console.log("open B    -> window %d, group '%s', tabs %d", s.groups[0].windowId, s.groups[0].title, s.members.length);

  env.user.focus(work);
  env.user.launch(A); // --force-open on a page whose tab is still there
  await ctx.__drain();
  s = heraldState(env);
  assert.equal(s.groups.length, 1, "reopen A: still one group");
  assert.equal(s.members.length, 2, "reopen A: no duplicate tab");
  assert.equal(s.windowsWithHerald.size, 1, "reopen A: one window");
  assert.equal(env.tabs.filter((t) => t.url === A).length, 1, "reopen A: one A tab in the whole browser");
  assert.equal(env.tabs.find((t) => t.url === A).active, true, "reopen A: A is the active tab");
  assert.equal(env.windows.size, 2, "reopen A: work window plus herald window only");
  console.log("reopen A  -> window %d, group '%s', tabs %d, A active", s.groups[0].windowId, s.groups[0].title, s.members.length);

  // The herald window closed by the user: the next page makes a fresh one.
  for (const t of [...s.members]) await env.chrome.tabs.remove(t.id);
  env.user.focus(work);
  env.user.launch(B);
  await ctx.__drain();
  s = heraldState(env);
  assert.equal(s.groups.length, 1, "after close: one new group");
  assert.equal(s.members.length, 1, "after close: B alone");
  assert.notEqual(s.groups[0].windowId, work, "after close: not in the work window");
  console.log("closed, B -> window %d, group '%s', tabs %d", s.groups[0].windowId, s.groups[0].title, s.members.length);

  // Non-herald file pages are left alone.
  env.user.focus(work);
  env.user.launch("file:///C:/Users/me/notes.html");
  await ctx.__drain();
  assert.equal(env.tabs.find((t) => t.url.endsWith("notes.html")).windowId, work, "plain file page stays put");
  console.log("plain file:// page -> stays in the work window");
}

// Trace 2: the browser not running, so the page opens alone in a fresh window
// before the worker is listening; the startup sweep groups it in place.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const win = env.user.openWindow(A);
  await Promise.all(env.listeners.startup.map((f) => f()));
  await ctx.__drain();
  const s = heraldState(env);
  assert.equal(s.groups.length, 1, "cold start: one group");
  assert.equal(s.groups[0].windowId, win, "cold start: grouped in its own window, no second window");
  assert.equal(env.windows.size, 1, "cold start: one window");
  console.log("cold start A -> window %d, group '%s', tabs %d", win, s.groups[0].title, s.members.length);
}

// Trace 3: two pages at once must not race into two windows.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  env.user.openWindow("https://mail.example/");
  env.user.launch(A);
  env.user.launch(B);
  await ctx.__drain();
  const s = heraldState(env);
  assert.equal(s.groups.length, 1, "simultaneous: one group");
  assert.equal(s.members.length, 2, "simultaneous: both grouped");
  assert.equal(s.windowsWithHerald.size, 1, "simultaneous: one window");
  console.log("A and B together -> one window, one group, tabs %d", s.members.length);
}

// Trace 4: only file:// pages with the #herald marker are grouped; another
// marker, or the marker on a web page, is left alone.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  env.user.openWindow("https://mail.example/");
  env.user.launch("https://tracker.example/browse/ABC-1#breaches");
  env.user.launch("https://tracker.example/browse/ABC-2#herald");
  env.user.launch("file:///C:/cache/herald/s-cccc.html#other");
  await ctx.__drain();
  assert.equal(env.groups.size, 0, "unmarked or web pages: no group");
  assert.ok(env.tabs.every((t) => t.groupId === -1), "unmarked or web pages: nothing grouped");
  console.log("other markers, web pages -> left alone");
}

// The dev server rule: `herald.py --open-url URL --group NAME` opens the URL
// with ?herald-group=NAME before its hash route.
const COLORS = ["grey", "blue", "red", "yellow", "green", "pink", "purple", "cyan", "orange"];
const LEDGER = "http://localhost:5173/?herald-group=Chamberlain#/ledger";
const ACCOUNTS = "http://localhost:5173/?herald-group=Chamberlain#/accounts";

function groupNamed(env, title) {
  const g = [...env.groups.values()].filter((x) => x.title === title);
  const members = g.length ? env.tabs.filter((t) => t.groupId === g[0].id) : [];
  return { groups: g, group: g[0], members };
}

// Trace 5: a dev server opens into a group named after its project, in the
// window the user is working in. One tab per dev server: a new tab on another
// route of the same origin is closed and the tab already there is sent to
// that route; the same route again is the tab already there, not navigated.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const work = env.user.openWindow("https://mail.example/");

  env.user.launch(LEDGER);
  await ctx.__drain();
  let s = groupNamed(env, "Chamberlain");
  assert.equal(s.groups.length, 1, "dev ledger: one group");
  assert.equal(s.members.length, 1, "dev ledger: grouped");
  assert.equal(s.group.windowId, work, "dev ledger: grouped in the user's window, no new window");
  assert.equal(env.windows.size, 1, "dev ledger: no window opened");
  assert.ok(COLORS.includes(s.group.color), "dev ledger: a Chrome group colour");
  assert.equal(s.members[0].url, LEDGER, "dev ledger: URL untouched, hash route kept");
  const color = s.group.color;
  const app = s.members[0].id;
  console.log("dev ledger   -> window %d, group '%s' (%s), tabs %d", work, s.group.title, color, s.members.length);

  env.user.launch(ACCOUNTS);
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.equal(s.groups.length, 1, "dev accounts: same group reused");
  assert.equal(s.members.length, 1, "dev accounts: one tab per dev server");
  assert.equal(s.members[0].id, app, "dev accounts: the tab already there is kept");
  assert.equal(s.members[0].url, ACCOUNTS, "dev accounts: and sent to the new route");
  assert.equal(s.members[0].active, true, "dev accounts: and focused");
  assert.equal(env.tabs.filter((t) => t.url.startsWith("http://localhost:5173/")).length, 1,
    "dev accounts: one tab on the origin in the whole browser");
  console.log("dev accounts -> same tab sent to #/accounts, tabs %d", s.members.length);

  // Another path on the same origin, no marker difference: still that tab.
  env.user.launch("http://localhost:5173/settings?herald-group=Chamberlain");
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "dev other path: one tab per dev server");
  assert.equal(s.members[0].url, "http://localhost:5173/settings?herald-group=Chamberlain",
    "dev other path: the tab sent there");
  env.user.launch(ACCOUNTS);
  await ctx.__drain();

  // The same route again, with another query order: the tab is focused, the
  // new one closed, and the tab is not navigated (no reload under the user).
  const before = env.tabs.find((t) => t.id === app).navigations;
  env.user.launch("http://localhost:5173/?debug=1&herald-group=Chamberlain#/accounts");
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "dev accounts again: no duplicate");
  assert.equal(s.members[0].url, ACCOUNTS, "dev accounts again: not navigated");
  assert.equal(env.tabs.find((t) => t.id === app).navigations, before, "dev accounts again: no navigation");
  assert.equal(s.members[0].active, true, "dev accounts again: the tab is active");
  console.log("dev accounts again -> deduped, not navigated, tabs %d", s.members.length);

  // Another window has focus: the group stays one group, in its own window,
  // and the new tab there collapses into the group's tab.
  const other = env.user.openWindow("https://news.example/");
  env.user.launch("http://localhost:5173/?herald-group=Chamberlain#/budget");
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.equal(s.groups.length, 1, "dev from another window: still one group");
  assert.equal(s.members.length, 1, "dev from another window: no second tab");
  assert.ok(s.members[0].url.endsWith("#/budget"), "dev from another window: the group's tab sent there");
  assert.equal(env.windows.get(work).focused, true, "dev from another window: group window focused");
  assert.equal(env.tabs.filter((t) => t.windowId === other).length, 1, "dev from another window: other window untouched");
  console.log("dev from window %d -> group's tab in window %d sent there, tabs %d", other, work, s.members.length);

  // A tab already in use (the user typed the address in it, or followed a
  // link) that navigates onto the dev server is never closed: it joins the
  // group beside the other one.
  env.user.focus(work);
  const theirs = env.user.launch("https://mail.example/inbox");
  await ctx.__drain();
  env.user.navigate(theirs, LEDGER);
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.ok(env.tabs.some((t) => t.id === theirs), "navigated onto the origin: the tab stays");
  assert.equal(s.members.length, 2, "navigated onto the origin: grouped beside the other");
  assert.equal(env.tabs.find((t) => t.id === app).url.endsWith("#/budget"), true,
    "navigated onto the origin: the other tab not sent anywhere");

  // A tab the user opened from the page (Cmd-click or middle-click on an
  // in-app link, or the app's window.open) to another route: it carries the
  // marker and is just opened, but it has an opener, so it is theirs. It is
  // kept and grouped beside the one it came from, and that one stays put.
  const navBefore = env.tabs.find((t) => t.id === app).navigations;
  const count = groupNamed(env, "Chamberlain").members.length;
  const clicked = env.user.openFromPage(app, ACCOUNTS);
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.ok(env.tabs.some((t) => t.id === clicked), "opened from the page: the user's new tab stays");
  assert.ok(s.members.some((t) => t.id === clicked), "opened from the page: grouped beside the other");
  assert.equal(s.members.length, count + 1, "opened from the page: one more tab in the group");
  assert.ok(env.tabs.find((t) => t.id === app).url.endsWith("#/budget"),
    "opened from the page: the tab it came from not sent anywhere");
  assert.equal(env.tabs.find((t) => t.id === app).navigations, navBefore,
    "opened from the page: no navigation of the tab it came from");
  console.log("opened from the page -> kept beside the other, tabs %d", s.members.length);
  // The opener is a marked tab the user dragged out of the group: a new tab
  // it opens is not in the group, so the opener rule is what keeps it, on
  // another route and on the very route a tab in the group already shows.
  const appUrl = env.tabs.find((t) => t.id === app).url;
  const theirsGroup = env.tabs.find((t) => t.id === theirs).groupId;
  env.user.ungroup(theirs);
  const sideRoute = env.user.openFromPage(theirs, appUrl.replace(/#.*$/, "") + "#/zzz");
  await ctx.__drain();
  assert.ok(env.tabs.some((t) => t.id === sideRoute), "ungrouped opener, other route: the user's tab stays");
  const sameRoute = env.user.openFromPage(theirs, appUrl);
  await ctx.__drain();
  assert.ok(env.tabs.some((t) => t.id === sameRoute), "ungrouped opener, same route: the user's tab stays");
  assert.ok(env.tabs.find((t) => t.id === app).url === appUrl, "ungrouped opener: the group's tab not sent anywhere");
  console.log("opened from an ungrouped marked tab -> kept on another route and on the same one");
  await env.chrome.tabs.remove(sideRoute);
  await env.chrome.tabs.remove(sameRoute);
  await env.chrome.tabs.group({ groupId: theirsGroup, tabIds: theirs });
  // A herald open of the same route right after still collapses into a tab
  // already there: no opener, so it is herald's.
  env.user.focus(work);
  const total = env.tabs.length;
  env.user.launch("http://localhost:5173/?herald-group=Chamberlain#/reports");
  await ctx.__drain();
  assert.equal(env.tabs.length, total, "herald open after: no tab added");
  await env.chrome.tabs.remove(clicked); // the user closes it again

  // In-app navigation in a grouped tab to a route its twin shows: no tab
  // closes. A tab the user dragged out and navigates is never closed either.
  env.user.navigate(app, LEDGER);
  await ctx.__drain();
  assert.ok(env.tabs.some((t) => t.id === app), "in-app navigation: the tab stays");
  env.user.ungroup(app);
  env.user.navigate(app, ACCOUNTS);
  await ctx.__drain();
  assert.ok(env.tabs.some((t) => t.id === app), "dragged out, navigated: the tab stays");
  console.log("in-app navigation onto a twin's route or origin -> no tab closed");

  // Other origins of the same project are their own tabs: another port, and
  // 127.0.0.1 beside localhost.
  env.user.launch("http://localhost:5174/?herald-group=Chamberlain#/ledger");
  env.user.launch("http://127.0.0.1:5173/?herald-group=Chamberlain#/ledger");
  await ctx.__drain();
  s = groupNamed(env, "Chamberlain");
  assert.ok(s.members.some((t) => t.url.startsWith("http://localhost:5174/")), "another port: its own tab");
  assert.ok(s.members.some((t) => t.url.startsWith("http://127.0.0.1:5173/")), "127.0.0.1: its own tab");
  assert.equal(s.members.length, 4, "other origins: grouped beside the two 5173 tabs");
  console.log("another port, 127.0.0.1 -> their own tabs, tabs %d", s.members.length);

  // Another project: its own group, its own (stable) colour.
  env.user.focus(work);
  env.user.launch("http://127.0.0.1:8000/?herald-group=Steward");
  await ctx.__drain();
  const steward = groupNamed(env, "Steward");
  assert.equal(steward.groups.length, 1, "second project: its own group");
  assert.equal(groupNamed(env, "Chamberlain").groups.length, 1, "second project: first group untouched");
  console.log("other project -> group '%s' (%s)", steward.group.title, steward.group.color);

  // The colour is the name's, not the order's: a fresh browser gives the same.
  const env2 = fakeChrome();
  const ctx2 = load(env2.chrome);
  env2.user.openWindow("https://mail.example/");
  env2.user.launch("http://localhost:3000/?herald-group=Steward");
  env2.user.launch("http://localhost:3001/?herald-group=Chamberlain");
  await ctx2.__drain();
  assert.equal(groupNamed(env2, "Chamberlain").group.color, color, "colour stable per name");
  assert.equal(groupNamed(env2, "Steward").group.color, steward.group.color, "colour stable per name");
  console.log("colours -> stable per name");
}

// Trace 6: which hosts count. Local ones (IPv6, *.localhost, *.test) group;
// the marker on the open web, an unmarked local page, or a lookalike host do
// not. The file: rule is unaffected by any of it.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const work = env.user.openWindow("https://mail.example/");
  for (const url of [
    "http://[::1]:5173/?herald-group=Chamberlain#/ledger",
    "http://chamberlain.localhost:5173/?herald-group=Chamberlain#/ledger",
    "https://chamberlain.test/?herald-group=Chamberlain",
  ]) {
    env.user.launch(url);
  }
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 3, "local hosts: all three grouped (different origins, no dedupe)");
  console.log("[::1], *.localhost, *.test -> grouped, tabs %d", s.members.length);

  for (const url of [
    "https://example.com/?herald-group=Chamberlain#/ledger",
    "http://localhost.example.com/?herald-group=Chamberlain",
    "http://localhost:5173/#/ledger",
    "http://localhost:5173/?herald-group=#/ledger",
    "http://localhost:5173/#/ledger?herald-group=Chamberlain",
    "ftp://localhost/?herald-group=Chamberlain",
  ]) {
    env.user.launch(url);
  }
  await ctx.__drain();
  assert.equal(env.groups.size, 1, "web, lookalike, unmarked or empty-named: no new group");
  assert.equal(groupNamed(env, "Chamberlain").members.length, 3, "web, lookalike, unmarked: not grouped");
  assert.equal(env.tabs.filter((t) => t.groupId === -1).length, 7, "the mail tab and six ignored tabs ungrouped");
  console.log("open web, lookalike host, no marker, marker in the hash -> left alone");

  env.user.launch(A);
  await ctx.__drain();
  const h = heraldState(env);
  assert.equal(h.groups.length, 1, "file rule: Herald Artifacts still made");
  assert.equal(h.groups[0].color, "blue", "file rule: still blue");
  assert.notEqual(h.groups[0].windowId, work, "file rule: still its own window");
  assert.equal(groupNamed(env, "Chamberlain").group.windowId, work, "file rule: dev group stays put");
  console.log("file: rule beside a dev group -> unchanged, own window");
}

// Trace 7: the browser not running: the dev server's tab opens alone before
// the worker listens, and the startup sweep groups it where it is.
{
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const win = env.user.openWindow(LEDGER);
  await Promise.all(env.listeners.startup.map((f) => f()));
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "dev cold start: grouped");
  assert.equal(s.group.windowId, win, "dev cold start: in its own window, no second one");
  assert.equal(env.windows.size, 1, "dev cold start: one window");
  console.log("dev cold start -> window %d, group '%s'", win, s.group.title);
}

// Trace 8: the Chamberlain group holds a tab on #/ledger and the user has a
// second tab on #/ledger they dragged out of it. The browser restarts with its
// session, or the extension is reloaded: the sweep finds both, and the dragged
// out one is not closed as a duplicate.
for (const event of ["startup", "installed"]) {
  const env = fakeChrome();
  let ctx = load(env.chrome);
  env.user.openWindow("https://mail.example/");
  env.user.launch(LEDGER);
  // The user's own second tab on the app: opened elsewhere, navigated there.
  const theirs = env.user.launch("https://mail.example/inbox");
  await ctx.__drain();
  env.user.navigate(theirs, ACCOUNTS);
  await ctx.__drain();
  env.user.navigate(theirs, LEDGER);
  await ctx.__drain();
  env.user.ungroup(theirs);
  assert.equal(env.tabs.find((t) => t.id === theirs).groupId, -1, "sweep " + event + ": set up, dragged out");
  assert.equal(groupNamed(env, "Chamberlain").members.length, 1, "sweep " + event + ": set up, one tab grouped");

  ctx = await reload(env, ctx);
  await Promise.all(env.listeners[event].map((f) => f()));
  await ctx.__drain();
  assert.ok(env.tabs.some((t) => t.id === theirs), "sweep " + event + ": the dragged out twin is never closed");
  assert.equal(env.tabs.filter((t) => t.url === LEDGER).length, 2, "sweep " + event + ": both ledger tabs stay");
  assert.equal(groupNamed(env, "Chamberlain").groups.length, 1, "sweep " + event + ": still one group");
  console.log("sweep on %s, ungrouped twin -> kept, ledger tabs %d", event,
    env.tabs.filter((t) => t.url === LEDGER).length);
}

// Trace 9: which window a dev group lives in. An existing group is reused
// wherever it is; a new one is born in the most recently focused normal window
// that is not the herald pages window, or a new window when there is none.
{
  // 9a. An agent just showed a herald page, so the herald window is in front
  // and the dev tab opens there: the new group goes to the work window.
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const work = env.user.openWindow("https://mail.example/");
  env.user.launch(A);
  await ctx.__drain();
  const heraldWin = heraldState(env).groups[0].windowId;
  assert.equal(env.windows.get(heraldWin).focused, true, "9a: herald window in front");
  env.user.launch(LEDGER);
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "9a: grouped");
  assert.equal(s.group.windowId, work, "9a: born in the work window, not the herald window");
  assert.equal(env.windows.get(work).focused, true, "9a: work window focused");
  assert.ok(env.tabs.filter((t) => t.windowId === heraldWin).every((t) => t.url === A), "9a: herald window holds herald pages only");
  assert.equal(env.windows.size, 2, "9a: no window opened");
  console.log("new dev group, herald window in front -> work window %d, not herald window %d", work, heraldWin);
}
{
  // 9b. Two work windows: the one focused last before the herald page wins,
  // not merely the last one listed.
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const older = env.user.openWindow("https://mail.example/");
  const newer = env.user.openWindow("https://news.example/");
  env.user.focus(older);
  env.user.launch(A);
  await ctx.__drain();
  env.user.launch(LEDGER);
  await ctx.__drain();
  assert.equal(groupNamed(env, "Chamberlain").group.windowId, older, "9b: the most recently focused work window");
  assert.equal(env.tabs.filter((t) => t.windowId === newer).length, 1, "9b: the other window untouched");
  console.log("new dev group, two work windows -> most recently focused %d, not %d", older, newer);
}
{
  // 9c. The same after the worker went idle and started again: the focus
  // order is kept in chrome.storage.session, not only in memory.
  const env = fakeChrome();
  let ctx = load(env.chrome);
  const older = env.user.openWindow("https://mail.example/");
  env.user.openWindow("https://news.example/");
  env.user.focus(older);
  env.user.launch(A);
  await ctx.__drain();
  ctx = await idle(env, ctx);
  env.user.launch(LEDGER);
  await ctx.__drain();
  assert.equal(groupNamed(env, "Chamberlain").group.windowId, older, "9c: focus order survives a worker restart");
  console.log("new dev group after a worker restart -> most recently focused %d", older);
}
{
  // 9d. Only the herald window is open: the new group gets a window of its own.
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const heraldWin = env.user.openWindow(A);
  await Promise.all(env.listeners.startup.map((f) => f()));
  await ctx.__drain();
  assert.equal(heraldState(env).groups[0].windowId, heraldWin, "9d: herald window is the only one");
  env.user.launch(LEDGER);
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "9d: grouped");
  assert.notEqual(s.group.windowId, heraldWin, "9d: not in the herald window");
  assert.equal(env.windows.size, 2, "9d: one new window");
  assert.equal(env.windows.get(s.group.windowId).focused, true, "9d: new window focused");
  assert.equal(heraldState(env).members.length, 1, "9d: herald group untouched");
  console.log("new dev group, herald window alone -> new window %d", s.group.windowId);
}
{
  // 9e. A Chamberlain group already lives in the herald window (made there by
  // an older version, or dragged there): it is still the group. The next tab
  // joins it there, even from the work window, and that window is focused.
  const env = fakeChrome();
  const ctx = load(env.chrome);
  const work = env.user.openWindow("https://mail.example/");
  env.user.launch(A);
  await ctx.__drain();
  const heraldWin = heraldState(env).groups[0].windowId;
  const old = { id: 900, windowId: heraldWin, url: LEDGER, groupId: -1, active: false };
  env.tabs.push(old);
  const gid = await env.chrome.tabs.group({ tabIds: old.id, createProperties: { windowId: heraldWin } });
  await env.chrome.tabGroups.update(gid, { title: "Chamberlain", color: "red" });
  env.user.focus(work);
  // Another of the project's servers (another port, so not the same origin).
  env.user.launch("http://localhost:5174/?herald-group=Chamberlain#/accounts");
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.groups.length, 1, "9e: no second Chamberlain group");
  assert.equal(s.members.length, 2, "9e: joined the existing group");
  assert.ok(s.members.every((t) => t.windowId === heraldWin), "9e: moved to the group's window");
  assert.equal(env.windows.get(heraldWin).focused, true, "9e: that window focused");
  assert.equal(env.tabs.filter((t) => t.windowId === work).length, 1, "9e: work window untouched");
  console.log("existing group in the herald window -> reused there, window %d focused", heraldWin);
}

{
  // 9f. The extension was just reloaded, so the session's focus order is
  // gone. Work window W1 (older) and W2 (newer) and the herald window H are
  // open. The user pressed reload on the extensions page in W1, an agent then
  // shows a page (it opens in W1, moves to H, H is focused and is all the
  // order holds) and opens the dev server (it opens in H): the new group goes
  // to W1, the window whose tabs were used last, not W2, which merely comes
  // later in the window list.
  const env = fakeChrome();
  let ctx = load(env.chrome);
  const w1 = env.user.openWindow("https://mail.example/");
  const w2 = env.user.openWindow("https://news.example/");
  env.user.focus(w1);
  env.user.launch(A);
  await ctx.__drain();
  const heraldWin = heraldState(env).groups[0].windowId;
  env.user.focus(w1);
  env.user.launch("edge://extensions/");
  ctx = await reload(env, ctx);
  await Promise.all(env.listeners.installed.map((f) => f()));
  await ctx.__drain();
  assert.equal(env.session.size, 0, "9f: the focus order went with the reload");
  env.user.launch(B);
  await ctx.__drain();
  assert.equal(env.windows.get(heraldWin).focused, true, "9f: the page went to the herald window");
  env.user.launch(LEDGER);
  await ctx.__drain();
  const s = groupNamed(env, "Chamberlain");
  assert.equal(s.members.length, 1, "9f: grouped");
  assert.equal(s.group.windowId, w1, "9f: born in W1, the window used last, not W2");
  assert.equal(env.tabs.filter((t) => t.windowId === w2).length, 1, "9f: W2 untouched");
  assert.equal(env.windows.size, 3, "9f: no window opened");
  console.log("new dev group after an extension reload -> window used last %d, not %d", w1, w2);
}

console.log("ok");
