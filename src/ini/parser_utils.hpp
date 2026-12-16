/**
 * @file src/ini/parser_utils.hpp
 * @brief Internal shared utilities, I/O wrappers, and string helpers for INI parser components.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/string_utils.hpp>
#include <core/text_utils.hpp>
#include "ini/ast.hpp"

#include <filesystem>
#include <string>
#include <string_view>

namespace lotm::ini::detail {

    /**
     * @brief Case-insensitive suffix check.
     */
    using lotm::core::ends_with_ci;

    /**
     * @brief Shared view-joining and text/comment combining helpers.
     */
    using lotm::core::join_views;
    using lotm::core::combine_text_and_comment;

    /**
     * @brief Validates if a file extension is recognized (.ini, .inc).
     */
    [[nodiscard]] constexpr bool is_supported_config_ext(std::string_view path) noexcept {
        return ends_with_ci(path, ".ini") || ends_with_ci(path, ".inc");
    }

    /**
     * @brief Ensures a raw file view is valid UTF-8, detecting BOM/UTF-16/CP1252,
     *        and translating core exceptions into INI domain exceptions.
     */
    [[nodiscard]] inline std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        lotm::core::TextEncoding* detected_encoding = nullptr,
        lotm::core::SourceTextMetadata* detected_metadata = nullptr
    ) {
        try {
            return lotm::core::prepare_utf8_view(
                raw_view, transcoded_storage, MAX_INI_FILE_SIZE, detected_encoding, detected_metadata
            );
        }
        catch (const lotm::core::FileSizeLimitError& err) {
            throw IniSecurityError(err.what());
        }
        catch (const lotm::core::BoundsError& err) {
            throw IniSecurityError(err.what());
        }
        catch (const lotm::core::IoError& err) {
            throw IniIoError(err.what());
        }
        catch (const lotm::core::CoreError& err) {
            throw IniParseError(err.what());
        }
    }

    /**
     * @brief Thin INI-domain wrapper around lotm::core::MMapFile translating CoreError into INI domain exceptions.
     */
    class MMapFile {
    public:
        explicit MMapFile(const std::filesystem::path& path)
            : inner_(open_checked(path)) {
        }

        MMapFile(const MMapFile&) = delete;
        MMapFile& operator=(const MMapFile&) = delete;

        MMapFile(MMapFile&&) noexcept = default;
        MMapFile& operator=(MMapFile&&) noexcept = default;

        [[nodiscard]] std::string_view view() const noexcept {
            return inner_.view();
        }

    private:
        [[nodiscard]] static lotm::core::MMapFile open_checked(const std::filesystem::path& path) {
            try {
                return lotm::core::MMapFile(path, MAX_INI_FILE_SIZE);
            }
            catch (const lotm::core::FileSizeLimitError& err) {
                throw IniSecurityError(err.what());
            }
            catch (const lotm::core::IoError& err) {
                throw IniIoError(err.what());
            }
            catch (const lotm::core::CoreError& err) {
                throw IniParseError(err.what());
            }
        }

        lotm::core::MMapFile inner_;
    };

} // namespace lotm::ini::detail
