cmake_minimum_required(VERSION 3.8...3.31)
project(more_interfaces)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)

find_package(builtin_interfaces REQUIRED)
find_package(std_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(geographic_msgs REQUIRED)
find_package(diagnostic_msgs REQUIRED)
find_package(rcl_interfaces REQUIRED)

# Vehicle API: written by tools/generate_interfaces.py together with the files themselves (do not edit by hand).
include(${CMAKE_CURRENT_SOURCE_DIR}/cmake/interface_files.cmake)

# Maritime sensing and the bridge diagnostics: written by hand.
set(HAND_WRITTEN_FILES
  "msg/AcousticLinkEvent.msg"
  "msg/AllocatorResponse.msg"
  "msg/BridgeLinkStatus.msg"
  "msg/CommandRefused.msg"
  "msg/ConsumerLatency.msg"
  "msg/FinsResponse.msg"
  "msg/FleetRegistry.msg"
  "msg/FleetSystem.msg"
  "msg/IMU.msg"
  "msg/QuaternionNed.msg"
  "msg/RangeInterval.msg"
  "msg/RangeMeasurement.msg"
  "msg/RuntimeStats.msg"
  "msg/SonarInfo.msg"
  "msg/SwathFootprint.msg"
  "msg/TextMessage.msg"
  "msg/ThrusterResponse.msg"
  "msg/TxStatus.msg"
  "msg/UsblFix.msg"
  "msg/WaterColumn.msg"
  "action/CalibrateIMU.action"
)

rosidl_generate_interfaces(${PROJECT_NAME}
  ${INTERFACE_FILES}
  ${HAND_WRITTEN_FILES}
  DEPENDENCIES
    builtin_interfaces
    std_msgs
    geometry_msgs
    geographic_msgs
    diagnostic_msgs
    rcl_interfaces
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  find_package(ament_cmake_pytest REQUIRED)
  set(ament_cmake_copyright_FOUND TRUE)
  set(ament_cmake_cpplint_FOUND TRUE)
  set(ament_cmake_flake8_FOUND TRUE)
  set(ament_cmake_pep257_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
  ament_add_pytest_test(test_interfaces test/test_interfaces.py)

  # The generator tests need the vehicle API definition file (see README).
  option(MORE_INTERFACES_GENERATOR_TESTS "Run the tests of tools/generate_interfaces.py" OFF)
  if(MORE_INTERFACES_GENERATOR_TESTS)
    foreach(generator_test definition_source definition_rules metadata)
      ament_add_pytest_test(generator_${generator_test} ${CMAKE_CURRENT_SOURCE_DIR}/test/test_${generator_test}.py
        WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/test)
    endforeach()
  endif()
endif()

ament_export_dependencies(
  rosidl_default_runtime
  builtin_interfaces
  std_msgs
  geometry_msgs
  geographic_msgs
  diagnostic_msgs
  rcl_interfaces
)

ament_package()
