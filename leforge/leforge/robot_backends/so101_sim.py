"""SO-101 simulation adapter and its EnvHub configuration."""

from ..sim_runtime import envhub_cli_args, resolve_robot_scene, sim_env_kwargs

DEFAULT_SIM_ROBOT_ID = "leforge_sim"


def create_config(*, env, task_id, task, episode_length):
    from lerobot.envs.configs import HubEnvConfig
    from lerobot.robots.sim_robot import SimRobotConfig

    scene = resolve_robot_scene(env, task)
    kwargs = sim_env_kwargs(scene, task)
    if episode_length is not None:
        kwargs["episode_length"] = max(1, int(episode_length))
    return SimRobotConfig(
        id=DEFAULT_SIM_ROBOT_ID,
        env=HubEnvConfig(hub_path=scene, trust_remote_code=True, make_env_kwargs=kwargs),
        task_id=task_id,
    )


def create(config):
    from lerobot.robots.sim_robot import SimRobot
    return SimRobot(config)


def cli_args(*, env, task_id, task):
    scene = resolve_robot_scene(env, task)
    args = [
        "--robot.type=sim",
        f"--robot.id={DEFAULT_SIM_ROBOT_ID}",
        *envhub_cli_args(prefix="--robot.env", hub_path=scene, make_env_kwargs=sim_env_kwargs(scene, task)),
    ]
    if task_id is not None:
        args.append(f"--robot.env.task_id={task_id}")
    return args
