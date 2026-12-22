"""joy_jog kinematics and stops, without a robot: python3 -m pytest test/test_joy_jog.py (workspace sourced)."""

import os
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

import numpy as np
import pytest
import xacro
import yaml
from ament_index_python.packages import get_package_share_directory

HERE = os.path.dirname(os.path.abspath(__file__))
loader = SourceFileLoader("joy_jog", os.path.join(HERE, "..", "scripts", "joy_jog"))
jj = module_from_spec(spec_from_loader("joy_jog", loader))
loader.exec_module(jj)
DT = 0.02


@pytest.fixture(scope="module")
def model():
    path = os.path.join(get_package_share_directory("steve_simulation"), "robots/mmo_700/mmo_700.urdf.xacro")
    return jj.ArmModel(xacro.process_file(path, mappings={"use_gazebo": "false", "arm_tool": "robotiq_2f_85"}).toxml())


def pose(name):
    with open(os.path.join(HERE, "..", "config", "arm_poses.yaml")) as f:
        p = yaml.safe_load(f)[name]
    return np.array([p[j] for j in jj.ARM_JOINTS])


def run(model, q, twist, seconds):
    qs = [q.copy()]
    for _ in range(int(seconds / DT)):
        qd, _ = jj.jog_velocity(model, q, np.asarray(twist, float))
        assert np.max(np.abs(qd)) <= 0.4 + 1e-9
        q = q + qd * DT
        qs.append(q.copy())
    return np.array(qs)


def test_jacobian_matches_fk(model):
    q = pose("explore") + 0.1
    T, J = model.fk(q, model.tip, jac=True)
    for i in range(6):
        d = np.zeros(6)
        d[i] = 1e-6
        T2 = model.fk(q + d, model.tip)
        assert np.allclose((T2[:3, 3] - T[:3, 3]) / 1e-6, J[:3, i], atol=1e-4)
        W = (T2[:3, :3] @ T[:3, :3].T - np.eye(3)) / 1e-6
        assert np.allclose([W[2, 1], W[0, 2], W[1, 0]], J[3:, i], atol=1e-4)


@pytest.mark.parametrize("axis", range(3))
@pytest.mark.parametrize("sign", (-1, 1))
def test_moves_where_the_stick_points(model, axis, sign):
    v = np.zeros(6)
    v[axis] = 0.05 * sign        # full speed can meet the joint speed limit
    q = run(model, pose("explore"), v, 0.5)[-1]
    a, b = model.fk(pose("explore"), model.tip), model.fk(q, model.tip)
    assert np.allclose(b[:3, 3] - a[:3, 3], v[:3] * 0.5, atol=0.005)
    assert np.allclose(a[:3, :3], b[:3, :3], atol=0.02)          # the gripper does not tilt


@pytest.mark.parametrize("start", ("explore", "parked"))
def test_never_into_body_floor_or_limits(model, start):
    rng = np.random.default_rng(1)
    q0 = pose(start)
    allowed = np.minimum(model.clearances(q0), 0.03) - 0.002     # nothing closer than 3 cm, or than it started
    for _ in range(10):
        v = rng.uniform(-1, 1, 6) * [0.1, 0.1, 0.1, 0.3, 0.3, 0.3]
        qs = run(model, q0.copy(), v, 8.0)
        for q in qs[::10]:
            assert np.all(model.clearances(q) >= allowed)
            assert np.all(q > model.limits[:, 0]) and np.all(q < model.limits[:, 1])


@pytest.mark.parametrize("start", ("explore", "parked"))
def test_can_leave_the_named_poses(model, start):
    q0 = pose(start)
    moved = [np.linalg.norm(model.fk(run(model, q0.copy(), v, 1.0)[-1], model.tip)[:3, 3]
                            - model.fk(q0, model.tip)[:3, 3])
             for v in np.vstack([np.eye(6)[:3], -np.eye(6)[:3]]) * 0.1]
    assert max(moved) > 0.05
