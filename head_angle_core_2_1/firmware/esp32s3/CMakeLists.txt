# Dự án ESP-IDF cho ESP32-S3 (cần ESP-IDF v5.2 trở lên; chưa biên dịch thử trong môi trường tạo gói này).
cmake_minimum_required(VERSION 3.16)
# Dùng lại lõi C ở thư mục c/components (không sao chép)
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../c/components")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(hap_firmware)
