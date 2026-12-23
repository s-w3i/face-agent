export function setupSpeech(form, output, onStart) {
  const { text, voice, speed, animation } = form.elements;
  const status = form.querySelector('[role="status"]');
  const button = form.querySelector('button');
  const speedLabel = form.querySelector('output');
  let context;
  let active;

  try {
    const saved = JSON.parse(localStorage.getItem('dots-kokoro'));
    if (saved && ['af_heart', 'af_nova'].includes(saved.voice)) {
      voice.value = saved.voice;
      speed.value = saved.speed;
      if (Array.from(animation.options).some(option => option.value === saved.animation)) {
        animation.value = saved.animation;
      }
    }
  } catch { /* Browser storage is optional. */ }

  function showSpeed() {
    speedLabel.value = speed.valueAsNumber.toFixed(2) + '×';
  }
  showSpeed();
  speed.addEventListener('input', showSpeed);
  for (const control of [voice, speed, animation]) {
    control.addEventListener('change', () => {
      try {
        localStorage.setItem('dots-kokoro', JSON.stringify({ voice: voice.value, speed: speed.value, animation: animation.value }));
      } catch { /* Keep the selected settings for this session. */ }
    });
  }

  function finish(message) {
    active = null;
    output.stop();
    button.textContent = 'Speak';
    status.textContent = message;
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (active) return finish('Stopped');
    if (!text.value.trim()) {
      status.textContent = 'Enter text to speak.';
      text.focus();
      return;
    }
    const request = active = {};
    button.textContent = 'Stop';
    status.textContent = 'Generating speech locally…';
    try {
      context ??= new AudioContext();
      await context.resume();
      if (active !== request) return;
      await output.speak(context, text.value.trim(), voice.value, speed.valueAsNumber, () => {
        onStart();
        status.textContent = 'Speaking…';
      });
      if (active === request) finish('Finished');
    } catch (error) {
      if (active === request) finish(error.message);
    }
  });
  window.addEventListener('pagehide', () => finish(''));
  return output.playback;
}
