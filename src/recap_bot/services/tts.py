import structlog
import edge_tts
from elevenlabs.client import AsyncElevenLabs

from recap_bot.config import settings

log = structlog.get_logger()

EDGE_TTS_VOICE = "ru-RU-SvetlanaNeural"


class TTSError(Exception):
    pass


async def synthesize(text: str) -> bytes:
    """ElevenLabs synthesis with the configured cloned voice."""
    if not settings.elevenlabs_api_key or not settings.elevenlabs_voice_id:
        raise TTSError(
            "ElevenLabs not configured (ELEVENLABS_API_KEY / ELEVENLABS_VOICE_ID missing)"
        )

    client = AsyncElevenLabs(api_key=settings.elevenlabs_api_key)
    try:
        audio_generator = client.text_to_speech.convert(
            voice_id=settings.elevenlabs_voice_id,
            text=text,
            model_id="eleven_multilingual_v2",
        )
        chunks: list[bytes] = []
        async for chunk in audio_generator:
            chunks.append(chunk)
        return b"".join(chunks)
    except Exception as e:
        log.error("elevenlabs call failed", error=str(e))
        raise TTSError(str(e)) from e


async def synthesize_edge(text: str) -> bytes:
    """Microsoft Edge TTS — free fallback, Russian neural voice."""
    try:
        communicate = edge_tts.Communicate(text, EDGE_TTS_VOICE)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)
    except Exception as e:
        log.error("edge-tts call failed", error=str(e))
        raise TTSError(str(e)) from e
