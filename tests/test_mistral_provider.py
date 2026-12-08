import unittest
from unittest.mock import Mock, patch

import agent


class MistralPrimaryProviderTests(unittest.TestCase):
    def setUp(self):
        self.old_mistral_key = agent.MISTRAL_API_KEY if hasattr(agent, 'MISTRAL_API_KEY') else None
        self.old_groq_key = agent.GROQ_API_KEY
        agent.MISTRAL_API_KEY = 'mistral-test-key'
        agent.GROQ_API_KEY = 'groq-test-key'
        self.usage_patcher = patch.object(agent.API_USAGE, 'record_token_usage')
        self.mock_usage = self.usage_patcher.start()

    def tearDown(self):
        agent.MISTRAL_API_KEY = self.old_mistral_key or ''
        agent.GROQ_API_KEY = self.old_groq_key
        self.usage_patcher.stop()

    @patch('agent.http_post_with_retry')
    def test_text_uses_mistral_first_and_does_not_call_groq_on_success(self, post):
        response = Mock()
        response.json.return_value = {
            'choices': [{'message': {'content': 'MISTRAL_TEXT_OK'}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15},
        }
        post.return_value = response
        result = agent.call_groq('system', 'question')
        self.assertEqual(result, 'MISTRAL_TEXT_OK')
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[0], 'https://api.mistral.ai/v1/chat/completions')
        self.mock_usage.assert_called_once_with('mistral', response.json.return_value['usage'], model=agent.MISTRAL_TEXT_MODEL, operation='text_analysis')

    @patch('agent.http_post_with_retry')
    def test_vision_uses_mistral_first_and_keeps_image_blocks(self, post):
        response = Mock()
        response.json.return_value = {'choices': [{'message': {'content': 'MISTRAL_VISION_OK'}}]}
        post.return_value = response
        result = agent.call_groq_vision('system', 'describe', ['YWJj'])
        self.assertEqual(result, 'MISTRAL_VISION_OK')
        payload = post.call_args.kwargs['json_payload']
        self.assertEqual(payload['model'], agent.MISTRAL_VISION_MODEL)
        self.assertEqual(payload['messages'][1]['content'][1]['image_url']['url'], 'data:image/png;base64,YWJj')

    @patch('agent.http_post_with_retry')
    def test_mistral_failure_falls_back_to_groq_for_text(self, post):
        fallback = Mock()
        fallback.json.return_value = {'choices': [{'message': {'content': 'GROQ_FALLBACK'}}], 'usage': {'total_tokens': 7}}
        post.side_effect = [None, fallback]
        result = agent.call_groq('system', 'question')
        self.assertEqual(result, 'GROQ_FALLBACK')
        self.assertEqual(post.call_count, 2)
        self.assertIn('api.mistral.ai', post.call_args_list[0].args[0])
        self.assertIn('api.groq.com', post.call_args_list[1].args[0])

    @patch('agent.http_post_with_retry')
    def test_missing_mistral_key_uses_groq_fallback(self, post):
        agent.MISTRAL_API_KEY = ''
        fallback = Mock()
        fallback.json.return_value = {'choices': [{'message': {'content': 'GROQ_FALLBACK'}}]}
        post.return_value = fallback
        self.assertEqual(agent.call_groq('system', 'question'), 'GROQ_FALLBACK')
        self.assertIn('api.groq.com', post.call_args.args[0])

    @patch('agent.http_post_with_retry')
    def test_mistral_failure_falls_back_to_groq_for_vision(self, post):
        fallback = Mock()
        fallback.json.return_value = {'choices': [{'message': {'content': 'GROQ_VISION'}}]}
        post.side_effect = [None, fallback]
        result = agent.call_groq_vision('system', 'describe', ['YWJj'])
        self.assertEqual(result, 'GROQ_VISION')
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.kwargs['json_payload']['model'], agent.GROQ_VISION_MODEL)


if __name__ == '__main__':
    unittest.main()
