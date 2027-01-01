// Simulated frame sequences for web/turn.js. Run: node --test tests/turn.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { createTurn, endsMidThought, echoScore } = require("../web/turn.js");

const FRAME = 32;
const SPEECH = { prob: 0.95, rms: 0.1 };
const SILENCE = { prob: 0.02, rms: 0.002 };
const ECHO = { prob: 0.9, rms: 0.01 };

class Call {
  constructor(overrides) {
    this.turn = createTurn(overrides);
    this.t = 0;
    this.log = [];
    this.turn.connect(0);
  }
  note(actions) { for (const action of actions) this.log.push({ t: this.t, ...action }); return actions; }
  feed(kind, ms) {
    for (let end = this.t + ms; this.t < end;) { this.t += FRAME; this.note(this.turn.frame(this.t, kind)); }
  }
  hear(text) { this.note(this.turn.transcript(this.t, this.all("transcribe").at(-1).id, text)); }
  all(type) { return this.log.filter((action) => action.type === type); }
  say(text, ms = 1000) { this.feed(SPEECH, ms); this.feed(SILENCE, 860); this.hear(text); this.feed(SILENCE, 500); }
  speakReply(text) { this.note(this.turn.playbackStarted(this.t, text)); }
  // Reaches the point where Saakh is part-way through a reply.
  toReply(text = "Do not accept this order as it is") {
    this.say("should I take it");
    this.speakReply(text);
    this.feed(SILENCE, 600);
  }
}

test("normal turn: speculative STT at 800 ms, commit after 1300 ms, then back to listening", () => {
  const call = new Call();
  call.feed(SILENCE, 320);
  const spokeAt = call.t;
  call.feed(SPEECH, 1000);
  const stoppedAt = call.t;
  assert.equal(call.turn.state, "user_speaking");
  call.feed(SILENCE, 1400);
  const [sent] = call.all("transcribe");
  assert.ok(sent.t - stoppedAt >= 800 && sent.t - stoppedAt < 800 + 2 * FRAME);
  assert.ok(Math.abs(sent.from - (spokeAt - 300)) <= FRAME, "pre-roll covers the first word");
  assert.equal(call.turn.state, "finalising");
  assert.equal(call.all("commit").length, 0, "waits for the transcript");
  call.hear("I sold ten plates.");
  assert.equal(call.turn.state, "thinking");
  assert.equal(call.all("commit")[0].text, "I sold ten plates.");
  call.speakReply("Good day.");
  assert.equal(call.turn.state, "saakh_speaking");
  call.note(call.turn.replyEnded(call.t));
  assert.equal(call.turn.state, "listening");
});

test("a 900 ms pause never ends the turn, even with the transcript ready; 1300 ms of silence does", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 832);
  call.hear("I sold ten plates.");
  call.feed(SILENCE, 68);
  assert.equal(call.all("commit").length, 0);
  call.feed(SPEECH, 1000);
  assert.equal(call.turn.state, "user_speaking");
  const stoppedAt = call.t;
  call.feed(SILENCE, 860);
  call.hear("I sold ten plates and two teas.");
  while (!call.all("commit").length && call.t < stoppedAt + 3000) call.feed(SILENCE, FRAME);
  const [commit] = call.all("commit");
  assert.ok(commit.t - stoppedAt >= 1300 && commit.t - stoppedAt < 1300 + FRAME);
  assert.equal(commit.text, "I sold ten plates and two teas.");
});

test("echo is recognised against text that arrived after playback began", () => {
  const call = new Call();
  call.say("should I take it");
  call.speakReply("Better not take it.");
  const whole = "Better not take it. Ask the customer for an advance before you buy the rice";
  call.turn.replyGrew(whole);
  call.feed(SILENCE, 600);
  call.feed({ prob: 0.95, rms: 0.5 }, 800);
  call.feed(SILENCE, 860);
  call.hear("ask the customer for an advance before you buy the rice");
  call.feed(SILENCE, 500);
  assert.equal(call.all("drop_echo").length, 1);
  assert.equal(call.all("commit").length, 1);
});

test("a fast transcript still waits for the full end-of-speech silence", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  const stoppedAt = call.t;
  call.feed(SILENCE, 860);
  call.hear("I sold ten plates.");
  assert.equal(call.all("commit").length, 0);
  call.feed(SILENCE, 500);
  assert.ok(call.all("commit")[0].t - stoppedAt >= 1300);
});

test("user pauses then continues: the first request is discarded and the whole utterance is resent", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 900);
  const first = call.all("transcribe")[0];
  call.feed(SPEECH, 700);
  assert.equal(call.all("discard")[0].id, first.id);
  assert.deepEqual(call.turn.transcript(call.t, first.id, "stale"), []);
  call.feed(SILENCE, 1400);
  const second = call.all("transcribe")[1];
  assert.equal(second.from, first.from);
  call.hear("I sold ten plates and two teas.");
  assert.deepEqual(call.all("commit").map((c) => c.text), ["I sold ten plates and two teas."]);
});

test("a transcript that stops mid-thought extends the wait", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  const stoppedAt = call.t;
  call.feed(SILENCE, 860);
  call.hear("I can take the order but");
  call.feed(SILENCE, 600);
  assert.equal(call.all("commit").length, 0);
  call.feed(SILENCE, 700);
  assert.ok(call.all("commit")[0].t - stoppedAt >= 2000);
  assert.ok(endsMidThought("நான் எடுக்கலாம் ஆனால்"));
  assert.ok(endsMidThought("నేను తీసుకుంటాను కానీ"));
  assert.ok(!endsMidThought("should I take it?"));
});

test("barge-in stops playback, cancels the turn and keeps the pre-roll", () => {
  const call = new Call();
  call.toReply();
  const startedAt = call.t;
  call.feed(SPEECH, 400);
  const stop = call.all("stop_playback")[0];
  assert.ok(stop.t - startedAt >= 350 && stop.t - startedAt <= 350 + FRAME);
  assert.ok(stop.fadeMs < 100);
  assert.equal(call.all("cancel_turn").length, 1);
  call.feed(SPEECH, 600);
  call.feed(SILENCE, 900);
  assert.ok(Math.abs(call.all("transcribe").at(-1).from - (startedAt - 300)) <= FRAME);
  call.hear("wait, the wedding is on Friday");
  call.feed(SILENCE, 400);
  assert.equal(call.all("commit").at(-1).text, "wait, the wedding is on Friday");
});

test("a short first word before a pause is kept when the interruption is recognized", () => {
  const call = new Call();
  call.toReply();
  const startedAt = call.t;
  call.feed(SPEECH, 224);
  call.feed(SILENCE, 448);
  assert.equal(call.all("stop_playback").length, 0);
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 900);
  assert.ok(Math.abs(call.all("transcribe").at(-1).from - (startedAt - 300)) <= FRAME);
});

test("quiet gaps inside words do not delay an interruption", () => {
  const call = new Call();
  call.toReply();
  const startedAt = call.t;
  while (!call.all("stop_playback").length && call.t < startedAt + 2000) {
    call.feed(SPEECH, 192);
    call.feed({ prob: 0.97, rms: 0.004 }, 128);
  }
  assert.ok(call.all("stop_playback")[0].t - startedAt <= 350 + FRAME);
});

test("the interrupted state is visible for one frame", () => {
  const call = new Call();
  call.toReply();
  while (!call.all("stop_playback").length) call.feed(SPEECH, FRAME);
  assert.equal(call.turn.state, "interrupted");
  call.feed(SPEECH, FRAME);
  assert.equal(call.turn.state, "user_speaking");
});

test("an echo blip or a quiet echo does not interrupt", () => {
  const call = new Call();
  call.toReply();
  call.feed(SPEECH, 200);
  call.feed(SILENCE, 300);
  call.feed(ECHO, 2000);
  assert.equal(call.all("stop_playback").length, 0);
  assert.equal(call.turn.state, "saakh_speaking");
});

test("the threshold follows a loud echo learned at playback start, and stays interruptible", () => {
  const call = new Call();
  call.say("should I take it");
  call.speakReply("Do not accept this order as it is");
  const loudEcho = { prob: 0.9, rms: 0.02 };
  call.feed(loudEcho, 2000);
  assert.equal(call.all("stop_playback").length, 0);
  call.feed(SPEECH, 400);
  assert.equal(call.all("stop_playback").length, 1);
});

test("speaking through the guard period does not make the reply uninterruptible", () => {
  const call = new Call();
  call.say("should I take it");
  call.speakReply("Do not accept this order as it is");
  call.feed(SPEECH, 700);
  assert.equal(call.all("stop_playback").length, 1);
});

test("a transcript that repeats the reply is dropped; repeats raise the threshold and show one hint", () => {
  const call = new Call();
  const reply = "Do not accept this order as it is";
  for (let i = 0; i < 3; i += 1) {
    call.toReply(reply);
    const before = call.turn.threshold;
    call.feed({ prob: 0.95, rms: 0.5 }, 800);
    call.feed(SILENCE, 860);
    call.hear("accept this order as it is");
    call.feed(SILENCE, 500);
    assert.equal(call.all("drop_echo").length, i + 1);
    assert.equal(call.turn.state, "listening");
    assert.ok(call.turn.threshold > before || i === 2);
  }
  assert.equal(call.all("headphones_hint").length, 1);
});

test("repeating Saakh's words later, or answering with a short word, is not echo", () => {
  const call = new Call();
  call.toReply("Should I save ten plates yes or no");
  call.note(call.turn.replyEnded(call.t));
  call.feed(SILENCE, 400);
  call.say("yes");
  assert.equal(call.all("commit").at(-1).text, "yes");
  call.speakReply("Should I save ten plates yes or no");
  call.note(call.turn.replyEnded(call.t));
  call.feed(SILENCE, 1500);
  call.say("save ten plates");
  assert.equal(call.all("commit").at(-1).text, "save ten plates");
  assert.ok(echoScore("the wedding is on Friday", "Do not accept this order as it is") < 0.5);
});

test("the microphone is ignored briefly after playback", () => {
  const call = new Call();
  call.toReply();
  call.note(call.turn.replyEnded(call.t));
  call.feed(SPEECH, 250);
  assert.equal(call.turn.state, "listening");
  call.feed(SPEECH, 300);
  assert.equal(call.turn.state, "user_speaking");
});

test("mute during speech throws the utterance away; unmute listens again", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  call.note(call.turn.setPaused(call.t, true));
  assert.equal(call.turn.state, "idle");
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 1500);
  assert.equal(call.all("transcribe").length, 0);
  call.note(call.turn.setPaused(call.t, false));
  // Muting before the grace period ended does not cancel the greeting.
  assert.ok(["listening", "thinking"].includes(call.turn.state));
});

test("mute while a transcript is in flight discards it", () => {
  const call = new Call();
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 900);
  const { id } = call.all("transcribe")[0];
  call.note(call.turn.setPaused(call.t, true));
  assert.deepEqual(call.all("discard").map((a) => a.id), [id]);
  assert.deepEqual(call.turn.transcript(call.t, id, "late"), []);
});

test("mute while Saakh speaks lets the reply finish without listening", () => {
  const call = new Call();
  call.toReply();
  call.note(call.turn.setPaused(call.t, true));
  call.feed(SPEECH, 1000);
  assert.equal(call.turn.state, "saakh_speaking");
  call.note(call.turn.replyEnded(call.t));
  assert.equal(call.turn.state, "idle");
  call.note(call.turn.setPaused(call.t, false));
  assert.equal(call.turn.state, "listening");
});

test("silence at the start: Saakh greets once after the grace period", () => {
  const call = new Call();
  call.feed(SILENCE, 3000);
  assert.equal(call.all("greet").length, 1);
  assert.ok(Math.abs(call.all("greet")[0].t - 1500) <= FRAME);
  assert.equal(call.turn.state, "thinking");
});

test("speech inside the grace period skips the greeting and is flagged", () => {
  const call = new Call();
  call.feed(SILENCE, 1200);
  call.say("I have an order question");
  assert.equal(call.all("greet").length, 0);
  assert.equal(call.all("commit")[0].opening, "speech");
  call.speakReply("Tell me.");
  call.note(call.turn.replyEnded(call.t));
  call.feed(SILENCE, 400);
  call.say("it is ten thousand");
  assert.equal(call.all("commit")[1].opening, null);
});

test("a cough at the start still leads to the greeting", () => {
  const call = new Call();
  call.feed(SPEECH, 160);
  call.feed(SILENCE, 2500);
  assert.equal(call.all("transcribe").length, 0);
  assert.equal(call.all("greet").length, 1);
});

test("speaking while a slow greeting is on its way still counts as speaking first", () => {
  const call = new Call();
  call.feed(SILENCE, 1600);
  assert.equal(call.all("greet").length, 1);
  call.say("I have an order question");
  assert.equal(call.all("commit")[0].opening, "speech");
});

test("noise while thinking does not lose the question", () => {
  const call = new Call();
  call.say("should I take it");
  call.feed(SPEECH, 500);
  assert.equal(call.all("cancel_turn").length, 1);
  call.feed(SILENCE, 860);
  call.hear("");
  call.feed(SILENCE, 500);
  const again = call.all("commit")[1];
  assert.equal(again.text, "should I take it");
  assert.equal(again.again, true);
  assert.equal(call.turn.state, "thinking");
});

test("a monologue past 25 s is sent in parts and answered once", () => {
  const call = new Call();
  call.feed(SPEECH, 27000);
  assert.equal(call.all("transcribe").length, 1);
  const first = call.all("transcribe")[0];
  assert.ok(first.to - first.from <= 25000 + FRAME);
  call.hear("first part");
  assert.equal(call.all("commit").length, 0);
  call.feed(SILENCE, 860);
  call.hear("second part");
  call.feed(SILENCE, 500);
  assert.deepEqual(call.all("commit").map((c) => c.text), ["first part second part"]);
});

test("tap-to-talk fallback ignores the detector and sends on the second tap", () => {
  const call = new Call();
  call.turn.setManual(true);
  call.feed(SPEECH, 1000);
  assert.equal(call.turn.state, "listening");
  call.note(call.turn.manualStart(call.t));
  call.feed(SPEECH, 1000);
  call.feed(SILENCE, 2000);
  assert.equal(call.all("transcribe").length, 0);
  call.note(call.turn.manualStop(call.t));
  call.hear("I sold ten plates");
  assert.equal(call.all("commit")[0].text, "I sold ten plates");
});

test("a chip answer interrupts and hanging up discards everything", () => {
  const call = new Call();
  call.toReply();
  call.note(call.turn.submit(call.t, "Yes"));
  assert.equal(call.all("stop_playback").length, 1);
  assert.equal(call.all("commit").at(-1).text, "Yes");
  call.turn.disconnect();
  assert.equal(call.turn.state, "idle");
  call.feed(SPEECH, 1000);
  assert.equal(call.turn.state, "idle");
});
