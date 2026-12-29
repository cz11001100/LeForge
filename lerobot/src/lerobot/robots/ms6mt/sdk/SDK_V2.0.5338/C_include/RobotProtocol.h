#pragma once
#include <cstdint>
#include <array>
#include <vector>
#include <cstring>
#include <string>
#include <functional>
#include <condition_variable>
#include "RobotTypes.h"

// SDK - C/C++ 核心版本号
#define SDK_VERSION_MAJOR 2
#define SDK_VERSION_MINOR 0
#define SDK_VERSION_PATCH 5338

#define SDK_VERSION_STRING \
    VERSION_STRING(SDK_VERSION_MAJOR, SDK_VERSION_MINOR, SDK_VERSION_PATCH)
#define SDK_VERSION_NUMBER \
    VERSION_NUMBER(SDK_VERSION_MAJOR, SDK_VERSION_MINOR, SDK_VERSION_PATCH)

// 宏指令执行超时 - 普通指令超时时间 10 秒
constexpr uint32_t MACRO_CMD_TIMEOUT = 10*1000;
// 宏指令执行超时 - 保存 IDN 等耗时指令 30 秒
constexpr uint32_t MACRO_SAVE_CMD_TIMEOUT = 30*1000;
// 宏指令执行超时 - 运动指令 60 秒
constexpr uint32_t MACRO_MOVE_CMD_TIMEOUT = 1000*60;
// 宏指令句柄 - 用于异步指令的回调, 默认句柄 0
constexpr uint32_t MACRO_CMD_HANDLE = 0;

// 协议数据包类型
constexpr uint8_t EMI_PACKET_TYPE = 0;
constexpr uint8_t HUMAN_PACKET_TYPE = 1;

// 通信协议版本号
constexpr uint32_t PROTOCOL_VERSION = 0x00010001; // V1.0.1

// 控制字位定义
namespace CtrlWord {
    constexpr uint32_t LEFT_ARM_MOVE      = 1 << 0;
    constexpr uint32_t RIGHT_ARM_MOVE     = 1 << 1;
    constexpr uint32_t HEAD_MOVE          = 1 << 2;
    constexpr uint32_t WAIST_MOVE         = 1 << 3;
    constexpr uint32_t LEFT_HAND_MOVE     = 1 << 5;
    constexpr uint32_t RIGHT_HAND_MOVE    = 1 << 6;
    
    // 手臂数据类型
    constexpr uint32_t ARM_DATA_TYPE_SHIFT = 8;
    constexpr uint32_t ARM_DATA_TYPE_MASK = 0x7; // 3位
    enum ArmDataType : uint32_t {
        ARM_CARTESIAN_POSE = 0,
        ARM_JOINT_POSITION = 1,
        ARM_CARTESIAN_VELOCITY = 2,
        ARM_JOINT_VELOCITY = 3,
        ARM_JOINT_CURRENT = 4
    };
    
    // 灵巧手数据类型
    constexpr uint32_t HAND_DATA_TYPE_SHIFT = 13;
    constexpr uint32_t HAND_DATA_TYPE_MASK = 0x7; // 3位
    enum HandDataType : uint32_t {
        HAND_JOINT_POSITION = 1,
        HAND_JOINT_CURRENT = 4
    };
    
    constexpr uint32_t ARM_SYNC_MOVE      = 1 << 16;
    constexpr uint32_t SET_LEFT_HAND_SPEED = 1 << 24;
    constexpr uint32_t SET_RIGHT_HAND_SPEED = 1 << 25;
    constexpr uint32_t SET_LEFT_HAND_TORQUE = 1 << 26;
    constexpr uint32_t SET_RIGHT_HAND_TORQUE = 1 << 27;

    /*****************************************************/

    // 获取单个位的值
	inline bool getBit(uint32_t ctrl_word, uint32_t bit_mask) {
		return (ctrl_word & bit_mask) != 0;
	}

	// 获取位域的值
	inline uint32_t getField(uint32_t ctrl_word, uint32_t shift, uint32_t mask) {
		return (ctrl_word >> shift) & mask;
	}

	// 特定标志位的获取函数
	inline bool isLeftArmMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, LEFT_ARM_MOVE);
	}

	inline bool isRightArmMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, RIGHT_ARM_MOVE);
	}

	inline bool isHeadMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, HEAD_MOVE);
	}

	inline bool isWaistMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, WAIST_MOVE);
	}

	inline bool isLeftHandMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, LEFT_HAND_MOVE);
	}

	inline bool isRightHandMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, RIGHT_HAND_MOVE);
	}

	inline bool isArmSyncMove(uint32_t ctrl_word) {
		return getBit(ctrl_word, ARM_SYNC_MOVE);
	}

	inline bool isSetLeftHandSpeed(uint32_t ctrl_word) {
		return getBit(ctrl_word, SET_LEFT_HAND_SPEED);
	}

	inline bool isSetRightHandSpeed(uint32_t ctrl_word) {
		return getBit(ctrl_word, SET_RIGHT_HAND_SPEED);
	}

	inline bool isSetLeftHandTorque(uint32_t ctrl_word) {
		return getBit(ctrl_word, SET_LEFT_HAND_TORQUE);
	}

	inline bool isSetRightHandTorque(uint32_t ctrl_word) {
		return getBit(ctrl_word, SET_RIGHT_HAND_TORQUE);
	}

	// 获取特定字段的值
	inline ArmDataType getArmDataType(uint32_t ctrl_word) {
		uint32_t value = getField(ctrl_word, ARM_DATA_TYPE_SHIFT, ARM_DATA_TYPE_MASK);
		return static_cast<ArmDataType>(value);
	}

	inline HandDataType getHandDataType(uint32_t ctrl_word) {
		uint32_t value = getField(ctrl_word, HAND_DATA_TYPE_SHIFT, HAND_DATA_TYPE_MASK);
		return static_cast<HandDataType>(value);
	}

	// 设置单个位的值
	inline void setBit(uint32_t& ctrl_word, uint32_t bit_mask, bool value) {
		if (value) {
			ctrl_word |= bit_mask;
		} else {
			ctrl_word &= ~bit_mask;
		}
	}

	// 设置位域的值
	inline void setField(uint32_t& ctrl_word, uint32_t shift, uint32_t mask, uint32_t value) {
		// 清除原有值
		ctrl_word &= ~(mask << shift);
		// 设置新值
		ctrl_word |= (value & mask) << shift;
	}

	// 特定字段的设置函数
	inline void setArmDataType(uint32_t& ctrl_word, ArmDataType type) {
		setField(ctrl_word, ARM_DATA_TYPE_SHIFT, ARM_DATA_TYPE_MASK,
				 static_cast<uint32_t>(type));
	}

	inline void setHandDataType(uint32_t& ctrl_word, HandDataType type) {
		setField(ctrl_word, HAND_DATA_TYPE_SHIFT, HAND_DATA_TYPE_MASK,
				 static_cast<uint32_t>(type));
	}

	// 控制字构建器（流畅接口）
	class Builder {
	private:
		uint32_t ctrl_word = 0;

	public:
		Builder& leftArmMove(bool value = true) {
			setBit(ctrl_word, LEFT_ARM_MOVE, value);
			return *this;
		}

		Builder& rightArmMove(bool value = true) {
			setBit(ctrl_word, RIGHT_ARM_MOVE, value);
			return *this;
		}

		Builder& headMove(bool value = true) {
			setBit(ctrl_word, HEAD_MOVE, value);
			return *this;
		}

		Builder& waistMove(bool value = true) {
			setBit(ctrl_word, WAIST_MOVE, value);
			return *this;
		}

		Builder& leftHandMove(bool value = true) {
			setBit(ctrl_word, LEFT_HAND_MOVE, value);
			return *this;
		}

		Builder& rightHandMove(bool value = true) {
			setBit(ctrl_word, RIGHT_HAND_MOVE, value);
			return *this;
		}

		Builder& armSyncMove(bool value = true) {
			setBit(ctrl_word, ARM_SYNC_MOVE, value);
			return *this;
		}

		Builder& setLeftHandSpeed(bool value = true) {
			setBit(ctrl_word, SET_LEFT_HAND_SPEED, value);
			return *this;
		}

		Builder& setRightHandSpeed(bool value = true) {
			setBit(ctrl_word, SET_RIGHT_HAND_SPEED, value);
			return *this;
		}

		Builder& setLeftHandTorque(bool value = true) {
			setBit(ctrl_word, SET_LEFT_HAND_TORQUE, value);
			return *this;
		}

		Builder& setRightHandTorque(bool value = true) {
			setBit(ctrl_word, SET_RIGHT_HAND_TORQUE, value);
			return *this;
		}

		Builder& armDataType(ArmDataType type) {
			setArmDataType(ctrl_word, type);
			return *this;
		}

		Builder& handDataType(HandDataType type) {
			setHandDataType(ctrl_word, type);
			return *this;
		}

		uint32_t build() const {
			return ctrl_word;
		}
	};
}

#pragma pack(push, 4) // 确保结构体紧凑排列
// 头部结构 (24字节)
struct PacketHeader {
    uint32_t protocol_version = PROTOCOL_VERSION; // 通信协议版本号
    uint32_t sequence_number = 0;                // 报文序号
    uint16_t data_length = 0;                    // 数据包字节长度
    uint8_t packet_type = 1;					 // 0: EMI, 1: human
    uint8_t reserved[10] = {0};                  // 预留
};

// 手臂控制命令 (28字节)
struct ArmCommand {
    float values[7]; // 7个浮点数 (4x7=28字节)
};

// 灵巧手控制命令 (24字节)
struct HandCommand {
	float values[6]; // 6个浮点数 (4x6=24字节)
};

// 头部和腰部控制 (12字节)
struct HeadWaistCommand {
	float values[3]; // 3个浮点数 (4x3=12字节)
};

struct Arm1Param {
	float values[5]; // 5个浮点数 (4x5=20字节)
};

using Arm2Param = Arm1Param;

// IPC下发数据包 (352字节)
struct IPCCommandPacket {
    PacketHeader header;          // 24字节
    
    uint32_t ctrl_word = 0;      // 控制字(4字节)
    
    // 左臂控制
    uint8_t arm1_id;
    ArmCommand arm1_cmd;         // 28字节
    ArmCommand arm1_force_cmd;   // 28字节
    
    // 左灵巧手控制
    HandCommand hand1_cmd;       // 24字节
    HandCommand hand1_speed_limit; // 24字节
    HandCommand hand1_current_limit; // 24字节
    
    // 右臂控制 (结构同左臂)
    uint8_t arm2_id;
    ArmCommand arm2_cmd;         // 28字节
    ArmCommand arm2_force_cmd;   // 28字节
    
    // 右灵巧手控制
    HandCommand hand2_cmd;       // 24字节
    HandCommand hand2_speed_limit; // 24字节
    HandCommand hand2_current_limit; // 24字节
    
    // 头部和腰部控制
    uint8_t arm0_id;
    HeadWaistCommand head_waist_cmd; // 12字节
    
    Arm1Param arm1_param; // 20字节
    Arm2Param arm2_param; // 20字节

    uint32_t checksum = 0;       // 校验和 (4字节)
};

// 手臂反馈数据 (28字节)
using ArmFeedback = ArmCommand;

// 笛卡尔反馈数据 (24字节)
using CartesianFeedback = HandCommand;

// 灵巧手反馈数据 (24字节)
using HandFeedback = HandCommand;

// 头部和腰部反馈 (12字节)
using HeadWaistFeedback = HeadWaistCommand;

// IPC接收数据包 (512字节)
struct IPCFeedbackPacket {
    PacketHeader header;          // 24字节
    
    // 左臂反馈
    ArmFeedback arm1_joint_pos_fb;      // 28字节
    CartesianFeedback arm1_cart_pos_fb; // 24字节
    ArmFeedback arm1_joint_speed_fb;    // 28字节
    CartesianFeedback arm1_cart_speed_fb; // 24字节
    ArmFeedback arm1_joint_current_fb;  // 28字节
    CartesianFeedback arm1_tool;         // 24字节
    int32_t arm1_errorcode;             // 4字节
    uint16_t arm1_status;                // 2字节
    HandFeedback hand1_joint_pos;        // 24字节
    HandFeedback hand1_joint_current;    // 24字节
    HandFeedback hand1_joint_force;      // 24字节
    
    // 右臂反馈 (结构同左臂)
    ArmFeedback arm2_joint_pos_fb;      // 28字节
    CartesianFeedback arm2_cart_pos_fb; // 24字节
    ArmFeedback arm2_joint_speed_fb;    // 28字节
    CartesianFeedback arm2_cart_speed_fb; // 24字节
    ArmFeedback arm2_joint_current_fb;  // 28字节
    CartesianFeedback arm2_tool;         // 24字节
    int32_t arm2_errorcode;             // 4字节
    uint16_t arm2_status;                // 2字节
    HandFeedback hand2_joint_pos;        // 24字节
    HandFeedback hand2_joint_current;    // 24字节
    HandFeedback hand2_joint_force;      // 24字节
    
    // 头部和腰部反馈
    HeadWaistFeedback head_waist_fb;     // 12字节
    
    uint32_t checksum = 0;              // 校验和 (4字节)
};

/**
* @brief EMI 通道发送的数据结构
*/
struct EMIData {  // size: 472
	PacketHeader 	header;

	uint8_t 		robot_id;
    uint8_t         data_type;
    double          data[12];
    double          vel_data[12];
    double          accel_data[4];
    uint16_t        do_index[16];
    uint16_t        do_value;
    float          	do_time_percent[16];
    double          force_data[12];
    double          time;
    double          lookahead_time;
    double          gain;
};

/**
* @brief EMI 通道反馈的数据结构
*/
struct EMIFeedbackData {  // size: 428
	uint8_t 		robot_id;
	double 			robot_speed;
	double 			robot_joint_pos[12];
	double			robot_joint_speed[12];
	double 			robot_cartesian_speed[6];
	double 			robot_tool[6];
	double 			robot_cartesian_pos[6];
	uint16_t 		robot_cartesian_config;
	int32_t 		robot_mode; /* 返回状态:
								 * bit 0-1 上电状态：已下电(0)、已上电(1)、上电中(2)、下电中(3)
								 * bit 2-3 回零状态：未回零(0)、已回零(1)、 回零中(2)
								 * bit 4-5 运动状态：运动停止(0)、准备运动(1)、运动中(2)
								 * bit 8   免驱状态：开启免驱(1)、关闭免驱(0)
								 * bit 9   轨迹记录状态状态：开始记录(1)、停止记录(θ)
								 * bit 16  急停：非急停(0)、急停(1)
								 * bit 17  保护性停止：非保护性停止(0)、保护性停止(1)
								 * bit 18  三段式开关：中间档位(0)、非中间档位(1)
								 * bit 19  降速控制：降速信号无效(0)、降速信号有效(1)
								 * bit 20  二次确认：未确认(0)、已确认(1)
								 * bit 21-22 手自动状态：无效(0)、自动(1)、手动(2)、手动高速(3)
								 */
	int32_t 		error_code;
	uint32_t		robot_state;
	uint16_t 		reserved[32];
};
#pragma pack(pop)

constexpr size_t HEADER_PACKET_SIZE = sizeof(PacketHeader);
constexpr size_t COMMAND_PACKET_SIZE = sizeof(IPCCommandPacket);
constexpr size_t FEEDBACK_PACKET_SIZE = sizeof(IPCFeedbackPacket);
constexpr size_t COMMAND_DATA_SIZE = COMMAND_PACKET_SIZE - HEADER_PACKET_SIZE;
constexpr size_t FEEDBACK_DATA_SIZE = FEEDBACK_PACKET_SIZE - HEADER_PACKET_SIZE;

constexpr HandCommand HandZeroPosOffset = {33.54f, 173.83f, 171.68f, 172.09f, 174.70f, 0};

using EMIFeedbackCallback = std::function<void(const EMIFeedbackData& data)>;
using IPCFeedbackCallback = std::function<void(const IPCFeedbackPacket& data)>;
using AsyncCommandCallback = std::function<void(uint32_t, int, const std::string&)>;

// 类型 机器人索引 值
using HiddenCallback = std::function<void(HiddenDataType, int, const std::vector<std::string>&)>;

/**
 * QRL数据回调函数类型定义
 * 参数1: 完整的原始数据字符串
 */
using QRLCallback = std::function<void(const std::string&)>;
/**
 * 文件操作进度回调
 * 参数1: 本地文件名（含路径）
 * 参数2: 进度百分比, 小于 0 表示失败, 100 表示成功
 */
using FileProgressCallback = std::function<void(const std::string&, int)>;

// 校验和计算函数
uint32_t calculateChecksum(const void* data, size_t length);
void updateCommandPacketChecksum(IPCCommandPacket& packet);
void updateFeedbackPacketChecksum(IPCFeedbackPacket& packet);
bool validateCommandPacketChecksum(const IPCCommandPacket& packet);
bool validateFeedbackPacketChecksum(const IPCFeedbackPacket& packet);
void initializeCommandPacket(IPCCommandPacket& packet);
void initializeFeedbackPacket(IPCFeedbackPacket& packet);
