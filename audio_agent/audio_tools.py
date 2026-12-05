import json
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from core.governance import agent_tool
from core.permissions import require_permission

load_dotenv()

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
AUDIO_ROOT = Path(
    os.getenv("CORA_AUDIO_ROOT", str(DEFAULT_ROOT))
).expanduser().resolve()
TRANSCRIPT_ROOT = Path(
    os.getenv("CORA_TRANSCRIPT_ROOT", str(AUDIO_ROOT / "_transcripts"))
).expanduser().resolve()

SUPPORTED_AUDIO_EXTENSIONS = {
    ".wav", ".mp3", ".m4a", ".mp4", ".aac",
    ".flac", ".ogg", ".opus", ".webm",
}

BLOCKED_PARTS = {".git", ".venv", "__pycache__", "node_modules"}


def _require_permission(action: str) -> None:
    require_permission("audio_agent", action)


def _safe_path(relative_path: str) -> Path:
    candidate = (AUDIO_ROOT / relative_path).resolve()

    if candidate != AUDIO_ROOT and AUDIO_ROOT not in candidate.parents:
        raise ValueError("Accesso esterno alla cartella audio vietato.")

    relative = candidate.relative_to(AUDIO_ROOT)
    if any(part in BLOCKED_PARTS for part in relative.parts):
        raise ValueError("Cartella protetta.")

    return candidate


def _safe_transcript_path(filename: str) -> Path:
    TRANSCRIPT_ROOT.mkdir(parents=True, exist_ok=True)
    candidate = (TRANSCRIPT_ROOT / filename).resolve()

    if candidate != TRANSCRIPT_ROOT and TRANSCRIPT_ROOT not in candidate.parents:
        raise ValueError("Percorso di salvataggio trascrizione non consentito.")

    return candidate


def _format_timestamp(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


_loaded_whisper_configuration = None


def whisper_model():
    """Owner-chosen model from Modelli IA › Trascrizione, else the Docker setting."""
    try:
        from core.whisper_models import configured_path
        return configured_path()
    except ImportError:  # audio tools used outside Cora
        return os.getenv('CORA_WHISPER_MODEL', 'small')


def transcription_configuration():
    import json
    model = whisper_model()
    label = model
    try:
        manifest = json.loads((Path(model) / 'cora-model.json').read_text())
        label = manifest.get('model', model) if isinstance(manifest, dict) else model
        if not isinstance(label, str): label = model
    except (OSError, ValueError, TypeError):
        pass
    device = os.getenv('CORA_WHISPER_DEVICE', 'cpu')
    return dict(engine='Faster-Whisper', model=model, model_label=label, device=device,
                compute_type=os.getenv('CORA_WHISPER_COMPUTE_TYPE', 'int8' if device == 'cpu' else 'float16'),
                loaded=_loaded_whisper_configuration if _load_whisper_model.cache_info().currsize else None,
                machine='Macchina che esegue Cora; non il worker LLM',
                diarization_model=os.getenv('CORA_DIARIZATION_MODEL', '') or None)


@lru_cache(maxsize=1)
def _load_whisper_model():
    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError(
            "faster-whisper non è installato. Esegui: pip install faster-whisper"
        ) from error

    model_name = whisper_model()
    local_only = os.getenv('CORA_WHISPER_LOCAL_ONLY','false').lower()=='true'
    if local_only and not Path(model_name).is_dir():
        raise RuntimeError('Modello Whisper locale assente. Prepara il modello con deploy/manage.py audio-model prima della trascrizione.')
    if local_only and any(not (Path(model_name)/name).is_file() for name in ('model.bin','config.json','tokenizer.json')):
        raise RuntimeError('Modello Whisper locale incompleto: servono model.bin, config.json e tokenizer.json.')
    device = os.getenv("CORA_WHISPER_DEVICE", "cpu")
    compute_type = os.getenv(
        "CORA_WHISPER_COMPUTE_TYPE",
        "int8" if device == "cpu" else "float16",
    )

    model = WhisperModel(
        model_name,
        device=device,
        compute_type=compute_type,
        cpu_threads=max(1,min(64,int(os.getenv('CORA_WHISPER_CPU_THREADS','4')))),
        num_workers=1,
        local_files_only=local_only,
    )
    global _loaded_whisper_configuration
    _loaded_whisper_configuration = dict(model=model_name, device=device, compute_type=compute_type)
    return model


def _extract_diarization_tracks(diarization_result):
    diarization = getattr(
        diarization_result,
        "speaker_diarization",
        diarization_result,
    )

    tracks = []
    for turn, _, speaker in diarization.itertracks(yield_label=True):
        tracks.append({
            "start": float(turn.start),
            "end": float(turn.end),
            "speaker": str(speaker),
        })

    return tracks


def _run_local_diarization(
    audio_path: Path,
    expected_speakers: int,
):
    model_path = os.getenv("CORA_DIARIZATION_MODEL")

    if not model_path:
        return None, (
            "Diarizzazione non configurata. Imposta CORA_DIARIZATION_MODEL "
            "su un modello pyannote locale."
        )

    local_model = Path(model_path).expanduser().resolve()
    if not local_model.exists():
        return None, (
            f"Modello di diarizzazione locale non trovato: {local_model}"
        )

    try:
        from pyannote.audio import Pipeline
    except ImportError:
        return None, (
            "pyannote.audio non è installato; impossibile distinguere gli speaker."
        )

    try:
        pipeline = Pipeline.from_pretrained(str(local_model))
        result = pipeline(
            str(audio_path),
            num_speakers=max(1, expected_speakers),
        )
        return _extract_diarization_tracks(result), None
    except Exception as error:
        return None, f"Diarizzazione fallita: {error}"


def _speaker_for_segment(
    segment_start: float,
    segment_end: float,
    tracks: list[dict],
) -> str | None:
    best_speaker = None
    best_overlap = 0.0

    for track in tracks:
        overlap = max(
            0.0,
            min(segment_end, track["end"])
            - max(segment_start, track["start"]),
        )
        if overlap > best_overlap:
            best_overlap = overlap
            best_speaker = track["speaker"]

    return best_speaker


@agent_tool('audio_agent', capability='list_audio_files', actions=('list_audio',), effect='read', retry='safe')
def list_audio_files(
    directory: str = ".",
    recursive: bool = True,
) -> str:
    """Elenca i file audio locali accessibili all'Audio Agent."""
    try:
        _require_permission("list_audio")
        base = _safe_path(directory)

        if not base.exists() or not base.is_dir():
            return json.dumps({"status":"error","error":"La cartella audio richiesta non esiste."}, ensure_ascii=False)

        iterator = base.rglob("*") if recursive else base.glob("*")
        results = []

        for path in iterator:
            if not path.is_file():
                continue
            if path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
                continue

            relative = path.relative_to(AUDIO_ROOT)
            if any(part in BLOCKED_PARTS for part in relative.parts):
                continue

            stat = path.stat()
            results.append({
                "path": str(relative),
                "type": path.suffix.lower(),
                "size_bytes": stat.st_size,
                "modified_timestamp": stat.st_mtime,
            })

            if len(results) >= 200:
                break

        return json.dumps({
            "status": "ok",
            "audio_root": str(AUDIO_ROOT),
            "count": len(results),
            "files": results,
        }, ensure_ascii=False, indent=2)
    except Exception as error:
        return json.dumps({
            "status": "error",
            "error": str(error),
        }, ensure_ascii=False)


@agent_tool('audio_agent', capability='transcribe_audio_file', actions=('transcribe_audio',), effect='compute', retry='safe')
def transcribe_audio_file(
    relative_path: str,
    language: str = "it",
    diarize: bool = False,
    expected_speakers: int = 2,
) -> str:
    """
    Trascrive un file audio locale con faster-whisper.
    Se diarize=True prova a distinguere gli speaker usando un modello
    pyannote configurato localmente.
    """
    try:
        _require_permission("transcribe_audio")
        path = _safe_path(relative_path)

        if not path.exists() or not path.is_file():
            return json.dumps({
                "status": "error",
                "error": "Il file audio richiesto non esiste.",
            }, ensure_ascii=False)

        if path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
            return json.dumps({
                "status": "error",
                "error": "Formato audio non supportato.",
            }, ensure_ascii=False)

        return json.dumps(transcribe_path(path, language, diarize, expected_speakers), ensure_ascii=False, indent=2)

    except Exception as error:
        return json.dumps({
            "status": "error",
            "error": str(error),
        }, ensure_ascii=False)


def transcribe_path(path: Path, language="it", diarize=False, expected_speakers=2):
    """Shared local engine; owner API validates its upload path before calling it."""
    from core.runtime import checkpoint
    checkpoint()
    model = _load_whisper_model()
    checkpoint()
    segments_iter, info = model.transcribe(
        str(path),
        language=language or None,
        beam_size=5,
        vad_filter=True,
        word_timestamps=False,
    )

    segments = []
    for segment in segments_iter:
        checkpoint()
        text = segment.text.strip()
        if not text:
            continue
        segments.append({
            "start": float(segment.start),
            "end": float(segment.end),
            "text": text,
        })

    checkpoint()
    diarization_tracks = None
    diarization_warning = None

    if diarize:
        diarization_tracks, diarization_warning = _run_local_diarization(
            path,
            expected_speakers,
        )

    speaker_map = {}
    next_speaker_number = 1
    transcript_lines = []

    for segment in segments:
        speaker_label = None

        if diarization_tracks:
            raw_speaker = _speaker_for_segment(
                segment["start"],
                segment["end"],
                diarization_tracks,
            )

            if raw_speaker is not None:
                if raw_speaker not in speaker_map:
                    speaker_map[raw_speaker] = (
                        f"Interlocutore {next_speaker_number}"
                    )
                    next_speaker_number += 1
                speaker_label = speaker_map[raw_speaker]

        timestamp = _format_timestamp(segment["start"])
        prefix = (
            f"[{timestamp}] {speaker_label}: "
            if speaker_label
            else f"[{timestamp}] "
        )
        transcript_lines.append(prefix + segment["text"])

    transcript = "\n".join(transcript_lines)
    duration_seconds = (
        round(max((segment["end"] for segment in segments), default=0.0), 2)
    )

    diarization_status = "not_requested"
    if diarize and diarization_tracks:
        diarization_status = "applied"
    elif diarize:
        diarization_status = "unavailable"

    response = {
        "status": "ok",
        "source_path": str(path.relative_to(AUDIO_ROOT)),
        "detected_language": getattr(info, "language", None),
        "language_probability": getattr(info, "language_probability", None),
        "duration_seconds": duration_seconds,
        "segment_count": len(segments),
        "diarization_status": diarization_status,
        "diarization_warning": diarization_warning,
        "speaker_count_detected": len(speaker_map) if diarization_tracks else None,
        "transcript": transcript,
    }

    return response


@agent_tool('audio_agent', capability='save_transcript', actions=('save_transcript',), effect='write', retry='never')
def save_transcript(
    source_audio_path: str,
    transcript: str,
    filename: str = "",
) -> str:
    """
    Salva una trascrizione già prodotta in un file .txt locale.
    Usare solo quando l'utente chiede di salvare o esportare la trascrizione.
    """
    try:
        _require_permission("save_transcript")
        source = _safe_path(source_audio_path)
        if not source.exists() or not source.is_file():
            return json.dumps({
                "status": "error",
                "error": "Il file audio sorgente non esiste.",
            }, ensure_ascii=False)

        output_name = filename.strip()
        if not output_name:
            output_name = f"{source.stem}.txt"
        if not output_name.lower().endswith(".txt"):
            output_name += ".txt"

        output_path = _safe_transcript_path(output_name)
        output_path.write_text(transcript, encoding="utf-8")

        return json.dumps({
            "status": "ok",
            "saved_path": str(output_path),
        }, ensure_ascii=False, indent=2)
    except Exception as error:
        return json.dumps({
            "status": "error",
            "error": str(error),
        }, ensure_ascii=False)


AUDIO_TOOLS = [
    list_audio_files,
    transcribe_audio_file,
    save_transcript,
]


from core.calendar_tools import calendar_tools_for

AUDIO_TOOLS += calendar_tools_for("audio_agent")

