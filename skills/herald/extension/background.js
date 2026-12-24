// Herald tab group: herald.py opens every page as a plain tab with a #herald
// marker on the URL, and this worker moves each one into the single window
// that holds the "Herald Artifacts" group. Chrome and Edge have no command line
// flag or DevTools method for tab groups, so an extension is the only place
// this can happen.
//
// No state is kept. The group itself is the record: whichever window holds a
// group with the rule's title is that rule's window, so a worker restart, a
// closed window or a group the user dragged elsewhere all resolve on the next
// tab.

const RULES = [
  {
    name: "herald",
    marker: "#herald",
    scheme: "file:",
    title: "Herald Artifacts",
    color: "blue",
    ownWindow: true, // the first page leaves the user's window for one of its own
  },
];

function ruleFor(url) {
  if (typeof url !== "string") {
    return null;
  }
  for (const rule of RULES) {
    if (!url.startsWith(rule.scheme)) {
      continue;
    }
    try {
      if (new URL(url).hash === rule.marker) {
        return rule;
      }
    } catch (e) {
      return null;
    }
  }
  return null;
}

// Two tabs showing the same page are the same page, whatever the hash says.
function pageKey(url) {
  return (url || "").split("#")[0];
}

async function findGroup(rule) {
  const groups = await chrome.tabGroups.query({ title: rule.title });
  return groups[0] || null;
}

async function focus(tabId, windowId) {
  await chrome.tabs.update(tabId, { active: true });
  await chrome.windows.update(windowId, { focused: true });
}

async function place(tabId, url, rule) {
  let tab;
  try {
    tab = await chrome.tabs.get(tabId);
  } catch (e) {
    return; // closed before its turn came
  }

  const group = await findGroup(rule);
  if (group && tab.groupId === group.id) {
    return; // already home, e.g. a second event for the same tab
  }

  if (group) {
    // A tab for this page is already in the group: show that one instead of
    // keeping a duplicate. It hot-reloads itself, so it is already current.
    const members = await chrome.tabs.query({ groupId: group.id });
    const twin = members.find((t) => t.id !== tabId && pageKey(t.url) === pageKey(url));
    if (twin) {
      await chrome.tabs.remove(tabId);
      await focus(twin.id, twin.windowId);
      return;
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
  await chrome.tabGroups.update(groupId, { title: rule.title, color: rule.color, collapsed: false });
  await focus(tabId, windowId);
}

// One tab at a time. Two pages opened together would otherwise both find no
// group and each create a window.
let queue = Promise.resolve();

function enqueue(tabId, url, rule) {
  queue = queue.then(() => place(tabId, url, rule).catch((err) => console.warn(rule.name + ":", err)));
  return queue;
}

// Marked tabs that arrived while the worker was not listening: the browser started
// by the page itself, or the extension just installed or reloaded.
async function sweep() {
  const tabs = await chrome.tabs.query({});
  for (const tab of tabs) {
    const rule = ruleFor(tab.url);
    if (rule) {
      enqueue(tab.id, tab.url, rule);
    }
  }
  return queue;
}

chrome.tabs.onCreated.addListener((tab) => {
  const url = tab.pendingUrl || tab.url;
  const rule = ruleFor(url);
  if (rule) {
    enqueue(tab.id, url, rule);
  }
});

chrome.tabs.onUpdated.addListener((tabId, info) => {
  const rule = info.url ? ruleFor(info.url) : null;
  if (rule) {
    enqueue(tabId, info.url, rule);
  }
});

chrome.runtime.onStartup.addListener(sweep);
chrome.runtime.onInstalled.addListener(sweep);
