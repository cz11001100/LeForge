"""LeRobot integration for the single-arm QKM MS6MT."""
from dataclasses import dataclass, field

from lerobot.cameras import CameraConfig
from ..config import RobotConfig


@RobotConfig.register_subclass("ms6mt")
@dataclass(kw_only=True)
class MS6MTConfig(RobotConfig):
    mode: str = "preview"
    ip: str = "192.168.10.200"
    port: int = 2094
    robot_id: int = 1
    pgia: bool = False
    cameras: dict[str, CameraConfig] = field(default_factory=dict)

    def __post_init__(self):
        super().__post_init__()
        if self.mode not in ("preview", "read", "monitor", "control"):
            raise ValueError("MS6MT mode must be preview, read, monitor or control")
        if (self.ip, self.port, self.robot_id) != ("192.168.10.200", 2094, 1):
            raise ValueError("This installation is pinned to MS6MT 192.168.10.200:2094 / #1")
        if self.mode == "monitor" and not self.pgia:
            raise ValueError("七轴监测需要 PGIA。")
        if self.pgia and self.mode == "read":
            raise ValueError("只读连接不会占用控制柜串口，请关闭 PGIA 选项。")
        if any(key.endswith(".pos") for key in self.cameras):
            raise ValueError("Camera name conflicts with a joint")


from .robot import MS6MT

__all__ = ["MS6MT", "MS6MTConfig"]
