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
