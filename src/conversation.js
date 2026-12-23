import './conversation.css';
import { agentControls } from './agent-controls.js';
import { attachVoiceMotion, speakingPose } from './speaking.js';
import { createVoice } from './voice.js';
import { bodyFollow, gazePosition } from './tracking.js';
import { ORIGINAL_ACTIONS } from './native-actions.js';

const $ = id => document.getElementById(id);
const canvas = $('face');
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const activities = Object.fromEntries(ORIGINAL_ACTIONS.map(a => [a.id, a.activity]));
const activityFor = { sleeping: 'sleeping', listening: 'needs-input', thinking: 'thinking',
  preparing: 'thinking', speaking: 'idle', error: 'error' };
function saved(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function setting(key) {
  const value = saved('dots-studio:' + key);
  return value === null || !Number.isFinite(+value) ? 1 : +value / 100;
}
let person = 'Felipe', character, motion, activity, serial = 0n;
let preferences;
try { preferences = JSON.parse(saved('dots-kokoro')); } catch { /* Use defaults. */ }
const voice = preferences?.voice === 'af_nova' ? 'af_nova' : 'af_heart';
const speed = Math.max(.5, Math.min(2, Number(preferences?.speed) || 1));
const style = preferences?.animation || 'natural';
const intensity = setting('speech-intensity');
const bodyStrength = setting('body-follow');
const eyeRange = setting('eye-range');
const follow = bodyFollow();
const devices = async path => {
  const response = await fetch('/' + path);
  if (!response.ok) throw new Error('Cannot reach the local speech server.');
  return response.json();
};

let camera, target, acquired, cameraVersion = 0;
function closeCamera(status = 'standby') {
  controls.camera(status);
  cameraVersion++;
  camera?.close();
  camera = target = null;
}
async function openCamera() {
  const version = ++cameraVersion;
  controls.camera('warming');
  try {
    const list = await devices('cameras');
    if (cameraVersion !== version) return;
    if (!list.length) return closeCamera('unavailable');
    const selected = list.find(c => c.id === controls.preferred.camera) || list[0];
    camera = new EventSource('/gaze?' + new URLSearchParams({ camera: selected.id, session }));
    camera.onerror = () => { if (cameraVersion === version) closeCamera('unavailable'); };
    camera.onmessage = ({ data }) => {
      if (cameraVersion !== version) return;
      const packet = JSON.parse(data);
      if (packet.error) return closeCamera('unavailable');
      controls.camera(packet.detected ? 'tracking' : 'active');
      target = packet.detected ? packet : null;
      acquired = performance.now();
    };
  } catch { if (cameraVersion === version) closeCamera('unavailable'); }
}

function state(next) {
  const previous = document.body.dataset.state;
  document.body.dataset.state = next;
  controls.mode(next);
  if (next === 'sleeping' || next === 'error') closeCamera();
  else if (previous === 'sleeping') openCamera();
  const id = activities[activityFor[next]];
  if (!character || activity === id) return;
  if (activity === activities.idle) character.clearReadyGaze(performance.now() / 1000);
  const result = character.applyActivity({ command: 1, sequence: ++serial, episodeId: serial,
    episodeHighWater: 0n, activity: id, outcome: 0, entry: 0 });
  if (result !== 0) throw new Error('Could not start character animation.');
  activity = id;
}

function resize() {
  const size = canvas.getBoundingClientRect().width || 1;
  const pixels = Math.min(1280, Math.round(size * (devicePixelRatio || 1.5)));
  character.resize(pixels, pixels);
  character.setDisplayScale(pixels / size);
}

const output = createVoice($('heard'), $('said'));
let last = 0, level = 0, looking = false;
function frame(now) {
  requestAnimationFrame(frame);
  if (document.hidden) return;
  const dt = Math.min(.06, (now - last) / 1000);
  last = now;
  const face = target && now - acquired < 500 ? target : null;
  const eye = value => Math.max(0, Math.min(1, .5 + (gazePosition(value) - .5) * eyeRange));
  if (face && activity === activities.idle) character.setReadyGaze(eye(face.x), eye(face.y), now / 1000);
  else if (looking && activity === activities.idle) character.clearReadyGaze(now / 1000);
  looking = Boolean(face);
  const audio = output.playback();
  const strength = reduced ? .2 : 1;
  level += ((audio?.level || 0) - level) * (1 - Math.exp(-dt / .06));
  const pose = speakingPose(style, audio?.time || 0, level * strength, intensity);
  const body = follow(face, now, bodyStrength * strength, activity === activities.sleeping);
  const offset = face && activity !== activities.idle;
  motion.update({ ...pose, yaw: body.yaw, bend: pose.bend + body.bend, height: pose.height + body.height,
    pitch: pose.pitch + body.pitch, eyeX: offset ? eye(face.x) - .5 : 0, eyeY: offset ? eye(face.y) - .5 : 0 });
  character.render(now / 1000);
}

async function loadFace() {
  const base = new URL('/local-dots/', location.origin);
  const bundle = await devices('local-dots/bundle.json');
  const runtime = await import(/* @vite-ignore */ new URL('orbit-characters.mjs', base).href);
  const engine = await runtime.default({ locateFile: path => new URL(path, base).href });
  let appearance = engine.presetAppearance('blue_beret');
  try {
    const look = JSON.parse(saved('dots-studio:' + bundle.resourceRevision));
    if (look?.state) {
      const bytes = Uint8Array.from(atob(look.state), c => c.charCodeAt(0));
      if (!engine.validateAppearance(bytes)) {
        appearance = bytes;
        person = look.name || person;
      }
    }
  } catch { /* Use the same default as Studio. */ }
  canvas.setAttribute('aria-label', person);
  document.title = person + ' · Conversation';
  motion = attachVoiceMotion(canvas, new Float32Array(['length', 'density', 'thickness', 'detail'].map(k => setting('fur-' + k))));
  character = new engine.Character('#face', 512, 512, { activities: true });
  character.setQuality(2);
  character.setReducedMotion(reduced);
  const error = character.restore(appearance);
  if (error) throw new Error(error);
  resize();
  new ResizeObserver(resize).observe(canvas);
  state('sleeping');
  requestAnimationFrame(frame);
}

let stream, session, currentTurn, revision = 0;
const controls = agentControls(disconnect, async (id, choice) => {
  if (id === 'camera') {
    closeCamera();
    if (!['sleeping', 'error'].includes(document.body.dataset.state)) await openCamera();
  }
  if (id === 'mic') {
    if (!stream || stream.readyState !== EventSource.OPEN || !currentTurn) {
      disconnect();
      $('retry').hidden = true;
      connect().catch(fail);
      return;
    }
    const query = new URLSearchParams({ session, mic: choice });
    const response = await fetch('/agent-microphone?' + query, { method: 'POST' });
    if (!response.ok) throw new Error('Could not switch microphones. Check the connection.');
    output.clearInput();
  }
});
$('retry').onclick = () => location.reload();
function disconnect() {
  revision++;
  stream?.close();
  stream = null;
  currentTurn = null;
  closeCamera();
  output.stop();
  output.clearInput();
}
function fail(error) {
  disconnect();
  $('hint').textContent = error.message;
  $('retry').hidden = false;
  state('error');
}

async function speak(text, turn, version) {
  const valid = () => version === revision && turn === currentTurn;
  try {
    const completed = await output.speakLocal(session, turn, text, voice, speed,
      () => state('speaking'), controls.preferred.speaker);
    if (!completed || !valid()) return;
    const ack = await fetch('/played?' + new URLSearchParams({ session, turn }), { method: 'POST' });
    if (!ack.ok) throw new Error('Lost the conversation connection.');
  } catch (error) { if (valid()) fail(error); }
}

// A tab can outlive a deployment. Compare Vite's hashed entry points before
// taking the microphone back, including on a return from a hidden tab.
async function pageChanged() {
  const response = await fetch(location.href, { cache: 'reload' });
  if (!response.ok) throw new Error('Cannot load the conversation page.');
  const latest = new DOMParser().parseFromString(await response.text(), 'text/html');
  const entry = doc => Array.from(doc.querySelectorAll('script[type="module"][src^="/assets/"],link[rel="stylesheet"][href^="/assets/"]'),
    el => el.getAttribute('src') || el.getAttribute('href')).join('|');
  return entry(latest) !== entry(document);
}

async function connect() {
  if (controls.restarting()) return;
  const version = ++revision;
  state('sleeping');
  controls.mode('starting');
  $('hint').textContent = 'Getting ready…';
  const changed = await pageChanged();
  if (version !== revision) return;
  if (changed) return location.reload();
  while (version === revision) {
    const status = await devices('model-status');
    if (Object.values(status).includes('failed')) throw new Error('Speech model unavailable. Check Studio.');
    if (!Object.values(status).includes('warming')) break;
    await new Promise(resolve => setTimeout(resolve, 400));
  }
  if (version !== revision) return;
  const list = await devices('microphones');
  if (version !== revision) return;
  const mic = list.find(m => m.id === controls.preferred.mic) || list[0];
  if (!mic) throw new Error('Connect a microphone to start.');
  session = crypto.randomUUID();
  stream = new EventSource('/conversation-events?' + new URLSearchParams({ session, name: person, mic: mic.id }));
  stream.onerror = () => { if (version === revision) fail(new Error('Conversation disconnected.')); };
  stream.onmessage = ({data}) => {
    if (version !== revision) return;
    const event = JSON.parse(data);
    if (event.error) return fail(new Error(event.error));
    if (event.starting) {
      $('hint').textContent = event.starting;
      return;
    }
    if (document.body.dataset.state === 'listening') {
      if (event.partial) output.hear(event.partial);
      if ('heard' in event) output.hear(event.heard);
    }
    if (!event.state) return;
    currentTurn = event.turn;
    state(event.state);
    if (event.visual) controls.mode('looking');
    if (event.state === 'sleeping') {
      output.stop();
      output.clearInput();
      $('hint').textContent = 'Say “Hi ' + person + '” to wake me';
    } else {
      if (event.state === 'thinking') output.holdInput();
      $('hint').textContent = event.visual ? 'Looking…' : event.state === 'listening' ? 'Listening…' : '';
    }
    if (event.say) speak(event.say, event.turn, version);
  };
}

async function start() {
  await loadFace();
  window.addEventListener('pagehide', disconnect);
  window.addEventListener('pageshow', e => { if (e.persisted) location.reload(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) disconnect();
    else if (document.body.dataset.state !== 'error') connect().catch(fail);
  });
  if (!document.hidden) await connect();
}
start().catch(fail);
