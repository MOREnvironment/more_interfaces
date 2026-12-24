# ✉️ MORE Interfaces

`more_interfaces` is the one ROS 2 interface package of the project. It holds messages and services only (no code, no topic names) and
adds to the standard [`common_interfaces`](https://github.com/ros2/common_interfaces) every custom type the project needs and standard ROS 2 does not have:

- the vehicle API: the orders a vehicle takes and the reports it gives, generated from the vehicle contract's definition file (do not edit by hand);
- maritime sensing: ranges, water column, sonar, acoustic positioning and text and transmit-status messages.

It builds on ROS 2 Jazzy and Lyrical.

## Table of contents

- [1. Repository structure](#1-repository-structure)
- [2. Prerequisites](#2-prerequisites)
  - [2.1. Create or reuse a ROS 2 workspace](#21-create-or-reuse-a-ros-2-workspace)
- [3. Clone the repository](#3-clone-the-repository)
- [4. Build the package](#4-build-the-package)
- [4. Use the package](#4-use-the-package)
  - [4.1. Check the interfaces](#41-check-the-interfaces)
  - [4.2. Using the messages in your own code](#42-using-the-messages-in-your-own-code)
- [5. Type groups](#5-type-groups)
- [6. Build and test in Docker](#6-build-and-test-in-docker)
- [7. Planned maritime-specific interfaces](#7-planned-maritime-specific-interfaces)
- [8. Existing ROS 2 interfaces](#8-existing-ros-2-interfaces)
- [📝 Credits](#-credits)

## 1. Repository structure

The repository follows the usual ROS 2 interface layout:

```text
more_interfaces/
├── CMakeLists.txt
├── package.xml
├── msg/        # message definitions (generated and hand-written)
├── srv/        # service definitions (vehicle API)
├── cmake/      # interface_files.cmake: the list of generated files (written by the generator)
├── tools/      # generate_interfaces.py: the vehicle-API generator; export_definition.py: the one-time export of the definition file;
│               # record_type_hashes.py: writes type_hashes.yaml from a build and checks a build against it
├── test/       # round-trip tests of every type; tests of the generator
├── docker/     # build and test environment (ROS 2 Lyrical)
├── type_hashes.yaml # the type hash of every type of this package, the same on every supported distribution
└── GENERATED_FROM   # the contract commit and the sha256 of the definition file the generated files come from
```

## 2. Prerequisites

- ROS 2 **Jazzy** installed (and working `ros2` CLI)
- `colcon` build tools installed:
  ```bash
  sudo apt update
  sudo apt install python3-colcon-common-extensions
  ```
- A ROS 2 workspace (e.g. `more_ws`) or any other worskpace


### 2.1. Create or reuse a ROS 2 workspace

If you already have a workspace (e.g. `~/more_ws`) or other worskpace, you can skip this step.

```bash
mkdir -p ~/more_ws/src
cd ~/more_ws/src
```

## 3. Clone the repository

Clone `more_interfaces` into the `src` folder of your workspace:

```bash
cd ~/more_ws/src

# SSH:
git clone git@github.com:MOREnvironment/more_interfaces.git

# or HTTPS:
git clone https://github.com/MOREnvironment/more_interfaces.git
```

After this, your workspace should look like:

```text
more_ws/
├── src/
│   └── more_interfaces/
├── build/   (created after first build)
└── install/ (created after first build)
```

## 4. Build the package

From the **workspace root**:

```bash
cd ~/more_ws

# Source ROS 2 Jazzy underlay
source /opt/ros/jazzy/setup.bash

# Build only this package (optional but recommended)
colcon build --packages-select more_interfaces
```

If the build succeeds, you will see something like:

```text
Summary: 1 package finished
```

## 4. Use the package 

To use `more_interfaces`, you must **source both**:

1. ROS 2 Jazzy
2. Your workspace `install` prefix

Open a **new terminal** and run:

```bash
# 1) ROS 2 Jazzy underlay
source /opt/ros/jazzy/setup.bash

# 2) Your workspace overlay
cd ~/more_ws
source install/setup.bash
```

You can now verify that the package is visible:

```bash
ros2 pkg list | grep more_interfaces
```

Expected output:

```text
more_interfaces
```

### 4.1. Check the interfaces

To see the messages defined in `more_interfaces`:

```bash
ros2 interface list | grep more_interfaces
```

To inspect a specific message (example):

```bash
ros2 interface show more_interfaces/msg/PlanStateReport
```

This should print the field definitions from the corresponding `.msg` file.

To check a build against the recorded type hashes (ROS does not connect two ends whose hashes differ):

```bash
python3 tools/record_type_hashes.py --check      # reads the install found through AMENT_PREFIX_PATH; --share <dir> names another
python3 tools/record_type_hashes.py              # writes type_hashes.yaml from the build (a deliberate change of a type)
```

### 4.2. Using the messages in your own code

In a Python node:

```python
from more_interfaces.msg import PlanStateReport

msg = PlanStateReport()
# fill in fields...
```

Make sure the environment is sourced (as in step 5) before running your node.

In your CMakeLists.txt of another package:

```cmake
find_package(more_interfaces REQUIRED)

ament_target_dependencies(your_node_target
  rclcpp
  more_interfaces
)
```

Then include the header:

```cpp
#include "more_interfaces/msg/plan_state_report.hpp"
```


## 5. Type groups

### Vehicle API (generated, do not edit by hand)

81 generated messages (89 in the package with the 8 written by hand) and 6 services (`SendOrder`, `ValidateOrder`, `Describe`, `Claim`, `Renew`, `Release`), no action, written by
`tools/generate_interfaces.py` from the vehicle API definition file `data/vehicle_api.yaml` of the `more_vehicle_contract` repository (release 1.1.0, package version 1.1.0). The files of this group are the ones
listed in `cmake/interface_files.cmake`.

- One message per order, manoeuvre and report class of the library, field names unchanged. Reports carry
  `std_msgs/Header header`, `uint64 stream_seq` and `uint64 session_id` (filled by the server), then the fields of the vehicle API, the first of which is `float64 t` (the exact sample instant); `EstimatedStateReport` has `string child_frame_id` after `t`.
- Unions `Maneuver` and `Order`: a `kind` string and one `<Type>[<=1]` member per class (rosidl has no polymorphism or recursion). `ValidateOrder` holds
  any order, so it is a service and not a member of `Order`.
- Records and entries: `PartAction`; a tuple entry of the library is a generated message named by the CamelCase of its entry names (`NorthEast`); a
  mapping is a `rcl_interfaces/Parameter[]` (`SetPayload.settings`). `Order` and `Maneuver` end with an `Extension[<=1] extension` slot, for a kind that has no member of its own.
- Version 1.1.0 adds two types and changes none: `AbortPeer` (an order: send an abort over a named link to a named peer; it has no member of
  `Order` and travels in the `extension` slot) and `PeerAbortReport` (its course: `outcome` one of `in_progress`, `sent`, `delivered`, `timeout`,
  `error`, `unsupported`, and `final`). The hashes of every type of 1.0.x are unchanged (`type_hashes.yaml` gains two lines).
- Values are the library's: positions are offsets about the reference the record states (`origin_lat`, `origin_lon`, `origin_alt` in a report; a required
  `origin_lat`, `origin_lon` first in every position-bearing order), body vectors FRD, angles in rad, time in s. Units and frames are in the field comments.
  In an order, a field whose default is NaN or inf is an optional field, a bounded array of at most one value (`float64[<=1]`); empty means the
  default. In a report there is no optional field: a plain `float64` or a fixed-size array, and absence is NaN (the covariance of a sensor reading is `float64[9]`, a row-major 3 x 3 matrix whose rows follow the sensor kind, unused entries NaN). Fields without library metadata say `GAP` in the comment. The generator can list both kinds with `--report-dir <folder>`; the lists are not part of the package.

Regenerate from a checkout of the contract (needs only `pyyaml`; the generator imports neither the simulation library nor the contract package):

```bash
python tools/generate_interfaces.py --definition <contract>/more_vehicle_contract/data/vehicle_api.yaml --contract-commit <commit of the contract that holds the file>
python tools/generate_interfaces.py --definition <path> --check   # write nothing; exit 1 when a committed file differs (the first comment line is not compared)
```

`GENERATED_FROM` names the contract commit and the sha256 of the definition file; the first line of every generated file names the commit. This repository keeps
no copy of the definition: a change of the vehicle API is a change of that file on a contract branch, then a regeneration here, then a tag. The generator
only writes and removes the files it listed itself; the hand-written files are never touched. `tools/export_definition.py` wrote the definition file once
from the simulation library at the commit the types had been generated from before; it is kept as the record of that mapping and is not part of a normal change.

### Maritime sensing (hand-written)

`WaterColumn`, `RangeMeasurement`, `RangeInterval`, `SwathFootprint`, `SonarInfo`, `UsblFix`, `TxStatus`, `TextMessage`.

### Where the contract lives

The contract (the table of topic and service names with types, QoS and rates, the loader, the conformance suite and the standard-topics node) is not in
this package. It is the repository `more_vehicle_contract`. This package only defines types and publishes nothing.

## 6. Build and test in Docker

```bash
docker/run.sh build      # the image (ROS 2 Lyrical, pinned by digest)
docker/run.sh test       # colcon build, then the tests: every message and service round-trips through the serialisation

The generator tests need the definition file: set `VEHICLE_API_DEFINITION` to it (default: `../more_vehicle_contract/more_vehicle_contract/data/vehicle_api.yaml`). Enable them with
`colcon build --packages-select more_interfaces --cmake-args -DMORE_INTERFACES_GENERATOR_TESTS=ON`, or run `pytest test/test_definition_source.py test/test_definition_rules.py`; `test/test_metadata.py` tests the one-time export and runs only where the simulation library is importable.
```

The package is built and tested on ROS 2 Jazzy and on ROS 2 Lyrical Luth; the interfaces use only standard types.
The source is mounted read-only and built into a cache folder (`CACHE_DIR`, default `~/.cache/more_interfaces_build`); nothing is installed on the host.

## 7. Planned maritime-specific interfaces

Over time, this package is intended to collect interfaces that are not covered
by existing ROS 2 packages, in particular:

- Underwater navigation & acoustic sensing
  - DVL (Doppler Velocity Log) data
  - Acoustic positioning fixes (e.g. LBL / USBL / SSBL)
  - Acoustic modem communication (packets, metadata, ranges)

- Maritime zones & risk
  - Maritime operational / legal zones
  - Spatio-temporal risk maps and risk layers relevant to sea operations

- Pipeline / cable following & subsea infrastructure
  - Descriptions of pipelines/cables and their segments
  - Support for inspection or following missions along subsea structures

- Docking, launch & recovery
  - Docking commands and status
  - Launch/recovery sequences for AUVs and ASVs

- Vehicle & fleet state (maritime context)
  - High-level vessel / AUV state focused on maritime modes and constraints
  - Fleet-level task / mission status for cooperating vehicles

## 8. Existing ROS 2 interfaces 

> **This package is designed to extend functionality of existing ROS2 interfaces, not to rewrite the existing standard interfaces. If message, service or action exists you should use it!**

Repositories in which you can find standard ROS2 interfaces:

- `geometry_msgs` (poses, twists, transforms)
- `nav_msgs` (paths, occupancy grids, odometry, planning services)
- `nav2_msgs` (routes, navigation actions such as NavigateToPose, FollowWaypoints, etc.)
- `geographic_msgs` (GeoPoint, GeoPose, GeoPath, RouteNetwork, etc.)
- `unique_identifier_msgs` (UUIDs for missions, tasks, waypoints)
- `action_msgs`, `lifecycle_msgs`, `diagnostic_msgs`
- `std_msgs` and `builtin_interfaces` for primitive types and time/duration
- etc.

The long-term aim is for `more_interfaces` to be a clean, minimal, maritime-focused extension layer on top of these existing ROS 2 interfaces.

## 📝 Credits

Academic Title | Author|GitHub | e-mail | Organization
| :--- | :---: | :---: | :---: | :---:
PhD Candidate| Enio Krizman  | [@kr1zzo](https://github.com/kr1zzo) | enio.krizman@ntnu.no / krizman.enio@outlook.com | NTNU
MsC Student | Audun Bagøien Hustad | [@lordAudun](https://github.com/lordAudun) | audunbh@stud.ntnu.no | NTNU

#### [&copy; Centre of Excellence in Maritime Robotics and Technologies for Sustainable Blue Economy, 2026.](https://marble.eu/)
<img src="assets/marble.png" alt="drawing" width="250"/>`

#### [&copy; Norwegian University of Science and Technology, Department of Marine Technology, 2026.](https://www.ntnu.no/imt)
<img src="assets/ntnu.png" alt="drawing" width="240"/>
