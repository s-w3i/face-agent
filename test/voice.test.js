import test from 'node:test';
import assert from 'node:assert/strict';
import { setImmediate as tick } from 'node:timers/promises';
import { createVoice, sentences } from '../src/voice.js';

function fixture(t) {
  const heard = {}, said = {}, transcript = {}, sources = [];
  const output = createVoice(heard, said, transcript);
  t.mock.method(globalThis, 'fetch', async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(0) }));
  const context = {
    state: 'running', currentTime: 0, destination: {},
    decodeAudioData: async () => ({ getChannelData: () => new Float32Array(1) }),
    createBufferSource: () => ({
      connect() {}, disconnect() {},
      start() { sources.push(this); },
      stop() { queueMicrotask(() => this.onended()); },
    }),
  };
  const speak = text => output.speak(context, text, 'af_heart', 1, () => {});
  return { output, speak, heard, said, transcript, sources };
}

test('sentence breaks preserve common abbreviations and decimal numbers', () => {
  assert.deepEqual(sentences('Hi! Dr. Lee is here. Is it 3.14?'), ['Hi!', 'Dr. Lee is here.', 'Is it 3.14?']);
});

test('audio boundaries control both captions and the final acknowledgment', async t => {
  const { output, speak, heard, said, transcript, sources } = fixture(t);
  output.hear('Hello');
  const result = speak('Hi! How are you?');
  assert.equal(heard.textContent, 'Hello');
  await tick();
  assert.equal(heard.textContent, '');
  assert.equal(transcript.value, '');
  assert.equal(said.textContent, 'Hi!');
  assert.equal(sources.length, 1);
  output.hear('speaker echo');
  assert.equal(heard.textContent, '');
  sources[0].onended();
  assert.equal(said.textContent, '');
  await tick();
  assert.equal(said.textContent, 'How are you?');
  sources[1].onended();
  assert.equal(await result, true);
  assert.equal(said.textContent, '');
});

test('stopping a reply cancels the prepared sentence and clears its caption', async t => {
  const { output, speak, said, sources } = fixture(t);
  const result = speak('One. Two.');
  await tick();
  output.stop();
  assert.equal(said.textContent, '');
  assert.equal(await result, false);
  assert.equal(sources.length, 1);
});

test('unanswered input expires, while a pending reply holds it until playback', t => {
  const { output, heard } = fixture(t);
  t.mock.timers.enable({ apis: ['setTimeout'] });
  output.hear('One');
  t.mock.timers.tick(4500);
  assert.equal(heard.textContent, '');
  output.hear('Two');
  output.holdInput();
  t.mock.timers.tick(9000);
  assert.equal(heard.textContent, 'Two');
});

test('local speech needs no browser audio permission and follows sentence markers', async t => {
  const heard = {}, said = {};
  const output = createVoice(heard, said);
  const channel = new TransformStream();
  const writer = channel.writable.getWriter();
  const send = async packet => {
    await writer.write(new TextEncoder().encode(JSON.stringify(packet) + '\n'));
    await tick();
  };
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/agent-speech');
    assert.deepEqual(JSON.parse(options.body), {
      session: 'room', turn: 3, parts: ['Hi!', 'How are you?'], voice: 'af_heart', speed: 1,
    });
    return new Response(channel.readable);
  });
  output.hear('Hello');
  let starts = 0;
  const finished = output.speakLocal('room', 3, 'Hi! How are you?', 'af_heart', 1, () => starts++);
  assert.equal(heard.textContent, 'Hello');
  await send({ index: 0, levels: [0.75], fps: 1 });
  assert.equal(heard.textContent, '');
  assert.equal(said.textContent, 'Hi!');
  assert.equal(output.playback().level, 0.75);
  await send({ ended: 0 });
  assert.equal(said.textContent, '');
  await send({ index: 1, levels: [0.8], fps: 1 });
  assert.equal(said.textContent, 'How are you?');
  assert.equal(starts, 1);
  await send({ ended: 1 });
  await send({ done: true });
  await writer.close();
  assert.equal(await finished, true);
  assert.equal(output.playback(), null);
  assert.equal(said.textContent, '');
});
