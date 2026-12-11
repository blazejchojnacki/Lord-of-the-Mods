/**
 * @file tools/ini_validator.cpp
 * @brief Standalone CLI verification and throughput benchmark tool for lotm::ini on SAGE datasets.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "ini/parser.hpp"
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>
#include <lua/dialect.hpp>

#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

namespace {

    bool is_config_file(const fs::path& path) {
        const std::string ext = lotm::core::to_utf8(path.extension());
        return lotm::core::iequals_ascii(ext, ".ini") ||
            lotm::core::iequals_ascii(ext, ".inc");
    }

    void print_usage() {
        std::cerr << "Usage: lotm_ini_validator <path-to-ini-folder-or-file> "
            "[--strict] [--check-roundtrip] [--canonical] [--format-scripts] "
            "[--skip-scripts] [--lua-version <ver>] [--iterations <N>] [-o <output-file>]\n";
    }

    bool parse_positive_size(std::string_view text, std::size_t& out_value) noexcept {
        if (text.empty()) {
            return false;
        }
        std::size_t parsed = 0;
        const char* begin = text.data();
        const char* end = text.data() + text.size();
        const auto [ptr, ec] = std::from_chars(begin, end, parsed);
        if (ec != std::errc{} || ptr != end || parsed < 1) {
            return false;
        }
        out_value = parsed;
        return true;
    }

} // namespace

int main(int argc, char* argv[]) {
    if (argc < 2) {
        print_usage();
        return EXIT_FAILURE;
    }

    const fs::path target = lotm::core::utf8_to_path(argv[1]);
    bool strict = false;
    bool check_roundtrip = false;
    bool canonical = false;
    bool format_scripts = false;
    bool skip_scripts = false;
    lotm::lua::LuaDialectId lua_dialect = lotm::lua::DEFAULT_LUA_DIALECT;
    std::size_t iterations = 1;
    fs::path output_path;

    for (int i = 2; i < argc; ++i) {
        const std::string_view arg{ argv[i] };
        if (arg == "--strict") {
            strict = true;
        }
        else if (arg == "--check-roundtrip") {
            check_roundtrip = true;
        }
        else if (arg == "--canonical") {
            canonical = true;
        }
        else if (arg == "--format-scripts") {
            format_scripts = true;
        }
        else if (arg == "--skip-scripts") {
            skip_scripts = true;
        }
        else if (arg == "--lua-version") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --lua-version requires a Lua dialect/version argument.\n";
                print_usage();
                return EXIT_FAILURE;
            }
            const std::string_view ver_arg{ argv[++i] };
            const auto parsed_dialect = lotm::lua::parse_dialect_id(ver_arg);
            if (!parsed_dialect.has_value()) {
                std::cerr << "Error: Unsupported Lua version/dialect '" << ver_arg << "'.\n";
                return EXIT_FAILURE;
            }
            lua_dialect = *parsed_dialect;
        }
        else if (arg == "--iterations") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --iterations requires a positive integer argument.\n";
                print_usage();
                return EXIT_FAILURE;
            }
            if (!parse_positive_size(argv[++i], iterations)) {
                std::cerr << "Error: --iterations must be an integer >= 1 (got '" << argv[i] << "').\n";
                return EXIT_FAILURE;
            }
        }
        else if (arg == "-o" || arg == "--output") {
            if (i + 1 >= argc) {
                std::cerr << "Error: " << arg << " requires an output file path.\n";
                print_usage();
                return EXIT_FAILURE;
            }
            output_path = lotm::core::utf8_to_path(argv[++i]);
        }
        else {
            std::cerr << "Error: Unknown argument: " << arg << '\n';
            print_usage();
            return EXIT_FAILURE;
        }
    }

    if (!fs::exists(target)) {
        std::cerr << "Error: Target path does not exist: " << lotm::core::to_utf8(target) << '\n';
        return EXIT_FAILURE;
    }

    std::vector<fs::path> files;
    if (fs::is_regular_file(target)) {
        files.push_back(target);
    }
    else {
        std::error_code ec;
        for (const auto& entry : fs::recursive_directory_iterator(
            target,
            fs::directory_options::skip_permission_denied,
            ec
        )) {
            if (entry.is_regular_file(ec) && is_config_file(entry.path())) {
                files.push_back(entry.path());
            }
        }
    }

    std::ranges::sort(files);

    std::vector<std::uintmax_t> file_sizes;
    file_sizes.reserve(files.size());
    for (const auto& file_path : files) {
        std::error_code sz_ec;
        const auto fsize = fs::file_size(file_path, sz_ec);
        file_sizes.push_back(sz_ec ? 0 : fsize);
    }

    if (!output_path.empty() && files.size() != 1) {
        std::cerr << "Warning: -o/--output only writes when validating a single file (found "
            << files.size() << " files); ignoring output path.\n";
    }

    lotm::ini::IniFormatOptions format_opts = canonical
        ? lotm::ini::IniFormatOptions::canonical()
        : lotm::ini::IniFormatOptions{};
    if (format_scripts) {
        format_opts.format_scripts = true;
    }
    if (format_opts.format_scripts && lua_dialect != lotm::lua::DEFAULT_LUA_DIALECT) {
        lotm::lua::LuaFormatOptions lua_opts;
        lua_opts.indent = format_opts.indent;
        lua_opts.normalize_comments = format_opts.normalize_comments;
        lua_opts.coalesce_blank_lines = format_opts.coalesce_blank_lines;
        lua_opts.allow_ini_comments = true;
        lua_opts.dialect = lua_dialect;
        format_opts.lua_options = lua_opts;
    }

    std::cout << "Testing lotm::ini against " << files.size() << " files"
        << (iterations > 1 ? " (" + std::to_string(iterations) + " iterations)" : "")
        << (canonical ? " [canonical]" : "")
        << (format_opts.format_scripts && !canonical ? " [format-scripts]" : "")
        << (skip_scripts ? " [skip-scripts]" : "")
        << "...\n";

    std::size_t clean_passes = 0;
    std::size_t failed = 0;
    std::size_t roundtrip_mismatches = 0;
    std::size_t script_error_files = 0;
    std::size_t script_warning_count = 0;
    std::vector<std::pair<std::string, std::vector<std::string>>> files_with_errors;

    std::chrono::nanoseconds total_parse_ns{ 0 };
    std::chrono::nanoseconds total_serialize_ns{ 0 };
    std::size_t total_parsed_files = 0;
    std::uintmax_t total_parsed_bytes = 0;
    std::uintmax_t total_serialized_bytes = 0;

    const auto wall_start = std::chrono::steady_clock::now();

    for (std::size_t iter = 0; iter < iterations; ++iter) {
        const bool record_diagnostics = (iter == 0);

        for (std::size_t file_idx = 0; file_idx < files.size(); ++file_idx) {
            const auto& file_path = files[file_idx];
            const std::string path_str = lotm::core::to_utf8(file_path);
            bool file_failed = false;
            try {
                const auto parse_begin = std::chrono::steady_clock::now();
                lotm::ini::ConstructFile parsed{ path_str, strict };
                const auto parse_end = std::chrono::steady_clock::now();
                total_parse_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(parse_end - parse_begin);
                ++total_parsed_files;
                total_parsed_bytes += file_sizes[file_idx];

                const bool has_errors = !parsed.errors.empty();
                if (has_errors) {
                    if (record_diagnostics) {
                        files_with_errors.emplace_back(path_str, parsed.errors);
                        std::cerr << "[PARSE ERROR] " << path_str << ":\n";
                        for (const auto& err : parsed.errors) {
                            std::cerr << "  - " << err << '\n';
                        }
                        if (strict) {
                            file_failed = true;
                        }
                    }
                    if (strict) {
                        if (record_diagnostics && file_failed) {
                            ++failed;
                        }
                        continue;
                    }
                }

                bool has_script_errors = false;
                if (record_diagnostics && !skip_scripts) {
                    const auto diags = parsed.validate(true, lua_dialect);
                    std::vector<std::string> lua_errs;
                    for (const auto& d : diags) {
                        if (d.severity == lotm::ini::DiagnosticSeverity::Error &&
                            d.code.starts_with(lotm::ini::DIAG_LUA_PREFIX)) {
                            std::string_view detail_msg{ d.message };
                            if (detail_msg.starts_with(path_str) &&
                                detail_msg.size() > path_str.size() &&
                                detail_msg[path_str.size()] == ' ') {
                                detail_msg.remove_prefix(path_str.size() + 1);
                            }
                            lua_errs.push_back("[" + d.code + "] line " + std::to_string(d.line) + ": " + std::string{ detail_msg });
                        }
                    }
                    if (!lua_errs.empty()) {
                        has_script_errors = true;
                        ++script_error_files;
                        std::cerr << "[LUA SCRIPT ERROR] " << path_str << ":\n";
                        for (const auto& le : lua_errs) {
                            std::cerr << "  - " << le << '\n';
                        }
                        if (strict) {
                            file_failed = true;
                            ++failed;
                            continue;
                        }
                    }
                }

                std::vector<std::string> script_warnings;
                const auto ser_begin = std::chrono::steady_clock::now();
                const std::string serialized = parsed.print(
                    format_opts,
                    record_diagnostics ? &script_warnings : nullptr
                );
                const auto ser_end = std::chrono::steady_clock::now();
                total_serialize_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(ser_end - ser_begin);
                total_serialized_bytes += serialized.size();

                if (record_diagnostics && !script_warnings.empty()) {
                    script_warning_count += script_warnings.size();
                    std::cerr << "[LUA FORMAT WARNING] " << path_str << ":\n";
                    for (const auto& w : script_warnings) {
                        std::cerr << "  - " << w << '\n';
                    }
                }

                if (record_diagnostics && !output_path.empty() && files.size() == 1) {
                    std::ofstream out_file(output_path, std::ios::binary);
                    if (!out_file.is_open()) {
                        std::cerr << "Error: Failed to open output file: " << lotm::core::to_utf8(output_path) << '\n';
                        return EXIT_FAILURE;
                    }
                    out_file.write(serialized.data(), static_cast<std::streamsize>(serialized.size()));
                    out_file.flush();
                    if (!out_file) {
                        std::cerr << "Error: Failed to write output file: " << lotm::core::to_utf8(output_path) << '\n';
                        return EXIT_FAILURE;
                    }
                }

                if (record_diagnostics && check_roundtrip) {
                    lotm::ini::ConstructFile reparsed{ path_str, strict, serialized };
                    const std::string second_print = reparsed.print(format_opts);

                    if (serialized != second_print) {
                        std::cerr << "[ROUNDTRIP FAILED] " << path_str << " (output mutated on second pass)\n";
                        ++roundtrip_mismatches;
                        file_failed = true;
                    }
                }

                if (record_diagnostics) {
                    if (file_failed) {
                        ++failed;
                    }
                    else if (!has_errors && !has_script_errors) {
                        ++clean_passes;
                    }
                }
            }
            catch (const std::exception& ex) {
                if (record_diagnostics) {
                    std::cerr << "[EXCEPTION] " << path_str << ": " << ex.what() << '\n';
                    if (!file_failed) {
                        ++failed;
                    }
                }
            }
        }
    }

    const auto wall_end = std::chrono::steady_clock::now();
    const double wall_ms = std::chrono::duration<double, std::milli>(wall_end - wall_start).count();
    const double parse_ms = std::chrono::duration<double, std::milli>(total_parse_ns).count();
    const double serialize_ms = std::chrono::duration<double, std::milli>(total_serialize_ns).count();

    const double parsed_mib = static_cast<double>(total_parsed_bytes) / (1024.0 * 1024.0);
    const double serialized_mib = static_cast<double>(total_serialized_bytes) / (1024.0 * 1024.0);
    const double parse_sec = parse_ms / 1000.0;
    const double serialize_sec = serialize_ms / 1000.0;
    const double parse_mib_s = (parse_sec > 0.0) ? (parsed_mib / parse_sec) : 0.0;
    const double parse_files_s = (parse_sec > 0.0) ? (static_cast<double>(total_parsed_files) / parse_sec) : 0.0;
    const double serialize_mib_s = (serialize_sec > 0.0) ? (serialized_mib / serialize_sec) : 0.0;

    std::cout << std::fixed << std::setprecision(2)
        << "\n================ VALIDATION REPORT ================\n"
        << "Scanned Files:        " << files.size() << '\n'
        << "Iterations:           " << iterations << '\n'
        << "Passed (Clean):       " << clean_passes << '\n'
        << "Files with Errors:    " << files_with_errors.size() << '\n'
        << "Script Error Files:   " << script_error_files << '\n'
        << "Script Warnings:      " << script_warning_count << '\n'
        << "Failed:               " << failed << '\n'
        << "Roundtrip Mismatches: " << roundtrip_mismatches << '\n'
        << "Total Data (MiB):     " << parsed_mib << '\n'
        << "Parse Time (ms):      " << parse_ms
        << " (" << parse_mib_s << " MiB/s, " << parse_files_s << " files/s)\n"
        << "Serialize Time (ms):  " << serialize_ms
        << " (" << serialize_mib_s << " MiB/s)\n"
        << "Total Wall Time (ms): " << wall_ms << '\n';

    if (!files_with_errors.empty()) {
        std::cout << "\nFiles with delimiter or structural errors:\n";
        for (const auto& [file, errs] : files_with_errors) {
            std::cout << "  - " << file << " (" << errs.size() << " error"
                << (errs.size() > 1 ? "s" : "") << ")\n";
        }
    }
    std::cout << "===================================================\n";

    return (failed == 0) ? EXIT_SUCCESS : EXIT_FAILURE;
}
