"""MS6MT hardware adapter."""


def create_config(*, mode, pgia, cameras):
    from lerobot.robots.ms6mt import MS6MTConfig
    return MS6MTConfig(id="qkm_ms6mt", mode=mode, pgia=pgia, cameras=cameras or {})


def create(config):
    from lerobot.robots.ms6mt import MS6MT
    return MS6MT(config)
