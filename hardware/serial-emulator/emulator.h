// Core of the PO-x00 serial emulator: plain C++, so the same code runs on the Uno
// (serial-emulator.ino) and on a PC against a pseudo-terminal (host_sim.cpp).
//
// The includer defines PROGMEM, pgm_read_byte() and these three functions:
//   void emu_write(const uint8_t *data, uint8_t n);   // bytes to the host
//   void emu_delay_ms(uint16_t ms);
//   void emu_activity(bool destructive);              // a command arrived (LED)
//
// What it answers in protocol C (PO-400, PO-300) is the PO-400's recorded replies
// (trace_data.h, the same traces the mock tests replay). For the PO-300 these are assumptions:
// SpO2 Assistant sends the PO-400's commands to every model (PROTOCOL.md §5), but no reply of
// that model was ever captured (T-102). In protocol B (PO-250, CMS50F; T-105) it replays a real
// CMS50F 3.7 download from 2014 (tests/fixtures/cms50f37-download.trace.json); the PO-250 speaks
// that protocol (kaivol/pulox), but no PO-250 reply was ever captured either.
#pragma once

#include <stdint.h>
#include <string.h>

void emu_write(const uint8_t *data, uint8_t n);
void emu_delay_ms(uint16_t ms);
void emu_activity(bool destructive);

enum { TRACE_COMMON = 1, TRACE_AUTO = 2, TRACE_MANUAL = 4 };
#include "trace_data.h"

// Faults, any combination.
enum {
  FAULT_SILENT = 1,        // read everything, answer nothing (a foreign device on the port)
  FAULT_BAD_CHECKSUM = 2,  // last byte of every reply report off by one
  FAULT_SPLIT = 4,         // 20 ms pause in the middle of every report (a slow adapter)
  FAULT_UNPADDED = 8,      // send reports without their zero padding (how a real serial model may answer)
};

struct EmuModel {
  const char *name;
  const char *model_string;  // the 8 bytes of the 0xF1 reply (protocol C), or the A8 model
                              // string (protocol B); space padded either way
  uint8_t storage;           // protocol C only: which TRACE_* keys this model answers
  bool protocol_b;           // speaks protocol B (PO-250, CMS50F family; PROTOCOL_B.md) instead of C
  uint8_t long_storage;      // protocol C: LONG_AUTO / LONG_MANUAL recordings generated on the fly (below), or 0
};

// Long recordings (T-112, psytrap 2026-11-05): two consecutive 12 h Auto recordings, then 20
// small ones, generated on the fly so they fit an Uno. The same list and formulas are in
// tests/hwsim.py (LONG_SESSIONS, long_spo2, long_pulse); tests/test_serial_emulator.py checks
// that both agree second by second. A 9D 04 read from offset k sends the series from sample k,
// at most LONG_REPLY_SAMPLES samples, then the FF FF terminator; offset == samples sends one
// frame of FF filler, past it nothing (PROTOCOL.md 3.5). The offset's third byte (bits 14..20)
// is confirmed on a real PO-400 (P118, 2026-12-24, Session #2, 20,175 samples).
struct LongSession {
  uint8_t user, entry, start[6];  // start: YY MM DD hh mm ss
  uint32_t samples;
};
static const LongSession LONG_SESSIONS[] = {
  {1, 1, {26, 10, 30, 20, 0, 0}, 43200UL},  // two consecutive 12 h recordings
  {1, 2, {26, 10, 31, 8, 0, 0}, 43200UL},
  {1, 3, {26, 11, 1, 7, 5, 0}, 1UL},         // then 20 small ones
  {1, 4, {26, 11, 1, 13, 40, 12}, 2UL},
  {1, 5, {26, 11, 1, 22, 15, 30}, 7UL},
  {1, 6, {26, 11, 2, 7, 5, 0}, 26UL},
  {1, 7, {26, 11, 2, 13, 40, 12}, 27UL},
  {1, 8, {26, 11, 2, 22, 15, 30}, 28UL},
  {1, 9, {26, 11, 3, 7, 5, 0}, 59UL},
  {1, 10, {26, 11, 3, 13, 40, 12}, 60UL},
  {1, 11, {26, 11, 3, 22, 15, 30}, 61UL},
  {1, 12, {26, 11, 4, 7, 5, 0}, 300UL},
  {1, 13, {26, 11, 4, 13, 40, 12}, 599UL},
  {1, 14, {26, 11, 4, 22, 15, 30}, 600UL},
  {1, 15, {26, 11, 5, 7, 5, 0}, 601UL},
  {1, 16, {26, 11, 5, 13, 40, 12}, 1200UL},
  {1, 17, {26, 11, 5, 22, 15, 30}, 1800UL},
  {1, 18, {26, 11, 6, 7, 5, 0}, 2700UL},
  {1, 19, {26, 11, 6, 13, 40, 12}, 3599UL},
  {1, 20, {26, 11, 6, 22, 15, 30}, 3600UL},
  {1, 21, {26, 11, 7, 7, 5, 0}, 3601UL},
  {1, 22, {26, 11, 7, 13, 40, 12}, 7200UL},
};
static const uint8_t LONG_SESSION_COUNT = sizeof(LONG_SESSIONS) / sizeof(LONG_SESSIONS[0]);
static const uint32_t LONG_REPLY_SAMPLES = 4096;  // kept chunked for Uno testing; real PO-400 sent >= 20,175 in one reply (P118)

static uint8_t long_triangle(uint32_t step, uint8_t top) {
  step %= 2u * top;
  return step <= top ? (uint8_t)step : (uint8_t)(2u * top - step);
}
static uint8_t long_spo2(uint8_t recording, uint32_t second) {
  uint8_t value = 93 + long_triangle(second / 41 + recording * 3u, 5);
  if ((second + recording * 700UL) % 2400 < 60) value -= 7;
  return value;
}
static uint8_t long_pulse(uint8_t recording, uint32_t second) {
  return 55 + long_triangle(second / 29 + recording * 5u, 24);
}

// The long Manual-mode recording (psytrap 2026-11-05): one 12 h recording, the finger out for an
// hour towards the end. Same data as tests/hwsim.py (MANUAL_*, manual_spo2, manual_pulse); 0
// stands for an invalid sample (no finger). A device in Manual mode lists no Auto recordings, so
// this is its own model (EMU_PO300_LONG_MANUAL).
static const uint8_t MANUAL_START[6] = {26, 11, 8, 21, 0, 0};
static const uint32_t MANUAL_SAMPLES = 43200UL;             // 1600 subframes of 27
static const uint32_t MANUAL_FINGER_BACK = 1541UL * 27;     // back at a subframe boundary
static const uint32_t MANUAL_FINGER_OUT = MANUAL_FINGER_BACK - 3600;
static uint8_t manual_value(bool spo2, uint32_t second) {
  if (second >= MANUAL_FINGER_OUT && second < MANUAL_FINGER_BACK) return 0;
  return spo2 ? 92 + long_triangle(second / 37, 6) : 60 + long_triangle(second / 23, 30);
}
enum { LONG_AUTO = 1, LONG_MANUAL = 2 };

// PO-250 and PO-300 model strings are unknown (PROTOCOL.md §6.3, T-105); these are
// placeholders. fiedle400 shows "EMU-300" as "Unknown PO-x00 family device", and takes any
// protocol-B device that does not name itself CMS50* as a PO-250 (psytrap, 2026-11-04).
//
// EMU_CMS50F: a CMS50F with firmware 3.7, as captured; same protocol and data as the PO-250, but
// fiedle400 refuses it by its model string (T-105), so this proves the refusal end to end.
static const EmuModel EMU_MODELS[] = {
  {"PO-400", "50F", TRACE_COMMON | TRACE_AUTO | TRACE_MANUAL, false, 0},  // as captured
  {"PO-300", "EMU-300", TRACE_COMMON | TRACE_AUTO | TRACE_MANUAL, false, 0},  // Auto+Manual like the PO-400
  {"PO-250 (protocol B)", "EMU-250", 0, true, 0},  // one recording, replayed from the 2014 capture
  {"CMS50F 3.7 (protocol B)", "CMS50F", 0, true, 0},
  {"PO-300 (long recordings)", "EMU-300", TRACE_COMMON, false, LONG_AUTO},  // LONG_SESSIONS
  {"PO-300 (long Manual recording)", "EMU-300", TRACE_COMMON, false, LONG_MANUAL},  // MANUAL_*
};
enum { EMU_PO400 = 0, EMU_PO300 = 1, EMU_PO250 = 2, EMU_CMS50F = 3, EMU_PO300_LONG = 4, EMU_PO300_LONG_MANUAL = 5 };

static const uint8_t EMU_REPORT = 64;
static const uint8_t EMU_GAP_MS = 3;  // a quiet line this long ends a burst of commands

class Emulator {
 public:
  uint8_t model = EMU_PO400;
  const char *model_override = nullptr;  // replaces the model's string when set
  uint8_t faults = 0;
  uint16_t commands = 0, unanswered = 0, destructive = 0;
  // Test quirk (psytrap, 2026-11-05; T-116): an erase "forgets" the recordings until the model
  // string is asked again, which resets it. Nothing is really erased.
  // Erase-all (9D 7F 7F 7F 7F) sets both, protocol B's AE sets AUTO, the Manual erase A1 sets MANUAL.
  static const uint8_t ERASED_AUTO = 1;    // no 9C 01 / A3 entry
  static const uint8_t ERASED_MANUAL = 2;  // no A0 00 header
  uint8_t erased = 0;

  void feed(uint8_t b, uint32_t now_ms) {
    if (len_ == sizeof(buf_)) process();
    buf_[len_++] = b;
    last_ms_ = now_ms;
  }

  void poll(uint32_t now_ms) {
    if (len_ && (uint32_t)(now_ms - last_ms_) >= EMU_GAP_MS) process();
  }

 private:
  uint8_t buf_[128];
  uint8_t len_ = 0;
  uint32_t last_ms_ = 0;
  uint8_t out_[EMU_REPORT];
  uint8_t long_slot_ = 0;           // next 0xEC entry to send (long storage)
  uint8_t stream_[EMU_REPORT];      // reply bytes not sent yet: frames run across reports
  uint8_t stream_len_ = 0;

  void process() {
    if (EMU_MODELS[model].protocol_b) { process_b(); return; }
    process_c();
  }

  // Protocol B (PROTOCOL_B.md §1): every request is exactly 9 bytes, `7D 81 [op] ... `, no
  // checksum -- no need for protocol C's bare/checksum-delimited scanning below. A byte that
  // is not `7D 81` at a frame boundary is skipped one at a time (foreign noise); an incomplete
  // trailing frame (a burst cut mid-write) is dropped, same as protocol C's handling of leftovers.
  void process_b() {
    uint8_t p = 0, n = len_;
    while (p + 9 <= n) {
      if (buf_[p] == 0x7D && buf_[p + 1] == 0x81) {
        handle_b(buf_ + p);
        p += 9;
      } else {
        p++;
      }
    }
    len_ = 0;
  }

  // Commands arrive without report boundaries (serial_port.unpad_report), so a burst is cut
  // into commands by their shape: 7D 81 frames run to the next 7D, bare commands end with
  // their checksum (PROTOCOL.md §1.2).
  void process_c() {
    uint8_t p = 0, n = len_;
    while (p < n) {
      const uint8_t *b = buf_ + p;
      uint8_t left = n - p;
      if (left >= 3 && b[0] == 0x7D && b[1] == 0x81) {
        if (b[2] == 0xA7 && (left == 3 || b[3] == 0x80)) {
          // The unlock: 7D 81 A7 80x6 7D 81 A2. No reply.
          uint8_t q = 3;
          while (q < left && b[q] == 0x80) q++;
          if (q + 3 <= left && b[q] == 0x7D && b[q + 1] == 0x81 && b[q + 2] == 0xA2) q += 3;
          commands++;
          emu_activity(false);
          p += q;
          continue;
        }
        uint8_t q = 3;
        while (q < left && b[q] != 0x7D) q++;
        handle(b + 2, q - 2);
        p += q;
        continue;
      }
      if (b[0] < 0x80) {  // not a command start: line noise, or a modem probe's "AT"
        p++;
        continue;
      }
      handle(b, bare_length(b, left));
      p += bare_length(b, left);
    }
    len_ = 0;
  }

  static uint8_t bare_length(const uint8_t *b, uint8_t left) {
    uint8_t fixed = b[0] == 0x82 ? 8 : b[0] == 0x83 ? 10 : 0;  // clock commands: other checksums
    // 9D 04 is always 9 bytes: its offset bytes could match the running checksum by chance.
    if (b[0] == 0x9D && left >= 2 && b[1] == 0x04) fixed = 9;
    // A3 / A2 00 lo hi chk (Manual series from a subframe): lo or hi could match too.
    if ((b[0] == 0xA3 || b[0] == 0xA2) && left >= 2 && b[1] == 0x00) fixed = 5;
    if (fixed) return fixed < left ? fixed : left;
    uint8_t sum = b[0];
    for (uint8_t i = 1; i < left; i++) {
      if (b[i] == (sum & 0x7F)) return i + 1;
      sum += b[i];
    }
    return left;
  }

  static bool is_destructive(const uint8_t *c, uint8_t n) {
    switch (c[0]) {
      case 0x91: case 0x92: case 0x93: case 0x95: case 0x96:
      case 0xA1: case 0xAA: case 0xAB: case 0xAC:
        return true;
      case 0x94: return n > 1 && c[1] != 0x14;
      case 0x9D: return n > 1 && c[1] == 0x7F;  // 9D 7F: erase (PROTOCOL.md 3.13)
    }
    return false;
  }

  // One command, without its 7D 81 prefix.
  void handle(const uint8_t *c, uint8_t n) {
    commands++;
    if (is_destructive(c, n)) {
      destructive++;  // never erases anything
      emu_activity(true);
      if (c[0] == 0x9D && n > 2 && c[2] == 0x7F) erased |= ERASED_AUTO | ERASED_MANUAL;  // erase-all: no reply
      else if (c[0] == 0x9D) {  // single erase (9D 7F 02/01 user entry): like the real PO-400
        out_[0] = 0xF0;         // (T-074), only the generic ack, and nothing is erased
        out_[1] = 0x70;
        send_report(2);
      } else if (c[0] == 0xA1) erased |= ERASED_MANUAL;  // Manual erase: no reply (never captured)
      return;
    }
    emu_activity(false);
    if (c[0] == 0x81) {
      erased = 0;
      long_slot_ = 0;
      send_model();
      return;
    }
    if ((erased & ERASED_AUTO) && c[0] == 0x9C && n >= 2 && c[1] == 0x01) {  // session list: nothing while "erased"
      unanswered++;
      return;
    }
    if ((erased & ERASED_MANUAL) && c[0] == 0xA0 && n >= 2 && c[1] == 0x00) {  // Manual header: nothing while "erased"
      unanswered++;
      return;
    }
    if (EMU_MODELS[model].long_storage == LONG_AUTO && handle_long(c, n)) return;
    if (EMU_MODELS[model].long_storage == LONG_MANUAL && handle_long_manual(c, n)) return;
    // Longest recorded key that this command starts with, among the model's storage kinds.
    const uint8_t *best = nullptr;
    uint8_t best_len = 0;
    const uint8_t *e = TRACE_TABLE;
    uint8_t storage = EMU_MODELS[model].storage;
    while (uint8_t flags = pgm_read_byte(e)) {
      uint8_t klen = pgm_read_byte(e + 1);
      const uint8_t *key = e + 2;
      const uint8_t *r = key + klen;
      if ((flags & storage) && klen <= n && klen > best_len) {
        uint8_t i = 0;
        while (i < klen && pgm_read_byte(key + i) == c[i]) i++;
        if (i == klen) {
          best = r;
          best_len = klen;
        }
      }
      uint8_t reports = pgm_read_byte(r++);
      while (reports--) r += 1 + pgm_read_byte(r);
      e = r;
    }
    if (!best) {
      unanswered++;
      return;
    }
    uint8_t reports = pgm_read_byte(best++);
    while (reports--) {
      uint8_t rlen = pgm_read_byte(best++);
      for (uint8_t i = 0; i < rlen; i++) out_[i] = pgm_read_byte(best + i);
      best += rlen;
      send_report(rlen);
    }
  }

  // Protocol B (PROTOCOL_B.md §2.1): `f` is one complete 9-byte frame, `f[0..1]` already
  // checked as `7D 81`. Answers the hello, the model query and the read-only download commands
  // (A3, A4, A5, AD as captured; A6 from B_SAMPLES) for recording #1 of user 1. Everything else,
  // `AE` (erase) and `AA` (set/ask device id) included, gets no reply.
  void handle_b(const uint8_t *f) {
    commands++;
    uint8_t op = f[2], session = f[4] & 0x7F;
    if (op == 0xAE || op == 0xAA) {  // erase / device id: never answered, never performed
      destructive++;
      emu_activity(true);
      if (op == 0xAE) erased |= ERASED_AUTO;  // test quirk: see `erased` above
      return;
    }
    emu_activity(false);
    if (op == 0xA7 || op == 0xA2) {  // hello (stop stored / stop live stream) -> 0C 80
      out_[0] = 0x0C;
      out_[1] = 0x80;
      send_b(2);
      return;
    }
    if (op == 0xA8) {  // model query -> two 0x02 frames of 6 characters, as the CMS50F sends
      erased = 0;
      const char *s = model_override ? model_override : EMU_MODELS[model].model_string;
      for (uint8_t part = 0; part < 2; part++) {
        out_[0] = 0x02;
        out_[1] = part ? 0x81 : 0x80;  // bit 0: data byte 0 has bit 7 set (0xFF marks the 2nd frame)
        out_[2] = part ? 0xFF : 0x80;
        for (uint8_t i = 0; i < 6; i++) out_[3 + i] = (*s ? (uint8_t)*s++ : ' ') | 0x80;
        send_b(9);
      }
      return;
    }
    if ((erased & ERASED_AUTO) && op == 0xA3) {  // session segment amount: nothing while "erased"
      unanswered++;
      return;
    }
    if (op == 0xA6) {
      if (session == 0) send_samples_b();
      else unanswered++;
      return;
    }
    if (session != 0 && (op == 0xA4 || op == 0xA5)) {  // only recording #1 exists
      unanswered++;
      return;
    }
    const uint8_t *e = B_REPLIES;
    while (uint8_t opcode = pgm_read_byte(e)) {
      uint8_t n = pgm_read_byte(e + 1);
      if (opcode == op) {
        for (uint8_t i = 0; i < n; i++) out_[i] = pgm_read_byte(e + 2 + i);
        send_b(n);
        return;
      }
      e += 2 + n;
    }
    unanswered++;  // A9, AB, B0, ...: not emulated
  }

  // The A6 stream: 0x0F frames of three (SpO2, pulse) samples, high bits in byte 1. The device
  // then just goes quiet: the capture holds 8,202 of the 20,904 samples A4 announces, so
  // fiedle400 warns about the rest, as in its replay test.
  void send_samples_b() {
    uint8_t frame[6], k = 0;
    const uint8_t *r = B_SAMPLES;
    for (uint16_t run = 0; run < B_SAMPLE_RUNS; run++, r += 3) {
      uint8_t spo2 = pgm_read_byte(r), pulse = pgm_read_byte(r + 1), count = pgm_read_byte(r + 2);
      while (count--) {
        frame[k++] = spo2;
        frame[k++] = pulse;
        if (k == 6) {
          out_[0] = 0x0F;
          out_[1] = 0x80;
          for (uint8_t i = 0; i < 6; i++) {
            if (frame[i] & 0x80) out_[1] |= 1 << i;
            out_[2 + i] = frame[i] | 0x80;
          }
          send_b(8);
          k = 0;
        }
      }
    }
  }

  // out_[0..len) holds one protocol-B frame. Sent as is: protocol-B devices do not pad their
  // replies (the capture has none) and there is no checksum to break (PROTOCOL_B.md §1.2).
  void send_b(uint8_t len) {
    if (faults & FAULT_SILENT) return;
    if (faults & FAULT_SPLIT) {
      uint8_t half = len / 2;
      emu_write(out_, half);
      emu_delay_ms(20);
      emu_write(out_ + half, len - half);
    } else {
      emu_write(out_, len);
    }
  }

  // Long storage: the session index (9C 80 reset, 9C 01 next entry) and the series reads (9D 04).
  // Returns false for every other command (answered from the trace).
  bool handle_long(const uint8_t *c, uint8_t n) {
    if (c[0] == 0x9C && n >= 2 && c[1] == 0x80) {
      long_slot_ = 0;
      out_[0] = 0xF0;
      out_[1] = 0x70;
      send_report(2);
      return true;
    }
    if (c[0] == 0x9C && n >= 2 && c[1] == 0x01) {
      if (long_slot_ >= LONG_SESSION_COUNT) {
        unanswered++;
        return true;
      }
      const LongSession &s = LONG_SESSIONS[long_slot_++];
      uint8_t frame[21] = {0xEC, (uint8_t)(long_slot_ == LONG_SESSION_COUNT ? 0x40 : 0x00), s.user, s.entry,
                           s.start[0], s.start[1], s.start[2], s.start[3], s.start[4], s.start[5],
                           (uint8_t)(s.samples & 0x7F), (uint8_t)((s.samples >> 7) & 0x7F),
                           (uint8_t)((s.samples >> 14) & 0x7F), (uint8_t)((s.samples >> 21) & 0x7F),
                           'u', 's', 'e', 'r', 0, 0, 0};
      uint8_t sum = 0;
      for (uint8_t i = 0; i < 20; i++) sum += frame[i];
      frame[20] = sum & 0x7F;
      memcpy(out_, frame, sizeof frame);
      send_report(sizeof frame);
      return true;
    }
    if (c[0] == 0x9D && n >= 8 && c[1] == 0x04) {
      uint8_t series = c[2];
      uint32_t offset = c[5] | ((uint32_t)c[6] << 7) | ((uint32_t)c[7] << 14);
      for (uint8_t r = 0; r < LONG_SESSION_COUNT; r++) {
        const LongSession &s = LONG_SESSIONS[r];
        if (s.user != c[3] || s.entry != c[4]) continue;
        if ((series == 1 || series == 2) && offset <= s.samples) {
          uint32_t end = offset + LONG_REPLY_SAMPLES < s.samples ? offset + LONG_REPLY_SAMPLES : s.samples;
          send_long_series(r, series, offset, end);
        }
        return true;
      }
      unanswered++;
      return true;
    }
    return false;
  }

  // The 9D 04 reply for samples [offset, end): the encoder of tests/hwsim.py encode_series and
  // ed_frames, one 21-byte frame payload at a time.
  void send_long_series(uint8_t recording, uint8_t series, uint32_t offset, uint32_t end) {
    uint8_t chunk[21], fill = 0;
    uint16_t sequence = 0;
    int16_t base = -1;
    auto push = [&](uint8_t byte) {
      chunk[fill++] = byte;
      if (fill == sizeof chunk) {
        stream_ed_frame(series, sequence++, chunk);
        fill = 0;
      }
    };
    for (uint32_t second = offset; second < end; second += 2) {
      bool two = second + 1 < end;
      uint8_t a = series == 1 ? long_spo2(recording, second) : long_pulse(recording, second);
      uint8_t b = !two ? a : series == 1 ? long_spo2(recording, second + 1) : long_pulse(recording, second + 1);
      uint8_t high = a > b ? a : b, low = a < b ? a : b;
      if (base < 0 || high > base || base - low > 14) {
        base = high;
        push(0xF0 | (base >> 4));
        push(0xF0 | (base & 0x0F));
      }
      push((uint8_t)(((base - a) << 4) | (two ? (base - b) : 0x0F)));
    }
    push(0xFF);
    push(0xFF);
    while (fill) push(0xFF);
    if (stream_len_) {  // the last report, zero padded by send_report
      memcpy(out_, stream_, stream_len_);
      send_report(stream_len_);
      stream_len_ = 0;
    }
  }

  // Long Manual storage: no Auto recordings (9C 01 unanswered), the header (A0), the series from
  // a subframe on (A3 / A2 00 lo hi; three subframes per report, sent in one go, so a stop
  // A3 / A2 7F has nothing left to stop) and the block acks (A7 01 / A7 00). Returns false for
  // every other command (answered from the trace).
  bool handle_long_manual(const uint8_t *c, uint8_t n) {
    if (c[0] == 0x9C && n >= 2 && c[1] == 0x80) {
      out_[0] = 0xF0;
      out_[1] = 0x70;
      send_report(2);
      return true;
    }
    if (c[0] == 0x9C && n >= 2 && c[1] == 0x01) {
      unanswered++;
      return true;
    }
    if (c[0] == 0xA0 && n >= 2 && c[1] == 0x00) {
      uint8_t frame[14] = {0xD0, 0x00, MANUAL_START[0], MANUAL_START[1], MANUAL_START[2], MANUAL_START[3],
                           MANUAL_START[4], MANUAL_START[5], 0, 0, (uint8_t)(MANUAL_SAMPLES & 0x7F),
                           (uint8_t)((MANUAL_SAMPLES >> 7) & 0x7F), (uint8_t)((MANUAL_SAMPLES >> 14) & 0x7F), 0};
      uint8_t sum = 0;
      for (uint8_t i = 0; i < 13; i++) sum += frame[i];
      frame[13] = sum & 0x7F;
      memcpy(out_, frame, sizeof frame);
      send_report(sizeof frame);
      return true;
    }
    if ((c[0] == 0xA3 || c[0] == 0xA2) && n >= 4) {
      if (c[1] == 0x00) send_manual_series(c[0] == 0xA3, c[2] | ((uint16_t)c[3] << 7));
      return true;  // 7F: stop
    }
    if (c[0] == 0xA7 && n >= 2 && (c[1] == 0x00 || c[1] == 0x01)) {
      out_[0] = 0xD8;
      out_[1] = c[1];
      out_[2] = 0x00;
      out_[3] = (0xD8 + c[1]) & 0x7F;
      send_report(4);
      return true;
    }
    return false;
  }

  // D3 (SpO2) / D2 (pulse) subframes from `start` on, the encoder of tests/hwsim.py
  // manual_data_subframe: first value, sign/magnitude delta nibbles, F from the first invalid
  // sample to the end of the subframe.
  void send_manual_series(bool spo2, uint16_t start) {
    const uint16_t count = (MANUAL_SAMPLES + 26) / 27;
    uint8_t fill = 0;
    for (uint16_t sequence = start; sequence < count; sequence++) {
      uint8_t *f = out_ + fill;
      uint32_t first = (uint32_t)sequence * 27;
      uint8_t previous = manual_value(spo2, first);
      f[0] = spo2 ? 0xD3 : 0xD2;
      f[1] = sequence & 0x7F;
      f[2] = (sequence >> 7) & 0x7F;
      f[3] = f[4] = 0;
      f[5] = previous ? previous : 0xFF;
      for (uint8_t i = 0; i < 26; i++) {
        uint8_t value = manual_value(spo2, first + 1 + i), nibble = 0x0F;
        if (previous && value) {
          int16_t delta = (int16_t)value - previous;
          nibble = delta >= 0 ? (uint8_t)delta : (uint8_t)(0x08 | -delta);
        } else {
          value = 0;
        }
        previous = value;
        if (i % 2 == 0) f[6 + i / 2] = nibble << 4;
        else f[6 + i / 2] |= nibble;
      }
      for (uint8_t i = 0; i < 7; i++) {
        if (f[5 + i] & 0x80) f[3] |= (uint8_t)(1u << i);
        f[5 + i] &= 0x7F;
        if (f[12 + i] & 0x80) f[4] |= (uint8_t)(1u << i);
        f[12 + i] &= 0x7F;
      }
      uint8_t sum = 0;
      for (uint8_t i = 0; i < 19; i++) sum += f[i];
      f[19] = sum & 0x7F;
      fill += 20;
      if (fill == 60) {
        send_report(60);
        fill = 0;
      }
    }
    if (fill) send_report(fill);
  }

  void stream_ed_frame(uint8_t series, uint16_t sequence, const uint8_t *chunk) {
    uint8_t frame[30] = {0xED, 0x04, series, (uint8_t)(sequence & 0x7F), (uint8_t)((sequence >> 7) & 0x7F), 0, 0, 0};
    uint8_t sum = 0;
    for (uint8_t i = 0; i < 21; i++) {
      if (chunk[i] & 0x80) frame[5 + i / 7] |= 1 << (i % 7);
      frame[8 + i] = chunk[i] & 0x7F;
    }
    for (uint8_t i = 0; i < 29; i++) sum += frame[i];
    frame[29] = sum & 0x7F;
    for (uint8_t i = 0; i < 30; i++) {
      stream_[stream_len_++] = frame[i];
      if (stream_len_ == EMU_REPORT) {
        memcpy(out_, stream_, EMU_REPORT);
        send_report(EMU_REPORT);
        stream_len_ = 0;
      }
    }
  }

  void send_model() {
    const char *s = model_override ? model_override : EMU_MODELS[model].model_string;
    out_[0] = 0xF1;
    uint8_t sum = 0xF1;
    for (uint8_t i = 0; i < 8; i++) {
      uint8_t ch = *s ? (uint8_t)*s++ : ' ';
      out_[1 + i] = ch;
      sum += ch;
    }
    out_[9] = sum & 0x7F;
    send_report(10);
  }

  // out_[0..len) holds the report without padding.
  void send_report(uint8_t len) {
    if (faults & FAULT_SILENT) return;
    if (faults & FAULT_BAD_CHECKSUM) {
      uint8_t &last = out_[len - 1];
      last = (last & 0x80) | ((last + 1) & 0x7F);
    }
    uint8_t total = len;
    if (!(faults & FAULT_UNPADDED)) {
      memset(out_ + len, 0, EMU_REPORT - len);
      total = EMU_REPORT;
    }
    if (faults & FAULT_SPLIT) {
      uint8_t half = total / 2;
      emu_write(out_, half);
      emu_delay_ms(20);
      emu_write(out_ + half, total - half);
    } else {
      emu_write(out_, total);
    }
  }
};
