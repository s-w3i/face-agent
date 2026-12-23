import { attachVoiceMotion, speakingPose } from './speaking.js';
import './style.css';
import { setupMicrophone } from './microphone.js';
import { createVoice } from './voice.js';
import { setupSpeech } from './speech.js';
import { bodyFollow, cameraTracking, gazePosition } from './tracking.js';
import { ORIGINAL_ACTIONS, signatureActions, IdleMovements } from './native-actions.js';

const $ = selector => document.querySelector(selector);
const actionButton = action => `<button class="motion-button" data-action="${action.id}" aria-pressed="false" disabled>${action.label}</button>`;
const actionGroup = (label, actions) => `<h3 class="motion-group-title">${label}</h3><div class="motion-grid native-motions">${actions.map(actionButton).join('')}</div>`;
// Order matches the coatSettings vector in the Dots shaders.
const coatControls = [
  ['length', 'Length', 300],
  ['density', 'Density', 200],
  ['thickness', 'Strand thickness', 200],
  ['detail', 'Surface detail', 200],
];

document.querySelector('#app').innerHTML = `
<header class="topbar">
  <a class="brand" href="./">OpenAI Dots<span class="brand-divider"></span><span class="brand-subtitle">Character Studio</span></a>
  <div id="model-status" role="status" aria-label="Local speech models">
    <span data-model="kokoro">Kokoro <b>Checking</b></span>
    <span data-model="whisper">Whisper base.en <b>Checking</b></span>
    <span data-model="silero">Silero VAD <b>Checking</b></span>
  </div>
  <div class="studio-links"><a href="./conversation.html" id="conversation-link">Conversation ↗</a>
  <button class="text-button" id="native-export" disabled>Export look</button></div>
</header>
<main>
<div class="studio-layout"><section class="preview-panel" aria-label="Original dots preview"><div class="stage" id="stage"><div class="stage-top"><div class="camera-controls">
            <select id="camera-device" aria-label="Camera" disabled><option>Finding cameras…</option></select>
            <button disabled class="text-button" id="camera" aria-pressed="false">Start camera</button><span role="status" id="camera-state"></span></div><button class="icon-button" id="fullscreen" aria-label="Expand preview" title="Expand preview"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/></svg></button></div><div id="native-viewport"></div>
<p id="heard" class="stage-subtitle" role="status"></p>
<p id="said" class="stage-subtitle" role="status"></p><div class="loading" id="native-loading">Loading the original renderer…</div><div class="stage-name"><span class="name-pill" id="native-name">Felipe</span><span class="stage-caption" id="native-caption">Ready</span></div></div>
<div class="playback"><div class="now-playing"><div><span class="small-label">ANIMATION</span><strong id="native-current">Idle / Ready</strong></div></div><button class="play-all" id="native-tour" disabled>Play all</button></div>
<div class="motion-range">
  <label for="eye-range">Eye movement</label>
  <input id="eye-range" type="range" min="0" max="200" step="5" value="100">
  <output id="eye-range-value" for="eye-range">100%</output>
</div>
<div class="motion-range">
  <label for="body-follow">Body follow</label>
  <input id="body-follow" type="range" min="0" max="150" step="5" value="100">
  <output id="body-follow-value" for="body-follow">100%</output>
</div>
<section id="listening" aria-label="Speech recognition">
  <div class="mic-header"><label for="mic-device">Microphone</label><span>Faster-Whisper · base.en</span></div>
  <div class="camera-controls">
    <select id="mic-device" disabled><option>Finding microphones…</option></select>
    <button id="mic" disabled aria-pressed="false">Start mic</button>
    <meter id="mic-level" aria-label="Input level" value="0"></meter>
    <span id="mic-state" role="status">Off</span>
  </div>
  <textarea id="transcript" rows="2" readonly aria-label="English transcript" placeholder="Start the mic and speak in English. Text updates as you speak."></textarea>
  <button id="clear-transcript">Clear transcript</button>
</section>
<form id="speech">
  <label for="speech-text">Kokoro speech</label>
  <textarea id="speech-text" name="text" maxlength="500" rows="2" placeholder="Enter English text to speak">Hello! How are you today?</textarea>
  <div class="speech-controls">
    <label for="speech-voice">Voice</label>
    <select id="speech-voice" name="voice">
      <option value="af_heart">Heart</option>
      <option value="af_nova">Nova</option>
    </select>
    <label for="speech-speed">Speed</label>
    <input id="speech-speed" name="speed" type="range" min="0.5" max="2" step="0.05" value="1">
    <output for="speech-speed">1.00×</output>
    <button class="play-all" type="submit" disabled>Speak</button>
  </div>
  <div class="speech-animation">
    <label for="speech-style">Speaking animation</label>
    <select id="speech-style" name="animation">
      <option value="natural">Natural</option>
      <option value="energetic">Energetic</option>
      <option value="subtle">Subtle</option>
      <option value="elastic">Elastic</option>
    </select>
  </div>
  <div class="motion-range">
    <label for="speech-intensity">Speaking intensity</label>
    <input id="speech-intensity" type="range" min="0" max="200" step="5" value="100">
    <output id="speech-intensity-value" for="speech-intensity">100%</output>
  </div>
  <p role="status" class="settings-note"></p>
</form>
<div class="idle-controls"><label class="toggle-row"><span><strong>Random idle movements</strong><small>Native gaze, gestures, wave and your signature</small></span><input id="native-auto" type="checkbox" role="switch" checked disabled><span class="switch"></span></label><div class="idle-timing"><label for="native-interval">Every <output id="native-interval-label">9–15 s</output></label><input id="native-interval" type="range" min="5" max="60" step="1" value="12" disabled><button class="outline-button" id="native-next" disabled>Try random now</button></div><p id="native-idle-status" role="status">Random movements start while Idle / Ready.</p></div>
<div class="animation-library"><div class="section-heading"><div><h2>Animation library</h2></div></div><p id="native-description" class="motion-description" aria-live="polite">Ready follows your cursor. Sleeping uses the renderer’s Paused activity.</p>
${actionGroup('Original activities', ORIGINAL_ACTIONS.filter(a => a.kind === 'activity'))}
${actionGroup('Original reactions & interactions', ORIGINAL_ACTIONS.filter(a => ['reaction', 'gaze', 'gesture'].includes(a.kind)))}
${actionGroup('Original completions', ORIGINAL_ACTIONS.filter(a => a.kind === 'outcome'))}
<h3 class="motion-group-title">All eight original signatures</h3><p class="settings-note">These previews show each original outfit briefly, then restore your look.</p><div class="motion-grid native-motions" id="native-signatures"></div>
</div></section>
<aside class="custom-panel" aria-label="Original character customization"><div class="custom-header"><div><span class="eyebrow">CHARACTER</span><h2>Make it your own</h2></div></div><div class="panel-body">
<label class="field-label" for="native-preset">Original characters</label><select id="native-preset" class="full-select" disabled></select>
<label class="field-label" for="character-name">Character name</label><input id="character-name" class="full-input" maxlength="24" value="Felipe" autocomplete="off" disabled>
<section class="fur-settings" aria-labelledby="fur-heading">
  <div class="fur-header"><h3 id="fur-heading">Fur</h3><button type="button" id="fur-reset">Reset fur</button></div>
  ${coatControls.map(([key, label, max]) => `
    <label class="field-label" for="fur-${key}">${label}
      <output id="fur-${key}-value" for="fur-${key}">100%</output>
    </label>
    <input id="fur-${key}" type="range" min="0" max="${max}" step="5" value="100">
  `).join('')}
</section>
<div id="native-catalog"></div>
<label class="field-label" for="native-depth">Body depth <output id="native-depth-label">0.5</output></label><input type="range" id="native-depth" min="0" max="1" step="0.01" value="0.5" disabled>
<label class="field-label spaced" for="native-quality">Rendering</label><select class="full-select" id="native-quality" disabled><option value="1">Compact · 30 fps target</option><option value="2" selected>Balanced · 60 fps target</option></select>
<label class="toggle-row"><span><strong>Reduced motion</strong><small>Use the native quiet-motion setting</small></span><input id="native-reduced" type="checkbox" role="switch" disabled><span class="switch"></span></label>
<div class="render-stats"><div><span>Frame rate</span><strong id="native-fps">—</strong></div><div><span>Triangles</span><strong id="native-triangles">—</strong></div><div><span>Renderer version</span><strong id="native-version">—</strong></div></div>
<button class="outline-button full" id="native-import" disabled>Import original look</button><input type="file" id="native-file" accept=".json,application/json" hidden><p class="settings-note">Import a saved Dots appearance file.</p></div><div class="panel-footer"><span id="native-save">Loading local resources</span></div></aside></div>
</main><div id="toast" class="toast" role="status"></div>`;

let voiceMotion;
let speaking = false;
let speechLevel = 0;
const speechStyle = $('#speech-style');
const output = createVoice($('#heard'), $('#said'), $('#transcript'));
const playback = setupSpeech($('#speech'), output, () => {
  if (character && !idleEligible()) playAction('idle');
  idleMovements.reset();
});

const follow = bodyFollow();
const bodyStrength = percentRange('body-follow');

function updateMotion(dt, now, camera, paused) {
  const audio = playback();
  const reduced = $('#native-reduced').checked;
  const level = audio ? audio.level * (reduced ? 0.2 : 1) : 0;
  const style = speechStyle.value;
  const response = style === 'subtle' ? 0.14 : style === 'natural' ? 0.085 : level > speechLevel ? 0.025 : 0.065;
  speechLevel += (level - speechLevel) * (1 - Math.exp(-dt / response));
  if (speechLevel < 0.001) speechLevel = 0;
  const intensity = speechIntensity.valueAsNumber / 100;
  const pose = speakingPose(style, audio?.time ?? 0, speechLevel, intensity);
  const body = follow(camera, now, bodyStrength.valueAsNumber / 100 * (reduced ? 0.2 : 1), paused);
  // Orbit's Ready gaze is unavailable on activities and reaction canvases.
  const face = camera && !(mode && current === 7) ? camera : null;
  const blend = 1 - Math.exp(-dt / 0.065);
  eyeX = face ? eyeX + (scaleGaze(gazePosition(face.x)) - 0.5 - eyeX) * blend : 0;
  eyeY = face ? eyeY + (scaleGaze(gazePosition(face.y)) - 0.5 - eyeY) * blend : 0;
  voiceMotion.update({
    ...pose,
    eyeX, eyeY,
    yaw: body.yaw,
    pitch: pose.pitch + body.pitch,
    bend: pose.bend + body.bend,
    height: pose.height + body.height,
  });
  speaking = Boolean(audio) || speechLevel > 0;
  if (idleEligible()) {
    const label = audio ? 'Speaking' : following ? 'Following face' : 'Idle / Ready';
    if ($('#native-current').textContent !== label) {
      $('#native-current').textContent = label;
      $('#native-caption').textContent = label;
    }
  }
}

const setRecognitionReady = setupMicrophone($('#listening'), output);
const modelLabels = { warming: 'Warming up', ready: 'Ready', failed: 'Failed', offline: 'Offline' };
async function refreshModels() {
  let states = {};
  let legacy = false;
  try {
    const response = await fetch('/model-status', { cache: 'no-store' });
    legacy = response.status === 404;
    if (response.ok) states = await response.json();
  } catch { /* Retry after a Studio restart. */ }
  for (const badge of document.querySelectorAll('[data-model]')) {
    const state = states[badge.dataset.model] || 'offline';
    badge.dataset.state = state;
    let label = legacy ? 'Restart Studio' : modelLabels[state];
    if (badge.dataset.model === 'whisper' && state === 'ready' && states.whisper_device) {
      label += states.whisper_device === 'cuda' ? ' · GPU' : ' · CPU';
    }
    const text = badge.querySelector('b');
    if (text.textContent !== label) text.textContent = label;
    badge.title = state === 'failed' ? 'Check the Studio terminal and restart ./run.sh' : '';
  }
  setRecognitionReady(legacy || (states.whisper === 'ready' && states.silero === 'ready'));
  const speak = $('#speech button');
  if (speak.textContent === 'Speak') speak.disabled = !legacy && states.kokoro !== 'ready';
  setTimeout(refreshModels, Object.values(states).includes('warming') ? 400 : 4000);
}
refreshModels();

const cameraTarget = cameraTracking($('#camera-device'), $('#camera'), $('#camera-state'));
$('#fullscreen').addEventListener('click', async () => {
  try {
    await $('#stage').requestFullscreen();
  } catch {
    toast('Full screen unavailable');
  }
});
function percentRange(id) {
  const slider = document.getElementById(id);
  const output = document.getElementById(id + '-value');
  const key = 'dots-studio:' + id;
  function showValue() {
    output.value = slider.value + '%';
    slider.setAttribute('aria-valuetext', output.value);
  }
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null && Number.isFinite(Number(saved))) slider.value = saved;
  } catch { /* Use the default when browser storage is unavailable. */ }
  showValue();
  slider.addEventListener('input', showValue);
  slider.addEventListener('change', () => {
    try {
      localStorage.setItem(key, slider.value);
    } catch {
      toast('This setting applies for this session only.');
    }
  });
  return slider;
}

const coatSettings = new Float32Array(coatControls.length);
const coatSliders = coatControls.map(([key], index) => {
  const slider = percentRange('fur-' + key);
  function updateCoat() {
    coatSettings[index] = slider.valueAsNumber / 100;
  }
  updateCoat();
  slider.addEventListener('input', updateCoat);
  return slider;
});

function restoreCoat(values) {
  coatSliders.forEach((slider, index) => {
    const value = values?.[coatControls[index][0]];
    slider.value = Number.isFinite(value) ? value : 100;
    slider.dispatchEvent(new Event('input'));
    slider.dispatchEvent(new Event('change'));
  });
}
$('#fur-reset').addEventListener('click', () => restoreCoat());

const speechIntensity = percentRange('speech-intensity');
const eyeRange = percentRange('eye-range');
let previewUntil = 0;
let pointerTarget = null;
eyeRange.addEventListener('input', () => {
  previewUntil = performance.now() + 1200;
});

function scaleGaze(position) {
  const offset = (position - 0.5) * eyeRange.valueAsNumber / 100;
  return Math.max(0, Math.min(1, 0.5 + offset));
}

let lastTick = 0;
let following = false;
const noFollowActivities = new Set(ORIGINAL_ACTIONS
  .filter(action => ['sleeping', 'creating', 'searching', 'working', 'payment'].includes(action.id))
  .map(action => action.activity));
let eyeX = 0, eyeY = 0;

function updateGaze(now, camera) {
  following = Boolean(camera);
  if (!mode || current !== 7 || (!camera && !idleEligible() && !gazeActive)) return;
  const preview = now < previewUntil ? { x: 0.74, y: 0.5 } : null;
  const target = camera ? { x: gazePosition(camera.x), y: gazePosition(camera.y) } : idleEligible() ? preview || pointerTarget : null;
  if (target) {
    character.setReadyGaze(scaleGaze(target.x), scaleGaze(target.y), now / 1000);
  } else if (gazeActive) {
    character.clearReadyGaze(now / 1000);
  }
  gazeActive = Boolean(target);
}

let gazeActive = false;
let engine, character, catalog, bundle, storageKey, appearance, mode, current = 7, name = 'Felipe', presetId = 'blue_beret';
let sequence = 0n, episode = 0n, savePending = false, signatureAvailable = true;
let quality = 2, lastFrame = 0, statsAt = 0, frames = 0, tourIndex = -1, nextTourAt = 0;
let actions = [...ORIGINAL_ACTIONS], tour = [], activeAction = null, previewLook = null;
const idleMovements = new IdleMovements();
let saveAfter = 0, openAfterSave = false;
let toastTimer;
const base = new URL('./local-dots/', location.href);
const encode = bytes => btoa(String.fromCharCode(...bytes));
const decode = value => Uint8Array.from(atob(value), c => c.charCodeAt(0));
function toast(message) { $('#toast').textContent = message; $('#toast').classList.add('show'); clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').classList.remove('show'), 4000); }
function checkError() { const error = character?.error(); if (error) toast(error); }
function resize() {
  if (!character) return;
  const rect = $('#native-viewport').getBoundingClientRect();
  const displaySize = Math.max(1, Math.min(rect.width, rect.height) * 1.12);
  const size = Math.round(quality === 1 ? Math.min(512, displaySize) : Math.min(1280, displaySize * 2));
  character.resize(size, size);
  character.setDisplayScale(size / displaySize);
}
function rebuild(activityMode, state = character?.state() || appearance) {
  if (!previewLook) appearance = state;
  if (character) { character.delete(); voiceMotion.dispose(); character = undefined; }
  const canvas = document.createElement('canvas'); canvas.id = 'original-character'; canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', 'Original dots character');
  $('#native-viewport').replaceChildren(canvas);
  voiceMotion = attachVoiceMotion(canvas, coatSettings);
  character = new engine.Character('#original-character', 512, 512, { activities: activityMode });
  character.setQuality(quality); character.setReducedMotion($('#native-reduced').checked);
  const error = character.restore(state); if (error) throw new Error(error);
  mode = activityMode; resize();
  character.onFirstFrame(() => { $('#native-loading').hidden = true; });
}
function syncAppearance() {
  for (let category = 0; category < 5; category++) {
    const select = $(`#native-category-${category}`);
    const chosen = catalog[category].find(item => character.isSelected(category, item.id));
    select.value = chosen?.id || '';
    for (const option of select.options) option.disabled = !!option.value && option.value !== chosen?.id && !character.isAvailable(category, option.value);
  }
  $('#native-depth').value = character.depth(); $('#native-depth-label').textContent = character.depth().toFixed(2);
  $('[data-action="signature"]').disabled = !signatureAvailable;
}

function requestSave() {
  savePending = true;
  saveAfter = performance.now() + 250;
  $('#native-save').textContent = 'Saving…';
}

function saveLook() {
  savePending = false;
  try {
    localStorage.setItem(storageKey, JSON.stringify({
      state: encode(character.state()), name, presetId, signatureAvailable,
    }));
    $('#native-save').textContent = 'Saved on this device';
    if (openAfterSave) location.assign($('#conversation-link').href);
  } catch {
    $('#native-save').textContent = 'Use Export look to save';
    if (openAfterSave) toast('Allow local storage to use this look in Conversation.');
  } finally {
    openAfterSave = false;
  }
}

function syncName() {
  $('#native-name').textContent = name; $('#character-name').value = name;
}
function previewControls(locked) {
  for (const id of ['native-preset', 'character-name', 'native-depth', 'native-import', 'native-export', ...Array.from({ length: 5 }, (_, i) => `native-category-${i}`)]) $(`#${id}`).disabled = locked;
}
function interruptAction() {
  gazeActive = false;
  activeAction = null; character?.onFirstFrame(null);
  if (mode) character?.clearReadyGaze(performance.now() / 1000);
  idleMovements.reset();
  if (previewLook) {
    appearance = previewLook; previewLook = null;
    const error = character.restore(appearance); if (error) throw new Error(error);
    $('#native-name').textContent = name; previewControls(false); syncAppearance();
  }
}
function startActivity(activity) {
  if (!mode) rebuild(true);
  const result = character.applyActivity({ command: 1, sequence: ++sequence, episodeId: ++episode,
    episodeHighWater: 0n, activity, outcome: 0, entry: 0 });
  if (result !== 0) throw new Error(`The native renderer could not start this activity (${result}).`);
  current = activity;
}
function playAction(id, manual = true) {
  const definition = actions.find(action => action.id === id); if (!definition) return;
  if (manual) stopTour();
  interruptAction();
  try {
    if (['reaction', 'gesture', 'hero'].includes(definition.kind)) {
      current = 7;
      if (definition.hero) {
        previewLook = character.state(); previewControls(true);
        $('#native-name').textContent = `${definition.title} · preview`;
      }
      rebuild(false, definition.hero ? engine.presetAppearance(definition.hero) : character.state());
    } else startActivity(definition.activity || 7);
    if (definition.duration) {
      const action = activeAction = { definition, elapsed: 0, started: false, cue: 0, released: false, stopped: false };
      character.onFirstFrame(() => {
        if (activeAction !== action) return;
        $('#native-loading').hidden = true;
        if (definition.reaction) {
          const result = character.playReaction(definition.reaction);
          if (result !== 0) { toast(`This original reaction is unavailable (${result}).`); playAction('idle', false); return; }
        }
        action.started = true;
      });
    } else character.onFirstFrame(() => { $('#native-loading').hidden = true; if (tourIndex >= 0) nextTourAt = performance.now() + 6000; });
    $('#native-current').textContent = definition.label; $('#native-caption').textContent = definition.label;
    $('#native-description').textContent = definition.description;
    document.querySelectorAll('[data-action]').forEach(button => button.setAttribute('aria-pressed', button.dataset.action === id));
    syncIdleControls();
  } catch (error) { toast(error.message); }
}
function tickAction(dt, seconds, detected) {
  if (!activeAction?.started) return;
  const action = activeAction, definition = action.definition;
  action.elapsed += dt;
  if (definition.kind === 'gaze' && !detected) {
    if (action.elapsed < 2.5) character.setReadyGaze(...definition.target, seconds);
    else if (!action.released) { character.clearReadyGaze(seconds); action.released = true; }
  }
  if (definition.cues) {
    while (action.cue < definition.cues.length && action.elapsed >= definition.cues[action.cue][0]) {
      const [, phase, x, y] = definition.cues[action.cue++]; character.pointer(phase, 1, x, y, seconds);
    }
  }
  if (definition.kind === 'outcome' && action.elapsed >= 2.5 && !action.stopped) {
    const result = character.applyActivity({ command: 2, sequence: ++sequence, episodeId: episode,
      episodeHighWater: 0n, activity: definition.activity, outcome: definition.outcome, entry: 0 });
    if (result !== 0) toast(`The native completion could not play (${result}).`);
    action.stopped = true;
  }
  if (action.elapsed >= definition.duration) {
    if (tourIndex >= 0) { tourIndex++; stepTour(performance.now()); }
    else { playAction('idle', false); }
  }
}
function idleEligible() { return current === 7 && mode && !activeAction && tourIndex < 0; }
function syncIdleControls() {
  $('#native-next').disabled = !idleEligible();
  let status;
  if (tourIndex >= 0) status = 'Random movements wait until Play all finishes.';
  else if (!idleEligible()) status = 'Random movements wait until Idle / Ready.';
  else if (!$('#native-auto').checked) status = 'Automatic movements are off. Try random now still works.';
  else if ($('#native-reduced').checked) status = 'Automatic movements pause with Reduced motion.';
  else if (speaking) status = 'Random movements pause during speech.';
  else if (following) status = 'Following the camera. Random movements are paused.';
  else if (pointerTarget) status = 'Following your cursor. Random movements resume when it leaves.';
  else status = `Next random movement in about ${Math.ceil(idleMovements.remaining)} s.`;
  if ($('#native-idle-status').textContent !== status) $('#native-idle-status').textContent = status;
}
function stopTour() { tourIndex = -1; $('#native-tour').textContent = 'Play all'; }
function stepTour(now) {
  const step = tour[tourIndex];
  if (!step) { stopTour(); playAction('idle', false); return; }
  playAction(step.id, false);
  $('#native-tour').textContent = `Stop · ${tourIndex + 1}/${tour.length}`; nextTourAt = Infinity;
}
function frame(now) {
  if (character && !document.hidden && now - lastFrame >= 1000 / (quality === 1 ? 30 : 60)) {
    const interval = 1000 / (quality === 1 ? 30 : 60);
    lastFrame = now - ((now - lastFrame) % interval);
    if (tourIndex >= 0 && !activeAction && now >= nextTourAt) { tourIndex++; stepTour(now); }
    try {
      const dt = Math.min(0.05, Math.max(0, (now - lastTick) / 1000)); lastTick = now;
      const detected = cameraTarget();
      tickAction(dt, now / 1000, detected);
      // Completion animations resume tracking once their activity has stopped.
      const paused = noFollowActivities.has(current) && !activeAction?.stopped;
      const camera = paused ? null : detected;
      updateGaze(now, camera);
      updateMotion(dt, now, camera, paused);
      const randomAction = idleMovements.tick(dt, { idle: idleEligible() && !gazeActive && !speaking,
        enabled: $('#native-auto').checked, reduced: $('#native-reduced').checked, signatureAvailable });
      if (randomAction) playAction(randomAction, false);
      syncIdleControls();
      const rendered = character.render(now / 1000);
      if (rendered) frames++;
      if (savePending && now >= saveAfter && !previewLook && !character.hasPendingUpdate()) {
        appearance = character.state();
        syncAppearance();
        saveLook();
        checkError();
      }
      if (now - statsAt >= 1000) {
        const stats = character.stats(); $('#native-fps').textContent = `${Math.round(frames * 1000 / (now - statsAt))} fps`;
        $('#native-triangles').textContent = stats.triangles.toLocaleString(); statsAt = now; frames = 0;
      }
    } catch (error) { toast(error.message); }
  }
  requestAnimationFrame(frame);
}

async function start() {
  try {
    if (!crossOriginIsolated) throw new Error('Start this page with pnpm start, then reload. The original renderer needs an isolated browser context.');
    const response = await fetch(new URL('bundle.json', base));
    if (!response.ok) throw new Error('Dots resources are missing.');
    bundle = await response.json(); storageKey = 'dots-studio:' + bundle.resourceRevision;
    const runtime = await import(/* @vite-ignore */ new URL('orbit-characters.mjs', base).href);
    engine = await runtime.default({ locateFile: path => new URL(path, base).href });
    appearance = engine.presetAppearance('blue_beret');
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey));
      if (saved && !engine.validateAppearance(decode(saved.state))) { appearance = decode(saved.state); name = saved.name || name; presetId = saved.presetId || ''; signatureAvailable = saved.signatureAvailable !== false; }
    } catch { /* A malformed local save falls back to the original blue character. */ }
    $('#native-reduced').checked = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const presets = engine.presets(), heroPresets = engine.hereCharacters(), heroes = new Set(heroPresets.map(p => p.id));
    const signatures = signatureActions(heroPresets);
    actions.push(...signatures); $('#native-signatures').innerHTML = signatures.map(actionButton).join('');
    // The eight outfit previews cover every signature, so the current-look shortcut is omitted.
    tour = actions.filter(action => action.id !== 'signature');
    for (const preset of presets) $('#native-preset').add(new Option(preset.title, preset.id));
    $('#native-preset').value = presetId;
    catalog = Array.from({ length: 5 }, (_, category) => engine.catalog(category));
    for (const [category, label] of ['Body shape', 'Body color', 'Eyes', 'Glasses', 'Accessory'].entries()) {
      const field = document.createElement('label'); field.className = 'field-label'; field.htmlFor = `native-category-${category}`; field.textContent = label;
      const select = document.createElement('select'); select.id = field.htmlFor; select.className = 'full-select';
      if (category === 4) select.add(new Option('None', ''));
      for (const item of catalog[category]) select.add(new Option(item.title, item.id));
      select.addEventListener('change', () => {
        playAction('idle');
        if (category === 4) for (const item of catalog[4]) if (character.isSelected(4, item.id)) character.select(4, item.id);
        if (select.value && !character.select(category, select.value)) toast('This combination is unavailable in the original renderer.');
        signatureAvailable = false; presetId = ''; $('#native-preset').selectedIndex = -1; syncName(); requestSave();
      });
      $('#native-catalog').append(field, select);
    }
    rebuild(true); playAction('idle'); syncAppearance();
    syncName(); $('#native-version').textContent = bundle.sdkVersion;
    $('#native-save').textContent = 'Appearance saves on this device';
    document.querySelectorAll('button, select, input').forEach(control => {
      if (!control.closest('.camera-controls, #speech button')) control.disabled = false;
    });
    syncAppearance();
    syncIdleControls();
    $('#conversation-link').addEventListener('click', event => {
      if (!savePending) return;
      // Orbit applies changes on its next frame. Commit before leaving this page.
      event.preventDefault();
      if (previewLook) playAction('idle');
      openAfterSave = true;
      saveAfter = 0;
    });
    $('#character-name').addEventListener('change', event => {
      name = event.target.value.trim() || name;
      syncName();
      requestSave();
    });
    $('#native-preset').addEventListener('change', event => {
      playAction('idle');
      presetId = event.target.value; appearance = engine.presetAppearance(presetId);
      const error = character.restore(appearance); if (error) { toast(error); return; }
      name = presets.find(p => p.id === event.target.value).title; signatureAvailable = heroes.has(event.target.value);
      syncName(); requestSave(); syncIdleControls();
    });
    document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => playAction(button.dataset.action)));
    $('#native-depth').addEventListener('input', event => { if (!idleEligible()) playAction('idle'); character.setDepth(Number(event.target.value)); signatureAvailable = false; presetId = ''; $('#native-preset').selectedIndex = -1; requestSave(); });
    $('#native-quality').addEventListener('change', event => { quality = Number(event.target.value); character.setQuality(quality); resize(); });
    $('#native-reduced').addEventListener('change', event => { character.setReducedMotion(event.target.checked); idleMovements.reset(); syncIdleControls(); });
    $('#native-auto').addEventListener('change', () => { idleMovements.reset(); syncIdleControls(); });
    $('#native-interval').addEventListener('input', event => {
      const interval = Number(event.target.value); idleMovements.reset(interval);
      $('#native-interval-label').textContent = `${Math.round(interval * 0.75)}–${Math.round(interval * 1.25)} s`; syncIdleControls();
    });
    $('#native-next').addEventListener('click', () => playAction(idleMovements.next(signatureAvailable)));
    $('#native-tour').addEventListener('click', () => { if (tourIndex >= 0) { stopTour(); playAction('idle'); } else { tourIndex = 0; stepTour(performance.now()); } });
    $('#native-viewport').addEventListener('pointermove', event => {
      const rect = $('#original-character').getBoundingClientRect();
      pointerTarget = {
        x: (event.clientX - rect.left) / rect.width,
        y: (event.clientY - rect.top) / rect.height,
      };
    });
    $('#native-viewport').addEventListener('pointerleave', () => {
      pointerTarget = null;
      idleMovements.reset();
    });
    $('#native-export').addEventListener('click', () => {
      const fur = Object.fromEntries(coatControls.map(([key], i) => [key, coatSliders[i].valueAsNumber]));
      const data = JSON.stringify({ version: 3, fur, renderer: 'original-dots', resourceRevision: bundle.resourceRevision, name, presetId, signatureAvailable, state: encode(character.state()) }, null, 2);
      const url = URL.createObjectURL(new Blob([data], { type: 'application/json' }));
      const link = document.createElement('a'); link.href = url; link.download = 'original-dot-look.json'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    $('#native-import').addEventListener('click', () => $('#native-file').click());
    $('#native-file').addEventListener('change', async event => {
      const file = event.target.files[0]; if (!file) return;
      try {
        if (file.size > 100000) throw new Error('Choose a small original dots appearance file.');
        const value = JSON.parse(await file.text());
        if (value.version !== 3 || value.renderer !== 'original-dots' || value.resourceRevision !== bundle.resourceRevision) throw new Error('This look needs its matching original renderer bundle.');
        const state = decode(value.state), error = engine.validateAppearance(state); if (error) throw new Error(error);
        playAction('idle');
        const restoreError = character.restore(state); if (restoreError) throw new Error(restoreError);
        name = String(value.name || 'Custom dot').slice(0, 24); presetId = presets.some(p => p.id === value.presetId) ? value.presetId : ''; $('#native-preset').value = presetId; signatureAvailable = value.signatureAvailable === true;
        restoreCoat(value.fur);
        syncName(); requestSave(); toast('Original look imported.');
      } catch (error) { toast(error.message); } event.target.value = '';
    });
    new ResizeObserver(resize).observe($('#native-viewport'));
    document.addEventListener('visibilitychange', () => {
      character?.setActive(!document.hidden);
      if (!document.hidden) {
        lastTick = performance.now(); idleMovements.reset(); pointerTarget = null;
        if (activeAction) playAction(activeAction.definition.id, false);
        else nextTourAt = performance.now() + 6000;
      }
    });
    requestAnimationFrame(frame);
  } catch (error) { $('#native-loading').textContent = error.message; $('#native-save').textContent = 'Original renderer unavailable'; console.error(error); }
}
start();
