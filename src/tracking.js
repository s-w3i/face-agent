const labels = {
  acquiring: 'Looking for a face',
  tracking: 'Following face',
  'waiting-for-locked-person': 'Waiting for the same person',
};

// Give small movements near the camera center more of the native gaze range.
export function gazePosition(value) {
  const offset = value - 0.5;
  const distance = Math.max(0, Math.abs(offset) - 0.012);
  return 0.5 + Math.sign(offset) * 0.5 * Math.tanh(distance * 12);
}

export function cameraTracking(select, button, status) {
  let stream;
  let target;
  let lastSeen = 0;

  function stop(message = '') {
    stream?.close();
    stream = null;
    target = null;
    status.textContent = message;
    button.setAttribute('aria-pressed', 'false');
    button.textContent = 'Start camera';
  }

  function start() {
    stop();
    status.textContent = 'Starting camera…';
    button.setAttribute('aria-pressed', 'true');
    button.textContent = 'Stop camera';
    stream = new EventSource('/gaze?camera=' + encodeURIComponent(select.value));
    stream.onerror = () => stop('Camera offline. Run pnpm start.');
    stream.onmessage = event => {
      const data = JSON.parse(event.data);
      if (data.error) return stop(data.error);
      status.textContent = labels[data.status] || data.status;
      target = data.detected ? { x: data.x, y: data.y } : null;
      lastSeen = performance.now();
    };
  }

  let inventory;
  let preferred;
  try { preferred = localStorage.getItem('dots-camera'); } catch { /* Optional. */ }
  async function refresh() {
    try {
      const response = await fetch('/cameras');
      if (!response.ok) throw new Error();
      const cameras = await response.json();
      const signature = JSON.stringify(cameras);
      if (inventory === signature) return;
      inventory = signature;
      const previous = select.value;
      const available = cameras.some(camera => camera.id === previous);
      if (stream && !available) stop('Camera disconnected');
      select.replaceChildren(...cameras.map(camera => new Option(camera.name, camera.id)));
      if (available) select.value = previous;
      else if (cameras.some(camera => camera.id === preferred)) select.value = preferred;
      if (!cameras.length) select.add(new Option('No cameras detected', ''));
      select.disabled = button.disabled = !cameras.length;
    } catch {
      inventory = null;
      select.replaceChildren(new Option('Camera list unavailable', ''));
      select.disabled = button.disabled = true;
      stop('Check the Studio server.');
    }
  }

  select.addEventListener('change', () => {
    preferred = select.value;
    try { localStorage.setItem('dots-camera', preferred); } catch { /* Optional. */ }
    if (stream) start();
    else status.textContent = '';
  });
  button.addEventListener('click', () => stream ? stop() : start());
  window.addEventListener('pagehide', () => stop());
  async function poll() {
    if (!document.hidden) await refresh();
    setTimeout(poll, 3000);
  }
  poll();

  return () => stream && target && performance.now() - lastSeen < 500 ? target : null;
}

// Eyes respond immediately. The body turns more gradually and keeps moving
// across the frame after the native eyes have reached their travel limit.
export function bodyFollow() {
  let x = 0, y = 0;
  let previousTime = 0;
  let lastSeen = -Infinity;
  let acquired = -Infinity;

  function direction(position) {
    const offset = position - 0.5;
    return Math.sign(offset) * Math.tanh(Math.max(0, Math.abs(offset) - 0.015) * 4.6);
  }

  return function follow(target, now, strength, paused) {
    if (paused) {
      x = y = 0;
      acquired = -Infinity;
    }
    if (target) {
      if (now - lastSeen > 800) acquired = now;
      lastSeen = now;
    }
    const dt = Math.min(100, now - previousTime);
    previousTime = now;
    const blend = 1 - Math.exp(-dt / (target ? 160 : 230));
    x += ((target ? direction(target.x) : 0) - x) * blend;
    y += ((target ? direction(target.y) : 0) - y) * blend;
    const progress = (now - acquired) / 580;
    const nod = target && progress < 1 ? Math.sin(progress * Math.PI) ** 2 : 0;
    return {
      yaw: x * 0.52 * strength,
      pitch: (y * 0.29 + nod * 0.18) * strength,
      bend: x * 0.22 * strength,
      height: nod * 0.07 * strength,
    };
  };
}
