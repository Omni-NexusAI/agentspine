"""Cutting in while the user speaks (helpers/convo_cut_in.py, 2026-11-29). The reading of the model's answer and the preference on
their own, then on the behaviour harness (scripted model, classifier, speech and page, virtual clock): a finished task's result, a
timer and the user's own speech, cut in or kept for later by the level, held by the page until a pause, stopped when the user keeps
talking, and what the user was saying when it came waiting for it and for them to go on. Never a real model's judgement."""
import asyncio
import importlib
import time
import unittest

if __package__:
    from .behavior_harness import DELEGATE, SPEAK, SPEAK_PLAIN, Harness, run_virtual, script
    from .test_behavior_corpus import DELEGATE_TASK
else:
    from behavior_harness import DELEGATE, SPEAK, SPEAK_PLAIN, Harness, run_virtual, script
    from test_behavior_corpus import DELEGATE_TASK

cut_in = importlib.import_module('plugins._convo.helpers.convo_cut_in')
voice_tools = importlib.import_module('plugins._convo.helpers.convo_voice_tools')
metrics = importlib.import_module('plugins._convo.helpers.convo_metrics')

FIRST = [('USER: a request\nLANGUAGE: English\nOne moment.', .1)]
ENDED = 'A task the user handed over earlier has ended'
NOW_RESULT = 'NOW: Sorry to cut in: the report could not be written. Go on.'
NOT_ADDRESSED = {'speech': 'silent', 'action': 'none', 'confidence': .1}


class Reading(unittest.TestCase):
    def test_only_an_answer_in_the_asked_form_cuts_in(self):
        self.assertEqual(cut_in.reading('NOW: Sorry, stop: that deletes your backup. Go on.'), ('now', 'Sorry, stop: that deletes your backup. Go on.'))
        self.assertEqual(cut_in.reading('**SOON:** Quick one: it is done.'), ('soon', 'Quick one: it is done.'))
        self.assertEqual(cut_in.reading('[NOW] - hold on'), ('now', 'hold on'))
        for answer in ('WAIT', 'wait.', 'LATER', 'Now, about that', 'I think we should wait', 'SOON:', '', None, 'NOW: ' + 'x' * 500,
                       'LISTEN', 'listen.', 'WAIT: 50 ml is far too much.', 'LISTEN: go on', 'NOW (it is too much)'):
            self.assertEqual(cut_in.reading(answer), ('later', ''), answer)

    def test_the_reason_in_brackets_is_read_past_and_kept_for_the_record(self):
        answer = 'NOW (the dose is ten times too high): Hold on, the dose is five millilitres, not fifty. Go on.'
        self.assertEqual(cut_in.reading(answer), ('now', 'Hold on, the dose is five millilitres, not fifty. Go on.'))
        self.assertEqual(cut_in.why(answer), 'the dose is ten times too high')
        self.assertEqual(cut_in.reading('**SOON** (they asked for it): Quick one, it is done.'), ('soon', 'Quick one, it is done.'))
        self.assertEqual((cut_in.why('NOW: Hold on.'), cut_in.why('LISTEN')), ('', ''))

    def test_a_request_stops_as_soon_as_the_answer_says_wait(self):
        self.assertEqual([cut_in.first_word(text) for text in ('N', 'NOW', 'NOW: So', 'WA', 'WAIT', 'LATER', 'Now,', 'Certainly, here is it')],
                         [None, None, None, None, 'later', 'later', None, 'later'])
        # LISTEN stops it; NOW with its reason still being written does not, however long the reason is so far
        self.assertEqual([cut_in.first_word(text) for text in ('LIST', 'LISTEN', 'NOW (', 'NOW (the dose is ten times too hi',
                                                               'NOW (the dose is ten times too high)', 'NOW (the dose): Hold', 'Nothing to add')],
                         [None, 'later', None, None, None, None, 'later'])

    def test_the_reason_line_comes_first_is_never_spoken_and_the_line_after_it_decides(self):
        answer = 'WHY: the dose is ten times too high\nNOW: Hold on, five millilitres, not fifty. Go on.'
        self.assertEqual((cut_in.reading(answer), cut_in.why(answer)),
                         (('now', 'Hold on, five millilitres, not fifty. Go on.'), 'the dose is ten times too high'))
        self.assertEqual(cut_in.reading('**WHY:** they would overdose\n\n**NOW:** Hold on.'), ('now', 'Hold on.'))
        self.assertEqual(cut_in.reading('WHY: their only copy goes NOW: Hold on, that is your only copy.'), ('now', 'Hold on, that is your only copy.'))
        for answer in ('WHY: nothing\nLISTEN', 'WHY: nothing', 'WHY: nothing\nLISTEN: go on', 'WHY: their thesis\nSTOP: hold on',
                       'WHY: their thesis\nWAIT: hold on', 'WHY: routine\nLATER', 'Why do you ask?', 'WHY: now: too much'):
            self.assertEqual(cut_in.reading(answer), ('later', ''), answer)

    def test_an_answer_that_names_no_reason_or_says_no_in_its_words_never_cuts_in(self):
        for answer in ('WHY: Nothing wrong if I wait; they are only planning.\nNOW: Hold on, quick check.',
                       'WHY: none, nothing conflicts yet.\nNOW: Hold on a moment.', 'WHY: NOTHING\nNOW: Sure.',
                       'WHY: nothing goes wrong if he finishes\nNOW: LISTEN', 'WHY: fifty conflicts with five\nNOW: LISTEN.',
                       'NOW: **LATER**', 'NOW: wait'):
            self.assertEqual(cut_in.reading(answer), ('later', ''), answer)
        self.assertEqual(cut_in.reading('WHY: "nothing after Documents was copied" conflicts with wiping the laptop\nNOW: Hold on, the backup failed.'),
                         ('now', 'Hold on, the backup failed.'))              # a reason that merely contains the word is a reason

    def test_a_request_goes_on_while_the_reason_is_written_and_stops_at_a_no(self):
        growing = 'WHY: the dose is ten times too high\nNOW: Hold on'
        self.assertEqual({cut_in.first_word(growing[:end]) for end in range(1, len(growing) + 1)}, {None})
        self.assertEqual([cut_in.first_word(text) for text in ('WHY: nothing goes wrong, they are only planning a holiday trip with',
                                                               'WHY: nothing\nLIS', 'WHY: nothing\nLISTEN', 'WHY: nothing LISTEN',
                                                               'WHY: x\nSure, here is what I think')],
                         [None, None, 'later', 'later', 'later'])

    def test_the_preference_lets_through_only_its_urgencies(self):
        table = {(level, urgency): cut_in.allows(level, urgency) for level in cut_in.LEVELS for urgency in cut_in.URGENCIES}
        self.assertEqual({key for key, allowed in table.items() if allowed}, {('urgent', 'now'), ('freely', 'now'), ('freely', 'soon')})
        self.assertEqual((cut_in.level('bogus'), cut_in.level(None, 'never'), cut_in.level('freely')), ('urgent', 'never', 'freely'))
        self.assertFalse(cut_in.checks_speech('never'))

    def test_every_question_is_recognisable_and_soon_is_offered_only_when_it_could_count(self):
        for chosen in ('urgent', 'freely'):
            self.assertIn(cut_in.ASKED, cut_in.item_instruction(chosen, 'result'))
            self.assertIn(cut_in.ASKED, cut_in.speech_instruction(chosen))
        self.assertNotIn('SOON:', cut_in.speech_instruction('urgent'))
        self.assertIn('SOON:', cut_in.speech_instruction('freely'))
        self.assertNotIn('SOON:', cut_in.item_instruction('urgent', 'result'))
        self.assertIn('SOON:', cut_in.item_instruction('freely', 'result'))
        # the word for not cutting in is never one people use to cut in
        self.assertIn('LISTEN', cut_in.speech_instruction('urgent'))
        self.assertNotRegex(cut_in.speech_instruction('urgent') + cut_in.item_instruction('urgent', 'result'), r'WAIT')

    def test_what_was_not_heard_is_told_to_the_next_reply_without_saying_it_twice(self):
        self.assertIn('It was not said', cut_in.told_later('Hold on.', ''))
        self.assertIn('heard only the start', cut_in.told_later('Hold on, that deletes it.', 'Hold on'))
        self.assertEqual(cut_in.told_later('', ''), '')


class Loop(unittest.TestCase):
    def setUp(self):
        metrics.LOG.reset()
        self.addCleanup(metrics.LOG.reset)

    def play(self, scenario, **options):
        options.setdefault('classifier', {'ask': script(DELEGATE, .2)})
        options.setdefault('default', SPEAK_PLAIN)
        options.setdefault('model_deltas', FIRST)
        options.setdefault('proposals', [DELEGATE_TASK])

        async def run():
            h = await Harness.create(**options)
            try:
                return await scenario(h)
            finally:
                await h.close()
        return run_virtual(run())

    @staticmethod
    def marks(prefix='cut_in.'):
        return [m['name'] for r in metrics.LOG.records(500) for m in r['marks'] if m['name'].startswith(prefix)]

    @staticmethod
    async def handed_over(h):
        """A task handed over and finished (its result waits to be told), then the scripted model only speaks."""
        await h.candidate('t', h.audio('ask'), final=True)
        await h.settle()
        job = h.jobs()[0]['id']
        for expected, status in (('queued', 'dispatching'), ('dispatching', 'running'), ('running', 'failed')):
            h.store.transition(job, expected, status, 'The report could not be written: the disk is full.' if status == 'failed' else '')
        h.proposals = [None]
        return job

    @staticmethod
    async def talking(h, turn='u', seconds=8.0, start=1):
        """The user speaks for `seconds` (the page's checks every 0.75 s, each a snapshot of what was said so far)."""
        begun = h.now()
        sequence = start
        while .75 * (sequence - start + 1) <= seconds:
            await h.until(begun + .75 * (sequence - start + 1))
            await h.candidate(turn, h.audio('talk%d' % sequence, seconds=.75 * (sequence - start + 1)), sequence=sequence, final=False)
            sequence += 1
        return sequence

    @staticmethod
    def cut_events(h, kind='audio.phrase'):
        return [payload for _, payload in h.events(kind) if payload.get('cut_in')]

    @staticmethod
    async def heard(h, turn):
        await h.cut_in_report(turn, 'started')
        for _, payload in h.events('audio.phrase', turn):
            if payload['phrase_id'] in h.state['phrases']:
                await h.playback(turn, payload['phrase_id'])
        await h.advance(.3)


class Results(Loop):
    def test_a_failure_that_cannot_wait_cuts_in_held_by_the_page_and_is_not_told_again(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            sequence = await self.talking(h, seconds=4.5)
            held = self.cut_events(h)
            turn = held[0]['turn_id'] if held else ''
            drafted_before = [p for _, p in h.events('text.delta', turn)]
            await self.heard(h, turn)
            drafted = [p['text'] for _, p in h.events('text.delta', turn)]
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)        # what they were saying ends after it
            await h.settle()
            await h.advance(30)
            await h.settle()
            return held, drafted_before, drafted, [a for a in h.answers if ENDED in str(a.get('system'))], h.cut_in_reads, self.marks()
        held, before, drafted, notices, reads, marks = self.play(scenario)
        self.assertTrue(held and all(p['cut_in'] == 'now' for p in held))               # marked for the page to hold
        self.assertEqual(before, [])                                                     # nothing shown before it is heard
        self.assertEqual(drafted, ['Sorry to cut in: the report could not be written. Go on.'])
        self.assertEqual(notices, [])                                                    # told once: never again at a quiet moment
        self.assertEqual(len(reads), 1)
        self.assertNotIn('SOON:', reads[0]['system'])                                    # the default level: only what cannot wait
        self.assertIn('cut_in.heard', marks)

    def test_a_result_that_can_wait_waits_for_a_quiet_moment_as_before(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': 'LATER'}
            sequence = await self.talking(h, seconds=4.5)
            during = self.cut_events(h)
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.settle()
            await h.advance(30)
            await h.settle()
            return during, len([a for a in h.answers if ENDED in str(a.get('system'))]), len(h.cut_in_reads)
        self.assertEqual(self.play(scenario), ([], 1, 1))

    def test_soon_cuts_in_only_when_the_user_lets_it_freely(self):
        def run(level):
            async def scenario(h):
                await self.handed_over(h)
                h.cut_in_text = {'result': 'SOON: Quick one: the report failed. Carry on.'}
                await self.talking(h, seconds=4.5)
                return [p['cut_in'] for p in self.cut_events(h)][:1], h.cut_in_reads[0]['system'] if h.cut_in_reads else ''
            return self.play(scenario, config={'interrupt_default': level})
        urgent, freely = run('urgent'), run('freely')
        self.assertEqual(urgent[0], [])
        self.assertEqual(freely[0], ['soon'])
        self.assertIn('SOON:', freely[1])

    def test_never_asks_nothing_while_the_user_speaks(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT, 'speech': 'NOW: Stop.'}
            await self.talking(h, seconds=9)
            return h.cut_in_reads, self.cut_events(h)
        self.assertEqual(self.play(scenario, config={'interrupt_default': 'never'}), ([], []))

    def test_the_user_talking_over_it_stops_it_and_the_result_is_told_later_in_full(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            sequence = await self.talking(h, seconds=4.5)
            turn = self.cut_events(h)[0]['turn_id']
            await h.cut_in_report(turn, 'started')
            await h.cut_in_report(turn, 'yielded', heard='Sorry to')
            await h.advance(.3)
            pending = [p for p in h.state['phrases'].values() if p.get('turn') == turn]
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.settle()
            await h.advance(30)
            await h.settle()
            notices = [a for a in h.answers if ENDED in str(a.get('system'))]
            replies = [a for a in h.answers if a.get('audio') and 'While the user was speaking' in str(a.get('system'))]
            return pending, len(notices), replies, self.marks()
        pending, notices, replies, marks = self.play(scenario)
        self.assertEqual(pending, [])                     # nothing of it is waited for any more
        self.assertEqual(notices, 1)                      # the result comes again, whole, in a quiet moment
        self.assertEqual(replies, [])                     # ...so the next reply is not told it as well
        self.assertIn('cut_in.yielded', marks)

    def test_no_pause_in_time_drops_it_and_the_result_waits(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            sequence = await self.talking(h, seconds=4.5)
            turn = self.cut_events(h)[0]['turn_id']
            await h.cut_in_report(turn, 'dropped')
            await h.advance(.3)
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.settle()
            await h.advance(30)
            await h.settle()
            return len([a for a in h.answers if ENDED in str(a.get('system'))]), self.marks()
        notices, marks = self.play(scenario)
        self.assertEqual(notices, 1)
        self.assertIn('cut_in.dropped', marks)

    def test_a_page_that_never_answers_is_taken_as_no_pause(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            await self.talking(h, seconds=16)                 # long enough for the hold and its margin to run out
            return self.marks(), h.state.get('cut_in')
        marks, current = self.play(scenario)
        self.assertIn('cut_in.dropped', marks)
        self.assertIsNone(current)


class WhatTheyWereSaying(Loop):
    def test_after_a_cut_in_their_thought_waits_for_them_to_go_on_then_is_answered(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            sequence = await self.talking(h, seconds=4.5)
            turn = self.cut_events(h)[0]['turn_id']
            await self.heard(h, turn)
            ended = h.now()
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.advance(1.0)
            early = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            before = len(early)
            await h.settle()
            later = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            return before, len(later), h.now() - ended
        before, after, waited = self.play(scenario)
        self.assertEqual(after - before, 1)                  # answered once...
        self.assertGreaterEqual(waited, cut_in.HANDBACK)     # ...after they had a moment to go on


class TheirSpeech(Loop):
    def options(self, **more):
        return {'proposals': [None], **more}

    def test_their_speech_is_heard_now_and_then_and_wait_says_nothing(self):
        async def scenario(h):
            await self.talking(h, seconds=14)
            return [round(len(a['audio']) * 3 / 4 / 32000) for a in h.cut_in_reads], self.cut_events(h)
        seconds, held = self.play(scenario, **self.options())
        self.assertEqual(held, [])
        self.assertTrue(seconds and seconds[0] >= cut_in.CHECK_AFTER)
        self.assertLessEqual(len(seconds), cut_in.CHECKS)
        self.assertTrue(all(b - a >= cut_in.CHECK_EVERY - .1 for a, b in zip(seconds, seconds[1:])))

    def test_something_that_cannot_wait_in_what_they_say_cuts_in(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            await self.talking(h, seconds=7)
            held = self.cut_events(h)
            read = h.cut_in_reads[0]
            return held[:1], read['system'], bool(read.get('history') is not None), read.get('max_tokens')
        held, system, has_history, tokens = self.play(scenario, **self.options())
        self.assertEqual([p['cut_in'] for p in held], ['now'])
        self.assertIn('Do not answer it', system)
        self.assertTrue(has_history)                         # heard with the conversation, like a reply
        self.assertLessEqual(tokens, 200)

    def test_speech_for_someone_else_is_never_heard_for_a_cut_in(self):
        async def scenario(h):
            await self.talking(h, seconds=10)
            return h.cut_in_reads
        self.assertEqual(self.play(scenario, **self.options(default=NOT_ADDRESSED)), [])

    def test_a_cut_in_not_said_is_told_to_the_next_reply(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            sequence = await self.talking(h, seconds=7)
            turn = self.cut_events(h)[0]['turn_id']
            await h.cut_in_report(turn, 'dropped')
            await h.advance(.3)
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.settle()
            replies = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            return [('wanted to cut in' in str(a.get('system'))) for a in replies]
        self.assertEqual(self.play(scenario, **self.options())[-1:], [True])

    def test_the_user_finishing_while_it_is_read_cancels_the_reading(self):
        async def scenario(h):
            h.cut_in_delay = 5.0                                   # the model is slow to say
            h.cut_in_text = {'speech': ['NOW: Hold on.']}
            sequence = await self.talking(h, seconds=6.0)
            await h.advance(.3)
            reading = h.state.get('cut_in_task')
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.settle()
            await h.advance(6)
            return reading is not None and reading.cancelled(), self.cut_events(h)
        self.assertEqual(self.play(scenario, **self.options()), (True, []))


class Timers(Loop):
    @staticmethod
    def went_off(h, ago):
        timer = voice_tools.timers(h.service).add(voice_tools.TIMER_SCOPE, 60, 'tea', now=time.time() - 60 - ago)
        voice_tools.fire_timers(h.service)
        return timer

    def test_one_missed_before_never_cuts_in(self):
        async def scenario(h):
            self.went_off(h, 300)
            await self.talking(h, seconds=18)
            return self.cut_events(h)
        self.assertEqual(self.play(scenario, proposals=[None]), [])

    def test_one_going_off_while_they_talk_cuts_in_once_it_has_waited(self):
        async def scenario(h):
            self.went_off(h, 1)
            await self.talking(h, seconds=10)
            early = self.cut_events(h)
            await self.talking(h, seconds=14, start=20)
            return early, [p['cut_in'] for p in self.cut_events(h)][:1]
        early, later = self.play(scenario, proposals=[None], model_deltas=[('Sorry to cut in: your tea timer went off. Go on.', .1)])
        self.assertEqual(early, [])                 # just gone off: it can wait for a pause at the default level...
        self.assertEqual(later, ['now'])            # ...not for ever


class Review(Loop):
    """What the independent review of 2026-11-29 found, each reproduced first."""
    def test_a_request_admitted_while_it_was_said_still_waits_for_its_cut_in(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            sequence = await self.talking(h, seconds=7)
            turn = self.cut_events(h)[0]['turn_id']
            before = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.advance(1)
            during = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            await self.heard(h, turn)
            await h.settle()
            after = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            return len(before), len(during), len(after), self.marks()
        before, during, after, marks = self.play(scenario, proposals=[None], default=SPEAK)    # SPEAK: an explicit request, admitted early
        self.assertEqual((before, during), (0, 0))        # nothing answered while the cut-in is held or heard...
        self.assertEqual(after, 1)                        # ...then once
        self.assertIn('cut_in.heard', marks)

    def test_a_result_whose_cut_in_was_stopped_is_still_told(self):
        async def scenario(h):
            await self.handed_over(h)
            h.cut_in_text = {'result': NOW_RESULT}
            await self.talking(h, seconds=4.5)
            await h.interrupt()                           # Stop (or a barge-in) while it is held
            await h.advance(30)
            await h.settle()
            return len([a for a in h.answers if ENDED in str(a.get('system'))])
        self.assertEqual(self.play(scenario), 1)

    def test_a_cut_in_whose_end_is_never_reported_does_not_hold_the_floor(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            sequence = await self.talking(h, seconds=7)
            turn = self.cut_events(h)[0]['turn_id']
            await h.cut_in_report(turn, 'started')        # ...and then the page says nothing more (a lost report, a reload)
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.advance(cut_in.PLAYING_AT_MOST + 10)
            await h.settle()
            replies = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            return h.state.get('cut_in'), len(replies)
        current, replies = self.play(scenario, proposals=[None])
        self.assertIsNone(current)
        self.assertEqual(replies, 1)

    def test_a_cut_in_held_for_a_while_is_timed_from_when_it_began_playing(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            await self.talking(h, seconds=7)
            turn = self.cut_events(h)[0]['turn_id']
            await h.advance(4)                                   # the page held it, waiting for a pause
            await h.cut_in_report(turn, 'started')
            await h.advance(.3)
            playing = h.state.get('cut_in') is not None          # still playing: not taken for heard at once
            await h.cut_in_report(turn, 'yielded', heard='Hold on')
            await h.advance(.3)
            return playing, self.marks()
        playing, marks = self.play(scenario, proposals=[None])
        self.assertTrue(playing)
        self.assertIn('cut_in.yielded', marks)
        self.assertNotIn('cut_in.heard', marks)

    def test_going_on_after_a_cut_in_heard_after_they_finished_keeps_what_they_had_said(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on, that would delete your only backup. Go on.']}
            sequence = await self.talking(h, seconds=7)
            turn = self.cut_events(h)[0]['turn_id']
            first = h.audio('rest')
            await h.candidate('u', first, sequence=sequence, final=True)        # they finish while it is held...
            await h.advance(.5)
            await self.heard(h, turn)                                           # ...it plays and is heard...
            await h.advance(1)
            await h.candidate('w', h.audio('more'), final=True)                 # ...and they go on within the hand-back moment
            await h.settle()
            replies = [a for a in h.answers if a.get('audio') and cut_in.ASKED not in str(a.get('system'))]
            return [first in (a.get('earlier_audio') or []) or a.get('audio') == first for a in replies], h.state.get('handback')
        carried, handback = self.play(scenario, proposals=[None])
        self.assertTrue(carried and carried[-1])          # the answer to what they added also hears what they had said
        self.assertFalse(handback)

    def test_stopping_voice_leaves_no_hand_back_behind(self):
        async def scenario(h):
            h.cut_in_text = {'speech': ['NOW: Hold on. Go on.']}
            sequence = await self.talking(h, seconds=7)
            await h.candidate('u', h.audio('rest'), sequence=sequence, final=True)
            await h.advance(.5)
            await h.handler._cancel(h.state)
            return h.state.get('handback'), h.state.get('cut_in')
        handback, current = self.play(scenario, proposals=[None])
        self.assertFalse(handback)
        self.assertIsNone(current)


if __name__ == '__main__':
    unittest.main()
