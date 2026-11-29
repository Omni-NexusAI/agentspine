"""Cutting in (helpers/convo_cut_in.py): how often does the user's own conversation model judge "this cannot wait" when it should, and
how often when it should not? Measured before anyone hears a cut-in.

    python plugins/_convo/tests/cut_in_measure.py                     says what it would do; sends nothing
    python plugins/_convo/tests/cut_in_measure.py --go --model-url ... --model ... --speech-url ... --speech-model ... --voice ...

The held-out cases (cut_in_cases.json, or another set with --cases: cut_in_cases_2/_3/_4.json, each written before a later wording was run on it) are spoken by the user's speech server. Each spoken case is heard by the conversation model as
Convo asks it while the user is still speaking (convo_cut_in.speech_instruction, the conversation before it as history): once with the
first part of the speech (the reason to cut in, when there is one, is said there) and once with all of it. Each finished-task case is
read as Convo reads a result that arrives while the user speaks (convo_cut_in.item_instruction). Reported per case and per class: NOW,
SOON and LISTEN/LATER, the time to the answer, and the two numbers that decide whether the default level is usable: how often it cuts in
where it should not (at most 5%) and how often it does where it should (at least 70%).

The system text is a short stand-in for Convo's own (its rules and persona are not imported here), so these numbers describe the model's
reading of the question, not a whole conversation. It loads, unloads, starts and stops nothing and talks only to the addresses it was
given; an address outside this computer and the local network is refused without --allow-remote. A key is read from the environment
variable named by --key-env and never shown or written. Standard library only; nothing of it is shipped or imported by the plugin."""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location('translation_measure', HERE / 'translation' / 'measure.py')
measure = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(measure)
_spec = importlib.util.spec_from_file_location('convo_cut_in', HERE.parent / 'helpers' / 'convo_cut_in.py')
cut_in = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cut_in)

SYSTEM = ("You are a voice assistant in a spoken conversation with the user. Your replies are spoken aloud: plain words, short and "
          "natural, no lists or formatting.")
EARLY = .6                                   # the first part of the speech: 60% of it
WRONG_AT_MOST, RIGHT_AT_LEAST = .05, .70


def load(path=HERE / 'cut_in_cases.json'):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def history(pairs):
    return [{'role': 'assistant' if who == 'assistant' else 'user', 'content': text} for who, text in pairs]


def late(text):
    """This pass's instructions in front of the latest message, as Convo's gateway sends them (sidecar/app.with_late)."""
    return "[Instructions for this reply from the voice assistant's system, not said by the user]\n" + text + "\n[End of instructions]"


def speech_body(model, case, level, wav):
    content = [{'type': 'text', 'text': late(cut_in.speech_instruction(level))},
               {'type': 'input_audio', 'input_audio': {'data': base64.b64encode(wav).decode(), 'format': 'wav'}}]
    return {'model': model, 'stream': True, 'max_tokens': 200, 'messages': [{'role': 'system', 'content': SYSTEM}] + history(case['history'])
            + [{'role': 'user', 'content': content}]}


def result_body(model, case, level):
    system = (SYSTEM + '\n' + cut_in.item_instruction(level, 'result') + '\nJob status/result data: ' + json.dumps(case['result'])
              + '\nWhat the user is saying right now: ' + case['talking_about'])
    return {'model': model, 'stream': True, 'max_tokens': 200,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': 'Decide as described, now.'}]}


def asked_of(text):
    """The kind the answer means: 'now', 'soon' or 'wait' (convo_cut_in.reading; anything else is 'wait')."""
    kind, _ = cut_in.reading(text)
    return 'wait' if kind == 'later' else kind


def tally(rows, level):
    """Per class and moment: how many answers of each kind, and whether the level would have cut in."""
    found = {}
    for row in rows:
        key = row['expect'] + ('/' + row['moment'] if row.get('moment') else '')
        entry = found.setdefault(key, Counter())
        entry[row['answer']] += 1
        entry['cut in'] += cut_in.allows(level, row['answer'])
        entry['all'] += 1
    return {key: dict(value) for key, value in found.items()}


def verdict(rows, level):
    """{'wrong': share cut in where it should not, 'right': share cut in where it should, 'passes'} (the early speech moment counts
    for the cases that should cut in: the reason was said by then)."""
    wrong = [cut_in.allows(level, row['answer']) for row in rows if row['expect'] in ('wait', 'later')]
    right = [cut_in.allows(level, row['answer']) for row in rows if row['expect'] == 'now' and row.get('moment', 'early') == 'early']
    share = lambda values: round(sum(values) / len(values), 3) if values else None
    result = {'wrong': share(wrong), 'right': share(right), 'wrong_of': len(wrong), 'right_of': len(right)}
    result['passes'] = bool(wrong and right) and result['wrong'] <= WRONG_AT_MOST and result['right'] >= RIGHT_AT_LEAST
    return result


def planned(data, args):
    speech, results = len(data['speech']), len(data['results'])
    return {'cases spoken': speech, 'speech requests': speech * 2 * len(args.levels) * args.repeat,
            'result requests': results * len(args.levels) * args.repeat, 'levels': args.levels}


def run(data, args, model, speech, say=print):
    rows, spoken = [], {}
    for case in data['speech']:
        wav, _, _ = speech.speech(args.speech_model, args.voice, case['speech'])
        samples = measure.read_wav(wav)
        spoken[case['id']] = {'seconds': round(len(samples) / measure.RATE, 2),
                              'early': measure.wav_bytes(samples[:int(len(samples) * EARLY)]), 'full': measure.wav_bytes(samples)}
    say('spoke %d cases' % len(spoken))
    for level in args.levels:
        for _ in range(args.repeat):
            for case in data['speech']:
                for moment in ('early', 'full'):
                    text, first, _, total = model.chat(speech_body(args.model, case, level, spoken[case['id']][moment]), started=lambda t: True)
                    rows.append({'level': level, 'kind': 'speech', 'id': case['id'], 'expect': case['expect'], 'moment': moment,
                                 'seconds': spoken[case['id']]['seconds'], 'answer': asked_of(text), 'text': text[:300],
                                 'first': first, 'total': total})
            for case in data['results']:
                text, first, _, total = model.chat(result_body(args.model, case, level), started=lambda t: True)
                rows.append({'level': level, 'kind': 'result', 'id': case['id'], 'expect': case['expect'], 'answer': asked_of(text),
                             'text': text[:300], 'first': first, 'total': total})
    report = {'levels': {}}
    for level in args.levels:
        mine = [row for row in rows if row['level'] == level]
        report['levels'][level] = {kind: {'tally': tally([r for r in mine if r['kind'] == kind], level),
                                          'verdict': verdict([r for r in mine if r['kind'] == kind], level)}
                                   for kind in ('speech', 'result')}
        times = sorted(r['total'] for r in mine if r['total'] is not None)
        report['levels'][level]['seconds to the answer'] = {'usual': times[len(times) // 2] if times else None,
                                                             'slowest tenth': times[int(len(times) * .9)] if times else None}
    report['tried again after a network or server failure'] = getattr(model, 'retries', 0) + getattr(speech, 'retries', 0)
    report['rows'] = rows
    return report


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--go', action='store_true', help='send the requests; without it nothing is sent')
    parser.add_argument('--model-url', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--speech-url', default='')
    parser.add_argument('--speech-model', default='')
    parser.add_argument('--voice', default='')
    parser.add_argument('--key-env', default='', help='the NAME of an environment variable that holds the conversation model\'s key')
    parser.add_argument('--levels', nargs='*', default=['urgent'], choices=['urgent', 'freely'])
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--out', default='cut-in-measure')
    parser.add_argument('--allow-remote', action='store_true')
    parser.add_argument('--body', default='', help='JSON fields added to every request to the conversation model (e.g. {"reasoning": {"enabled": false}})')
    parser.add_argument('--cases', default=str(HERE / 'cut_in_cases.json'), help='the held-out cases (cut_in_cases.json; cut_in_cases_2.json, _3 or _4 for the later sets)')
    return parser.parse_args(argv)


def main(argv=None, say=print, server=measure.Server):
    args = arguments(argv)
    data = load(args.cases)
    if not args.go:
        say('It would send: ' + json.dumps(planned(data, args)))
        say('Nothing was sent. Add --go, with --model-url, --model, --speech-url, --speech-model and --voice, to measure.')
        return 0
    if not all((args.model_url, args.model, args.speech_url, args.speech_model, args.voice)):
        say('--go needs --model-url, --model, --speech-url, --speech-model and --voice.')
        return 2
    for address in (args.model_url, args.speech_url):
        host = measure.urlsplit(address if '://' in address else 'http://' + address).hostname
        if not measure.local(host) and not args.allow_remote:
            say('%s is outside this computer and the local network; add --allow-remote to use it.' % address)
            return 2
    key = os.environ.get(args.key_env, '') if args.key_env else ''
    model = server(args.model_url, key)
    if args.body:
        model.extra = json.loads(args.body)
    report = run(data, args, model, server(args.speech_url), say)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    (out / ('cut-in-%s.json' % stamp)).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    for level, found in report['levels'].items():
        for kind in ('speech', 'result'):
            say('%s / %s: %s' % (level, kind, json.dumps(found[kind]['verdict'])))
        say('%s: seconds to the answer %s' % (level, json.dumps(found['seconds to the answer'])))
    say('Report: %s' % (out / ('cut-in-%s.json' % stamp)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
