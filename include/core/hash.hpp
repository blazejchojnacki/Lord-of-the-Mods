/**
 * @file include/core/hash.hpp
 * @brief Native XXH3-64 buffer, streaming file, and incremental hashing utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <span>
#include <string>

namespace lotm::core {

    using HashProgressCallback = std::function<void(std::uint64_t bytes_read, std::uint64_t total_bytes)>;
    using HashCancelCallback = std::function<bool()>;

    inline constexpr std::size_t kDefaultHashChunkSize = 4U * 1024U * 1024U;
    inline constexpr std::size_t kMaxHashChunkSize = 64U * 1024U * 1024U;

    /**
     * @brief Computes the unseeded 64-bit XXH3 digest of an in-memory byte span.
     */
    [[nodiscard]] std::uint64_t xxh3_64(std::span<const std::byte> data) noexcept;

    /**
     * @brief Streams a file sequentially through Win32 I/O and computes its 64-bit XXH3 digest.
     *
     * @throws std::invalid_argument If `chunk_size` is 0 or exceeds `kMaxHashChunkSize`, or `path` is empty/contains NUL.
     * @throws HashCancelledError If `is_cancelled` returns true before or during streaming.
     * @throws IoError If the path is a directory or any Win32 file open, stat, or read call fails.
     */
    [[nodiscard]] std::uint64_t xxh3_64_file(
        const std::filesystem::path& path,
        std::size_t chunk_size = kDefaultHashChunkSize,
        const HashProgressCallback& on_progress = {},
        const HashCancelCallback& is_cancelled = {}
    );

    /**
     * @brief Formats a 64-bit XXH3 digest as a 16-character lowercase hexadecimal string.
     */
    [[nodiscard]] std::string format_xxh3_64(std::uint64_t digest);

    /**
     * @brief Incremental streaming XXH3-64 hasher for single-pass hash-on-copy transfers.
     */
    class Xxh3_64Hasher {
    public:
        Xxh3_64Hasher();
        ~Xxh3_64Hasher() noexcept;

        Xxh3_64Hasher(const Xxh3_64Hasher& other);
        Xxh3_64Hasher& operator=(const Xxh3_64Hasher& other);

        Xxh3_64Hasher(Xxh3_64Hasher&& other) noexcept;
        Xxh3_64Hasher& operator=(Xxh3_64Hasher&& other) noexcept;

        /**
         * @brief Feeds additional bytes into the running XXH3-64 state.
         */
        void update(std::span<const std::byte> data) noexcept;

        /**
         * @brief Returns the current 64-bit XXH3 digest without mutating the internal state.
         */
        [[nodiscard]] std::uint64_t digest() const noexcept;

        /**
         * @brief Returns the current digest formatted as 16 lowercase hexadecimal characters.
         */
        [[nodiscard]] std::string hexdigest() const;

        /**
         * @brief Resets the internal state to the initial empty-input state.
         */
        void reset() noexcept;

        /**
         * @brief Returns an independent clone of the current hasher state.
         */
        [[nodiscard]] Xxh3_64Hasher copy() const;

    private:
        struct Impl;
        std::unique_ptr<Impl> impl_;
    };

} // namespace lotm::core
