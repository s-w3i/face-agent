// Shared by every character display. The audio source owns the caption lifetime.
const segmenter = new Intl.Segmenter('en', { granularity: 'sentence' });

export function sentences(text) {
  const result = [];
  for (const { segment } of segmenter.segment(text)) {
    const part = segment.trim();
    if (!part) continue;
    if (/\b(?:Dr|Mrs|Mr|Ms|Prof|St|Sr|Jr|e\.g|i\.e)\.$/i.test(result.at(-1) || '')) {
      result[result.length - 1] += ' ' + part;
    } else result.push(part);
  }
  return result;
}

async function synthesize(context, text, voice, speed, signal) {
  const response = await fetch('/speech', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, voice, speed }), signal,
  });
  if (!response.ok) throw new Error('Kokoro could not speak. Check the Studio terminal.');
  return context.decodeAudioData(await response.arrayBuffer());
}

export function createVoice(heard, said, transcript = null) {
  let timer, request, playing;

  function clearInput() {
    clearTimeout(timer);
    heard.textContent = '';
    if (transcript) transcript.value = '';
  }

  function hear(text) {
    if (request?.started) return;
    clearTimeout(timer);
    if (heard.textContent !== text) heard.textContent = text;
    heard.scrollTop = heard.scrollHeight;
    if (transcript) {
      transcript.value = text;
      transcript.scrollTop = transcript.scrollHeight;
    }
    // Unanswered speech (e.g. a non-wake phrase) should also disappear.
    timer = setTimeout(clearInput, 4500);
  }

  function stop() {
    request?.abort();
    request = null;
    playing?.source?.stop();
    playing?.source?.disconnect();
    playing = null;
    said.textContent = '';
  }

  async function speakLocal(session, turn, text, voice, speed, onStart, speaker) {
    stop();
    const job = request = new AbortController();
    const parts = sentences(text);
    try {
      const response = await fetch('/agent-speech', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session, turn, parts, voice, speed, speaker }), signal: job.signal,
      });
      if (!response.ok) throw new Error('Could not start the local speaker.');
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = '';
      while (!job.signal.aborted) {
        const { value, done } = await reader.read();
        if (job.signal.aborted) return false;
        if (done) throw new Error('Speaker disconnected.');
        const lines = (pending + value).split('\n');
        pending = lines.pop();
        for (const line of lines) {
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          if (event.done) return true;
          if ('ended' in event) {
            playing = null;
            said.textContent = '';
          } else if ('index' in event) {
            playing = { levels: event.levels, fps: event.fps, startedAt: performance.now() };
            if (!job.started) {
              job.started = true;
              clearInput();
              onStart();
            }
            said.textContent = parts[event.index];
          }
        }
      }
      return false;
    } catch (error) {
      if (job.signal.aborted) return false;
      throw error;
    } finally {
      if (request === job) {
        request = playing = null;
        said.textContent = '';
      }
    }
  }

  async function speak(context, text, voice, speed, onStart) {
    stop();
    const job = request = new AbortController();
    const parts = sentences(text);
    const load = part => synthesize(context, part, voice, speed, job.signal);
    try {
      if (!parts.length) throw new Error('No text to speak.');
      let buffer = await load(parts[0]);
      if (context.state !== 'running' && !job.signal.aborted) await context.resume();
      for (let i = 0; i < parts.length; i++) {
        if (job.signal.aborted) return false;
        const source = context.createBufferSource();
        source.buffer = buffer;
        source.connect(context.destination);
        const ended = new Promise(resolve => {
          source.onended = () => {
            if (playing?.source === source) {
              source.disconnect();
              playing = null;
              said.textContent = '';
            }
            resolve();
          };
        });
        playing = { source, context, samples: buffer.getChannelData(0), startedAt: context.currentTime };
        source.start(playing.startedAt);
        if (i === 0) {
          job.started = true;
          clearInput();
          onStart();
        }
        said.textContent = parts[i];
        // Prepare one sentence ahead. Only the last source completes the turn.
        const next = i + 1 < parts.length ? load(parts[i + 1]) : null;
        [buffer] = await Promise.all([next, ended]);
      }
      return !job.signal.aborted;
    } catch (error) {
      if (job.signal.aborted) return false;
      stop();
      throw error;
    } finally {
      if (request === job) request = null;
    }
  }

  return {
    hear, clearInput, holdInput: () => clearTimeout(timer), speak, speakLocal, stop,
    playback() {
      if (playing?.levels) {
        const time = (performance.now() - playing.startedAt) / 1000;
        return { time, level: playing.levels[Math.floor(time * playing.fps)] || 0 };
      }
      return playing?.context.state === 'running' ? samplePlayback(playing.context, playing) : null;
    },
  };
}

// Sample the same audio clock for the body animation.
function samplePlayback(context, active) {
  const clock = context.getOutputTimestamp?.().contextTime ?? context.currentTime;
  const time = Math.max(0, clock - active.startedAt);
  const samples = active.samples;
  const center = Math.round(time * context.sampleRate);
  const radius = Math.round(0.035 * context.sampleRate);
  const start = Math.max(0, center - radius);
  const end = Math.min(samples.length, center + radius);
  let energy = 0;
  for (let i = start; i < end; i++) energy += samples[i] ** 2;
  const rms = Math.sqrt(energy / Math.max(1, end - start));
  return { time, level: Math.tanh(Math.max(0, rms - 0.006) * 9) };
}
