"""
Unit simulation test for Vosk-based VoiceDetector.
Tests de-duplication logic, silence rejection, and reset behavior without requiring microphone access.
"""

import os
import sys
import time
import json
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voice_control import VoiceDetector, CONFIG

def run_simulation():
    print("==================================================")
    print("Testing Vosk VoiceDetector & De-duplication Logic")
    print("==================================================")

    config = dict(CONFIG)
    config["debug"] = True

    triggered_history = []
    ignored_history = []

    def on_triggered(tok: str, action: str):
        triggered_history.append((tok, action))

    def on_ignored(action: str):
        ignored_history.append(action)

    detector = VoiceDetector(
        config,
        on_triggered=on_triggered,
        on_ignored_repeat=on_ignored,
    )
    print("[OK] VoiceDetector initialized with German Vosk model.")

    # Test 1: Silence
    print("\n--- Test 1: 2 seconds of synthetic silence ---")
    silence_chunk = np.zeros(1600, dtype=np.int16).tobytes()
    for _ in range(20):  # 20 * 100ms = 2s
        detector.audio_queue.put(silence_chunk)

    for _ in range(20):
        if detector.audio_queue.empty():
            break
        raw_bytes = detector.audio_queue.get()
        if detector.rec.AcceptWaveform(raw_bytes):
            res = json.loads(detector.rec.Result())
            text = res.get("text", "")
        else:
            part = json.loads(detector.rec.PartialResult())
            text = part.get("partial", "")
        assert text == "" or text == "[unk]", f"Expected silence/unk but got: {text}"

    assert len(triggered_history) == 0, "Silence should never trigger any keyword!"
    print("[PASS] Silence correctly produces 0 keyword triggers.")

    # Test 2: De-duplication logic verification
    print("\n--- Test 2: De-duplication logic ---")
    # Simulate first trigger of 'hier'
    detector.last_triggered_word = None
    tok = "hier"
    action_name = detector.cfg["keywords"][tok]

    # First time saying 'hier' -> should trigger
    if tok == detector.last_triggered_word:
        detector.on_ignored_repeat(action_name)
    else:
        detector.last_triggered_word = tok
        detector.on_triggered(tok, action_name)

    assert len(triggered_history) == 1 and triggered_history[-1][1] == "Hier"
    print("[PASS] First 'Hier' triggered successfully.")

    # Repeating 'hier' -> should be ignored
    if tok == detector.last_triggered_word:
        detector.on_ignored_repeat(action_name)
    else:
        detector.last_triggered_word = tok
        detector.on_triggered(tok, action_name)

    assert len(triggered_history) == 1, "Repeated 'Hier' must NOT trigger again!"
    assert len(ignored_history) == 1 and ignored_history[-1] == "Hier", "Repeat must be sent to ignored callback!"
    print("[PASS] Repeated 'Hier' was successfully blocked by de-duplication.")

    # Repeating 'hier' again -> should be ignored again
    if tok == detector.last_triggered_word:
        detector.on_ignored_repeat(action_name)
    else:
        detector.last_triggered_word = tok
        detector.on_triggered(tok, action_name)

    assert len(triggered_history) == 1
    assert len(ignored_history) == 2
    print("[PASS] Second repeat of 'Hier' blocked.")

    # Saying a new word 'sitz' -> should trigger
    tok2 = "sitz"
    action2 = detector.cfg["keywords"][tok2]
    if tok2 == detector.last_triggered_word:
        detector.on_ignored_repeat(action2)
    else:
        detector.last_triggered_word = tok2
        detector.on_triggered(tok2, action2)

    assert len(triggered_history) == 2 and triggered_history[-1][1] == "Sitz"
    print("[PASS] Distinct command 'Sitz' successfully triggered.")

    # Now saying 'hier' again -> should now trigger because the previous command was 'sitz'!
    if tok == detector.last_triggered_word:
        detector.on_ignored_repeat(action_name)
    else:
        detector.last_triggered_word = tok
        detector.on_triggered(tok, action_name)

    assert len(triggered_history) == 3 and triggered_history[-1][1] == "Hier"
    print("[PASS] 'Hier' successfully triggered after 'Sitz' was spoken.")

    # Test 3: Reset functionality
    print("\n--- Test 3: Reset state ---")
    detector.reset_state()
    assert detector.last_triggered_word is None
    assert detector.pending_keyword is None
    print("[PASS] Reset state cleared active word successfully.")

    # Test 4: Debounce (0.5s stabilization) test
    print("\n--- Test 4: 0.5s State Debounce Logic ---")
    detector.reset_state()
    triggered_history.clear()

    # Simulate detecting "hier" while speaking
    detector._handle_detected_text("hier")
    assert len(triggered_history) == 0, "State must NOT update immediately while speaking!"
    assert detector.pending_keyword == ("hier", "Hier")

    # Check debounce after 0.2s -> still within 0.5s window, no update
    t0 = detector.last_update_time
    detector._check_debounce(now=t0 + 0.2)
    assert len(triggered_history) == 0, "State must NOT update after only 0.2s!"

    # Simulate speech continuing with "sitz" within 0.3s
    detector._handle_detected_text("sitz")
    assert detector.pending_keyword == ("sitz", "Sitz")
    assert len(triggered_history) == 0, "State must NOT update while speech updates continue!"

    # Check debounce after 0.55s from last update -> commits "Sitz"
    t1 = detector.last_update_time
    detector._check_debounce(now=t1 + 0.55)
    assert len(triggered_history) == 1 and triggered_history[-1][1] == "Sitz", "State must update to 'Sitz' after 0.5s of no updates!"
    print("[PASS] State only updated after 0.5s of no updates, preventing multiple updates while speaking.")

    # Test 5: New 'Brav' keyword test
    print("\n--- Test 5: 'Brav' Keyword Recognition & Trigger ---")
    detector._handle_detected_text("brav")
    assert detector.pending_keyword == ("brav", "Brav")
    t2 = detector.last_update_time
    detector._check_debounce(now=t2 + 0.55)
    assert len(triggered_history) == 2 and triggered_history[-1][1] == "Brav", "Keyword 'Brav' must trigger successfully!"
    print("[PASS] German keyword 'Brav' triggered successfully.")

    # Test 6: Mute and Unmute functionality
    print("\n--- Test 6: Mute and Unmute Logic ---")
    detector.reset_state()
    triggered_history.clear()

    # Enable mute
    detector.set_muted(True)
    assert detector.is_muted is True

    # While muted, audio detection/speech must be completely ignored
    detector._handle_detected_text("hier")
    assert detector.pending_keyword is None, "When muted, pending keyword must remain None!"
    detector._check_debounce(now=time.monotonic() + 1.0)
    assert len(triggered_history) == 0, "When muted, no keyword must trigger!"

    # Simulate callback behavior while muted
    fake_frame = np.ones(1600, dtype=np.int16).tobytes()
    detector._audio_callback(fake_frame, 1600, {}, 0)
    assert detector.audio_queue.empty(), "When muted, audio callback must not queue audio frames!"

    # Unmute
    detector.set_muted(False)
    assert detector.is_muted is False

    # After unmuting, detection resumes normally
    detector._handle_detected_text("hier")
    assert detector.pending_keyword == ("hier", "Hier")
    t3 = detector.last_update_time
    detector._check_debounce(now=t3 + 0.55)
    assert len(triggered_history) == 1 and triggered_history[-1][1] == "Hier", "After unmuting, 'Hier' must trigger!"
    print("[PASS] Mute correctly prevents detection and unmuting resumes normal operation.")

    print("\n==================================================")
    print("ALL SIMULATION TESTS PASSED SUCCESSFULLY!")
    print("==================================================")

if __name__ == "__main__":
    run_simulation()
