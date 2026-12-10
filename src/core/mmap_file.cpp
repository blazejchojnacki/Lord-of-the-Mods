/**
 * @file src/core/mmap_file.cpp
 * @brief Implementation of Win32 RAII memory-mapped read-only file ingestion.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/path_utils.hpp>

#include <cstdint>
#include <filesystem>
#include <utility>

 // Windows specific. Change for POSIX
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

namespace lotm::core {

    MMapFile::MMapFile(const std::filesystem::path& path, std::size_t max_file_size) {
        // Windows specific. Change for POSIX
        HANDLE hFile = CreateFileW(
            path.c_str(),
            GENERIC_READ,
            FILE_SHARE_READ,
            nullptr,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            nullptr
        );
        if (hFile == INVALID_HANDLE_VALUE) {
            throw IoError("Failed to open file for mapping: " + to_utf8(path));
        }
        file_handle_ = hFile;

        LARGE_INTEGER size;
        if (!GetFileSizeEx(hFile, &size)) {
            release();
            throw IoError("Failed to get file size: " + to_utf8(path));
        }
        if (size.QuadPart < 0 || static_cast<std::uintmax_t>(size.QuadPart) > max_file_size) {
            release();
            throw FileSizeLimitError("Security abort: File size exceeds maximum allowed size: " + to_utf8(path));
        }
        size_ = static_cast<std::size_t>(size.QuadPart);

        if (size_ > 0) {
            HANDLE hMap = CreateFileMappingW(
                hFile,
                nullptr,
                PAGE_READONLY,
                0,
                0,
                nullptr
            );
            if (hMap == nullptr) {
                release();
                throw IoError("Failed to create file mapping: " + to_utf8(path));
            }
            map_handle_ = hMap;

            data_ = static_cast<const char*>(MapViewOfFile(
                hMap,
                FILE_MAP_READ,
                0,
                0,
                0
            ));
            if (data_ == nullptr) {
                release();
                throw IoError("Failed to map view of file: " + to_utf8(path));
            }
        }
    }

    MMapFile::~MMapFile() noexcept {
        release();
    }

    MMapFile::MMapFile(MMapFile&& other) noexcept
        : size_(std::exchange(other.size_, 0)),
        data_(std::exchange(other.data_, nullptr)),
        file_handle_(std::exchange(other.file_handle_, nullptr)),
        map_handle_(std::exchange(other.map_handle_, nullptr)) {
    }

    MMapFile& MMapFile::operator=(MMapFile&& other) noexcept {
        if (this != &other) {
            release();
            size_ = std::exchange(other.size_, 0);
            data_ = std::exchange(other.data_, nullptr);
            file_handle_ = std::exchange(other.file_handle_, nullptr);
            map_handle_ = std::exchange(other.map_handle_, nullptr);
        }
        return *this;
    }

    void MMapFile::release() noexcept {
        // Windows specific. Change for POSIX
        if (data_ != nullptr) {
            UnmapViewOfFile(const_cast<char*>(data_));
            data_ = nullptr;
        }
        if (map_handle_ != nullptr) {
            CloseHandle(static_cast<HANDLE>(map_handle_));
            map_handle_ = nullptr;
        }
        if (file_handle_ != nullptr && file_handle_ != INVALID_HANDLE_VALUE) {
            CloseHandle(static_cast<HANDLE>(file_handle_));
            file_handle_ = nullptr;
        }
        size_ = 0;
    }

} // namespace lotm::core
