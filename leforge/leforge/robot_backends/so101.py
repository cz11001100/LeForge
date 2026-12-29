"""SO-101 serial hardware adapter."""


def create_config(*, port, config_name, cameras, ema_alpha):
    from lerobot.robots.so_follower import SO101FollowerConfig
    return SO101FollowerConfig(port=port, id=config_name, cameras=cameras or {}, ema_alpha=ema_alpha)


def create(config):
    from lerobot.robots.so_follower import SO101Follower
    return SO101Follower(config)


def cli_args(*, port, config_name):
    return ["--robot.type=so101_follower", f"--robot.port={port}", f"--robot.id={config_name}"]
