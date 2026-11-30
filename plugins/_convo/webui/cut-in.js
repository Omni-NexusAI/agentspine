// A cut-in (helpers/convo_cut_in.py): words the assistant prepared while the user is still speaking. Their audio events arrive marked
// `cut_in` ('now' or 'soon') and are held here until a short gap in the user's speech, or until no utterance of theirs is open; then
// they are played in order. A NOW waits at most HOLD.now seconds and then plays anyway; a SOON that finds no gap is dropped. While one
// plays, YIELD seconds of the user's voice stop it at once: whoever cuts in gives way when the other carries on. Pure timing; the store
// supplies what the microphone hears (`speaking`), how an audio event is played (`play`), how playback is stopped (`stop`) and how the
// server is told (`report`: 'started', 'yielded', 'dropped').
export const PAUSE = 0.25;
export const HOLD = Object.freeze({ now: 6, soon: 4 });
export const YIELD = 0.6;

export class CutIn {
    constructor({ play, stop, report, speaking, clock = () => (globalThis.performance?.now?.() ?? Date.now()) / 1000 }) {
        Object.assign(this, { play, stop, report, speaking, clock });
        this.current = null;
    }
    // An audio event: true when it is a cut-in's (held, played on, or swallowed after it stopped), false for any other.
    offer(event) {
        if (!event || !event.cut_in || !String(event.type || '').startsWith('audio.')) return false;
        const turn = String(event.turn_id || '');
        if (!this.current || this.current.turn !== turn || this.current.epoch !== event.epoch) {
            // The server has one at a time: another one (or one of another epoch) means the old one is over.
            this.current = { turn, epoch: event.epoch, urgency: event.cut_in === 'now' ? 'now' : 'soon', events: [], since: this.clock(), state: 'held', voicedFrom: 0, onset: null };
        }
        const cut = this.current;
        if (cut.state === 'held') { cut.events.push(event); this.tick(); return true; }
        if (cut.state === 'playing') { this.play(event); return true; }
        return true;                                                                    // stopped or dropped: the rest is not played
    }
    // Called often (every few tens of milliseconds) and on every offer.
    tick() {
        const cut = this.current;
        if (!cut) return;
        const heard = this.speaking() || {};
        if (cut.state === 'held') {
            if (!heard.open || (heard.silence || 0) >= PAUSE) return this.release(cut, heard);
            if (this.clock() - cut.since >= (HOLD[cut.urgency] ?? HOLD.soon)) {
                if (cut.urgency === 'now') return this.release(cut, heard);
                cut.state = 'dropped'; cut.events = [];
                this.report(cut.turn, 'dropped');
            }
            return;
        }
        if (cut.state === 'playing' && heard.open) {
            if (heard.onset !== cut.onset) { cut.onset = heard.onset; cut.voicedFrom = 0; }    // they began a new utterance over it
            if ((heard.voiced || 0) - cut.voicedFrom >= YIELD) {
                cut.state = 'yielded';
                this.report(cut.turn, 'yielded');                 // first: the server must not take the stopped sound for heard
                this.stop(cut.turn);
            }
        }
    }
    release(cut, heard) {
        cut.state = 'playing';
        cut.onset = heard.open ? heard.onset : null;
        cut.voicedFrom = heard.open ? (heard.voiced || 0) : 0;
        const events = cut.events; cut.events = [];
        this.report(cut.turn, 'started');
        for (const event of events) this.play(event);
    }
    // The server said the cut-in is over (heard, stopped or dropped), or the conversation moved on.
    over(turn = '') { if (!turn || this.current?.turn === turn) this.current = null; }
    holding() { return this.current?.state === 'held'; }
}

// Spoken translations (helpers/convo_interpreter.py, stage 3): their audio events arrive marked `interpret`, one turn per translation, in
// order. Each translation starts in a short gap in what the microphone hears (the same PAUSE), or after TRANSLATION_HOLD seconds when
// the speaker does not pause; once it has begun it is never stopped by the speaker carrying on (an interpreter keeps going), and the
// next one waits its own turn. Stop (`clear`) drops what has not begun.
export const TRANSLATION_HOLD = 2.5;

export class PauseQueue {
    constructor({ play, speaking, clock = () => (globalThis.performance?.now?.() ?? Date.now()) / 1000 }) {
        Object.assign(this, { play, speaking, clock });
        this.items = [];                                  // { turn, epoch, events, since, playing }
    }
    // An audio event: true when it is a translation's (held or played on), false for any other.
    offer(event) {
        if (!event || !event.interpret || !String(event.type || '').startsWith('audio.')) return false;
        const turn = String(event.turn_id || '');
        let item = this.items.find(found => found.turn === turn && found.epoch === event.epoch);
        if (!item) {
            item = { turn, epoch: event.epoch, events: [], since: this.clock(), playing: false };
            this.items.push(item);
            if (this.items.length > 16) this.items = this.items.filter(found => !found.playing).concat(this.items.filter(found => found.playing).slice(-4));
        }
        if (item.playing) this.play(event); else { item.events.push(event); this.tick(); }
        return true;
    }
    // Called often and on every offer: the oldest translation that has not begun starts in a gap, or when it has waited long enough.
    tick() {
        const item = this.items.find(found => !found.playing);
        if (!item) return;
        const heard = this.speaking() || {};
        if (heard.open && (heard.silence || 0) < PAUSE && this.clock() - item.since < TRANSLATION_HOLD) return;
        item.playing = true;
        const events = item.events; item.events = [];
        for (const event of events) this.play(event);
        const next = this.items.find(found => !found.playing);
        if (next) next.since = Math.max(next.since, this.clock() - TRANSLATION_HOLD + PAUSE);     // not in the same breath as the one before
    }
    waiting() { return this.items.some(found => !found.playing); }
    clear() { this.items = []; }
}
