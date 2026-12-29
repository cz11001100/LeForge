/**
 * @brief 导出 C 语言接口
 */
#pragma once
#include "ExportMacros.h"
#include "RobotProtocol.h"

const int FILE_NAME_LENGTH = 256;
const int FILE_PATH_LENGTH = 1024;

#ifdef __cplusplus
extern "C"
{
#endif

	typedef struct
	{
		double speed;		/* 规划最大速度 */
		double speed2;		/* 特殊轴的峰值运动速度，暂不支持 */
		double accel;		/* 加速度 */
		double decel;		/* 减速度 */
		double accelRamp;	/* 加加速时间 */
		double decelRamp;	/* 减减速时间 */
		double inRange;		/* 到位逼近的阀值，单位: % */
		uint8_t type;		/* 速度类型:
								* 0 相对速度
								* 1 绝对速度
								*/
		double time;		/* 点到点运动或者直线运动所需的时间 */
		uint8_t blend_type;	/* 运动间拟合类型:
								* 0 关闭拟合
								* 1 减速段和下一段加速段拟合，blend_value设定值无效
								* 2 按照时间拟合，拟合数值为执行运动时间的百分比
								*/
		double blend_value;	/* 按照拟合类型对应的运动间拟合的数值 */
	} Profile_C;

	typedef struct
	{
		short frame;
		char selector[6]; // bool数组在C中用char数组表示
		double wrench[6];
		double limit[6];
		int source;
		unsigned int time;
		short method;
		double distance;
	} ForceModeParam_C;

	// 操作模式枚举
	typedef enum
	{
		ROBOT_OPERATE_MODE_INVALID = 0,
		ROBOT_OPERATE_MODE_AUTO = 1,
		ROBOT_OPERATE_MODE_MANUAL = 2,
		ROBOT_OPERATE_MODE_MANUAL2 = 3
	} OperateMode_C;

	/**
	 * 线程属性
	 */
	typedef enum {
		None = 0,		// 没有任何属性
		Selected = 1, 	// 线程可操作
		Noemgstop = 2,	// 线程不受急停影响
		SelectedNoemgstop = 3,	// 线程可操作且不受急停影响
	} ThreadProperty_C;

	// 坐标系
	typedef struct
	{
		double x, y, z, yaw, pitch, roll;
	} Frame_C;

	// 工具坐标
	typedef struct
	{
		double x, y, z, yaw, pitch, roll;
	} Tool_C;

	// 用户坐标
	typedef struct
	{
		double x, y, z, yaw, pitch, roll;
	} UserFrame_C;

	// 笛卡尔坐标
	typedef struct
	{
		double x, y, z, yaw, pitch, roll;
		int config;
		double ext1, ext2, ext3;
	} Location_C;

	// 轴坐标
	typedef struct
	{
		double j1, j2, j3, j4, j5, j6, j7, j8, j9, j10, j11, j12;
	} LocationJ_C;

	// 定义C语言版本的NodeItem结构体
	typedef struct
	{
		uint16_t node_id;
		uint16_t node_type;
		uint16_t group_id;
		uint16_t version[3];
		char node_desc[64];
	} NodeItem_C;

	// 修改BrowseRespItem_C结构体，将nodes改为动态数组
	typedef struct
	{
		char* identifier; 	// 机器人控制器（主节点 Comm/Comm-E）唯一识别码（同 macAddress）
		char* mac_address;	// 机器人控制器（主节点 Comm/Comm-E）的 MAC 地址
		char* ip_address;	// 机器人控制器（主节点 Comm/Comm-E）的 IP 地址
		char* subnet;		// 机器人控制器（主节点 Comm/Comm-E）的子网掩码
		char* gateway;		// 机器人控制器（主节点 Comm/Comm-E）的网关
		char* model_name;	// 机器人控制器（主节点 Comm/Comm-E）的型号
		int node_count;     // 数组大小
		NodeItem_C* nodes;  // 指向NodeItem_C数组的指针
	} BrowseRespItem_C;

	// C语言版本的枚举定义
	typedef enum
	{
		FILE_SYSTEM_CMD_GET_ATTRIBUTES = 0,		// 获取文件或文件夹的属性
		FILE_SYSTEM_CMD_GET_FILES = 1,			// 获取指定路径下所有文件列表
		FILE_SYSTEM_CMD_GET_FOLDERS = 2,		// 获取指定路径下所有文件夹列表
		FILE_SYSTEM_CMD_GET_FOLDER_FILES = 3,	// 获取指定路径下所有文件和文件夹列表

		FILE_SYSTEM_CMD_NEW_FILE = 30,			// 创建新文件
		FILE_SYSTEM_CMD_NEW_FOLDER = 31,		// 创建新文件夹
		FILE_SYSTEM_CMD_DELETE_FILE = 32,		// 删除文件
		FILE_SYSTEM_CMD_DELETE_FOLDER = 33,		// 删除文件夹
		FILE_SYSTEM_CMD_COPY_FILE = 34,			// 拷贝文件
		FILE_SYSTEM_CMD_COPY_FOLDER = 35,		// 删除文件夹
		FILE_SYSTEM_CMD_RENAME = 36,			// 重命名文件或文件夹

		FILE_SYSTEM_CMD_UPLOAD = 50,			// 内部使用
		FILE_SYSTEM_CMD_DOWNLOAD = 51			// 内部使用

	} FileSystemCmd_C;

	// QSIP_FirmwareUpdateManual 指令参数
	typedef enum
	{
		FIRMWARE_UPDATE_STEP_UPLOAD = 0,   // 上传固件到主节点的 TF 卡中
		FIRMWARE_UPDATE_STEP_UPGRADE = 1,  // 解压 TF 卡中的固件，并升级到分区 #2
		FIRMWARE_UPDATE_STEP_BACKUP = 2    // 将分区 #2 中的系统镜像备份到分区 #1（默认）
	} FirmwareUpdateStep_C;

	// QSIP_ConfigUpdateManual 指令参数
	typedef enum
	{
		CONFIG_TYPE_SYSTEM = 0,      // 系统 IDN
		CONFIG_TYPE_APPLICATION = 1 // 应用 IDN
	} ConfigType_C;

	// QSIP_ConfigUpdateManual 指令参数
	typedef enum
	{
		CONFIG_UPDATE_STEP_UPLOAD = 0,  // 上传配置文件到主节点
		CONFIG_UPDATE_STEP_ENABLE = 1, // 启用主节点配置文件
		CONFIG_UPDATE_STEP_BACKUP = 2, // 备份主节点配置文件
		CONFIG_UPDATE_STEP_DELETE = 3, // 删除主节点配置文件
		CONFIG_UPDATE_STEP_SYNC = 4,   // 两节点之间同步配置文件
		CONFIG_UPDATE_STEP_SAVE = 5    // 保存系统或应用 IDN 的配置文件
	} ConfigUpdateStep_C;

	// QSIP_MTDUpdateManual 指令参数
	typedef enum
	{
		MTD_UPDATE_STEP_IMPORT = 0,   // 上传固化信息到主节点
		MTD_UPDATE_STEP_EXPORT = 1,   // 将主节点中备份的固化信息下载到本地
		MTD_UPDATE_STEP_BACKUP = 2,   // 从 flash 中读取固化信息并保存到所有节点
		MTD_UPDATE_STEP_RECOVER = 3   // 将指定节点中备份的固化信息拷贝到主节点并烧录
	} MTDUpdateStep_C;

	// 运动触发器类别
	typedef enum
	{
		TRIGGER_TYPE_TIME_PERCENT = 1, 		//表示按时间的百分比 (%)
		TRIGGER_TYPE_TIME_MS = 2, 			//表示按时间 (ms)
		TRIGGER_TYPE_DISTANCE_PERCENT = 3, 	//表示按距离的百分比 (%)
		TRIGGER_TYPE_DISTANCE_MM = 4	 	//表示按距离 (mm)
	} TriggerType_C;


	// 运动触发器的触发条件参考位置
	typedef enum
	{
		TRIGGER_REF_POINT_START = 1, //表示参考位置为起始点
		TRIGGER_REF_POINT_END = 2  //表示参考位置为结束点
	} TriggerRefPoint_C;


	// 运动触发器的触发方式
	typedef enum
	{
		TRIGGER_OUT_TYPE_IO = 1, //表示输出 I/O
		TRIGGER_OUT_TYPE_GBOOL = 2, //表示设定全局布尔值
		TRIGGER_OUT_TYPE_GINT = 3	 //表示设定全局整型值
	} TriggerOutType_C;

	// 解决方案信息
	typedef struct
	{
		char name[FILE_NAME_LENGTH];	// 解决方案名称
		char path[FILE_PATH_LENGTH];	// 解决方案路径
		int is_qblock;						// 是否是 QBlock 工程
		char main_project[FILE_NAME_LENGTH];	    // 入口工程
		// 工程数量
		int project_count;
		// project 名称指针
		char** projectNames;
	} SolutionInfo_C;

	// 工程信息
	typedef struct {
		char name[FILE_NAME_LENGTH];	// 工程名称
		char path[FILE_PATH_LENGTH];	// 工程路径
		char main_file[FILE_NAME_LENGTH];	    // 入口文件
		// QL 文件数量
		int ql_files_count;
		// QLV 文件数量
		int qlv_files_count;
		// QL 文件列表指针
		char** ql_files;
		// QLV 文件列表指针
		char** qlv_files;

	} ProjectInfo_C;

	// QLV 文件项（带名称与注释）的 C 类型
	typedef struct {
		Location_C location;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVLocationItem_C;

	typedef struct {
		LocationJ_C location_j;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVLocationJItem_C;

	typedef struct {
		Profile_C profile;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVProfileItem_C;

	// QLV 数组类型的 C 定义
	typedef struct {
		int count;
		QLVLocationItem_C* items;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVLocationArray_C;

	typedef struct {
		int count;
		QLVLocationJItem_C* items;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVLocationJArray_C;

	typedef struct {
		int count;
		QLVProfileItem_C* items;
		char name[FILE_NAME_LENGTH];
		char annotation[FILE_PATH_LENGTH];
	} QLVProfileArray_C;

	// QLV 文件整体 C 类型
	typedef struct {
		int locations_count;
		QLVLocationItem_C* locations;

		int location_js_count;
		QLVLocationJItem_C* location_js;

		int profiles_count;
		QLVProfileItem_C* profiles;

		int location_arrays_count;
		QLVLocationArray_C* location_arrays;

		int location_j_arrays_count;
		QLVLocationJArray_C* location_j_arrays;

		int profile_arrays_count;
		QLVProfileArray_C* profile_arrays;
	} QLVFile_C;

	// Latch 对象类型
	typedef enum
	{
		LATCH_TARGET_ROBOT = 10, // 机器人类型，表示Latch该机器人的所有主编码器
		LATCH_TARGET_ENCODER = 11 // 编码器类型，表示Latch某一个编码器
	} LatchTargetType_C;
	
	// Latch 触发方式枚举
	typedef enum {
		RISING_EDGE = 1,     // 上升沿触发
		FALLING_EDGE = -1    // 下降沿触发
	} LatchTriggerCfgType_C;
	// Latch相关C类型定义
	typedef struct LatchConfig_C {
		int latch_id;
		bool enable;
		int target;
		LatchTargetType_C target_type;
		int target_robot_id;
		int target_encoder_id;
		int target_site_id;
		int src;
		LatchTriggerCfgType_C trigger_cfg;
		double delay_time;
		int queue_size;
		int alarm_threshold;
		int conveyor_id;
	} LatchConfig_C;

	typedef struct LatchResult_C {
		int time_stamp;
		int hit_flag;
		double position[12];
	} LatchResult_C;

	// 干涉区使能状态枚举
	typedef enum {
		ZONE_ENABLE_DISABLE = 0,        // 取消激活zone(只输出 IO,不停止机器人)
		ZONE_ENABLE_ENABLE = 1,         // 激活zone(输出IO,停止机器人)
		ZONE_ENABLE_MASK = 2            // 完全屏蔽该干涉区
	} ZoneEnable_C;

	// 区域类型枚举
	typedef enum {
		ZONE_TYPE_CUBOID = 0,         // 长方体
		ZONE_TYPE_SPHERE = 1,         // 球型
		ZONE_TYPE_CYLINDER = 2        // 圆柱
	} ZoneType_C;

	// 生效范围类型枚举
	typedef enum {
		VALID_AREA_TYPE_INSIDE = 0,         // 区域内生效
		VALID_AREA_TYPE_OUTSIDE = 1         // 区域外生效
	} ValidAreaType_C;

	// 检测位置类型枚举
	typedef enum {
		CHECK_PART_TCP_ONLY = 0,        // 仅TCP
		CHECK_PART_TCP_WRIST = 1,       // TCP+腕关节
		CHECK_PART_TCP_ELBOW = 2,       // TCP+肘关节
		CHECK_PART_TCP_WRIST_ELBOW = 3   // TCP+腕+肘
	} CheckPart_C;

	// 激活方式类型枚举
	typedef enum {
		ENABLE_METHOD_BY_COMMAND = 0,          // 通过指令激活
		ENABLE_METHOD_BY_DI = 1,               // 通过绑定DI方式激活
		ENABLE_METHOD_BY_COMMAND_AUTO_RESUME = 2,// 通过指令激活，自动恢复运动
		ENABLE_METHOD_BY_DI_AUTO_RESUME = 3      // 通过DI方式激活，自动恢复运动
	} EnableMethod_C;

	// 干涉区配置结构体
	typedef struct {
		int zone_id;                      // 干涉区 ID
		int robot_id;                     // 机器人 ID
		ZoneEnable_C enable;             // 使能
		int frame_id;                     // 用户坐标系编号
		UserFrame_C frame;               // 用户坐标系
		ZoneType_C zone_type;             // 区域类型
		ValidAreaType_C valid_area_type;   // 生效范围
		CheckPart_C check_part;           // 需检测的位置
		EnableMethod_C enable_method;     // 选择激活的方式
		int din_index;                    // 如果绑定DI激活，指定DI编号
		int output_signal;                // 选择输出方式；0，仅弹出提示信息。1，同时在DO进行输出
		int dout_index;                   // 如果绑定DO输出，指定DO编号
		double zone_parameter[6];         // 长度是6的数组, 表示区域参数
		bool is_enabled;                  // 干涉区是否被激活 - 只用于返回值
		bool robot_in_area;                // 激活区域是否有机器人 - 只用于返回值
		bool tcp_in_area;                  // TCP 是否在区域中 - 只用于返回值
		bool arm_in_area;                  // 腕是否在区域中 - 只用于返回值
		bool elbow_in_area;                // 肘是否在区域中 - 只用于返回值
		int di_type;
		int do_type;
		int control_mode;
	} ZoneConfig_C;

	// 宏指令回调类型
	typedef enum {
		MACRO_CALLBACK_TYPE_SEND = 0,
		MACRO_CALLBACK_TYPE_RECEIVE = 1
	} MacroCallbackType_C;

	// 宏指令回调函数
	typedef void (*MacroCallback_C)(MacroCallbackType_C msg_type, const char* msg);

	// C语言 QRL 回调函数类型定义
	typedef void (*QRLCallback_C)(const char* qrlData);

	// C语言 获取指令异步执行结果回调函数类型定义
	typedef void (*AsyncCommandCallback_C)(uint32_t handle, int errorId, const char* result);

	// C语言 EMI 反馈回调函数类型定义
	typedef void (*EMIFeedbackCallback_C)(const EMIFeedbackData* data);

	// IPC 数据包相关 C 类型定义
	// 头部结构 (24字节)
	typedef struct {
		uint32_t protocol_version; // 通信协议版本号
		uint32_t sequence_number;  // 报文序号
		uint16_t data_length;      // 数据包字节长度
		uint8_t packet_type;       // 0: EMI, 1: human
		uint8_t reserved[10];      // 预留
	} PacketHeader_C;

	// 手臂控制命令 (28字节)
	typedef struct {
		float values[7]; // 7个浮点数
	} ArmCommand_C;

	// 灵巧手控制命令 (24字节)
	typedef struct {
		float values[6]; // 6个浮点数
	} HandCommand_C;

	// 头部和腰部控制 (12字节)
	typedef struct {
		float values[3]; // 3个浮点数
	} HeadWaistCommand_C;

	// 手臂参数 (20字节)
	typedef struct {
		float values[5]; // 5个浮点数
	} ArmParam_C;

	// IPC下发数据包 (352字节)
	typedef struct {
		PacketHeader_C header;          // 24字节
		
		uint32_t ctrl_word;             // 控制字(4字节)
		
		// 左臂控制
		uint8_t arm1_id;
		ArmCommand_C arm1_cmd;          // 28字节
		ArmCommand_C arm1_force_cmd;    // 28字节
		
		// 左灵巧手控制
		HandCommand_C hand1_cmd;        // 24字节
		HandCommand_C hand1_speed_limit;   // 24字节
		HandCommand_C hand1_current_limit; // 24字节
		
		// 右臂控制 (结构同左臂)
		uint8_t arm2_id;
		ArmCommand_C arm2_cmd;          // 28字节
		ArmCommand_C arm2_force_cmd;    // 28字节
		
		// 右灵巧手控制
		HandCommand_C hand2_cmd;        // 24字节
		HandCommand_C hand2_speed_limit;   // 24字节
		HandCommand_C hand2_current_limit; // 24字节
		
		// 头部和腰部控制
		uint8_t arm0_id;
		HeadWaistCommand_C head_waist_cmd; // 12字节
		
		ArmParam_C arm1_param;          // 20字节
		ArmParam_C arm2_param;          // 20字节

		uint32_t checksum;              // 校验和 (4字节)
	} IPCCommandPacket_C;

	// 工具坐标系标定函数
	ROBOT_SDK_API int utils_tool_calib(const Frame_C* points, int point_count, Frame_C* result, double* calibError);

	// 用户坐标系标定函数
	ROBOT_SDK_API int utils_userframe_calib(const Frame_C* p0, const Frame_C* px, const Frame_C* py, Frame_C* result);

	// Frame 类方法的 C 接口
	ROBOT_SDK_API int utils_frame_inv(const Frame_C* frame, Frame_C* result);
	ROBOT_SDK_API int utils_frame_mul(const Frame_C* frame1, const Frame_C* frame2, Frame_C* result);
	ROBOT_SDK_API int utils_frame_dist(const Frame_C* frame1, const Frame_C* frame2, double* result);
	ROBOT_SDK_API int utils_frame_euler_transfer(const Frame_C* frame, int type_in, int type_out, Frame_C* result);	

#ifdef __cplusplus
}
#endif
