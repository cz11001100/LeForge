/*
 * Robot.h
 *
 *  Created on: 2025-3-17
 *      Author: 0590
 */

#pragma once
#include "RobotTypes.h"
#include "RobotProtocol.h"
#include "Controller.h"

// 机器人的所有单位统一采用 deg\mm\kg 进行表示。

class Controller;

class ROBOT_SDK_API Robot {
public:
	/**
	* @brief 获取当前机器人 ID 号
	* @return 机器人 ID 号。从 1 开始。
	*/
	uint8_t get_id();

	// 获取机器人所在 Controller 的 ID 号
	/**
	* @brief 获取当前机器人所在 Controller 的 ID 号
	* @return 控制器 ID 号。从 1 开始。
	*/
	int get_controller_id();

	/**
	* @brief 获取当前机器人轴数
	* @return 轴数
	*/
	int get_axis_number(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人状态
	* @return 依次是：上电状态、回零状态、运动状态、免驱状态、轨迹记录状态
	*  上电状态： 已下电(0)、已上电(1)、上电中(2)、下电中(3)
	*  回零状态： 未回零(0)、已回零(1)、 回零中(2)
	*  运动状态： 运动停止(0)、准备运动(1)、运动中(2)
	*  免驱状态： 关闭免驱(0)、开启免驱(1)
	*  轨迹记录状态状态： 停止记录(0)、开始记录(1)
	*/
	std::vector<int> get_state(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前笛卡尔坐标值
	* @return 机器人笛卡尔坐标值，Location 数据类型。其中姿态为 ZYZ 欧拉角。
	*/
	Location get_cartesian_pos(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前关节坐标值
	* @return 机器人关节坐标值，LocationJ 数据类型
	*/
	LocationJ get_joint_pos(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人速度
	* @param [in] speed 机器人速度，单位 %，范围 0-100
	*/
	void set_speed(double speed, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人速度
	* @return 机器人速度(见 set_speed)
	*/
	double get_speed(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人回零 - 回零位置由机器人的配置文件决定，采用编码器的机器人执行回零，机械臂不会移动，XYZ机械臂会移动
	*/
	void set_home(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
    * @brief 设置机器人工具坐标值
    * @param [in] tool 工具坐标值，Tool 数据类型
    */
    void set_tool(const Tool& tool, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
    /**
    * @brief 设置机器人工具坐标值
    * @param [in] toolIndex 工具坐标的索引 (0-16), 0 表示取消工具坐标
    */
    void set_tool(int toolIndex, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前工具坐标值
	* @return 工具坐标值(见 set_tool)
	*/
	Tool get_tool(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人用户坐标值
	* @param [in] user 用户坐标值，UserFrame 数据类型
	*/
	void set_userframe(const UserFrame& user, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人用户坐标值
	* @param [in] userIndex 用户坐标索引 (0-16), 0 表示取消用户坐标
	*/
	void set_userframe(int userIndex, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前用户坐标值
	* @return 用户坐标值(见 set_userframe)
	*/
	UserFrame get_userframe(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人当前速度参数
	* @param [in] profile 速度参数，Profile 数据类型
	*/
	void set_profile(const Profile& profile, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前速度参数
	* @return 速度参数(见 set_profile)
	*/
	Profile get_profile(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人当前所在的坐标系模式
	* @param [in] mode 坐标系模式:
	*  (1) Joint 轴坐标模式
	*  (2) World 世界坐标模式
	*  (3) Tool 工具坐标模式
	*  (4) UserFrame 工件坐标模式
	*  (5) Base 机器人基坐标模式
	*/
	void set_frame_type(int mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前所在的坐标系模式
	* @return 坐标系模式(见 set_frame_type)
	*/
	int get_frame_type(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人Jog模式的状态
	* @param [in] mode 运动模式:
	* 	(0)连续模式
	* 	(1)寸动模式
	* @param [in] on_off 开启Jog模式(true)、关闭Jog模式(false)
	* @note: 执行该指令需要上电
	*/
	void set_jog_mode(int mode, bool on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人Jog模式的状态
	* @return Jog模式和开关Jog状态（见 set_jog_mode）
	*/
	std::vector<int> get_jog_mode(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人Jog模式的寸动距离
	* @param [in] value 寸动距离，单位 mm
	* @note: 执行该指令需要上电
	*/
	void set_jog_distance(double value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人Jog模式的寸动距离
	* @return 寸动距离
	*/
	double get_jog_distance(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置指定索引号的负载参数
	* @param [in] payloadIndex 负载的索引号 1-16
	* @param [in] M 负载的质量
	* @param [in] x/y/z 负载的质心
	* @param [in] Ixx/Iyy/Izz/Ixy/Iyz/Izx 负载的转动惯量
	* @param [in] handle 句柄, 在异步执行时使用, 通过句柄区分多条指令的返回值对应的指令
	*/
	void set_payload_data(int payloadIndex, double M, double x, double y, double z, double Ixx,
			double Iyy, double Izz, double Ixy, double Iyz, double Izx, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定索引号的负载参数
	* @param [in] payloadIndex 负载的索引号 1-16
	* @return 负载 M/x/y/z/Ixx/Iyy/Izz/Ixy/Iyz/Izx
	*/
	std::vector<double> get_payload_data(int payloadIndex, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人当前使用的负载参数
	* @param [in] payloadIndex 负载的索引号为 1-16 时直接使用已定义的参数，后面参数均会忽略；索引号为 -1 时会使用后面参数
	* @param [in] M 负载的质量
	* @param [in] x/y/z 负载的质心
	* @param [in] Ixx/Iyy/Izz/Ixy/Iyz/Izx 负载的转动惯量
	*/
	void set_payload(int payloadIndex, double M = 0.0, double x = 0.0, double y = 0.0,
			double z = 0.0, double Ixx = 0.0, double Iyy = 0.0, double Izz = 0.0,
			double Ixy = 0.0, double Iyz = 0.0, double Izx = 0.0, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人当前使用的负载参数
	* @return 负载 M/x/y/z/Ixx/Iyy/Izz/Ixy/Iyz/Izx
	*/
	std::vector<double> get_payload(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴的限位值
	* @param [in] axis 轴的索引号，从1开始，范围由机型决定
	* @return 正限位值和负限位值
	*/
	std::vector<double> get_limit(int axis, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴的编码器值
	* @param [in] axis 轴的索引号，从1开始，范围由机型决定
	* @param [in] type 编码器类型:
	*  (0) 主编码器，缺省值
	*  (1) 辅编码器
	* @return 编码器值
	*/
	int get_encoder(int axis, int type = 0, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人所有关节的目标位置
	* @return 节关目标位置，LocationJ 数据类型
	*/
	LocationJ get_target_locationj(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人的目标位姿
	* @return 笛卡尔目标位姿，Location 数据类型
	*/
	Location get_target_location(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人所有关节的实际角速度
	* @return J1/J2/J3... 根据不同机型包含不同轴数的实际角速度，单位是 deg/s
	*/
	std::vector<double> get_joint_speed(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人实际笛卡尔速度
	* @return X/Y/Z/YAW/PITCH/ROLL（XYZ） 6个方向的实际速度，单位是 mm/s 和 deg/s
	*/
	std::vector<double> get_cartesian_speed(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人所有关节的目标速度
	* @return J1/J2/J3... 根据不同机型包含不同轴数的目标速度，单位是 deg/s
	*/
	std::vector<double> get_target_joint_speed(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人目标笛卡尔速度
	* @return X/Y/Z/YAW/PITCH/ROLL(XYZ) 6个方向的目标速度，单位是 mm/s 和 deg/s
	*/
	std::vector<double> get_target_cartesian_speed(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴或所有轴的力矩值
	* @param [in] axis 轴的索引号, -1 表示所有轴，可缺省
	* @return 指定轴或所有轴的力矩值，单位 N.m
	*/
	std::vector<double> get_joint_torque(int axis = -1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴或所有轴的温度
	* @param [in] axis 轴的索引号, -1 表示所有轴，可缺省
	* @return 指定轴或所有轴的温度值
	*/
	std::vector<double> get_joint_temperature(int axis = -1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴或所有轴的电流
	* @param [in] axis 轴的索引号, -1 表示所有轴，可缺省
	* @return 指定轴或所有轴的电流值
	*/
	std::vector<double> get_joint_current(int axis = -1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人指定轴或所有轴的加速度
	* @param [in] axis 轴的索引号, -1 表示所有轴，可缺省
	* @return 指定轴或所有轴的加速度值
	*/
	std::vector<double> get_joint_acceleration(int axis = -1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人笛卡尔方向的力和力矩
	* @return x/y/z 方向的力和 yaw/pitch/roll 方向的力矩，单位分别是 N 和 N.m
	*/
	std::vector<double> get_cartesian_force(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人的控制模式
	* @return 控制模式: 正常 Move 模式(0)、免驱拖动示教模式(1)、力控模式(2)
	*/
	int get_mode(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 将轴坐标系点位转换成笛卡尔坐标系点位
	* @param [in] pos 轴类型点位，LocationJ 数据类型
	* @return 笛卡尔坐标点位，Location 数据类型
	*/
	Location to_cartesian(const LocationJ& pos, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 将笛卡尔坐标系点位转换成轴坐标系点位
	* @param [in] pos 笛卡尔类型点位，Location 数据类型
	* @return 轴坐标点位，LocationJ 数据类型
	*/
	LocationJ to_joint(const Location& pos, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 清空机器人指定轴或所有轴的编码器电池报警
	* @param [in] axis 轴的索引号, -1 表示所有轴，可缺省
	*/
	void clear_battery_alarm(int axis = -1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人安装姿态
	* @param [in] x/y/z 偏移量，单位 mm，默认为 0
	* @param [in] Rx 绕基座标系X轴的旋转角度，单位 deg
	* @param [in] Ry 绕基座标系Y轴的旋转角度，单位 deg
	* @param [in] Rz 绕基座标系Z轴的旋转角度，单位 deg
	*/
	void set_mount_pos(double x, double y, double z, double Rx,
			double Ry, double Rz, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人安装姿态
	* @return 偏移量和旋转角度（见 set_mount_pos）
	*/
	std::vector<double> get_mount_pos(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 开启和关闭机器人的碰撞保护功能
	* @param [in] on_off 开启碰撞保护功能(true)，关闭碰撞保护功能(false)
	*/
	void set_collision_protection(bool on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人碰撞保护功能状态
	* @return 碰撞保护功能状态（见 set_collision_protection）
	*/
	bool get_collision_protection(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人碰撞保护灵敏度
	* @param [in] sensitivity 灵敏度值，范围 0 - 100，灵敏值越小，碰撞检测电流的阈值越大，越不灵敏。
	*/
	void set_collision_sensitivity(int sensitivity, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人碰撞保护灵敏度
	* @return 灵敏度值（见 set_collision_sensitivity）
	*/
	int get_collision_sensitivity(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置力控参数
	* @param [in] frame：指定wrench参数中给定的力和力矩的基准坐标系。
	  		 0代表基于机器人基座标系，1代表基于工具坐标系。假设该值设置为1，但是当前没有指定任何工具，那么设定值就是基于法兰坐标系。
	* @param [in] selector：具有六个成员，每个均为0或1，对应于笛卡尔力控的六个方向。
	  		 在wrench对应方向上值为0的时候，selector的对应方向起作用，否则该方向不起作用。当起作用时，其中0表示该方向不具有柔性，1表示该方向具有柔性。
	* @param [in] wrench：具有六个成员，wrench（1:3）表示笛卡尔三个方向的期望力（单位N）。wrench（4:6）表示笛卡尔三个旋转方向的期望力矩（单位N·m）。
	  		 对应的wrench(n)设置为0时，需要看对应方向的selector是否为1（1表示具有柔性）。对应wrench(n)不为0的时候，其中wrench值得正负表示正负方向。比如Z方向开启力控，-50N表示Z负方向。
	  		 wrench 和 selector 不可以同时设置为 1，在同时设置为1的时候，优先使用wrench参数。在笛卡尔的某一个方向上只能选择力或者柔性。
	* @param [in] limit：具有六个成员，用于设定TCP六个方向的速度限制值，其中limit（1:3）的单位为mm/s，limit（4:6）的单位为degree/s；当selector（n）为0时，对应的limit（n）设置无效。
	* @param [in] source：该参数表示力控外力反馈的来源，0表示反馈方式为电流，1代表反馈方式是力传感器。
	* @param [in] time： 表示力控持续的时间，time>=0。用户忽略该参数时，默认为0。单位为 s。
	* @param [in] method：力控采用的控制的方式，0是PD控制，1是阻抗控制。用户忽略该参数时，默认为0。
	* @param [in] distance：开启力控开始，从当前位姿需要运动的位置或角度，该位置或者角度依据力控设置中力或者力矩参数的最大值来判断，默认为0.0。
	* @note: 执行该指令需要上电
	*/
	void set_force_mode_param(int16_t frame, const std::array<bool, 6>& selector, const std::array<double, 6>& wrench,
			const std::array<double, 6>& limit, int32_t source, uint32_t time = 0, int16_t method = 0, double distance = 0.0,
			int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置力控参数
	* @param [in] param 力控参数
	*/
	void set_force_mode_param(const ForceModeParam& param, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取力控参数
	* @return 力控参数（见 set_force_mode_param）
	*/
	ForceModeParam get_force_mode_param(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设定力控/力位混合模式
	* @param [in] mode 进入力位混合模式(2), 进入力控模式(1), 退出模式(0)
	*/
	void set_force_mode(uint8_t mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 进入/退出零力拖动模式(免驱模式)
	* @param [in] on_off 进入模式(true), 退出模式(false)
	*/
	void set_free_drive_mode(bool on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人的操作模式
	* @param [in] mode 操作模式: 无效模式(Invalid)、自动模式(Auto)、手动模式(Manual)、手动高速模式(Manual2，暂不支持)
	* @note 只有当 IDN 1001.3 值为 0 时，该指令才可使用，且此时只能设定 Auto 或 Manual
	*/
    void set_operate_mode(OperateMode mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取机器人的操作模式
	* @return 操作模式（见 set_operate_mode）
	*/
    OperateMode get_operate_mode(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 获取绑定机器人 ID 号，若绑定，则与机器人 ID 相同，若未绑定，ID 号为0
	* @return 绑定机器人 ID 号
	*/
    int get_attached_id(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 绑定机器人，运动及相关指令执行前需要先绑定，否则会触发异常。
	*        使用 SDK 建立连接时，自动执行该指令进行绑定，可忽略。与 Detach 配合使用。
	*/
    void attach(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 解除机器人绑定
	*/
    void detach(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 锁定/释放 指定轴
     * @param axis 轴号, 0 表示所有轴
     * @param state 1 松闸，0 抱闸
     * @note: 需要手动模式, 需要控制权限为最高权限 0
     * 			注意: 六轴机器人松闸有一定的危险性, 请在操作前确认已经将机器人扶稳
     */
	void set_axis_brake(int axis = 0, int state = 1, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取机器人轴的抱闸状态
     * @return 抱闸状态列表
     */
	std::vector<int> get_axis_brake(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 机器人轴校零
     * @param axis 轴号
     * @param value 编码器数
     */
	void set_axis_calib(int axis, int value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 获取机器人轴的编码器数
     * @param axis 轴号
     * @return 轴的编码器数
     */
	 int get_axis_calib(int axis, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 终止当前机器人运动
	*/
	void abort(int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 以直线方式运动到目标点
	* @param [in] pos 点位，Location/LocationJ 数据类型
	*/
	void move_l(const Location& pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
    void move_l(const LocationJ& pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 以点到点方式运动到目标点
	* @param [in] pos 点位，Location/LocationJ 数据类型
	*/
    void move_j(const Location& pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
    void move_j(const LocationJ& pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 圆弧运动。以机器人当前位置作为起点，参数中第一个点位是经过点，第二个点位是终点，三点完成圆弧运动
	* @param [in] pos1 圆弧的经过点，Location/LocationJ 数据类型
	* @param [in] pos2 圆弧的终点，Location/LocationJ 数据类型
	* @note 三个点不能在同一条直线上
	*/
    void move_arc(const Location& pos1, const Location& pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
    void move_arc(const LocationJ& pos1, const LocationJ& pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 圆运动。以机器人当前位置作为起点，参数中第一个经过点，第二个经过点，三点完成一个圆的运动
	* @param [in] pos1 圆的第一经过点，Location/LocationJ 数据类型
	* @param [in] pos2 圆的第二经过点，Location/LocationJ 数据类型
	* @note 三个点不能在同一条直线上
	*/
    void move_circle(const Location& pos1, const Location& pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
    void move_circle(const LocationJ& pos1, const LocationJ& pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 关节运动。单一关节旋转相对角度
	* @param [in] axis 轴的索引号，从1开始，范围由机型决定
	* @param [in] angle 运动到相对的角度，单位 deg
	*/
    void move_axis(int axis, double angle, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief Jog 运动。机器人Jog运动按照 X, Y, Z, Yaw, Pitch, Roll 6个笛卡尔方向和 J1,J2,J3... 全部轴方向的方式运动。
	*        在 SetJogMode 中设置对应的机器人运动模式，SetJogDistance 设置点动的距离。
	*        若设定 jogTimeout，Jog 运动达到 jogTimeout 时间自动执行 MoveStopJog，终止当前 Jog 运动，
	*        这个超时时间是以每次 axis 或 jogSpeed变化后开始计时.
	* @param [in] jogDirection Jog 运动方式，以 X, Y, Z, Yaw, Pitch, Roll, J1,J2,J3,J4,J5,J6 字符串作为参数
	* @param [in] jogSpeed Jog 运动的速度和方向，正值为正方向，负值为负方向
	* @param [in] jogTimeout
	*/
    void move_along(const std::string& jogDirection, double jogSpeed, int jogTimeout = 0, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 等待当前运动完全到位。该指令会阻塞其后面的所有运动和非运动指令。
	*/
    void move_wait_for_eom();

	/**
	* @brief 终止 Jog 运动
	*/
    void move_stop_jog(int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 以当前位置为参考点，点到点运动到指定方向的偏移位置。
     * @param x [in] 偏移的 X 值
     * @param y [in] 偏移的 Y 值
     * @param z [in] 偏移的 Z 值
     * @param yaw [in] 绕 Yaw 轴的旋转偏移量，默认为 0
     * @param pitch [in] 绕 Pitch 轴的旋转偏移量（在 yaw 的偏移后的基础上），默认为 0
     * @param roll [in] 绕 Roll 轴的旋转偏移量（在 pitch 的偏移后的基础上），默认为 0
     */
	void move_l_offset_jm(double x, double y, double z, double yaw = 0, double pitch = 0, double roll = 0,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 先点到点运动到指定位置（movePos），再以此位置为参考点，点到点运动到指定方向的偏移位置。
     * @param x [in] 偏移的 X 值
     * @param y [in] 偏移的 Y 值
     * @param z [in] 偏移的 Z 值
     * @param yaw [in] 绕 Yaw 轴的旋转偏移量
     * @param pitch [in] 绕 Pitch 轴的旋转偏移量（在 yaw 的偏移后的基础上）
     * @param roll [in] 绕 Roll 轴的旋转偏移量（在 pitch 的偏移后的基础上）
     * @param movePos [in] Location/LocationJ 数据类型
     */
	void move_l_offset_jm(double x, double y, double z, double yaw, double pitch, double roll, const Location& movePos,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	void move_l_offset_jm(double x, double y, double z, double yaw, double pitch, double roll, const LocationJ& movePos,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 以当前位置为参考点，直线运动到指定方向的偏移位置。
     * @param x [in] 偏移的 X 值
     * @param y [in] 偏移的 Y 值
     * @param z [in] 偏移的 Z 值
     * @param yaw [in] 绕 Yaw 轴的旋转偏移量，默认为 0
     * @param pitch [in] 绕 Pitch 轴的旋转偏移量（在 yaw 的偏移后的基础上），默认为 0
     * @param roll [in] 绕 Roll 轴的旋转偏移量（在 pitch 的偏移后的基础上），默认为 0
     */
	void move_l_offset(double x, double y, double z, double yaw = 0, double pitch = 0, double roll = 0,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 先直线运动到指定位置（movePos），再以此位置为参考点，直线运动到指定方向的偏移位置。
     * @param x [in] 偏移的 X 值
     * @param y [in] 偏移的 Y 值
     * @param z [in] 偏移的 Z 值
     * @param yaw [in] 绕 Yaw 轴的旋转偏移量
     * @param pitch [in] 绕 Pitch 轴的旋转偏移量（在 yaw 的偏移后的基础上）
     * @param roll [in] 绕 Roll 轴的旋转偏移量（在 pitch 的偏移后的基础上）
     * @param movePos [in] Location/LocationJ 数据类型
     */
	void move_l_offset(double x, double y, double z, double yaw, double pitch, double roll, const Location& movePos,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	void move_l_offset(double x, double y, double z, double yaw, double pitch, double roll, const LocationJ& movePos,
			int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    /**
     * @brief 运动触发器
     * @param type 触发器的类型（详见 TriggerType 枚举）
     * @param refPoint 触发条件的参考位置（详见 TriggerRefPoint 枚举）
     * @param condition 根据 type 类型，其意义不同，具体为：
	 * 					TriggerType::TimePercent 表示时间的百分比，单位是 %
	 * 					TriggerType::TimeMS 表示时间，单位为 ms
	 * 					TriggerType::DistancePercent 表示距离百分比，单位是 %
	 * 					TriggerType::DistanceMM 表示距离，单位是 mm
	 * @param outType 触发方式（详见 TriggerOutType 枚举）
     * @param index 根据 outType 方式，其意义不同，具体为：
	 *  				TriggerOutType::IO 表示 I/O 索引，不支持强制 I/O, DOUT：2xxxx, HDOUT：4xxxx, SIO：5xxxx
	 * 					TriggerOutType::GBool 表示全局布尔数组索引，索引范围：1-256
	 * 					TriggerOutType::GInt 表示全局整型数组索引，索引范围：1-256
     * @param value 根据 outType 方式，其意义不同，具体为：
	 *   				TriggerOutType::IO 表示 I/O 触发信号的值 0(OFF) 或 1(ON)
	 * 					TriggerOutType::GBool 表示全局布尔数组的值 0(OFF) 或 1(ON)
	 * 					TriggerOutType::GInt 表示全局整型数组的值
     * @param num 触发条件作用于组合运动（如 move_jump），指出当前触发条件作于哪一段运动，可选项, 默认为1
	 * @param delayTime 延迟触发时间，单位毫秒。当满足触发条件时，会延迟指定时间再触发IO。
	 * 					备注：值大于零生效，当延迟时间大于指令运行时间时，会在指令终点触发，可选项, 默认为0
     */
	void move_trigger(TriggerType type, TriggerRefPoint refPoint, double condition, TriggerOutType outType, int index, int value, int num = 1, double delayTime = 0,
			int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);
	void move_trigger(const Trigger& trigger, 
			int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 门型运动，机器人运动一个门型轨迹，先运动到当前位置的Z轴指定高度，再移动到目标点相同Z轴高度，最后移动到目标点。
	* @param point [in] Location/LocationJ 数据类型
	* @param height [in] 目标偏移相对Z轴零点高度
	* @param trigger1 [in] 对应Jump的第一段运动,可选项，Trigger队列（最多4个Trigger作用第一段运动）
	* @param trigger2 [in] 对应Jump的第二段运动,可选项，Trigger队列（最多4个Trigger作用第二段运动）
	* @param trigger3 [in] 对应Jump的第三段运动,可选项，Trigger队列（最多4个Trigger作用第三段运动）
	*/
	void move_jump(const Location& point, double height, std::vector<Trigger>* trigger1 = nullptr,
														std::vector<Trigger>* trigger2 = nullptr,
														std::vector<Trigger>* trigger3 = nullptr);
	void move_jump(const LocationJ& point, double height, std::vector<Trigger>* trigger1 = nullptr,
														 std::vector<Trigger>* trigger2 = nullptr,
														 std::vector<Trigger>* trigger3 = nullptr);

	/**
	 * @brief 获取机器人运动是否为连续模式, 连续模式为1时，机器人运动到关节限位时，会转大角到目标点位；连续模式为0时，则触发异常
	 * @return 机器人运动的连续模式
	 */
	int get_move_continue_type(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	 * @brief 设置机器人运动的连续模式。连续模式为1时，机器人运动到关节限位时，会转大角到目标点位；连续模式为0时，则触发异常
	 * @param type 0:表示不连续模式, 1:表示连续模式
	 */
	void set_move_continue_type(int type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 是否进入 EMI 模式。 isEnable 设置为 1 表示进入 EMI 模式。isEnable 设置为 0 表示退出 EMI 模式。
	* @param [in] isEnable 是否进入 EMI 模式
	* @note: 进入 EMI 模式之后，无法执行 move_j 和 move_l 指令，需要退出 EMI 模式之后才可以执行。
	*/ 
    void emi_enable(bool isEnable, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 是否开启 EMI Buffer。 isEnable 设置为 1 表示开启 EMI Buffer。isEnable 设置为 0 表示关闭 EMI Buffer。
	* @param [in] isEnable 是否开启 EMI Buffer
	* @note: 开启 EMI 模式之后，才可以往 EMI Buffer 中下发数据。
	*/ 
    void emi_enable_buffer(bool isEnable, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 用以设置 EMI 的一些执行参数。
	* @param [in] scenes：表示 EMI 的使用场景。 0 表示非实时离线； 1 表示非实时在线。
	* @param [in] period：对于位置类型的数据来说就是点位之间的时间间隔。对于速度类型的时间来说的话，就是该点位的执行时间。单位 s。
	* @param [in] repeat：表示在非实时离线场景下，位置轨迹的重复执行次数。但是需要保证轨迹的起点和终点一致才可以循环执行离线轨迹。
	* @param [in] check_receive_timeout：在非实时在线情况下，表示是否要对数据接收进行超时检测。当该参数设置为 1 时，如果连续三个接收数据的时间间隔大于 period 那么 EMI 数据接收超时的错误。
	* @note: 开启 EMI Buffer 之后，无法设置参数。
	*/ 
    void emi_set_parameter(uint8_t scenes, float period, int16_t repeat, uint8_t check_receive_timeout, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 开始执行 EMI 轨迹。
	*/
    void emi_run(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 停止执行 EMI 轨迹。
	*/
    void emi_stop(int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 该指令有 EMIEnable、EMISetParameter、EMIEnableBuffer、EMIRun 指令组合而成。主要用于进入EMI模式、设置EMI参数，执行EMIRun 指令。用于 EMI NoBuffer 形式，只有非实时在线模式。
	* @param [in] ctrl_word：控制字，用于实现不同控制功能。使用 EMI NoBuffer 模式的时候，需要该参数设置为2048。
	* @param [in] scenes：表示 EMI 的使用场景。 0 表示非实时离线； 1 表示非实时在线。使用 EMI NoBuffer 模式的时候，需要该参数设置为1。
	* @param [in] period：对于位置类型的数据来说就是点位之间的时间间隔。对于速度类型的时间来说的话，就是该点位的执行时间。单位 s。
	* @param [in] repeat：表示在非实时离线场景下，位置轨迹的重复执行次数。但是需要保证轨迹的起点和终点一致才可以循环执行离线轨迹。
	* @param [in] check_receive_timeout：在非实时在线情况下，表示是否要对数据接收进行超时检测。当该参数设置为 1 时，如果连续三个接收数据的时间间隔大于 period 那么 EMI 数据接收超时的错误。
	              在EMI NoBuffer 模式下，该参数没有使用。
	*/
    void emi_start(uint32_t ctrl_word, uint8_t scenes, float period, int16_t repeat, uint8_t check_receive_timeout = 0, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 该指令有 emi_stop、emi_enable_buffer、emi_enable 指令组合而成。主要用以停止执行EMI轨迹、关闭 EMI Buffer，并最终退出 EMI模式。用于 EMI NoBuffer 形式，只有非实时在线模式。
	*/
    void emi_end(int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	/**
	* @brief 设置机器人关节位置伺服控制指令参数。主要用于 EMI Buffer 形式的数据发送。
	* @param [in] data_type：用来表示 data 的数据类型。 0 表示笛卡尔位姿；1 表示关节位置；3 表示笛卡尔速度；4 表示关节速度。
	* @param [in] data： 根据 data_type 中的含义确定。data 中多余的元素用以后续扩展外部轴进行预留设置。
	* @param [in] acc_data： 加速度参数。仅仅针对速度类型的数据使用。 第一个表示旋转加速度，第二个表示平移加速度。
	* @param [in] time：对于位置类型的数据来说的话表示到达该点的时间。对于速度类型的时间来说的话，就是该点位的执行时间。
	                    如果 EMISetParameter 中的 period 设置不为 0，但是该参数设置为 0。
						对于位置类型数据而言的话，那么该参数就自动填充为 period * N（N为当前接收到的点位个数）。
						对于速度类型数据而言的话，那么该参数就自动填充为 period 。
	* @param [in] do_index： 当前未使用该参数。
	* @param [in] do_value：当前未使用该参数。
	* @param [in] do_time_percent：当前未使用该参数。
	* @param [in] vel_data：当前未使用该参数。
	* @param [in] force_data：当前未使用该参数。
	*/
    void emi_set_data(uint8_t data_type,
    		const std::array<double, 12>& data,
			const std::array<double, 4>& acc_data,
			double time,
    		const std::array<uint16_t, 16>& do_index,
			uint16_t do_value,
			const std::array<float, 16>& do_time_percent,
			const std::array<double, 12>& vel_data,
			const std::array<double, 12>& force_data);

	/**
	* @brief 设置机器人关节位置伺服控制指令参数。用于 EMI NoBuffer 形式，只有非实时在线模式。
	* @param [in] q： 关节角度 + 外部轴关节角度。单位是 mm 和 deg。
	* @param [in] a： 当前没有使用。
	* @param [in] v： 当前没有使用。
	* @param [in] t：指令执行时间。假设用户每次调用 ServoJ下发的时间间隔为 dt。那么实际ServoJ指令执行的时间为 dt 和 t 中的最小值。
	            也就是在说在执行ServoJ 指令的时候，如果接收到新的ServoJ指令的话，那么就会立即去执行新的ServoJ指令。
				因此用户在使用该伺服指令的时候，最好保证下发该指令的时间间隔 dt 和 t 基本保持一致。
	* @param [in] lookahead_time： 前瞻时间，该参数设置的越小，响应越快。默认值为 0.03。最小值为 0.01， 最大值为 1.0。
	* @param [in] gain：增益参数，该参数设置的越大，响应越快，但是同时也会引入一定的超调。默认值为 300。最小值为10， 最大值为 1000。
	*/
    void servo_j(const std::array<double, 12>& q, double a, double v, double t, double lookahead_time, double gain);

	/**
	* @brief 设置机器人笛卡尔位姿伺服控制指令参数。用于 EMI NoBuffer 形式，只有非实时在线模式。
	* @param [in] pose： 笛卡尔位姿 + 外部轴关节角度。单位是 mm 和 deg。
	* @param [in] a： 当前没有使用。
	* @param [in] v： 当前没有使用。
	* @param [in] t：指令执行时间。假设用户每次调用 ServoL下发的时间间隔为 dt。那么实际ServoL指令执行的时间为 dt 和 t 中的最小值。
	            也就是在说在执行ServoL 指令的时候，如果接收到新的ServoL指令的话，那么就会立即去执行新的ServoL指令。
				因此用户在使用该伺服指令的时候，最好保证下发该指令的时间间隔 dt 和 t 基本保持一致。
	* @param [in] lookahead_time： 前瞻时间，该参数设置的越小，响应越快。默认值为 0.03。最小值为 0.01， 最大值为 1.0。
	* @param [in] gain：增益参数，该参数设置的越大，响应越快，但是同时也会引入一定的超调。默认值为 300。最小值为10， 最大值为 1000。			
	*/
    void servo_l(const std::array<double, 12>& pose, double a, double v, double t, double lookahead_time, double gain);

	/**
	* @brief 设置机器人关节速度伺服控制指令参数。用于 EMI NoBuffer 形式，只有非实时在线模式。
	* @param [in] c_vel： 关节速度 + 外部轴关节速度，单位是 mm/s 和 deg/s
	* @param [in] rotation_acc： 旋转加速度，用以控制旋转关节的加速性能。
	* @param [in] trans_acc： 平移加速度，用以控制平移关节的加速性能。
	* @param [in] t：指令执行时关节间。假设用户每次调用 SpeedJ 下发的时间间隔为 dt。那么实际SpeedJ指令执行的时间为 dt 和 t 中的最小值。
	            也就是在说在执行SpeedJ 指令的时候，如果接收到新的SpeedJ指令的话，那么就会立即去执行新的SpeedJ指令。
				因此用户在使用该伺服指令的时候，最好保证下发该指令的时间间隔 dt 和 t 基本保持一致。
	*/
    void speed_j(const std::array<double, 12>& q_vel, double rotation_acc, double trans_acc, double t);

	/**
	* @brief 设置机器人笛卡尔速度伺服控制指令参数。用于 EMI NoBuffer 形式，只有非实时在线模式。
	* @param [in] c_vel： 笛卡尔速度 + 外部轴关节速度。X/Y/Z/YAW/PITCH/ROLL(XYZ) 6个方向的目标速度，单位是 mm/s 和 deg/s
	* @param [in] rotation_acc： 旋转加速度，用以控制旋转方向的加速性能。
	* @param [in] trans_acc： 平移加速度，用以控制旋转方向的加速性能。
	* @param [in] t：指令执行时间。假设用户每次调用 SpeedL下发的时间间隔为 dt。那么实际SpeedL指令执行的时间为 dt 和 t 中的最小值。
	            也就是在说在执行SpeedL 指令的时候，如果接收到新的SpeedL指令的话，那么就会立即去执行新的SpeedL指令。
				因此用户在使用该伺服指令的时候，最好保证下发该指令的时间间隔 dt 和 t 基本保持一致。
	*/
    void speed_l(const std::array<double, 12>& c_vel, double rotation_acc, double trans_acc, double t);

	/**
	* @brief 设置获取机器人实时数据（状态）反馈的回调函数
	*        刷新频率默认 125Hz，通过 IDN 151.63 进行设置
	* @param [in] callback 回调函数
	*/
    void set_emi_feedback_callback(EMIFeedbackCallback callback);
    
	/**
	* @brief 多机器人临时指令
	* @param [in] cmd 指令代码
	* @param [in] ip IP地址
	*/
    void emg_cmd(uint8_t cmd, const std::string& ip = "", int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

private:
    explicit Robot(uint8_t robotId, Controller& controller);
    Robot(const Robot&) = delete;
    Robot& operator=(const Robot&) = delete;

    uint8_t m_robotId;
    Controller& m_controller;

    friend class Controller;
};
