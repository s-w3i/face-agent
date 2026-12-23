export function setupMicrophone(panel, output) {
  const select = panel.querySelector('#mic-device');
  const button = panel.querySelector('#mic');
  const status = panel.querySelector('#mic-state');
  const meter = panel.querySelector('meter');
  let inventory;
  let active;
  let preferred;
  let ready = false;

  function updateControls() {
    select.disabled = !inventory?.length || Boolean(active?.stopping);
    button.disabled = select.disabled || (!ready && !active);
  }

  try { preferred = localStorage.getItem('dots-mic'); } catch { /* Optional. */ }

  function reset(message) {
    active?.stream.close();
    active = null;
    meter.value = 0;
    status.textContent = message;
    button.textContent = 'Start mic';
    button.setAttribute('aria-pressed', 'false');
    updateControls();
  }

  function stop(restart = false) {
    const session = active;
    if (!session) return;
    session.restart = restart;
    session.stopping = true;
    button.disabled = select.disabled = true;
    status.textContent = 'Finishing…';
    if (!session.ready) return;
    fetch('/stop-mic?session=' + session.id, { method: 'POST', keepalive: true })
      .then(response => { if (!response.ok) throw new Error(); })
      .catch(() => { if (session === active) reset('Mic connection lost.'); });
  }

  function start() {
    const id = crypto.randomUUID();
    const query = new URLSearchParams({ mic: select.value, session: id });
    const stream = new EventSource('/listen?' + query);
    const session = active = { id, stream };
    button.textContent = 'Stop mic';
    button.setAttribute('aria-pressed', 'true');
    status.textContent = 'Starting…';
    stream.onerror = () => {
      if (session === active) reset('Mic connection lost.');
    };
    stream.onmessage = event => {
      if (session !== active) return;
      const data = JSON.parse(event.data);
      if (data.error) return reset(data.error);
      if (data.done) {
        reset('Off');
        if (session.restart && inventory?.length) start();
        return;
      }
      if (data.ready) {
        session.ready = true;
        if (session.stopping) return stop(session.restart);
      }
      if (data.status && !session.stopping) status.textContent = data.status;
      if (data.level != null) meter.value = data.level;
      if (data.partial) output.hear(data.partial);
      if ('text' in data) output.hear(data.text);
    };
  }

  async function refresh() {
    try {
      const response = await fetch('/microphones');
      if (!response.ok) throw new Error();
      const devices = await response.json();
      if (JSON.stringify(devices) === JSON.stringify(inventory)) return;
      inventory = devices;
      const previous = select.value;
      const connected = devices.some(device => device.id === previous);
      select.replaceChildren(...devices.map(device =>
        new Option(device.name + (device.default ? ' (default)' : ''), device.id)));
      if (active && connected) select.value = previous;
      else if (devices.some(device => device.id === preferred)) select.value = preferred;
      if (!devices.length) select.add(new Option('No microphones detected', ''));
      if (active && !connected) reset('Mic disconnected.');
      updateControls();
    } catch {
      inventory = null;
      select.replaceChildren(new Option('Microphones unavailable', ''));
      reset('Check Studio and PulseAudio.');
    }
  }

  button.onclick = () => active ? stop() : start();
  select.onchange = () => {
    preferred = select.value;
    try { localStorage.setItem('dots-mic', preferred); } catch { /* Optional. */ }
    if (active) stop(true);
    else status.textContent = 'Off';
  };
  panel.querySelector('#clear-transcript').onclick = output.clearInput;
  window.addEventListener('pagehide', () => reset('Off'));
  async function poll() {
    if (!document.hidden || active) await refresh();
    setTimeout(poll, 3000);
  }
  poll();

  return function setRecognitionReady(value) {
    ready = value;
    updateControls();
  };
}
