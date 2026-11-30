// Live translation: while `pieces()` says so, the microphone's SpeechBoundary cuts speech into pieces at a tiny pause once a piece has
// PIECE_MIN seconds, and at PIECE_MAX whatever comes, with no probes; otherwise it is the ordinary turn boundary.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { PIECE_MAX, PIECE_MIN, PIECE_PAUSE, SpeechBoundary } from '../webui/audio.js';

const RATE = 16000, BLOCK = 320;                       // 20 ms blocks
const voiced = () => new Float32Array(BLOCK).fill(.2), quiet = () => new Float32Array(BLOCK);
function feed(boundary, seconds, loud) { for (let i = 0; i < Math.round(seconds / .02); i++) boundary.push(loud ? voiced() : quiet(), .02, loud); }
function rig(on = true) {
    const turns = [], probes = [];
    let pieces = on;
    const boundary = new SpeechBoundary({ rate: RATE, onStart: () => {}, onTurn: chunks => turns.push(chunks.reduce((n, c) => n + c.length, 0) / RATE),
        onProbe: () => probes.push(1), preRoll: 0, pieces: () => pieces });
    return { boundary, turns, probes, set: value => { pieces = value; } };
}

test('a tiny pause ends a piece once it is long enough, and nothing is probed', () => {
    const r = rig();
    feed(r.boundary, PIECE_MIN + .3, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    assert.equal(r.turns.length, 1); assert.equal(r.probes.length, 0);
    assert.ok(r.turns[0] >= PIECE_MIN && r.turns[0] < PIECE_MIN + .6);
});

test('a short piece is not cut at a tiny pause; it waits for more or for the end of the turn', () => {
    const r = rig();
    feed(r.boundary, .8, true); feed(r.boundary, PIECE_PAUSE + .05, false);
    assert.equal(r.turns.length, 0);
    feed(r.boundary, 1.2, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    assert.equal(r.turns.length, 1);
});

test('speech without any pause is cut at PIECE_MAX', () => {
    const r = rig();
    feed(r.boundary, PIECE_MAX * 2 + .1, true);
    assert.equal(r.turns.length, 2);
    assert.ok(Math.abs(r.turns[0] - PIECE_MAX) < .05, String(r.turns[0]));
});

test('off: the ordinary turn, its probes and its end-of-turn silence, as before', () => {
    const r = rig(false);
    feed(r.boundary, 2, true); feed(r.boundary, PIECE_PAUSE + .05, false);
    assert.equal(r.turns.length, 0); assert.ok(r.probes.length > 0);
    feed(r.boundary, 1, false);
    assert.equal(r.turns.length, 1);
});

// A piece cut without a pause: the next one begins with its last second, and says so.
import { PIECE_OVERLAP } from '../webui/audio.js';

function flagged() {
    const flags = [], lengths = [];
    const boundary = new SpeechBoundary({ rate: RATE, onStart: () => {}, onTurn: chunks => { lengths.push(chunks.reduce((n, c) => n + c.length, 0) / RATE); flags.push(boundary.lastTurn.overlapped); },
        onProbe: () => {}, preRoll: 0, pieces: () => true });
    return { boundary, flags, lengths };
}

test('the piece after a cut without a pause repeats its last second and is marked; the first is not', () => {
    const r = flagged();
    feed(r.boundary, PIECE_MAX * 2, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    assert.deepEqual(r.flags.slice(0, 2), [false, true]);
    assert.ok(Math.abs(r.lengths[0] - PIECE_MAX) < .05);
    assert.ok(Math.abs(r.lengths[1] - PIECE_MAX) < .05, String(r.lengths[1]));          // one second of it is the repeat: four new
    assert.equal(PIECE_OVERLAP, 1);
});

test('a piece that ended at a pause is not repeated into the next', () => {
    const r = flagged();
    feed(r.boundary, 2, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    feed(r.boundary, 2, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    assert.deepEqual(r.flags, [false, false]);
    assert.ok(r.lengths[1] < 2.5);
});

test('a pause right after a cut: nothing is repeated', () => {
    const r = flagged();
    feed(r.boundary, PIECE_MAX, true); feed(r.boundary, .1, false);
    feed(r.boundary, 2, true); feed(r.boundary, PIECE_PAUSE + .02, false);
    assert.deepEqual(r.flags, [false, false]);
});
