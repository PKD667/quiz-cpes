"""Provider contracts; no keys, network or GPU required."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).parent))
import app as A


class ProviderTests(unittest.TestCase):
    def test_quote_copy_check_preserves_word_boundaries(self):
        quote = 'La dérivée de la solution au point fixe donne le critère local.'
        self.assertTrue(A.run_copied('Que signifie « dérivée de la solution au point fixe donne » ?', quote))
        self.assertFalse(A.run_copied('Quel critère détermine la stabilité locale ?', quote))
        self.assertIsNotNone(A.REF_RE.search("Quel objet est étudié dans ce cours ?"))

    def test_questions_only_use_free_models_and_verdict_stays_local(self):
        local = Mock()
        for model in ('meta/muse-ember-1.1', 'https://openrouter.ai', 'openrouter/free/other'):
            with self.assertRaises(ValueError):
                A.OpenRouterGenerator([model], 'fixture', local)
        models = ['meta/muse-ember-1.1:free', 'openrouter/free']
        gen = A.OpenRouterGenerator(models, 'fixture', local)
        gen.opener.open = Mock(return_value=io.BytesIO(
            b': waiting\n\ndata: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n'))
        self.assertEqual(list(gen.call_stream([{'role': 'user', 'content': 'sample fiche'}])), ['hello'])
        req = gen.opener.open.call_args.args[0]
        payload = json.loads(req.data)
        self.assertEqual(req.full_url, 'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(req.get_header('Authorization'), 'Bearer fixture')
        self.assertEqual(payload['models'], models)
        self.assertEqual(payload['provider']['max_price'], {'prompt': 0, 'completion': 0, 'request': 0})
        self.assertTrue(payload['provider']['require_parameters'])
        self.assertEqual(payload['reasoning'], {'max_tokens': 1024, 'exclude': True})
        gen.bilan_line(1, 2, [('student outcome', 'course', [3])])
        local.bilan_line.assert_called_once_with(1, 2, [('student outcome', 'course', [3])])
        gen.opener.open.assert_called_once()

    def test_no_reasoning_retry_before_text_only(self):
        gen = A.OpenRouterGenerator(['openrouter/free'], 'fixture', Mock())
        valid = io.BytesIO(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n')
        gen.opener.open = Mock(side_effect=[io.BytesIO(b'data: [DONE]\n'), valid])
        self.assertEqual(list(gen.call_stream([])), ['ok'])
        requests = [json.loads(c.args[0].data) for c in gen.opener.open.call_args_list]
        self.assertEqual(requests[1]['reasoning'], {'enabled': False})
        self.assertEqual(requests[0]['models'], requests[1]['models'])
        gen.opener.open = Mock(return_value=io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\ndata: {"error":{}}\n\ndata: not JSON\n'))
        parts = gen.call_stream([])
        self.assertEqual(next(parts), 'partial')
        with self.assertRaises(A.Upstream):
            next(parts)
        gen.opener.open.assert_called_once()

    def test_jev_endpoint_request_and_grade_thresholds(self):
        g = A.DecisionGrader('http://192.168.1.103:8093')
        for full, compatible, expected in ((.94, .62, (True, False)), (.939, .62, (False, True)), (1, .619, (False, False))):
            with self.subTest(full=full, compatible=compatible):
                g.opener.open = Mock(return_value=io.BytesIO(json.dumps(
                    {'results': [{'probabilities': {'true': p}} for p in (full, compatible)]}).encode()))
                result = g.grade('question', 'answer', ['target'])
                req = g.opener.open.call_args.args[0]
                self.assertEqual(req.full_url, 'http://192.168.1.103:8093/v1/decide')
                self.assertEqual(json.loads(req.data), {'state': 'Question : question\nRéponse attendue : target\nRéponse de l\'étudiant : answer',
                                                       'questions': g.questions})
                self.assertEqual((result['ok'], result['close']), expected)
        for url in ('https://openrouter.ai:443', 'http://8.8.8.8:8080', 'http://localhost:8093', 'http://127.0.0.1:8093/more'):
            with self.assertRaises(ValueError):
                A.DecisionGrader(url)

    def test_malformed_grade_is_unavailable_not_wrong(self):
        g = A.DecisionGrader('http://127.0.0.1:8093')
        for probs in ([], [0.8], [1.01, 0.3], [True, 1], [float('nan'), 1]):
            g.opener.open = Mock(return_value=io.BytesIO(json.dumps(
                {'results': [{'probabilities': {'true': p}} for p in probs]}).encode()))
            with self.assertRaises(A.Upstream):
                g.grade('question', 'answer', ['target'])

    def test_grade_does_not_bypass_jev_with_negation_or_minus_sign(self):
        grader = Mock()
        app = A.App(None, None, None, None, grader=grader)
        app.find = Mock(return_value=({}, {'type': 'input', 'prompt': 'Quel est le signe ?', 'accept': ['1']}))
        self.assertTrue(app.grade({'id': 'example', 'answer': '1'})['ok'])
        grader.grade.assert_not_called()
        grader.grade.return_value = {'ok': False}
        self.assertFalse(app.grade({'id': 'example', 'answer': 'pas 1, mais -1'})['ok'])
        self.assertFalse(app.grade({'id': 'example', 'answer': '-1'})['ok'])
        self.assertEqual(grader.grade.call_count, 2)


if __name__ == '__main__':
    unittest.main()
