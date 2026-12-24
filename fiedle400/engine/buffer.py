"""FIFO byte ring-buffer for continuous stream alignment and boundary recovery."""


DEFAULT_BUFFER_CAPACITY = 65536


class SerialByteStreamBuffer:
    """FIFO byte buffer for continuous stream alignment and HID report boundary recovery."""

    def __init__(self, max_capacity: int = DEFAULT_BUFFER_CAPACITY):
        self._buffer = bytearray()
        self._max_capacity = max_capacity
        self.dropped_bytes = 0  # oldest bytes dropped on overflow, so callers can warn (T-112)

    def write(self, data: bytes) -> None:
        """Appends raw bytes; on overflow the oldest bytes are dropped (counted in
        `dropped_bytes`) so the buffer never holds more than `max_capacity`, even when
        `data` alone is larger (T-112)."""
        self._buffer.extend(data)
        overflow = len(self._buffer) - self._max_capacity
        if overflow > 0:
            del self._buffer[:overflow]
            self.dropped_bytes += overflow

    def peek(self, length: int) -> bytes:
        """Peeks at the first `length` bytes without advancing the buffer offset."""
        return bytes(self._buffer[:length])

    def consume(self, length: int) -> bytes:
        """Reads and removes `length` bytes from the buffer."""
        chunk = bytes(self._buffer[:length])
        del self._buffer[:length]
        return chunk

    def clear(self) -> None:
        """Flushes the stream buffer."""
        self._buffer.clear()

    def __len__(self) -> int:
        return len(self._buffer)
