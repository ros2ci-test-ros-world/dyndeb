# Copyright 2026 The ros2ci authors
# SPDX-License-Identifier: Apache-2.0

from setuptools import setup

# catkin_pkg, and rosdep for anything that resolves keys, are not listed
# as requirements: they are installed as the operating system's packages,
# which the Debian package of this project depends on (see stdeb.cfg),
# and pip must not bring copies of its own.
setup(
    name='dyndeb',
    version='0.1.0',
    packages=['dyndeb'],
    python_requires='>=3.10',
    author='The ros2ci authors',
    author_email='ros2ci-test@example.invalid',
    maintainer='The ros2ci authors',
    maintainer_email='ros2ci-test@example.invalid',
    url='https://github.com/ros2ci-test-ros-world/dyndeb',
    description='Debian packaging for a ROS package, generated from its package.xml at build time',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'dyndeb-generate = dyndeb.generate:main',
            'dh_rosdep = dyndeb.dh_rosdep:main',
        ],
    },
)
