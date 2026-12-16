#!/usr/bin/env python3
"""
Main Hardware Bringup Launch File
Launches all hardware components for the Steve robot
"""

import os
from pathlib import Path

import xacro
from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    OpaqueFunction,
    RegisterEventHandler,
)
from launch.event_handlers import OnProcessExit
from launch.launch_context import LaunchContext
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

# Robot-specific defaults (IPs, devices, camera serials): steve_hardware_bringup/config/robot_config.yaml
import sys as _sys
_sys.path.insert(0, os.path.join(get_package_share_directory("steve_hardware_bringup"), "config"))
try:
    from steve_config import robot_config  # noqa: E402
    ROBOT_CFG = robot_config()
except Exception as _e:  # the config must never break the bringup: built-in defaults
    print(f"[WARN] robot_config.yaml not loaded ({_e}) - using built-in defaults. Rebuild: "
          "colcon build --symlink-install --packages-select steve_hardware_bringup")
    ROBOT_CFG = {"network": {"ur_robot_ip": "192.168.1.102", "ur_reverse_ip": ""},
                 "devices": {"relayboard": "/dev/neo-relayboard", "lidar_1": "/dev/neo-s300-1",
                             "lidar_2": "/dev/neo-s300-2"},
                 "cameras": {"pan_tilt_l515_serial": "", "wrist_d405_serial": ""}}


def _start_joy_restart_watcher():
    """Start scripts/joy_bringup_restart in the detached screen session `joywatch` unless it runs."""
    import shutil
    import subprocess
    if shutil.which("screen") is None:
        print("[hardware_bringup] screen not installed: no joystick bringup restart")
        return
    sessions = subprocess.run(["screen", "-list"], capture_output=True, text=True).stdout
    if ".joywatch\t" in sessions or ".joywatch " in sessions:
        return
    from ament_index_python.packages import get_package_prefix
    exe = os.path.join(get_package_prefix("steve_hardware_bringup"), "lib", "steve_hardware_bringup",
                       "joy_bringup_restart")
    if not os.path.exists(exe):
        print("\033[33m[hardware_bringup] joy_bringup_restart not installed: no joystick bringup restart "
              "(colcon build --packages-select steve_hardware_bringup)\033[0m")
        return
    log = os.path.expanduser("~/ros_logs/joy_bringup_restart.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    subprocess.Popen(["screen", "-dmS", "joywatch", "-L", "-Logfile", log, "python3", exe],
                     start_new_session=True)
    print(f"[hardware_bringup] joystick bringup restart watcher started (screen joywatch, log {log}): "
          "hold Back + Start 3 s")


def execution_stage(
    context: LaunchContext,
    robot_namespace,
    arm_type,
    robot_ip,
    enable_camera,
    enable_pan_tilt,
):

    arm_typ = str(arm_type.perform(context))
    arm_tool = LaunchConfiguration("arm_tool").perform(context)
    
    # Normalize booleans to lowercase string for xacro
    enable_cam = str(enable_camera.perform(context)).lower()
    enable_pt = str(enable_pan_tilt.perform(context)).lower()

    rp_ns = ""
    if robot_namespace.perform(context) != "/":
        rp_ns = robot_namespace.perform(context) + "/"

    launches = []
    pkg_share = get_package_share_directory("steve_hardware_bringup")

    # Process URDF with xacro (use main URDF from steve_simulation directly)
    # The wrapper mmo_700_real.urdf.xacro doesn't properly instantiate the robot
    neo_sim_pkg = get_package_share_directory("steve_simulation")
    urdf_file = os.path.join(neo_sim_pkg, "robots", "mmo_700", "mmo_700.urdf.xacro")

    if not os.path.exists(urdf_file):
        raise FileNotFoundError(
            f"URDF xacro file not found at {urdf_file}. "
            "Please ensure steve_simulation package is installed"
        )

    # Process xacro with appropriate arguments for real robot
    robot_description_content = xacro.process_file(
        urdf_file,
        mappings={
            "use_gazebo": "false",
            "arm_type": arm_typ,
            "include_wrist_camera": enable_cam,
            "include_depth_camera": "false",
            # the tower is always in the description (an obstacle for TF / RViz / MoveIt / WBC);
            # enable_pan_tilt only switches its motors + camera
            "include_pan_tilt": "true",
            # ability_hand: the Ability Hand + the D415 on its wrist collar beside the palm; camera: the D415
            # mount under the flange; robotiq_2f_85: the gripper links/TF (no gripper ros2_control here: the
            # knuckle angle comes from steve_grasping robotiq_urcap_gripper); none: bare flange
            "arm_tool": arm_tool,
            "gripper_hw": "none",
        },
    ).toxml()

    # Start robot state publisher
    start_robot_state_publisher_cmd = Node(
        package="robot_state_publisher",
        executable="robot_state_publisher",
        name="steve_robot_state_publisher",
        output="screen",
        namespace=robot_namespace,
        parameters=[
            {"robot_description": robot_description_content, "frame_prefix": rp_ns}
        ],
    )

    launches.append(start_robot_state_publisher_cmd)

    # 1. Robot Base (Relayboard + Kinematics)
    robot_base = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(pkg_share, "launch", "robot_base.launch.py")
        ),
        launch_arguments={"namespace": robot_namespace}.items(),
    )
    launches.append(robot_base)

    # 2. LiDAR Sensors
    lidar = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(pkg_share, "launch", "lidar.launch.py")
        ),
        launch_arguments={"namespace": robot_namespace}.items(),
    )
    launches.append(lidar)

    # 3. Teleop (off for WBC tests: neo_teleop2 publishes /cmd_vel continuously and
    #    would override the controller's base commands)
    if LaunchConfiguration("enable_joystick").perform(context).lower() == "true":
        teleop = IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(pkg_share, "launch", "teleop.launch.py")
            ),
            launch_arguments={"namespace": robot_namespace}.items(),
        )
        launches.append(teleop)

        # Joystick arm poses (steve_manipulation joy_arm, if installed): hold LB + Y -> explore,
        # LB + B -> parked, LB + RT / LT -> gripper close / open; release = it stops
        if LaunchConfiguration("joy_arm").perform(context).lower() == "true":
            # never let a missing / not-yet-built joy_arm break the bringup (2026-12-16: an old
            # steve_manipulation without joy_arm aborted the whole launch)
            try:
                from ament_index_python.packages import get_package_prefix
                joy_arm_exe = os.path.join(get_package_prefix("steve_manipulation"), "lib",
                                           "steve_manipulation", "joy_arm")
            except PackageNotFoundError:
                joy_arm_exe = None
            if joy_arm_exe and os.path.exists(joy_arm_exe):
                # LB + RT / LT close / open the gripper: GripperCommand position of "closed" for the tool
                launches.append(Node(package="steve_manipulation", executable="joy_arm",
                                     name="joy_arm", output="screen",
                                     parameters=[{"gripper_closed": 1.0 if arm_tool == "ability_hand" else 0.7929}]))
            else:
                print("\033[33m[hardware_bringup] steve_manipulation joy_arm not installed: no joystick "
                      "arm poses (pull + colcon build --packages-select steve_manipulation)\033[0m")

        # Joystick arm / whole body (steve_wbc joy_wbc, if installed): hold LB -> the sticks move the
        # gripper with the arm only, LB + RB -> with base and arm (WBC QP); release = stop.
        # neo_teleop2 stays silent while LB is held (inhibit_button).
        if LaunchConfiguration("joy_wbc").perform(context).lower() == "true":
            try:
                from ament_index_python.packages import get_package_prefix
                joy_wbc_exe = os.path.join(get_package_prefix("steve_wbc"), "lib", "steve_wbc", "joy_wbc")
            except PackageNotFoundError:
                joy_wbc_exe = None
            if joy_wbc_exe and os.path.exists(joy_wbc_exe):
                launches.append(Node(package="steve_wbc", executable="joy_wbc", name="joy_wbc",
                                     output="screen", emulate_tty=True,
                                     arguments=["--bringup_tool", arm_tool]))
            else:
                print("\033[33m[hardware_bringup] steve_wbc joy_wbc not installed: no joystick arm / "
                      "whole-body control (pull + colcon build --packages-select steve_wbc)\033[0m")

        # Joystick bringup restart (hold Back + Start 3 s): a watcher in its own screen session
        # `joywatch`, outside this launch, so it survives the restart it triggers and works when
        # the bringup hangs. Started once; it keeps running across bringup restarts.
        if LaunchConfiguration("joy_restart").perform(context).lower() == "true":
            _start_joy_restart_watcher()

    # 4. UR5e Arm
    if arm_typ in ["ur5", "ur10", "ur5e", "ur10e"]:
        ur_arm = IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(pkg_share, "launch", "ur5e_arm.launch.py")
            ),
            launch_arguments={
                "ur_type": arm_typ,
                "robot_ip": robot_ip,
                "tf_prefix": arm_typ,
                # Robotiq 2F-85: the Robotiq URCap owns the tool connector (24 V, RS-485). With tool communication
                # the driver's script sets the tool voltage to tool_voltage (0 V) and takes the RS-485 — the
                # gripper loses power and the URCap's socket answers "?" (2026-11-10)
                "use_tool_communication": "false" if arm_tool == "robotiq_2f_85" else "true",
                # the driver sends the control script itself: no External Control program on the pendant
                "headless_mode": LaunchConfiguration("ur_headless").perform(context).lower(),
            }.items(),
        )
        arm_stack = [ur_arm]

        # Robotiq 2F-85: GripperCommand /gripper_controller/gripper_cmd over the URCap socket (steve_grasping)
        if arm_tool == "robotiq_2f_85" and LaunchConfiguration("launch_gripper").perform(context).lower() == "true":
            try:
                gripper_launch = os.path.join(get_package_share_directory("steve_grasping"), "launch",
                                              "robotiq_2f85.launch.py")
                if os.path.exists(gripper_launch):
                    arm_stack.append(IncludeLaunchDescription(
                        PythonLaunchDescriptionSource(gripper_launch),
                        launch_arguments={"robot_ip": robot_ip.perform(context)}.items(),
                    ))
                else:  # an install from before the 2F-85 (2026-11-11: the whole bringup died on the missing file)
                    print("\033[31m[hardware_bringup] steve_grasping is installed without robotiq_2f85.launch.py: "
                          "no Robotiq gripper bridge — rebuild it: colcon build --symlink-install "
                          "--packages-select steve_grasping\033[0m")
            except PackageNotFoundError:
                print("[hardware_bringup] steve_grasping not installed: no Robotiq gripper bridge "
                      "(repos.sh sync test)")

        # power on + brake release, (re)start the control script (headless: resend; else PLAY External
        # Control) and keep the trajectory controller active — never clears a protective / EM stop
        if LaunchConfiguration("ur_autostart").perform(context).lower() == "true":
            arm_stack.append(Node(
                package="steve_hardware_bringup",
                executable="ur_autostart",
                name="ur_autostart",
                output="screen",
                parameters=[{
                    "robot_ip": robot_ip.perform(context),
                    "headless": LaunchConfiguration("ur_headless").perform(context).lower() == "true",
                    "power_on": LaunchConfiguration("ur_power_on").perform(context).lower() == "true",
                }],
            ))

        # cold boot: the robot PC is up before the UR controller — a driver started too early hangs
        # ("Stream is connected but failed to read"), its controllers never come up and the arm stays
        # stopped until the bringup is restarted. The driver, its controllers and ur_autostart therefore
        # start only once the UR answers (wait_for_ur); base, LiDARs etc. start right away
        ur_wait = LaunchConfiguration("ur_wait").perform(context).lower()
        if ur_wait in ("running", "booted", "true"):
            wait_ur = Node(
                package="steve_hardware_bringup",
                executable="wait_for_ur",
                name="wait_for_ur",
                output="screen",
                arguments=[robot_ip.perform(context)] + (["--running"] if ur_wait == "running" else []),
            )
            launches.append(wait_ur)
            launches.append(RegisterEventHandler(OnProcessExit(target_action=wait_ur, on_exit=arm_stack)))
        else:
            launches.extend(arm_stack)

        # Sole publisher to forward_velocity_controller: zero velocity if the commanding
        # script stops sending (respawned, so the arm is never left with a stale velocity)
        launches.append(Node(
            package="steve_hardware_bringup",
            executable="arm_velocity_watchdog",
            name="arm_velocity_watchdog",
            output="screen",
            respawn=True,
            respawn_delay=0.5,
        ))

    # Table model in RViz (MarkerArray /table_probe/markers, odom): the latest `table_probe`
    # result, reloaded whenever it is measured again (table_viz:= '' disables it)
    table_viz = LaunchConfiguration("table_viz").perform(context)
    if table_viz:
        launches.append(Node(
            package="steve_wbc",
            executable="table_probe",
            name="table_viz",
            output="screen",
            arguments=["--show", table_viz],
            respawn=True,
            respawn_delay=5.0,
        ))

    # 5. Pan-Tilt Unit
    if enable_pt == "true" or enable_pt == "True":
        pan_tilt = IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(pkg_share, "launch", "pan_tilt.launch.py")
            ),
            launch_arguments={
                "namespace": robot_namespace,
                "enable_camera": enable_camera,
            }.items(),
        )
        launches.append(pan_tilt)
    else:
        # motors off: publish the tower joints at their rest angles (complete TF / robot state)
        launches.append(Node(
            package="steve_hardware_bringup",
            executable="pan_tilt_static_state",
            name="pan_tilt_static_state",
            output="screen",
        ))

    # 6. Wrist camera (D415/D405, model + serial from robot_config.yaml)
    if LaunchConfiguration("enable_wrist_camera").perform(context).lower() == "true":
        launches.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(pkg_share, "launch", "wrist_camera.launch.py"))))

    # Relaying lidar data to /scan topic
    relay_topic_lidar1 = Node(
        package="topic_tools",
        executable="relay",
        name="steve_relay_lidar1",
        namespace=robot_namespace,
        output="screen",
        parameters=[
            {
                "input_topic": robot_namespace.perform(context)
                + "lidar_1/scan_filtered",
                "output_topic": robot_namespace.perform(context) + "scan",
            }
        ],
    )

    relay_topic_lidar2 = Node(
        package="topic_tools",
        executable="relay",
        name="steve_relay_lidar2",
        namespace=robot_namespace,
        output="screen",
        parameters=[
            {
                "input_topic": robot_namespace.perform(context)
                + "lidar_2/scan_filtered",
                "output_topic": robot_namespace.perform(context) + "scan",
            }
        ],
    )

    launches.append(relay_topic_lidar1)
    launches.append(relay_topic_lidar2)

    return launches


def generate_launch_description():
    # Launch configurations
    robot_namespace = LaunchConfiguration("robot_namespace")
    arm_type = LaunchConfiguration("arm_type")
    robot_ip = LaunchConfiguration("robot_ip")
    enable_camera = LaunchConfiguration("enable_camera")
    enable_pan_tilt = LaunchConfiguration("enable_pan_tilt")

    context_arguments = [
        robot_namespace,
        arm_type,
        robot_ip,
        enable_camera,
        enable_pan_tilt,
    ]

    # Declare the launch arguments
    declare_namespace_cmd = DeclareLaunchArgument(
        "robot_namespace",
        default_value="",
        description="Top-level namespace for the robot",
    )

    declare_arm_cmd = DeclareLaunchArgument(
        "arm_type",
        default_value="ur5e",
        description="Arm type - Options: ur5, ur5e, ur10, ur10e",
    )

    declare_robot_ip_cmd = DeclareLaunchArgument(
        "robot_ip",
        default_value=str(ROBOT_CFG["network"]["ur_robot_ip"]),  # robot_config.yaml
        description="IP address of the UR arm",
    )

    declare_camera_cmd = DeclareLaunchArgument(
        "enable_camera",
        default_value="false",  # pan-tilt tower (motors + L515) not in use for now
        description="Enable RealSense L515 camera - Options: true/false",
    )

    declare_wrist_camera_cmd = DeclareLaunchArgument(
        "enable_wrist_camera",
        default_value="false",  # the wrist D435i is on the PC's USB (steve_wbc gripper_camera.launch.py), 2026-11-12
        description="Enable the wrist RealSense (model + serial from robot_config.yaml) - Options: true/false",
    )

    declare_pan_tilt_cmd = DeclareLaunchArgument(
        "enable_pan_tilt",
        default_value="false",  # pan-tilt tower (motors + L515) not in use for now
        description="Enable pan-tilt motors - Options: true/false",
    )

    declare_joystick_cmd = DeclareLaunchArgument(
        "enable_joystick",
        default_value="true",
        description="Joystick teleop (joy + neo_teleop2) - false for WBC / MoveIt base tests",
    )

    declare_joy_arm_cmd = DeclareLaunchArgument(
        "joy_arm",
        default_value="true",
        description="with enable_joystick: arm to the named poses from the pad (steve_manipulation joy_arm): "
                    "hold LB + Y -> explore, LB + B -> parked; release = stop; no collision checking",
    )
    declare_joy_wbc_cmd = DeclareLaunchArgument(
        "joy_wbc",
        default_value="true",
        description="with enable_joystick: move the gripper from the sticks (steve_wbc joy_wbc): hold LB = arm "
                    "only, LB + RB = whole body (base + arm); release = stop",
    )
    declare_joy_restart_cmd = DeclareLaunchArgument(
        "joy_restart",
        default_value="true",
        description="with enable_joystick: restart the bringup by holding Back + Start for 3 s "
                    "(scripts/joy_bringup_restart in screen session joywatch)",
    )

    declare_table_viz_cmd = DeclareLaunchArgument(
        "table_viz",
        default_value="3114_table",   # room 3114's T-table since 2026-11-18 (was lab_table)
        description="table model shown in RViz (steve_wbc config/tables/<name>.yaml, reloaded on "
                    "change); '' = off",
    )

    declare_ur_autostart_cmd = DeclareLaunchArgument(
        "ur_autostart",
        default_value="true",
        description="keep the arm ready: power on + brake release (ur_power_on), start the control script "
                    "(ur_headless: resend; else PLAY External Control), keep scaled_joint_trajectory_controller "
                    "active. Never clears a protective / EM stop, never sends a motion",
    )
    declare_ur_headless_cmd = DeclareLaunchArgument(
        "ur_headless",
        default_value="true",
        description="UR driver in headless mode: it sends the control script itself, no program on the "
                    "pendant (needs Remote Control mode); false: the External Control program",
    )
    declare_ur_wait_cmd = DeclareLaunchArgument(
        "ur_wait",
        default_value="running",
        description="when the UR driver (+ its controllers, ur_autostart) starts: running = once the arm is powered on "
                    "with brakes released (at the pendant) | booted = once the UR controller answers | false = at "
                    "once. The base, LiDARs etc. always start right away",
    )
    declare_ur_power_on_cmd = DeclareLaunchArgument(
        "ur_power_on",
        default_value="true",
        description="ur_autostart powers the arm on and releases the brakes (the joints click and may move "
                    "~1 mm) when it is off, safety NORMAL and in Remote Control",
    )

    # Opaque function for configuring all hardware
    opq_function = OpaqueFunction(function=execution_stage, args=context_arguments)

    declare_arm_tool_cmd = DeclareLaunchArgument(
        "arm_tool",
        default_value="robotiq_2f_85",
        description="End effector in the robot description: robotiq_2f_85 (Robotiq 2F-85 on the tool connector, "
                    "the current setup since 2026-11-10; starts its GripperCommand bridge and the UR driver "
                    "without tool communication), ability_hand (Ability Hand, D435i on the wrist at the palm "
                    "side), camera (D415 on a post under the flange) or none (bare flange)",
    )
    declare_launch_gripper_cmd = DeclareLaunchArgument(
        "launch_gripper",
        default_value="true",
        description="arm_tool:=robotiq_2f_85: start steve_grasping robotiq_2f85.launch.py (GripperCommand "
                    "/gripper_controller/gripper_cmd via the Robotiq URCap)",
    )

    ld = LaunchDescription()
    ld.add_action(declare_arm_tool_cmd)
    ld.add_action(declare_launch_gripper_cmd)
    ld.add_action(declare_namespace_cmd)
    ld.add_action(declare_arm_cmd)
    ld.add_action(declare_robot_ip_cmd)
    ld.add_action(declare_camera_cmd)
    ld.add_action(declare_pan_tilt_cmd)
    ld.add_action(declare_wrist_camera_cmd)
    ld.add_action(declare_joystick_cmd)
    ld.add_action(declare_joy_arm_cmd)
    ld.add_action(declare_joy_wbc_cmd)
    ld.add_action(declare_joy_restart_cmd)
    ld.add_action(declare_ur_autostart_cmd)
    ld.add_action(declare_ur_wait_cmd)
    ld.add_action(declare_ur_headless_cmd)
    ld.add_action(declare_ur_power_on_cmd)
    ld.add_action(declare_table_viz_cmd)
    ld.add_action(opq_function)

    return ld
