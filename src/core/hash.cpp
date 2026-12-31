/**
 * @file src/core/hash.cpp
 * @brief Implementation of vendored XXH3-64 hashing and sequential Win32 streaming file reads.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <core/exceptions.hpp>
#include <core/hash.hpp>
#include <core/path_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <new>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

// Windows specific. Change for POSIX
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#pragma warning(push, 0)
#define XXH_INLINE_ALL
#include <xxhash.h>
#pragma warning(pop)

namespace lotm::core {

    namespace {

        class ScopedWin32Handle {
        public:
            explicit ScopedWin32Handle(HANDLE handle) noexcept : handle_(handle) {}

            ~ScopedWin32Handle() noexcept {
                // Windows specific. Change for POSIX
                if (handle_ != INVALID_HANDLE_VALUE && handle_ != nullptr) {
                    CloseHandle(handle_);
                }
            }

            ScopedWin32Handle(const ScopedWin32Handle&) = delete;
            ScopedWin32Handle& operator=(const ScopedWin32Handle&) = delete;

            [[nodiscard]] HANDLE get() const noexcept { return handle_; }

        private:
            HANDLE handle_{ INVALID_HANDLE_VALUE };
        };

        class ScopedXxh3State {
        public:
            ScopedXxh3State() : state_(XXH3_createState()) {
                if (state_ == nullptr) {
                    throw std::bad_alloc();
                }
                XXH3_64bits_reset(state_);
            }

            ~ScopedXxh3State() noexcept {
                if (state_ != nullptr) {
                    XXH3_freeState(state_);
                }
            }

            ScopedXxh3State(const ScopedXxh3State&) = delete;
            ScopedXxh3State& operator=(const ScopedXxh3State&) = delete;

            [[nodiscard]] XXH3_state_t* get() const noexcept { return state_; }

        private:
            XXH3_state_t* state_{ nullptr };
        };

        [[nodiscard]] std::wstring normalize_win32_extended_path(const std::filesystem::path& path) {
            const std::wstring& raw = path.native();
            if (raw.empty() || raw.find(L'\0') != std::wstring::npos) {
                throw std::invalid_argument("Hash file path cannot be empty or contain NUL characters.");
            }

            if (raw.starts_with(L"\\\\?\\") || raw.starts_with(L"\\\\.\\")) {
                return raw;
            }

            // Windows specific. Change for POSIX
            std::wstring full(MAX_PATH, L'\0');
            for (;;) {
                const DWORD needed = GetFullPathNameW(
                    raw.c_str(),
                    static_cast<DWORD>(full.size()),
                    full.data(),
                    nullptr
                );
                if (needed == 0u) {
                    const DWORD err = GetLastError();
                    throw IoError(
                        "Failed to resolve full path for hashing: " + to_utf8(path),
                        static_cast<std::uint32_t>(err)
                    );
                }
                if (needed < full.size()) {
                    full.resize(needed);
                    break;
                }
                full.resize(static_cast<std::size_t>(needed) + 1u);
            }

            if (full.starts_with(L"\\\\?\\") || full.starts_with(L"\\\\.\\")) {
                return full;
            }
            if (full.starts_with(L"\\\\")) {
                return L"\\\\?\\UNC\\" + full.substr(2u);
            }
            return L"\\\\?\\" + full;
        }

        [[nodiscard]] std::wstring strip_extended_prefix(std::wstring_view path) {
            if (path.starts_with(L"\\\\?\\UNC\\")) {
                return L"\\\\" + std::wstring(path.substr(8u));
            }
            if (path.starts_with(L"\\\\?\\")) {
                return std::wstring(path.substr(4u));
            }
            return std::wstring(path);
        }

        [[nodiscard]] bool is_reparse_target_directory(const std::wstring& win_path) noexcept {
            // Windows specific. Change for POSIX
            HANDLE target_handle = CreateFileW(
                win_path.c_str(),
                0u,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                nullptr,
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS,
                nullptr
            );
            if (target_handle != INVALID_HANDLE_VALUE) {
                const ScopedWin32Handle scoped_target{ target_handle };
                BY_HANDLE_FILE_INFORMATION info{};
                return GetFileInformationByHandle(scoped_target.get(), &info) != 0 &&
                    (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0u;
            }

            // File symlinks targeting directories fail CreateFileW even with FILE_FLAG_BACKUP_SEMANTICS;
            // resolve symlink hops directly via FSCTL_GET_REPARSE_POINT.
            try {
                std::filesystem::path current(win_path);
                constexpr std::size_t kMaxSymlinkHops = 32u;
                for (std::size_t hop = 0u; hop < kMaxSymlinkHops; ++hop) {
                    std::error_code sym_ec;
                    std::filesystem::path next = std::filesystem::read_symlink(current, sym_ec);
                    if (sym_ec || next.empty()) {
                        return false;
                    }
                    const std::wstring& next_native = next.native();
                    if (next_native.starts_with(L"\\??\\UNC\\")) {
                        next = std::filesystem::path(L"\\\\?\\UNC\\" + next_native.substr(8u));
                    }
                    else if (next_native.starts_with(L"\\??\\")) {
                        next = std::filesystem::path(L"\\\\?\\" + next_native.substr(4u));
                    }
                    if (next.is_relative()) {
                        const std::filesystem::path parent(
                            strip_extended_prefix(current.parent_path().native())
                        );
                        current = std::filesystem::path(normalize_win32_extended_path(parent / next));
                    }
                    else {
                        current = std::filesystem::path(normalize_win32_extended_path(next));
                    }
                    const DWORD next_attrs = GetFileAttributesW(current.c_str());
                    if (next_attrs == INVALID_FILE_ATTRIBUTES) {
                        return false;
                    }
                    if ((next_attrs & FILE_ATTRIBUTE_DIRECTORY) != 0u) {
                        return true;
                    }
                    if ((next_attrs & FILE_ATTRIBUTE_REPARSE_POINT) == 0u) {
                        return false;
                    }
                }
            }
            catch (...) {
                return false;
            }
            return false;
        }

    } // namespace

    struct Xxh3_64Hasher::Impl {
        XXH3_state_t* state{ nullptr };

        Impl() : state(XXH3_createState()) {
            if (state == nullptr) {
                throw std::bad_alloc();
            }
            XXH3_64bits_reset(state);
        }

        explicit Impl(const Impl& other) : state(XXH3_createState()) {
            if (state == nullptr) {
                throw std::bad_alloc();
            }
            XXH3_copyState(state, other.state);
        }

        ~Impl() noexcept {
            if (state != nullptr) {
                XXH3_freeState(state);
            }
        }

        Impl& operator=(const Impl&) = delete;
    };

    std::uint64_t xxh3_64(std::span<const std::byte> data) noexcept {
        if (data.empty()) {
            return static_cast<std::uint64_t>(XXH3_64bits("", 0u));
        }
        return static_cast<std::uint64_t>(XXH3_64bits(data.data(), data.size()));
    }

    std::uint64_t xxh3_64_file(
        const std::filesystem::path& path,
        std::size_t chunk_size,
        const HashProgressCallback& on_progress,
        const HashCancelCallback& is_cancelled
    ) {
        if (chunk_size == 0u || chunk_size > kMaxHashChunkSize) {
            throw std::invalid_argument(
                "chunk_size must be between 1 and " + std::to_string(kMaxHashChunkSize) + " bytes."
            );
        }

        if (is_cancelled && is_cancelled()) {
            throw HashCancelledError("File hashing cancelled.");
        }

        const std::wstring win_path = normalize_win32_extended_path(path);

        // Windows specific. Change for POSIX
        const DWORD attrs = GetFileAttributesW(win_path.c_str());
        if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0u) {
            throw IoError("Path is a directory: " + to_utf8(path), 0u, true);
        }

        HANDLE raw_handle = CreateFileW(
            win_path.c_str(),
            GENERIC_READ,
            FILE_SHARE_READ,
            nullptr,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN,
            nullptr
        );
        if (raw_handle == INVALID_HANDLE_VALUE) {
            const DWORD err = GetLastError();
            if (err == ERROR_ACCESS_DENIED &&
                attrs != INVALID_FILE_ATTRIBUTES &&
                (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0u &&
                is_reparse_target_directory(win_path)) {
                throw IoError("Path is a directory: " + to_utf8(path), 0u, true);
            }
            throw IoError(
                "Failed to open file for hashing: " + to_utf8(path),
                static_cast<std::uint32_t>(err)
            );
        }
        const ScopedWin32Handle file_handle{ raw_handle };

        LARGE_INTEGER size_li{};
        if (!GetFileSizeEx(file_handle.get(), &size_li) || size_li.QuadPart < 0) {
            const DWORD err = GetLastError();
            throw IoError(
                "Failed to query file size for hashing: " + to_utf8(path),
                static_cast<std::uint32_t>(err)
            );
        }
        const auto total_bytes = static_cast<std::uint64_t>(size_li.QuadPart);

        ScopedXxh3State state{};

        if (total_bytes == 0u) {
            if (is_cancelled && is_cancelled()) {
                throw HashCancelledError("File hashing cancelled.");
            }
            if (on_progress) {
                on_progress(0u, 0u);
            }
            return static_cast<std::uint64_t>(XXH3_64bits_digest(state.get()));
        }

        const auto buf_size = static_cast<std::size_t>(
            (std::min<std::uint64_t>)(chunk_size, total_bytes)
        );
        std::vector<std::byte> buffer(buf_size);

        std::uint64_t bytes_read_total = 0u;
        for (;;) {
            if (is_cancelled && is_cancelled()) {
                throw HashCancelledError("File hashing cancelled.");
            }

            DWORD bytes_read_now = 0u;
            const BOOL ok = ReadFile(
                file_handle.get(),
                buffer.data(),
                static_cast<DWORD>(buffer.size()),
                &bytes_read_now,
                nullptr
            );
            if (!ok) {
                const DWORD err = GetLastError();
                throw IoError(
                    "Failed to read file while hashing: " + to_utf8(path),
                    static_cast<std::uint32_t>(err)
                );
            }
            if (bytes_read_now == 0u) {
                break;
            }

            XXH3_64bits_update(state.get(), buffer.data(), static_cast<std::size_t>(bytes_read_now));
            bytes_read_total += static_cast<std::uint64_t>(bytes_read_now);
            if (on_progress) {
                on_progress(bytes_read_total, total_bytes);
            }
        }

        return static_cast<std::uint64_t>(XXH3_64bits_digest(state.get()));
    }

    std::string format_xxh3_64(std::uint64_t digest) {
        static constexpr char kHexDigits[] = "0123456789abcdef";
        std::string out(16u, '0');
        for (std::size_t i = 0u; i < 16u; ++i) {
            const unsigned shift = static_cast<unsigned>((15u - i) * 4u);
            out[i] = kHexDigits[(digest >> shift) & 0xFu];
        }
        return out;
    }

    Xxh3_64Hasher::Xxh3_64Hasher() : impl_(std::make_unique<Impl>()) {}

    Xxh3_64Hasher::~Xxh3_64Hasher() noexcept = default;

    Xxh3_64Hasher::Xxh3_64Hasher(const Xxh3_64Hasher& other)
        : impl_(other.impl_ ? std::make_unique<Impl>(*other.impl_) : std::make_unique<Impl>()) {}

    Xxh3_64Hasher& Xxh3_64Hasher::operator=(const Xxh3_64Hasher& other) {
        if (this != &other) {
            if (!impl_) {
                impl_ = std::make_unique<Impl>();
            }
            if (other.impl_) {
                XXH3_copyState(impl_->state, other.impl_->state);
            }
            else {
                XXH3_64bits_reset(impl_->state);
            }
        }
        return *this;
    }

    Xxh3_64Hasher::Xxh3_64Hasher(Xxh3_64Hasher&& other) noexcept = default;

    Xxh3_64Hasher& Xxh3_64Hasher::operator=(Xxh3_64Hasher&& other) noexcept = default;

    void Xxh3_64Hasher::update(std::span<const std::byte> data) noexcept {
        if (impl_ && !data.empty()) {
            XXH3_64bits_update(impl_->state, data.data(), data.size());
        }
    }

    std::uint64_t Xxh3_64Hasher::digest() const noexcept {
        if (!impl_) {
            return static_cast<std::uint64_t>(XXH3_64bits("", 0u));
        }
        return static_cast<std::uint64_t>(XXH3_64bits_digest(impl_->state));
    }

    std::string Xxh3_64Hasher::hexdigest() const {
        return format_xxh3_64(digest());
    }

    void Xxh3_64Hasher::reset() noexcept {
        if (impl_) {
            XXH3_64bits_reset(impl_->state);
        }
    }

    Xxh3_64Hasher Xxh3_64Hasher::copy() const {
        return Xxh3_64Hasher(*this);
    }

} // namespace lotm::core
