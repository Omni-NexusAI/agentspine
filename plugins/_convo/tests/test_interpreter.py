"""Live translation, stage 2: captions (helpers/convo_interpreter.py, 2026-11-29). The instructions, the reading of the three lines and
the two languages on their own; then on the behaviour harness (scripted model, page and virtual clock): started by voice or from the
panel in the next quiet moment, each piece translated in order (joined when they pile up), shown as captions, nothing a turn while it is
on, stopped, refused when the model would be someone else's without consent. Never a real model's translation."""
import asyncio
import importlib
import importlib.util
import unittest
from pathlib import Path

if __package__:
    from .behavior_harness import SPEAK_PLAIN, Harness, run_virtual, script
else:
    from behavior_harness import SPEAK_PLAIN, Harness, run_virtual, script

interpreter = importlib.import_module('plugins._convo.helpers.convo_interpreter')
metrics = importlib.import_module('plugins._convo.helpers.convo_metrics')
_spec = importlib.util.spec_from_file_location('translation_measure', Path(__file__).resolve().parent / 'translation' / 'measure.py')
measure = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(measure)

TRANSLATE = {'type': 'tool.proposal', 'name': 'translate', 'arguments': {'languages': 'English and Spanish'}}
FIRST = [('USER: translate for us\nLANGUAGE: English\nAll right.', .1)]


class Instructions(unittest.TestCase):
    def test_the_model_is_asked_exactly_what_was_measured(self):
        self.assertEqual(interpreter.system_text('English', 'Spanish'), measure.system_text('English', 'Spanish'))
        before = [{'heard': 'hola', 'say': 'hello'}, {'heard': '', 'say': ''}]
        self.assertEqual(interpreter.context_text(before), measure.context_text(before))
        for text in ('LANGUAGE: Spanish\nHEARD: hola\nSAY: hello', '**Language:** de\nHeard: Guten\nSay: ...', 'garbage'):
            self.assertEqual(interpreter.parse(text), measure.parse(text))

    def test_two_languages_from_any_wording(self):
        self.assertEqual(interpreter.pair('English and Spanish'), ('English', 'Spanish'))
        self.assertEqual(interpreter.pair('between de and ja'), ('German', 'Japanese'))
        self.assertEqual(interpreter.pair('to Spanish', mine='English'), ('English', 'Spanish'))
        self.assertEqual(interpreter.pair('Español, English'), ('Spanish', 'English'))
        self.assertIsNone(interpreter.pair('to English', mine='English'))
        self.assertIsNone(interpreter.pair('Klingon and Elvish'))
        self.assertEqual((interpreter.language('pt-BR'), interpreter.language('mandarin'), interpreter.language('')), ('Portuguese', 'Chinese', ''))

    def test_pieces_that_pile_up_are_joined_and_none_is_dropped(self):
        async def run():
            joined = []
            found = interpreter.Interpreter('English', 'Spanish', join=lambda earlier, last: joined.append((earlier, last)) or 'all')
            for clip in ('a', 'b', 'c'):
                found.add(clip)
            first = await found.next()
            found.add('d')
            return first, await found.next(), joined
        first, second, joined = asyncio.run(run())
        self.assertEqual(first, ('all', 3))
        self.assertEqual(second, ('d', 1))
        self.assertEqual(joined, [(['a', 'b'], 'c')])


class Loop(unittest.TestCase):
    def setUp(self):
        metrics.LOG.reset()
        self.addCleanup(metrics.LOG.reset)

    def play(self, scenario, **options):
        options.setdefault('classifier', {'ask': script(SPEAK_PLAIN, .2)})
        options.setdefault('default', SPEAK_PLAIN)
        options.setdefault('model_deltas', FIRST)
        options.setdefault('proposals', [TRANSLATE, None])

        async def run():
            h = await Harness.create(**options)
            try:
                return await scenario(h)
            finally:
                await h.close()
        return run_virtual(run())

    @staticmethod
    async def asked_by_voice(h):
        await h.candidate('t', h.audio('ask'), final=True)
        await h.settle()
        for _, payload in h.events('audio.phrase'):          # the page reports the reply heard...
            if payload['phrase_id'] in h.state['phrases']:
                await h.playback(payload['turn_id'], payload['phrase_id'])
        await h.advance(3)                                    # ...and the next quiet moment starts it

    @staticmethod
    def states(h):
        return [(p.get('on'), p.get('mine'), p.get('theirs')) for _, p in h.events('interpret.state')]


class Captions(Loop):
    def test_asked_by_voice_it_starts_in_the_next_quiet_moment_and_translates_each_piece(self):
        async def scenario(h):
            await self.asked_by_voice(h)
            started = self.states(h)
            h.interpret_text = ['LANGUAGE: Spanish\nHEARD: ¿Dónde está la estación?\nSAY: Where is the station?',
                                'LANGUAGE: English\nHEARD: Two streets down\nSAY: Dos calles más abajo']
            await h.piece(h.audio('p1', seconds=2))
            await h.advance(1)
            await h.piece(h.audio('p2', seconds=2))
            await h.advance(1)
            pieces = [p for _, p in h.events('interpret.piece')]
            reads = h.interpret_reads
            return started, pieces, reads
        started, pieces, reads = self.play(scenario)
        self.assertEqual(started, [(True, 'English', 'Spanish')])
        self.assertEqual([(p['language'], p['say'], p['seq']) for p in pieces], [('Spanish', 'Where is the station?', 1), ('English', 'Dos calles más abajo', 2)])
        self.assertTrue(all(read.get('audio') for read in reads))
        self.assertIn('This is the first piece.', reads[0]['system'])
        self.assertIn('Heard: ¿Dónde está la estación?', reads[1]['system'])          # the piece before, as text
        self.assertEqual((reads[0]['history'], reads[0]['allow_tools']), ([], False))

    def test_while_it_is_on_nothing_is_a_turn_and_after_stop_the_conversation_is_as_before(self):
        async def scenario(h):
            await self.asked_by_voice(h)
            answers = len(h.answers)
            refused = await h.candidate('u', h.audio('more'), final=True)
            await h.advance(1)
            during = len([a for a in h.answers[answers:] if a.get('audio')])
            stopped = await h.interpret('stop')
            await h.advance(.5)
            h.model_deltas = [('USER: hello again\nLANGUAGE: English\nHello.', .1)]
            await h.candidate('v', h.audio('again'), final=True)
            await h.settle()
            replies = [a for a in h.answers[answers:] if a.get('audio')]          # (upkeep in the quiet moments is not a reply)
            return refused, during, stopped, self.states(h)[-1], len(replies)
        refused, during, stopped, last, after = self.play(scenario)
        self.assertEqual(refused.get('interpreting'), True)
        self.assertEqual(during, 0)
        self.assertEqual(stopped.get('stopped'), True)
        self.assertEqual(last[0], False)
        self.assertGreaterEqual(after, 1)                # answered again, as any turn

    def test_started_from_the_panel_with_two_languages(self):
        async def scenario(h):
            bad = await h.interpret('start', mine='English', theirs='English')
            good = await h.interpret('start', mine='en', theirs='ja')
            await h.advance(3)
            return bad, good, self.states(h)
        bad, good, states = self.play(scenario, proposals=[None])
        self.assertFalse(bad['ok'])
        self.assertTrue(good['ok'])
        self.assertEqual(states, [(True, 'English', 'Japanese')])

    def test_pieces_said_while_one_is_translated_are_joined(self):
        async def scenario(h):
            await self.asked_by_voice(h)
            h.interpret_delay = 3.0
            for index in range(4):
                await h.piece(h.audio('p%d' % index, seconds=2))
                await h.advance(.5)
            await h.advance(10)
            return [p.get('joined') for _, p in h.events('interpret.piece')]
        joined = self.play(scenario)
        self.assertEqual(sum(joined), 4)                 # every piece translated...
        self.assertLess(len(joined), 4)                  # ...the ones that waited, together

    def test_someone_elses_model_needs_the_consent_of_its_own(self):
        remote = {'roles': {'conversation': {'url': 'https://models.example.com/v1', 'remote': True}}}

        async def scenario(h):
            refused = await h.interpret('start', mine='English', theirs='Spanish')
            return refused, self.states(h)
        refused, states = self.play(scenario, proposals=[None], config=remote)
        self.assertFalse(refused['ok'])
        self.assertIn('outside your network', refused['message'])
        self.assertEqual(states, [])

    def test_unclear_languages_are_asked_about_not_guessed(self):
        async def scenario(h):
            await self.asked_by_voice(h)
            return self.states(h), [p for p in h.answers if 'two languages were not clear' in str(p)]
        states, follow = self.play(scenario, proposals=[{'type': 'tool.proposal', 'name': 'translate', 'arguments': {'languages': 'Klingon'}}, None])
        self.assertEqual(states, [])
        self.assertTrue(follow)


if __name__ == '__main__':
    unittest.main()
