import asyncio
import unittest
from unittest.mock import patch

import app.main as service


class LifecycleTests(unittest.TestCase):
    def test_load_once_and_release(self):
        async def exercise():
            with patch.object(service, 'ReferenceEvaluator', wraps=service.ReferenceEvaluator) as evaluator:
                async with service.lifespan(service.app):
                    self.assertIsNotNone(service.app.state.evaluator)
                    self.assertEqual(evaluator.call_count, 1)
                self.assertIsNone(service.app.state.evaluator)
        asyncio.run(exercise())

    def test_bad_hash_prevents_start(self):
        async def exercise():
            with patch.object(service, 'MODEL_SHA256', 'incorrect'):
                with self.assertRaisesRegex(RuntimeError, 'SHA-256 mismatch'):
                    async with service.lifespan(service.app):
                        self.fail('startup must not complete')
        asyncio.run(exercise())
