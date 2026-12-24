// Dry trace of extension/background.js against an in-memory model of Chrome's
// tabs, windows and tab groups. Run: node skills/herald/tests/extension_trace.mjs
//
// It simulates what opening `<url>#herald` does (a new tab in the last focused
// window) and checks the worker's result after each open. It proves the logic,
// not the browser itself: the real behaviour needs the user's browser.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const SRC = fileURLToPath(new URL("../extension/background.js", import.meta.url));

function fakeChrome() {
  let nextId = 1;
  const windows = new Map(); // id -> {id, focused}
  const tabs = []; // ordered: {id, windowId, url, groupId, active}
  const groups = new Map(); // id -> {id, windowId, title, color, collapsed}
  const listeners = { created: [], updated: [], startup: [], installed: [] };
  let lastFocused = null;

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
        if (props.active) for (const o of tabs) if (o.windowId === t.windowId) o.active = o.id === id;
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
      async create({ tabId }) {
        const w = { id: nextId++, focused: false };
        windows.set(w.id, w);
        const t = tabGet(tabId);
        t.windowId = w.id;
        t.groupId = -1;
        dropEmptyGroups();
        dropEmptyWindows();
        setFocused(w.id);
        return { ...w };
      },
      async update(id, props) {
        if (!windows.has(id)) throw new Error("No window with id: " + id);
        if (props.focused) setFocused(id);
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
      const w = { id: nextId++, focused: false };
      windows.set(w.id, w);
      setFocused(w.id);
      tabs.push({ id: nextId++, windowId: w.id, url, groupId: -1, active: true });
      return w.id;
    },
    focus(id) { setFocused(id); },
    // What opening `<url>` does when the browser is running: a new tab in the
    // last focused window, created first and navigated second.
    launch(url) {
      if (lastFocused === null) return user.openWindow(url);
      const tab = { id: nextId++, windowId: lastFocused, url: "", groupId: -1, active: true };
      tabs.push(tab);
      listeners.created.forEach((f) => f({ ...tab, pendingUrl: url }));
      tab.url = url;
      listeners.updated.forEach((f) => f(tab.id, { url }, { ...tab }));
    },
  };
  return { chrome, user, windows, tabs, groups, listeners };
}

function load(chrome) {
  const ctx = vm.createContext({ chrome, console, URL });
  vm.runInContext(readFileSync(SRC, "utf8") + "\n;globalThis.__drain = () => queue;", ctx);
  return ctx;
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

console.log("ok");
