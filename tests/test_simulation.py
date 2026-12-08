import numpy as np
import pytest

from simulation.energy import EnergyModel
from simulation.environment import DataCenterEnv
from simulation.workload import WorkloadGenerator


@pytest.fixture(autouse=True)
def _seed():
    np.random.seed(42)


def test_solar_zero_at_night():
    assert EnergyModel().get_solar_power(2) == 0.0


def test_workload_within_bounds():
    gen = WorkloadGenerator(max_tasks_per_hour=100)
    for hour in range(24):
        assert 0 <= gen.get_incoming_tasks(hour) <= 100


def test_episode_lasts_one_day():
    env = DataCenterEnv()
    obs, _ = env.reset(seed=0)
    assert obs.shape == env.observation_space.shape
    steps, done = 0, False
    while not done:
        obs, _reward, done, _trunc, _info = env.step(env.action_space.sample())
        steps += 1
    assert steps == 24


def test_hold_processes_nothing():
    env = DataCenterEnv()
    env.reset(seed=0)
    _obs, _r, _d, _t, info = env.step(2)
    assert info["tasks_processed"] == 0


def test_queue_never_exceeds_capacity():
    env = DataCenterEnv()
    env.reset(seed=0)
    for _ in range(24):
        _obs, _r, _d, _t, info = env.step(2)  # always hold -> queue fills up
        assert info["queue_length"] <= env.max_queue_size


def test_battery_stays_within_capacity():
    env = DataCenterEnv()
    env.reset(seed=0)
    for _ in range(24):
        _obs, _r, _d, _t, info = env.step(env.action_space.sample())
        assert 0 <= info["battery"] <= env.battery_capacity
