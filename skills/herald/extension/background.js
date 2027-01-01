// Herald tab group: herald.py opens every page as a plain tab with a #herald
// marker on the URL, and this worker moves each one into the single window
// that holds the "Herald Artifacts" group. Chrome and Edge have no command line
// flag or DevTools method for tab groups, so an extension is the only place
// this can happen.
//
// A second rule does the same for local dev servers: `herald.py --open-url URL
// --group NAME` opens the URL with a `herald-group=NAME` query parameter, and
// this worker moves the tab into a group titled NAME. The marker is a query
// parameter, not a hash, because dev apps route on the hash (`#/ledger`): a
// hash marker would break the route. The parameter is left in the URL: taking
// it out means a navigation or a script in the page, and an unknown query
// parameter is ignored by the app and by its dev server. Only http(s) on
// localhost, 127.0.0.1, [::1], *.localhost and *.test counts, so a link that
// happens to carry the parameter on the open web is left alone.
//
// The "tabs" permission already shows every tab's URL and tab groups need no
// host access, so neither rule needs host permissions; the manifest keeps only
// the file:///* one it always had. "storage" is for the focus order below.
//
// The group itself is the record: whichever window holds a group with the
// rule's title is that rule's window, so a worker restart, a closed window or
// a group the user dragged elsewhere all resolve on the next tab. The one
// thing kept beside it is the order the user last focused their normal
// windows in, for where a new dev group is born (see workWindow); it lives in
// chrome.storage.session, so it outlives the worker going idle but not the
// browser, nor the extension being reloaded or updated. Windows the order has
// not seen are ranked by their tabs' lastAccessed, which needs no permission.

const HERALD_TITLE = "Herald Artifacts";
const DEV_PARAM = "herald-group";
const DEV_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const DEV_SUFFIXES = [".localhost", ".test"];
// Chrome's tab group colours, in its own order. A name always hashes to the
// same one, so a project keeps its colour from one day to the next.
const COLORS = ["grey", "blue", "red", "yellow", "green", "pink", "purple", "cyan", "orange"];

function colorFor(name) {
  let h = 0;
  for (const ch of name) {
    h = (Math.imul(h, 31) + ch.codePointAt(0)) >>> 0;
  }
  return COLORS[h % COLORS.length];
}

function isDevHost(hostname) {
  const host = hostname.toLowerCase();
  return DEV_HOSTS.has(host) || DEV_SUFFIXES.some((s) => host.endsWith(s) && host.length > s.length);
}

const RULES = [
  {
    name: "herald",
    // A file: page whose hash is exactly #herald.
    match(url) {
      return url.protocol === "file:" && url.hash === "#herald"
        ? { title: HERALD_TITLE, color: "blue" }
        : null;
    },
    // Two tabs showing the same page are the same page, whatever the hash says.
    key: (url) => (url || "").split("#")[0],
    ownWindow: true, // the first page leaves the user's window for one of its own
    twinsOnlyWhenNew: false,
  },
  {
    name: "dev",
    // A local dev server's page carrying ?herald-group=NAME.
    match(url) {
      if (url.protocol !== "http:" && url.protocol !== "https:") {
        return null;
      }
      const title = (url.searchParams.get(DEV_PARAM) || "").trim();
      if (!title || !isDevHost(url.hostname)) {
        return null;
      }
      return { title, color: colorFor(title) };
    },
    // The same route of the same app, whatever the query says: the hash is the
    // route here, so it counts.
    key(raw) {
      try {
        const url = new URL(raw);
        return url.origin + url.pathname + url.hash;
      } catch (e) {
        return raw || "";
      }
    },
    // One tab per dev server: a tab just opened on an origin (scheme, host
    // and port) a grouped tab already shows is a twin too, whatever its route.
    // The twin is kept and sent to the new tab's URL. localhost and 127.0.0.1
    // are different origins. Only a tab with no opener counts: herald's tabs
    // (opened from the command line or the debug port) have none, while one
    // the user opened from the page (Cmd-click, middle-click, window.open)
    // has one and is theirs, kept beside the other.
    appKey(raw) {
      try {
        return new URL(raw).origin;
      } catch (e) {
        return raw || "";
      }
    },
    // A new group opens in the window the user is working in, never the
    // herald pages window: a dev server is something they test beside their
    // work, not a pile of pages to set aside. See workWindow.
    ownWindow: false,
    // The app navigates inside its tab (a hash route, a reload), and every
    // such step carries the marker on. Only a tab just opened is a duplicate
    // to close; a tab the user navigated to a route its twin shows is theirs.
    twinsOnlyWhenNew: true,
  },
];

// { rule, title, color } for a URL one of the rules wants grouped, else null.
function ruleFor(url) {
  if (typeof url !== "string") {
    return null;
  }
  let parsed;
  try {
    parsed = new URL(url);
  } catch (e) {
    return null;
  }
  for (const rule of RULES) {
    const target = rule.match(parsed);
    if (target) {
      return { rule, ...target };
    }
  }
  return null;
}

// tabGroups.query matches titles as a pattern, so a name with a * in it could
// match another group: the exact title is checked here.
async function findGroup(title) {
  const groups = await chrome.tabGroups.query({ title });
  return groups.find((g) => g.title === title) || null;
}

// Normal windows, most recently focused first, as far as the worker has seen.
// Read from chrome.storage.session once per worker life, then kept in step.
const FOCUS_KEY = "focusOrder";
let focusOrder = null;

async function focusHistory() {
  if (focusOrder === null) {
    try {
      focusOrder = (await chrome.storage.session.get(FOCUS_KEY))[FOCUS_KEY] || [];
    } catch (e) {
      focusOrder = [];
    }
  }
  return focusOrder;
}

async function noteFocus(windowId) {
  if (windowId === chrome.windows.WINDOW_ID_NONE) {
    return; // focus left the browser, or went to a popup or devtools window
  }
  const order = await focusHistory();
  focusOrder = [windowId, ...order.filter((id) => id !== windowId)].slice(0, 32);
  await chrome.storage.session.set({ [FOCUS_KEY]: focusOrder });
}

// The time a window was last in use, as far as its tabs tell: the highest
// lastAccessed among them (the last time one became active in it). The
// session's storage is cleared when the extension is reloaded or updated, and
// lastAccessed is not, so this is what ranks windows the focus order has not
// seen. It cannot replace the order: a click into another window that changes
// no tab moves no lastAccessed. 0 when the browser does not report it.
async function lastUsed(windowId) {
  const tabs = await chrome.tabs.query({ windowId });
  return Math.max(0, ...tabs.map((t) => t.lastAccessed || 0));
}

// Where a new dev group is born: the most recently used normal window that is
// not the one holding the herald pages, or null for a new window when there is
// no other. The tab's own window comes first, since the browser opened it in
// the last focused normal window; when that is the herald window (an agent
// just showed a page there), the next one back in the focus order; when the
// order holds none (the extension was just reloaded), the other normal window
// whose tabs were used last.
async function workWindow(tab) {
  const herald = await findGroup(HERALD_TITLE);
  const avoid = herald ? herald.windowId : null;
  const normal = (await chrome.windows.getAll({ windowTypes: ["normal"] })).map((w) => w.id);
  const usable = (id) => id !== avoid && normal.includes(id);
  if (usable(tab.windowId)) {
    return tab.windowId;
  }
  const recent = (await focusHistory()).find(usable);
  if (recent !== undefined) {
    return recent;
  }
  let best = null;
  let bestTime = -1;
  for (const id of normal.filter(usable)) {
    const time = await lastUsed(id);
    if (time > bestTime) {
      best = id;
      bestTime = time;
    }
  }
  return best;
}

async function focus(tabId, windowId) {
  await chrome.tabs.update(tabId, { active: true });
  await chrome.windows.update(windowId, { focused: true });
}

async function place(tabId, url, target, fresh) {
  const { rule } = target;
  let tab;
  try {
    tab = await chrome.tabs.get(tabId);
  } catch (e) {
    return; // closed before its turn came
  }

  const group = await findGroup(target.title);
  if (group && tab.groupId === group.id) {
    return; // already home, e.g. a second event for the same tab
  }

  if (group) {
    // A tab for this page is already in the group: show that one instead of
    // keeping a duplicate. It hot-reloads itself, so it is already current.
    // A rule with an appKey (dev) also takes a tab on the same app, just
    // opened on another route with no opener, and sends it to the new tab's
    // URL; a tab on that very page comes first, so it is not sent anywhere.
    if (fresh || !rule.twinsOnlyWhenNew) {
      const members = (await chrome.tabs.query({ groupId: group.id })).filter((t) => t.id !== tabId);
      // On a dev server a tab opened from a page (it has an opener) is the
      // user's, so neither twin takes it, even one on the very same route.
      const theirs = rule.twinsOnlyWhenNew && tab.openerTabId !== undefined;
      const twin = !theirs && (members.find((t) => rule.key(t.url) === rule.key(url))
        || (fresh && rule.appKey && tab.openerTabId === undefined
          && members.find((t) => rule.appKey(t.url) === rule.appKey(url))));
      if (twin) {
        await chrome.tabs.remove(tabId);
        if (rule.key(twin.url) !== rule.key(url)) {
          await chrome.tabs.update(twin.id, { url });
        }
        await focus(twin.id, twin.windowId);
        return;
      }
    }
    if (tab.windowId !== group.windowId) {
      await chrome.tabs.move(tabId, { windowId: group.windowId, index: -1 });
    }
    await chrome.tabs.group({ groupId: group.id, tabIds: tabId });
    await chrome.tabGroups.update(group.id, { collapsed: false });
    await focus(tabId, group.windowId);
    return;
  }

  // First page for this rule. A herald page becomes the herald window: a window
  // holding only this tab (the browser was not running) is used as it is; otherwise
  // the tab leaves the window the user is working in for a new one of its
  // own. A rule without ownWindow groups the tab in the user's work window.
  let windowId = tab.windowId;
  if (rule.ownWindow) {
    const siblings = await chrome.tabs.query({ windowId });
    if (siblings.length > 1) {
      windowId = (await chrome.windows.create({ tabId, focused: true })).id;
    }
  } else {
    windowId = await workWindow(tab);
    if (windowId === null) {
      windowId = (await chrome.windows.create({ tabId, focused: true })).id;
    } else if (windowId !== tab.windowId) {
      await chrome.tabs.move(tabId, { windowId, index: -1 });
    }
  }
  const groupId = await chrome.tabs.group({ tabIds: tabId, createProperties: { windowId } });
  await chrome.tabGroups.update(groupId, { title: target.title, color: target.color, collapsed: false });
  await focus(tabId, windowId);
}

// One job at a time. Two pages opened together would otherwise both find no
// group and each create a window, and a focus change is recorded in the order
// it came.
let queue = Promise.resolve();

function serial(name, job) {
  queue = queue.then(() => job().catch((err) => console.warn(name + ":", err)));
  return queue;
}

// fresh: the tab was just opened, so a twin already in the group makes it a
// duplicate.
function enqueue(tabId, url, target, fresh) {
  return serial(target.rule.name, () => place(tabId, url, target, fresh));
}

// Marked tabs that arrived while the worker was not listening: the browser started
// by the page itself, or the extension just installed or reloaded. A herald
// page found this way is fresh. A dev tab is not: a restored session or a
// reload also brings back tabs the user dragged out of the group onto a route
// another tab shows, and those are never closed.
async function sweep() {
  const tabs = await chrome.tabs.query({});
  for (const tab of tabs) {
    const target = ruleFor(tab.url);
    if (target) {
      enqueue(tab.id, tab.url, target, !target.rule.twinsOnlyWhenNew);
    }
  }
  return queue;
}

chrome.windows.onFocusChanged.addListener((windowId) => {
  serial("focus", () => noteFocus(windowId));
}, { windowTypes: ["normal"] });

chrome.tabs.onCreated.addListener((tab) => {
  const url = tab.pendingUrl || tab.url;
  const target = ruleFor(url);
  if (target) {
    enqueue(tab.id, url, target, true);
  }
});

chrome.tabs.onUpdated.addListener((tabId, info) => {
  const target = info.url ? ruleFor(info.url) : null;
  if (target) {
    enqueue(tabId, info.url, target, false);
  }
});

chrome.runtime.onStartup.addListener(sweep);
chrome.runtime.onInstalled.addListener(sweep);
