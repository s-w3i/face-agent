# Local Face Agent harness for Kuro

**Proposed design for RoboCup@Home.** One local assistant handles both everyday conversation and robot requests. It decides what each turn means while an independent executor continues the current task. The operator never switches modes.

**Implemented now** — The local conversation harness shares the warmed Studio models. Studio edits the character and previews settings. The separate conversation page handles listening, dialogue, gaze, animation and spoken replies. Mission execution, ROS 2 adapters and independent stop handling remain planned work. Neither interface can dispatch robot actions.

## Run a conversation

1. From `/home/usern/face`, run `./run.sh`. Open [Studio](http://127.0.0.1:5173/) and set a short spoken name, appearance, microphone, camera, voice and animation. Wait for the appearance to save. Stop any device preview in other tabs.
2. Select **Conversation** or open the [character display](http://127.0.0.1:5173/conversation.html) in the same browser profile and origin. Voice starts automatically through the robot’s local audio output. The page reuses local llama.cpp on port 8080 or launches `./run-llm.sh` when needed. Set `LLM_PORT` on both scripts to use another port.
3. Say “Hi” followed by the displayed name. To ask a question right away, say “Hi Felipe, what is the capital of Japan?” using your saved name. The character greets you and answers. Continue after it finishes speaking. Say “Goodbye” to end immediately after the farewell.
4. Go back to Studio to edit the character. Hiding or leaving the conversation page releases the input streams. Returning starts a fresh sleeping session.

### On-demand camera questions

OpenCV tracks gaze locally while the character is awake. After the wake and farewell checks, `LocalBrain.choose_source` in `scripts/dialogue.py` sends the final transcript, recent dialogue and the previous answer's source to Qwen. The request contains only text. Qwen chooses one token through llama.cpp's local `/completion` endpoint. This lets the same “How about now?” refer to a new object after a visual question or stay in a conversation about arithmetic.

- `talk` answers from text alone. A timeout or invalid decision also takes this path.
- `look` requests one fresh picture with a long edge up to 512 pixels.
- `read` requests one fresh picture with a long edge up to 640 pixels for small details.

The model can misinterpret a request. To disable image analysis, start the local model with `FACE_VISION=off`. This leaves local gaze tracking available.

During **Looking…**, the next unmirrored image from that session is resized and encoded in memory. The agent sends a single JPEG to local llama.cpp with the question. It sends no video. The session retains up to five exchanges and their source labels. Sleep clears that history. The application never writes images to disk or includes old photos in future requests. If no frame arrives within three seconds, the agent reports a camera problem and keeps conversing.

The first connection checks llama.cpp vision support and warms the projector with a blank image. The launcher defaults to GPU projection when the companion file is installed. Set `FACE_VISION=cpu` to offload the projector, or `FACE_VISION=off` to disable it. An already running external server must have its own projector enabled. See the [benchmark](benchmarks/vision.md).

### Conversation controls

Open the menu at the top left to see the current mode, Qwen, Whisper, Silero VAD and Kokoro status, and the available devices. Selecting a microphone restarts capture while keeping conversation history. A camera change takes effect immediately while awake or at the next wake. A speaker change applies to the next reply. These choices are saved for this browser profile. The camera and microphone preferences are shared with Studio. Speaker selection affects the conversation page only.

Choose **Restart face agent** and confirm to end the session, restart the local server, warm the speech models and reconnect in sleep mode. The server stops and relaunches the Qwen process it owns. An independently started llama.cpp server stays running. Saved device choices and appearance are preserved. If the server is already down, start it with `./run.sh`.

### Subtitle behavior for every mode

The shared speech player in `src/voice.js` controls subtitles in both Studio and the character display. Use this player for every spoken prompt, status report, task confirmation and conversation turn. Each live transcript replaces the top caption as speech continues. Earlier words may be corrected. Keep that caption while preparing a reply, then clear it on the first audio start. Unanswered input clears after 4.5 seconds.

Conversation uses `scripts/speaker.py` and `paplay` on Linux. It sends the display sentence boundaries and volume measurements from the speech audio to drive captions and animation. Studio preview uses browser audio. Both paths use Kokoro, which renders a separate buffer for each sentence and prepares the next sentence during playback. Show only the sentence currently playing at bottom center. Clear it at the end of the buffer, on cancellation or on a playback error. Acknowledge the complete utterance only after its last sentence ends. The conversation timeout is separate from these display rules.

### Conversation behavior

| State | Display and input |
|---|---|
| Sleeping | Closed eyes and sleep marks. The microphone is active for local wake detection. Camera off. Wake detection stays local. No speech captions or interim transcripts are sent to the display while sleeping. |
| Thinking | Wake or a new question selects the thinking activity while the answer and speech are prepared. |
| Speaking | Kokoro audio drives the saved speaking animation and the shared subtitles. |
| Listening | Needs input animation and camera gaze when available. Whisper refreshes a provisional caption about every 512 ms when the decoder is available. Only the final transcript enters the dialogue history or triggers an answer. The five-second window starts on playback acknowledgment. Speech detected before the deadline can finish and transcribe afterward. |
| Ending | After the farewell finishes, or after five seconds without a reply, clear session history, release the camera and sleep. |

The interaction manager in `scripts/conversation.py` accepts turn-tagged events, rejects stale results and tracks playback acknowledgments. This first version takes turns. It drops microphone audio during preparation and playback to prevent self-triggering. It does not support spoken interruptions yet. The character name is a Whisper recognition hint. Wake matching uses complete words and ignores case and punctuation. This currently uses Silero and Whisper instead of a dedicated wake detector.

### Handling misheard words

While awake, Whisper gets the character name and up to 12 topic words from the last two exchanges. Each utterance keeps the same hints for live captions and the final transcription. Only the character name remains when the robot sleeps.

The brain in `scripts/dialogue.py` handles explicit farewells locally. For other requests it sends Qwen up to five recent exchanges within a 2,000-byte history budget. An explicit topic switch such as “New topic” skips that context for the current reply. The conversation stays in memory and clears on sleep or disconnect.

`scripts/speech_context.py` uses Kokoro’s local English pronunciation dictionary to compare one- and two-word phrases with the last exchange. For example, after a choice between hot tea and iced tea, “eyes tea” can suggest “iced tea”. Qwen receives both readings in one request. It can answer a clear question or confirm a likely choice. The original Whisper text remains in the caption and history. A suggestion cannot trigger a farewell. Unknown words, accents and noisy recordings can still lead to mistakes.

### Test speech in Studio

Run `./run.sh` and open http://127.0.0.1:5173. At startup Studio warms Kokoro (Heart and Nova), Faster-Whisper base.en and Silero VAD in parallel. The header reports readiness after each model completes inference. Warm-up uses in-memory data, plays no sound and opens no capture devices. **Speak** becomes available when Kokoro is ready. **Start mic** requires both recognition models and an available input. If a model fails, check the terminal and restart Studio after resolving the error.

Studio lists Linux audio inputs with `pactl`, defaults to the system microphone and remembers manual selection in the browser. Click **Start mic** to capture with `parec`. Pause for about a second to finish a phrase. **Stop mic** finishes the last phrase and releases the input. Switching inputs while listening finishes the current phrase before restarting.

Faster-Whisper uses `models/whisper/base.en` on CUDA with INT8_FLOAT16. If GPU loading or warm-up fails, Studio retries on CPU with INT8. The Whisper badge shows the active device. Silero voice detection stays on CPU. Audio stays in memory. Studio preview transcripts do not enter the conversation harness. To restore missing model files while online, run `.venv/bin/hf download Systran/faster-whisper-base.en config.json tokenizer.json vocabulary.txt model.bin --local-dir models/whisper/base.en`.

## Five components

| Component | Responsibility |
|---|---|
| Interaction manager | Accept typed input or run wake detection, voice activity detection and local Whisper. Coordinate Kokoro, subtitles, Dots and gaze. |
| Brain | Route each turn, answer general questions with a local language model, resolve references and expand validated goals into task graphs. |
| Mission executor | Own the queue and run steps asynchronously. Check evidence, enforce resource limits, handle corrections and recover from failures. |
| Skills | Wrap local functions and persistent ROS 2 clients behind typed requests and results. Simulated skills use the same interface. |
| Shared state | Keep current observations and task progress in memory. Journal missions and attempts in SQLite. Store preferences only with consent. |

## Example interaction

| Operator | What happens |
|---|---|
| “Go to the kitchen.” | Validate the waypoint and send one navigation goal. Acknowledge when accepted. |
| “Tell me a joke.” | Answer through Kokoro while navigation continues. |
| “Where are you going?” | Read the active goal and say “I’m heading to the kitchen.” |
| “Actually, go to the bedroom.” | Freeze pending steps, cancel navigation and wait for confirmed motion cessation. Validate the revised goal before sending it. |
| “Stop.” | Interrupt speech, freeze dispatch and request cancellation immediately. Confirm the stop only after controller verification. |

## Deployment assumptions

Assume a head computer and an x86 base computer until hardware is confirmed. Run the Face Agent as a persistent service on the base x86 computer. Its mission executor owns the task queue, action IDs, robot resource reservations, deadlines and outcome records. Build the planner as a library of parameterized task graphs. Retire competing dispatch paths when switching to the new executor. Exactly one process dispatches mission actions.

The head owns microphone capture, wake detection, playback, subtitles, Dots and gaze. Keep Studio as an editor and use a runtime display client for matches. A page reload reconnects to the current mission snapshot. It cannot start the mission again.

Use the onboard LAN for all traffic. Install model files, voice packs, maps, names and object lists before competition. Use local Whisper, a local language model, local perception and Kokoro. Test cold startup with the internet disconnected and caches empty outside the workspace. Verify that both vision pipelines operate offline.

## Low-latency command path

Keep MCP out of the competition runtime. Start the command router, task library, local inference workers and ROS 2 clients once. The router and executor communicate through typed in-process events. Discovery, model loading and warm-up happen before the run. Refresh availability in the background and check liveness again at dispatch.

~~~mermaid
flowchart TD
    H[Microphone] --> W[Local speech recognition]
    W --> D[Command router]
    D -->|Conversation| T[Local dialogue model]
    T --> F[Display and speech events]
    D -->|Known grammar| V[Validate goal and references]
    D -->|Unfamiliar phrasing| L[Local model produces structured goals]
    L --> V
    D -->|Question about progress| S[Mission and world state]
    V -->|Ambiguous| Q[Ask one clarification]
    Q --> W
    V -->|Valid| P[Expand task graph]
    P --> E[Mission executor]
    E <--> S
    E <--> R[Persistent ROS 2 clients]
    R <--> B[Navigation, perception and manipulation]
    E --> F
    S --> F
    H --> C[Independent stop detector]
    C -->|Freeze dispatch and cancel| E
~~~

### Four routes for each turn

1. **Stop** bypasses normal queues, speech generation and model inference.
2. **Mission management** reads progress, answers pending clarifications, cancels or revises a task. Match corrections to a specific mission before changing it.
3. **Task request** proposes a goal. Validate it before scheduling. Queue an additional request separately and tell the operator when it will run. If replacement versus addition is unclear, ask.
4. **Conversation** produces speech and expression events only. A question about ability such as “Do you know how to get to the kitchen?” must not trigger navigation. Ask when intent is uncertain.

Keep clarification context across turns. If the robot asks “Which cup?” and the operator asks a general question, answer it and keep the pending goal. Bind “the red one” only to a matching unexpired question and operator. Recheck references before dispatch.

### Routing examples

| Operator input | Path | Language model calls |
|---|---|---|
| Tell me a joke | Local dialogue with recent conversation context | 1 planned |
| Stop | Priority cancellation handler with a dedicated callback path | 0 |
| Where are you going? | Read the active goal and latest verified progress | 0 |
| Go to the kitchen | Match intent and a unique saved waypoint | 0 |
| Bring me the red cup from the kitchen | Fill a known fetch-and-deliver graph when every reference resolves | 0 |
| Unfamiliar multi-part instruction | One constrained parse into goals, order and dependencies | 1 planned |
| Ambiguous target or unsupported constraint | Clarify, then validate again | As needed |

Require a complete match for the direct path. Preserve negation, corrections, qualifiers, conjunctions and recipient bindings. For example, “Don't go to the kitchen” must never dispatch a kitchen goal. Discard late inference after cancellation or a newer command revision. Only finalized validated commands can start motion. Stop detection can preempt any state.

### Independent state and interruption

| State | Owner | Examples |
|---|---|---|
| Dialogue | Interaction manager | Listening, waiting for clarification, speaking |
| Mission | Executor | Queued, running, waiting, cancelling, blocked, finished |
| Physical | Controllers and sensors | Moving, stationary, holding an object, unknown |
| Expression | Head display | Idle, speaking, searching, sleeping |

A new turn can interrupt playback and discard stale dialogue output without cancelling motion. Track turn IDs separately from mission revisions. Prioritize stop and fault notices over clarifications, progress announcements and casual replies. Drop obsolete queued speech. Sleeping the display leaves the mission and stop listener active.

Each shared fact has a producer, timestamp and freshness limit. Dialogue can read verified facts but cannot overwrite controller observations. Keep recent chat scoped to the session. Run inference, vision and audio in separate workers. Under load, delay casual replies or reduce display work before starving control callbacks.

### Execution and transport

- Use persistent ROS 2 action clients for navigation, following, grasping and other long-running tasks. Goal acceptance, feedback, cancellation and terminal results are distinct events. [ROS 2 actions design](https://design.ros2.org/articles/actions.html)
- Use subscriptions for pose, detections, gripper state and component health. Cache small timestamped observations. Keep images and point clouds near perception workers.
- Use local lookups for the arena vocabulary and named poses. Reserve services for short bounded requests. Expose missing robot operations as typed action servers around their underlying implementations.
- On acceptance, publish the executing state immediately. Dispatch the next eligible step from verified feedback or completion events. Run speech in parallel unless the task explicitly requires speech to finish first. Use a deterministic recovery branch for expected failures. Return to language reasoning only for a new ambiguity or an unsupported plan.
- Keep stop handling independent of inference, playback and blocked callbacks. The physical emergency stop and controller safety systems remain independent of the harness. Only controller evidence establishes that motion ended.

### Measure before selecting hardware or models

The older chat loop measured model and tool time together. The redesign logs speech end, transcript ready, route chosen, model start/end if used, goal validated, goal sent, accepted/rejected, first feedback, first audible response and terminal result. Use monotonic intervals within each process and synchronized traces across machines.

Provisional warm p95 targets for known commands are under 50 ms from final transcript to dispatch and under 250 ms from final transcript to acceptance on a healthy onboard network. These are engineering goals. Record cold starts, ASR delay, inference, physical duration and cancellation latency separately. Compare the same recorded commands and simulated outcomes across the old loop, direct ROS with model routing, and direct ROS with grammar routing. Count wrong actions, missed constraints and clarification rate alongside latency.

## Smallest useful interface

- **Input event** carries event ID, turn ID, source, session, timestamp, transcript or typed text and optional speaker reference. Ignore duplicate event IDs.
- **Goal** carries command ID, intent, entities, source, destination, recipient, constraints and unresolved references. Keep the original instruction for review. Validate the output against a closed schema. A model may ask a question or propose a goal. It has no credentials for robot actuators.
- **Plan** contains ordered steps, dependencies, required resources, preconditions, expected evidence and recovery options. Store the plan version with each step. Begin with sequential execution. Track multiple independent commands separately.
- **Action request** carries mission ID, step ID, attempt ID, skill, validated arguments, observation references, deadline and resource lease. Persist the request before dispatch. Resending the same attempt ID must return the original execution status. A new attempt requires a known outcome and fresh validation.
- **Action event** carries attempt ID, sequence number, state, observation IDs, reason and timestamps. Accept only increasing sequences for the active attempt. Archive late results separately.
- **Observation** carries an entity ID, producing sensor, capture time, frame, pose, uncertainty and expiry. Keep remembered locations separate from current motion targets. Synchronize robot clocks and reject stale transforms.
- **Display event** carries turn ID, optional mission ID and revision, interaction state, subtitle and optional speech ID. The head acknowledges actual playback completion or interruption. Match acknowledgments by speech ID.

## Execution rules

1. Resolve names against the current arena map and object list. Bind “me” to the original operator or a confirmed delivery point. Camera gaze alone cannot establish who issued the command.
2. Verify the entire requested capability chain before committing. Ask a targeted question for missing information. Reject unsupported actions explicitly.
3. Reserve the base, arm, lift, gripper and sensors as needed. Require verified stow or a validated carry pose for base motion. Block conflicting arm and base commands.
4. Call a skill once. Monitor progress, cancellation and deadlines without waiting for a language-model response.
5. Check task-specific evidence. On completion update the world state and dispatch the next eligible step. On a recoverable perception failure, retry with another view within a fixed budget. Never blindly retry motion.
6. On stop, freeze dispatch immediately, cancel active goals and wait for each affected controller. On timeout, lost connection or restart, mark uncertain actions UNKNOWN, retain locks and query the original goal IDs. If status cannot be reconciled, block further motion. Backend watchdogs must enforce loss-of-control behavior locally.
7. Record partial outcomes. Speak only confirmed facts. Use fixed wording for time-critical status and cancellation.

## Example mission

“Bring me the red cup from the kitchen.”

| Step | Required result | On failure |
|---|---|---|
| Resolve request | Kitchen waypoint, red cup description and recipient bound | Ask which source or recipient |
| Navigate | Localized pose and confirmed arrival | Inspect navigation result before replanning |
| Observe | Fresh localized red cup observation | Change viewpoint once or clarify ambiguous matches |
| Approach | Reachable target and arrival within tolerance | Refresh expired target |
| Pick | Wrist-camera match and verified object held | Inspect gripper and scene before retry |
| Return | Valid carry pose, confirmed arrival and recipient | Re-identify recipient or wait |
| Handover | Recipient ready and transfer confirmed | Keep holding if transfer is uncertain |

Resolve room names locally and send navigation goals to Nav2. Validate ROS action types and cancellation behavior at startup. Implement a persistent attempt ledger in the skill adapters for reconciliation across restarts. Treat handover and grasp verification as capabilities to confirm. A gripper-open command alone cannot prove receipt.

## Competition profile

Select the event profile against the applicable published rules before a match. Store start conditions, instruction point, time limits, command count, return conditions and operator procedures in the profile. For the first GPSR simulation, take three commands one at a time and return to the operator after each. Keep the arena vocabulary editable without retraining the model.

## First implementation and acceptance tests

1. Build a typed conversation loop with a grammar router, scripted replies, a fake clock, simulated skills and a SQLite event log. Replay the example interaction with physical dispatch disabled.
2. Add the local model for dialogue and constrained parsing. Test recorded speech, then live input and playback. Check interruptions during active tasks.
3. Connect persistent ROS 2 adapters in simulation. Optionally use turtlesim to visualize navigation through a waypoint controller. Keep the harness independent of the simulator.
4. Verify each real skill and its cancellation behavior under supervision before running a complete mission.

| Test | Observable pass condition |
|---|---|
| Chat during navigation | Reply plays while the same navigation attempt remains active |
| Status question | Answer matches executor state without a new robot goal |
| Side question during clarification | Pending goal survives and only the matching answer fills it |
| Destination correction | Old motion ends before replacement dispatch. A late reply cannot restore the old destination. |
| Negated command or capability question | No motion request |
| Three paraphrases of one command | Same validated goal and constraints |
| Ambiguous recipient | One clarification question before dispatch |
| Expired target after navigation | New observation before approach |
| Stop during motion or speech | Pending steps frozen, playback interrupted, cancellation evidence recorded |
| Network loss after pickup | No duplicate grasp, unknown status reconciled |
| Crash between dispatch and acknowledgment | Recover original attempt or stay blocked |
| Late completion from a cancelled attempt | No change to the new mission |
| Three consecutive GPSR commands | Correct returns, individual results and no leaked recipient bindings |
| No internet from cold start | All local components start and complete the simulated run |

Record command understanding, per-step evidence, end-to-end completion, stop-to-controller acknowledgment time, speech latency, and peak memory during concurrent vision and dialogue. Require zero duplicate motion dispatches and zero unsupported success claims in fault-injection runs.
