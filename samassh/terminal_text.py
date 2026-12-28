from __future__ import annotations

import codecs


class TerminalTextFilter:
    """Stateful, dependency-free filter that removes terminal control/color sequences."""

    def __init__(self):
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._state = "normal"

    def feed(self, data: bytes) -> str:
        text = self._decoder.decode(data)
        out: list[str] = []
        for char in text:
            state = self._state
            if state == "normal":
                if char == "\x1b":
                    self._state = "esc"
                elif char in ("\r", "\x07", "\x08", "\x0f"):
                    continue
                elif char == "\n" or char == "\t" or ord(char) >= 32:
                    out.append(char)
            elif state == "esc":
                if char == "[":
                    self._state = "csi"
                elif char == "]":
                    self._state = "osc"
                elif char in "PX^_":
                    self._state = "string"
                elif char in "()*+":
                    self._state = "charset"
                else:
                    self._state = "normal"
            elif state == "csi":
                if "@" <= char <= "~":
                    self._state = "normal"
            elif state == "osc":
                if char == "\x07":
                    self._state = "normal"
                elif char == "\x1b":
                    self._state = "osc_esc"
            elif state == "osc_esc":
                self._state = "normal" if char == "\\" else "osc"
            elif state == "string":
                if char == "\x1b":
                    self._state = "string_esc"
            elif state == "string_esc":
                self._state = "normal" if char == "\\" else "string"
            elif state == "charset":
                self._state = "normal"
        return "".join(out)
