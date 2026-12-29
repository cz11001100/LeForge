/*
 * Controller.h
 *
 *  Created on: 2025-3-17
 *      Author: 0590
 */

#pragma once
#include <sys/types.h>
#include <iostream>
#include <vector>
#include <atomic>
#include <functional>
#include <thread>
#include <mutex>
#include <unordered_map>
#include <unordered_set>
#include "RobotTypes.h"
#include "RobotProtocol.h"

class NetworkManager;
class QRLHandle;
class HiddenHandle;
class Robot;
class ROBOT_SDK_API Controller {
public:
	/**
	* @brief SDK 实例化机器人控制器对象
	* @note SDK 主要包含两个对象：控制器对象和机器人对象。一个实例化的控制器只能控制一个控制器（硬件），
	*       但可实例化多个机器人对象（add_robot）。
	* @param [in] auto_init 实例化对象是否自动获取控制权（login）和绑定机器人（attach），默认自动获取控制权和绑定机器人
	*/
	explicit Controller(bool auto_init = true);
	~Controller();

	/**
	* @brief 获取当前 Controller 实例的 ID 编号，从 1 开始。
	* @return Controller ID 号
	*/
    int get_id() const { return m_controllerId; }

	/**
	* @brief SDK 与控制器之间建立网络连接
	* @param [in] ip 机器人控制器的 IP 地址
	* @param [in] port 机器人控制器的端口号，默认是 2094
	* @note 未触发异常，说明正常建立建立，否则连接失败
	*/
    void connect(const std::string& ip, int port = 2094);

	/**
	* @brief SDK 主动断开与控制器之间的网络连接
	*/
    void disconnect();

	/**
	* @brief 获取 SDK 与控制器之间网络连接状态
	* @return 连接成功（true），未连接（false）
	*/
    bool is_connected();

	/**
	* @brief 获取 SDK 的版本号
	* @return 版本号信息
	*/
    std::string get_sdk_version();

	/**
	* @brief 获取控制器版本号
	* @return 版本号信息
	* @note 执行该指令需要建立连接
	*/
    std::string get_controller_version(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 实例化机器人对象
	* @param [in] robotId 机器人编号（1-based），缺省值为1
	* @return Robot 引用
	* @note 机器人对象负责所有与机器人控制相关的指令。
	*/
    Robot& add_robot(uint8_t robotId = 1);

    /**
    * @brief 根据编号获取 Robot 引用
    * @param [in] robotId 机器人编号（1-based）
    * @return Robot 引用
    * @exception PallasException 机器人不存在时抛出
    */
	Robot& get_robot(uint8_t robotId);

	/**
	* @brief 清除所有实例化的机器人对象。
	*/
    void reset_robots();

	/**
	* @brief 多机器人运动指令
	* @param [in] command 多机器人运动数据
	*/
    void move_robots(IPCCommandPacket& command);

	/**
	* @brief 设置单位自动转换，机器人默认单位是 deg，mm
	* @param [in] isDegressMillimeter 为 true 时，单位是默认的 deg 和 mm，反之 false 时，单位为 rad 和 m
	*/
    void set_data_unit(bool isDegressMillimeter);

	/**
	* @brief 获取机器人控制器的控制权，同一时刻只允许一个上位机（SDK）与控制器建立网络连接，并具备控制权。
	*        目前成功建立网络时，自动执行该指令。可配合控制权退出指令（logout）使用。
	*/
    void login(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 退出机器人控制器的控制权。
	*/
    void logout(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 伺服上电和下电
	* @param [in] on_off 上电(true)，下电(false)
	* @param [in] robotId 指定多机器人单独上电的索引号，缺省值为1
	*/
	void set_power_enable(bool on_off, uint8_t robotId = 1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置模拟量输出，只支持 AOUT
	* @param [in] index I/O 索引号，如 70101
	* @param [in] value 模拟量数值
	*/
    void set_ao(int index, double value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取模拟量 I/O 数值，支持 AIN、AOUT 和 SAIN
	* @param [in] index I/O 索引号，如 60101
	* @return 模拟量数值
	*/
    double get_aio(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置数字量输出，支持 DOUT、HDOUT 和 SIO
	* @param [in] index I/O 索引号，如 20101
	* @param [in] value I/O 状态，低电平(0) 和 高电平(1)
	*/
    void set_do(int index, bool value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取数字量 I/O 状态，支持所有数字量 I/O
	* @param [in] index I/O 索引号，如 10101
	* @return I/O 状态，低电平(0) 和 高电平(1)
	*/
    bool get_dio(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 设置 I/O 脉冲，只支持 DOUT
	 * @param [in] index I/O 索引号，如 20101
	 * @param [in] pulseTime 脉冲时长, 单位毫秒
	 */
	void set_io_pulse(int index, int pulseTime, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 重置 I/O，将 I/O 置为低电平(0)，只支持 DOUT
	 * @param [in] index I/O 索引号，如 20101
	 */
	void reset_io(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 I/O 强制状态，支持 DIN、DOUT、HDIN、HDOUT 和 SIO
	* @param [in] index I/O 索引号，如 10101
	* @param [in] force 强制状态, 0: 强制Off, 1: 强制On, 2: 取消强制
	*/
	void set_io_force(int index, IOForce force, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 获取 I/O 强制状态，支持 DIN、DOUT、HDIN、HDOUT 和 SIO
	 * @param [in] index I/O 索引号，如 10101
	 * @return 强制状态
	 */
	IOForce get_io_force(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 清除 I/O 强制状态，支持 DIN、DOUT、HDIN、HDOUT 和 SIO
	 * @param [in] index I/O 索引号，如 10101
	 */
	void set_io_clear_force(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 GInt 的值
	* @param [in] index 索引号
	* @param [in] value 值
	*/
	void set_gint(int index, int value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取 GInt 的值
	* @param [in] index 索引号
	* @return 值
	*/
	int get_gint(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 GBool 的值
	* @param [in] index 索引号
	* @param [in] value 值
	*/
	void set_gbool(int index, bool value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取 GBool 的值
	* @param [in] index 索引号
	* @return 值
	*/
	bool get_gbool(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 GString 的值
	* @param [in] index 索引号
	* @param [in] value 值
	*/
	void set_gstring(int index, std::string value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取 GString 的值
	* @param [in] index 索引号
	* @return 值
	*/
	std::string get_gstring(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 GDouble 的值
	* @param [in] index 索引号
	* @param [in] value 值
	*/
	void set_gdouble(int index, double value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取 GDouble 的值
	* @param [in] index 索引号
	* @return 值
	*/
	double get_gdouble(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置 GLocation 的值
	* @param [in] index 索引号
    * @param [in] location 的值
	*/
    void set_glocation(int index, Location location, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 获取 GLocation 的值
	* @param [in] index 索引号
	* @return 值
	*/
    Location get_glocation(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置 GLocationJ 的值
	* @param [in] index 索引号
    * @param [in] LocationJ 的值
	*/
    void set_glocationj(int index, LocationJ locationJ, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 获取 GLocation 的值
	* @param [in] index 索引号
	* @return 值
	*/
    LocationJ get_glocationj(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置 GProfile 的值
	* @param [in] index 索引号
    * @param [in] GProfile 的值
	*/
    void set_gprofile(int index, Profile profile, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 获取 GProfile 的值
	* @param [in] index 索引号
	* @return 值
	*/
    Profile get_gprofile(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置 GTool 的值
	* @param [in] index 索引号
    * @param [in] GTool 的值
	*/
	void set_gtool(int index, Tool tool, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 获取 GTool 的值
	* @param [in] index 索引号
	* @return 值
	*/
	Tool get_gtool(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置 UserFrame 的值
	* @param [in] index 索引号
    * @param [in] UserFrame 的值
	*/
    void set_guserframe(int index, UserFrame userFrame, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 获取 GUserFrame 的值
	* @param [in] index 索引号
	* @return 值
	*/
    UserFrame get_guserframe(int index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取多个全局变量的值
	* @param [in] type 全局变量类型 GBool / GInt / GDouble / GString
	* @param [in] startIndex 起始索引 1-256
	* @param [in] count 获取数量, 默认为 8
	* @return 全局变量值
	*/
	std::vector<std::string> get_global_variable(GlobalType type, int startIndex, int count = 8, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取系统安全状态
	* @return 状态分别是急停(Estop)、保护性停止(Pstop)、三段开关(Tswitch)、降速控制状态(Dspd)、二次确认(AutoOn)、手自模式(OpMode)
	* 	Estop: 0（非急停)，1（急停）
	* 	Pstop: 0（非保护性停止)，1（保护性停止）
	* 	Tswitch: 0（中间档位)，1（非中间档位）
	* 	Dspd: 0（降速信号无效），1（降速信号有效）
	* 	AutoOn: 0（未确认），1（已确认）
	* 	OpMode: 0 (无效)，1 (自动)，2 (手动)，3 (手动高速)
	*/
    std::vector<int> get_status(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取控制器支持可实例的机器人数量
    * @return 机器人数量
    */
	int get_robot_number(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器人的 CPU 使用率
    * @return 机器人的 CPU 使用率百分比
    */
	double get_cpu(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器人内存使用百分比
    * @return 机器人的内存使用百分比
    */
	double get_memory(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器人的 MAC 地址
    * @return 机器的 MAC 地址
    */
	std::string get_mac(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 返回 Login 的次数（次数大于1表示已经有上位机登录过 Pallas 控制器）
    * @return 机器的 Login 次数
    */
	int get_login_count(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器人的运行时间 (毫秒)
    * @return 机器人的运行时间 (毫秒)
    */
	int get_monitor_time(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器人的产品标识
    * @return 机器的产品标识
    */
    std::string get_product_identity(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器的时间, 格式为 "yyyy-MM-dd HH:mm:ss.SSS"
    * @return 机器的时间
    */
	std::string get_time(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 设置机器的时间
    * @param time 时间, 格式为 "yyyy-MM-dd HH:mm:ss:SSS"
    */
	void set_time(const std::string& time, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 获取机器r的 IP 地址，广播地址，子网掩码，网关
    * @return IP 地址，广播地址，子网掩码，网关
    */
    std::string get_ip(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器的网关
	* @return 广播地址
	*/
	std::string get_gateway(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 清空机器人指令缓存，包括阻塞指令和非阻塞指令
    */
	void flush_buffer(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 清空变量
    */
	void clear_variables(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 清除报警和系统错误信息
     * @param [in] robotIndex 机器人索引, 0 表示所有机器人
     * @param [in] axisIndex 轴索引, 0 表示所有轴
     * @param [in] errorType 错误类型,
     *  					 0 表示清除机器人所有报错和编码器电池报错
     *  					 1 表示清除机器人所有报错
     *  					 2 表示编码器电池报错
     * @note 成功清除报警，同时也会清除系统错误信息（check_error 获取信息）
     * 		 API_V2.4.30 及以上版本完全支持上述功能。
     */
	void clear_alarm(int robotIndex, int axisIndex, int errorType, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
     * @brief 获取系统错误信息
     * @param [in] level 错误等级 - 默认为 All
     * @param [in] key 错误模块 - 默认为 All
     * @return 错误信息列表
     * @note 执行 clear_alarm 成功后，同时会清除系统错误信息
     */
	std::vector<std::string> check_error(SystemErrorLevel level = SystemErrorLevel::All, SystemErrorKey key = SystemErrorKey::All,
			int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取 SD 卡数量
     * @return SD 卡数量 0: 没有SD 卡, 1: 有 SD 卡
     */
	int get_sd_number(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 格式化 SD 卡
     */
	void sd_format(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 恢复 SD 卡
     */
	void sd_repair(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 关闭机器人本体上的LED灯, 固件升级过程中，机器人本体上的LED灯会根据升级阶段不同, 以不同频率闪烁, 在不重启控制器的情况下, 可通过此指令关闭LED
     */
	void close_led(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取升级标志 [加载标志、启动标志、升级标志、自动升级标志]
     *  		加载标志：0：从分区 #1 加载系统， 1：从分区 #2 加载系统
     * 			启动标志：0：烧录的固件启动成功， 1：烧录的固件启动失败
     * 			升级标志：0：未升级， 1：已升级
     * 			自动升级标志：0：没有动作， 1：完成固件 upload， 2：完成升级 upload 并自动 upgrade，3：完成 upgrade，未完成 backup
     * @return 升级标志
     */
	std::vector<int> get_update_flag(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 设置升级的启动标志
     * @param [in] flag 启动标志，0：从分区 #1 加载系统， 1：从分区 #2 加载系统
     */
	void set_update_load_flag(int flag, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 重启控制器
     * @note 确保关闭强电
     */
	void reboot(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 设置加载的项目
     * @param solutionName 解决方案名称
     */
	void set_load_project(const std::string& solutionName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取加载的项目
     * @return 解决方案名称
     */
	std::string get_load_project(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 编译加载的项目
     * @note 需要先 LoadProject
     */
	void compile_load_project(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 控制线程状态，机器人控制器支持多线程
	* @param [in] cmd 控制线程命令（详见 ThreadCmd 枚举）
	* @param [in] threadName 控制线程名，可通过 get_activated_project_status 查询当前激活的工程中所有线程名及状态
	*/
    void set_thread_command(ThreadCmd cmd, const std::string& threadName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取指定线程的状态
	* @param [in] threadName 控制线程名，可通过 get_activated_project_status 查询当前激活的工程中所有线程名及状态
    * @return 线程状态
	*/
    ThreadState get_thread_state(const std::string& threadName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 添加线程属性
     * @param [in] threadName 线程名称
     * @param [in] property 线程属性
     */
	void add_thread_property(const std::string& threadName, ThreadProperty property, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 删除线程属性
     * @param [in] threadName 线程名称
     * @param [in] property 线程属性
     */
	void remove_thread_property(const std::string& threadName, ThreadProperty property, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取线程属性
     * @param [in] threadName 线程名称
     * @return 线程属性
     */
	ThreadProperty get_thread_property(const std::string& threadName, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取当前激活的工程状态，包括工程中的所有线程状态
	* @return 工程状态
	*/
    std::string get_activated_project_status(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 添加断点
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 项目名称
     * @param [in] fileName 文件名称
     * @param [in] lineNumber 行号
     */
	void add_breakpoint(const std::string& solutionName, const std::string& projectName, const std::string& fileName, int lineNumber, const std::string& condition = "", int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 删除断点
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 项目名称
     * @param [in] fileName 文件名称
     * @param [in] lineNumber 行号
     */
	void remove_breakpoint(const std::string& solutionName, const std::string& projectName, const std::string& fileName, int lineNumber, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取断点列表
     * @return 断点列表
     */
	std::vector<std::string> get_breakpoints(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 清空断点
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 项目名称
     */
	void clear_breakpoint(const std::string& solutionName = "", const std::string& projectName = "", int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 添加条件断点
     * @param [in] threadName 线程名称
     * @param [in] condition 条件
     */
	void add_condition_breakpoint(const std::string& threadName, const std::string& condition, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 删除条件断点
     * @param [in] threadName 线程名称
     * @param [in] condition 条件
     */
	void remove_condition_breakpoint(const std::string& threadName, const std::string& condition, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 清空条件断点
     */
	void clear_condition_breakpoint(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取条件断点列表
     * @return 条件断点列表
     */
	std::vector<std::string> get_condition_breakpoint(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 设置变量的值, 可以是 local 或者 global 变量
     * @param [in] threadName 线程名称
     * @param [in] variableName 变量名称
     * @param [in] value 变量值
     */
	void set_variable(const std::string& threadName, const std::string& variableName, const std::string& value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取变量的值, 可以是 local 或者 global 变量
     * @param [in] threadName 线程名称
     * @return 变量的值
     */
	std::string get_variable(const std::string& threadName, const std::string& variableName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 开启状态主动上报功能，HiddenDataType 类中列举了支持的数据类型，这些数据中绝大部分与 Robot 类中的指令一致
	* @param [in] type 选择需要主动上报的数据类型
	*/
	void set_hidden_on(HiddenDataType type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 关闭状态主动上报功能
	* @param [in] type 选择需要主动上报的数据类型
	*/
	void set_hidden_off(HiddenDataType type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置状态主动上报周期
	* @param [in] period 时间间隔，单位 ms
	*/
	void set_hidden_period(int period = 200, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置获取主动上报数据的回调函数
	* @param [in] callback 回调函数
	*/
	void set_hidden_callback(HiddenCallback callback);

	/**
	* @brief 设置日志输出的最小级别，日志级别分为 Debug、Info、Warning、Error，从左到右依次增大，最终输出级别为大于等于设定值，默认是 Info
	* @param [in] level 日志级别
	*/
	void set_logger_level(LogLevel level);

	/**
	* @brief 设置单个日志文件的大小，日志文件超过设定大小自动创建新的日志文件，默认是 10 MB
	* @param [in] size 日志文件大小，单位 MB
	*/
	void set_logger_file_size(size_t size);

	/**
	* @brief 设置日志文件目录，默认路径是可执行目录 + logs
	* @param [in] path 日志目录，建议使用绝对路径，如：/home/user/logs 或 D:\\logs
	*/
	void set_logger_file_path(const std::string& path);

	/**
	* @brief 读 IDN 配置参数。
	* @param [in] module 模块索引, 例如: "1101.22"
	* @param [in] index 参数索引, 例如: "1.0.0"
	* @param [in] value 数组索引, 例如: "1"
	* @return 配置参数的值
	*/
	std::string idn_read(const std::string& module, const std::string& index = "1.0.0", const std::string& value = "", int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 写 IDN 配置参数
    * @param [in] module 模块索引, 例如: "1101.22"
    * @param [in] index 参数索引, 例如: "1.0.0"
    * @param [in] value 写入的值, 例如: "1,130"
    */
	void idn_write(const std::string& module, const std::string& index, const std::string& value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 获取 Latch 实例的个数
	 * @return Latch 实例的个数
	 */
	int get_latch_config_number(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 查询 Latch 结果数量 - 某个 Latch 实例下触发的个数
	 * @param [in] latchID Latch 索引 - 从 1 开始
	 * @return Latch 触發的个数
	 */
	int get_latch_count(int latchID, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 获取 Latch 配置
	 * @param [in] latchID Latch 索引 - 从 1 开始
	 * @return Latch 配置
	 */
	LatchConfig get_latch_config(int latchID, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 获取 Latch 配置
	 * @param [in] target Latch对象，由十进制6位数组成，ABCDEF
	 * 			AB=10：机器人类型，表示Latch该机器人的所有主编码器；EF表示机器人ID。
	 * 			AB=11：编码器类型，表示Latch某一个编码器，EF表示编码器ID：
	 * 			1-2表示第一个Cell上的两个主编码器；
	 * 			3-4表示第一个Cell上的两个辅编码器；
	 * 			5-6表示第二个Cell上的两个主编码器；
	 * 			7-8表示第二个Cell上的两个辅编码器。
	 * 			CD:次两位表示表示站点ID，网络中PTP同步的节点集合形成一个站点。
	 * @param [in] src Latch 的触发源的 I/O 索引
	 * @param [in] triggerCfg Latch 的触发源的配置 -1:下降沿触发，1:上升沿触发
	 * @return Latch ID
	 */
	int get_latch_id(int target, int src, int triggerCfg, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 设置 Latch 配置
	 * @param [in] config Latch 配置
	 */
	void set_latch_config(const LatchConfig& config, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 清空Latch队列
	 * @param [in] latchID Latch ID
	 */
	void set_latch_flush(int latchID, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 设定指令的 Latch 触发源的触发延迟时间
	 * @param [in] latchID Latch ID
	 * @param [in] delayTime 延时, 单位 s
	 */
	void set_latch_delay_time(int latchID, double delayTime, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 获取 Latch 触发结果
	 * @param [in] latchID Latch ID
	 * @param [in] index 获取第几个触发结果, 1 表示最新的触发结果
	 * @param [in] mode 获取模式
	 * 			mode = 0，Latch结果返回机器人的关节位置；
	 * 			mode = 1，Latch结果返回机器人的笛卡尔位置，其中，前6个数为位置和姿态，第七个数为机器人 configuration；
	 * 			mode = 2，Latch结果返回编码器多圈值。
	 * @param [in] isDel 是否删除触发结果
	 * @return Latch 触发结果
	 */
	LatchResult get_latch_result(int latchID, int index, int mode, bool isDel, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * 获取干涉区内容
	 * @param [in] zoneID 获取的干涉区ID
	 * @return 获取的干涉区内容
	 */
	ZoneConfig get_zone_config(int zoneID, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 设置干涉区内容
	 * @param [in] config 干涉区内容
	 */
    void set_zone_config(const ZoneConfig& config, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 启动网络服务 - 启动一个 TCP 服务器
     * @param [in] serverName 服务器名称
     * @param [in] port 端口号
     * @param [in] asHex 是否以十六进制返回数据 - 默认为 false (表示使用 ASCII)
     */
	void net_server_start(const std::string& serverName, int port,bool asHex = false, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 停止网络服务 - 停止一个 TCP 服务器
     * @param [in] serverName 停止的服务器名称
     */
    void net_server_stop(const std::string& serverName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 添加网络服务的客户端
     * @param [in] serverName 服务器名称
     * @param [in] clientName 客户端名称
     * @param [in] clientIP 客户端 IP
     */
    void net_server_add_client(const std::string& serverName, const std::string& clientName, const std::string& clientIP, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 发送数据给网络服务
     * @param [in] serverName 服务器名称
     * @param [in] clientName 客户端名称
     * @param [in] data 发送的数据
     */
    void net_server_send(const std::string& serverName, const std::string& clientName, const std::string& data, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 接收数据
     * @param [in] serverName 获取数据的服务器名称
     * @param [in] clientName 客户端名称
     * @param [in] receiveTimeout 接收超时时间, 单位 ms
     * @return 接收到的数据
     */
    std::string net_server_receive(const std::string& serverName, const std::string& clientName, int receiveTimeout = 1000, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取网络服务状态
     * @param [in] serverName 获取状态的服务器名称
     * @param [in] clientName 获取状态的客户端名称
     * @return 状态 0:未连接 1:已连接 小于0:错误
     */
    int net_server_get_status(const std::string& serverName, const std::string& clientName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 启动网络客户端
     * @param [in] clientName 客户端名称
     * @param [in] serverIP 服务器的 IP
     * @param [in] asHex 是否以十六进制返回数据 - 默认为 false (表示使用 ASCII)
     * @param [in] port 端口号
     */
    void net_client_connect(const std::string& clientName, const std::string& serverIP, int port, bool asHex = false, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 停止网络客户端
     * @param [in] clientName 停止的客户端名称
     */
    void net_client_disconnect(const std::string& clientName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 发送数据给网络客户端
     * @param [in] clientName 客户端名称
     * @param [in] data 发送的数据
     */
    void net_client_send(const std::string& clientName, const std::string& data, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 接收数据
     * @param [in] clientName 获取数据的客户端名称
     * @param [in] receiveTimeout 获取数据超时，单位 ms
     * @return 接收到的数据
     */
    std::string net_client_receive(const std::string& clientName, int receiveTimeout = 1000, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 启动网络UDP服务
	* @param [in] serverName 获取数据的客户端名称
	* @param [in] remoteIP 远程IP
	* @param [in] remotePort 远程端口
	* @param [in] localPort 本地端口
	* @param [in] asHex 是否以十六进制返回数据 - 默认为 false (表示使用 ASCII)
	*/
	void net_udp_start(const std::string& serverName, std::string remoteIP, int remotePort,int localPort, bool asHex = false, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 停止网络UDP服务
	* @param [in] serverName 获取数据的客户端名称
	*/
	void net_udp_stop(const std::string& serverName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 接收数据
	* @param [in] serverName 获取数据的客户端名称
	* @param [in] receiveTimeout 获取数据超时，单位 ms
	* @return 接收到数据
	*/
	std::string net_udp_receive(const std::string& serverName, int receiveTimeout = 1000, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 发送数据给网络UDP服务
	* @param [in] serverName 获取数据的客户端名称
	* @param [in] data 发送的数据
	*/
	void net_udp_send(const std::string& serverName, const std::string& data, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 启动串口服务
	* @param [in] portName 串口名称
	* @param [in] port 串口类型 - 默认 232
	* @param [in] baudRate 波特率 - 默认 115200
	* @param [in] dataBits 数据位 - 默认 8
	* @param [in] stopBits 停止位 - 默认 1
	* @param [in] parity 校验位 - 默认 无校验
	* @param [in] asHex 是否以十六进制返回数据 - 默认为 false (表示使用 ASCII)
	*/
    void com_open(const std::string& portName,ComPort port = ComPort::Com_232, int baudRate = 115200, int dataBits = 8,int stopBits = 1, int parity = 0,bool asHex = false, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 关闭串口服务
	* @param [in] portName 串口名称
	*/
	void com_close(const std::string& portName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 发送数据给串口服务
	* @param [in] portName 串口名称
	* @param [in] data 发送的数据
	*/
	void com_send(const std::string& portName, const std::string& data, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 接收数据
	* @param [in] portName 获取数据的串口名称
	* @param [in] receiveTimeout 获取数据超时，单位 ms
	* @return 接收到数据
	*/
	std::string com_receive(const std::string& portName, int receiveTimeout = 1000, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 清除串口缓冲区内容
	* @param [in] portName 串口名称
	*/
	void com_flush(const std::string& portName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 启动 Modbus 主站 - 作为客户端
	* @param [in] modbusName Modbus 名称
	* @param [in] ip Modbus 服务器的 IP
	*/
	void modbus_open(const std::string& modbusName, const std::string& ip, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 停止 Modbus 主站
	* @param [in] modbusName Modbus 名称
	*/
	void modbus_close(const std::string& modbusName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 读取 Modbus 输出 (线圈)
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] number 读取数量
	* @return 读取结果
	*/
	std::vector<bool> modbus_read_coils(const std::string& modbusName, int start, int number, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 读取 Modbus 输入 (离散输入)
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] number 读取数量
	* @return 读取结果
	*/
	std::vector<bool> modbus_read_discrete_inputs(const std::string& modbusName, int start, int number, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 读取 Modbus 保持寄存器
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] number 读取数量
	* @return 读取结果
	*/
	std::vector<int> modbus_read_holding_registers(const std::string& modbusName, int start, int number,ModbusDword dword = ModbusDword::Dword_16, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 读取 Modbus 输入寄存器
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] number 读取数量
	* @return 读取结果
	*/
	std::vector<int> modbus_read_input_registers(const std::string& modbusName, int start, int number,ModbusDword dword = ModbusDword::Dword_16,  int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 写入多个 Modbus 输出 (线圈)
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] values 写入的值
	*/
	void modbus_write_multiple_coils(const std::string& modbusName, int start, const std::vector<bool>& values, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 写入多个 Modbus 保持寄存器
	* @param [in] modbusName Modbus 名称
	* @param [in] start 起始地址
	* @param [in] values 写入的值
	*/
	void modbus_write_multiple_registers(const std::string& modbusName, int start, const std::vector<int>& values,ModbusDword dword = ModbusDword::Dword_16,  int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 写入单个 Modbus 输出 (线圈)
	* @param [in] modbusName Modbus 名称
	* @param [in] address 地址
	* @param [in] value 写入的值
	*/
	void modbus_write_single_coil(const std::string& modbusName, int address, bool value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 写入单个 Modbus 保持寄存器
	* @param [in] modbusName Modbus 名称
	* @param [in] address 地址
	* @param [in] value 写入的值
	*/
	void modbus_write_single_register(const std::string& modbusName, int address, int value,ModbusDword dword = ModbusDword::Dword_16,  int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置 Modbus 的超时时间
	* @param [in] modbusName Modbus 名称
	* @param [in] modbusTimeout Modbus 超时时间，单位 ms
	*/
	void modbus_set_timeout(const std::string& modbusName, int modbusTimeout, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * 获取 Modbus 的超时时间
	 * @param [in] modbusName Modbus 名称
	 * @return Modbus 的超时时间，单位 ms
	 */
	int modbus_get_timeout(const std::string& modbusName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
	* @brief 设置获取 QRL 脚本程序输出结果的回调函数
	* @param [in] callback 回调函数
	*/
	void set_qrl_callback(QRLCallback callback);

	/**
	* @brief 设置获取指令异步执行结果的回调函数
	* @param [in] callback 回调函数
	*/
    void set_async_command_callback(AsyncCommandCallback callback);

	/**
	* @brief 设置宏指令回调函数
	* @param [in] callback 回调函数
	*/
	void set_macro_callback(MacroCallback callback);

    /**
	* @brief 获取 Pallas 解决方案列表
	* @return 解决方案列表
	*/
	std::vector<PallasSolution> get_pallas_solution_list();

	/**
	* @brief 获取 Pallas 解决方案
	* @param [in] solutionPath 解决方案路径
	* @return 解决方案
	*/
	PallasSolution get_pallas_solution(const std::string& solutionPath);

	/**
	* @brief 获取 Pallas 项目
	* @param [in] projectPath 项目路径
	* @return 项目
	*/
	PallasProject get_pallas_project(const std::string& projectPath);

    /**
     * @brief 创建 Pallas 解决方案
     * @param [in] solutionName 解决方案名称
     * @param [in] templatePath 模板路径 - 缺省则使用默认模版
     */
	void create_solution(const std::string& solutionName, const std::string& templatePath = "");

    /**
     * @brief 删除 Pallas 解决方案
     * @param [in] solutionName 解决方案名称
     */
	void delete_solution(const std::string& solutionName);

    /**
     * @brief 重命名 Pallas 解决方案
     * @param [in] oldName 旧解决方案名称
     * @param [in] newName 新解决方案名称
     */
	void rename_solution(const std::string& oldName, const std::string& newName);

    /**
     * @brief 设置 Pallas 解决方案的人口工程
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     */
	void set_main_project(const std::string& solutionName, const std::string& projectName);

    /**
     * @brief 创建 Pallas 解决方案的的工程
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     * @param [in] temp 模板名称 - 缺省则使用默认模版
     */
	void create_project(const std::string& solutionName, const std::string& projectName, const std::string& templatePath = "");

    /**
     * @brief 删除 Pallas 解决方案的 工程
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     */
	void delete_project(const std::string& solutionName, const std::string& projectName);

    /**
     * @brief 重命名 Pallas 解决方案的 工程
     * @param [in] solutionName 解决方案名称
     * @param [in] oldName 旧工程名称
     * @param [in] newName 新工程名称
     */
	void rename_project(const std::string& solutionName, const std::string& oldName, const std::string& newName);

    /**
     * @brief 设置 Pallas 解决方案的工程的人口 (Main) 文件
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     * @param [in] fileName 文件名称
     */
	void set_main_file(const std::string& solutionName, const std::string& projectName, const std::string& fileName);

    /**
     * @brief 创建 Pallas 解决方案的 工程的文件
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     * @param [in] fileName 文件名称
     */
	void create_qrl_file(const std::string& solutionName, const std::string& projectName, const std::string& fileName);

    /**
     * @brief 删除 Pallas 解决方案的 工程的文件
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     * @param [in] fileName 文件名称
     */
	void delete_qrl_file(const std::string& solutionName, const std::string& projectName, const std::string& fileName);

    /**
     * @brief 重命名 Pallas 解决方案的 工程的文件
     * @param [in] solutionName 解决方案名称
     * @param [in] projectName 工程名称
     * @param [in] oldName 旧文件名称
     * @param [in] newName 新文件名称
     */
	void rename_qrl_file(const std::string& solutionName, const std::string& projectName, const std::string& oldName, const std::string& newName);

    /**
     * @brief 获取 Pallas 解决方案的 工程的文件内容
     * @param [in] filePath 文件路径
     * @return 文件内容
     */
    std::string get_file_content(const std::string& filePath);

    /**
     * @brief 获取 Pallas 解决方案的 工程的文件内容
     * @param [in] filePath 文件路径
     * @return 文件内容
     */
	QLVFile get_qlv_file_content(const std::string& filePath);

    /**
     * @brief 保存 Pallas 解决方案的 工程的文件内容
     * @param [in] filePath 文件路径
     * @param [in] content 文件内容
     */
	void save_file_content(const std::string& filePath, std::string content);

    /**
     * @brief 保存 Pallas 解决方案的 工程的文件内容
     * @param [in] filePath 文件路径
     * @param [in] qlvFile 文件内容
     */
	void save_qlv_file_content(const std::string& filePath, QLVFile qlvFile);

    /**
     * @brief 设置文件进度的回调函数 - 当有任何文件操作时触发此回调
     * @param [in] callback 回调函数
     */
    void set_file_progress_callback(FileProgressCallback callback);

	/**
	* @brief 与机器人控制器的 TFTP 服务端建立连接
	* @param [in] serverIP TFTP 服务端的 IP 地址
	* @param [in] serverPort TFTP 服务端的端口号，默认为 69
	* @return 执行成功（true），执行失败（false）
	*/
    void connect_tftp_server(const std::string& serverIP, int serverPort = 69);

	/**
	* @brief 与机器人控制器的 TFTP 服务端断开连接
	*/
    void disconnect_tftp_server();

	/**
	* @brief 将机器人控制器的文件下载到本地
	* @param [in] remoteFilename 机器人控制器文件名
	* @param [in] localFilename 本地文件名
 	* @param [in] nodeId 操作的节点号，通常主节点 Comm/Comm-E 为1，Cell 节点为2/3...，具体以扫描后 NodeItem 数据结构中的值为准，默认值为1
	* @param [in] coreId 双系统的编号，Comm/Comm-E 主节点具备双系统，非实时和实时系统分别为 1 和 2，默认值为1
	* @return 执行成功（0），执行失败（异常代码）
	*/
    void download_file(const std::string& remoteFilename, const std::string& localFilename, uint16_t nodeId = 1, uint8_t coreId = 1);

	/**
	* @brief 将本地文件上传到机器人控制器
	* @param [in] localFilename 本地文件名
	* @param [in] remoteFilename 机器人控制器文件名
 	* @param [in] nodeId 操作的节点号，通常主节点 Comm/Comm-E 为1，Cell 节点为2/3...，具体以扫描后 NodeItem 数据结构中的值为准，默认值为1
	* @param [in] coreId 双系统的编号，Comm/Comm-E 主节点具备双系统，非实时和实时系统分别为 1 和 2，默认值为1
	* @return 执行成功（0），执行失败（异常代码）
	*/
    void upload_file(const std::string& localFilename, const std::string& remoteFilename, uint16_t nodeId = 1, uint8_t coreId = 1);

    /**
     * @brief 下载 TFTP 文件夹
     * @param [in] folderPath 要下载的文件夹路径
     * @param [in] localPath 本地保存的文件夹路径
 	 * @param [in] nodeId 操作的节点号，通常主节点 Comm/Comm-E 为1，Cell 节点为2/3...，具体以扫描后 NodeItem 数据结构中的值为准，默认值为1
	 * @param [in] coreId 双系统的编号，Comm/Comm-E 主节点具备双系统，非实时和实时系统分别为 1 和 2，默认值为1
     * @return 执行成功（0），执行失败（异常代码）
     */
	void download_folder(const std::string& folderPath, const std::string& localPath, uint16_t nodeId = 1, uint8_t coreId = 1);

    /**
     * @brief 上传 TFTP 文件夹
     * @param [in] folderPath 要上传的文件夹路径
     * @param [in] remotePath 远程保存的文件夹路径
	 * @param [in] nodeId 操作的节点号，通常主节点 Comm/Comm-E 为1，Cell 节点为2/3...，具体以扫描后 NodeItem 数据结构中的值为准，默认值为1
	 * @param [in] coreId 双系统的编号，Comm/Comm-E 主节点具备双系统，非实时和实时系统分别为 1 和 2，默认值为1
     * @return 执行成功（0），执行失败（异常代码）
     */
	void upload_folder(const std::string& folderPath, const std::string& remotePath, uint16_t nodeId = 1, uint8_t coreId = 1);

	/**
	* @brief 选择扫描使用的本地网络接口（网卡）
	* @param [in] interface_ip 本地网络接口的 IP 地址。若为空，则遍历所有有效网络接口
	*/
    void qsip_set_scan_interface(const std::string& interface_ip);

	/**
	* @brief 获取机器人控制器网络信息
	* @param target_ip 强制扫描的 IP 地址
	* @note 若 target_ip 为空，则使用建立宏指令连接的 IP 地址进行扫描
	*/
	BrowseRespItem get_scan_item(std::string target_ip = "");

	/**
	* @brief 对局域网中机器人控制器进行 UDP 单播或广播扫描
	* @param [in] target_ip 指定扫描的机器人控制器 IP 地址，默认为空
	* 					   若为空，使用广播扫描
	* 					   不为空，使用单播扫描
	* @return 机器人控制器网络信息队列
	*/
    std::vector<BrowseRespItem> qsip_scan(const std::string& target_ip = "");

	/**
	* @brief 查询机器人控制器的补充信息
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @return 机器人控制器的补充信息（详见 NameplateType 枚举）
	*/
    std::unordered_map<uint8_t, std::string> qsip_get_scan_extension_info(const BrowseRespItem& target);

	/**
	* @brief 管理扩展电源/RSC模块的接口
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] ExtSLModuleCmd::cmd 枚举类型的指令集
	* @param [in] para 操作的参数，多个参数之间以英文逗号隔开（,）
	* 			ExtModuleCmd::ScanSlaver 			模块扫描功能 	无参数，扫描所有扩展模块信息以字符串形式返回
    * 			ExtModuleCmd::ModfiyAdress			设置地址		传入设备id 目标地址
	* 			ExtModuleCmd::ModfiyAdressByID		设置地址		传入设备id 物理地址和目标地址
	* 			ExtModuleCmd::ReadFlex				读可变长数据	传入设备id 和地址 以字符串形式返回
	* 			ExtModuleCmd::WriteFlex			写可变长数据	传入设备id 地址和信息 信息以hexstring形式传入 需要打开写保护
	* 			ExtModuleCmd::FirmwareUpdate		固件升级		传入设备id 固件存储地址 升级结束后删除 注意分区 当前运行分区读取输入寄存器0100位置
	*           ExtModuleCmd::ReadInputRegister	读输入寄存器	传入设备id 起始地址和读取长度
	*           ExtModuleCmd::WriteProtect1	    写保护1   	指定设备写保护 1开启，0关闭 写保护1和写保护2权限不同
	*           ExtModuleCmd::WriteProtect2	    写保护2   	同上
	* @param [out] scanResult 扫描结果（可选）
	* @return 执行信息字符串
	*/
    std::string qsip_set_extModule_interface(const BrowseRespItem& target, ExtModuleCmd cmd, const std::string& param, ExtModuleScanResult* scanResult = nullptr);

	/**
	* @brief 管理扩展电源/RSC模块的接口
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] local_dir 扩展模块固件本地地址
	* @param [in] param 升级扩展模块的设备id
	* @return 设备升级信息字符串
	*/
    std::string qsip_set_extModule_upgrade(const BrowseRespItem& target, const std::string& local_dir, const std::string& param);

	/**
	* @brief 机器人控制器的文件系统操作
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] cmd 操作的指令类别（详见 FileSystemCmd 枚举）
	* @param [in] param 操作的参数，多个参数之间以英文逗号隔开（,）
	* 		 FileSystemCmd::GetAttributes 获取指定文件或文件夹的属性；
	* 		 FileSystemCmd::GetFiles 获取指定目录包含的文件名列表，例如: "/media/card"；
	* 		 FileSystemCmd::GetFolders 获取指定目录包含的文件夹名列表；
	* 		 FileSystemCmd::GetFolderFiles 获取指定目录包含的文件名和文件夹名列表，文件夹名前缀"[DIR] "；
	* 		 FileSystemCmd::NewFile 指定新建文件的绝对路径和文件名，例如: "/media/card/fileName.txt"；
	* 		 FileSystemCmd::NewFolder 指定创建文件夹的绝对路径和文件夹名，例如: "/media/card/testFolder"；
	* 		 FileSystemCmd::DeleteQRLFile 指定删除文件的绝对路径和文件名；
	* 		 FileSystemCmd::DeleteFolder 指定删除文件夹的绝对路径和文件夹名；
	* 		 FileSystemCmd::CopyFile 指定拷贝文件的源文件和目标文件，例如: "/media/card/fileName.txt,/media/card/fileName2.txt"；
	* 		 FileSystemCmd::CopyFolder 将源文件夹中所有文件/文件夹拷贝到目标文件夹中，若目标文件夹不存，则自动创建，例如: "/media/card/testFolder,/media/card/testFolder2"；
	* 		 FileSystemCmd::Rename 指定需要重命名的源文件/文件夹和新文件/文件夹，例如: "/media/card/testFolder,/media/card/testFolder3"；
	* @param [in] nodeId 操作的节点号，通常主节点 Comm/Comm-E 为1，Cell 节点为2/3...，具体以扫描后 NodeItem 数据结构中的值为准，默认值为1
	* @param [in] coreId 双系统的编号，Comm/Comm-E 主节点具备双系统，非实时和实时系统分别为 1 和 2，默认值为1
	* @return 根据操作指令的类别，返回结果列表
	*/
    std::vector<std::string> qsip_file_system_operate(const BrowseRespItem& target, FileSystemCmd cmd, const std::string& param,
    		uint16_t nodeId = 1, uint8_t coreId = 1);

	/**
	* @brief 读 IDN 配置参数。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] module 模块索引, 例如: "1101.22"
	* @param [in] index 参数索引, 例如: "1.0.0"
	* @param [in] value 数组索引, 例如: "1"
	* @return IDN 值
	*/
    std::string qsip_idn_read(const BrowseRespItem& target, const std::string& module, const std::string& index, const std::string& value);

    /**
    * @brief 写 IDN 配置参数
    * @param [in] target 扫描得到的机器人控制器的网络信息
    * @param [in] module 模块索引, 例如: "1101.22"
    * @param [in] index 参数索引, 例如: "1.0.0"
    * @param [in] value 写入的值(含数组索引), 例如: "1,130"
    */
    void qsip_idn_write(const BrowseRespItem& target, const std::string& module, const std::string& index, const std::string& value);

	/**
	* @brief 读 SERCOS IDN 配置参数。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] sercosIDN SERCOS IDN 索引号, 例如: "P-0-1572.0.20"
	* @return SERCOS IDN 值（16进制字符串）
	*/
    std::string qsip_sercos_idn_read(const BrowseRespItem& target, const std::string& sercosIDN);

	/**
	* @brief 写 SERCOS IDN 配置参数。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] sercosIDN SERCOS IDN 索引号, 例如: "P-0-1572.0.20"
	* @param [in] value SERCOS IDN 值
	*/
    void qsip_sercos_idn_write(const BrowseRespItem& target, const std::string& sercosIDN, const std::string& value);

	/**
	* @brief 读单个固化信息。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] addr 固化信息的地址, 例如: "0x1100"
	* @param [in] length 固化信息长度，单位: 字节，例如: 256
	* @return 固化信息值（字符串）
	*/
    std::string qsip_mtd_read(const BrowseRespItem& target, const std::string& addr, uint16_t length);

	/**
	* @brief 写单个固化信息到内存。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] addr 固化信息的地址, 例如: "0x1100"
	* @param [in] length 固化信息长度，单位: 字节，例如: 256
	* @param [in] value 固化信息字符串
	*/
    void qsip_mtd_write(const BrowseRespItem& target, const std::string& addr, uint16_t length, const std::string& value);

	/**
	* @brief 烧录内存中所有固化信息到 flash。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	*/
	void qsip_mtd_flush(const BrowseRespItem& target);

	/**
	* @brief 设定 IP 地址（Comm/Comm-E 主节点非实时网络的 IP 地址）。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] ip Comm/Comm-E 主节点非实时网络的 IP 地址
	* @param [in] subnet 子网掩码
	* @param [in] gateway 网关地址
	* @param [in] persistent 是否断电保存，是(true)，否(false)，默认断电保存
	* @exception PallasException 执行失败时抛出
	*/
	void qsip_set_ip(const BrowseRespItem& target, const std::string& ip, const std::string& subnet, const std::string& gateway, bool persistent = true);

	/**
	* @brief 开启远程终端，指定终端输出列和行数据，并获取终端会话 ID 号。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] cols 终端输出列数，默认 80
	* @param [in] rows 终端输出行数，默认 24
	* @return 远程终端会话 ID 号
	*/
	int qsip_terminal_open(const BrowseRespItem& target, int cols = 80, int rows = 24);

	/**
	* @brief 写入远程终端 shell 指令。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] sessionId 指定远程终端的会话 ID 号
	* @param [in] input_cmd 终端输入的 shell 指令
	*/
	void qsip_terminal_input(const BrowseRespItem& target, int sessionId, const std::string& input_cmd);

	/**
	* @brief 读取远程终端输出。使用短间隔轮询方式获取实时输出。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] sessionId 指定远程终端的会话 ID 号
	* @return 终端输出字符串
	*/
	std::string qsip_terminal_output(const BrowseRespItem& target, int sessionId);

	/**
	* @brief 关闭远程终端。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] sessionId 指定远程终端的会话 ID 号
	*/
	void qsip_terminal_close(const BrowseRespItem& target, int sessionId);

	/**
	* @brief (软)重启机器人控制器。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @param [in] timeout 延时执行重启的时间，单位 ms，默认值为 100ms
	*/
	void qsip_reboot(const BrowseRespItem& target, uint32_t timeout = 100);

	/**
	* @brief (软)重启机器人控制器。
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @param [in] delay 延时执行重启的时间，单位 ms，默认值为 100ms
	*/
	void qsip_reboot(const std::string& targetIp = "", uint32_t delay = 100);

	/**
	* @brief 获取升级标志。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @return 返回升级标志队列
	*/
	std::vector<int> qsip_get_update_flags(const BrowseRespItem& target);

	/**
	* @brief 获取升级标志。
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @return 返回升级标志队列
	*/
	std::vector<int> qsip_get_update_flags(const std::string& targetIp = "");

	/**
	* @brief 复位升级标志。在一键式升级失败，需要复位的情况下使用。
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @note 正常升级过程中，不建议使用。
	*/
	void qsip_clear_update_flags(const BrowseRespItem& target);

	/**
	* @brief 复位升级标志。在一键式升级失败，需要复位的情况下使用。
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @note 正常升级过程中，不建议使用。
	*/
	void qsip_clear_update_flags(const std::string& targetIp = "");

	/**
	* @brief 自动一键式升级。
	* @param [in] firmwareFile 一键式升级的固件路径，文件扩展名为 zip
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @param [in] autoMerge 是否自动整合原配置文件，默认为 true。若为 true，则固件压缩器中需包含 merge_table.qxml 文件
	* @note 该指令为阻塞，执行完成自动的一键式升级需超过10分钟以上。
	*/
    void qsip_firmware_update(const std::string& firmwareFile, const std::string& targetIp = "", bool autoMerge = true);

	/**
	* @brief 手动一键式升级。
	* @param [in] step 手动一键式升级的三个步骤（详见 FirmwareUpdateStep 枚举）
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @param [in] firmwareFile 一键式升级的固件路径，文件扩展名为 zip
	* @param [in] autoMerge 是否自动整合原配置文件，默认为 true。若为 true，则固件压缩器中需包含 merge_table.qxml 文件
	* @note 该指令为阻塞，最后两个参数只有手动一键式升级的第一步（FirmwareUpdateStep::Upload）需要使用。
	* FirmwareUpdateStep::Upload 和 FirmwareUpdateStep::Upgrade 顺序执行完成后，需要重启机器人控制器。
	*/
    void qsip_firmware_update_manual(FirmwareUpdateStep step, const std::string& targetIp = "", const std::string& firmwareFile = "", bool autoMerge = true);

	/**
	* @brief 获取当前使用的配置文件名。
	* @param [in] type 配置文件分为系统 IDN 和应用 IDN（详见 ConfigType 枚举）
	* @param [in] target 扫描得到的机器人控制器的网络信息
	* @return 当前使用的配置文件名
	*/
	std::string qsip_get_enabled_config(ConfigType type, const BrowseRespItem& target);

	/**
	* @brief 获取当前使用的配置文件名。
	* @param [in] type 配置文件分为系统 IDN 和应用 IDN（详见 ConfigType 枚举）
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @return 当前使用的配置文件名
	*/
	std::string qsip_get_enabled_config(ConfigType type, const std::string& targetIp = "");

	/**
	* @brief 手动配置文件的升级和操作。
	* @param [in] type 配置文件分为系统 IDN 和应用 IDN（详见 ConfigType 枚举）
	* @param [in] step 手动配置文件升级和操作的步骤（详见 ConfigUpdateStep 枚举）
	* @param [in] param 手动配置文件升级和操作的参数，下面是各步骤参数的意义：
	* 		 ConfigUpdateStep::Upload 上传配置文件路径，文件扩展名为 zip，与 autoMerge 参数一起使用；
	* 		 ConfigUpdateStep::Enable 启用的配置文件名，例如: "A"；
	* 		 ConfigUpdateStep::Backup 两个配置文件名，英文逗号隔开，前者表示已存在配置文件，后者表示将要备份的配置文件名，若不存在，创建新的配置文件夹；
	* 		 						  若存在，直接覆盖（使用中的配置文件名除外），例如: "A,B"；
	* 		 ConfigUpdateStep::Delete 将要删除的配置文件名（使用中的配置文件名除外），例如: "A"；
	* 		 ConfigUpdateStep::Sync 两个数字，英文逗号隔开，前者表示源节点号，后者表示同步到的目标节点号，例如: "1,2"；
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	* @param [in] autoMerge 是否自动整合原配置文件，默认为 true。若为 true，则固件压缩器中需包含 merge_table.qxml 文件
	*/
    void qsip_config_update_manual(ConfigType type, ConfigUpdateStep step, const std::string& param = "", const std::string& targetIp = "", bool autoMerge = true);

	/**
	* @brief 手动固化信息的烧录和操作。
	* @param [in] step 手动固化信息烧录和操作的步骤（详见 MTDUpdateStep 枚举）
	* @param [in] param 手动配置文件升级和操作的参数，下面是各步骤参数的意义：
	* 		 MTDUpdateStep::Import 导入固化信息的路径，文本，扩展名无要求；
	* 		 MTDUpdateStep::Export 导出固化信息的路径，文本，扩展名无要求，可以不存在；
	* 		 MTDUpdateStep::Backup 不使用此参数；
	* 		 MTDUpdateStep::Recover 节点号字符串，例如: "2"；
	* @param [in] targetIp 指定重启机器人控制器的 IP 地址。当建立连接后，可缺省，自动使用与 SDK 建立连接的 IP 地址
	*/
    void qsip_mtd_update_manual(MTDUpdateStep step, const std::string& param = "", const std::string& targetIp = "");

	/**
	* @brief 向控制器发送宏指令字符串（如 "[Thread.Status ALL]"）
	* @param[in] cmd 完整的宏指令字符串，支持格式 [Thread.Status ALL] 或 Thread.Status ALL
	* @param[in] timeout_ms 超时时间，单位毫秒，默认使用宏定义 MACRO_CMD_TIMEOUT
	* @return 控制器返回的字符串结果
	*/
	std::string send_macro_command(const std::string& cmd, int timeout_ms = MACRO_MOVE_CMD_TIMEOUT);

private:
    Controller(const Controller&) = delete;
    Controller& operator=(const Controller&) = delete;
    NetworkManager* getNetworkManager();
    void initQsipChannel(const std::string& localIP = "");
    void initEmiChannel();
    void initHiddenChannel();
    void initQRLChannel();
    void initController();
    void hiddenChannelCallback(const char* buffer, int len);
    void qrlChannelCallback(const char* buffer, int len);
    std::string send_command(const std::string& cmd, const std::string& param = "",
    	int timeout_ms = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE, uint8_t robotId = 0);

	/**
	 * @brief 初始化 TFTP 用于工程管理, 包括:
	 * 			1、通过 QSIP 获取 TFTP 所需的 BrowseRespItem
	 * 			2、获取 Pallas Solution 对应的路径
	 * 			3、建立 TFTP 连接
	 */
	void initSolutionInfo();

    std::unique_ptr<NetworkManager> m_network;
    std::unique_ptr<HiddenHandle> m_HiddenHandle;
    std::unique_ptr<QRLHandle> m_QRLHandle;
    std::vector<std::unique_ptr<Robot>> m_robots;
    std::mutex m_robotMutex;
	std::string m_macroConnectIP = "";
    std::unordered_map<ThreadCmd, std::string> m_ThreadCmdList;
    std::unordered_map<ThreadState, std::string> m_ThreadStateList;
	BrowseRespItem m_BrowseRespItem = {};
	bool m_BrowseRespItemValid = false;	// 标记是否有效
	std::string m_SolutionPath = "";
    bool m_autoInit = true; 	// 是否自动 Login 和 Attach
    int m_controllerId = 0; 	// Controller 实例的 ID 编号
    uint32_t m_api_version = 0; // 用于版本兼容

    friend class Robot;
};
