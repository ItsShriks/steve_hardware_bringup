# steve_hardware_bringup

**Hardware Initialization Package** for the Steve Butler robot.

This package manages the startup and coordination of all physical robot components. It relies on drivers provided by **`steve_essentials`**.

## Overview

The robot is designed for **hands-off startup**:
1. **Power On**: Turn the key switch to ON.
2. **Auto-Start**: The system automatically runs `ROS_AUTOSTART.sh` on boot.
3. **Initialization**:
   - **Base**: MMO-700 omnidirectional platform.
   - **Arm**: UR5e with Robotiq gripper.
   - **Sensors**: LiDARs. The pan-tilt tower with the L515 is off the robot (`enable_pan_tilt:=true enable_camera:=true` if it is mounted again).
   - **Input**: Logitech F710 joystick for base and arm, see [Joystick](#joystick-logitech-f710).

---

## Automatic Bringup (`ROS_AUTOSTART.sh`)

The robot is configured to automatically launch the hardware drivers safely inside a `screen` session on boot.

**To monitor the startup process:**
```bash
screen -r bringup
```

**To detach from the session:**
Press `Ctrl + A`, then `D`.

**Logs are available at:**
```bash
tail -f /home/neobotix/ros_logs/bringup.log
```

---

## Manual Launch (Development)

If you need to stop the automatic session and run drivers manually for debugging:

1. **Stop the auto-session:**
   ```bash
   screen -S bringup -X quit
   ```

2. **Launch drivers manually:**
   ```bash
   ros2 launch steve_hardware_bringup hardware_bringup.launch.py
   ```

**Optional Arguments:**
- `arm_type:=ur5e` (default: ur5e)
- `arm_tool:=robotiq_2f_85` (default) | `ability_hand` | `camera` | `none`: end effector in the robot description
- `enable_camera:=false`, `enable_pan_tilt:=false` (defaults): the pan-tilt tower
- `enable_joystick:=true`, `joy_arm:=true`, `joy_restart:=true` (defaults): joystick, its arm part, its bringup restart
- `ur_autostart:=true`, `ur_power_on:=true` (defaults): the bringup powers the arm on, **releases the brakes** and starts
  the control script. The pendant must be in Remote Control. Protective and EM stops are never cleared.
- `ur_wait:=booted` (default) | `running` (wait until the brakes are released at the pendant) | `false`

---

## Joystick (Logitech F710)

Base and arm are driven **separately**. Every motion needs its button held: let go and it stops. The X/D switch on
the back can be in either position.

| Hold | Does | Node |
|---|---|---|
| **RB** + sticks | drive the base (left stick: x / y, right stick: turn) | `neo_teleop2` |
| **LB** + sticks | move the gripper, base still | `joy_jog` |
| **LB + Y** | arm to `explore` | `joy_arm` |
| **LB + B** | arm to `parked` | `joy_arm` |
| **LB + RT / LT** | close / open the gripper (needs a gripper node, see below) | `joy_arm` |
| **LB + RB** | nothing moves | |
| **Back + Start** for 3 s | restart the bringup | `joy_bringup_restart` |

With **LB** held, in the robot's frame (forward = the NEOBOTIX side), up to 0.10 m/s and 0.30 rad/s:

| Input | Gripper |
|---|---|
| left stick | forward / back, left / right |
| right stick up / down | up / down |
| right stick left / right | turn about the vertical |
| D-pad up / down, left / right | tilt about the robot's left-right / forward axis |

- **Watch the arm.** `joy_jog` stops before joint limits, the floor and the robot's own body, using coarse shapes. It
  does not know about tables, objects, people or cables. `explore` / `parked` are direct joint moves with **no
  collision check at all**.
- Press LB fresh and with the sticks centred. An EM or scanner stop, 0.3 s without `/joy` or a receiver reconnect stop
  the arm; then release LB and press it again.
- `joy_jog` uses velocity control through `arm_velocity_watchdog` and gives the arm back to the trajectory controller
  0.5 s after LB is released. It refuses while another node publishes `/arm_velocity_cmd`.
- The gripper buttons send a `GripperCommand` action to `/gripper_controller/gripper_cmd`. This package starts no node
  that offers it; without one they only log a warning.
- The poses are in `config/arm_poses.yaml`.
- The restart watcher runs in its own screen session (`screen -r joywatch`, log `~/ros_logs/joy_bringup_restart.log`),
  so it also works when the bringup hangs.

---

## Remote PC (RViz etc. over Wi-Fi)

Multicast discovery is blocked on the lab Wi-Fi, and its access points drop fragmented UDP
packets — so a PC saw no topics, or small ones (`/odom`) but never `/robot_description` or images.

* **Robot:** `config/fastdds_steve.xml` (exported as `FASTRTPS_DEFAULT_PROFILES_FILE` in `~/.bashrc`
  and `~/ROS_AUTOSTART.sh`): UDP datagrams ≤ 1400 B, shared memory inside the robot.
* **PC:** `config/fastdds_remote_pc.xml` → copy to `~/.ros/fastdds_steve.xml`: unicast discovery to
  10.7.4.213 (one locator per robot participant) **and to 127.0.0.1** — without it the PC's own
  nodes (a camera driver on the PC, RViz, the WBC) never discover each other, as multicast is off —
  the same 1400 B limit, and a 16 MB shared-memory segment for camera images on the PC.
  Over Ethernet replace `10.7.4.213` by the robot's wired address.

```bash
source /opt/ros/humble/setup.bash && source ~/steve_ros2_ws/install/setup.bash
export ROS_DOMAIN_ID=69 RMW_IMPLEMENTATION=rmw_fastrtps_cpp FASTRTPS_DEFAULT_PROFILES_FILE=~/.ros/fastdds_steve.xml
ros2 daemon stop   # the daemon keeps old settings
rviz2              # RobotModel: topic /robot_description, Fixed Frame odom
```

## Hardware Dependencies

All hardware drivers are now consolidated in **`steve_essentials`**. This package (`steve_hardware_bringup`) orchestrates their launch.

- **Base Drivers**: `neo_relayboard_v2-2`, `neo_kinematics_omnidrive2`
- **Sensors**: `neo_sick_s300-2`, `realsense-ros`
- **Teleop**: `neo_teleop2`, `joy`

---

## Network Configuration

| Component | Value |
|---|---|
| Robot IP | `10.7.4.213` |
| Ethernet Port | `192.168.60.90` |
| Username | `neobotix` |

**SSH Access:**
```bash
ssh neobotix@10.7.4.213
```

For more details on network setup, see the main [workspace README](../../README.md).

---

### Acknowledgements
- **Rohit Menon** - For mentorship and technical guidance on Neobotix platforms.
- **Prof. Maren Bennewitz** - Head of the Humanoid Robots Lab, University of Bonn.