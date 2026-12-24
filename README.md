# steve_hardware_bringup

**Hardware Initialization Package** for the Steve Butler robot.

This package manages the startup and coordination of all physical robot components. It relies on drivers provided by **`steve_essentials`**.

## Overview

The robot is designed for **hands-off startup**:
1. **Power On**: Turn the key switch to ON (and the UR controller; pendant in **Remote Control**).
2. **Auto-Start**: when the `neobotix` user logs in (`~/.config/autostart/ROS-Neobotix-Autostart.desktop`)
   `~/ROS_AUTOSTART.sh` starts the bringup in the screen session `bringup`. By hand: the alias `bringup`.
3. **Initialization**:
   - **Base**: MMO-700 omnidirectional platform.
   - **Arm**: UR5e with the Robotiq 2F-85. `ur_autostart` powers the arm on, releases the brakes and
     starts the control script itself (headless, no program on the pendant): see `ur_autostart` below.
   - **Sensors**: both SICK S300 LiDARs. The pan-tilt tower (L515) is off the robot; the wrist D435i is
     on the PC's USB.
   - **Input**: Logitech F710 joystick: base, arm, gripper and a bringup restart — read
     [Joystick](#joystick-logitech-f710) before using it.

> **Plug the Ethernet cable in BEFORE the bringup starts.** Fast DDS only announces the network
> interfaces that existed when a node started: with the cable plugged in later, a laptop on the cable
> sees no robot topics (the web GUI then says "safety stop active (no LiDAR data)"). Restart the
> bringup (Back + Start for 3 s on the joystick) after plugging it in.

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

## Joystick (Logitech F710)

**Changed on 2026-12-16** — the pad now moves the arm and the gripper too, not only the base.
LB is the arm button: never hold LB unless you mean to move the arm.
**Since 2026-12-24** Start + a colour button can also start grasp runs that move the robot **on its own**
(only while the laptop program runs and its grasp buttons are switched on, see below).

Works with the X/D switch on the back in either position (X = XInput, D = DirectInput); the nodes
detect the layout. Every motion needs a button held the whole time: let go and it stops (except the
Start + colour button grasp runs and the wheel re-homing).

All of this is the `test` profile (this branch). The LB rows also need `steve_wbc` and
`steve_manipulation`; without them the bringup skips those nodes with a warning. The `dev` profile's
bringup drives only the base (RB) and has no Back + Start restart; holding LB there just stops the base.

| Hold | Does | Node |
|---|---|---|
| **RB** + sticks | drive the base (left stick: x / y, right stick: turn) | `neo_teleop2` |
| **LB** + sticks | move the gripper with the **arm only** (base still) | `steve_wbc joy_wbc` |
| **LB + RB** + sticks | move the gripper with the **whole body** (base + arm) | `steve_wbc joy_wbc` |
| **LB + Y** | arm to `explore` | `steve_manipulation joy_arm` |
| **LB + B** | arm to `parked` | `steve_manipulation joy_arm` |
| **LB + RT** | gripper **close** (until it holds an object or is closed) | `steve_manipulation joy_arm` |
| **LB + LT** | gripper **open** | `steve_manipulation joy_arm` |
| **Back + Start** for 3 s | restart the bringup | `scripts/joy_bringup_restart` |
| X (D mode) / A (X mode), base standing still | re-home the wheel steering: hold it alone for 2 s | Neobotix drivers |

**Grasp buttons** (`steve_wbc web_gui --joy` on the laptop, the lid may be closed). Hold both together for
1 s, in any order:

| Hold | Does |
|---|---|
| **Start + left stick pressed in** | grasp buttons **on** (they are off after the program starts) |
| **Start + right stick pressed in** | grasp buttons **off**, stops a run started from the joystick |
| **Start + X** (blue) | table probe: needed before the first grasp and after every bringup restart |
| **Start + B** (red) | grasp the static ball |
| **Start + Y** (yellow) | grasp the rolling ball |
| **Start + A** (green) | grasp a taught object: empty for now, refused |
| **Back** | stop any run |
| **LB** or **RB** | stop a run started from the joystick |

**A run moves the robot on its own: letting go does not stop it. Stay at the EM stop.** Every start, stop and refusal
is spoken by the laptop. Without a run RB and LB work as in the table above, grasp buttons on or off. Start it with
`NO_BROWSER=1 ./scripts/steve_gui.sh --joy` in the laptop's workspace; details in the `steve_wbc` README.

- **Gripper from the sticks** (LB, LB + RB), in the robot's frame (forward = the NEOBOTIX side):

  | Input | Gripper |
  |---|---|
  | left stick | forward / back, left / right |
  | right stick up / down | up / down |
  | right stick left / right | turn about the vertical |
  | D-pad up / down | tilt about the robot's left-right axis (up = tip up when it points forward) |
  | D-pad left / right | tilt about the robot's forward axis |

  Up to 0.10 m/s and 0.30 rad/s. With the sticks centred the gripper holds its pose. **LB alone**
  never moves the base. **LB + RB** goes through the WBC's QP: base and arm share the motion, and
  while the sticks are deflected the base also re-centres the arm, so the base may move when you
  only ask for "up". Press RB / let go of it under LB to switch between the two.
  The arm keeps 2 cm from its own body (cabinet, base, laptop, teach pendant) and from the floor, and
  stays inside its joint limits. The base keeps 10 cm (`--d_safe_lidar`) from whatever the LiDARs see,
  and does not move at all without fresh scans. **Tables and objects are not checked for the arm: watch it.**
  LB must be pressed fresh with the sticks centred. Releasing LB stops at once, and 0.5 s later the arm
  goes back to the trajectory controller. EM / scanner stop, no `/joy` for 0.3 s, a receiver reconnect
  or stale `/joint_states` / `/odom` also stop it, and LB must be pressed again. The arm is switched to
  velocity control (`arm_velocity_watchdog`) only when the sticks first move. `joy_wbc` refuses while
  a WBC run commands the arm (another publisher on `/arm_velocity_cmd`). An arm that an ended run left in
  velocity mode (`forward_velocity_controller` active, nobody commanding it) is taken over at the next LB press. While LB is held `neo_teleop2` publishes nothing
  (`inhibit_button: 4`), so `/cmd_vel` has a single source. Off with `joy_wbc:=false`.
  Log lines: `[joy_wbc]` in the bringup screen.
- **Arm poses**: the arm moves only while both buttons stay held, and only after the combination
  was pressed fresh. Releasing either button cancels the motion at once (the trajectory controller
  holds the arm where it is); press again to continue. No pose motion while RB is held, while the
  EM-stop system reports a stop, or when `/joy` stops arriving. Pressing Y / B while jogging with LB
  hands the arm back to the trajectory controller at once; `joy_arm` re-sends its goal for up to 2.5 s
  while that switch happens.
- **Gripper** (LB + RT close, LB + LT open): moves only while both are held. Letting go of either stops
  the fingers where they are; an object already gripped stays held. LB is required, so a trigger brushed
  by accident never drops an object. It works with RB held as well (whole body) and while jogging with
  the sticks. Not during an EM / scanner stop or a `/joy` dropout; press fresh after a reconnect.
  Triggers: buttons 6 / 7 in D mode, analog axes 2 / 5 in X mode (counted as pressed past halfway).
  Uses the GripperCommand `/gripper_controller/gripper_cmd` (2F-85 URCap bridge; Ability Hand bridge
  with `arm_tool:=ability_hand`, closed = 1.0). The move is a direct joint-space motion at 0.2 rad/s (like the web GUI arm
  buttons) **without collision checking**: watch the arm. It needs `scaled_joint_trajectory_controller`
  (active after the bringup; a WBC run switches the arm to velocity control).
- **Bringup restart**: runs in its own screen session `joywatch` (started by the first bringup,
  it survives the restarts and reads `/dev/input/js0` directly, so it works when the bringup hangs).
  It sends Ctrl-C to the `bringup` session, waits up to 20 s, closes it if needed and runs
  `~/ROS_AUTOSTART.sh` again. Ignored while LB or RB is held, once per press, at most every 30 s.
  Log: `~/ros_logs/joy_bringup_restart.log` (`screen -r joywatch`).
- **After a reconnect** (receiver unplugged / moved to another USB port, X/D switch flipped) the
  F710 reports untouched sticks as full scale. `neo_teleop2` treats such a stick as centred until it
  has been moved once, so you can drive right away (before 2026-12-16 the pad looked dead until a
  restart). Keep the USB receiver in a fixed port; it fell out during the lift ride on 2026-12-16.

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
- `enable_camera:=true` (default: false) — pan-tilt L515
- `enable_pan_tilt:=true` (default: false) — only with the pan-tilt tower mounted (taken off 2026-12-16): adds it to the URDF and starts its motors
- `enable_wrist_camera:=true` (default: false) — wrist RealSense on the robot's USB (`wrist_camera.launch.py`); the D435i on the 2F-85 is on the PC's USB instead (steve_wbc `gripper_camera.launch.py`)
- `enable_joystick:=true` (default: true) — `false` for WBC tests: `neo_teleop2` publishes
  `/cmd_vel` continuously and would override the controller's base commands
- `joy_arm:=true` (default: true, with the joystick) — LB + Y / LB + B arm poses (`steve_manipulation joy_arm`,
  skipped when `steve_manipulation` is not installed)
- `joy_wbc:=true` (default: true, with the joystick) — LB / LB + RB move the gripper with the arm only /
  the whole body (`steve_wbc joy_wbc`, skipped when `steve_wbc` is not installed)
- `joy_restart:=true` (default: true, with the joystick) — Back + Start 3 s restarts the bringup (screen `joywatch`)
- `ur_autostart:=true` (default: true) — `ur_autostart` node keeps the arm ready: powers it on and
  releases the brakes (`ur_power_on`, default true; the joints click and may move ~1 mm), starts the
  control script (headless: `resend_robot_program`, else PLAY on External Control) and
  re-activates `scaled_joint_trajectory_controller` after every script start. Only with safety
  NORMAL and the pendant in **Remote Control** (once: Settings → System → Remote Control → Enable,
  then Local → Remote at the top right). A protective stop or EM stop is never cleared
  automatically: release / clear it at the pendant, the arm then comes back by itself.
  Never sends a motion.
- `ur_headless:=true` (default: true) — UR driver in headless mode: it sends the control script
  itself, no program on the pendant. `false`: the External Control program (URCap).
- `ur_wait:=running|booted|false` (default `running`; `ROS_AUTOSTART.sh` passes `booted`) — when the UR
  driver, its controllers and `ur_autostart` start: once the arm is powered on with brakes released /
  once the UR controller answers / at once. The base, LiDARs and joystick always start right away.
- `ur_power_on:=false` — leave power-on and brake release to the pendant.
- `arm_tool:=robotiq_2f_85|ability_hand|camera|none` — end effector in the robot description/TF: `robotiq_2f_85`
  (default since 2026-11-10: the Robotiq 2F-85 on the tool connector; the UR driver then runs WITHOUT tool
  communication — with it the control script sets the tool voltage to 0 V and the gripper is dead — and
  `launch_gripper:=true` starts steve_grasping `robotiq_2f85.launch.py`, `GripperCommand`
  `/gripper_controller/gripper_cmd` via the Robotiq URCap's socket; pendant: Robotiq URCap, Tool I/O controlled
  by it at 24 V), `ability_hand` (the Ability Hand with the wrist camera,
  steve_simulation `ability_hand_tool.urdf.xacro`, links `ability_hand_*`; D435i on the wrist at the palm side since 2026-11-05), `camera` (the D415 on a post under the
  flange, links `d415_tool_*`) or `none` (bare flange). The camera's optical frame is
  always the calibrated TF from steve_wbc `gripper_camera.launch.py` (`mount:=ability_hand|camera_only`).
  MoveIt (`steve_manipulation`) and the WBC need it; set it in `ROS_AUTOSTART.sh`.
- `launch_gripper:=true` (default) — with `arm_tool:=robotiq_2f_85`, start the 2F-85's GripperCommand bridge.
- `table_viz:=3114_table` (default) — table model shown in RViz (steve_wbc `config/tables/<name>.yaml`); `''` = off.

`steve_manipulation` and `steve_wbc` launch files detect this running bringup (they look for
`/controller_manager`) and do **not** start a second UR driver (`launch_bringup:=auto`).

---

## Robot Configuration (`config/robot_config.yaml`)

Everything that can differ between robots, labs and re-wirings is in **one file**; all launch
files (this package, `steve_manipulation`, `steve_wbc`) take their defaults from it, so after a
change nothing else has to be edited. A launch argument still overrides.

| Section | Keys |
|---|---|
| `network` | `ur_robot_ip` (UR5e controller), `ur_reverse_ip` (this PC on the UR subnet, `""` = automatic) |
| `devices` | `relayboard`, `lidar_1`, `lidar_2` — stable udev names (not `/dev/ttyUSBx`) |
| `cameras` | `pan_tilt_l515_serial`, `wrist_d405_serial` — RealSense cameras bound by serial number, independent of USB ports and enumeration order (`""` = first camera found) |

```bash
export STEVE_ROBOT_CONFIG=/path/to/other_robot.yaml     # another file
export STEVE_UR_ROBOT_IP=192.168.1.50                   # one value, no edit (STEVE_<KEY> or STEVE_<SECTION>_<KEY>)
```

## Setup Check (`steve_doctor`)

```bash
ros2 run steve_hardware_bringup steve_doctor                 # network, serial devices, cameras
ros2 run steve_hardware_bringup steve_doctor --ros           # + are the robot topics alive?
ros2 run steve_hardware_bringup steve_doctor --write-config  # store the detected camera serials
```

* **Network**: this PC's addresses, whether one is on the UR subnet, ping + dashboard (29999) /
  RTDE (30004) ports, and from the UR dashboard the robot mode, whether the *External Control*
  program is playing and remote control; the host IP the URCap must use.
* **Serial devices**: each configured name exists and which USB device (vendor, product,
  serial) it is; all `ttyUSB*` / `ttyACM*` with their identities.
* **Cameras**: connected RealSense models and serials vs. the config.
* **ROS** (`--ros`): `/joint_states`, `/odom`, `/emergency_stop_state` (and its state), both
  filtered scans and both cameras publishing; `scaled_joint_trajectory_controller` active.

Every problem comes with a hint what to do.

**Stable device names (udev).** Plug the devices in, look up their `/dev/ttyUSBx` in the
`steve_doctor` list, then:

```bash
ros2 run steve_hardware_bringup steve_doctor --udev neo-relayboard=/dev/ttyUSB0 \
    neo-s300-1=/dev/ttyUSB1 neo-s300-2=/dev/ttyUSB2
sudo cp 99-steve.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger
```

The rules match the USB vendor/product/serial number (or, for devices without a serial, the
physical USB port — keep those on the same port).

## Safety (EM stop and scanner field)

`neo_relayboard_v2-2` publishes `/emergency_stop_state` (EM-stop buttons, S300 protective field
`scanner_stop`). The base driver stops on an EM stop. The scanner stop was taken out of the
latched EM stop (see "MODIFIED (Steve)" in `NeoRelayBoardNode.cpp`) so the drives are not
disabled and re-initialised on every field violation; the red protective field must still cut
motor power in hardware. The motion scripts (`steve_wbc` controllers, `steve_manipulation`
manipulator) subscribe to `/emergency_stop_state` and stop **base and arm** while an EM stop is
active or the scanner field is red — see `steve_manipulation/safety_stop.py`.

**Base driver timeouts and recovery** (`config/socket.yaml`, `config/kinematics.yaml`, MODIFIED (Steve)
in `neo_kinematics_omnidrive2`):
- `cmd_timeout: 0.3` — no `/cmd_vel` for 0.3 s → the base controller commands zero. Before
  2026-12-16 it logged "cmd_vel input timeout! Stopping now." but kept the last command.
- `trajectory_timeout: 0.25` — no wheel command from the base controller for 0.25 s → the wheels
  stop. 0.1 s stopped the wheels ~3× per second while driving (stop-and-go, 2026-12-16). The
  warning now prints the gap, the message's delivery latency and the longest control loop: send
  those lines when it happens again.
- Drives latched with **no** EM / scanner stop reported ("drive error under voltage" / "failure
  latched" on all wheels — a motor-power dip the relayboard did not see) are reactivated
  automatically after `failure_recover_delay` (2 s) when the EM state is clear and the base has
  been commanded zero for as long; at most `failure_recover_max` (3) times per
  `failure_recover_window` (60 s), then they stay off ("giving up": check battery, relay and
  connectors, restart the bringup). Before, only a bringup restart brought the base back.

---

## Remote PC (RViz, WBC, web GUI — Ethernet or Wi-Fi)

**Set a laptop up once** with the workspace script (Ubuntu 22.04 + Humble, NetworkManager):

```bash
./scripts/steve_laptop_setup.sh                   # options: <wired interface>, --dds-only, --no-keep-awake
```

It does everything in this section: the wired connection `steve-robot`, the Fast DDS profile, `~/.ros/steve_dds.sh`
in `~/.bashrc`, and keeps the laptop awake with the lid closed. Details and the manual way below.

### Ethernet (preferred for WBC runs)

Over Wi-Fi, gaps stop the WBC ("odom stale"); over the cable `/odom` arrives at a steady 100 Hz. The robot's wired
port (`192.168.60.90`) runs a DHCP server, so the laptop gets `192.168.60.x`.

* **The cable must never become the default route.** The robot does not route to the internet or the university
  network: if the laptop's internet traffic goes into the cable, everything else (SSH tunnels, `git`, the web GUI on
  another computer) hangs as soon as the cable is plugged in. `steve_laptop_setup.sh` sets `ipv4.never-default` on
  `steve-robot`; for an existing wired profile (e.g. `netplan-enp2s0`) do it by hand:

  ```bash
  nmcli connection modify <wired profile> ipv4.never-default yes ipv4.ignore-auto-dns yes
  ip route    # with the cable in: the only "default" line is on the Wi-Fi device
  ```

* **Cable before bringup.** Plug the cable in before the robot's bringup starts, or restart the bringup
  afterwards (Back + Start 3 s): bringup nodes started without the wired link are never seen over it.
* **No link** (`ip link` shows `NO-CARRIER`, NetworkManager `unavailable`): nothing is answering at the other end —
  robot PC off or rebooting (check whether `10.7.4.213` answers), wrong port on the robot, or the cable.
* **Wi-Fi vs. Ethernet is picked per terminal:** `~/.ros/steve_dds.sh` uses the Ethernet profile
  (`~/.ros/fastdds_steve_eth.xml`, generated from the Wi-Fi one with `192.168.60.90`) when the laptop has a
  `192.168.60.x` address, else Wi-Fi. A program keeps the link it started with: after plugging the cable in, open a new
  terminal (or `ros2 daemon stop`) and **restart long-running nodes** such as `web_gui` (its first line says
  `link ethernet`).

### Fast DDS over Wi-Fi

Multicast discovery is blocked on the lab Wi-Fi, and its access points drop fragmented UDP
packets — so a PC saw no topics, or small ones (`/odom`) but never `/robot_description` or images.

* **Robot:** `config/fastdds_steve.xml` (exported as `FASTRTPS_DEFAULT_PROFILES_FILE` in `~/.bashrc`
  and `~/ROS_AUTOSTART.sh`): UDP datagrams ≤ 1400 B, shared memory inside the robot.
* **PC:** `config/fastdds_remote_pc.xml` → copy to `~/.ros/fastdds_steve.xml`: unicast discovery to
  10.7.4.213 (one locator per robot participant) **and to 127.0.0.1** — without it the PC's own
  nodes (a camera driver on the PC, RViz, the WBC) never discover each other, as multicast is off —
  the same 1400 B limit, and a 16 MB shared-memory segment for camera images on the PC.
  Over Ethernet, `~/.ros/steve_dds.sh` swaps `10.7.4.213` for the robot's wired address by itself (see above).

```bash
source /opt/ros/humble/setup.bash && source ~/steve_ros2_ws/install/setup.bash
source ~/.ros/steve_dds.sh   # or by hand, Wi-Fi only:
# export ROS_DOMAIN_ID=69 RMW_IMPLEMENTATION=rmw_fastrtps_cpp FASTRTPS_DEFAULT_PROFILES_FILE=~/.ros/fastdds_steve.xml
ros2 daemon stop   # the daemon keeps old settings
rviz2              # RobotModel: topic /robot_description, Fixed Frame odom
```

### Keep the laptop awake (lid closed)

A laptop that suspends in the middle of a run drops the WBC and the GUI. `steve_laptop_setup.sh` writes
`/etc/systemd/logind.conf.d/steve-lid-ignore.conf` (`HandleLidSwitch`, `…ExternalPower`, `…Docked` = `ignore`),
reloads logind with `sudo systemctl kill -s HUP systemd-logind` (**not** `restart`, which can end the desktop
session) and turns GNOME's idle suspend off. The screen still blanks. Check:

```bash
busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandleLidSwitch
# s "ignore"
```

Undo: `sudo rm /etc/systemd/logind.conf.d/steve-lid-ignore.conf && sudo systemctl kill -s HUP systemd-logind`.
A closed laptop runs warmer: keep it on the charger and out of bags.

### A browser page on another computer (web GUI)

The laptop with the robot cable runs the page (e.g. `steve_wbc web_gui` on `localhost:8080`); a second computer —
also one on the university network (`131.220.x`), which cannot reach the lab's `10.7.4.x` — shows it through an SSH
tunnel **from** the robot laptop. The second computer needs an SSH server (`sudo apt install openssh-server`):

```bash
./scripts/steve_gui_remote.sh <user>@<other computer>    # then open http://localhost:8080 THERE
```

It prints nothing while the tunnel is up, reconnects after Wi-Fi drops, and says so when port 8080 is taken over
there (pass another port as the 2nd argument). By hand: `ssh -N -R 8080:localhost:8080 <user>@<other computer>`.
The GUI can stay on its default `--host 127.0.0.1`: only the tunnel's end sees it. (`--host 0.0.0.0` also works
inside the lab network, but then **anyone** on it can start the robot.) The Wi-Fi only carries the page: if it drops,
the robot's control over the cable keeps going but the remote STOP button is gone — keep the EM stop in reach.

## Logs (workspace default)

`env-hooks/steve_logging.sh.in` is sourced with `install/setup.bash` and makes, for this workspace:

* every node started by `ros2 launch` print to the screen **and** to log files
  (`OVERRIDE_LAUNCH_PROCESS_OUTPUT=full`: `launch.log`, `<node>-stdout.log`, `<node>-stderr.log`);
* every `ros2 launch <pkg> <file>` keep its logs in **`~/ros_logs/<launch file>_<date>_<time>/`** (the
  nodes' ROS log files + the launch's own folder), `~/ros_logs/latest` → the newest run.

```bash
ls ~/ros_logs/latest/                              # newest run
export OVERRIDE_LAUNCH_PROCESS_OUTPUT=screen       # this terminal: screen only
export ROS_LOG_DIR=~/.ros/log                      # this terminal: ROS's default log location
```

The second part is a shell function `ros2` (interactive shells that sourced the workspace);
`timeout ros2 launch ...`, `sudo` or other programs start the `ros2` binary directly and log to
ROS's default location (`~/.ros/log`) — with the full output (part 1) all the same.

## Hardware Dependencies

All hardware drivers are now consolidated in **`steve_essentials`**. This package (`steve_hardware_bringup`) orchestrates their launch.

- **Base Drivers**: `neo_relayboard_v2-2`, `neo_kinematics_omnidrive2`
- **Sensors**: `neo_sick_s300-2`, `realsense-ros`
- **Teleop**: `neo_teleop2`, `joy`

---

## Network Configuration

| Component | Value |
|---|---|
| Robot IP | `10.7.4.213` (lab Wi-Fi) |
| Ethernet Port | `192.168.60.90` (DHCP server: a laptop on the cable gets `192.168.60.x`) |
| Username | `neobotix` |
| UR5e controller | `network.ur_robot_ip` in `config/robot_config.yaml` (check: `steve_doctor`) |

**SSH Access:**
```bash
ssh neobotix@10.7.4.213      # Wi-Fi
ssh neobotix@192.168.60.90    # Ethernet cable
```

For more details on network setup, see the main [workspace README](../../README.md).

---

## Contributors & Acknowledgments

This project is developed at the **Humanoid Robots Lab (HRL)**, University of Bonn.

- **Shrikar Nakhye** - [GitHub](https://github.com/Itsshriks) | [Email](mailto:nakhyeshrikar@icloud.com)

### Acknowledgements
- **Rohit Menon** - For mentorship and technical guidance on Neobotix platforms.
- **Prof. Maren Bennewitz** - Head of the Humanoid Robots Lab, University of Bonn.