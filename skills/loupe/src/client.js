// Inlined at the end of every loupe page: rail behaviour, jump to section,
// and the live connection that reloads the tab when its markdown re-renders.
(() => {
  const root = document.documentElement;
  const slug = root.dataset.slug;
  const rail = document.getElementById('rail');
  const railBody = rail.querySelector('.rail-body');
  const wide = window.matchMedia('(min-width: 1100px)');
  const RAIL_KEY = 'loupe:rail';
  const FILTER_KEY = 'loupe:filter';
  const SCROLL_KEY = `loupe:scroll:${slug}`;

  const read = (store, key) => {
    try { return window[store].getItem(key); } catch { return null; }
  };
  const write = (store, key, value) => {
    try { window[store].setItem(key, value); } catch { /* storage unavailable */ }
  };
  const drop = (store, key) => {
    try { window[store].removeItem(key); } catch { /* storage unavailable */ }
  };

  const setRail = (state, remember) => {
    root.dataset.rail = state;
    document.querySelector('.rail-toggle').setAttribute('aria-expanded', String(state === 'open'));
    if (remember && wide.matches) write('localStorage', RAIL_KEY, state);
  };

  // Docked and open by default on wide screens; a closed sheet elsewhere.
  const initialRail = () => (wide.matches ? (read('localStorage', RAIL_KEY) || 'open') : 'closed');
  setRail(initialRail(), false);
  wide.addEventListener('change', () => setRail(initialRail(), false));

  document.querySelector('.rail-toggle').addEventListener('click', () => {
    setRail('open', true);
    rail.querySelector('.rail-close').focus();
  });
  rail.querySelector('.rail-close').addEventListener('click', () => setRail('closed', true));
  document.querySelector('.scrim').addEventListener('click', () => setRail('closed', false));
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !wide.matches && root.dataset.rail === 'open') setRail('closed', false);
  });

  const setFilter = (value) => {
    rail.dataset.filter = value;
    rail.querySelectorAll('.rail-filter button').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.filter === value));
    });
  };
  setFilter(read('localStorage', FILTER_KEY) || 'all');
  rail.querySelectorAll('.rail-filter button').forEach((button) => {
    button.addEventListener('click', () => {
      setFilter(button.dataset.filter);
      write('localStorage', FILTER_KEY, button.dataset.filter);
    });
  });

  const jump = (id) => {
    const section = document.getElementById(id);
    if (!section) return;
    section.scrollIntoView({ behavior: 'smooth', block: 'start' });
    section.classList.add('flash');
    window.setTimeout(() => section.classList.remove('flash'), 1400);
    history.replaceState(null, '', `#${id}`);
    if (!wide.matches) setRail('closed', false);
  };

  rail.addEventListener('click', (event) => {
    const link = event.target.closest('a[href^="#"]');
    if (link) {
      event.preventDefault();
      jump(decodeURIComponent(link.getAttribute('href').slice(1)));
      return;
    }
    if (event.target.closest('a')) return;
    const entry = event.target.closest('.entry[data-target]');
    if (entry) jump(entry.dataset.target);
  });

  // Where the reader is: the last card whose top has scrolled past the top of
  // the viewport, and how far into it. Pixels from the top alone go wrong
  // when images above have not loaded yet.
  const position = () => {
    let card = null;
    for (const section of document.querySelectorAll('main > section[id]')) {
      if (section.getBoundingClientRect().top > 1) break;
      card = section;
    }
    const offset = card ? -card.getBoundingClientRect().top : 0;
    return { id: card ? card.id : null, offset, y: window.scrollY, rail: railBody.scrollTop };
  };

  // Put the reader back where they were before a live reload, and again each
  // time an image or video above them finishes loading, until they scroll.
  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
  const saved = read('sessionStorage', SCROLL_KEY);
  drop('sessionStorage', SCROLL_KEY);
  let restored = false;
  if (saved) {
    try {
      const pos = JSON.parse(saved);
      const restore = () => {
        const card = pos.id && document.getElementById(pos.id);
        const y = card ? card.getBoundingClientRect().top + window.scrollY + pos.offset : pos.y || 0;
        window.scrollTo(0, y);
      };
      restore();
      railBody.scrollTop = pos.rail || 0;
      restored = true;
      const settle = () => restore();
      const stop = () => {
        document.removeEventListener('load', settle, true);
        document.removeEventListener('loadedmetadata', settle, true);
        window.removeEventListener('load', settle);
        ['wheel', 'touchstart', 'keydown', 'pointerdown'].forEach((type) => window.removeEventListener(type, stop));
      };
      document.addEventListener('load', settle, true);
      document.addEventListener('loadedmetadata', settle, true);
      window.addEventListener('load', settle);
      ['wheel', 'touchstart', 'keydown', 'pointerdown'].forEach((type) => window.addEventListener(type, stop, { passive: true }));
    } catch { /* ignore a malformed entry */ }
  }
  if (!restored) railBody.scrollTop = railBody.scrollHeight;

  if (!/^https?:$/.test(location.protocol) || !('EventSource' in window)) return;
  const events = new EventSource(`/__loupe/events/${encodeURIComponent(slug)}`);
  events.addEventListener('open', () => { root.dataset.live = 'on'; });
  events.addEventListener('error', () => { root.dataset.live = 'off'; });
  events.addEventListener('reload', () => {
    write('sessionStorage', SCROLL_KEY, JSON.stringify(position()));
    events.close();
    location.reload();
  });
})();
