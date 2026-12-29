/*
 * PallasException.h
 *
 *  Created on: 2025-4-8
 *      Author: 0590
 */

#ifndef ROBOTSDK_PALLASEXCEPTION_H_
#define ROBOTSDK_PALLASEXCEPTION_H_

#include <exception>
#include <string>
#include <sstream>
#include <iomanip>
#include "RobotTypes.h"
#include "ExportMacros.h"
#include "ErrorCode.h"

enum class ExceptionLevel {
	Success = 0,
	Warning = 1,
	Error 	= 2,
	Serious = 3,
	Fatal 	= 4
};

class ROBOT_SDK_API PallasException : public std::exception {
public:
	PallasException() = default;
	PallasException(int controller_id,
					int id,
					ExceptionLevel level,
					const std::string& file,
					int line,
					const std::string& function,
					const char* format, ...);
	~PallasException() override = default;

    const char* what() const noexcept override;
    int get_id() const noexcept;
    ExceptionLevel get_level() const noexcept;
    const std::string& get_message() const noexcept;
    const std::string& get_file() const noexcept;
    int get_line() const noexcept;
    const std::string& get_function() const noexcept;

    static ExceptionLevel string_to_level(const std::string& str);

private:
    void format_full_message();
    std::string level_to_string(ExceptionLevel level) const;
    LogLevel exception_to_log_level(ExceptionLevel level) const;

    int m_id = 0;
    ExceptionLevel m_level = ExceptionLevel::Success;
    std::string m_file = "";
    int m_line = 0;
    std::string m_function = "";
    std::string m_msg = "";
    std::string m_fullMsg = "";
};

#define THROW_PALLAS_EXCEPTION(controller_id, error_id, level, ...) \
    throw PallasException(controller_id, error_id, level, __FILE__, __LINE__, __func__, __VA_ARGS__)

#define THROW_PALLAS_ERROR(controller_id, error_id, ...) \
    throw PallasException(controller_id, error_id, ExceptionLevel::Error, __FILE__, __LINE__, __func__, __VA_ARGS__)

#endif /* ROBOTSDK_PALLASEXCEPTION_H_ */
