"""Lớp truyền dòng chữ dùng chung cho serial_replay.py và serial_capture.py.
Hai kiểu kết nối: cổng nối tiếp thật (pyserial) hoặc tiến trình con (thiết bị giả trên máy tính)."""
import os
import queue
import shlex
import subprocess
import threading
import time


class LineIO:
    def __init__(self):
        self.buf = b""

    def _read_some(self, timeout):          # trả bytes (có thể rỗng khi hết giờ), ném EOFError nếu đóng
        raise NotImplementedError

    def read_line(self, timeout):
        """Đọc một dòng (bỏ \\r\\n). Trả None nếu hết giờ. Bỏ qua byte không giải mã được (log khởi động có thể lẫn rác)."""
        end = time.monotonic() + timeout
        while True:
            if b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                return line.decode("utf-8", errors="replace").rstrip("\r")
            left = end - time.monotonic()
            if left <= 0:
                return None
            self.buf += self._read_some(min(left, 0.2))

    def write_line(self, text):
        raise NotImplementedError

    def close(self):
        pass


class ProcIO(LineIO):
    def __init__(self, cmd):
        super().__init__()
        args = shlex.split(cmd, posix=(os.name != "nt"))
        if os.name == "nt":
            args = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in ('"', "'") else a for a in args]
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self._q = queue.Queue()
        self._eof = False
        self._reader = threading.Thread(target=self._pump_stdout, daemon=True)
        self._reader.start()

    def _pump_stdout(self):
        fd = self.p.stdout.fileno()
        try:
            while True:
                data = os.read(fd, 65536)
                if not data:
                    break
                self._q.put(data)
        except OSError:
            pass
        finally:
            self._q.put(None)

    def _read_some(self, timeout):
        if self._eof:
            if self.buf:
                return b"\n"                  # dòng cuối không có \\n
            raise EOFError("tiến trình thiết bị đã kết thúc")
        try:
            data = self._q.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return b""
        if data is None:
            self._eof = True
            if self.buf:
                return b"\n"                  # dòng cuối không có \\n
            raise EOFError("tiến trình thiết bị đã kết thúc")
        return data

    def write_line(self, text):
        try:
            self.p.stdin.write((text + "\n").encode()); self.p.stdin.flush()
        except BrokenPipeError:
            raise EOFError("tiến trình thiết bị đã đóng")

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:
            pass
        try:
            self.p.wait(timeout=2)
        except Exception:
            self.p.kill()


class SerialIO(LineIO):
    def __init__(self, port, baud):
        super().__init__()
        try:
            import serial
        except ImportError:
            raise SystemExit("Thiếu pyserial: pip install pyserial")
        self.ser = serial.Serial()
        self.ser.port = port
        self.ser.baudrate = baud
        self.ser.timeout = 0.05
        self.ser.dtr = False
        self.ser.rts = False
        self.ser.open()

    def _read_some(self, timeout):
        self.ser.timeout = timeout
        data = self.ser.read(max(1, self.ser.in_waiting))
        return data

    def write_line(self, text):
        self.ser.write((text + "\n").encode()); self.ser.flush()

    def close(self):
        self.ser.close()


def open_io(port=None, baud=921600, cmd=None):
    if cmd:
        return ProcIO(cmd)
    if port:
        return SerialIO(port, baud)
    raise SystemExit("cần --port hoặc --cmd")
