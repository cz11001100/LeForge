/*
 * RobotTypes.h
 *
 *  Created on: 2025-9-9
 *      Author: 0590
 */

#pragma once
#include <string>
#include <cstdint>
#include <array>
#include <vector>
#include <functional>
#include <unordered_map>
#include "ExportMacros.h"

/**
* @brief 欧拉角类型
*/
enum class EulerType{
	ZYZ, // 机器人默认类型
	XYZ,
	ZYX,
	FixAngle
};

/**
* @brief 笛卡尔空间数据类型
*/
struct ROBOT_SDK_API Frame {
    double x = 0;		/* X 轴位置，单位: mm */
    double y = 0;		/* Y 轴位置，单位: mm */
    double z = 0;		/* Z 轴位置，单位: mm */
    double yaw = 0;		/* 绕Z轴旋转的角度（欧拉角），单位: deg */
    double pitch = 0;	/* 绕Y轴旋转的角度（欧拉角），单位: deg */
    double roll = 0;	/* 绕Z轴旋转的角度（欧拉角），单位: deg */

    Frame() = default;
    Frame(double _x, double _y, double _z, double _yaw, double _pitch, double _roll);
    virtual ~Frame() = default;

    virtual std::string toString() const;
    virtual std::string toCmdString(bool isDegree) const;
    virtual std::string toCmdStringID(int robotId, bool isDegree) const;

    Frame inv(); 					/* 求逆 */
    Frame mul(const Frame& frame);	/* 相乘 */
    double dist(const Frame& frame);/* 求距离 */
    Frame euler_transfer(EulerType type_in, EulerType type_out);/* 姿态转换 */
};

/**
* @brief 工具坐标系数据类型
*/
struct ROBOT_SDK_API Tool : public Frame {
	Tool() = default;
	explicit Tool(const Frame& frame);
	Tool(double _x, double _y, double _z, double _yaw, double _pitch, double _roll);
	int index = 0;
    std::string toString() const override;
    std::string toCmdString(bool isDegree) const override;
    std::string toCmdStringID(int robotId, bool isDegree) const override;

    /*
    函数功能：工具坐标系标定
       输入：
            points - 2个/4个/6个 标定点
       输出：
            对象本身 - 工具坐标系标定结果[X Y Z Yaw Pitch Roll],其中 Yaw Pitch Roll以欧拉角ZYZ的形式表示
            calibError - 标定误差
      返回值:
            0-标定执行成功
            1-标定执行失败
      备注： 如果要进行TCF标定，则最后3个标定点的姿态要相同，如果不进行TCF标定，则工具坐标系的姿态与末端法兰坐标系相同；
     */
    int calib(const std::vector<Frame>& points, double& calibError);
};

/**
* @brief 用户坐标系数据类型
*/
struct ROBOT_SDK_API UserFrame : public Frame {
	UserFrame() = default;
	explicit UserFrame(const Frame& frame);
	UserFrame(double _x, double _y, double _z, double _yaw, double _pitch, double _roll);
	int index = 0;
    std::string toString() const override;
    std::string toCmdString(bool isDegree) const override;
	std::string toCmdStringID(int robotId, bool isDegree) const override;

	/*
	函数功能：用户坐标系标定
	   输入：
	        P0 - 用户坐标系原点
	        PX - 用户坐标系X轴正方向某一点
	        PY - 用户坐标系Y轴正方向某一点,保证P0/PX/PY不在同一直线上
	   输出：
	        对象本身 - 用户坐标系标定结果[x y z yaw pitch roll],其中 yaw pitch roll 以欧拉角 ZYZ 的形式表示
	  返回值:
	        0-标定执行成功
	        1-标定执行失败
	 */
	int calib(const Frame& P0, const Frame& PX, const Frame& PY);
};

/**
* @brief 笛卡尔空间位置数据类型
*/
struct ROBOT_SDK_API Location : public Frame {
    int config = 0;		/* 机器人姿态信息 */
    double ext1 = 0; 	/* 扩展轴1位置，单位: mm/deg */
    double ext2 = 0; 	/* 扩展轴2位置，单位: mm/deg */
    double ext3 = 0; 	/* 扩展轴3位置，单位: mm/deg */
	std::string name = "";			/* 名称 - 用于 QLV 文件编辑 */
	std::string annotation = "";	/* 注释 - 用于 QLV 文件编辑 */

    Location() = default;
    explicit Location(const Frame& frame);
    Location(double _x, double _y, double _z, double _yaw, double _pitch, double _roll,
    		int _config = 0, double _ext1 = 0.0, double _ext2 = 0.0, double _ext3 = 0.0);

    std::string toString() const override;
    std::string toCmdString(bool isDegree) const override;
    std::string toCmdStringID(int robotId, bool isDegree) const override;
};

/**
* @brief 关节位置数据类型
*/
struct ROBOT_SDK_API LocationJ {
    std::array<double, 12> j = {0,0,0,0,0,0,0,0,0,0,0,0}; /* 轴1-12位置，单位: deg */
	std::string name = "";			/* 名称 - 用于 QLV 文件编辑 */
	std::string annotation = "";	/* 注释 - 用于 QLV 文件编辑 */

    LocationJ() = default;
    LocationJ(double _j1, double _j2, double _j3, double _j4,
    		  double _j5 = 0.0, double _j6 = 0.0, double _j7 = 0.0, double _j8 = 0.0,
			  double _j9 = 0.0, double _j10 = 0.0, double _j11 = 0.0, double _j12 = 0.0);

    std::string toString() const;
    std::string toCmdString(bool isDegree) const;
    std::string toCmdStringID(int robotId, bool isDegree) const;
};

/**
* @brief 机器人运动参数数据类型
*/
struct ROBOT_SDK_API Profile {
	double speed = 0;		/* 规划最大速度 */
	double speed2 = 0;		/* 特殊轴的峰值运动速度，暂不支持 */
	double accel = 0;		/* 加速度 */
	double decel = 0;		/* 减速度 */
	double accelRamp = 0;	/* 加加速时间 */
	double decelRamp = 0;	/* 减减速时间 */
	double inRange = 0;		/* 到位逼近的阀值，单位: % */
	uint8_t type = 0;		/* 速度类型:
					 	 	 * 0 相对速度
					 	 	 * 1 绝对速度
					 	 	 */
	double time = 0;		/* 点到点运动或者直线运动所需的时间 */
	uint8_t blend_type = 0;	/* 运动间拟合类型:
					 	 	 * 0 关闭拟合
					 	 	 * 1 减速段和下一段加速段拟合，blend_value设定值无效
					 	 	 * 2 按照时间拟合，拟合数值为执行运动时间的百分比
					 	 	 */
	double blend_value = 0;	/* 按照拟合类型对应的运动间拟合的数值 */
	std::string name = "";			/* 名称 - 用于 QLV 文件编辑 */
	std::string annotation = "";	/* 注释 - 用于 QLV 文件编辑 */

	Profile() = default;
	Profile(double _speed, double _speed2, double _accel, double _decel, double _accelRamp, double _decelRamp,
			double _inRange = 0, uint8_t _type = 0, double _time = 0, uint8_t _blend_type = 0, double _blend_value = 0);

	std::string toString() const;
	std::string toCmdStringID(int robotId) const;
};

/**
* @brief 运动触发器类别
*/
enum class TriggerType {
	TimePercent 	= 1, //表示按时间的百分比 (%)
	TimeMS 			= 2, //表示按时间 (ms)
	DistancePercent = 3, //表示按距离的百分比 (%)
	DistanceMM 		= 4	 //表示按距离 (mm)
};

/**
* @brief 运动触发器的触发条件参考位置
*/
enum class TriggerRefPoint {
	Start 	= 1, //表示参考位置为起始点
	End 	= 2  //表示参考位置为结束点
};

/**
* @brief 运动触发器的触发方式
*/
enum class TriggerOutType {
	IO 		= 1, //表示输出 I/O
	GBool 	= 2, //表示设定全局布尔值
	GInt	= 3	 //表示设定全局整型值
};

/**
* @brief 运动触发器数据类型
* @see MoveTrigger
*/
struct ROBOT_SDK_API Trigger{
	TriggerType type = TriggerType::TimePercent;
	TriggerRefPoint refPoint = TriggerRefPoint::Start;
	double condition = 0.0;
	TriggerOutType outType = TriggerOutType::IO;
	int index = 20101;
	int value = 0;
	int num = 1;
	double delayTime = 0.0;

	Trigger() = default;
	Trigger(TriggerType _type, TriggerRefPoint _refPoint, double _condition, TriggerOutType _outType, int _index, int _value,
			int _num = 1, double _delayTime = 0.0);
};

/**
* @brief 力控参数数据类型
* @see SetForceModeParam
*/
struct ForceModeParam {
	int16_t 				frame = 0;	/* 指定wrench参数中给定的力和力矩的基准坐标系，基座或者工具坐标系 */
	std::array<bool, 6> 	selector	/* 对应于要在笛卡尔力控的六个方向哪个方向上设置力控 */
							= {false, false, false, false, false, false};
	std::array<double, 6>	wrench		/* 表示笛卡尔六个方向的期望力和力矩 */
							= {0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
	std::array<double, 6> 	limit		/* 用于设定TCP六个方向的速度限制值， mm/s 或者 deg/s */
							= {0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
	int32_t 				source = 0;	/* 表示力控外力反馈的来源 */
	uint32_t 				time = 0;	/* 表示力控持续的时间 */
	int16_t 				method = 0;	/* 力控采用的控制的方式 */
	double 					distance = 0.0; /* 开启力控开始，从当前位姿需要运动的位置或角度 */
};

/**
* @brief 线程控制指令类别，set_thread_command 指令参数
*/
enum class ThreadCmd {
	Start 		= 0, // 启动线程
	Abort 		= 1, // 终止线程
	Stop 		= 2, // 立即暂停线程
	Pause 		= 3, // 执行完当前点位后暂停线程
	Retry 		= 4, // 继续立即暂停后未执行的点位
	Continue	= 5, // 跳过立即暂停后未执行的点位
	StepInto	= 6, // 线程单步进入（只支持 QRL 线程）
	StepOver	= 7, // 线程单步跳过（只支持 QRL 线程）
	StepOut		= 8  // 线程单步跳出（只支持 QRL 线程）
};

/**
* @brief 线程状态
*/
enum class ThreadState {
	Null 			= 0,
	Initializing	= 1,
	Initialized 	= 2,
	Running 		= 3,
	Pausing 		= 4,
	Paused 			= 5,
	Stopping 		= 6,
	Stopped 		= 7,
	Aborting 		= 8,
	Aborted 		= 9
};

/**
* @brief 手自动模式类别
*/
enum class OperateMode{
	Invalid = 0,
	Auto 	= 1,
	Manual 	= 2,
	Manual2 = 3
};

/**
 * @brief 线程属性
 */
enum class ThreadProperty{
	None = 0,		// 没有任何属性
	Selected = 1, 	// 线程可操作
	Noemgstop = 2,	// 线程不受急停影响
	SelectedNoemgstop = 3,	// 线程可操作且不受急停影响
};

enum class IOForce{
	Off = 0,
	On = 1,
	Cancel = 2,
	Unknown = 3,
};

enum class GlobalType{
	GInt = 0,
	GBool = 1,
	GString = 2,
	GDouble = 3,
};

// Hidden 通道数据类型
enum class HiddenDataType {
	ALL,            		// 全部信息
	RobotSpeed,     		// 机器人速度
	RobotTool,				// 机器人工具坐标的速度
	RobotPayload,			// 负载
	RobotJointPos,			// 轴坐标 - 格式: [轴1, 轴2, ... , 轴9]
	RobotJointTorque,		// 关节扭矩
	RobotJointSpeed,		// 关节速度
	RobotJointCurrent,		// 关节电流
	RobotJointAccleration,	// 关节加速度
	RobotJointTorqueMax,	// 关节最大扭矩
	RobotJointSpeedMax,		// 关节最大速度
	RobotJointCurrentMax,	// 关节最大电流
	RobotCartesianPos,		// 直角坐标 - 格式: [X, Y, X, Yaw, Pitch, Roll, Config]
	RobotCartesianPosCmd,	// 直角坐标位置指令
	RobotCartesianSpeed,	// 直角坐标下的速度
	RobotCartesianForce,	// 直角坐标力反馈
	RobotCartesianForceCmd,	// 直角坐标力指令
	DIN,					// 数字输入
	DOUT,					// 数字输出
	SIO,					// 软件 IO
	HDIN,					// 高速输入
	HDOUT,					// 高速输出
	SDIN,
	SDOUT,
	SystemSpeed,			// 已废弃
	RobotMode,				// 机器人控制模式
	ProgramPointerChanged,		// QRL 逻辑指针 ？
	MotionPointerChanged,		// QRL 运动指针 ？
	ConditionBreakpointChanged,	// QRL 条件断点信息
	BreakpointChanged,			// QRL 断点信息
	StackChanged,				// QRL 堆栈信息 ？
	ThreadChanged,				// 线程状态
	SysStatusChanged,			// 系统状态
	RobStateChanged,			// 机器人状态
	ActToolChanged,				// 激活工具坐标
	ActUserFrameChanged,		// 激活用户坐标
	SysToolChanged,				// 系统工具坐标
	SysUserFrameChanged,		// 系统用户坐标
	GlobalVarChanged,			// 全局变量
	AttachedChanged,			// 当前控制的机器人
};

enum class NodeType {
	Comm 	  = 0,
	CommE     = 1,
	CommE4    = 2,
	MC511 	  = 3,
	Cell500W  = 10,
	Cell1000W = 11,
	Cell1500W = 12,
	Cell2000W = 13,
	LV150 	  = 20
};

struct NodeItem
{
	uint16_t  node_id;   // 节点编号，从1开始
	uint16_t  node_type; // 节点类型（见 NodeType 枚举）
	uint16_t  group_id;  // 机器人组（未实现）
	uint16_t  version[3];// 三段版本号
	std::string node_desc;// 节点描述
};

// QSIP_Scan 指令返回数据结构
struct BrowseRespItem {
	std::string identifier; // 机器人控制器（主节点 Comm/Comm-E）唯一识别码（同 macAddress）
	std::string macAddress; // 机器人控制器（主节点 Comm/Comm-E）的 MAC 地址
	std::string ipAddress;  // 机器人控制器（主节点 Comm/Comm-E）的 IP 地址
	std::string subnet;     // 机器人控制器（主节点 Comm/Comm-E）的子网掩码
	std::string gateway;    // 机器人控制器（主节点 Comm/Comm-E）的网关
	std::string modelName;  // 机器人控制器（主节点 Comm/Comm-E）的型号

	std::vector<NodeItem> nodes; // 机器人控制器的 MAC 地址（所有节点 Comm/Comm-E/Cell 类型及版本信息）
};

// QSIP_ExtModule_Scan 指令返回数据结构
struct ExtModuleDevice {
    uint8_t dev_index;
    uint8_t bus_type;
    std::string dev_type;
    std::string unique_id;
    uint8_t dev_addr;
};

struct ExtModuleScanResult {
    uint8_t found_dev;
    uint8_t conflict_dev;
    std::vector<ExtModuleDevice> devices;
};

// QSIP_FileSystemOperate 指令参数
enum class FileSystemCmd {
	GetAttributes 	= 0, // 获取文件或文件夹的属性
	GetFiles  		= 1, // 获取指定路径下所有文件列表
	GetFolders 		= 2, // 获取指定路径下所有文件夹列表
	GetFolderFiles 	= 3, // 获取指定路径下所有文件和文件夹列表

	NewFile 		= 30, // 创建新文件
	NewFolder 		= 31, // 创建新文件夹
	DeleteFile 		= 32, // 删除文件
	DeleteFolder 	= 33, // 删除文件夹
	CopyFile 		= 34, // 拷贝文件
	CopyFolder 		= 35, // 删除文件夹
	Rename 		    = 36, // 重命名文件或文件夹

	Upload 			= 50, // 内部使用
	Download 		= 51  // 内部使用
};

// QSIP_FirmwareUpdateManual 指令参数
enum class FirmwareUpdateStep {
	Upload	 = 0, 	// 上传固件到主节点的 TF 卡中
	Upgrade  = 1, 	// 解压 TF 卡中的固件，并升级到分区 #2
	Backup	 = 2 	// 将分区 #2 中的系统镜像备份到分区 #1（默认）
};

// QSIP_ConfigUpdateManual 指令参数
enum class ConfigType {
	System 		= 0, // 系统 IDN
	Application	= 1	 // 应用 IDN
};

// QSIP_ConfigUpdateManual 指令参数
enum class ConfigUpdateStep {
	Upload	 = 0, 	// 上传配置文件到主节点，若是系统 IDN，则会分发到其它节点
	Enable 	 = 1,	// 启用主节点配置文件，若是系统 IDN，则所有节点启用指定配置文件
	Backup	 = 2,	// 备份主节点配置文件，若是系统 IDN，则所有节点备份指定配置文件
	Delete	 = 3,	// 删除主节点配置文件，若是系统 IDN，则所有节点删除指定配置文件
	Sync 	 = 4,	// 两节点之间同步配置文件，应用 IDN 不支持此功能
	Save 	 = 5	// 保存系统或应用 IDN 的配置文件
};

// QSIP_MTDUpdateManual 指令参数
enum class MTDUpdateStep {
	Import	 = 0, 	// 上传固化信息到主节点，烧录成功后自动同步到其它节点
	Export 	 = 1, 	// 将主节点中备份的固化信息，从 flash 中读取值，再以文件的形式下载到本地
	Backup	 = 2, 	// 从 flash 中读取值，以文件形式保存到所有节点
	Recover	 = 3 	// 将指定节点中备份的固化信息，拷贝到主节点，再烧录到 flash
};

// QSIP_GetScanExtensionInfo 返回信息类型
enum class NameplateType {
	VendorName 		 = 2, // 供应商名称
	VendorCode  	 = 3, // 供应商编码
	DeviceName 		 = 4, // 机械名称
	VendorDeviceID 	 = 5, // 供应商 ID 号

	HardwareRevision = 8, // 硬件版本号
	FirmwareRevision = 9, // 固件版本号
	SerialNumber 	 = 12 // 产品序列号
};

// QSIP_ExtModuleSlaverStatus 指令参数
enum class ExtModuleCmd {
	ScanSlaver			= 0,    // 扫描从站
    ReadFlex			= 1,	// 读可变长数据
	ReadInputRegister	= 2,	// 读输入寄存器

	ModfiyAdress 		= 50, 	// 设置地址
	ModfiyAdressByID	= 51,	// 设置地址
	WriteFlex			= 52,	// 写可变长数据
	FirmwareUpdate		= 53,	// 固件升级
	WriteProtect1		= 54,	// 写保护1
	WriteProtect2		= 55,	// 写保护2
};

struct ROBOT_SDK_API LocationArray{
	std::vector<Location> locations = {};	/* 点位数组 */
	std::string name = "";					/* 数组名称 */
	std::string annotation = "";			/* 数组注释 */
};

struct ROBOT_SDK_API LocationJArray{
	std::vector<LocationJ> locationJs = {};
	std::string name = "";
	std::string annotation = "";
};
struct ROBOT_SDK_API ProfileArray{
	std::vector<Profile> profiles = {};
	std::string name = "";
	std::string annotation = "";
};

// QLV 文件数据结构
struct ROBOT_SDK_API QLVFile{
	std::vector<Location> locations = {};				/* 直角坐标点位 */
	std::vector<LocationJ> locationJs = {};				/* 轴坐标点位 */
	std::vector<Profile> profiles = {};					/* 运动参数 */
	std::vector<LocationArray> locationArrays = {};		/* 直角坐标点位数组 */
	std::vector<LocationJArray> locationJArrays = {};	/* 轴坐标点位数组 */
	std::vector<ProfileArray> profileArrays = {};		/* 运动参数数组 */
    /**
     * 解析 QLV 文件内容
     * @param content 文件内容
     * @return 转换后的格式
     */
    static QLVFile getQlvFile(const std::string& content);
	/**
	 * 生成 QLV 文件内容
	 * @param content 原文件内容
	 * @return 修改后的内容
	 */
	std::string getFileContent(const std::string& content);
	/**
	 * 通过名称生成对应的 QRL 内容
	 * @param name 变量名称
	 * @return QRL QRL 代码
	 */
	std::string getQRLFormName(const std::string& name);
};
// Pallas工程数据结构
struct ROBOT_SDK_API PallasProject{
	std::string name = "";		// 工程名称
	std::string path = "";		// 工程路径
	std::string mainFile = "";		// 入口文件
	std::vector<std::string> qlvFiles = {};		// qlv 文件列表
	std::vector<std::string> qlFiles = {};		// QL 文件列表
};

// Pallas 解决方案数据结构
struct ROBOT_SDK_API PallasSolution{
	std::string name = "";		// 解决方案名称
	std::string path = "";		// 解决方案路径
	bool isQBlock = false;		// 是否是 QBlock 工程
    std::string mainProjectName = "";
	std::vector<std::string> projects = {};	// 解决方案下的工程
};

// 日志级别枚举
enum class LogLevel { Debug, Info, Warning, Error, Serious, Fatal };

// 干涉区使能状态枚举
enum class ZoneEnable {
	Disable = 0,        // 取消激活zone(只输出 IO,不停止机器人)
	Enable = 1,         // 激活zone(输出IO,停止机器人)
	Mask = 2            // 完全屏蔽该干涉区
};

// 区域类型枚举
enum class ZoneType {
    Cuboid = 0,         // 长方体
	Sphere = 1,         // 球型
	Cylinder = 2        // 圆柱
};

// 生效范围类型枚举
enum class ValidAreaType {
	Inside = 0,         // 区域内生效
	Outside = 1         // 区域外生效
};

// 检测位置类型枚举
enum class CheckPart {
	TCPOnly = 0,        // 仅TCP
	TCPWrist = 1,       // TCP+腕关节
	TCPElbow = 2,       // TCP+肘关节
	TCPWristElbow = 3   // TCP+腕+肘
};

// 激活方式类型枚举
enum class EnableMethod {
	ByCommand = 0,          // 通过指令激活
	ByDI = 1,               // 通过绑定DI方式激活
	ByCommandAutoResume = 2,// 通过指令激活，自动恢复运动
	ByDIAutoResume = 3      // 通过DI方式激活，自动恢复运动
};

// Com 端口类型
enum class ComPort {
	Com_232 = 0,	// RS232 - 对应 COM1
	Com_485 = 1	// RS485 - 对应 COM2
};

// 读取保持寄存器的方式
enum class ModbusDword {
	Dword_16 = 0,	// 单字, 读取到的数据为16位
	Dword_32 = 1,		// 双字, 读取到的数据为32位
	DwordSwap_32 = 2,	// 双字, 读取到的数据为32位，且高低位交换
};

// Latch 对象类型
enum class LatchTargetType {
	Latch_Target_Robot = 10,		// 机器人类型，表示Latch该机器人的所有主编码器
	Latch_Target_Encoder = 11		// 编码器类型，表示Latch某一个编码器
};

// Latch 触发方式枚举
enum class LatchTriggerCfgType {
    RisingEdge = 1,     // 上升沿触发
    FallingEdge = -1    // 下降沿触发
};
// Latch Config 数据结构
struct ROBOT_SDK_API LatchConfig {
	int latchID;		// Latch 的实例 ID
	bool enable;		// Latch 使能
	/*
	 * Latch对象，可缺省，由十进制6位数组成，ABCDEF
	 * AB=10：机器人类型，表示Latch该机器人的所有主编码器；EF表示机器人ID。
	 * AB=11：编码器类型，表示Latch某一个编码器，EF表示编码器ID：
	 *	 1-2表示第一个Cell上的两个辅编码器；
	 *	 3-4表示第二个Cell上的两个辅编码器。
	 * CD:次两位表示表示站点ID，网络中PTP同步的节点集合形成一个站点。
	 * */
	int target;
	LatchTargetType targetType;	// Latch 对象类型
	int targetRobotId;	// AB=10：机器人类型，表示Latch该机器人的所有主编码器；EF表示机器人ID
	/** AB=11：编码器类型，表示Latch某一个编码器，EF表示编码器ID
		* 1-2表示第一个Cell上的两个辅编码器；
		* 3-4表示第二个Cell上的两个辅编码器；
	 */
	int targetEncoderId;
	int targetSiteId; // CD:次两位表示表示站点ID，网络中PTP同步的节点集合形成一个站点
	int src;		// Latch 的触发源
	LatchTriggerCfgType triggerCfg;	// 触发方式 1:上升沿触发，-1:下降沿触发
	double delayTime;	// 延迟时间
	int queueSize;		// 队列长度
	int alarmThreshold;// 报警阈值
	int conveyorID;	// 锁存器对象绑定的传送带编号
};

struct ROBOT_SDK_API LatchResult{
	int timeStamp;
	int hitFlag;
	std::array<double, 12> position;
};

struct ROBOT_SDK_API ZoneConfig{
    int zoneID;			// 干涉区 ID
    int robotID;		// 机器人 ID
    ZoneEnable enable;		// 使能 0:取消激活zone(只输出 IO,不停止机器人), 1 激活zone(输出IO,停止机器人), 2 完全屏蔽该干涉区
	int frameID;	// 用户坐标系编号
	UserFrame frame;	// 用户坐标系
	ZoneType zoneType;		// 区域类型 0:长方形, 1:球型, 2:圆柱
	ValidAreaType validAreaType;	// 生效范围 0:区域内生效, 1:区域外生效
	CheckPart checkPart; 		// 需检测的位置 0:仅TCP, 1:TCP+腕关节, 2:TCP+肘关节, 3:TCP+腕+肘
	EnableMethod enableMethod; 	// 选择激活的方式 0:通过指令激活, 1:通过绑定DI方式激活, 2:通过指令激活，自动恢复运动。3，通过DI方式激活，自动恢复运动
	int DINIndex;			// 如果绑定DI激活，指定DI编号
	int outputSignal;	// 选择输出方式；0，仅弹出提示信息。1，同时在DO进行输出
	int DOUTIndex;		// 如果绑定DO输出，指定DO编号
	// 长度是6的数组, 表示区域参数
	std::array<double, 6> zoneParameter;
	bool isEnabled;				// 干涉区是否被激活 - 只用于返回值
	bool robotInArea;			// 激活区域是否有机器人 - 只用于返回值
	bool TCPInArea;				// TCP 是否在区域中 - 只用于返回值
	bool ArmInArea;				// 腕是否在区域中 - 只用于返回值
	bool ElbowInArea;			// 肘是否在区域中 - 只用于返回值
	int diType = 1;
	int doType = 1;
	int controlMode = 1;
};

// 系统错误级别枚举
enum class SystemErrorLevel{
    All,
	Warning,
    Error,
    Serious,
	Fatal
};

// 系统错误数据结构
enum class SystemErrorKey{
	All,
    Code,
    Level,
    Message
};

/**
* @brief 宏指令回调类型
*/
enum class MacroCallbackType {
	Send,
	Receive
};

/**
* @brief 宏指令回调函数
*/
using MacroCallback = std::function<void(MacroCallbackType msg_type, const std::string& msg)>;
