"""Opt-in aggregate-only evaluation of published MUCS Hindi-English test clips.

Public-source QA only, never invoked by the product. Requires explicitly
provided local model/archive and permission to fetch the pinned public sample.
No raw speech/transcripts, keys, speaker IDs, signed URLs or model files saved.
This is not microphone, Gemini, desktop, command-intent or wake-recall acceptance.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.metadata
import io
import json
from pathlib import Path
import platform
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qa.recorded_benchmark import aggregate, mixed, model_digest, tokens
from qa.recorded_incidental_gate import verify_model
from skydive_assist.hands_free import load_wake_model, recognize_follow_up, recognize_wake

SOURCE = "https://www.openslr.org/104/"
DERIVATIVE = "https://huggingface.co/datasets/dianavdavidson/MUCS-Hinglish"
DATASET = "dianavdavidson/MUCS-Hinglish"
ROW_API = ("https://datasets-server.huggingface.co/rows?"
           "dataset=dianavdavidson%2FMUCS-Hinglish"
           "&config=default&split=test&length=15&offset=")
MODEL = "vosk-model-small-en-us-0.15"
MODEL_SHA = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
TREE_SHA = "7135df8b02129ae4f474da8140c4c52048991100d210bd258a23fa57eda29cb7"
OFFSETS = (0, 800, 1600, 2400)
# Observed row, complete WAV SHA256 and normalized reference SHA256. These
# digests detect drift in the viewer derivative; they are not vendor-signed.
EXPECTED = {
    0: ("a5c06d1063825a37962386d9bab8016060768f78296f149d93376699b51fb24f", "d0d2b4401ce681b898db7a3b3b34b1b3ece25d24a6b182df09a2906ffc00bd10"),
    2: ("6144b783786228cd5cff6b290996877a81287ef85aff8ff642bfc4ccf6b0d5f5", "711f59b8b4895cf6c6d9bf6156d62d0e896c12876e8c73a4a1979ffcd30a6557"),
    3: ("a1c091db410920e87d796884526819af2eb70c49ea8c2351ab299a025c00d90f", "7f31470d5da914c42f404077c94d369b73f7eaf94521398277f1821f03bf8630"),
    800: ("af3f32f4920cc1deb97126d55e9cf986e99fdf39c2a3b8b4b8737479a9887942", "640c4334934b5ac4a44989bcdcdb7928fbe77565c323e6203c3ee76af6bb5f15"),
    801: ("9639349c9ab78ff9d3cc93280e163f6efcc7fb54b46516fed67863e5f20da0e4", "ddbfce7b3bfeb503876aff5c8b7afca95582f93b63b0fe2364e20990f0c3703c"),
    802: ("49919f873e63428cc154f685056e6f855cf4477a06574b90fa87fd96668e27ff", "51cb891e2077ca1b566ef6c85f420c536651efedc6441ee645fda00929be0252"),
    1600: ("0ec9c4570b4c62ed21bda2c27363924d01f740a24791646d9bd24a0ab144484d", "206b50a1dc39ef7383a1fb0189a5f089d7b8038f91f2e9012ec4675509de2ed7"),
    1602: ("856fda1929c8cd0821a79e74c5fe8e927259224c93eb25e9cd9f88171a472145", "cfb3690e9f1d4330cc45b4d94dbd65a4f251b4d29e635a64630d221d6ecd2f37"),
    1604: ("c2b916951b26a161cd069eda6c4cdadd94a7e7058acd35ac68dbe38b1c49e582", "f9cf421e597cbb1cacf04097d7cde6e1aed5a3904e5f3d93a47d8ee745f0b2e9"),
    2401: ("c31dbc0c93f497dc0f34612727705a9bee54fbcf7abdda74f769517ac22011ac", "8b6264ff15b8237289ddbbb15aa8185af33ce5dc4670da21e9b76d6395af02db"),
    2402: ("5a98388d9fab1b5594e9b51128260198db82b4e9535572db2d716dddd1c1d817", "fcad0d12c43790a5fd393becd467100c50fddd6377fa0b0c490c232d4936a51d"),
    2403: ("2b7071b28226b8081f4c3069d680afbe03e7cb31a458d98664a27ecca54a9bcf", "078f5cf2242296fccb59804290f8c69a6ef59f9b841a43f87abb8b7d5f8a1d9c"),
}


def validate_asset_url(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443)
            or not (host in {"huggingface.co", "storage.googleapis.com", "hf.co"}
                    or host.endswith((".huggingface.co", ".huggingfaceusercontent.com", ".xethub.hf.co")))):
        raise ValueError("Unexpected public dataset asset host.")


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_asset_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int, timeout: int) -> bytes:
    validate_asset_url(url)
    opener = urllib.request.build_opener(SafeRedirect())
    try:
        with opener.open(url, timeout=timeout) as stream:
            data = stream.read(limit + 1)
    except (urllib.error.URLError, TimeoutError, OSError):
        # Never expose a signed or ephemeral data URL in a report or traceback.
        raise ValueError("Public dataset transfer failed.") from None
    if not 0 < len(data) <= limit:
        raise ValueError("Public dataset transfer exceeded bound or was empty.")
    return data


def group(offset: int):
    if offset not in OFFSETS:
        raise ValueError("Unsupported offset.")
    result = json.loads(fetch(ROW_API + str(offset), 2 * 1024 * 1024, 30))
    selected = []
    for entry in result["rows"]:
        idx = entry["row_idx"]
        if idx not in EXPECTED:
            continue
        if not offset <= idx < offset + 15:
            raise ValueError("Unexpected sample row.")
        row = entry["row"]
        ref = tokens(row["transcript"])
        if not 3 <= len(ref) <= 30 or not mixed(ref):
            raise ValueError("Expected mixed-script reference changed.")
        if len(row["audio"]) != 1 or row["audio"][0]["type"] != "audio/wav":
            raise ValueError("Expected WAV asset.")
        payload = fetch(row["audio"][0]["src"], 512 * 1024, 20)
        audio_sha = hashlib.sha256(payload).hexdigest()
        reference_sha = hashlib.sha256(" ".join(ref).encode()).hexdigest()
        if (audio_sha, reference_sha) != EXPECTED[idx]:
            raise ValueError("Pinned derivative sample drift; do not substitute.")
        with wave.open(io.BytesIO(payload), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 16000, "NONE"):
                raise ValueError("Unexpected wave format.")
            frames = wav.getnframes()
            if not 1.5 <= frames / 16000 <= 9:
                raise ValueError("Sample duration outside bound.")
            pcm = wav.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError("Truncated wave.")
        selected.append((idx, pcm, ref, row["speaker_id"]))
    if len(selected) != 3 or len({x[0] for x in selected}) != 3:
        raise ValueError("Missing/duplicate expected test row.")
    return sorted(selected, key=lambda x: x[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--allow-public-dataset-fetch", action="store_true")
    parser.add_argument("--validate-local-model-only", action="store_true")
    args = parser.parse_args()
    if args.allow_public_dataset_fetch == args.validate_local_model_only:
        parser.error("Choose exactly one explicit operation.")
    path = verify_model(MODEL, args.model, args.archive, MODEL_SHA)
    if model_digest(path) != TREE_SHA:
        raise ValueError("Pinned model tree drift.")
    if args.validate_local_model_only:
        print(json.dumps({"model": MODEL, "archive_sha256": MODEL_SHA,
                          "tree_sha256": TREE_SHA, "network_requests": 0,
                          "inference_attempted": False}))
        return
    if importlib.metadata.version("vosk") != "0.3.45":
        raise ValueError("Expected Vosk 0.3.45; no alternate runtime substituted.")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for items in pool.map(group, OFFSETS) for row in items]
    if tuple(x[0] for x in rows) != tuple(EXPECTED) or len({x[3] for x in rows}) != 4:
        raise ValueError("Pinned row or speaker-count inventory changed.")
    report = {
        "source": SOURCE,
        "derivative": DERIVATIVE,
        "split": "test",
        "license": "upstream CC BY-SA 4.0; derivative card CC BY 4.0",
        "sample_ids": list(EXPECTED),
        "speech_type": "recorded technical tutorials, not commands",
        "sample_count": len(rows),
        "distinct_speaker_count": len({x[3] for x in rows}),
        "normalization": "strict script NFC casefold punctuation to spaces; no transliteration",
        "model": MODEL, "archive_sha256": MODEL_SHA, "tree_sha256": TREE_SHA,
        "vosk_version": importlib.metadata.version("vosk"),
        "platform": platform.platform(), "python": platform.python_version(),
        "provider_calls": 0, "native_desktop_actions": 0, "microphone_used": False,
    }
    report.update(aggregate([(idx, pcm, ref) for idx, pcm, ref, _ in rows], path))
    start = time.monotonic()
    model = load_wake_model(str(path))
    wake_count = followup_count = 0
    for _, pcm, ref, _ in rows:
        wake_count += recognize_wake(model, pcm, threading.Event()) is not None
        followup_count += recognize_follow_up(model, pcm, threading.Event()) is not None
    report.update({
        "direct_finite_clip_gate_count": len(rows),
        "leading_wake_reference_matches": sum(ref[0] in {"cloudy", "aero"} for _, _, ref, _ in rows),
        "wake_matches": wake_count, "read_only_gate_matches": followup_count,
        "gate_model_load_and_two_matchers_wall_seconds": time.monotonic() - start,
        "limitations": "No VAD framing or physical microphone; no user commands; strict-script WER not transliteration-invariant; critical token alignment only, not semantic intent; tiny sample, no false-positive population rate or end-to-end claim.",
    })
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
