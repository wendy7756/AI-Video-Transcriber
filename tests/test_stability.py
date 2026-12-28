"""Offline regression tests for multi-track videos and concurrent inference."""
import asyncio
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from transcriber import Transcriber
from video_processor import audio_tracks, media_format


class DecoderTests(unittest.TestCase):
    def test_whisper_can_decode_pcm(self):
        import tempfile
        import wave
        from faster_whisper.audio import decode_audio
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "sample.wav")
            with wave.open(path, "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", ""))
                f.writeframes(bytes(32000))
            self.assertEqual(len(decode_audio(path)), 16000)


class TrackTests(unittest.TestCase):
    def test_every_fallback_keeps_selected_language(self):
        for height in (None, 720):
            for fmt in media_format("en-US", height).split("/"):
                self.assertIn("[language=en-US]", fmt.split("+")[-1])
        with self.assertRaises(ValueError):
            media_format("en]/best")

    def test_multiple_encodings_and_original_flag(self):
        with patch("video_processor.yt_dlp.YoutubeDL") as factory:
            factory.return_value.__enter__.return_value.extract_info.return_value = {
                "formats": [
                    {"language": "fr", "acodec": "opus"},
                    {"language": "fr", "acodec": "aac", "format_note": "French original"},
                    {"language": "en", "acodec": "opus"},
                    {"language": "de", "acodec": "none"},
                ]}
            self.assertEqual(audio_tracks("test"), [
                {"code": "fr", "original": True}, {"code": "en", "original": False}])


class InferenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_language_is_per_task(self):
        shared = Transcriber()
        async def job(lang):
            shared.last_detected_language = lang
            await asyncio.sleep(0)
            return shared.get_detected_language()
        self.assertEqual(await asyncio.gather(job("fr"), job("ja")), ["fr", "ja"])

    async def test_lazy_inference_off_event_loop(self):
        shared = Transcriber()
        loop_thread = threading.get_ident()
        def chunks():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            yield SimpleNamespace(start=0, end=1, text="sample")
        info = SimpleNamespace(language="en", language_probability=1)
        shared.model = SimpleNamespace(transcribe=lambda *a, **kw: (chunks(), info))
        self.assertIn("sample", await shared.transcribe(__file__))
