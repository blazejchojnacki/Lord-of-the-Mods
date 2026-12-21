/**
 * @file tests/cpp/map/test_refpack.cpp
 * @brief Unit tests for EA RefPack (EAR\0) detection, bounded decompression, compression, and limits.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/endian.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/refpack.hpp>

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

using namespace lotm::map;

namespace {

    void append_u32_le(std::vector<std::uint8_t>& out, std::uint32_t value) {
        const std::uint32_t le = lotm::core::to_little_endian(value);
        const std::size_t old_size = out.size();
        out.resize(old_size + sizeof(le));
        std::memcpy(out.data() + old_size, &le, sizeof(le));
    }

    [[nodiscard]] std::vector<std::uint8_t> make_ear_header(
        std::uint32_t ear_size,
        std::uint8_t flag0,
        std::uint8_t flag1,
        std::uint32_t refpack_size,
        std::optional<std::uint32_t> compressed_size_field = std::nullopt
    ) {
        std::vector<std::uint8_t> buf = { 'E', 'A', 'R', 0x00u };
        append_u32_le(buf, ear_size);
        buf.push_back(flag0);
        buf.push_back(flag1);

        const bool four_bytes = (flag0 & 0x80u) != 0u;
        auto push_be = [&](std::uint32_t v) {
            if (four_bytes) {
                buf.push_back(static_cast<std::uint8_t>((v >> 24u) & 0xFFu));
            }
            buf.push_back(static_cast<std::uint8_t>((v >> 16u) & 0xFFu));
            buf.push_back(static_cast<std::uint8_t>((v >> 8u) & 0xFFu));
            buf.push_back(static_cast<std::uint8_t>(v & 0xFFu));
            };

        if (compressed_size_field.has_value()) {
            push_be(*compressed_size_field);
        }
        push_be(refpack_size);
        return buf;
    }

} // namespace

TEST_CASE("lotm::map limits and resolve_map_max_bytes validate bounds", "[map][limits]") {
    CHECK(MAX_MAP_AMPLIFICATION_RATIO == 64ULL);
    CHECK(MAX_MAP_AMPLIFICATION_FLOOR == 16ULL * 1024ULL * 1024ULL);
    CHECK(resolve_map_max_bytes(std::nullopt) == MAX_MAP_UNCOMPRESSED_SIZE);
    CHECK(resolve_map_max_bytes(1u) == 1u);
    CHECK(resolve_map_max_bytes(MAX_MAP_UNCOMPRESSED_SIZE) == MAX_MAP_UNCOMPRESSED_SIZE);

    CHECK_THROWS_AS((void)resolve_map_max_bytes(0u), std::invalid_argument);
    CHECK_THROWS_AS((void)resolve_map_max_bytes(MAX_MAP_UNCOMPRESSED_SIZE + 1u), std::invalid_argument);
}

TEST_CASE("lotm::map RefPack compression and decompression roundtrip all command encodings", "[map][refpack]") {
    SECTION("is_ear_compressed matches exact 4-byte magic") {
        const std::vector<std::uint8_t> short_buf = { 'E', 'A', 'R' };
        const std::vector<std::uint8_t> magic_only = { 'E', 'A', 'R', 0x00u };
        const std::vector<std::uint8_t> ckmp = { 'C', 'k', 'M', 'p', 0, 0, 0, 0 };
        const std::vector<std::uint8_t> wrong_nul = { 'E', 'A', 'R', 'X' };

        CHECK_FALSE(is_ear_compressed(short_buf));
        CHECK(is_ear_compressed(magic_only));
        CHECK_FALSE(is_ear_compressed(ckmp));
        CHECK_FALSE(is_ear_compressed(wrong_nul));
    }

    SECTION("Roundtrips empty, tiny, incompressible, and multi-block literal payloads") {
        for (const std::size_t size : { std::size_t{ 0 }, std::size_t{ 1 }, std::size_t{ 2 },
            std::size_t{ 3 }, std::size_t{ 4 }, std::size_t{ 15 }, std::size_t{ 131 }, std::size_t{ 400 } }) {
            std::vector<std::uint8_t> raw(size);
            std::uint32_t state = 0x12345678u + static_cast<std::uint32_t>(size);
            for (std::size_t i = 0; i < size; ++i) {
                state = state * 1664525u + 1013904223u;
                raw[i] = static_cast<std::uint8_t>(state >> 24u);
            }

            const auto compressed = compress_ear_refpack(raw);
            REQUIRE(is_ear_compressed(compressed));
            const auto restored = decompress_ear_refpack(compressed);
            CHECK(restored == raw);
        }
    }

    SECTION("Roundtrips 2-byte, 3-byte, 4-byte back-references and overlapping RLE under 16 MiB floor") {
        // Overlapping RLE (64 KiB of zeros -> >64x amplification, allowed under 16 MiB floor)
        const std::vector<std::uint8_t> zeros(65536u, 0x00u);
        const auto compressed_zeros = compress_ear_refpack(zeros);
        CHECK(compressed_zeros.size() * MAX_MAP_AMPLIFICATION_RATIO < zeros.size());
        CHECK(decompress_ear_refpack(compressed_zeros) == zeros);

        // Construct payload exercising short (<1024), medium (2048), and far (>20000) back-references
        std::vector<std::uint8_t> mixed;
        mixed.reserve(40000u);
        std::uint32_t rng = 0x9E3779B9u;
        auto push_noise = [&](std::size_t count) {
            for (std::size_t i = 0; i < count; ++i) {
                rng = rng * 1664525u + 1013904223u;
                mixed.push_back(static_cast<std::uint8_t>(rng >> 24u));
            }
            };

        // Anchor block at offset 0 (200 bytes)
        push_noise(200u);
        // Short 2-byte match (offset=200, len=8)
        mixed.insert(mixed.end(), mixed.begin(), mixed.begin() + 8);
        // Medium 3-byte match (offset > 1024, len=40)
        push_noise(1500u);
        mixed.insert(mixed.end(), mixed.begin(), mixed.begin() + 40);
        // Far 4-byte match (offset > 16384, len=180)
        push_noise(20000u);
        mixed.insert(mixed.end(), mixed.begin(), mixed.begin() + 180);
        // Trailing unaligned bytes
        push_noise(7u);

        const auto compressed = compress_ear_refpack(mixed);
        CHECK(compressed.size() < mixed.size());
        CHECK(decompress_ear_refpack(compressed) == mixed);
    }

    SECTION("Decompresses 4-byte big-endian size header with optional compressed-size field") {
        auto buf = make_ear_header(5u, 0x91u, 0xFBu, 5u, 23u);
        buf.push_back(0xE0u); // 4 literal bytes
        buf.push_back('C');
        buf.push_back('k');
        buf.push_back('M');
        buf.push_back('p');
        buf.push_back(0xFDu); // stop + 1 literal byte
        buf.push_back('!');

        const auto out = decompress_ear_refpack(buf);
        const std::string text(out.begin(), out.end());
        CHECK(text == "CkMp!");
    }
}

TEST_CASE("lotm::map RefPack enforces strict headers, security limits, and opcode bounds", "[map][refpack][errors]") {
    SECTION("Rejects invalid magic, truncated headers, bad flags, and EAR/RefPack size mismatches") {
        const std::vector<std::uint8_t> not_ear = { 'C', 'k', 'M', 'p', 0, 0, 0, 0 };
        CHECK_THROWS_AS((void)decompress_ear_refpack(not_ear), MapParseError);

        // 4..7 byte EAR\0 buffers must report truncated EAR header rather than falling through
        const std::vector<std::uint8_t> trunc_ear = { 'E', 'A', 'R', 0x00u, 0x10u };
        CHECK_THROWS_AS((void)decompress_ear_refpack(trunc_ear), MapParseError);

        const std::vector<std::uint8_t> trunc_flags = { 'E', 'A', 'R', 0x00u, 4, 0, 0, 0, 0x10u };
        CHECK_THROWS_AS((void)decompress_ear_refpack(trunc_flags), MapParseError);

        const std::vector<std::uint8_t> bad_flag1 = { 'E', 'A', 'R', 0x00u, 4, 0, 0, 0, 0x10u, 0xAAu, 0, 0, 4 };
        CHECK_THROWS_AS((void)decompress_ear_refpack(bad_flag1), MapParseError);

        const std::vector<std::uint8_t> trunc_size3 = { 'E', 'A', 'R', 0x00u, 4, 0, 0, 0, 0x10u, 0xFBu, 0, 0 };
        CHECK_THROWS_AS((void)decompress_ear_refpack(trunc_size3), MapParseError);

        const std::vector<std::uint8_t> trunc_size4 = { 'E', 'A', 'R', 0x00u, 4, 0, 0, 0, 0x90u, 0xFBu, 0, 0, 0 };
        CHECK_THROWS_AS((void)decompress_ear_refpack(trunc_size4), MapParseError);

        // Strict agreement: ear_uncompressed_size == 0 must NOT bypass mismatch check
        auto zero_ear_mismatch = make_ear_header(0u, 0x10u, 0xFBu, 4u);
        zero_ear_mismatch.push_back(0xE0u);
        zero_ear_mismatch.insert(zero_ear_mismatch.end(), { 'A', 'B', 'C', 'D' });
        zero_ear_mismatch.push_back(0xFCu);
        CHECK_THROWS_AS((void)decompress_ear_refpack(zero_ear_mismatch), MapParseError);

        auto nonzero_mismatch = make_ear_header(8u, 0x10u, 0xFBu, 4u);
        nonzero_mismatch.push_back(0xFCu);
        CHECK_THROWS_AS((void)decompress_ear_refpack(nonzero_mismatch), MapParseError);
    }

    SECTION("Enforces max_bytes, global size caps, and >16 MiB amplification threshold") {
        const std::vector<std::uint8_t> payload(64u, 'Z');
        const auto compressed = compress_ear_refpack(payload);

        CHECK_THROWS_AS((void)decompress_ear_refpack(compressed, 0u), std::invalid_argument);
        CHECK_THROWS_AS(
            (void)decompress_ear_refpack(compressed, MAX_MAP_UNCOMPRESSED_SIZE + 1u),
            std::invalid_argument
        );
        // Exceeds compressed limit via small max_bytes
        CHECK_THROWS_AS((void)decompress_ear_refpack(compressed, 4u), MapSecurityError);
        // Exceeds uncompressed limit via max_bytes
        CHECK_THROWS_AS((void)decompress_ear_refpack(compressed, 32u), MapSecurityError);
        CHECK(decompress_ear_refpack(compressed, 64u) == payload);

        // EAR size > MAX_MAP_UNCOMPRESSED_SIZE
        auto over_max_ear = make_ear_header(
            static_cast<std::uint32_t>(MAX_MAP_UNCOMPRESSED_SIZE + 1u),
            0x90u,
            0xFBu,
            static_cast<std::uint32_t>(MAX_MAP_UNCOMPRESSED_SIZE + 1u)
        );
        CHECK_THROWS_AS((void)decompress_ear_refpack(over_max_ear), MapSecurityError);

        // EAR size > 16 MiB floor and > 64x compressed buffer size
        constexpr std::uint32_t bomb_size = 20u * 1024u * 1024u;
        auto amp_bomb = make_ear_header(bomb_size, 0x90u, 0xFBu, bomb_size);
        CHECK_THROWS_AS((void)decompress_ear_refpack(amp_bomb), MapSecurityError);

        // Small EAR size, but RefPack header claims bomb_size
        auto refpack_bomb = make_ear_header(16u, 0x90u, 0xFBu, bomb_size);
        CHECK_THROWS_AS((void)decompress_ear_refpack(refpack_bomb), MapSecurityError);
    }

    SECTION("Rejects truncated opcodes, out-of-bounds literals, bad sliding window, and short output") {
        // Truncated 2-byte command (0x00 needs b1)
        auto t2 = make_ear_header(4u, 0x10u, 0xFBu, 4u);
        t2.push_back(0x00u);
        CHECK_THROWS_AS((void)decompress_ear_refpack(t2), MapParseError);

        // Truncated 3-byte command (0x80 needs b1, b2)
        auto t3 = make_ear_header(4u, 0x10u, 0xFBu, 4u);
        t3.push_back(0x80u);
        t3.push_back(0x00u);
        CHECK_THROWS_AS((void)decompress_ear_refpack(t3), MapParseError);

        // Truncated 4-byte command (0xC0 needs b1, b2, b3)
        auto t4 = make_ear_header(5u, 0x10u, 0xFBu, 5u);
        t4.push_back(0xC0u);
        t4.push_back(0x00u);
        t4.push_back(0x00u);
        CHECK_THROWS_AS((void)decompress_ear_refpack(t4), MapParseError);

        // Literal run exceeds compressed stream bounds
        auto lit_stream = make_ear_header(4u, 0x10u, 0xFBu, 4u);
        lit_stream.push_back(0xE0u); // wants 4 literal bytes, only 2 follow
        lit_stream.push_back('A');
        lit_stream.push_back('B');
        CHECK_THROWS_AS((void)decompress_ear_refpack(lit_stream), MapParseError);

        // Literal run exceeds declared uncompressed size
        auto lit_out = make_ear_header(2u, 0x10u, 0xFBu, 2u);
        lit_out.push_back(0xE0u); // 4 literal bytes > 2 declared
        lit_out.insert(lit_out.end(), { 'A', 'B', 'C', 'D' });
        CHECK_THROWS_AS((void)decompress_ear_refpack(lit_out), MapParseError);

        // Back-reference offset exceeds sliding window (out is empty, offset=1)
        auto bad_win = make_ear_header(4u, 0x10u, 0xFBu, 4u);
        bad_win.push_back(0x00u); // plain_len=0, copy_len=3, copy_offset=1
        bad_win.push_back(0x00u);
        CHECK_THROWS_AS((void)decompress_ear_refpack(bad_win), MapParseError);

        // Back-reference copy_len exceeds declared uncompressed size
        auto bad_copy = make_ear_header(3u, 0x10u, 0xFBu, 3u);
        bad_copy.push_back(0x01u); // plain_len=1, copy_len=3 -> 4 > 3
        bad_copy.push_back(0x00u); // copy_offset=1
        bad_copy.push_back('X');
        CHECK_THROWS_AS((void)decompress_ear_refpack(bad_copy), MapParseError);

        // Stop early with fewer bytes than declared
        auto short_out = make_ear_header(4u, 0x10u, 0xFBu, 4u);
        short_out.push_back(0xFDu); // stop + 1 literal byte
        short_out.push_back('X');
        CHECK_THROWS_AS((void)decompress_ear_refpack(short_out), MapParseError);
    }
}
