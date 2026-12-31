"""OpenCode public model catalog filtering tests."""
import unittest
from unittest.mock import Mock, patch

from benchmarks.model_catalog import discover_free_models, parse_catalog


class ModelCatalogTests(unittest.TestCase):
    def test_only_active_free_chat_models_are_selected_and_modalities_are_kept(self):
        payload = {"data": [
            {"id": "beam-contributor", "name": "Beam Contributor", "type": "chat",
             "modalities": {"input": ["text"]}, "capabilities": {"structured_output": True},
             "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
            {"id": "iceman-contributor-free", "name": "Iceman", "type": "chat",
             "modalities": {"input": ["text"]}, "capabilities": {},
             "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
            {"id": "muse-ember-1.1", "type": "chat", "modalities": {"input": ["text", "image/png"]},
             "cost": {"text": {"input": {"price": .07}, "output": {"price": .35}}}},
            {"id": "beam-free", "type": "chat", "status": "deprecated", "modalities": {"input": ["text"]},
             "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
        ]}
        models = parse_catalog(payload)
        self.assertEqual([item.model_id for item in models], ["beam-contributor", "iceman-contributor-free"])
        self.assertFalse(models[0].supports_image)
        self.assertFalse(models[1].structured_output)

    @patch("benchmarks.model_catalog.urllib.request.urlopen")
    def test_discovery_does_not_send_a_key(self, urlopen):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{"data": []}'
        urlopen.return_value = response
        self.assertEqual(discover_free_models(), ())
        request = urlopen.call_args.args[0]
        self.assertIsNone(request.get_header("Authorization"))


if __name__ == "__main__":
    unittest.main()
