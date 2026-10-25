// Opens a URL in the browser. Edge on macOS by default; LOUPE_BROWSER picks
// another app (macOS) or command (elsewhere).
import { execFile } from 'node:child_process';

const DEFAULT_MAC_BROWSER = 'Microsoft Edge';

function run(cmd, args) {
  return new Promise((done, fail) => {
    execFile(cmd, args, { timeout: 15000 }, (error) => (error ? fail(error) : done()));
  });
}

export function systemOpener({ env = process.env, platform = process.platform } = {}) {
  return async (url) => {
    const browser = env.LOUPE_BROWSER;
    if (platform === 'darwin') {
      const app = browser || DEFAULT_MAC_BROWSER;
      try {
        await run('open', ['-a', app, url]);
        return app;
      } catch {
        await run('open', [url]);
        return 'default browser';
      }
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
