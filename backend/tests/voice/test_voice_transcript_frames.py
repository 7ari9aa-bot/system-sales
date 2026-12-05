"""The call screen reads what was heard.

The socket carried audio only, so the browser showed an orb and the caller had no way to see what
the assistant thought it heard. A spoken turn now sends two JSON text frames on the same socket:
the transcript the model delegated, and the answer that was produced.
"""

from __future__ import annotations

from app.modules.voice.application.browser_call import _tell


class _Recorder:
    def __init__(self, *, fail: bool = False) -> None:
        self.frames: list[dict] = []
        self._fail = fail

    async def __call__(self, event: dict) -> None:
        if self._fail:
            raise RuntimeError("socket is gone")
        self.frames.append(event)


class TestTranscriptFrames:
    async def test_the_heard_line_is_told_as_a_transcript_frame(self) -> None:
        recorder = _Recorder()

        await _tell(recorder, "user", "كام قميص اتباع النهاردة؟")

        assert recorder.frames == [
            {
                "type": "transcript",
                "status": "final",
                "role": "user",
                "text": "كام قميص اتباع النهاردة؟",
            }
        ]

    async def test_the_answer_carries_its_own_role(self) -> None:
        recorder = _Recorder()

        await _tell(recorder, "assistant", "اتباع 12 قميص.")

        assert recorder.frames[0]["role"] == "assistant"
        assert recorder.frames[0]["type"] == "transcript"

    async def test_a_silent_turn_sends_nothing(self) -> None:
        recorder = _Recorder()

        await _tell(recorder, "user", "   ")
        await _tell(recorder, "assistant", "")

        assert recorder.frames == []

    async def test_a_broken_socket_never_breaks_the_answer(self) -> None:
        # الإجابة اللي المتصل سامعها أهم من السطر اللي بيتكتب.
        await _tell(_Recorder(fail=True), "assistant", "اتباع 12 قميص.")

    async def test_a_call_with_no_screen_behind_it_is_fine(self) -> None:
        await _tell(None, "user", "أي كلام")
