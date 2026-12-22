#!/usr/bin/env python3
"""
Main Hardware Bringup Launch File
Launches all hardware components for the Steve robot
"""

import os

import xacro
from ament_index_python.packages import get_package_share_directory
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

    def enabled(name):
        return LaunchConfiguration(name).perform(context).lower() == "true"
    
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
            "include_pan_tilt": enable_pt,
            # robotiq_2f_85 adds the gripper links/TF (no gripper ros2_control here)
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

    # 3. Joystick: base and arm are driven separately (README "Joystick")
    has_arm = arm_typ in ["ur5", "ur10", "ur5e", "ur10e"]
    if enabled("enable_joystick"):
        # base: hold RB (silent while LB is held)
        launches.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(pkg_share, "launch", "teleop.launch.py")
            ),
            launch_arguments={"namespace": robot_namespace}.items(),
        ))
        # arm: hold LB + sticks (joy_jog), LB + Y / B named poses, LB + RT / LT gripper (joy_arm)
        if has_arm and enabled("joy_arm"):
            for name in ("joy_jog", "joy_arm"):
                launches.append(Node(package="steve_hardware_bringup", executable=name, name=name,
                                     output="screen", parameters=[{"joint_prefix": arm_typ}]))
        # hold Back + Start 3 s: restart the bringup
        if enabled("joy_restart"):
            _start_joy_restart_watcher()

    # 4. UR5e Arm
    if has_arm:
        ur_arm = IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(pkg_share, "launch", "ur5e_arm.launch.py")
            ),
            launch_arguments={
                "ur_type": arm_typ,
                "robot_ip": robot_ip,
                "tf_prefix": arm_typ,
                # Robotiq 2F-85: its URCap owns the tool connector (24 V, RS-485); with tool communication the
                # driver switches the tool voltage off and the gripper loses power
                "use_tool_communication": "false" if arm_tool == "robotiq_2f_85" else "true",
                # the driver sends the control script itself: no External Control program on the pendant
                "headless_mode": LaunchConfiguration("ur_headless").perform(context).lower(),
            }.items(),
        )
        arm_stack = [ur_arm]

        # power on + brake release, (re)start the control script, keep the trajectory controller active;
        # never clears a protective / EM stop, never sends a motion
        if enabled("ur_autostart"):
            arm_stack.append(Node(
                package="steve_hardware_bringup",
                executable="ur_autostart",
                name="ur_autostart",
                output="screen",
                parameters=[{
                    "robot_ip": robot_ip.perform(context),
                    "headless": enabled("ur_headless"),
                    "power_on": enabled("ur_power_on"),
                }],
            ))

        # cold boot: a UR driver started before the UR controller has booted hangs, so it waits for it;
        # base, LiDARs etc. start right away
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

        # velocity commands for the arm go through this: zero as soon as the sender stops
        launches.append(Node(
            package="steve_hardware_bringup",
            executable="arm_velocity_watchdog",
            name="arm_velocity_watchdog",
            output="screen",
            respawn=True,
            respawn_delay=0.5,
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
        default_value="192.168.1.102",
        description="IP address of the UR arm",
    )

    declare_camera_cmd = DeclareLaunchArgument(
        "enable_camera",
        default_value="false",  # the L515 was on the pan-tilt tower
        description="Enable RealSense L515 camera - Options: true/false",
    )

    declare_pan_tilt_cmd = DeclareLaunchArgument(
        "enable_pan_tilt",
        default_value="false",  # tower taken off the robot (2026-12-16)
        description="Pan-tilt tower mounted: in the robot description, motors started - Options: true/false",
    )

    # Opaque function for configuring all hardware
    opq_function = OpaqueFunction(function=execution_stage, args=context_arguments)

    declare_arm_tool_cmd = DeclareLaunchArgument(
        "arm_tool",
        default_value="robotiq_2f_85",
        description="End effector: robotiq_2f_85 (on the robot: gripper + D435i wrist camera), ability_hand, "
                    "camera or none",
    )
    joystick_and_arm_args = [
        DeclareLaunchArgument(name, default_value=default, description=text) for name, default, text in (
            ("enable_joystick", "true", "Joystick: base (RB), arm (LB), bringup restart - true/false"),
            ("joy_arm", "true", "with enable_joystick: arm and gripper from the pad (hold LB) - true/false"),
            ("joy_restart", "true", "with enable_joystick: hold Back + Start 3 s to restart the bringup - true/false"),
            ("ur_autostart", "true", "Keep the arm ready (power, brakes, control script, trajectory controller); "
                                     "never clears a protective / EM stop, never sends a motion - true/false"),
            ("ur_power_on", "true", "ur_autostart powers the arm on and releases the brakes (the joints click and "
                                    "may move ~1 mm); needs Remote Control on the pendant - true/false"),
            ("ur_headless", "true", "The UR driver sends the control script itself, no program on the pendant - "
                                    "true/false"),
            ("ur_wait", "booted", "Start the UR driver once the UR controller answers (booted), once the brakes are "
                                  "released (running), or at once (false)"),
        )]

    ld = LaunchDescription()
    ld.add_action(declare_arm_tool_cmd)
    for arg in joystick_and_arm_args:
        ld.add_action(arg)
    ld.add_action(declare_namespace_cmd)
    ld.add_action(declare_arm_cmd)
    ld.add_action(declare_robot_ip_cmd)
    ld.add_action(declare_camera_cmd)
    ld.add_action(declare_pan_tilt_cmd)
    ld.add_action(opq_function)

    return ld
