/**
 * @brief 导出 C 语言接口
 */
#pragma once
#include "RobotTypesExportC.h"

#ifdef __cplusplus
extern "C"
{
#endif

	// Logger 日志接口
	ROBOT_SDK_API void logger_log(int controller_id, int level, const char* file, int line, const char* func, const char* message);
	
	// 控制器实例管理
	ROBOT_SDK_API int controller_create(void* controller, bool auto_init = true);
	ROBOT_SDK_API int controller_destroy(void* controller);

	// 基本方法导出
	ROBOT_SDK_API int controller_connect(void* controller, const char* ip, int port = 2094);
	ROBOT_SDK_API int controller_disconnect(void* controller);
	ROBOT_SDK_API int controller_is_connected(void* controller, bool* result);
	ROBOT_SDK_API int controller_get_id(void* controller, int* result);
	ROBOT_SDK_API int controller_get_sdk_version(void* controller, char** result);
	ROBOT_SDK_API int controller_get_version(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 机器人管理
	ROBOT_SDK_API int controller_add_robot(void* controller, int robotId, void* robotPtr = nullptr);
	ROBOT_SDK_API int controller_get_robot(void* controller, int robotId, void* robotPtr);
	ROBOT_SDK_API int controller_reset_robots(void* controller);
	ROBOT_SDK_API int controller_move_robots(void* controller, const IPCCommandPacket_C* command);

	// 单位设置
	ROBOT_SDK_API int controller_set_data_unit(void* controller, int isDegressMillimeter);

	// 登录和权限
	ROBOT_SDK_API int controller_login(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_logout(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 控制功能
	ROBOT_SDK_API int controller_set_power_enable(void* controller, bool on_off, int robotId, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_set_do(void* controller, int index, bool value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_get_dio(void* controller, int index, bool* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_set_ao(void* controller, int index, double value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_get_aio(void* controller, int index, double* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 状态和命令
	ROBOT_SDK_API int controller_get_status(void* controller, int** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_set_thread_command(void* controller, int cmd, const char* name, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_get_thread_state(void* controller, const char* name, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_get_activated_project_status(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 开启状态主动上报功能
	ROBOT_SDK_API int controller_set_hidden_on(void* controller, int type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 关闭状态主动上报功能
	ROBOT_SDK_API int controller_set_hidden_off(void* controller, int type, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// 设置状态主动上报周期
	ROBOT_SDK_API int controller_set_hidden_period(void* controller, int period, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// C语言 Hidden 回调函数类型定义
	typedef void (*HiddenCallback_C)(int type, int robotId, const char** values, int valuesCount);
	// HiddenCallback设置函数
	ROBOT_SDK_API int controller_set_hidden_callback(void* controller, HiddenCallback_C callback);

	// 日志设置
	ROBOT_SDK_API int controller_set_logger_level(void* controller, int level);
	ROBOT_SDK_API int controller_set_logger_file_size(void* controller, std::size_t size);
	ROBOT_SDK_API int controller_set_logger_file_path(void* controller, const char* path);

	// IDN读写
	ROBOT_SDK_API int controller_idn_read(void* controller, const char* module, const char* index, const char* value, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	ROBOT_SDK_API int controller_idn_write(void* controller, const char* module, const char* index, const char* value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);

	// QRLCallback设置函数
	ROBOT_SDK_API int controller_set_qrl_callback(void* controller, QRLCallback_C callback);

	// 获取指令异步执行结果回调函数设置函数
	ROBOT_SDK_API int controller_set_async_command_callback(void* controller, AsyncCommandCallback_C callback);

	// 设置宏指令回调函数
	ROBOT_SDK_API int controller_set_macro_callback(void* controller, MacroCallback_C callback);

	// 向控制器发送宏指令
	ROBOT_SDK_API int controller_send_macro_command(void* controller, const char* cmd, char** result, int timeout_ms = MACRO_MOVE_CMD_TIMEOUT);

	// 获取机器人数量
	ROBOT_SDK_API int controller_get_robot_number(void* controller, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器人的 CPU 使用率
	ROBOT_SDK_API int controller_get_cpu(void* controller, double* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器人内存使用百分比
	ROBOT_SDK_API int controller_get_memory(void* controller, double* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器人的 MAC 地址
	ROBOT_SDK_API int controller_get_mac(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 返回 Login 的次数（次数大于1表示已经有上位机登录过 Pallas 控制器）
	ROBOT_SDK_API int controller_get_login_count(void* controller, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器人的运行时间 (毫秒)
	ROBOT_SDK_API int controller_get_monitor_time(void* controller, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器人的产品标识
	ROBOT_SDK_API int controller_get_product_identity(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器的时间, 格式为 "yyyy-MM-dd HH:mm:ss.SSS"
	ROBOT_SDK_API int controller_get_time(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 设置机器的时间
	ROBOT_SDK_API int controller_set_time(void* controller, const char* time, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 清空变量
	ROBOT_SDK_API int controller_clear_variables(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取机器r的 IP 地址，广播地址，子网掩码，网关
	ROBOT_SDK_API int controller_get_ip(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 清空机器人指令缓存，包括阻塞指令和非阻塞指令
	ROBOT_SDK_API int controller_flush_buffer(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 设置加载的项目
	ROBOT_SDK_API int controller_set_load_project(void* controller, const char* solutionName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取加载的项目
	ROBOT_SDK_API int controller_get_load_project(void* controller, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 编译加载的项目
	ROBOT_SDK_API int controller_compile_load_project(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 清除报警
	ROBOT_SDK_API int controller_clear_alarm(void* controller, int robotIndex, int axisIndex, int errorType, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取 SD 卡数量
	ROBOT_SDK_API int controller_get_sd_number(void* controller, int* result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 格式化 SD 卡
	ROBOT_SDK_API int controller_sd_format(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 恢复 SD 卡
	ROBOT_SDK_API int controller_sd_repair(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 关闭机器人本体上的LED灯
	ROBOT_SDK_API int controller_close_led(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取升级标志 [加载标志、启动标志、升级标志、自动升级标志]
	ROBOT_SDK_API int controller_get_update_flag(void* controller, int** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 设置升级的启动标志
	ROBOT_SDK_API int controller_set_update_load_flag(void* controller, int flag, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 重启控制器
	ROBOT_SDK_API int controller_reboot(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取系统错误信息
	ROBOT_SDK_API int controller_check_error(void* controller, int level, int key, char*** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 添加断点
	ROBOT_SDK_API int controller_add_breakpoint(void* controller, const char* solutionName, const char* projectName, const char* fileName, int lineNumber, const char* condition = "", int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 删除断点
	ROBOT_SDK_API int controller_remove_breakpoint(void* controller, const char* solutionName, const char* projectName, const char* fileName, int lineNumber, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取断点列表
	ROBOT_SDK_API int controller_get_breakpoints(void* controller, char*** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 清空断点
	ROBOT_SDK_API int controller_clear_breakpoint(void* controller, const char* solutionName, const char* projectName, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 添加条件断点
	ROBOT_SDK_API int controller_add_condition_breakpoint(void* controller, const char* threadName, const char* condition, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 删除条件断点
	ROBOT_SDK_API int controller_remove_condition_breakpoint(void* controller, const char* threadName, const char* condition, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 清空条件断点
	ROBOT_SDK_API int controller_clear_condition_breakpoint(void* controller, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取条件断点列表
	ROBOT_SDK_API int controller_get_condition_breakpoint(void* controller, char*** result, int* result_count, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 设置变量的值, 可以是 local 或者 global 变量
	ROBOT_SDK_API int controller_set_variable(void* controller, const char* threadName, const char* variableName, const char* value, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取变量的值, 可以是 local 或者 global 变量
	ROBOT_SDK_API int controller_get_variable(void* controller, const char* threadName, const char* variableName, char** result, int timeout = MACRO_CMD_TIMEOUT, uint32_t handle = MACRO_CMD_HANDLE);
	// 添加线程属性
	ROBOT_SDK_API int controller_add_thread_property(void* controller, const char* threadName, ThreadProperty_C property, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);
	// 删除线程属性
	ROBOT_SDK_API int controller_remove_thread_property(void* controller, const char* threadName, ThreadProperty_C property, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);
	// 获取线程属性
	ROBOT_SDK_API int controller_get_thread_property(void* controller, const char* threadName, ThreadProperty_C* result, int timeout = 0, uint32_t handle = MACRO_CMD_HANDLE);

	// C语言 文件传输进度回调函数类型定义
	typedef void (*FileProgressCallback_C)(const char*, int);
	// FileProgressCallback设置函数
	ROBOT_SDK_API int controller_set_file_progress_callback(void* controller, FileProgressCallback_C callback);

	// 与机器人控制器的 TFTP 服务端建立连接
	ROBOT_SDK_API int controller_connect_tftp_server(void* controller, const char* serverIP, int serverPort);
	// 与机器人控制器的 TFTP 服务端断开连接
	ROBOT_SDK_API int controller_disconnect_tftp_server(void* controller);
	// 将机器人控制器的文件下载到本地
	ROBOT_SDK_API int controller_download_file(void* controller, const char* remoteFilename, const char* localFilename, uint16_t node_id, uint8_t core_id);
	// 将本地文件上传到机器人控制器
	ROBOT_SDK_API int controller_upload_file(void* controller, const char* localFilename, const char* remoteFilename, uint16_t node_id, uint8_t core_id);
	// 发送浏览请求，获取机器人控制器的文件列表
	ROBOT_SDK_API int controller_qsip_scan(void* controller, const char* target_ip, BrowseRespItem_C** result, int* result_count);
	ROBOT_SDK_API int controller_qsip_set_scan_interface(void* controller, const char* local_ip);
	// 获取机器人控制器网络信息
	ROBOT_SDK_API int controller_get_scan_item(void* controller, const char* target_ip, BrowseRespItem_C** result);
	// controller_scan 后调用，释放 BrowseRespItem_C 数组内存
	ROBOT_SDK_API int free_browse_result(BrowseRespItem_C* result, int count);
	// 文件系统相关操作
	ROBOT_SDK_API int controller_qsip_file_system_operate(void* controller, const BrowseRespItem_C* target, FileSystemCmd_C cmd, const char* param, uint16_t node_id, uint8_t core_id, char*** result_list, int* result_count);
	// 释放file system cmd返回的结果列表内存
	ROBOT_SDK_API int free_file_system_result(char** result_list, int result_count);
	// 铭牌相关操作
	ROBOT_SDK_API int controller_qsip_get_scan_extension_info(void* controller, const BrowseRespItem_C* target, uint8_t** nodeIds, char*** nodeNames, int* result_count);
	// 释放nameplate返回的结果内存
	ROBOT_SDK_API int free_nameplate_result(uint8_t* nodeIds, char** nodeNames, int result_count);
	// 只读数据读取
	ROBOT_SDK_API int controller_qsip_sercos_idn_read(void* controller, const BrowseRespItem_C* target, const char* sercosIDN, char** result);
	// 数据写入
	ROBOT_SDK_API int controller_qsip_sercos_idn_write(void* controller, const BrowseRespItem_C* target, const char* sercosIDN, const char* value);
	// 重置操作
	ROBOT_SDK_API int controller_qsip_reboot(void* controller, const BrowseRespItem_C* target, uint32_t timeout);
	// IP设置操作
	ROBOT_SDK_API int controller_qsip_set_ip(void* controller, const BrowseRespItem_C* target, const char* ip, const char* subnet, const char* gateway, bool persistent);
	// 释放支持服务结果的内存
	ROBOT_SDK_API int free_support_services_result(uint32_t* result);
	// IDN 读写
	ROBOT_SDK_API int controller_qsip_idn_read(void* controller, const BrowseRespItem_C* target, const char* module, const char* index, const char* value, char** result_string);
	ROBOT_SDK_API int controller_qsip_idn_write(void* controller, const BrowseRespItem_C* target, const char* module, const char* index, const char* value);
	// MTD 读写
	ROBOT_SDK_API int controller_qsip_mtd_read(void* controller, const BrowseRespItem_C* target, const char* addr, uint16_t length, char** result_string);
	ROBOT_SDK_API int controller_qsip_mtd_write(void* controller, const BrowseRespItem_C* target, const char* addr, uint16_t length, const char* value);
	ROBOT_SDK_API int controller_qsip_mtd_flush(void* controller, const BrowseRespItem_C* target);
	// 远程终端
	ROBOT_SDK_API int controller_qsip_terminal_open(void* controller, const BrowseRespItem_C* target, int* sessionId, int cols = 80, int rows = 24);
	ROBOT_SDK_API int controller_qsip_terminal_input(void* controller, const BrowseRespItem_C* target, int sessionId, const char* input_cmd);
	ROBOT_SDK_API int controller_qsip_terminal_output(void* controller, const BrowseRespItem_C* target, int sessionId, char** output_result);
	ROBOT_SDK_API int controller_qsip_terminal_close(void* controller, const BrowseRespItem_C* target, int sessionId);

	// QSIP 升级与复位操作
	// 获取当前使用的配置文件
	ROBOT_SDK_API int qsip_get_enabled_config(void* controller, int type, const BrowseRespItem_C* target, char** result_string);
	// 获取升级标志
	ROBOT_SDK_API int controller_qsip_get_update_flags(void* controller, const BrowseRespItem_C* target, int** result, int* result_count);

	// 复位升级标志。在一键式升级失败，需要复位的情况下使用
	ROBOT_SDK_API int controller_qsip_clear_update_flags(void* controller, const char* target_ip);
	// 自动一键式升级（阻塞，执行时间较长）
	ROBOT_SDK_API int controller_qsip_firmware_update(void* controller, const char* firmware_file, const char* target_ip, bool auto_merge);
	// 手动一键式升级（分步骤）
	ROBOT_SDK_API int controller_qsip_firmware_update_manual(void* controller, FirmwareUpdateStep_C step, const char* target_ip, const char* firmware_file, bool auto_merge);
	// 手动配置文件升级和操作（分步骤）
	ROBOT_SDK_API int controller_qsip_config_update_manual(void* controller, ConfigType_C type, ConfigUpdateStep_C step, const char* param, const char* target_ip, bool auto_merge);
	// 手动固化信息的烧录和操作（分步骤）
	ROBOT_SDK_API int controller_qsip_mtd_update_manual(void* controller, MTDUpdateStep_C step, const char* param, const char* target_ip);

	// I/O 相关操作
	ROBOT_SDK_API int controller_set_io_force(void* controller, int index, int force, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_io_force(void* controller, int index, int* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_io_pulse(void* controller, int index, int pulseTime, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_io_clear_force(void* controller, int index, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_reset_io(void* controller, int index, int timeout, uint32_t handle);

	// GInt 相关操作
	ROBOT_SDK_API int controller_set_gint(void* controller, int index, int value, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gint(void* controller, int index, int* result, int timeout, uint32_t handle);

	// GBool 相关操作
	ROBOT_SDK_API int controller_set_gbool(void* controller, int index, bool value, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gbool(void* controller, int index, bool* result, int timeout, uint32_t handle);

	// GString 相关操作
	ROBOT_SDK_API int controller_set_gstring(void* controller, int index, const char* value, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gstring(void* controller, int index, char** result, int* result_count, int timeout, uint32_t handle);

	// GDouble 相关操作
	ROBOT_SDK_API int controller_set_gdouble(void* controller, int index, double value, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gdouble(void* controller, int index, double* result, int timeout, uint32_t handle);

	// GLocation 相关操作
	ROBOT_SDK_API int controller_set_glocation(void* controller, int index, const Location_C* location, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_glocation(void* controller, int index, Location_C* result, int timeout, uint32_t handle);

	// GLocationJ 相关操作
	ROBOT_SDK_API int controller_set_glocationj(void* controller, int index, const LocationJ_C* locationJ, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_glocationj(void* controller, int index, LocationJ_C* result, int timeout, uint32_t handle);

	// GProfile 相关操作
	ROBOT_SDK_API int controller_set_gprofile(void* controller, int index, const Profile_C* profile, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gprofile(void* controller, int index, Profile_C* result, int timeout, uint32_t handle);

	// GTool 相关操作
	ROBOT_SDK_API int controller_set_gtool(void* controller, int index, const Tool_C* tool, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_gtool(void* controller, int index, Tool_C* result, int timeout, uint32_t handle);

	// GUserFrame 相关操作
	ROBOT_SDK_API int controller_set_guserframe(void* controller, int index, const UserFrame_C* userFrame, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_guserframe(void* controller, int index, UserFrame_C* result, int timeout, uint32_t handle);

	// 获取多个全局变量的值
	ROBOT_SDK_API int controller_get_global_variable(void* controller, int type, int start_index, int count, char*** result, int* result_count, int timeout, uint32_t handle);

	// 解决方案/项目/文件操作
	ROBOT_SDK_API int controller_create_solution(void* controller, const char* solution_name, const char* template_path);
	ROBOT_SDK_API int controller_delete_solution(void* controller, const char* solution_name);
	ROBOT_SDK_API int controller_rename_solution(void* controller, const char* old_name, const char* new_name);
	ROBOT_SDK_API int controller_set_main_project(void* controller, const char* solution_name, const char* project_name);
	ROBOT_SDK_API int controller_create_project(void* controller, const char* solution_name, const char* project_name, const char* template_path);
	ROBOT_SDK_API int controller_delete_project(void* controller, const char* solution_name, const char* project_name);
	ROBOT_SDK_API int controller_rename_project(void* controller, const char* solution_name, const char* old_name, const char* new_name);
	ROBOT_SDK_API int controller_set_main_file(void* controller, const char* solution_name, const char* project_name, const char* file_name);
	ROBOT_SDK_API int controller_create_qrl_file(void* controller, const char* solution_name, const char* project_name, const char* file_name);
	ROBOT_SDK_API int controller_delete_qrl_file(void* controller, const char* solution_name, const char* project_name, const char* file_name);
	ROBOT_SDK_API int controller_rename_qrl_file(void* controller, const char* solution_name, const char* project_name, const char* old_name, const char* new_name);
	ROBOT_SDK_API int controller_get_file_content(void* controller, const char* file_path, char** result);
	ROBOT_SDK_API int controller_save_file_content(void* controller, const char* file_path, const char* content);
	ROBOT_SDK_API int controller_get_qlv_file_content(void* controller, const char* file_path, QLVFile_C* result);
	ROBOT_SDK_API int controller_save_qlv_file_content(void* controller, const char* file_path, const QLVFile_C* content);
	ROBOT_SDK_API int controller_download_folder(void* controller, const char* folder_path, const char* local_path, uint16_t node_id, uint8_t core_id);
	ROBOT_SDK_API int controller_upload_folder(void* controller, const char* folder_path, const char* remote_path, uint16_t node_id, uint8_t core_id);

	// 内存释放函数
	ROBOT_SDK_API int free_string(char* str);
	ROBOT_SDK_API int free_int_array(int* array);
	// 布尔数组释放函数
	ROBOT_SDK_API int free_bool_array(bool* array);
	// 字符串数组释放函数
	ROBOT_SDK_API int free_string_array(char** array, int count);
	// 项目信息数组释放函数
	ROBOT_SDK_API int free_project_info(ProjectInfo_C* project_list, int project_count);
	// 解决方案信息数组释放函数
	ROBOT_SDK_API int free_solution_info(SolutionInfo_C* solution_list, int solution_count);
	// QLV 文件释放函数
	ROBOT_SDK_API int free_qlv_file(QLVFile_C* qlv_file);

	// 解决方案/项目操作
	ROBOT_SDK_API int controller_get_pallas_solution_list(void* controller, SolutionInfo_C** result, int* result_count);
	ROBOT_SDK_API int controller_get_pallas_solution(void* controller, const char* solution_path, bool* is_qblock, char** solution_name,
		char** main_project_name, ProjectInfo_C** project_list, int* project_count);
	ROBOT_SDK_API int controller_get_pallas_project(void* controller, const char* project_path, char** project_name,
		char** main_file, char*** qlv_files, int* qlv_files_count, char*** ql_files, int* ql_files_count);

	// Latch相关函数
	ROBOT_SDK_API int controller_get_latch_config_number(void* controller, int* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_latch_count(void* controller, int latchID, int* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_latch_config(void* controller, int latchID, LatchConfig_C* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_latch_id(void* controller, int target, int src, int triggerCfg, int* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_latch_config(void* controller, const LatchConfig_C* config, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_latch_flush(void* controller, int latchID, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_latch_delay_time(void* controller, int latchID, double delayTime, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_get_latch_result(void* controller, int latchID, int index, int mode, bool isDel, LatchResult_C* result, int timeout, uint32_t handle);

	// Zone相关函数
	ROBOT_SDK_API int controller_get_zone_config(void* controller, int zoneID, ZoneConfig_C* result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_set_zone_config(void* controller, const ZoneConfig_C* config, int timeout, uint32_t handle);

	// 网关获取
	ROBOT_SDK_API int controller_get_gateway(void* controller, char** result, int timeout, uint32_t handle);

	// 网络服务器相关操作
	ROBOT_SDK_API int controller_net_server_start(void* controller, const char* serverName, int port, bool asHex, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_server_stop(void* controller, const char* serverName, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_server_add_client(void* controller, const char* serverName, const char* clientName, const char* clientIP, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_server_send(void* controller, const char* serverName, const char* clientName, const char* data, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_server_receive(void* controller, const char* serverName, const char* clientName, int receiveTimeout, char** result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_server_get_status(void* controller, const char* serverName, const char* clientName, int* result, int timeout, uint32_t handle);

	// 网络客户端相关操作
	ROBOT_SDK_API int controller_net_client_connect(void* controller, const char* clientName, const char* serverIP, int port, bool asHex, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_client_disconnect(void* controller, const char* clientName, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_client_send(void* controller, const char* clientName, const char* data, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_client_receive(void* controller, const char* clientName, int receiveTimeout, char** result, int timeout, uint32_t handle);

	// UDP网络相关操作
	ROBOT_SDK_API int controller_net_udp_start(void* controller, const char* serverName, const char* remoteIP, int remotePort, int localPort, bool asHex, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_udp_stop(void* controller, const char* serverName, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_udp_receive(void* controller, const char* serverName, int receiveTimeout, char** result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_net_udp_send(void* controller, const char* serverName, const char* data, int timeout, uint32_t handle);

	// 串口相关操作
	ROBOT_SDK_API int controller_com_open(void* controller, const char* portName, int port, int baudRate, int dataBits, int stopBits, int parity, bool asHex, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_com_close(void* controller, const char* portName, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_com_send(void* controller, const char* portName, const char* data, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_com_receive(void* controller, const char* portName, int receiveTimeout, char** result, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_com_flush(void* controller, const char* portName, int timeout, uint32_t handle);

	// Modbus相关操作
	ROBOT_SDK_API int controller_modbus_open(void* controller, const char* modbusName, const char* ip, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_close(void* controller, const char* modbusName, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_read_coils(void* controller, const char* modbusName, int start, int number, bool** result, int* result_count, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_read_discrete_inputs(void* controller, const char* modbusName, int start, int number, bool** result, int* result_count, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_read_holding_registers(void* controller, const char* modbusName, int start, int number, int dword, int** result, int* result_count, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_read_input_registers(void* controller, const char* modbusName, int start, int number, int dword, int** result, int* result_count, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_write_multiple_coils(void* controller, const char* modbusName, int start, const bool* values, int count, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_write_multiple_registers(void* controller, const char* modbusName, int start, const int* values, int count, int dword, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_write_single_coil(void* controller, const char* modbusName, int address, bool value, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_write_single_register(void* controller, const char* modbusName, int address, int value, int dword, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_set_timeout(void* controller, const char* modbusName, int modbusTimeout, int timeout, uint32_t handle);
	ROBOT_SDK_API int controller_modbus_get_timeout(void* controller, const char* modbusName, int* result, int timeout, uint32_t handle);
#ifdef __cplusplus
}
#endif
