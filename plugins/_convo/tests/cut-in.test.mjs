// webui/cut-in.js: a cut-in's audio is held until the user pauses, played in order, given up or played anyway after its hold, and
// stopped when the user keeps talking over it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { CutIn, HOLD, PAUSE, YIELD } from '../webui/cut-in.js';

function rig(heard = { open: true, silence: 0, voiced: 1, onset: 1 }) {
    let now = 0;
    const played = [], reports = [], stops = [];
    const cut = new CutIn({ play: event => played.push(event.n), stop: turn => stops.push(turn), report: (turn, status) => reports.push(status),
        speaking: () => heard, clock: () => now });
    return { cut, played, reports, stops, heard, at: seconds => { now = seconds; cut.tick(); } };
}
const event = (n, cut_in = 'now', type = 'audio.phrase', turn_id = 'c') => ({ type, turn_id, cut_in, n });

test('it waits while the user speaks and plays everything in order at their first short pause', () => {
    const r = rig();
    r.cut.offer(event(1)); r.cut.offer(event(2, 'now', 'audio.begin')); r.cut.offer(event(3, 'now', 'audio.chunk'));
    r.at(1); assert.deepEqual(r.played, []);
    r.heard.silence = PAUSE; r.at(1.1);
    assert.deepEqual(r.played, [1, 2, 3]); assert.deepEqual(r.reports, ['started']);
    r.cut.offer(event(4, 'now', 'audio.end')); assert.deepEqual(r.played, [1, 2, 3, 4]);     // the rest plays on as it comes
});

test('nobody speaking: it plays at once', () => {
    const r = rig({ open: false });
    r.cut.offer(event(1)); assert.deepEqual(r.played, [1]); assert.deepEqual(r.reports, ['started']);
});

test('no pause in time: NOW plays anyway, SOON is given up and nothing of it is played later', () => {
    const now = rig(); now.cut.offer(event(1)); now.at(HOLD.now - .01); assert.deepEqual(now.played, []);
    now.at(HOLD.now); assert.deepEqual(now.played, [1]);
    const soon = rig(); soon.cut.offer(event(1, 'soon')); soon.at(HOLD.soon);
    assert.deepEqual(soon.reports, ['dropped']); soon.cut.offer(event(2, 'soon')); soon.heard.silence = 1; soon.at(HOLD.soon + 1);
    assert.deepEqual(soon.played, []);
});

test('the user going on over it stops it once and the rest is not played', () => {
    const r = rig({ open: false });
    r.cut.offer(event(1));
    Object.assign(r.heard, { open: true, voiced: .2, onset: 7, silence: 0 }); r.at(.1);       // they start again over it: all of it counts
    r.heard.voiced = YIELD - .05; r.at(.2); assert.deepEqual(r.stops, []);
    r.heard.voiced = YIELD; r.at(.3);
    assert.deepEqual(r.stops, ['c']); assert.deepEqual(r.reports, ['started', 'yielded']);
    r.cut.offer(event(2)); assert.deepEqual(r.played, [1]);
    r.heard.voiced = 5; r.at(.4); assert.deepEqual(r.stops, ['c']);                             // said once
});

test('what the user had said before it started does not count as talking over it', () => {
    const r = rig({ open: true, silence: PAUSE, voiced: 4, onset: 1 });
    r.cut.offer(event(1)); assert.deepEqual(r.played, [1]);
    r.heard.voiced = 4 + YIELD - .1; r.at(.5); assert.deepEqual(r.stops, []);
});

test('other audio is never held, and the server saying it is over clears it', () => {
    const r = rig();
    assert.equal(r.cut.offer({ type: 'audio.phrase', turn_id: 'reply' }), false);
    assert.equal(r.cut.offer({ type: 'text.delta', turn_id: 'c', cut_in: 'now' }), false);
    r.cut.offer(event(1)); assert.equal(r.cut.holding(), true);
    r.cut.over('other'); assert.equal(r.cut.holding(), true);
    r.cut.over('c'); assert.equal(r.cut.holding(), false);
});

test('a new cut-in, or one of a newer epoch, replaces an old one instead of playing over the user', () => {
    const r = rig({ open: false });
    r.cut.offer({ ...event(1), epoch: 1 });                                     // played: nobody was speaking
    Object.assign(r.heard, { open: true, silence: 0, voiced: 1, onset: 3 });
    r.cut.offer({ ...event(2, 'now', 'audio.phrase', 'c'), epoch: 2 });         // the same turn id after an epoch change: held, not played
    assert.deepEqual(r.played, [1]); assert.equal(r.cut.holding(), true);
    r.cut.offer({ ...event(3, 'now', 'audio.phrase', 'd'), epoch: 2 });         // another cut-in: it takes the old one's place, held
    assert.deepEqual(r.played, [1]); assert.equal(r.cut.current.turn, 'd');
});

// Spoken translations: each starts in a gap, never stops for the speaker, and waits its own turn.
import { PauseQueue, TRANSLATION_HOLD } from '../webui/cut-in.js';

function queueRig(heard = { open: true, silence: 0 }) {
    let now = 0;
    const played = [];
    const queue = new PauseQueue({ play: event => played.push(event.n), speaking: () => heard, clock: () => now });
    return { queue, played, heard, at: seconds => { now = seconds; queue.tick(); } };
}
const said = (n, turn_id, type = 'audio.chunk') => ({ type, turn_id, interpret: true, epoch: 1, n });

test('a translation waits for a short gap in the speech, then all of it plays, also what comes later', () => {
    const r = queueRig();
    assert.equal(r.queue.offer({ type: 'audio.chunk', turn_id: 'x', n: 0 }), false);          // not a translation: not taken
    assert.equal(r.queue.offer(said(1, 'a', 'audio.begin')), true); r.queue.offer(said(2, 'a'));
    r.at(1); assert.deepEqual(r.played, []); assert.equal(r.queue.waiting(), true);
    r.heard.silence = PAUSE; r.at(1.2);
    assert.deepEqual(r.played, [1, 2]);
    r.heard.silence = 0; r.queue.offer(said(3, 'a', 'audio.end'));                            // the speaker goes on: it is not stopped
    assert.deepEqual(r.played, [1, 2, 3]);
});

test('a speaker who never pauses is not waited for longer than the hold', () => {
    const r = queueRig();
    r.queue.offer(said(1, 'a'));
    r.at(TRANSLATION_HOLD - .1); assert.deepEqual(r.played, []);
    r.at(TRANSLATION_HOLD); assert.deepEqual(r.played, [1]);
});

test('nobody speaking: at once; the next translation waits its own turn, in order', () => {
    const r = queueRig({ open: false });
    r.queue.offer(said(1, 'a')); assert.deepEqual(r.played, [1]);
    r.heard.open = true; r.heard.silence = 0;
    r.queue.offer(said(2, 'b')); r.queue.offer(said(3, 'c'));
    r.at(.1); assert.deepEqual(r.played, [1]);
    r.heard.silence = PAUSE; r.at(.5); assert.deepEqual(r.played, [1, 2]);                     // one per gap: b, not yet c
    r.heard.silence = 0; r.at(.6); assert.deepEqual(r.played, [1, 2]);
    r.at(.6 + TRANSLATION_HOLD); assert.deepEqual(r.played, [1, 2, 3]);
});

test('stop drops what has not begun', () => {
    const r = queueRig();
    r.queue.offer(said(1, 'a')); r.queue.clear();
    r.heard.silence = PAUSE; r.at(1);
    assert.deepEqual(r.played, []); assert.equal(r.queue.waiting(), false);
});
