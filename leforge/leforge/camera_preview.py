"""Standalone MJPEG preview for host cameras (used by the MS6MT Jog page)."""
from __future__ import annotations

import platform
import threading
import time


class CameraPreviewError(RuntimeError):
    def __init__(self, message: str, status_code: int = 404):
        super().__init__(message)
        self.status_code = status_code


_LOCKS: dict[int, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(index: int) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(index, threading.Lock())


def _rotate(frame, rotation: int):
    import cv2

    if rotation == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if rotation == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


class LocalCameraPreview:
    """Own one cv2 capture at a time per camera index and yield MJPEG chunks."""

    def __init__(self, index: int, rotation: int = 0):
        if not isinstance(index, int) or not 0 <= index <= 63:
            raise CameraPreviewError("摄像头索引无效", 400)
        if rotation not in (0, 90, 180, 270):
            raise CameraPreviewError("旋转角度无效", 400)
        self.index = index
        self.rotation = rotation
        self.lock = _lock_for(index)
        if not self.lock.acquire(blocking=False):
            raise CameraPreviewError("摄像头正被其他预览占用", 409)
        try:
            import cv2

            if platform.system() == "Linux":
                backend = cv2.CAP_V4L2
            elif platform.system() == "Darwin":
                backend = cv2.CAP_AVFOUNDATION
            elif platform.system() == "Windows":
                backend = cv2.CAP_DSHOW
            else:
                backend = cv2.CAP_ANY
            self.cap = cv2.VideoCapture(index, backend)
            if not self.cap.isOpened():
                self.cap.release()
                raise CameraPreviewError(f"无法打开摄像头 {index}", 404)
            try:
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            except Exception:
                pass
        except CameraPreviewError:
            self.lock.release()
            raise
        except Exception as exc:
            try:
                if getattr(self, "cap", None) is not None:
                    self.cap.release()
            finally:
                self.lock.release()
            raise CameraPreviewError(f"无法打开摄像头 {index}：{exc}", 404) from exc

    def frames(self, fps: float = 15.0):
        import cv2

        interval = 1.0 / max(1.0, fps)
        failures = 0
        try:
            while True:
                ok, frame = self.cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures > 30:
                        break
                    time.sleep(0.05)
                    continue
                failures = 0
                frame = _rotate(frame, self.rotation)
                encoded_ok, encoded = cv2.imencode(
                    ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75]
                )
                if encoded_ok:
                    data = encoded.tobytes()
                    yield (
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(data)).encode("ascii")
                        + b"\r\n\r\n"
                        + data
                        + b"\r\n"
                    )
                time.sleep(interval)
        finally:
            try:
                self.cap.release()
            finally:
                self.lock.release()
