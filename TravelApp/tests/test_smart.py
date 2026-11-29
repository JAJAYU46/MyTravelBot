import unittest
from unittest.mock import patch

from backend.media import media_rows, scan
from backend.sampling import analyze_library
from backend.smart import enhance, SmartModel
from tests import test_media


class SmartTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp
    image = test_media.MediaTests.image

    def test_cpu_inference_cache_and_fallback(self):
        try:
            import onnx
            import onnxruntime
            from onnx import TensorProto, helper
        except ImportError:
            self.skipTest("Install ONNX and ONNX Runtime to test Smart Mode.")
        self.image(self.source / "scene.jpg")
        project = self.store.project(folders=[self.source])
        scan(self.store, project["id"])
        items, _ = analyze_library(self.store, media_rows(self.store, project["id"]))
        graph = helper.make_graph(
            [helper.make_node("GlobalAveragePool", ["rgb"], ["embedding"])], "test-vision",
            [helper.make_tensor_value_info("rgb", TensorProto.FLOAT, [None, 3, 24, 24])],
            [helper.make_tensor_value_info("embedding", TensorProto.FLOAT, [None, 3, 1, 1])])
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], ir_version=8)
        destination = self.store.data / "vision.onnx"
        onnx.save(model, destination)
        with patch("backend.smart.config", return_value={
            "smart_model": str(destination), "smart_labels": ["red", "green", "blue"],
        }):
            result, warnings = enhance(self.store, items)
            self.assertEqual(warnings, [])
            self.assertEqual(len(result[0]["smart"]["embedding"]), 3)
            with patch.object(SmartModel, "infer", side_effect=AssertionError("already cached")):
                self.assertEqual(enhance(self.store, items), (result, []))
        with patch("backend.smart.config", return_value={"smart_model": "missing.onnx"}):
            self.assertTrue(enhance(self.store, items)[1])
