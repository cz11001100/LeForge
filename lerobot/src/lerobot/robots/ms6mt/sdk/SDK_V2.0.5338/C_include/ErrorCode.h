#include <string>
#include <vector>
#include "ExportMacros.h"
#include "Controller.h"
#ifndef ERROR_CODE_H
#define ERROR_CODE_H
#ifdef __cplusplus
extern "C" {
#endif

/**
 * 错误码定义
 * 用于统一管理系统的错误码
 */
typedef enum {
	// 成功
	ERR_SUCCESS = 0,

	/*========= Unkown [-20000, -20004] =========*/

    /**出现异常。*/
    ERROR_GEN_UNKOWN = -20000,
    /**异常数据加载失败。*/
    ERROR_GEN_EXCEPTION_DATA_LOAD_FAIL = -20001,

	/*========= License [-20005, -20014] =========*/

    /**License不存在。*/
    ERROR_GEN_LICENSE_NOT_EXIST = -20005,
    /**License不正确。*/
    ERROR_GEN_LICENSE_INCORRECT = -20006,
    /**软件未注册。*/
    WARNING_LICENSE_WINDOW_MSG_CHECK_FAIL = -20007,

	/*========= FTP 通讯 [-20015, -20034] =========*/

    /**FTP 连接失败。*/
    ERROR_GEN_FTP_CONNECTE_FAIL = -20015,
    /**FTP 连接超时。*/
    ERROR_GEN_FTP_CONNECTE_TIMEOUT = -20016,
    /**FTP 上传文件失败。*/
    ERROR_GEN_FTP_UPLOAD_FILE_FAIL = -20017,
    /**FTP 下载文件失败。*/
    ERROR_GEN_FTP_DOWNLOAD_FILE_FAIL = -20018,
    /**FTP 创建文件失败。*/
    ERROR_GEN_FTP_CREATE_FILE_FAIL = -20019,
    /**FTP 读文件失败。*/
    ERROR_GEN_FTP_READ_FILE_FAIL = -20020,
    /**FTP 写文件失败。*/
    ERROR_GEN_FTP_WRITE_FILE_FAIL = -20021,
    /**FTP 创建文件夹失败。*/
    ERROR_GEN_FTP_CREATE_DIR_FAIL = -20022,
    /**FTP 删除文件夹失败。*/
    ERROR_GEN_FTP_DELETE_DIR_FAIL = -20023,
    /**FTP 删除文件失败。*/
    ERROR_GEN_FTP_DELETE_FILE_FAIL = -20024,
    /**FTP 重命名文件夹失败*/
    ERROR_GEN_FTP_RENAME_DIR_FAIL = -20025,
    /**FTP 重命名文件失败*/
    ERROR_GEN_FTP_RENAME_FILE_FAIL = -20026,
    /**FTP 获取文件夹列表失败*/
    ERROR_GEN_FTP_GET_DIR_FAIL = -20027,
    /**FTP 获取文件列表失败*/
    ERROR_GEN_FTP_GET_FILE_FAIL = -20028,
    /**FTP 文件已存在*/
    ERROR_GEN_FTP_FILE_EXISTS = -20029,
    /**FTP 传输文件中。*/
    ERROR_GEN_FTP_BUSY = -20030,

	/*========= 机器人通讯 [-20035, -20054] =========*/

    /**机器人网络端口连接失败。*/
    ERROR_GEN_NET_CONNECT_FAIL = -20035,
    /**机器人网络端口连接超时。*/
    ERROR_GEN_NET_CONNECT_TIMEOUT = -20036,
    /**机器人连接断开。*/
    ERROR_ROBOT_DISCONNECT = -20037,
    /**未连接机器人*/
    ERROR_ROBOT_UNCONNECTED = -20038,
    /**指令执行超时*/
    ERROR_COMMAND_TIMEOUT = -20039,
    /**请连接到机器人后重新操作！*/
    WARNING_CONNECT_TO_THE_ROBOT_AND_TRY_AGAIN = -20040,
    /**连接超时，请重新连接。*/
    WARNING_MOTION_BLOCK_ERR_TIMEOUT = -20041,
    /**机器人断开连接，请连接机器人再打开页面！*/
    WARNING_LATCHT_SYSTEM_DISCONNECT = -20042,
    /**请选择正确的 16 进制文件。*/
    WARNING_SELECT_CORRECT_HEXADECIMAL_FILE = -20043,
    /**发送内容为空。*/
    WARNING_SEND_CONTENT_IS_EMPTY = -20044,
    /**请输入正确的 16 进制数据。*/
    WARNING_ENTER_CORRECT_HEXADECIMAL_DATA = -20045,
    /**请输入正确的 IP。*/
    WARNING_ENTER_CORRECT_IP_ADDR = -20046,
    /**文件内容为空。*/
    WARNING_ENTER_FILE_CONTENT_IS_EMPTY = -20047,
    /**未扫描到机器人。*/
    WARNING_GEN_NONE_ROBOT = -20048,
    /**网络发送失败。*/
    ERROR_NET_SEND_FAIL = -20050,
    /**网络协议无效。*/
    ERROR_NET_PROTOCOL_INVALID = -20051,

	/*========= 串口通讯 [-20055, -20074] =========*/

    /**打开串口失败*/
    FATAL_HOLD_OPEN_SERIAL = -20055,
    /**USB连接失败。*/

	/*========= 文件 [-20075, -20114] =========*/

    ERROR_GEN_USB_CONNECT_FAIL = -20075,
    /**文件不存在。*/
    ERROR_GEN_FILE_NOT_EXIST = -20095,
    /**文件创建失败。*/
    ERROR_GEN_FILE_CREAT_FAIL = -20096,
    /**文件打开失败。*/
    ERROR_GEN_FILE_OPEN_FAIL = -20097,
    /**文件读取失败。*/
    ERROR_GEN_FILE_READ_FAIL = -20098,
    /**文件写入失败。*/
    ERROR_GEN_FILE_WRITE_FAIL = -20099,
    /**文件保存失败。*/
    ERROR_GEN_FILE_SAVE_FAIL = -20100,
    /**文件目录不存在。*/
    ERROR_GEN_FILE_DIR_NOT_EXIST = -20101,
    /**文件名不规范。*/
    ERROR_GEN_FILE_NAME_NOT_STANDARD = -20102,
    /**文件已存在, 是否覆盖？*/
    ERROR_GEN_FILE_COVER = -20103,
    /**文件保存内容为空。*/
    ERROR_GEN_FILE_SAVE_EMPTY = -20104,
    /**文件未保存。*/
    ERROR_GEN_FILE_NOT_SAVE = -20105,
    /**文件名称重复。*/
    ERROR_GEN_FILE_NAME_EXIST = -20106,
    /**{0}文件打开失败！*/
    ERROR_GEN_FILE_OPEN_FAIL_2 = -20107,
    /**{0}文件替换失败！*/
    ERROR_GEN_FILE_REPLACE_FAIL = -20108,
    /**文件已存在！*/
    ERROR_GEN_FILE_ALREADY_EXISTS = -20109,
    /**工程主文件不允许删除！*/
    ERROR_GEN_MAIN_FILE_CANNOT_DELETE = -20110,
    /**工程已存在！*/
    ERROR_GEN_PROJECT_ALREADY_EXISTS = -20111,
    /**解决方案已存在！*/
    ERROR_GEN_SOLUTION_ALREADY_EXISTS = -20112,
    /**解决方案主工程不允许删除！*/
    ERROR_GEN_SOLUTION_MAIN_PROJECT_CANNOT_DELETE = -20113,

	/*========= 数据校验 [-20115, -20214] =========*/

    /**数据类型不正确。*/
    ERROR_GEN_DATA_TYPE_INCORRECT = -20115,
    /**数据长度溢出。*/
    ERROR_GEN_DATA_LENGTH_OVERFLOW = -20116,
    /**数据格式错误。*/
    ERROR_GEN_DATA_FORMAT_INCORRECT = -20117,
    /**数据重复。*/
    ERROR_GEN_DATA_DUPLICATE = -20118,
    /**数据大小超出限制*/
    ERROR_GEN_DATA_SCOPE_INCORRECT = -20119,
    /**参数校验失败。*/
    WARNING_GEN_DATA_FAIL_TO_CHECK_PARAM = -20120,


	/*========= 权限 [-20215, -20234] =========*/

    /**权限密码错误。*/
    ERROR_GEN_ACCESS_PASSWORD_ERROR = -20215,
    /**权限不足。*/
    ERROR_GEN_ACCESS_LEVEL_LOW = -20216,
    /**权限限制。*/
    ERROR_GEN_ACCESS_LIMIT = -20217,
    /**请输入 8 位数字密码！*/
    ERROR_ROLES_PASSWORD_MESSAGE_FORMAT_WRONG = -20218,
    /**工程师以上权限才能进行操作！*/
    ERROR_ROLES_MANAGER_MESSAGE_ENGINEER_ACCESS_LIMIT = -20219,
    /**操作员以上权限才能进行操作！*/
    ERROR_ROLES_MANAGER_MESSAGE_OPERATOR_ACCESS_LIMIT = -20220,
    /**权限不足,是否获取 Login 1 权限？*/
    WARNING_INSUFFICIENT_PERMISSION = -20221,
    /**获取操作员权限失败！*/
    ERROR_PALLAS_IDE_MSG_LOGIN_OPERATOR_FAIL = -20222,
    /**获取操作权限失败*/
    ERROR_ROLES_MANAGER_FAIL_TO_OBTAIN_OPERATION_PERMISSION = -20223,

	/*========= 版本 [-20235, -20235] =========*/

    /**版本不匹配。*/
    ERROR_GEN_VERSION_NOT_MATCH = -20235,

	/*========= 其他 [-20236, -21999] =========*/

    /**请上电后操作。*/
    WARNING_GEN_AFTER_POWER_ON = -20236,
    /**获取机器人移动权限失败。*/
    ERROR_GEN_FAIL_TO_ATTACH = -20237,
    /**程序多语言配置失败。*/
    ERROR_GEN_APPLICATION_CONFIG_LANGUAGE_FAILED = -20238,
    /**工程名不规范！请检查是否有中文或除下划线外的字符。*/
    WARNING_SOLUTION_WINDOW_MSG_NAME_SPEC = -20239,
    /**工程已存在，需要覆盖吗？*/
    WARNING_MESSAGE_PROJECT_OVERWRITE = -20240,
    /**创建TCP服务器失败！*/
    ERROR_MESSAGE_CREATE_TCP_SERVER_FAIL = -20241,
    /**创建TCP客户端失败！*/
    ERROR_MESSAGE_CREATE_TCP_CLIENT_FAIL = -20242,
    /**搜索设备失败。*/
    ERROR_MESSAGE_SCAN_DEVICE_FAIL = -20243,
    /**获取远程设备信息失败！*/
    ERROR_MESSAGE_GET_DEVICE_INFO_FAIL = -20244,
    /**自动列举成员失败！*/
    ERROR_MESSAGE_AUTO_LIST_ERROR = -20245,
    /**名称为空！*/
    ERROR_MESSAGE_NAME_EMPTY = -20246,
    /**GPO文件已损坏！*/
    ERROR_MESSAGE_GPO_BROKEN = -20247,
    /**指定的命名已存在，请使用唯一命名。*/
    ERROR_MESSAGE_NAME_EXIST = -20248,
    /**无法粘贴，请先复制数据！*/
    ERROR_MESSAGE_PASTE_NOTHING = -20249,
    /**请粘贴至GPL变量类型！*/
    ERROR_MESSAGE_PASTE_NULL = -20250,
    /**不能粘贴至不同的类型对象！*/
    ERROR_MESSAGE_PASTE_WRONG = -20251,
    /**没有定义的类型！*/
    ERROR_MESSAGE_TYPE_UNDEFINED = -20252,
    /**当删除变量时，出现了问题！*/
    ERROR_MESSAGE_DELETE_VARIABLE_WRONG = -20253,
    /**配置加载失败！*/
    ERROR_MESSAGE_FAIL_TO_LOAD_CONFIG = -20254,
    /**应用程序配置语言失败！*/
    ERROR_MESSAGE_APPLICATION_CONFIG_LANGUAGE_FAILED = -20255,
    /**{0} 文件不存在*/
    ERROR_FILECONVERSIONTOOL_FILE_NOT_EXISTS = -20256,
    /**当前文件不是gpl或txt文本文件，无法查找*/
    ERROR_MESSAGE_NOT_TEXT_FILE = -20257,
    /**只能在当前文件范围内向前或向后查找！*/
    WARNING_MESSAGE_MUST_CURRENT_FILE_FIND = -20258,
    /**只能在当前文件范围内替换！*/
    WARNING_MESSAGE_MUST_CURRENT_FILE_REPLACE = -20259,
    /**工程已存在！*/
    ERROR_MESSAGE_PROJECT_ALREADY_EXISTS = -20260,
    /**路径无效！*/
    ERROR_MESSAGE_PATH_INVALID = -20261,
    /**文件已损坏：{0}！*/
    ERROR_MESSAGE_FILE_BROKEN = -20262,
    /**抱歉，找不到对应错误帮助文件！*/
    ERROR_MESSAGEBOX_FAQ_FIND_FAIL = -20263,
    /**网络连接异常！*/
    ERROR_NETWORK_ERROR = -20264,
    /**是否要将项目“{0}”恢复到{1}?*/
    WARNING_RECOVERY_PROJECT = -20265,
    /**当前页面不可打印！*/
    WARNING_MESSAGE_PRINT_UNENABLE = -20266,
    /**连接的机器人处于MotionBlocks模式，因此GPL无法Attach机器人，你可以打开网页进行设置。*/
    WARNING_MESSAGE_PA_MOTIONBLOCKS = -20267,
    /**机器人未连接，请连接机器人！*/
    ERROR_PLEASE_RECONNECT_ROBOT = -20268,
    /**未连接！*/
    WARNING_MESSAGE_UNCONNECTED = -20269,
    /**设备已连接。需要断开吗？*/
    WARNING_MESSAGE_DEVICE_IF_DISCONNECT = -20270,
    /**保存错误，可能文件不存在！*/
    ERROR_MESSAGE_FAIL_TO_SAVE_FILE_NOT_EXISTS = -20271,
    /**确定要删除吗？*/
    WARNING_MESSAGE_SURE_DELETE_IT = -20272,
    /**请选择删除的内容*/
    WARNING_MESSAGE_PLEASE_SELECT_CONTENT_TO_DELETE = -20273,
    /**确定要清除吗？*/
    WARNING_MESSAGE_SURE_CLEAR_IT = -20274,
    /**是否保存修改的内容？*/
    WARNING_MESSAGE_SAVE_MODIFIED_CONTENT = -20275,
    /**请输入有效的 IP 地址！*/
    WARNING_MESSAGE_PLEASE_ENTER_VALID_IP_ADDRESS = -20276,
    /**请输入文件名。*/
    WARNING_MESSAGE_PLEASE_ENTER_THE_FILE_NAME = -20277,
    /**已存在同名称脚本, 是否覆盖？*/
    WARNING_MESSAGE_SCRIPT_ALREADY_EXISTS_OVERWRITE_IT = -20278,
    /**点击过快！*/
    WARNING_MESSAGE_CLICK_TOO_FAST = -20279,
    /**设备未连接。*/
    WARNING_MESSAGE_DEVICE_IS_NOT_CONNECTED = -20280,
    /**只允许输入数字。*/
    WARNING_MESSAGE_ONLY_NUMBERS_ARE_ALLOWED = -20281,
    /**文本格式错误。*/
    WARNING_MESSAGE_TEXT_FORMAT_INCORRECT = -20282,
    /**无法获取正确的机器人序列号，请检查机器人的设置是否正确。*/
    ERROR_MESSAGE_UNABLE_TO_OBTAIN_THE_CORRECT_SERIAL_NUMBER = -20283,
    /**输入值过大。*/
    ERROR_MESSAGE_INPUT_VALUE_IS_TOO_LARGE = -20284,
    /**输入值过小。*/
    ERROR_MESSAGE_INPUT_VALUE_IS_TOO_SMALL = -20285,
    /**连接失败。*/
    ERROR_MESSAGE_CONNECTION_FAILED = -20286,
    /**连接超时。*/
    ERROR_MESSAGE_CONNECTION_TIMEOUT = -20287,
    /**指令反馈超时。*/
    ERROR_MESSAGE_COMMAND_FEEDBACK_TIMEOUT = -20288,
    /**指令失败。*/
    ERROR_MESSAGE_COMMAND_FAILED_TO_BE_EXECUTED = -20289,
    /**请选择路径。*/
    WARNING_MESSAGE_PLEASE_SELECT_PATH = -20290,
    /**请选择正确的目录进行操作。*/
    WARNING_MESSAGE_PLEASE_A_CORRECT_DIRECTORY = -20291,
    /**解决方案已存在，是否替换？*/
    WARNING_MESSAGE_SOLUTION_ALREADY_REPLACE_IT = -20292,
    /**文件已存在，需要覆盖吗？*/
    WARNING_MESSAGE_FILE_EXISTS_OVERWRITE_IT = -20293,
    /**打开解决方案失败。*/
    ERROR_MESSAGE_FILE_EXISTS_OVERWRITE_IT = -20294,
    /**设置的参数不能小于1！*/
    ERROR_MESSAGE_THE_PARAMETER_SET_CANNOT_BE_LESS_THAN_1 = -20295,
    /**读取变量失败！*/
    ERROR_FAIL_TO_READ_VARIABLE = -20296,
    /**变量列表排序失败！*/
    ERROR_FAIL_TO_SORT_VARIABLE_LIST = -20297,
    /**复制变量失败！*/
    ERROR_FAIL_TO_COPY_VARIABLE_DATA = -20298,
    /**不支持的固件版本*/
    ERROR_FAIL_UNSUPPORTED_FIRMWARE_VERSION = -20299,
    /**启用机器人内网传输功能失败。*/
    ERROR_FAILED_TO_ENABLE_THE_ROBOT_INTERNAL_NETWORK_TRANSMISSION_FUNCTION = -20300,
    /**软件版本与软件类型中的节点类型不匹配, 软件版本: {0}, 软件类型: {1}。*/
    ERROR_SOFTWARE_VERSION_DOES_NOT_MATCH_NODE_TYPE_IN_THE_SOFTWARE_TYPE = -20301,
    /**IDN 返回值为空值。*/
    ERROR_IDN_RETURN_VALUE_IS_EMPTY = -20302,
    /**IDN 返回值异常。*/
    ERROR_IDN_RETURN_VALUE_IS_ABNORMAL = -20303,
    /**Shell 命令返回值有误。*/
    ERROR_SHELL_COMMAND_RETURN_VALUE_IS_INCORRECT = -20304,
    /**指令参数无效。*/
    ERROR_COMMAND_PARAMETER_INVALID = -20305,
    /**指令返回值无效。*/
    ERROR_COMMAND_VALUE_INVALID = -20306,

	/*========= Utility 共用 [-22000, -22499] =========*/

    /**未找到模版资源。*/
    ERROR_UTIL_NON_FOUND_TEMPLATE = -22000,
    /**当前是只读模式，请切换到宏指令模式再重新打开界面。*/
    ERROR_UTIL_READONLY_MODE = -22001,
    /**负载保存失败。*/
    ERROR_UTIL_SAVE_DEFEAT = -22002,
    /**IDN 格式错误。*/
    ERROR_UTIL_IDN_FORMAT_IS_INCORRECT = -22003,
    /** 
        type: ERROR
        message_cn: 缺少控制器实例指针参数。
        message_en: Missing controller parameter.
        handle_cn: 1.补充控制器实例指针参数。
        handle_en: 1. Add controller parameter.
    */
    ERROR_UTIL_MISSING_CONTROLLER_PARAMETER = -22004,
    /** 
        type: ERROR
        message_cn: 缺少机器人实例指针参数。
        message_en: Missing robot parameter.
        handle_cn: 1.补充机器人实例指针参数。
        handle_en: 1. Add robot parameter.
    */
    ERROR_UTIL_MISSING_ROBOT_PARAMETER = -22005,
    /** 
        type: ERROR
        message_cn: 缺少参数。
        message_en: Missing parameter.
        handle_cn: 1.补充参数。
        handle_en: 1. Add parameter.
    */
    ERROR_UTIL_MISSING_PARAMETER = -22006,
    /** 
        type: ERROR
        message_cn: 缺少返回值指针参数。
        message_en: Missing return value parameter.
        handle_cn: 1.补充返回值指针参数。
        handle_en: 1. Add return value parameter.
    */
    ERROR_UTIL_MISSING_RETURN_VALUE_PARAMETER = -22007,
    /** 
        type: ERROR
        message_cn: 缺少列表长度指针参数。
        message_en: Missing list length pointer parameter.
        handle_cn: 1.补充列表长度指针参数。
        handle_en: 1. Add list length pointer parameter.
    */
    ERROR_UTIL_MISSING_LIST_LENGTH_PARAMETER = -22008,
    /** 
        type: ERROR
        message_cn: 缺少释放列表指针参数。
        message_en: Missing release list pointer parameter.
        handle_cn: 1.补充释放列表指针参数。
        handle_en: 1. Add release list pointer parameter.
    */
    ERROR_UTIL_MISSING_RELEASE_LIST_PARAMETER = -22009,
    /** 
        type: ERROR
        message_cn: 缺少释放列表长度参数。
        message_en: Missing release list length parameter.
        handle_cn: 1.补充释放列表长度参数。
        handle_en: 1. Add release list length parameter.
    */
    ERROR_UTIL_MISSING_RELEASE_LIST_LENGTH_PARAMETER = -22010,
    /** 
        type: ERROR
        message_cn: 列表长度参数不能小于1！
        message_en: List length parameter cannot be less than 1.
        handle_cn: 1.列表长度参数必须大于等于1。
        handle_en: 1. List length parameter must be greater than or equal to 1.
    */
    ERROR_UTIL_LIST_LENGTH_CANNOT_BE_LESS_THAN_1 = -22011,

	/*========= IDN 参数配置 [-22500, -22699] =========*/

    /**读取配置文件版本信息超时。*/
    ERROR_UTIL_IDNMANAGER_READ_CONFIG_TIMEOUT = -22500,
    /**校验系统层IDN配置文件结构时,出现异常。*/
    ERROR_UTIL_IDNMANAGER_CHECKOUT_SYSTEM_FILE_STRUCTURE_FAIL = -22501,
    /**校验应用层IDN配置文件结构时,出现异常。*/
    ERROR_UTIL_IDNMANAGER_CHECKOUT_APPLICATION_FILE_STRUCTURE_FAIL = -22502,
    /**IDN保存失败。*/
    ERROR_UTIL_IDNMANAGER_IDN_SAVE_FAIL = -22503,
    /**IDN保存至FLASH失败。*/
    ERROR_UTIL_IDNMANAGER_IDN_SAVE_TO_FLASH_FAIL = -22504,
    /**系统层IDN配置备份异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_BACKUP_SYSTEM_CONFIG_FAIL = -22505,
    /**应用层IDN配置备份异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_BACKUP_APPLICATION_CONFIG_FAIL = -22506,
    /**系统层IDN配置还原异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_RESTORE_SYSTEM_CONFIG_FAIL = -22507,
    /**应用层IDN配置还原异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_RESTORE_APPLICATION_CONFIG_FAIL = -22508,
    /**系统层IDN配置删除异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_DELETE_SYSTEM_CONFIG_FAIL = -22509,
    /**应用层IDN配置删除异常。*/
    ERROR_UTIL_IDNMANAGER_IDN_DELETE_APPLICATION_CONFIG_FAIL = -22510,
    /**参数保存失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_SAVE_PARAMETER = -22511,
    /**参数读取失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_READ_PARAMETER = -22512,
    /**还原失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_RESTORE = -22513,
    /**操作失败。错误：*/
    ERROR_UTIL_IDNMANAGER_OPERATION_FAIL = -22514,
    /**删除失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_DELETE = -22515,
    /**[{0}]文件格式错误：{1}。*/
    ERROR_UTIL_IDNMANAGER_FILE_FORMAT_ERROR = -22516,
    /**切换节点失败：*/
    ERROR_UTIL_IDNMANAGER_NODE_SWITCHOVER_FAIL = -22517,
    /**备份失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_BACKUP = -22518,
    /**文件操作失败。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_FILE_OPERATION = -22519,
    /**读取配置文件版本信息错误，异常：{0}*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_READ_CONFIG_FILE_VERSION_INFO = -22520,
    /**读取配置文件发布时间超时。*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_READ_PUBLISH_TIME_TIMEOUT = -22521,
    /**读取配置文件发布时间错误，异常：{0}*/
    ERROR_UTIL_IDNMANAGER_FAIL_TO_READ_PUBLISH_TIME = -22522,

	/*========= 模组参数配置 [-22700, -22899] =========*/

    /**模组参数读取失败。*/
    ERROR_UTIL_CAN_READING_FAIL = -22700,
    /**初始化失败，模组重启后重试。*/
    ERROR_UTIL_MODULE_MANAGER_INIT_FAIL = -22701,
    /**加载本地配置文件失败,请联系管理员。*/
    ERROR_UTIL_MODULE_MANAGER_LOAD_LOCAL_CONFIG_FAIL = -22702,
    /**设备未连接，请连接设备。*/
    ERROR_UTIL_MODULE_MANAGER_DEVICE_DISCONNENT = -22703,
    /**模组运动中，待停止后再执行。*/
    ERROR_UTIL_MODULE_MANAGER_MODULE_RUNNING = -22704,
    /**断电后接入多圈编码器电池，重启机器人后点击“多圈编码器掉电报警”按钮。*/
    WARNING_UTIL_MODULE_MANAGER_ERRO_MULTIENCODER = -22705,
    /**通讯工具连接失败。*/
    ERROR_UTIL_MODULE_MANAGER_BOX_DISONNECT = -22706,
    /**通讯工具初始化失败。*/
    ERROR_UTIL_MODULE_MANAGER_BOX_INIT = -22707,
    /**发送功能码失败。*/
    ERROR_UTIL_MODULE_MANAGER_SEND_CODE_FAIL = -22708,
    /**接收功能码超时。*/
    ERROR_UTIL_MODULE_MANAGER_RECEIVE_CODE = -22709,
    /**命令执行失败。*/
    ERROR_UTIL_MODULE_MANAGER_COMMAND_EXECUTION_FAIL = -22710,
    /**命令执行失败超时。*/
    ERROR_UTIL_MODULE_MANAGER_COMMAND_EXECUTION_TIMEOUT = -22711,

	/*========= 全局变量 [-22900, -22999] =========*/

    /**数据解析错误，请重新打开页面。*/
    ERROR_UTIL_GLOBAL_VARIABLE_DECODE_DATA_FAIL = -22900,
    /**数据保存错误，请重新打开页面。*/
    ERROR_UTIL_GLOBAL_VARIABLE_DATA_SAVE_FAIL = -22901,
    /**树状图加载失败，请重新打开页面。*/
    ERROR_UTIL_GLOBAL_VARIABLE_TREEVIEW_LOAD_FAIL = -22902,
    /**获取线程状态失败，请重新打开页面。*/
    ERROR_UTIL_GLOBAL_VARIABLE_GET_THREAD_STATUS_FAIL = -22903,
    /**写入失败，主线程正在运行。*/
    ERROR_UTIL_GLOBAL_VARIABLE_WRITE_FAILE_MAIN_THREAD_RUNNING = -22904,
    /**设置系统为宏指令模式异常。*/
    ERROR_UTIL_GLOBAL_VARIABLE_SET_MACRO_FAIL = -22905,
    /**变量值写入失败。*/
    ERROR_UTIL_GLOBAL_VARIABLE_SET_GVARIABLE_VALUE_FAIL = -22906,
    /**添加收藏失败。*/
    ERROR_UTIL_GLOBAL_VARIABLE_ADDTO_FAVORITES_FAIL = -22907,
    /**删除收藏失败。*/
    ERROR_UTIL_GLOBAL_VARIABLE_DELETE_FAVORITES_FAIL = -22908,
    /**打开修改页面失败，主线程正在运行。*/
    ERROR_UTIL_GLOBAL_VARIABLE_OPEN_PAGE_FAIL_MAIN_THREAD_RUNNING = -22909,
    /**打开修改页面失败，请切换到QRL模式。*/
    ERROR_UTIL_GLOBAL_VARIABLE_OPEN_PAGE_FAIL_SWITCH_QRL_MODE = -22910,
    /**已超出收藏个数限制。*/
    ERROR_UTIL_GLOBAL_VARIABLE_FAVORITES_BEYOND_NUMBER = -22911,
    /**输入名称不符合要求，名称不能为空、重复或包含变量类型。*/
    ERROR_UTIL_GLOBAL_VARIABLE_FAVORITE_NAME_UNQUALIFIED = -22912,
    /**传入数据错误。*/
    ERROR_UTIL_GLOBAL_VARIABLE_INCOMING_DATA_ERROR = -22913,
    /**输入数值长度超限，最大长度为128个字符。*/
    ERROR_UTIL_GLOBAL_VARIABLE_INPUT_EXCEEDS_THE_LIMIT = -22914,
    /**请输入正确的值，bool类型仅支持写入0或1。*/
    ERROR_UTIL_GLOBAL_VARIABLE_PLEASE_ENTER_CORRECT_BOOL_TYPEVALUE = -22915,
    /**请输入正确的 Int 类型数值。*/
    ERROR_UTIL_GLOBAL_VARIABLE_PLEASE_ENTER_CORRECT_INT_TYPE_VALUE = -22916,
    /**请输入正确的 Double 类型数值。*/
    ERROR_UTIL_GLOBAL_VARIABLE_PLEASE_ENTER_CORRECT_DOUBLE_TYPE_VALUE = -22917,
    /**尚未建立连接，发送失败。*/
    ERROR_UTIL_GLOBAL_VARIABLE_CONNECTION_HAS_NOT_BEEN_ESTABLISHED = -22918,

	/*========= I/O 设置 [-23000, -23099] =========*/

    /**Macro 线程状态切换成 Running 失败，将无法获取 I/O 数量和状态。*/
    ERROR_UTIL_IOSET_MSG_THREAD_STATUS_NOT_RUNNING = -23000,
    /**I/O 索引重复。*/
    ERROR_UTIL_IOSET_IO_INDEX_IS_REPEATED = -23001,

	/*========= Latch 管理 [-23100, -23299] =========*/

    /**获取编码器值异常。*/
    ERROR_UTIL_LATCH_GET_ENCODER_VALUE_FAIL = -23100,
    /**新建Latch失败。*/
    ERROR_UTIL_LATCH_CREATE_FAIL = -23101,
    /**已存在相同配置的 Latch，请绑定不同的输入端或修改触发方式。*/
    ERROR_UTIL_LATCH_MESSAGEBOX_FAIL_EARLY_CREATE = -23102,
    /**新建失败，请检查输入配置格式是否正确。*/
    ERROR_UTIL_LATCH_MESSAGEBOX_FAIL_NONE = -23103,
    /**参数不完整或者不正确！*/
    ERROR_UTIL_LATCH_PARAMETER_INCOMPLETE_OR_INCORRECT = -23104,
    /**修改失败。*/
    ERROR_UTIL_LATCH_FAIL_TO_MODIFY = -23105,
    /**新建失败。*/
    ERROR_UTIL_LATCH_FAIL_TO_CREATE = -23106,
    /**返回值有误，请检查 IDN 配置。*/
    ERROR_UTIL_LATCH_RETURNED_VALUE_IS_INCORRECT = -23107,

	/*========= ModbusTCP [-23300, -23499] =========*/

    /**Modbus扫描超时。*/
    ERROR_UTIL_MODBUSTCP_SCANNER_TIMEOUT = -23300,
    /**Modbus参数设置需要重启后生效。*/
    ERROR_UTIL_MODBUSTCP_RESTAR = -23301,
    /**扫描时间必须小于扫描超时时间。*/
    ERROR_UTIL_MODBUSTCP_TIMEOUT_ERROR = -23302,
    /**加载 Modbus TCP 参数失败,请检查 ftp 连接是否正常。*/
    ERROR_UTIL_MODBUSTCP_LOAD_ERROR = -23303,
    /**IO最大数量为99个。*/
    ERROR_UTIL_MODBUSTCP_IO_OVER = -23304,
    /**I/O 状态获取失败,请检查机器人状态。*/
    ERROR_UTIL_MODBUSTCP_IO_ERROR = -23305,
    /**存在相同参数的节点。*/
    ERROR_UTIL_MODBUSTCP_STATION_DUPLICATE = -23306,
    /**节点使用了相同的 IP 地址,当前版本不支持多个节点使用同一 IP。*/
    ERROR_UTIL_MODBUSTCP_STATION_DUPLICATE_IP = -23307,
    /**连接 Modbus RTU 失败。*/
    ERROR_GEN_CONNECT_FAIL_MODBUS_RTU = -23308,
    /**{0} 和 {1} 节点使用了相同的 IP 地址,当前版本不支持多个节点使用同一 IP。*/
    ERROR_UTIL_MODBUSTCP_STATION_DUPLICATE_IP_2 = -23309,
    /**Input 的数量大于最大值。*/
    ERROR_UTIL_MODBUSTCP_INPUT_NUMBER_IS_GREATER_THAN_MAX = -23310,
    /**Output 的数量大于最大值。*/
    ERROR_UTIL_MODBUSTCP_OUTPUT_NUMBER_IS_GREATER_THAN_MAX = -23311,

	/*========= 固化信息 [-23500, -25499] =========*/

    /**"{0}"写入失败, 失败原因: {1}*/
    ERROR_UTIL_CORE_ID_DATA_FAIL_TO_WRITE = -23500,
    /**固化信息保存失败。*/
    ERROR_UTIL_CORE_ID_DATA_FAIL_TO_SAVE = -23501,
    /**请选择 txt 文件。*/
    WARNING_UTIL_CORE_ID_DATA_PLEASE_SELECT_TXT_FILE = -23502,

	/*========= 工具坐标系标定 [-25500, -25699] =========*/

    /**请先选择一个工具坐标系后重试。*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_RETRY = -25500,
    /**示教点位数据不符合要求，请确认后重新计算。*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_DATAERROR = -25501,
    /**机器人姿态标定误差较大，请检查D、E、F 坐标*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_FRAME_DATAERROR = -25502,
    /**机器人已连接，但点位数据未知。*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_UNKOWN_DADA = -25503,
    /**超过最大数量（16）限制。*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_MORE_THAN_16 = -25504,
    /**点位数据的格式有误*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_FORMAT_INCORRECT = -25505,
    /**示教点位数据不符合要求，请确认后重新计算。*/
    ERROR_UTIL_PALLAS_TOOL_CALIBRATION_TEACH_POINT_NOT_MEET_THE_REQUIREMENT = -25506,

	/*========= 用户坐标系标定 [-25700, -26299] =========*/

    /**用户坐标系名称保存失败。*/
    ERROR_UTIL_USER_FRAME_WRITE_NAME_DEFEAT = -25700,
    /**获取用户坐标系名称失败。*/
    ERROR_UTIL_USER_FRAME_READ_NAME_DEFEAT = -25701,
    /**用户坐标系数据保存失败。*/
    ERROR_UTIL_USER_FRAME_WRITE_DATA_DEFEAT = -25702,
    /**标定坐标系失败。*/
    ERROR_UTIL_USER_FRAME_CALIBRATION_FAIL = -25703,
    /**获取当前用户坐标系数据失败。*/
    ERROR_UTIL_USER_FRAME_GET_CURRENT_FRAME_DATA_FAIL = -25704,
    /**获取当前位置失败。*/
    ERROR_UTIL_USER_FRAME_GET_CURRENT_LOCATION_FAIL = -25705,
    /**标定坐标系失败！{0}*/
    ERROR_UTIL_USER_FRAME_FAIL_TO_CALI_COORDINATE_SYSTEM = -25706,
    /**激活失败 ！{0}*/
    ERROR_UTIL_USER_FRAME_FAIL_TO_ACTIVATION = -25707,

	/*========= Jog 控制 [-26300, -26499] =========*/

    /**手动模式下无法操作。*/
    ERROR_UTIL_VIRTUAL_MCP_ERR_MANUAL = -26300,

	/*========= 干涉区 [-26500, -26699] =========*/

    /**干涉区信息获取失败。*/
    ERROR_UTIL_INTERFERE_GET_INFORMATION = -26500,
    /**干涉区划分失败。*/
    WARNING_UTIL_INTERFERE_VALUE_SAME = -26501,
    /**干涉区同方向的值不可以相同。*/
    WARNING_UTIL_INTERFERE_SAME_DIRECTION_VALUE_CANNOT_BE_SAME = -26502,
    /**配置失败。*/
    WARNING_UTIL_INTERFERE_FAIL_TO_CONFIG = -26503,

	/*========= 零点标定 [-26700, -28199] =========*/

    /**当前机器人轴数与所选类型不匹配。*/
    WARNING_UTIL_HOME_AXLE = -26700,
    /**连接到 Cell 失败。*/
    ERROR_UTIL_HOME_CONNECT_CELL = -26701,
    /**连接到 COMM 失败。*/
    ERROR_UTIL_HOME_CONNECT_COMM = -26702,
    /**连接到 Comm-E 失败。*/
    ERROR_UTIL_HOME_CONNECT_COMM_E = -26703,
    /**请选择机器人型号。*/
    WARNING_UTIL_HOME_ROBOT_SELECT = -26706,
    /**机器人型号有误。*/
    ERROR_UTIL_HOME_WRONG_MODEL_OF_ROBOT = -26707,
    /**所选择配置项不存在。*/
    ERROR_UTIL_HOME_SELECTED_CONFIG_NOT_EXIST = -26708,
    /**所选择的型号机器人与当前机器人轴数量不相同。*/
    ERROR_UTIL_HOME_AXIS_NOT_SAME = -26709,
    /**零点偏置配置项有误。*/
    ERROR_UTIL_HOME_HOMEOFFSET_CONFIGURATION_ITEM_IS_INCORRECT = -26710,
    /**读取IDN编码器分辨率失败。*/
    ERROR_UTIL_HOME_FAIL_TO_READ_IDN_ENCODER_RESOLUTION = -26711,
    /**读取IDN减速比失败。*/
    ERROR_UTIL_HOME_FAIL_TO_READ_IDN_REDUCTION_RATIO = -26712,
    /**读取IDN丝杆螺距失败。*/
    ERROR_UTIL_HOME_FAIL_TO_READ_IDN_SCREW_PITCH = -26713,
    /**计算失败。*/
    ERROR_UTIL_HOME_CALCULATION_FAILURE = -26714,
    /**正向硬限位配置有误。*/
    ERROR_UTIL_HOME_POSITIVE_HARD_LIMIT_CONFIGURATION_ITEM_IS_INCORRECT = -26715,
    /**正向软限位配置有误。*/
    ERROR_UTIL_HOME_POSITIVE_SOFT_LIMIT_CONFIGURATION_ITEM_IS_INCORRECT = -26717,
    /**机器人零点已失效, 请进行机器人标定。*/
    WARNING_UTIL_HOME_POSITIVE_HAS_FAILED_PLEASE_CALIBRATE = -26718,

	/*========= 免驱 [] =========*/

	/*========= 碰撞保护 [] =========*/

	/*========= 轨迹记录 [] =========*/

	/*========= 安装位姿 [-28200, -28599] =========*/

    /**安装姿态设置失败。*/
    ERROR_UTIL_MOUNT_POSE_SETUP_DEFEAT = -28200,
    /**读取数据失败。*/
    ERROR_UTIL_MOUNT_POSE_READ_DATA_FAIL = -28202,
    /**您输入的数据格式错误！*/
    ERROR_UTIL_MOUNT_POSE_DATA_FORMAT_IS_INCORRECT = -28203,

	/*========= 负载辨识 [-28600, -28799] =========*/

    /**负载标定失败。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_DEFEAT = -28600,
    /**前置条件不满足，请检查机器人状态。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_PRECONDITION = -28601,
    /**机器人型号不支持。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_MACHINE_TYPE = -28602,
    /**机器人点动失败。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_JOG_FAIL = -28603,
    /**机器人不在标定初始位，请将其点动至初始位。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_NOT_IN_INIT_POS = -28604,
    /**设定的关节运动范围超限。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_AXISOVERRANGE = -28605,
    /**读取负载数据失败。*/
    ERROR_UTIL_PAYLOAD_AUTO_MEASURE_FAIL_TO_READ_THE_LOAD_DATA = -28606,

	/*========= 示教 [-28800, -29399] =========*/

    /**执行失败。*/
    ERROR_UTIL_PROJECT_QLV_ERR_FAIL = -28800,
    /**当前为手动模式，请切换到自动模式。*/
    ERROR_UTIL_PROJECT_QLV_ERR_MANUAL = -28801,
    /**基于操作安全，请手动切换到Macro模式Running状态进行运动。*/
    ERROR_UTIL_PROJECT_QLV_MODE_FAIL = -28802,
    /**名称重复。*/
    ERROR_UTIL_PROJECT_QLV_ERR_BUTTON_NAME = -28803,
    /**指令发送失败。*/
    ERROR_UTIL_PROJECT_QLV_CMD_SEND_FAIL = -28804,
    /**自动模式设置失败。*/
    ERROR_UTIL_PROJECT_QLV_AUTO_FAIL = -28805,
    /**手动模式设置失败。*/
    ERROR_UTIL_PROJECT_QLV_MANUAL_FAIL = -28806,
    /**点动速度设置失败。*/
    ERROR_UTIL_PROJECT_QLV_JOGSPEED_SET_FAIL = -28807,
    /**点动速度获取失败。*/
    ERROR_UTIL_PROJECT_QLV_JOGSPEED_GET_FAIL = -28808,
    /**请选择点位。*/
    ERROR_UTIL_PROJECT_QLV_PLEASE_SELECT_A_POINT_POSITION = -28809,
    /**请选择数组。*/
    ERROR_UTIL_PROJECT_QLV_PLEASE_SELECT_AN_ARRAY = -28810,

	/*========= CM向导 [-29400, -29599] =========*/

    /**示教比例因子失败。*/
    ERROR_UTIL_CM_TEACH_SCALE_FAILE = -29400,
    /**示教传送带坐标系失败。*/
    ERROR_UTIL_CM_TEACH_CONVEYOR_FRAME_FAILE = -29401,
    /**跟踪验证失败。*/
    ERROR_UTIL_CM_VERIFY_TRACKING_FAILE = -29402,
    /**示教连接失败。*/
    ERROR_UTIL_CM_TEACH_CONNECT_FAILE = -29403,

	/*========= VotF向导 [-29600, -21999] =========*/

    /**保存IDN参数失败。*/
    ERROR_UTIL_VOTF_SAVE_IDN_PARAM_FAIL = -29600,
    /**保存IDN参数超时。*/
    ERROR_UTIL_VOTF_SAVE_IDN_PARAM_TIEMOUT = -29601,
    /**上传向导工程至机器人控制器失败。*/
    ERROR_UTIL_VOTF_VOTFMANAGE_UPLOAD_FAIL = -29602,
    /**上传功能库文件至机器人控制器失败。*/
    ERROR_UTIL_VOTF_GCVOTF_UPLOAD_FAIL = -29603,
    /**向导UI与向导工程建立通讯失败。*/
    ERROR_UTIL_VOTF_COMMUNICATION_FAIL = -29604,
    /**加载向导工程失败。*/
    ERROR_UTIL_VOTF_LOAD_VOTFMANAGE_FAIL = -29605,
    /**启动向导工程失败。*/
    ERROR_UTIL_VOTF_START_VOTFMANAGE_FAIL = -29606,
    /**向导UI与向导工程通讯超时。*/
    ERROR_UTIL_VOTF_COMMUNICATION_TIMEOUT = -29607,
    /**IDN数据转换成点位失败。*/
    ERROR_UTIL_VOTF_CONVERT_TO_LOCATION_FAIL = -29608,
    /**IDN数据转换成速度失败。*/
    ERROR_UTIL_VOTF_CONVERT_TO_PROFILE_FAIL = -29609,
    /**选中的项非点位信息无法移动。*/
    WARNING_UTIL_VOTF_NOT_LOCATION = -29610,
    /**I/O设置无效。*/
    WARNING_UTIL_VOTF_IO_SET_FAIL = -29611,
    /**加载配置失败。*/
    ERROR_UTIL_VOTF_CONFIGINFO_LOADCONFIG_FAIL = -29612,
    /**数据保存失败。*/
    ERROR_UTIL_VOTF_SAVE_TO_MODEL_FAIL = -29613,
    /**数据加载到页面失败。*/
    ERROR_UTIL_VOTF_UPDATE_VIEW_FAIL = -29614,
    /**转换成IP失败。*/
    WARNNING_UTIL_VOTF_CONVERT_TO_IP_FAIL = -29615,
    /**读取 IDN 参数失败。*/
    ERROR_UTIL_VOTF_READ_IDN_PARAM_FAIL = -29616,
    /**保存 IDN 参数到 Flash 中失败。*/
    ERROR_UTIL_VOTF_SAVE_IDN_PARAM_TO_FLASH_FAIL = -29617,
    /**与 IDN 通讯异常。*/
    ERROR_UTIL_VOTF_COMMUNICATION_WITH_IDN_ABNORMAL = -29618,
    /**无效输入。*/
    ERROR_UTIL_VOTF_INVALID_INPUTS = -29619,
    /**参数未保存, 是否先保存跳转?*/
    WARNING_UTIL_VOTF_PARAMETER_NOT_SAVED_1 = -29620,
    /**参数未保存, 请先保存!*/
    WARNING_UTIL_VOTF_PARAMETER_NOT_SAVED_2 = -29621,

	/*========= 视觉工具标定 [-32000, -32199] =========*/

    /**工具坐标值错误, 保存失败。*/
    ERROR_UTIL_TOOLCAL_TOOL_COORDINATE_VALUE_ERROR = -32000,
    /**存在已经修改的参数,是否保存到 flash 文件中?*/
    ERROR_UTIL_TOOLCAL_TOOL_VALUE_SAVEORNOT = -32001,

	/*========= 固定相机标定 [-32200, -32799] =========*/

    /**未找到识别物,是否重试。*/
    ERROR_UTIL_FCC_CALIB_PICTURE_RETRY = -32200,
    /**运动超时,是否重试。*/
    ERROR_UTIL_FCC_CALIB_MOVE_RETRY = -32201,
    /**获取点位错误，是否重试。*/
    ERROR_UTIL_FCC_CALIB_GET_LOC_ERROR = -32202,
    /**标定超时,请重试。*/
    ERROR_UTIL_FCC_CALIB_TIMEOUT = -32203,
    /**未获取机器人控制权限,是否获取?*/
    ERROR_UTIL_FCC_CALIB_LOGIN = -32204,
    /**协议名不规范，请检查是否有中文或除下划线外的字符。*/
    ERROR_UTIL_FCC_PROTOCOL_ILLEGAL = -32205,
    /**拍照超时。*/
    ERROR_UTIL_FCC_SOCKET_TIMEOUT = -32206,
    /**解析错误。*/
    ERROR_UTIL_FCC_SOCKET_DECODE_ERR = -32207,
    /**标定名称重复,是否继续保存。*/
    ERROR_UTIL_FCC_CALIBDATA_DUPLICATION_NAME = -32208,

	/*========= 宏语言调试器 [-32800, -32999] =========*/

    /**指令名称重复。*/
    ERROR_UTIL_MACRO_ERR_BUTTON_NAME = -32800,
    /**没有可运行指令。*/
    ERROR_UTIL_MACRO_WARN_COMM = -32801,
    /**执行失败。*/
    ERROR_UTIL_MACRO_ERR_FAIL = -32802,

	/*========= 数据采集分析器 [-33000, -33199] =========*/

    /**数据采集失败。*/
    ERROR_UTIL_DATALOGGER_COLLECTION = -33000,
    /**请输入正确的采集频率。*/
    WARNING_UTIL_DATALOGGER_FREQ = -33001,
    /**采集的数据不能超过24个。*/
    WARNING_UTIL_DATALOGGER_COUNT_COMM = -33002,
    /**采集的数据不能超过16个。*/
    WARNING_UTIL_DATALOGGER_COUNT_CELL = -33003,
    /**打开失败，由于数据项目超过限制数目。*/
    ERROR_UTIL_DATALOGGER_OPEN_FILE_MAX = -33004,
    /**加载数据记录文件失败。*/
    ERROR_UTIL_DATALOGGER_LOAD_FILE = -33005,
    /**采样时间间隔小于允许的最小值*/
    ERROR_UTIL_DATALOGGER_FREQ_MIN = -33006,
    /**连接远程设备失败！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_CONNECT_REMOTE_DEVICE = -33007,
    /**保存数据记录文件失败！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_SAVE_DATALOGGER = -33008,
    /**IP地址格式错误！*/
    ERROR_UTIL_DATALOGGER_IP_ADDR_FORMAT_ERROR = -33009,
    /**写文件失败, 停止采集！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_WRITE_FILE = -33010,
    /**FTP 拷贝文件到本地失败！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_COPY_FILE_TO_LOCAL = -33011,
    /**采集失败，网络连接异常！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_COLLECTION_CONNECTION_IS_ABNORMAL = -33012,
    /**请选择数据文件保存的文件夹路径！*/
    WARNING_UTIL_DATALOGGER_PLEASE_SELECT_THE_FOLDER_PATH_TO_SAVE = -33013,
    /**连接到 {0} 服务器失败！*/
    ERROR_UTIL_DATALOGGER_FAIL_TO_CONNECT_SERVER = -33014,
    /**{0}节点采集中, 请稍候再试。*/
    ERROR_UTIL_DATALOGGER_NODE_COLLECTION_TRY_AGAIN_LATER = -33015,
    /**此控制器已经在数据采集中。*/
    ERROR_UTIL_DATALOGGER_CONTROLLER_ALREADY_ACQUISITION = -33016,
    /**请输入正确的采集时间间隔。*/
    WARNING_UTIL_DATALOGGER_PLEASE_ENTER_CORRECT_INTERVAL = -33017,
    /**请选择触发的条件。*/
    WARNING_UTIL_DATALOGGER_PLEASE_SELECT_TRIGGER_CONDITION = -33018,
    /**请选择要采集的IDN。*/
    WARNING_UTIL_DATALOGGER_PLEASE_SELECT_IDN_TO_COLLECT = -33019,
    /**数据正在采集中，是否继续退出?*/
    WARNING_UTIL_DATALOGGER_DATA_IS_COLLECT_CONTINUE_TO_EXIT = -33020,
    /**请输入 IDN 号。*/
    WARNING_UTIL_DATALOGGER_PLEASE_ENTER_IDN_NUMBER = -33021,
    /**请输入 IDN 的说明。*/
    WARNING_UTIL_DATALOGGER_PLEASE_ENTER_IDN_DESC = -33022,
    /**已存在此 IDN。*/
    WARNING_UTIL_DATALOGGER_THE_IDN_ALREADY_EXISTS = -33023,
    /**只支持整型！*/
    WARNING_UTIL_DATALOGGER_ONLY_SUPPORT_INT_TYPE = -33024,
    /**加载数据失败！*/
    WARNING_UTIL_DATALOGGER_FAIL_TO_LOAD_DATA = -33025,
    /**数据文件正在下载中，退出会造成数据丢失！是否退出？*/
    WARNING_UTIL_DATALOGGER_DATA_IS_BEING_DOWNLOADED_WANT_TO_QUIT = -33026,
    /**脚本不存在！*/
    ERROR_UTIL_DATALOGGER_SCRIPT_DOES_NOT_EXIST = -33027,
    /**自定义采集命令格式有误！*/
    ERROR_UTIL_DATALOGGER_COLLECTION_COMMAND_IS_INCORRECT_ERROR = -33028,
    /**{0}采集命令已存在。*/
    ERROR_UTIL_DATALOGGER_DATALOGGER_COMMAND_EXISTS = -33029,

	/*========= 设备诊断 [-33200, -33799] =========*/

    /**是否格式化 SD 卡, 格式化后会丢失 SD 卡所有内容。*/
    WARNING_UTIL_DIAG_SD_FORMAT = -33201,
    /**{0} 版本过低, 请使用 {1}(包括) 至 {2}(不包括) 之间的版本。*/
    WARNING_UTIL_DIAG_VERSION_LOW_1 = -33202,
    /**{0} 版本过低, 请使用 {1}(包括) 以上的版本。*/
    WARNING_UTIL_DIAG_VERSION_LOW_2 = -33203,
    /**{0} 版本过高, 请使用 {1}(包括) 至 {2}(不包括) 之间的版本。*/
    WARNING_UTIL_DIAG_VERSION_LOW_3 = -33204,
    /**确定执行 SD 卡修复命令吗?*/
    WARNING_UTIL_DIAG_SURE_TO_RUN_SD_CARD_REPAIR_COMMAND = -33205,

	/*========= 开机启停配置 [-33800, -34999] =========*/

    /**配置文件修改成功，机器人断电重启生效。*/
    WARNING_UTIL_START_SUCCESS = -33800,
    /**配置文件修改失败。*/
    ERROR_UTIL_START_FAIL_FULL = -33801,
    /**配置文件修改失败,请重启机器人再试。*/
    ERROR_UTIL_START_FAIL_RESTART = -33802,

	/*========= 固件升级 [-34000, -34199] =========*/

    /**正在升级中, 禁止操作。*/
    WARNING_UTIL_UPDATE_ING = -34000,
    /**未选择升级选项。*/
    ERROR_UTIL_UPDATE_NOTHING = -34001,
    /**未找到 Boot.bin 文件。*/
    ERROR_UTIL_UPDATE_BIT = -34002,
    /**未找到 image.ub 文件。*/
    ERROR_UTIL_UPDATE_UB = -34003,
    /**未找到 Boot.bin 和 image.ub 文件。*/
    ERROR_UTIL_UPDATE_BIT_UB = -34004,
    /**未找到配置文件。*/
    ERROR_UTIL_UPDATE_FILE_NO_FOUND = -34005,
    /**配置文件版本不同。*/
    ERROR_UTIL_UPDATE_FILE_VERSION = -34006,
    /**升级 Comm 失败。*/
    ERROR_UTIL_UPDATE_COMM = -34007,
    /**升级 Cell 失败。*/
    ERROR_UTIL_UPDATE_Cell = -34008,
    /**升级配置文件失败。*/
    ERROR_UTIL_UPDATE_FILL = -34009,
    /**升级成功。*/
    WARNING_UTIL_UPDATE_SUCCESS = -34010,
    /**配置文件头部信息错误。*/
    ERROR_UTIL_UPDATE_FILE_HEAD = -34011,
    /**配置文件头部信息不同。*/
    ERROR_UTIL_UPDATE_FILE_HEAD_DIFF = -34012,
    /**固件文件名称有误，请检查。*/
    ERROR_UTIL_UPDATE_FILE_NAME_ERROR = -34013,
    /**请选择 Comm 文件夹。*/
    WARNING_PLEASE_SELECT_COMM_FOLDER = -34014,
    /**请选择 Cell 文件夹。*/
    WARNING_PLEASE_SELECT_CELL_FOLDER = -34015,
    /**备份 {0} 配置文件：{1} 失败。*/
    ERROR_BACKING_UP_THE_CONFIGURATION_FILE_FAILED = -34016,
    /**请选择空文件夹进行备份。*/
    WARNING_SELECT__EMPTY_FOLDER_FOR_BACKUP = -34017,
    /**连接 {0} 失败。*/
    ERROR_UTIL_UPDATE_FAIL_TO_CONNECT = -34018,
    /**请检查配置文件是否存在。*/
    ERROR_UTIL_CHECK_CONFIG_FILE_EXISTS = -34019,
    /**文件夹下存在多个 {0} 文件, 请只保留一份。*/
    ERROR_UTIL_EXIST_MULTIPLE_FILES = -34020,
    /**文件夹下缺少 {0} 文件。*/
    ERROR_UTIL_FOLDER_MISSING_FILE = -34021,
    /**缺少 {0} 配置文件, 请确认是否要升级？*/
    ERROR_UTIL_MISSING_FILE = -34022,
    /**文件夹为空。*/
    ERROR_UTIL_FOLDER_EMPTY = -34023,
    /**TFTP 传输错误。*/
    ERROR_UTIL_TFTP_TRANSFER_ERR = -34024,
    /**TFTP 传输超时。*/
    ERROR_UTIL_TFTP_TRANSFER_TIMEOUT = -34025,
    /**固件升级异常。*/
    ERROR_UTIL_FIRMWARE_UPGRADE_ERR = -34026,
    /**固件升级超时。*/
    ERROR_UTIL_FIRMWARE_UPGRADE_TIMEOUT = -34027,
    /**固件备份异常。*/
    ERROR_UTIL_FIRMWARE_BACKUP_ERR = -34028,
    /**固件备份超时。*/
    ERROR_UTIL_FIRMWARE_BACKUP_TIMEOUT = -34029,
    /**zip 文件命名错误。*/
    ERROR_UTIL_FIRMWARE_UPDATE_ZIP_FILE_NAME_IS_INCORRECT = -34030,
    /**缺少 {0} 文件，请检查。*/
    WARNING_UTIL_FIRMWARE_UPDATE_MISSING_FILE = -34031,
    /**请选择文件夹。*/
    WARNING_UTIL_FIRMWARE_UPDATE_SELECT_DIR = -34032,
    /**文件夹不存在。*/
    WARNING_UTIL_FIRMWARE_UPDATE_FOLDER_NOT_EXIST = -34033,
    /**解压 zip 文件失败。*/
    WARNING_UTIL_FIRMWARE_UPDATE_FAIL_TO_UNZIP_ZIP = -34034,
    /**登录异常。*/
    ERROR_UTIL_FIRMWARE_UPDATE_FAIL_TO_LOGIN_LINUX = -34035,
    /**登录超时。*/
    ERROR_UTIL_FIRMWARE_UPDATE_LOGIN_LINUX_TIMEOUT = -34036,
    /**固件 zip 文件命名有误。*/
    ERROR_UTIL_FIRMWARE_UPDATE_ZIP_FILE_NAME_IS_INCORRECTLY = -34037,
    /**未找到机器人节点信息，请使用扫描功能查询节点。*/
    ERROR_UTIL_FIRMWARE_UPDATE_NOT_FOUND_NODE_INFO = -34038,
    /**配置升级失败。*/
    ERROR_UTIL_FIRMWARE_CONFIG_UPDATE_FAILURE = -34039,
    /**配置备份失败。*/
    ERROR_UTIL_FIRMWARE_CONFIG_BACKUP_FAILURE = -34040,
    /**机器人重启超时。*/
    ERROR_UTIL_FIRMWARE_ROBOT_RESET_TIME_OUT = -34041,
    /**接收到无效信息。*/
    ERROR_UTIL_FIRMWARE_INVALID_MESSAGE_RECEIVED = -34042,
    /**文件夹路径太长。*/
    ERROR_UTIL_FIRMWARE_INVALID_FOLDER_PATH = -34043,
    /**重启超时。*/
    ERROR_UTIL_FIRMWARE_RESET_TIME_OUT = -34044,
    /**配置升级异常。*/
    ERROR_UTIL_CONFIG_UPDATE_FAIL = -34045,
    /**删除配置 "{0}" 异常。*/
    ERROR_UTIL_CONFIG_UPDATE_FAIL_TO_DELETE_CONFIG = -34046,
    /**拉取文件进行版本检查时失败*/
    ERROR_UTIL_CONFIG_UPDATE_FAIL_TO_CHECK_CONFIG_VERSION = -34047,
    /**以前的升级没有备份。*/
    WARNING_UTIL_FIRMWARE_PREVIOUS_UPGRADE_WAS_NOT_BACKED_UP = -34048,
    /**"更新"前，请先执行"下载"命令。*/
    WARNING_UTIL_FIRMWARE_BEFORE_UPDATE_RUN_DOWNLOAD_COMMAND = -34049,
    /**"备份"前，请先执行"更新"命令。*/
    WARNING_UTIL_FIRMWARE_BEFORE_BACKUP_RUN_UPDATE_COMMAND = -34050,
    /**各节点配置版本不一致。*/
    WARNING_UTIL_FIRMWARE_BEFORE_READY_NODE_VERSION_IS_INCONSISTENT = -34051,
    /**请选择机器人。*/
    WARNING_UTIL_FIRMWARE_PLEASE_SELECT_ROBOT = -34052,
    /**QS-IP 检查标志命令执行失败,固件片不支持。*/
    ERROR_UTIL_FIRMWARE_VERSION_NON_SUPPORT = -34053,
    /**请选择固件。*/
    WARNING_UTIL_FIRMWARE_SELECT_FIRMWARE_DOC = -34054,
    /**请输入正确的 IP 址址。*/
    WARNING_UTIL_FIRMWARE_PLEASE_INPUT_CORRECT_IP_ADDR = -34055,
    /**请选择文件夹或文件。*/
    WARNING_UTIL_FIRMWARE_UPDATE_SELECT_DIR_OR_FILE = -34056,
    /**请输入相同的型号与子型号数量。*/
    WARNING_UTIL_FIRMWARE_UPDATE_PLEASE_ENTER_THE_SAME_NUMBER_OF_MODELS_AND_SUBMODELS = -34057,
    /**当前输入数据格式不匹配，请按要求调整后重试。*/
    ERROR_UTIL_FIRMWARE_UPDATE_INPUT_DATA_FORMAT_DOES_NOT_MATCH = -34058,
    /**生成 QS-IP 请求失败。*/
    ERROR_UTIL_FIRMWARE_UPDATE_FAIL_TO_GEN_QSIP_REQUEST = -34059,
    /**缺失配置文件: {0}。*/
    ERROR_UTIL_FIRMWARE_UPDATE_MISSING_CONFIG_FILE = -34060,
    /**目标目录不可为 "{0}"。*/
    WARNING_UTIL_FIRMWARE_UPDATE_TARGET_DIRECTORY_CANNOT_BE_UPDATE_CONFIG = -34061,
    /**默认配置不能进行更新操作。*/
    WARNING_UTIL_FIRMWARE_UPDATE_DEFAUT_CONFIG_CANNOT_BE_UPDATED = -34062,
    /**请选择与固件匹配的固件进行升级。*/
    WARNING_UTIL_FIRMWARE_UPDATE_PLEASE_SELECT_MATCHED_FIRMWARE = -34063,
    /**请选择配置。*/
    WARNING_UTIL_FIRMWARE_UPDATE_PLEASE_SELECT_CONFIGURATION = -34064,
    /**"备份"前，请先执行"重启"命令。*/
    WARNING_UTIL_FIRMWARE_BEFORE_BACKUP_RUN_RESET_COMMAND = -34065,
    /** 
        type: ERROR
        message_cn: 缺少配置文件: {0}。
        message_en: Missing configuration file: {0}.
        handle_cn: 请检查配置文件是否存在。
        handle_en: Please check if the configuration file exists.
    */
    ERROR_UTIL_MISSING_CONFIG_FILE = -34066,
    /** 
        type: ERROR
        message_cn: 配置文件夹不可命名为 "Syscfg"。
        message_en: configuration file folder cannot be named "Syscfg".
        handle_cn: 请修改配置文件夹名称为其他名称。
        handle_en: Please change the configuration file folder name.
    */
    ERROR_UTIL_CONFIG_FILE_FOLDER_NAME_IS_INVALID = -34067,

	/*========= 模组电池更换引导 [-34200, -34399] =========*/

    /**多圈电压欠压警告。*/
    WARNING_UTIL_BW_ENCODER_BATTERY_LOW = -34200,
    /**多圈电压掉电警告。*/
    WARNING_UTIL_BW_ENCODER_BATTERY_POWERDOWN = -34201,
    /**多圈编码器位置错误。*/
    WARNING_UTIL_BW_ENCODER_POSITITON_ERROR = -34202,
    /**多圈电池重置告警。*/
    WARNING_UTIL_BW_ENCODER_BATTERY_RESET = -34203,

	/*========= 用户控件配置 [-34400, -34599] =========*/

    /**名称不能为空。*/
    WARNING_UTIL_NAME_IS_EMPTY = -34400,

	/*========= EMI Utility [-34600, -39999] =========*/

    /**EMI使能开启失败。*/
    ERROR_UTIL_EMI_FAILTOENABLE = -34600,
    /**上传文件失败, 请检查目录: {0}。*/
    ERROR_UTIL_EMI_FAIL_TO_UPLOADFILE = -34601,
    /**请输入离线文件目录。*/
    WARNING_UTIL_EMI_FILEPATH_ISEMPTY = -34602,

} ErrorCode;



/**
 * 异常信息结构
 */
struct ROBOT_SDK_API ExceptionInfo {
	// 异常编号
	int code; 
	// 异常等级
	std::string level;
	// 信息列表
	std::vector<std::string> messages;

    /**
     * 从 xml 加载异常信息
     * @param controller 控制器对象，可选，用于获取 Pallas 文件系统异常信息
     * @param lang_list 语言列表
     * @param resource_path xml 文件路径，默认 ERROR_INFO_XML_PATH
     */
    static void load_exception_data (Controller* controller, std::vector<std::string> lang_list, std::string resource_path = "");

	/**
	 * 获取异常信息
	 * @param code 异常编号
	 * @param lang 语言，en 或 zh
	 * @return 异常信息
	 */
	static std::string get_message(ErrorCode code, std::string lang);

    /**
     * 获取异常等级
     * @param code 异常编号
     * @return 异常等级
     */
    static std::string get_error_level(ErrorCode code);

};

#ifdef __cplusplus
}
#endif
#endif // ERROR_CODE_H
