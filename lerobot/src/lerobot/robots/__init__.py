#!/usr/bin/env python

# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from .config import RobotConfig
from .robot import Robot
from .utils import make_robot_from_config

__all__ = ["MS6MTConfig", "Robot", "RobotConfig", "make_robot_from_config"]


def __getattr__(name):
    # Preserve the public import without loading the MS6MT driver for SO arms.
    if name == "MS6MTConfig":
        from .ms6mt import MS6MTConfig
        return MS6MTConfig
    raise AttributeError(name)
