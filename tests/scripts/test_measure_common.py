"""scripts/measure_common.py: sondy ACTUAL_PROFILE bez ścieżek (# ATRAPA)."""

from __future__ import annotations

import json
import sys
import types

import measure_common as mc


def test_install_probes_records_providers_and_whisper_device(monkeypatch):
    # ATRAPA: fałszywe onnxruntime i faster_whisper
    class FakeSession:
        def __init__(self, path, *args, **kwargs):
            self.path = path

        def get_providers(self):
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]

    class FakeWhisper:
        def __init__(self, *args, **kwargs):
            self.device = kwargs.get("device", "cpu")

    ort = types.ModuleType("onnxruntime")
    ort.InferenceSession = FakeSession
    fw = types.ModuleType("faster_whisper")
    fw.WhisperModel = FakeWhisper
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "faster_whisper", fw)
    mc._PROBES_INSTALLED = False
    mc._ORT.clear()
    mc._CT2["device"] = None
    mc.install_probes()
    session = ort.InferenceSession(r"C:\secret\models\face_detection_yunet_2023mar.onnx")
    assert session.get_providers()[0] == "CUDAExecutionProvider"
    fw.WhisperModel("small", device="cuda", compute_type="int8_float16")
    payload = mc.actual_profile_payload("gpu")
    line = "ACTUAL_PROFILE " + json.dumps(payload, ensure_ascii=False)
    assert "face_detection_yunet_2023mar.onnx" in payload["ort"]
    assert payload["ort"]["face_detection_yunet_2023mar.onnx"][0] == "CUDAExecutionProvider"
    assert payload["ctranslate2"]["device"] == "cuda"
    assert payload["urzadzenie"] == "cuda"
    assert "C:\\secret" not in line
    assert "secret" not in line
    assert "\\" not in json.dumps(payload["ort"])


def test_cpu_session_is_not_reported_as_cuda(monkeypatch):
    # ATRAPA: sesja bez CUDA
    class FakeSession:
        def __init__(self, path, *args, **kwargs):
            pass

        def get_providers(self):
            return ["CPUExecutionProvider"]

    ort = types.ModuleType("onnxruntime")
    ort.InferenceSession = FakeSession
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.delitem(sys.modules, "faster_whisper", raising=False)
    mc._ORT.clear()
    mc._CT2["device"] = None
    mc._wrap_inference_session(ort)
    ort.InferenceSession("models/text.onnx")
    payload = mc.actual_profile_payload("gpu")
    assert payload["urzadzenie"] == "cpu"
    assert payload["urzadzenie"] != "cuda"
