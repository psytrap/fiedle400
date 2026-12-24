# P140: Analyze and fix `has_active_series` block-type switch regression in `detector.py`

## Scope
- **Goal:** Analyze and fix the state-ordering regression introduced in `d2c48e5` at `fiedle400/engine/detector.py:274-302`, where `has_active_series` is evaluated from the previous block type's carried `base_value`/`pending_split` before `not same_block_type` resets them, plus audit `SerialPacketDetector` for any other carried-state ordering edge cases across block switches or corrupt frames.
- **Non-Goals:** No changes to `docs/PROTOCOL.md` wire framing, no broad `detector.py` rewrite (keep the fix minimal and surgical).
- **Files:**
  - `fiedle400/engine/detector.py`
  - `tests/test_p132_fixes.py` (or `tests/test_decoder_review_t113.py`)

## Steps
1. **Analyze all block-switch and corrupt-frame paths in `SerialPacketDetector._decode_stored_subframe` (`fiedle400/engine/detector.py:249-315`):**
   - Trace what happens when a series frame on block type A (`is_spo2_block=True`, leaving `base_value`/`pending_split` non-None) is followed without `reset_decoder_state()` by: (a) a valid legacy/non-series frame on block type B, (b) a corrupt frame on block type B, and (c) a valid series frame on block type B.
   - Verify whether `block_id` changes of the same parity (`1 -> 3`) or `sequence_gap` checks have any related stale-state interaction.
2. **Fix `has_active_series` gating:**
   - Gate `has_active_series` on `same_block_type` (`same_block_type and (cls.base_value is not None or cls.pending_split is not None)`), and apply any additional state-preservation fix surfaced in Step 1 while keeping the checksum-before-mutation guarantee from `P132` Bug #2 intact.
3. **Add targeted regression tests:**
   - Add unit tests covering: (a) SpO2 series frame followed by a valid Pulse legacy frame without reset (must decode as legacy, not `CORRUPT_FRAME` or series), (b) SpO2 series frame followed by a corrupt Pulse series frame (must leave SpO2 carried state untouched), and (c) SpO2 series frame followed by a valid Pulse series frame (must reset carried base/split before decoding Pulse).

## Verification
- `python3 -m unittest discover -s tests -t .`
- `FIEDLE400_PREFLIGHT=1 python3 -m unittest tests.test_preflight_long_t117`
- `.venv/bin/python -m pyflakes fiedle400 tests scripts`
- No docs affected.
