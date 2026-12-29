#pragma once

#ifdef _WIN32
	#ifdef ROBOTSDK_STATIC
		#define ROBOT_SDK_API
	#else
		#ifdef ROBOTSDK_EXPORTS
			#define ROBOT_SDK_API __declspec(dllexport)
		#else
			#define ROBOT_SDK_API __declspec(dllimport)
		#endif
	#endif
#else
	#ifdef ROBOTSDK_STATIC
		#define ROBOT_SDK_API __attribute__((visibility("hidden")))
	#else
    	#define ROBOT_SDK_API __attribute__((visibility("default")))
	#endif
#endif


// 通用版本宏定义
#define STRINGIFY(x) #x
#define TO_STRING(x) STRINGIFY(x)

// 版本字符串生成器宏
#define VERSION_STRING(major, minor, patch) \
	TO_STRING(major) "." TO_STRING(minor) "." TO_STRING(patch)

// 版本数值生成器宏（用于比较）
#define VERSION_NUMBER(major, minor, patch) \
    ((major << 24) | (minor << 16) | patch)
