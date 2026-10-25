// Opens a URL in the browser. Which browser: LOUPE_BROWSER, else "browser" in
// <LOUPE_HOME>/config.json, else on macOS Edge Dev or Edge when installed, else
// the system default. On macOS the name is an app (`open -a`); elsewhere a
// command.
import { execFile } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { loupeHome } from './paths.js';

// Tried in order; the first one installed is the default.
const MAC_BROWSERS = ['Microsoft Edge Dev', 'Microsoft Edge'];

function run(cmd, args) {
  return new Promise((done, fail) => {
    execFile(cmd, args, { timeout: 15000 }, (error) => (error ? fail(error) : done()));
  });
}

export function configFile(home) {
  return join(home, 'config.json');
}

// The "browser" from config.json, or null. A missing file is normal; a file
// that is not valid JSON, or a "browser" that is not a name, is warned about
// and ignored.
function configuredBrowser(file, { read, warn }) {
  let text;
  try {
    text = read(file, 'utf8');
  } catch {
    return null;
  }
  let config;
  try {
    config = JSON.parse(text);
  } catch (error) {
    warn(`loupe: ignoring ${file}: not valid JSON (${error.message})`);
    return null;
  }
  const browser = config?.browser;
  if (browser === undefined) return null;
  if (typeof browser !== 'string' || !browser.trim()) {
    warn(`loupe: ignoring "browser" in ${file}: expected an app or command name`);
    return null;
  }
  return browser.trim();
}

// Which browser opens pages, and why. `browser` is null for the system
// default; `source` is env, config, or default; `reason` says where it came
// from in words.
export function resolveBrowser({
  env = process.env,
  platform = process.platform,
  userHome = homedir(),
  exists = existsSync,
  read = readFileSync,
  warn = console.error,
} = {}) {
  if (env.LOUPE_BROWSER) return { browser: env.LOUPE_BROWSER, source: 'env', reason: 'LOUPE_BROWSER' };
  const file = configFile(loupeHome(env));
  const configured = configuredBrowser(file, { read, warn });
  if (configured) return { browser: configured, source: 'config', reason: file };
  if (platform === 'darwin') {
    for (const name of MAC_BROWSERS) {
      for (const dir of ['/Applications', join(userHome, 'Applications')]) {
        const app = join(dir, `${name}.app`);
        if (exists(app)) return { browser: name, source: 'default', reason: `${app} is installed` };
      }
    }
    return { browser: null, source: 'default', reason: `neither ${MAC_BROWSERS.join(' nor ')} is installed` };
  }
  return { browser: null, source: 'default', reason: 'no LOUPE_BROWSER or config browser set' };
}

export function systemOpener({ env = process.env, platform = process.platform, resolve = resolveBrowser } = {}) {
  return async (url) => {
    const { browser } = resolve({ env, platform });
    if (platform === 'darwin') {
      if (browser) {
        try {
          await run('open', ['-a', browser, url]);
          return browser;
        } catch {
          // fall through to the default browser
        }
      }
      await run('open', [url]);
      return 'default browser';
    }
    if (platform === 'win32') {
      await run('cmd', ['/c', 'start', '""', browser || url, ...(browser ? [url] : [])]);
      return browser || 'default browser';
    }
    if (browser) {
      try {
        await run(browser, [url]);
        return browser;
      } catch {
        // fall through to the desktop default
      }
    }
    await run('xdg-open', [url]);
    return 'default browser';
  };
}
