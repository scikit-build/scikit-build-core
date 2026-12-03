cmake_minimum_required(VERSION 3.15...4.4)
project(${SKBUILD_PROJECT_NAME} LANGUAGES C)

find_package(
  Python
  COMPONENTS Interpreter Development.SABIModule
  REQUIRED)

# Where FindPython adds an ABI tag, use the one older CPython versions
# recognize.
if(SKBUILD_SABI_VERSION
   AND SKBUILD_SOABI
   AND Python_SOSABI)
  set(Python_SOSABI "${SKBUILD_SOABI}")
endif()

python_add_library(_core MODULE src/${SKBUILD_PROJECT_NAME}/_core.c WITH_SOABI
                   USE_SABI 3.10)

install(TARGETS _core DESTINATION ${SKBUILD_PROJECT_NAME})
