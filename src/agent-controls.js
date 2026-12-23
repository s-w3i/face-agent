const $ = id => document.getElementById(id);
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const labels = { warming: 'Starting', ready: 'Ready', failed: 'Failed', offline: 'Offline',
  standby: 'Standby', unavailable: 'Unavailable', active: 'Active', tracking: 'Tracking', muted: 'Paused' };

export function agentControls(disconnect, switchDevice) {
  const menu = $('menu'), panel = $('panel'), restart = $('restart'), cancel = $('cancel');
  let instance, timer, confirming = false, restarting = false, version = 0;

  const preferred = {};
  const inventories = {};
  for (const id of ['mic', 'camera', 'speaker']) {
    const select = $(id + '-device');
    try { preferred[id] = localStorage.getItem('dots-' + id); } catch { /* Use defaults. */ }
    select.onchange = async () => {
      const choice = select.value;
      const previous = preferred[id];
      preferred[id] = choice;
      select.disabled = true;
      confirm(false);
      try {
        await switchDevice(id, choice);
        try { localStorage.setItem('dots-' + id, choice); } catch { /* Session only. */ }
        if (id === 'speaker' && document.body.dataset.state === 'speaking') {
          $('notice').textContent = 'The new speaker will be used for the next reply.';
        }
      } catch (error) {
        preferred[id] = previous;
        select.value = previous || select.options[0]?.value;
        $('notice').textContent = error.message;
      } finally {
        select.disabled = false;
        select.title = select.selectedOptions[0]?.textContent || '';
      }
    };
  }

  function populate(id, items) {
    const select = $(id + '-device');
    const signature = JSON.stringify(items);
    if (inventories[id] === signature) return;
    inventories[id] = signature;
    const options = items.map(item => new Option(item.name + (item.default ? ' (default)' : ''), item.id));
    select.replaceChildren(...(options.length ? options : [new Option('No devices found', '')]));
    select.disabled = !items.length;
    if (items.some(item => item.id === preferred[id])) select.value = preferred[id];
    select.title = select.selectedOptions[0]?.textContent || '';
  }

  function update(id, status, suffix = '') {
    if ($(id).dataset.status === status + suffix) return;
    $(id).dataset.status = status + suffix;
    const row = $(id);
    row.textContent = labels[status] + suffix;
    row.dataset.tone = ['ready', 'active', 'tracking'].includes(status) ? 'good' :
      ['offline', 'failed', 'unavailable'].includes(status) ? 'bad' : status === 'warming' ? 'busy' : '';
    menu.dataset.tone = restarting ? 'busy' :
      panel.querySelector('[data-tone=bad]') || document.body.dataset.state === 'error' ? 'bad' :
      panel.querySelector('[data-tone=busy]') || !instance ? 'busy' : 'good';
  }

  function mode(name) {
    if (restarting) return;
    $('mode').textContent = name;
    const paused = ['speaking', 'thinking', 'looking', 'preparing'].includes(name);
    update('mic', paused ? 'muted' : name === 'error' ? 'offline' : name === 'starting' ? 'warming' : 'active');
  }

  async function status() {
    const response = await fetch('/agent-status', { cache: 'no-store', signal: AbortSignal.timeout(3500) });
    if (!response.ok) throw new Error('Agent unavailable');
    return response.json();
  }

  async function refresh() {
    clearTimeout(timer);
    if (restarting || document.hidden) return;
    const check = ++version;
    let snapshot;
    try { snapshot = await status(); } catch { /* Keep the controls visible offline. */ }
    if (check !== version || restarting) return;
    instance = snapshot?.instance;
    restart.disabled = !instance;
    const models = snapshot?.models || {};
    for (const id of ['qwen', 'vision', 'whisper', 'silero', 'kokoro']) {
      const device = id === 'whisper' && models.whisper_device;
      update(id, models[id] || 'offline', device ? (device === 'cuda' ? ' · GPU' : ' · CPU') : '');
    }
    update('speaker', snapshot?.speaker || 'offline');
    populate('speaker', snapshot?.speakers || []);
    if (!panel.hidden) {
      for (const [id, path] of [['mic', '/microphones'], ['camera', '/cameras']]) {
        fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(3000) })
          .then(r => r.ok ? r.json() : []).catch(() => []).then(items => {
            if (check !== version || restarting) return;
            populate(id, items);
            if (!items.length) update(id, 'unavailable');
            else if (id === 'camera' && document.body.dataset.state === 'sleeping') update(id, 'standby');
          });
      }
    }
    timer = setTimeout(refresh, panel.hidden ? 8000 : 1600);
  }

  function confirm(value) {
    confirming = value;
    cancel.hidden = !value;
    restart.querySelector('span').textContent = value ? 'Restart' : 'Restart face agent';
    $('notice').textContent = value ? 'This ends the conversation and reloads the local models.' : '';
  }

  function toggle(open) {
    if (restarting) return;
    panel.hidden = !open;
    menu.setAttribute('aria-expanded', String(open));
    confirm(false);
    if (open) refresh();
  }
  menu.onclick = () => toggle(panel.hidden);
  cancel.onclick = () => { confirm(false); restart.focus(); };
  document.addEventListener('pointerdown', e => {
    if (!panel.hidden && !$('controls').contains(e.target)) toggle(false);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !panel.hidden) { toggle(false); menu.focus(); }
  });
  document.addEventListener('visibilitychange', refresh);

  restart.onclick = async () => {
    if (!confirming) return confirm(true);
    if (restarting || !instance) return;
    restarting = true;
    const old = instance;
    version++;
    clearTimeout(timer);
    restart.disabled = true;
    $('devices').inert = true;
    cancel.hidden = true;
    restart.querySelector('span').textContent = 'Restarting…';
    $('notice').textContent = 'Waiting for the agent to reconnect…';
    $('mode').textContent = 'Restarting';
    menu.dataset.tone = 'busy';
    try {
      const response = await fetch('/restart-agent', {
        method: 'POST', headers: { 'X-Agent-Instance': old }, signal: AbortSignal.timeout(5000),
      });
      if (!response.ok && response.status !== 409) throw new Error('Restart was rejected.');
      disconnect();
      $('hint').textContent = 'Restarting face agent…';
      for (const id of ['qwen', 'vision', 'whisper', 'silero', 'kokoro', 'mic', 'camera', 'speaker']) update(id, 'warming');
      const deadline = Date.now() + 45000;
      while (Date.now() < deadline) {
        await delay(550);
        let next;
        try { next = await status(); } catch { continue; }
        if (next.instance && next.instance !== old) return location.reload();
      }
      throw new Error('Agent did not reconnect. Check the terminal and reload the page.');
    } catch (error) {
      restarting = false;
      $('devices').inert = false;
      confirm(false);
      $('mode').textContent = 'Error';
      $('notice').textContent = error.message;
      $('retry').hidden = false;
      refresh();
    }
  };
  refresh();
  return { mode, preferred, camera: status => update('camera', status), restarting: () => restarting };
}
