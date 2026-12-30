import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from .diagnostics import error_info, log_failure, startup_probe


class DiagnosticsTests(unittest.TestCase):
    def test_provider_error_is_classified_without_echoing_sensitive_message(self):
        class ProviderError(Exception):
            status_code = 429
            code = 'insufficient_quota'
            param = 'private-user-text'
        error = ProviderError('fake-secret-credential and private cooking conversation')
        stream = io.StringIO()
        with redirect_stdout(stream):
            info=log_failure(error,'Plan')
        self.assertEqual(info['category'],'quota')
        self.assertIsNone(info['param'])
        self.assertNotIn('private-user-text',stream.getvalue())
        self.assertNotIn('fake-secret',stream.getvalue())
        self.assertEqual(json.loads(stream.getvalue())['code'],'insufficient_quota')

    def test_auth_model_schema_and_timeout_have_distinct_actions(self):
        for status,code,category in [(401,'invalid_api_key','authentication'),
                (404,'model_not_found','model_access'),(400,'invalid_json_schema','request_format')]:
            error=Exception('do not disclose');error.status_code=status;error.code=code
            self.assertEqual(error_info(error)['category'],category)
        self.assertEqual(error_info(TimeoutError())['category'],'timeout')

    def test_synthetic_probe_runs_once_and_only_with_explicit_id(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'YUJIA_STARTUP_PROBE_ID':'test-only'}), \
                patch('backend.model.Model') as model, redirect_stdout(io.StringIO()):
            startup_probe(Path(tmp),'openai');startup_probe(Path(tmp),'openai')
            self.assertEqual(model.return_value.plan.call_count,1)
            context=model.return_value.plan.call_args.args[0]
            self.assertEqual(context['recentMessages'],[])
            self.assertEqual(context['acceptedReferences'],[])


if __name__=='__main__':
    unittest.main()
