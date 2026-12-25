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
// the file:///* one it always had.
//
// No state is kept. The group itself is the record: whichever window holds a
// group with the rule's title is that rule's window, so a worker restart, a
// closed window or a group the user dragged elsewhere all resolve on the next
// tab.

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
        ? { title: "Herald Artifacts", color: "blue" }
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
    // The group opens in the window the user is working in: a dev server is
    // something they test beside their work, not a pile of pages to set aside.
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
    if (fresh || !rule.twinsOnlyWhenNew) {
      const members = await chrome.tabs.query({ groupId: group.id });
      const twin = members.find((t) => t.id !== tabId && rule.key(t.url) === rule.key(url));
      if (twin) {
        await chrome.tabs.remove(tabId);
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
  // own. A rule without ownWindow groups the tab where it opened.
  let windowId = tab.windowId;
  const siblings = await chrome.tabs.query({ windowId });
  if (rule.ownWindow && siblings.length > 1) {
    const win = await chrome.windows.create({ tabId, focused: true });
    windowId = win.id;
  }
  const groupId = await chrome.tabs.group({ tabIds: tabId, createProperties: { windowId } });
  await chrome.tabGroups.update(groupId, { title: target.title, color: target.color, collapsed: false });
  await focus(tabId, windowId);
}

// One tab at a time. Two pages opened together would otherwise both find no
// group and each create a window.
let queue = Promise.resolve();

// fresh: the tab was just opened (or found at startup), so a twin already in
// the group makes it a duplicate.
function enqueue(tabId, url, target, fresh) {
  queue = queue.then(() => place(tabId, url, target, fresh).catch((err) => console.warn(target.rule.name + ":", err)));
  return queue;
}

// Marked tabs that arrived while the worker was not listening: the browser started
// by the page itself, or the extension just installed or reloaded.
async function sweep() {
  const tabs = await chrome.tabs.query({});
  for (const tab of tabs) {
    const target = ruleFor(tab.url);
    if (target) {
      enqueue(tab.id, tab.url, target, true);
    }
  }
  return queue;
}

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
