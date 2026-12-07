#!/usr/bin/env python3
"""
Voice Recognition Demo & State Controller for Robot Dog (Gruppe 17)
Engine: Vosk (Kaldi Offline German Speech Recognizer)
Language: German
Keywords: "Hier", "Sitz", "Platz", "Auf", "Such", "Brav"

Behavior:
- Direct demo mode: recognizes any of the 5 keywords immediately without waiting window.
- Noise filtering: audio frames below a configurable RMS volume threshold are discarded
  before classification to prevent false triggers from background noise.
- De-duplication rule: repeating the same command does not re-trigger until a different command is given.
- GUI: live visual dashboard highlighting triggered keywords, volume meter with threshold marker,
  real-time noise gate status, and event log.
"""

import argparse
import json
import os
import queue
import socket
import sys
import threading
import time
import urllib.request
import zipfile
from collections import deque
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np
import pyaudio
from vosk import Model, KaldiRecognizer, SetLogLevel

# Suppress verbose Vosk/Kaldi C++ logging
SetLogLevel(-1)

# ============================================================================
# CONFIGURATION
# ============================================================================
CONFIG = {
    # Audio stream parameters (16 kHz, 16-bit mono PCM)
    "sample_rate": 16000,
    "chunk_size": 1600,  # 1600 samples @ 16kHz = 100 ms frame
    "channels": 1,
    "audio_queue_max_size": 50,
    "input_device_index": None,  # Set to int if using a specific microphone index
    "debug": False,

    # Noise filtering & Voice Activity Detection (VAD) settings
    # Frames with RMS below volume_threshold are ignored and never fed to the classifier
    "volume_threshold": 750.0,      # Minimum RMS volume required to classify input
    "silence_hangover_chunks": 4,   # Keep classifying for ~400ms of trailing audio after speech drops
    "pre_roll_chunks": 2,           # Keep ~200ms pre-trigger audio to prevent clipping word onsets

    # State debounce settings:
    # Only update state after no updates for 0.5s to avoid multiple state updates while speaking
    "state_debounce_seconds": 0.5,

    # Mute setting:
    # When True, microphone input and noise detection are completely muted
    "is_muted": False,

    # Vosk Model settings
    "model_dir": Path(__file__).parent / "models",
    "model_name": "vosk-model-small-de-0.15",
    "model_download_url": "https://alphacephei.com/vosk/models/vosk-model-small-de-0.15.zip",

    # Target German Keywords: lowercase token -> Display Name
    "keywords": {
        "hier": "Hier",
        "sitz": "Sitz",
        "platz": "Platz",
        "auf": "Auf",
        "such": "Such",
        "brav": "Brav",
    },
}


def send_udp_command(cmd_str: str, host: str = "127.0.0.1", port: int = 9876) -> None:
    """Send command string over UDP to local robot simulation / controller."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(cmd_str.strip().upper().encode("utf-8"), (host, port))
    except Exception as exc:
        pass


def start_state_listener(on_state_received: Callable[[dict], None], port: int = 9878):
    """Hintergrund-UDP-Empfaenger fuer Roboter-Status von such_driver.py."""
    def worker():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            print(f"[VOICE] State listener bound to 127.0.0.1:{port}", flush=True)
        except Exception as exc:
            print(f"[VOICE] Could not bind state port {port}: {exc}", flush=True)
            return

        while True:
            try:
                data, _ = sock.recvfrom(2048)
                if not data:
                    continue
                state_dict = json.loads(data.decode("utf-8"))
                on_state_received(state_dict)
            except Exception:
                time.sleep(0.05)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    return t


# ============================================================================
# VOICE DETECTOR ENGINE
# ============================================================================
class VoiceDetector:
    """
    Background audio processing engine running grammar-constrained Vosk recognition.
    Filters ambient noise using an RMS volume threshold gate, and enforces the
    de-duplication rule (identical repeated words do not re-trigger until a
    different valid keyword is spoken).
    """

    def __init__(
        self,
        config: dict,
        on_triggered: Optional[Callable[[str, str], None]] = None,
        on_ignored_repeat: Optional[Callable[[str], None]] = None,
        on_volume_update: Optional[Callable[[float, bool, float], None]] = None,
        on_pending: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.cfg = config
        self.on_triggered = on_triggered
        self.on_ignored_repeat = on_ignored_repeat
        self.on_volume_update = on_volume_update
        self.on_pending = on_pending

        # Noise filter parameters
        self.volume_threshold = float(self.cfg.get("volume_threshold", 750.0))
        self.silence_hangover = int(self.cfg.get("silence_hangover_chunks", 4))
        self.pre_roll_chunks = int(self.cfg.get("pre_roll_chunks", 2))

        # State debounce parameters (0.5s stabilization window)
        self.debounce_seconds = float(self.cfg.get("state_debounce_seconds", 0.5))
        self.pending_keyword: Optional[tuple[str, str]] = None  # (tok, action_name)
        self.last_update_time: float = 0.0

        # Mute state: when True, microphone frames are ignored and recognition is disabled
        self.is_muted: bool = bool(self.cfg.get("is_muted", False))

        self.last_triggered_word: Optional[str] = None
        self.robot_state = "IDLE"
        self.robot_busy = False
        self.is_running = False

        self.audio_queue: queue.Queue[bytes] = queue.Queue(
            maxsize=self.cfg["audio_queue_max_size"]
        )
        self.pa: Optional[pyaudio.PyAudio] = None
        self.stream: Optional[pyaudio.Stream] = None

        self.rec: KaldiRecognizer = self._init_vosk_engine()

    def set_volume_threshold(self, threshold: float) -> None:
        """Dynamically update the noise filter RMS volume threshold."""
        self.volume_threshold = max(0.0, float(threshold))

    def set_muted(self, muted: bool) -> None:
        """Enable or disable mute state. When muted, no audio is classified or processed."""
        self.is_muted = bool(muted)
        if self.is_muted:
            self.pending_keyword = None
            self.last_update_time = 0.0
            if self.rec:
                self.rec.Reset()

    def _ensure_model_exists(self) -> Path:
        """Verify the German Vosk model exists; download and extract automatically if missing."""
        model_dir = Path(self.cfg["model_dir"])
        model_path = model_dir / self.cfg["model_name"]

        if model_path.is_dir():
            return model_path

        model_dir.mkdir(parents=True, exist_ok=True)
        zip_path = model_dir / f"{self.cfg['model_name']}.zip"

        print(f"[MODEL] German Vosk model not found at '{model_path}'.", flush=True)
        print(f"[MODEL] Downloading compact model (~45 MB) from {self.cfg['model_download_url']}...", flush=True)

        try:
            urllib.request.urlretrieve(self.cfg["model_download_url"], zip_path)
            print("[MODEL] Download complete. Extracting archive...", flush=True)
            with zipfile.ZipFile(zip_path, "r") as zip_ref:
                zip_ref.extractall(model_dir)
            if zip_path.is_file():
                os.remove(zip_path)
            print(f"[MODEL] Successfully installed model to '{model_path}'.\n", flush=True)
            return model_path
        except Exception as exc:
            if zip_path.is_file():
                os.remove(zip_path)
            raise RuntimeError(
                f"Failed to automatically download Vosk model: {exc}. "
                f"Please manually extract '{self.cfg['model_name']}' into '{model_dir}'."
            ) from exc

    def _init_vosk_engine(self) -> KaldiRecognizer:
        """Initialize Vosk Model with constrained keyword grammar."""
        model_path = self._ensure_model_exists()
        print(f"[VOSK] Loading German acoustic model from '{model_path.name}'...", flush=True)
        t0 = time.time()
        vosk_model = Model(str(model_path.resolve()))

        # Grammar strictly limits search graph to the 5 target words + [unk]
        keywords = list(self.cfg["keywords"].keys()) + ["[unk]"]
        grammar_json = json.dumps(keywords)

        rec = KaldiRecognizer(vosk_model, self.cfg["sample_rate"], grammar_json)
        rec.SetWords(False)
        print(f"[VOSK] Engine ready in {time.time()-t0:.2f}s with grammar: {keywords}\n", flush=True)
        return rec

    def _audio_callback(self, in_data: bytes, frame_count: int, time_info: dict, status: int):
        """Hardware PyAudio stream callback."""
        if self.is_muted:
            return (None, pyaudio.paContinue)
        if status & pyaudio.paInputOverflow:
            if self.audio_queue.full():
                try:
                    self.audio_queue.get_nowait()
                except queue.Empty:
                    pass

        try:
            self.audio_queue.put_nowait(in_data)
        except queue.Full:
            try:
                self.audio_queue.get_nowait()
                self.audio_queue.put_nowait(in_data)
            except queue.Empty:
                pass

        return (None, pyaudio.paContinue)

    def start_stream(self) -> None:
        """Initialize and start the microphone stream."""
        self.pa = pyaudio.PyAudio()

        try:
            device_index = self.cfg["input_device_index"]
            if device_index is None:
                default_info = self.pa.get_default_input_device_info()
                device_index = int(default_info["index"])
                device_name = default_info["name"]
            else:
                info = self.pa.get_device_info_by_index(device_index)
                device_name = info["name"]
            print(f"[AUDIO] Using microphone [Index {device_index}]: '{device_name}'", flush=True)
        except (IOError, OSError) as exc:
            self.stop()
            raise RuntimeError("No working microphone detected. Please check your mic connection.") from exc

        try:
            self.stream = self.pa.open(
                format=pyaudio.paInt16,
                channels=self.cfg["channels"],
                rate=self.cfg["sample_rate"],
                input=True,
                input_device_index=device_index,
                frames_per_buffer=self.cfg["chunk_size"],
                stream_callback=self._audio_callback,
            )
            self.stream.start_stream()
            self.is_running = True
        except (IOError, OSError) as exc:
            self.stop()
            raise RuntimeError(f"Failed to open microphone stream: {exc}") from exc

    def reset_state(self) -> None:
        """Clear the last triggered word and any pending debounced candidate."""
        self.last_triggered_word = None
        self.pending_keyword = None
        self.last_update_time = 0.0
        if self.rec:
            self.rec.Reset()

    def _handle_detected_text(self, detected_text: str) -> None:
        """
        Parse recognized text and update candidate keyword for debounced state transition.
        State is NOT updated immediately; it stabilizes for debounce_seconds (0.5s) of no updates.
        """
        if self.is_muted:
            return

        if not detected_text or detected_text == "[unk]":
            return

        tokens = [w.strip().lower() for w in detected_text.split() if w.strip() != "[unk]"]
        if not tokens:
            return

        now = time.monotonic()
        for tok in tokens:
            if tok in self.cfg["keywords"]:
                action_name = self.cfg["keywords"][tok]

                # Update candidate keyword and reset 0.5s stabilization window
                self.pending_keyword = (tok, action_name)
                self.last_update_time = now

                if self.on_pending:
                    self.on_pending(tok, action_name)

                # Do NOT trigger or reset decoder immediately while speaking!
                # State will only update after 0.5s without any new updates.
                break

    def _check_debounce(self, now: Optional[float] = None) -> None:
        """
        Commit pending candidate keyword only after no updates have occurred
        for debounce_seconds (0.5s). Prevents multiple state transitions while speaking.
        """
        if self.is_muted:
            self.pending_keyword = None
            return

        if self.pending_keyword is None:
            return

        if now is None:
            now = time.monotonic()

        if (now - self.last_update_time) >= self.debounce_seconds:
            tok, action_name = self.pending_keyword
            self.pending_keyword = None

            # DE-DUPLICATION RULE:
            # Repeated uses do not re-trigger until a different command is given!
            if tok == self.last_triggered_word:
                if self.on_ignored_repeat:
                    self.on_ignored_repeat(action_name)
                # Reset decoder buffer so it does not loop
                self.rec.Reset()
            else:
                # State updates ONLY now after 0.5s of stability!
                self.last_triggered_word = tok
                self.rec.Reset()

                # Broadcast to ROS 2 simulation controller via UDP
                send_udp_command(action_name)

                if self.on_triggered:
                    self.on_triggered(tok, action_name)

    def process_loop(self) -> None:
        """
        Continuous audio decoding loop with RMS volume noise gate and state debounce.
        Only feeds audio to Vosk when input volume reaches or exceeds the threshold,
        and only updates state after 0.5s without updates.
        """
        self.start_stream()

        pre_roll: deque[bytes] = deque(maxlen=self.pre_roll_chunks)
        speech_active = False
        silence_chunks = 0

        while self.is_running:
            if self.is_muted:
                speech_active = False
                silence_chunks = 0
                pre_roll.clear()
                self.pending_keyword = None

                # Drain queue so frames recorded before or during transition don't linger
                try:
                    while not self.audio_queue.empty():
                        self.audio_queue.get_nowait()
                except Exception:
                    pass

                if self.on_volume_update:
                    try:
                        self.on_volume_update(0.0, False, self.volume_threshold, True)
                    except TypeError:
                        try:
                            self.on_volume_update(0.0, False, self.volume_threshold)
                        except TypeError:
                            self.on_volume_update(0.0)

                time.sleep(0.05)
                continue
            self._check_debounce(time.monotonic())

            try:
                raw_bytes = self.audio_queue.get(timeout=0.05)
            except queue.Empty:
                self._check_debounce(time.monotonic())
                continue

            # Compute RMS volume level of this 100ms frame
            pcm_arr = np.frombuffer(raw_bytes, dtype=np.int16)
            rms = float(np.sqrt(np.mean(pcm_arr.astype(np.float32) ** 2)))

            is_above_threshold = (rms >= self.volume_threshold)

            if is_above_threshold:
                # Volume reached the threshold: active speech / command!
                silence_chunks = 0
                if not speech_active:
                    speech_active = True
                    # Replay pre-roll frames so leading consonants (e.g. 'S' or 'H') aren't clipped
                    while pre_roll:
                        pr_bytes = pre_roll.popleft()
                        self.rec.AcceptWaveform(pr_bytes)
            else:
                # Volume below threshold (ambient noise or pause)
                if speech_active:
                    silence_chunks += 1
                    if silence_chunks > self.silence_hangover:
                        # Hangover window elapsed: finalize utterance
                        speech_active = False
                        silence_chunks = 0
                        final_res = json.loads(self.rec.Result())
                        final_text = final_res.get("text", "")
                        self._handle_detected_text(final_text)
                else:
                    # Pure noise below threshold: keep in pre-roll and skip classification
                    pre_roll.append(raw_bytes)

            is_gate_open = speech_active or is_above_threshold

            # Notify volume meter listeners
            if self.on_volume_update:
                try:
                    self.on_volume_update(rms, is_gate_open, self.volume_threshold, self.is_muted)
                except TypeError:
                    try:
                        self.on_volume_update(rms, is_gate_open, self.volume_threshold)
                    except TypeError:
                        self.on_volume_update(rms)

            # If input is below threshold and not in hangover window, SKIP CLASSIFICATION!
            if not is_gate_open:
                self._check_debounce(time.monotonic())
                continue

            # Feed active frame to recognizer
            detected_text = ""
            if self.rec.AcceptWaveform(raw_bytes):
                res = json.loads(self.rec.Result())
                detected_text = res.get("text", "")
            else:
                part = json.loads(self.rec.PartialResult())
                detected_text = part.get("partial", "")

            self._handle_detected_text(detected_text)
            self._check_debounce(time.monotonic())

    def stop(self) -> None:
        """Clean up audio streams."""
        self.is_running = False
        if self.stream is not None:
            try:
                if self.stream.is_active():
                    self.stream.stop_stream()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

        if self.pa is not None:
            try:
                self.pa.terminate()
            except Exception:
                pass
            self.pa = None


# ============================================================================
# MODERN TKINTER GUI
# ============================================================================
def launch_gui(config: dict):
    """Launch the graphical interface for the voice control demo."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Roboterhund Gruppe 17 - Voice Control Demo")
    root.geometry("640x780")
    root.minsize(580, 680)
    root.configure(bg="#0F172A")  # Tailwind slate-900

    # Thread-safe event communication queue
    gui_queue = queue.Queue()

    # Callback bridges from background audio thread to GUI
    def on_triggered_cb(tok: str, action: str):
        gui_queue.put(("TRIGGER", action, time.strftime("%H:%M:%S")))

    def on_ignored_repeat_cb(action: str):
        gui_queue.put(("IGNORED", action, time.strftime("%H:%M:%S")))

    def on_volume_update_cb(rms: float, gate_open: bool, thresh: float, is_muted: bool = False):
        gui_queue.put(("VOLUME", rms, gate_open, thresh, is_muted))

    def on_pending_cb(tok: str, action: str):
        gui_queue.put(("PENDING", action))

    detector = VoiceDetector(
        config,
        on_triggered=on_triggered_cb,
        on_ignored_repeat=on_ignored_repeat_cb,
        on_volume_update=on_volume_update_cb,
        on_pending=on_pending_cb,
    )

    # ------------------ STYLES & LAYOUT ------------------
    header_frame = tk.Frame(root, bg="#0F172A")
    header_frame.pack(fill="x", padx=24, pady=(20, 10))

    title_lbl = tk.Label(
        header_frame,
        text="Roboterhund Gruppe 17",
        font=("Segoe UI", 18, "bold"),
        fg="#F8FAFC",
        bg="#0F172A",
    )
    title_lbl.pack(anchor="w")

    subtitle_lbl = tk.Label(
        header_frame,
        text="Offline German Speech Recognition (Vosk) - Noise-Filtered Demo",
        font=("Segoe UI", 10),
        fg="#94A3B8",
        bg="#0F172A",
    )
    subtitle_lbl.pack(anchor="w", pady=(2, 0))

    # Live Robot State Status Bar
    robot_bar = tk.Frame(root, bg="#1E293B", highlightthickness=1, highlightbackground="#334155")
    robot_bar.pack(fill="x", padx=24, pady=(10, 0))

    robot_status_title = tk.Label(
        robot_bar,
        text="ROBOTER STATUS:",
        font=("Segoe UI", 9, "bold"),
        fg="#94A3B8",
        bg="#1E293B",
    )
    robot_status_title.pack(side="left", padx=(12, 6), pady=6)

    robot_status_badge = tk.Label(
        robot_bar,
        text="🟢 BEREIT (IDLE)",
        font=("Segoe UI", 9, "bold"),
        fg="#10B981",
        bg="#1E293B",
    )
    robot_status_badge.pack(side="left", pady=6)

    robot_state_detail = tk.Label(
        robot_bar,
        text="Warten auf Sprach-/Gestenbefehl",
        font=("Segoe UI", 9),
        fg="#CBD5E1",
        bg="#1E293B",
    )
    robot_state_detail.pack(side="right", padx=(6, 12), pady=6)

    # Big Card Display for the Triggered Keyword
    hero_frame = tk.Frame(root, bg="#1E293B", highlightthickness=1, highlightbackground="#334155")
    hero_frame.pack(fill="x", padx=24, pady=10)

    hero_prompt = tk.Label(
        hero_frame,
        text="CURRENT ACTIVE COMMAND",
        font=("Segoe UI", 9, "bold"),
        fg="#94A3B8",
        bg="#1E293B",
    )
    hero_prompt.pack(pady=(14, 2))

    hero_label = tk.Label(
        hero_frame,
        text="Bereit...",
        font=("Segoe UI", 36, "bold"),
        fg="#38BDF8",  # Sky blue
        bg="#1E293B",
    )
    hero_label.pack(pady=2)

    status_sub = tk.Label(
        hero_frame,
        text="Say any keyword: Hier, Sitz, Platz, Auf, Such, Brav",
        font=("Segoe UI", 10),
        fg="#CBD5E1",
        bg="#1E293B",
    )
    status_sub.pack(pady=(0, 14))

    # Keyword Badges Row
    badge_container = tk.Frame(root, bg="#0F172A")
    badge_container.pack(fill="x", padx=24, pady=6)

    badge_labels: Dict[str, tk.Label] = {}
    for kw_key, kw_name in config["keywords"].items():
        box = tk.Label(
            badge_container,
            text=kw_name.upper(),
            font=("Segoe UI", 10, "bold"),
            fg="#64748B",
            bg="#1E293B",
            relief="flat",
            padx=8,
            pady=8,
            highlightthickness=1,
            highlightbackground="#334155",
        )
        box.pack(side="left", expand=True, fill="x", padx=3)
        badge_labels[kw_name] = box

    # Rule Explanation Banner
    rule_banner = tk.Label(
        root,
        text="Note: Repeating the same word is ignored until a different word is spoken.",
        font=("Segoe UI", 9, "italic"),
        fg="#94A3B8",
        bg="#0F172A",
    )
    rule_banner.pack(pady=(2, 6))

    # Real-Time Volume Level Bar & Noise Filter Controls Card
    filter_card = tk.Frame(root, bg="#1E293B", highlightthickness=1, highlightbackground="#334155")
    filter_card.pack(fill="x", padx=24, pady=6)

    vol_top_row = tk.Frame(filter_card, bg="#1E293B")
    vol_top_row.pack(fill="x", padx=14, pady=(10, 4))

    vol_title = tk.Label(
        vol_top_row,
        text="Microphone Input & Noise Gate",
        font=("Segoe UI", 10, "bold"),
        fg="#F1F5F9",
        bg="#1E293B",
    )
    vol_title.pack(side="left")

    gate_badge = tk.Label(
        vol_top_row,
        text="○ NOISE FILTERED",
        font=("Segoe UI", 9, "bold"),
        fg="#94A3B8",
        bg="#334155",
        padx=8,
        pady=2,
    )
    gate_badge.pack(side="right")

    # Meter canvas (shows volume bar + threshold marker line)
    vol_canvas = tk.Canvas(filter_card, width=540, height=14, bg="#0F172A", highlightthickness=0)
    vol_canvas.pack(fill="x", padx=14, pady=4)
    vol_rect = vol_canvas.create_rectangle(0, 0, 0, 14, fill="#38BDF8")
    thresh_line = vol_canvas.create_line(0, 0, 0, 14, fill="#F59E0B", width=2)

    # Threshold slider controls
    slider_row = tk.Frame(filter_card, bg="#1E293B")
    slider_row.pack(fill="x", padx=14, pady=(4, 4))

    slider_lbl = tk.Label(
        slider_row,
        text="Volume Threshold:",
        font=("Segoe UI", 9),
        fg="#94A3B8",
        bg="#1E293B",
    )
    slider_lbl.pack(side="left")

    thresh_val_lbl = tk.Label(
        slider_row,
        text=f"{detector.volume_threshold:.0f} RMS",
        font=("Segoe UI", 9, "bold"),
        fg="#F59E0B",
        bg="#1E293B",
        width=10,
        anchor="w",
    )
    thresh_val_lbl.pack(side="left", padx=(6, 12))

    def on_slider_change(val_str):
        new_val = float(val_str)
        detector.set_volume_threshold(new_val)
        thresh_val_lbl.config(text=f"{new_val:.0f} RMS")

    thresh_scale = tk.Scale(
        slider_row,
        from_=100,
        to=2500,
        orient="horizontal",
        resolution=25,
        showvalue=False,
        bg="#1E293B",
        fg="#F1F5F9",
        troughcolor="#0F172A",
        activebackground="#38BDF8",
        highlightthickness=0,
        bd=0,
        command=on_slider_change,
    )
    thresh_scale.set(int(detector.volume_threshold))
    thresh_scale.pack(side="left", fill="x", expand=True)

    log_listbox = None

    # Mute slider controls row
    mute_row = tk.Frame(filter_card, bg="#1E293B")
    mute_row.pack(fill="x", padx=14, pady=(2, 10))

    mute_lbl = tk.Label(
        mute_row,
        text="Microphone Mute:",
        font=("Segoe UI", 9),
        fg="#94A3B8",
        bg="#1E293B",
    )
    mute_lbl.pack(side="left")

    mute_val_lbl = tk.Label(
        mute_row,
        text="MUTED" if detector.is_muted else "UNMUTED",
        font=("Segoe UI", 9, "bold"),
        fg="#EF4444" if detector.is_muted else "#10B981",
        bg="#1E293B",
        width=10,
        anchor="w",
    )
    mute_val_lbl.pack(side="left", padx=(6, 8))

    mute_left_lbl = tk.Label(
        mute_row,
        text="🔊 Active (0)",
        font=("Segoe UI", 8),
        fg="#10B981",
        bg="#1E293B",
    )
    mute_left_lbl.pack(side="left", padx=(0, 4))

    def apply_mute_state(is_muted: bool, log_event: bool = True):
        detector.set_muted(is_muted)
        if is_muted:
            mute_val_lbl.config(text="MUTED", fg="#EF4444")
            mute_btn.config(text="Unmute", bg="#10B981", activebackground="#059669")
            gate_badge.config(text="🔇 MUTED", bg="#7F1D1D", fg="#FCA5A5")
            status_sub.config(
                text="🔇 Mikrofon stummgeschaltet - Keine Erkennung aktiv",
                fg="#F87171",
            )
            if log_event and log_listbox is not None:
                log_listbox.insert(0, f"[{time.strftime('%H:%M:%S')}] 🔇 Mikrofon stummgeschaltet (Muted)")
        else:
            mute_val_lbl.config(text="UNMUTED", fg="#10B981")
            mute_btn.config(text="Mute", bg="#EF4444", activebackground="#DC2626")
            gate_badge.config(text="○ NOISE FILTERED", bg="#334155", fg="#94A3B8")
            status_sub.config(
                text="Say any keyword: Hier, Sitz, Platz, Auf, Such, Brav",
                fg="#CBD5E1",
            )
            if log_event and log_listbox is not None:
                log_listbox.insert(0, f"[{time.strftime('%H:%M:%S')}] 🔊 Mikrofon aktiv (Unmuted)")

    def on_mute_slider_change(val_str):
        is_muted = (int(float(val_str)) == 1)
        apply_mute_state(is_muted, log_event=True)

    mute_scale = tk.Scale(
        mute_row,
        from_=0,
        to=1,
        orient="horizontal",
        resolution=1,
        showvalue=False,
        bg="#1E293B",
        fg="#F1F5F9",
        troughcolor="#0F172A",
        activebackground="#EF4444",
        highlightthickness=0,
        bd=0,
        command=on_mute_slider_change,
    )
    mute_scale.set(1 if detector.is_muted else 0)
    mute_scale.pack(side="left", fill="x", expand=True)

    mute_right_lbl = tk.Label(
        mute_row,
        text="🔇 Muted (1)",
        font=("Segoe UI", 8),
        fg="#EF4444",
        bg="#1E293B",
    )
    mute_right_lbl.pack(side="left", padx=(4, 10))

    def on_mute_btn_toggle():
        new_state = not detector.is_muted
        mute_scale.set(1 if new_state else 0)

    mute_btn = tk.Button(
        mute_row,
        text="Unmute" if detector.is_muted else "Mute",
        font=("Segoe UI", 8, "bold"),
        bg="#10B981" if detector.is_muted else "#EF4444",
        fg="#FFFFFF",
        activebackground="#059669" if detector.is_muted else "#DC2626",
        activeforeground="#FFFFFF",
        bd=0,
        padx=10,
        pady=3,
        command=on_mute_btn_toggle,
    )
    mute_btn.pack(side="right")

    # Command History / Event Log
    log_frame = tk.Frame(root, bg="#1E293B", highlightthickness=1, highlightbackground="#334155")
    log_frame.pack(fill="both", expand=True, padx=24, pady=(6, 10))

    log_title = tk.Label(
        log_frame,
        text="TRIGGER HISTORY",
        font=("Segoe UI", 9, "bold"),
        fg="#94A3B8",
        bg="#1E293B",
    )
    log_title.pack(anchor="w", padx=12, pady=(8, 4))

    log_listbox = tk.Listbox(
        log_frame,
        font=("Consolas", 10),
        fg="#F1F5F9",
        bg="#0F172A",
        selectbackground="#334155",
        highlightthickness=0,
        bd=0,
    )
    log_listbox.pack(fill="both", expand=True, padx=12, pady=(0, 8))

    if detector.is_muted:
        apply_mute_state(True, log_event=False)

    # Bottom Button Controls
    btn_frame = tk.Frame(root, bg="#0F172A")
    btn_frame.pack(fill="x", padx=24, pady=(0, 16))

    def on_reset_click():
        detector.reset_state()
        hero_label.config(text="Bereit...", fg="#38BDF8")
        status_sub.config(text="State reset. Any word can trigger now.", fg="#CBD5E1")
        for b in badge_labels.values():
            b.config(bg="#1E293B", fg="#64748B", highlightbackground="#334155")
        log_listbox.insert(0, f"[{time.strftime('%H:%M:%S')}] --- State Reset ---")

    reset_btn = tk.Button(
        btn_frame,
        text="Reset Active Word",
        font=("Segoe UI", 10),
        bg="#334155",
        fg="#F8FAFC",
        activebackground="#475569",
        activeforeground="#F8FAFC",
        bd=0,
        padx=14,
        pady=6,
        command=on_reset_click,
    )
    reset_btn.pack(side="left")

    def on_clear_log():
        log_listbox.delete(0, tk.END)

    clear_btn = tk.Button(
        btn_frame,
        text="Clear Log",
        font=("Segoe UI", 10),
        bg="#1E293B",
        fg="#94A3B8",
        activebackground="#334155",
        activeforeground="#F8FAFC",
        bd=0,
        padx=12,
        pady=6,
        command=on_clear_log,
    )
    clear_btn.pack(side="right")

    # ------------------ EVENT PUMP ------------------
    def process_gui_events():
        while not gui_queue.empty():
            ev = gui_queue.get_nowait()
            ev_type = ev[0]

            if ev_type == "TRIGGER":
                _, action_name, t_str = ev
                # 1. Update big hero label
                hero_label.config(text=action_name.upper(), fg="#10B981")  # Emerald Green
                status_sub.config(
                    text=f"Triggered at {t_str} (repeat '{action_name}' blocked until other word)",
                    fg="#34D399",
                )

                # 2. Highlight badge
                for kw_name, b_lbl in badge_labels.items():
                    if kw_name.lower() == action_name.lower():
                        b_lbl.config(bg="#10B981", fg="#FFFFFF", highlightbackground="#059669")
                    else:
                        b_lbl.config(bg="#1E293B", fg="#64748B", highlightbackground="#334155")

                # 3. Log event
                log_entry = f"[{t_str}] >>> TRIGGER: {action_name.upper()} <<<"
                log_listbox.insert(0, log_entry)

            elif ev_type == "PENDING":
                _, action_name = ev
                status_sub.config(
                    text=f"Erkannt: '{action_name}'... (stabilisiere 0.5s)",
                    fg="#38BDF8",  # Sky blue
                )

            elif ev_type == "IGNORED":
                _, action_name, t_str = ev
                status_sub.config(
                    text=f"Ignored repeat: '{action_name}' already active!",
                    fg="#F59E0B",  # Amber/Yellow
                )
                log_entry = f"[{t_str}] Ignored repeat: '{action_name}'"
                log_listbox.insert(0, log_entry)

            elif ev_type == "VOLUME":
                if len(ev) >= 5:
                    _, rms, gate_open, thresh, is_muted = ev[:5]
                else:
                    _, rms, gate_open, thresh = ev[:4]
                    is_muted = detector.is_muted
                canvas_w = vol_canvas.winfo_width()
                if canvas_w <= 1:
                    canvas_w = 540

                # Maximum meter range: 2500 RMS
                max_rms = 2500.0
                bar_len = min(canvas_w, int((rms / max_rms) * canvas_w))
                thresh_x = min(canvas_w, int((thresh / max_rms) * canvas_w))

                # Update threshold marker line position
                vol_canvas.coords(thresh_line, thresh_x, 0, thresh_x, 14)

                # Update volume bar color and gate badge
                if is_muted:
                    bar_color = "#334155"
                    gate_badge.config(
                        text="🔇 MUTED",
                        bg="#7F1D1D",
                        fg="#FCA5A5",
                    )
                    vol_canvas.coords(vol_rect, 0, 0, 0, 14)
                    vol_canvas.itemconfig(vol_rect, fill=bar_color)
                elif gate_open:
                    bar_color = "#10B981"  # Emerald green (active speech)
                    gate_badge.config(
                        text="● CLASSIFYING (Speech)",
                        bg="#065F46",
                        fg="#34D399",
                    )
                else:
                    bar_color = "#334155"  # Muted slate (filtered background noise)
                    gate_badge.config(
                        text="○ NOISE FILTERED",
                        bg="#334155",
                        fg="#94A3B8",
                    )

                vol_canvas.coords(vol_rect, 0, 0, bar_len, 14)
                vol_canvas.itemconfig(vol_rect, fill=bar_color)

            elif ev_type == "ROBOT_STATE":
                _, payload = ev
                st_name = payload.get("state", "IDLE")
                is_busy = payload.get("busy", False)
                st_label = payload.get("label", "")

                detector.robot_state = st_name
                detector.robot_busy = is_busy

                if is_busy:
                    robot_status_badge.config(
                        text="🔒 SUCHE AKTIV (SPERRE)",
                        fg="#F59E0B",
                    )
                    robot_state_detail.config(
                        text=f"{st_label}",
                        fg="#FBBF24",
                    )
                else:
                    robot_status_badge.config(
                        text="🟢 BEREIT (IDLE)",
                        fg="#10B981",
                    )
                    robot_state_detail.config(
                        text="Bereit für 'Such' / Befehle",
                        fg="#CBD5E1",
                    )
                    # Beim Uebergang zurueck in IDLE De-Duplication zuruecksetzen,
                    # damit "Such" sofort erneut gesprochen werden kann!
                    if detector.last_triggered_word is not None:
                        detector.reset_state()
                        hero_label.config(text="Bereit...", fg="#38BDF8")
                        status_sub.config(text="Roboter bereit. 'Such' kann direkt gesprochen werden.", fg="#CBD5E1")
                        for b in badge_labels.values():
                            b.config(bg="#1E293B", fg="#64748B", highlightbackground="#334155")
                        log_listbox.insert(0, f"[{time.strftime('%H:%M:%S')}] --- Roboter IDLE: 'Such' reaktiviert ---")

        root.after(30, process_gui_events)

    root.after(30, process_gui_events)

    # Start robot state UDP listener thread
    start_state_listener(lambda payload: gui_queue.put(("ROBOT_STATE", payload)))

    # Start audio worker thread
    audio_thread = threading.Thread(target=detector.process_loop, daemon=True)
    audio_thread.start()

    def on_closing():
        detector.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()


# ============================================================================
# HEADLESS CONSOLE RUNNER
# ============================================================================
def run_headless(config: dict):
    """Run in terminal mode without GUI."""
    thresh = config.get("volume_threshold", 750.0)
    debounce_sec = config.get("state_debounce_seconds", 0.5)
    print("============================================================")
    print(" HSLU PREN - Roboterhund Gruppe 17 (Voice Control Demo)")
    print(" Mode: Headless Console")
    print(f" Noise Filter: Active (Volume Threshold = {thresh:.0f} RMS)")
    print(f" State Debounce: Active ({debounce_sec:.1f}s stabilization window)")
    print(f" Mute Status: {'MUTED (Noise detection paused)' if config.get('is_muted', False) else 'ACTIVE (Listening)'}")
    print(" Commands: 'Hier', 'Sitz', 'Platz', 'Auf', 'Such', 'Brav'")
    print(" Rule: Repeated words do not re-trigger until a different word is spoken.")
    print("============================================================\n")

    def on_triggered_cb(tok: str, action: str):
        t_str = time.strftime("%H:%M:%S")
        print(f"\n[{t_str}] >>> [ACTION EXECUTED] Command: {action.upper()} <<<", flush=True)

    def on_ignored_repeat_cb(action: str):
        t_str = time.strftime("%H:%M:%S")
        print(f"  [{t_str}] [IGNORED] Repeated '{action.upper()}' (say a different word to switch)", flush=True)

    def on_pending_cb(tok: str, action: str):
        if config.get("debug", False):
            t_str = time.strftime("%H:%M:%S")
            print(f"  [{t_str}] [PENDING] Detected '{action.upper()}' (waiting 0.5s for speech to settle)...", flush=True)

    detector = VoiceDetector(
        config,
        on_triggered=on_triggered_cb,
        on_ignored_repeat=on_ignored_repeat_cb,
        on_pending=on_pending_cb,
    )

    def on_state_received(payload: dict):
        st_name = payload.get("state", "IDLE")
        is_busy = payload.get("busy", False)
        detector.robot_state = st_name
        detector.robot_busy = is_busy
        if st_name == "IDLE" and detector.last_triggered_word is not None:
            detector.reset_state()
            t_str = time.strftime("%H:%M:%S")
            print(f"\n[{t_str}] [ROBOT STATE] IDLE - Roboter bereit! 'Such' kann direkt neu gesprochen werden.", flush=True)

    start_state_listener(on_state_received)

    try:
        detector.process_loop()
    except KeyboardInterrupt:
        print("\n[SHUTDOWN] Exiting voice control...", flush=True)
    finally:
        detector.stop()


# ============================================================================
# HELPER: LIST AUDIO DEVICES
# ============================================================================
def list_input_devices() -> None:
    """List all available audio input devices for easy selection."""
    pa = pyaudio.PyAudio()
    print("\nAvailable Audio Input Devices:")
    print("=" * 60)
    for i in range(pa.get_device_count()):
        dev_info = pa.get_device_info_by_index(i)
        if dev_info.get("maxInputChannels", 0) > 0:
            print(f"  [{i:>2}] {dev_info.get('name')} (Max Channels: {dev_info.get('maxInputChannels')})")
    print("=" * 60 + "\n")
    pa.terminate()


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================
def main():
    parser = argparse.ArgumentParser(
        description="Voice Recognition Demo for Robot Dog (Gruppe 17)"
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List all connected microphone input devices and exit.",
    )
    parser.add_argument(
        "--device-index",
        type=int,
        default=None,
        help="PyAudio device index for the microphone (default: system default).",
    )
    parser.add_argument(
        "--volume-threshold",
        "-t",
        type=float,
        default=None,
        help="RMS volume threshold to filter ambient noise before classification (default: 750.0).",
    )
    parser.add_argument(
        "--debounce",
        "-d",
        type=float,
        default=None,
        help="Debounce duration in seconds before updating state (default: 0.5).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run in console mode without launching the graphical dashboard.",
    )

    parser.add_argument(
        "--mute",
        action="store_true",
        help="Start voice control in muted state (noise detection paused).",
    )

    args = parser.parse_args()

    if args.list_devices:
        list_input_devices()
        return

    config = dict(CONFIG)
    if args.device_index is not None:
        config["input_device_index"] = args.device_index
    if args.volume_threshold is not None:
        config["volume_threshold"] = args.volume_threshold
    if args.debounce is not None:
        config["state_debounce_seconds"] = args.debounce
    if args.mute:
        config["is_muted"] = True

    if args.headless:
        run_headless(config)
    else:
        launch_gui(config)


if __name__ == "__main__":
    main()
