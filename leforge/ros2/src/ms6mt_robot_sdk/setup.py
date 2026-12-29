import os
from glob import glob

from setuptools import setup

package_name = 'ms6mt_robot_sdk'

sdk_files = [
    (os.path.join('share', package_name, os.path.dirname(path)), [path])
    for path in glob('sdk/**/*', recursive=True)
    if os.path.isfile(path)
]

setup(
    name=package_name,
    version='0.2.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
    ] + sdk_files,
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='cz',
    maintainer_email='cz@example.com',
    description='ROS 2 real-robot bridge for the MS6MT PallasSDK EMI interface',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'ms6mt_real_driver = ms6mt_robot_sdk.driver_node:main',
            'real_jog_control = ms6mt_robot_sdk.real_jog_control:main',
            'reset_to_home = ms6mt_robot_sdk.reset_to_home:main',
            'send_real_grasp = ms6mt_robot_sdk.send_real_grasp:main',
            'send_real_scan = ms6mt_robot_sdk.send_real_scan:main',
        ],
    },
)