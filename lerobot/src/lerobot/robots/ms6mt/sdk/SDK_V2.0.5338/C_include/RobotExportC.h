/**
 * @brief Robot类的C语言导出接口
 */
#pragma once
#include "ExportMacros.h"
#include "RobotTypesExportC.h"

#ifdef __cplusplus
extern "C"
{
#endif

	// 获取机器人所在 Controller 的 ID 号
	ROBOT_SDK_API int robot_get_controller_id(void* robot, int* result);

	// 基本信息获取方法
	ROBOT_SDK_API int robot_get_id(void* robot, uint8_t* result);
	ROBOT_SDK_API int robot_get_axis_number(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 状态获取
	ROBOT_SDK_API int robot_get_state(void* robot, int** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_cartesian_pos(void* robot, Location_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_joint_pos(void* robot, LocationJ_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 设置与获取方法
	ROBOT_SDK_API int robot_set_speed(void* robot, double speed, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_speed(void* robot, double* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	ROBOT_SDK_API int robot_set_tool(void* robot, const Tool_C* tool, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_tool_index(void* robot, int toolIndex, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_tool(void* robot, Tool_C* result, int* index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	ROBOT_SDK_API int robot_set_userframe(void* robot, const UserFrame_C* user, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_userframe_index(void* robot, int userIndex, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_userframe(void* robot, UserFrame_C* result, int* index, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	ROBOT_SDK_API int robot_set_profile(void* robot, const Profile_C* profile, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_profile(void* robot, Profile_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	ROBOT_SDK_API int robot_set_frame_type(void* robot, int mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_frame_type(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// Jog模式控制
	ROBOT_SDK_API int robot_set_jog_mode(void* robot, int mode, bool on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_jog_mode(void* robot, int** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_jog_distance(void* robot, double value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_jog_distance(void* robot, double* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 负载参数设置
	ROBOT_SDK_API int robot_set_payload_data(void* robot, int payloadIndex, double M,
		double x, double y, double z, double Ixx, double Iyy, double Izz,
		double Ixy, double Iyz, double Izx, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_payload_data(void* robot, int payloadIndex, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_payload(void* robot, int payloadIndex, double M,
		double x, double y, double z, double Ixx, double Iyy, double Izz,
		double Ixy, double Iyz, double Izx, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_payload(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 限制和编码器信息
	ROBOT_SDK_API int robot_get_limit(void* robot, int axis, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_encoder(void* robot, int axis, int type, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 目标位置获取
	ROBOT_SDK_API int robot_get_target_locationj(void* robot, LocationJ_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_target_location(void* robot, Location_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 速度、力矩、温度、电流等状态获取
	ROBOT_SDK_API int robot_get_joint_speed(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_cartesian_speed(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_target_joint_speed(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_target_cartesian_speed(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_joint_torque(void* robot, int axis, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_joint_temperature(void* robot, int axis, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_joint_current(void* robot, int axis, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_joint_acceleration(void* robot, int axis, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_cartesian_force(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 模式获取
	ROBOT_SDK_API int robot_get_mode(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 坐标转换
	ROBOT_SDK_API int robot_to_cartesian(void* robot, const LocationJ_C* pos, Location_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_to_joint(void* robot, const Location_C* pos, LocationJ_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 报警处理
	ROBOT_SDK_API int robot_clear_battery_alarm(void* robot, int axis, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 安装姿态设置
	ROBOT_SDK_API int robot_set_mount_pos(void* robot, double x, double y, double z,
		double Rx, double Ry, double Rz, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_mount_pos(void* robot, double** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 碰撞保护
	ROBOT_SDK_API int robot_set_collision_protection(void* robot, int on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_collision_protection(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_collision_sensitivity(void* robot, int sensitivity, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_collision_sensitivity(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 力控相关
	ROBOT_SDK_API int robot_set_force_mode_param(void* robot, const ForceModeParam_C* param, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_force_mode_param(void* robot, ForceModeParam_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_force_mode(void* robot, unsigned char mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_free_drive_mode(void* robot, int on_off, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 操作模式设置
	ROBOT_SDK_API int robot_set_operate_mode(void* robot, OperateMode_C mode, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_operate_mode(void* robot, OperateMode_C* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 绑定和分离
	ROBOT_SDK_API int robot_attach(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_detach(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_attached_id(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 机器人松抱闸
	ROBOT_SDK_API int robot_set_axis_brake(void* robot, int axis, int state, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_axis_brake(void* robot, int** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 轴标定
	ROBOT_SDK_API int robot_set_axis_calib(void* robot, int axis, int value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_axis_calib(void* robot, int axis, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 运动控制
	ROBOT_SDK_API int robot_abort(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_movel_location(void* robot, const Location_C* pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_movel_locationj(void* robot, const LocationJ_C* pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_movej_location(void* robot, const Location_C* pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_movej_locationj(void* robot, const LocationJ_C* pos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_arc_location(void* robot, const Location_C* pos1, const Location_C* pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_arc_locationj(void* robot, const LocationJ_C* pos1, const LocationJ_C* pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_circle_location(void* robot, const Location_C* pos1, const Location_C* pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_circle_locationj(void* robot, const LocationJ_C* pos1, const LocationJ_C* pos2, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_axis(void* robot, int axis, double angle, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_along(void* robot, const char* jogDirection, double jogSpeed, int jogTimeout, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_stop_jog(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_wait_for_eom(void* robot);
	ROBOT_SDK_API int robot_move_l_offset_jm(void* robot, double x, double y, double z, double yaw = 0, double pitch = 0, double roll = 0, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_l_offset_jm_location(void* robot, double x, double y, double z, double yaw, double pitch, double roll, const Location_C* movePos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_l_offset_jm_locationj(void* robot, double x, double y, double z, double yaw, double pitch, double roll, const LocationJ_C* movePos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_l_offset(void* robot, double x, double y, double z, double yaw = 0, double pitch = 0, double roll = 0, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_l_offset_location(void* robot, double x, double y, double z, double yaw, double pitch, double roll, const Location_C* movePos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_l_offset_locationj(void* robot, double x, double y, double z, double yaw, double pitch, double roll, const LocationJ_C* movePos, int timeout = MACRO_MOVE_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_move_trigger(void* robot, TriggerType_C type, TriggerRefPoint_C refPoint, double condition, TriggerOutType_C outType, int index, int value, int num, double delayTime, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_get_move_continue_type(void* robot, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_set_move_continue_type(void* robot, int type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// EMI相关函数
	ROBOT_SDK_API int robot_emi_enable(void* robot, int isEnable, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_enable_buffer(void* robot, int isEnable, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_set_parameter(void* robot, unsigned char scenes, float period,
		short repeat, unsigned char check_receive_timeout, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_run(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_stop(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_start(void* robot, unsigned int ctrl_word, unsigned char scenes,
		float period, short repeat, unsigned char check_receive_timeout, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_end(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int robot_emi_set_data(void* robot, unsigned char data_type, const double* data,
		const double* acc_data, double time, const unsigned short* do_index,
		unsigned short do_value, const float* do_time_percent, const double* vel_data,
		const double* force_data);
	// 伺服控制相关
	ROBOT_SDK_API int robot_servo_j(void* robot, const double* q, double a, double v,
		double t, double lookahead_time, double gain);
	ROBOT_SDK_API int robot_servo_l(void* robot, const double* pose, double a, double v,
		double t, double lookahead_time, double gain);
	ROBOT_SDK_API int robot_speed_j(void* robot, const double* q_vel, double rotation_acc,
		double trans_acc, double t);
	ROBOT_SDK_API int robot_speed_l(void* robot, const double* c_vel, double rotation_acc,
		double trans_acc, double t);

	
	ROBOT_SDK_API int robot_set_emi_feedback_callback(void* robot, EMIFeedbackCallback_C callback);

    // 回零相关函数
    ROBOT_SDK_API int robot_set_home(void* robot, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

    // 门型运动相关函数
    ROBOT_SDK_API int robot_move_jump_location(void* robot, const Location_C* point, double height);
    ROBOT_SDK_API int robot_move_jump_locationj(void* robot, const LocationJ_C* point, double height);

    // 多机器人控制相关函数
    ROBOT_SDK_API int robot_emg_cmd(void* robot, uint8_t cmd, const char* ip, 
                                     int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

#ifdef __cplusplus
}
#endif
