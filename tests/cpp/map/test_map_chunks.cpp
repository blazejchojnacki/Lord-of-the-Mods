/**
 * @file tests/cpp/map/test_map_chunks.cpp
 * @brief Unit tests for CkMp container roundtrip, binary Dict codec, and zero-copy reference extraction.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/endian.hpp>
#include <core/path_utils.hpp>
#include <map/chunk.hpp>
#include <map/dict.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/references.hpp>
#include <map/refpack.hpp>
#include <map/terrain.hpp>
#include <map/world.hpp>

#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

 // Windows specific. Change for POSIX
#include <share.h>

using namespace lotm::map;
namespace fs = std::filesystem;

namespace {

    class ScopedMapTempDir {
    public:
        ScopedMapTempDir() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name =
                "lotm_map_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_ = fs::temp_directory_path() / dir_name;
            fs::create_directories(root_);
        }

        ~ScopedMapTempDir() {
            std::error_code ec;
            fs::remove_all(root_, ec);
        }

        ScopedMapTempDir(const ScopedMapTempDir&) = delete;
        ScopedMapTempDir& operator=(const ScopedMapTempDir&) = delete;

        [[nodiscard]] const fs::path& root() const noexcept { return root_; }

        [[nodiscard]] fs::path write_bytes(
            std::string_view rel_utf8,
            std::span<const std::uint8_t> bytes
        ) const {
            const fs::path full_path = root_ / lotm::core::utf8_to_path(rel_utf8);
            fs::create_directories(full_path.parent_path());
            std::ofstream out(full_path, std::ios::binary);
            out.write(
                reinterpret_cast<const char*>(bytes.data()),
                static_cast<std::streamsize>(bytes.size())
            );
            out.close();
            return full_path;
        }

    private:
        fs::path root_;
    };

    class ScopedMapFileLock {
    public:
        explicit ScopedMapFileLock(const fs::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedMapFileLock() {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedMapFileLock(const ScopedMapFileLock&) = delete;
        ScopedMapFileLock& operator=(const ScopedMapFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

    void append_u16_le(std::vector<std::uint8_t>& out, std::uint16_t value) {
        const std::uint16_t le = lotm::core::to_little_endian(value);
        const std::size_t old_size = out.size();
        out.resize(old_size + sizeof(le));
        std::memcpy(out.data() + old_size, &le, sizeof(le));
    }

    void append_u32_le(std::vector<std::uint8_t>& out, std::uint32_t value) {
        const std::uint32_t le = lotm::core::to_little_endian(value);
        const std::size_t old_size = out.size();
        out.resize(old_size + sizeof(le));
        std::memcpy(out.data() + old_size, &le, sizeof(le));
    }

    void append_f32_le(std::vector<std::uint8_t>& out, float value) {
        append_u32_le(out, std::bit_cast<std::uint32_t>(value));
    }

    void append_ascii_u16(std::vector<std::uint8_t>& out, std::string_view text) {
        append_u16_le(out, static_cast<std::uint16_t>(text.size()));
        out.insert(out.end(), text.begin(), text.end());
    }

    void append_chunk(
        std::vector<std::uint8_t>& out,
        std::uint32_t id,
        std::uint16_t version,
        std::span<const std::uint8_t> payload
    ) {
        append_u32_le(out, id);
        append_u16_le(out, version);
        append_u32_le(out, static_cast<std::uint32_t>(payload.size()));
        out.insert(out.end(), payload.begin(), payload.end());
    }

    struct SyntheticToc {
        std::vector<TocEntry> entries{};
        std::unordered_map<std::uint32_t, std::string> id_to_name{};
        std::unordered_map<std::string, std::uint32_t> name_to_id{};
        std::uint32_t next_id{ 1 };

        std::uint32_t add(std::string_view name, std::uint32_t forced_id = 0u) {
            const std::string key(name);
            if (const auto it = name_to_id.find(key); it != name_to_id.end()) {
                return it->second;
            }
            const std::uint32_t id = (forced_id != 0u) ? forced_id : next_id++;
            if (id >= next_id) {
                next_id = id + 1u;
            }
            entries.push_back(TocEntry{ id, key });
            id_to_name.emplace(id, key);
            name_to_id.emplace(key, id);
            return id;
        }

        [[nodiscard]] std::vector<std::uint8_t> build_ckmp(std::span<const std::uint8_t> body) const {
            std::vector<std::uint8_t> out = { 'C', 'k', 'M', 'p' };
            append_u32_le(out, static_cast<std::uint32_t>(entries.size()));
            for (const auto& entry : entries) {
                out.push_back(static_cast<std::uint8_t>(entry.name.size()));
                out.insert(out.end(), entry.name.begin(), entry.name.end());
                append_u32_le(out, entry.id);
            }
            out.insert(out.end(), body.begin(), body.end());
            return out;
        }
    };

    [[nodiscard]] std::vector<std::uint8_t> make_heightmap_payload(
        std::uint32_t width,
        std::uint32_t height,
        std::uint32_t border_size,
        std::uint16_t version,
        std::uint32_t border_rect_count = 1u
    ) {
        std::vector<std::uint8_t> buf;
        append_u32_le(buf, width);
        append_u32_le(buf, height);
        append_u32_le(buf, border_size);
        if (version >= 4u) {
            append_u32_le(buf, border_rect_count);
            for (std::uint32_t i = 0; i < border_rect_count; ++i) {
                append_u32_le(buf, width);
                append_u32_le(buf, height);
            }
        }
        const std::uint32_t count = width * height;
        append_u32_le(buf, count);
        for (std::uint32_t i = 0; i < count; ++i) {
            append_u16_le(buf, static_cast<std::uint16_t>(100u + (i % 50u)));
        }
        return buf;
    }

    [[nodiscard]] std::vector<std::uint8_t> make_blendtile_payload(
        std::uint32_t width,
        std::uint32_t height,
        std::uint16_t version,
        const std::vector<std::string>& textures
    ) {
        const std::size_t cells = static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
        const std::size_t row_bits = (static_cast<std::size_t>(width) + 7u) / 8u;
        const std::size_t bitfield_bytes = row_bits * static_cast<std::size_t>(height);
        const std::size_t bytes_per_cell = (version == 18u) ? 15u : 14u;
        const std::size_t bitfield_count = (version == 14u) ? 4u : ((version == 15u) ? 5u : 6u);

        std::vector<std::uint8_t> buf;
        append_u32_le(buf, static_cast<std::uint32_t>(cells));
        buf.resize(4u + bytes_per_cell * cells + bitfield_count * bitfield_bytes, 0u);

        const std::uint32_t num_bitmap = static_cast<std::uint32_t>(textures.size()) * 4u;
        append_u32_le(buf, num_bitmap);
        append_u32_le(buf, 1u);
        append_u32_le(buf, 1u);
        append_u32_le(buf, static_cast<std::uint32_t>(textures.size()));

        std::uint32_t first_tile = 0;
        for (const auto& tex : textures) {
            append_u32_le(buf, first_tile);
            append_u32_le(buf, 4u);
            append_u32_le(buf, 2u);
            append_u32_le(buf, 0u);
            append_ascii_u16(buf, tex);
            first_tile += 4u;
        }
        buf.insert(buf.end(), 8u, 0u);
        return buf;
    }

    [[nodiscard]] std::vector<std::uint8_t> make_object_payload(
        float x,
        float y,
        float z,
        float angle,
        std::uint32_t road_options,
        std::string_view type_name,
        std::span<const std::uint8_t> dict_bytes
    ) {
        std::vector<std::uint8_t> buf;
        append_f32_le(buf, x);
        append_f32_le(buf, y);
        append_f32_le(buf, z);
        append_f32_le(buf, angle);
        append_u32_le(buf, road_options);
        append_ascii_u16(buf, type_name);
        buf.insert(buf.end(), dict_bytes.begin(), dict_bytes.end());
        return buf;
    }

    [[nodiscard]] std::vector<std::uint8_t> make_build_item(
        std::string_view building_name,
        std::string_view template_name,
        std::string_view script_name
    ) {
        std::vector<std::uint8_t> buf;
        append_ascii_u16(buf, building_name);
        append_ascii_u16(buf, template_name);
        append_f32_le(buf, 10.0f);
        append_f32_le(buf, 20.0f);
        append_f32_le(buf, 0.0f);
        append_f32_le(buf, 1.5f);
        buf.push_back(1u); // initially_built
        append_u32_le(buf, 0u); // num_rebuilds
        append_ascii_u16(buf, script_name);
        append_u32_le(buf, 100u); // health
        buf.insert(buf.end(), 5u, 0u); // flags
        return buf;
    }

    struct ScriptParamSpec {
        std::uint32_t ptype{ 0 };
        std::string text{};
    };

    [[nodiscard]] std::vector<std::uint8_t> make_script_leaf(
        std::uint32_t opcode,
        std::uint32_t op_toc_id,
        const std::vector<ScriptParamSpec>& params,
        std::size_t tail_bytes
    ) {
        std::vector<std::uint8_t> buf;
        append_u32_le(buf, opcode);
        append_u32_le(buf, (op_toc_id << 8u) | 3u);
        append_u32_le(buf, static_cast<std::uint32_t>(params.size()));
        for (const auto& p : params) {
            append_u32_le(buf, p.ptype);
            if (p.ptype == 16u) {
                append_f32_le(buf, 100.0f);
                append_f32_le(buf, 200.0f);
                append_f32_le(buf, 5.0f);
            }
            else {
                append_u32_le(buf, 0u);
                append_u32_le(buf, 0u);
                append_ascii_u16(buf, p.text);
            }
        }
        buf.insert(buf.end(), tail_bytes, 0u);
        return buf;
    }

    [[nodiscard]] bool contains(const std::vector<std::string>& items, std::string_view needle) {
        return std::ranges::find(items, needle) != items.end();
    }

} // namespace

TEST_CASE("lotm::map binary Dict decode_dict and encode_dict cover all 5 types and edge cases", "[map][dict]") {
    SECTION("Roundtrips Bool, Int, Real, AsciiString, and BOM-less UnicodeString with BMP and surrogate pairs") {
        SyntheticToc toc;
        (void)toc.add("flagKey", 5u);
        (void)toc.add("intKey", 9u);
        (void)toc.add("realKey", 12u);

        const std::vector<MapDictEntry> input = {
            MapDictEntry{ 0u, "flagKey", MapDictValueType::Bool, true },
            MapDictEntry{ 0u, "intKey", MapDictValueType::Int, std::int32_t{ -42 } },
            MapDictEntry{ 0u, "realKey", MapDictValueType::Real, 3.25f },
            MapDictEntry{ 0u, "asciiKey", MapDictValueType::AsciiString, std::string("Gondor") },
            MapDictEntry{
                0u,
                "unicodeKey",
                MapDictValueType::UnicodeString,
                std::string("A\xC3\xA9\xE2\x82\xAC\xF0\x9F\x97\xA1") // A + é + € + 🗡
            }
        };

        const auto encoded = encode_dict(input, toc.entries, toc.id_to_name, toc.name_to_id);
        CHECK(toc.name_to_id.at("asciiKey") == 13u);
        CHECK(toc.name_to_id.at("unicodeKey") == 14u);

        std::size_t consumed = 0;
        const auto decoded = decode_dict(encoded, toc.id_to_name, 0u, &consumed);
        REQUIRE(decoded.has_value());
        CHECK(consumed == encoded.size());
        REQUIRE(decoded->size() == 5u);

        CHECK((*decoded)[0].key_id == 5u);
        CHECK((*decoded)[0].key_name == "flagKey");
        CHECK(std::get<bool>((*decoded)[0].value) == true);

        CHECK((*decoded)[1].key_id == 9u);
        CHECK(std::get<std::int32_t>((*decoded)[1].value) == -42);

        CHECK((*decoded)[2].key_id == 12u);
        CHECK(std::get<float>((*decoded)[2].value) == 3.25f);

        CHECK((*decoded)[3].key_id == 13u);
        CHECK(std::get<std::string>((*decoded)[3].value) == "Gondor");

        CHECK((*decoded)[4].key_id == 14u);
        CHECK((*decoded)[4].type == MapDictValueType::UnicodeString);
        CHECK(std::get<std::string>((*decoded)[4].value) == "A\xC3\xA9\xE2\x82\xAC\xF0\x9F\x97\xA1");

        // Read-only overload produces identical bytes
        const auto encoded_ro = encode_dict(input, toc.name_to_id);
        CHECK(encoded_ro == encoded);
    }

    SECTION("Handles unknown TOC IDs, offsets, truncation, and encoding validation errors") {
        // Encoded entry with unknown TOC ID 99 at offset 2
        std::vector<std::uint8_t> raw = { 0xAAu, 0xBBu };
        append_u16_le(raw, 1u);
        append_u32_le(raw, (99u << 8u) | 0u);
        raw.push_back(0u);
        std::unordered_map<std::uint32_t, std::string> empty_toc;
        std::size_t consumed = 0;
        const auto dec = decode_dict(raw, empty_toc, 2u, &consumed);
        REQUIRE(dec.has_value());
        CHECK(consumed == 7u);
        REQUIRE(dec->size() == 1u);
        CHECK((*dec)[0].key_id == 99u);
        CHECK((*dec)[0].key_name.empty());
        CHECK(std::get<bool>((*dec)[0].value) == false);

        // Unknown TOC ID preserves key_id verbatim without polluting TOC on roundtrip (F1)
        MapFile roundtrip_mf;
        const std::size_t saved_toc_size = roundtrip_mf.toc().size();
        const auto reencoded = roundtrip_mf.encode_dict_entries(*dec);
        CHECK(roundtrip_mf.toc().size() == saved_toc_size);
        CHECK(roundtrip_mf.toc_map().find(99u) == roundtrip_mf.toc_map().end());
        const auto redecoded = decode_dict(reencoded, roundtrip_mf.toc_map());
        REQUIRE(redecoded.has_value());
        REQUIRE(redecoded->size() == 1u);
        CHECK((*redecoded)[0].key_id == 99u);
        CHECK((*redecoded)[0].key_name.empty());

        // decode_dict failure paths
        CHECK_FALSE(decode_dict(raw, empty_toc, raw.size() + 1u).has_value());
        CHECK_FALSE(decode_dict(std::vector<std::uint8_t>{ 0x01u }, empty_toc).has_value());
        // Unknown type tag 5
        std::vector<std::uint8_t> bad_tag;
        append_u16_le(bad_tag, 1u);
        append_u32_le(bad_tag, (1u << 8u) | 5u);
        CHECK_FALSE(decode_dict(bad_tag, empty_toc).has_value());
        // Truncated Bool/Int/Real/Ascii/Unicode
        for (const std::uint8_t tag : { std::uint8_t{ 0 }, std::uint8_t{ 1 }, std::uint8_t{ 2 },
            std::uint8_t{ 3 }, std::uint8_t{ 4 } }) {
            std::vector<std::uint8_t> trunc;
            append_u16_le(trunc, 1u);
            append_u32_le(trunc, (1u << 8u) | tag);
            CHECK_FALSE(decode_dict(trunc, empty_toc).has_value());
        }
        // Truncated UTF-16LE bytes (declares 2 chars, provides 2 bytes)
        std::vector<std::uint8_t> trunc_u16;
        append_u16_le(trunc_u16, 1u);
        append_u32_le(trunc_u16, (1u << 8u) | 4u);
        append_u16_le(trunc_u16, 2u);
        trunc_u16.push_back('A');
        trunc_u16.push_back(0u);
        CHECK_FALSE(decode_dict(trunc_u16, empty_toc).has_value());

        // encode_dict validation errors
        std::unordered_map<std::string, std::uint32_t> name_map = { { "k", 1u } };
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 0u, "missing", MapDictValueType::Bool, true } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { MAX_MAP_TOC_ID + 1u, "", MapDictValueType::Bool, true } },
                name_map
            ),
            MapSecurityError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::Bool, std::int32_t{ 1 } } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::Int, true } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::Real, std::int32_t{ 1 } } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::AsciiString, true } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::UnicodeString, true } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", MapDictValueType::UnicodeString, std::string("\xFF") } },
                name_map
            ),
            MapParseError
        );
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 1u, "k", static_cast<MapDictValueType>(99u), true } },
                name_map
            ),
            MapParseError
        );

        SyntheticToc mutable_toc;
        const std::string overlong_key(256u, 'x');
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{ { 0u, overlong_key, MapDictValueType::Bool, true } },
                mutable_toc.entries,
                mutable_toc.id_to_name,
                mutable_toc.name_to_id
            ),
            MapParseError
        );
        CHECK(mutable_toc.entries.empty());

        // Strong exception safety: failing second entry or >24-bit key ID must not mutate TOC
        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{
                    { MAX_MAP_TOC_ID + 1u, "TooBigKey", MapDictValueType::Bool, true }
        },
                mutable_toc.entries,
                mutable_toc.id_to_name,
                mutable_toc.name_to_id
            ),
            MapSecurityError
        );
        CHECK(mutable_toc.entries.empty());
        CHECK(mutable_toc.id_to_name.empty());
        CHECK(mutable_toc.name_to_id.empty());

        CHECK_THROWS_AS(
            (void)encode_dict(
                std::vector<MapDictEntry>{
                    { 0u, "StagedFirst", MapDictValueType::Bool, true },
                    { 0u, "BadSecond", MapDictValueType::Int, true }
        },
                mutable_toc.entries,
                mutable_toc.id_to_name,
                mutable_toc.name_to_id
            ),
            MapParseError
        );
        CHECK(mutable_toc.entries.empty());
        CHECK(mutable_toc.id_to_name.empty());
        CHECK(mutable_toc.name_to_id.empty());

        // Truncated Dict claiming max pair_count returns std::nullopt without over-reserving
        const std::vector<std::uint8_t> trunc_dict = { 0xFFu, 0xFFu };
        CHECK_FALSE(decode_dict(trunc_dict, {}).has_value());
    }
}

TEST_CASE("lotm::map MapFile loads handle-free, roundtrips losslessly, and enforces bounds", "[map][chunk]") {
    ScopedMapTempDir temp;

    SyntheticToc toc;
    const std::uint32_t id_wi = toc.add("WorldInfo", 3u);
    const std::uint32_t id_objs = toc.add("ObjectsList", 10u);
    const std::uint32_t id_obj = toc.add("Object", 11u);
    const std::uint32_t id_psl = toc.add("PlayerScriptsList", 20u);
    const std::uint32_t id_sl = toc.add("ScriptList", 21u);
    const std::uint32_t id_hm = toc.add("HeightMapData", 30u);
    const std::uint32_t id_custom = toc.add("CustomModChunk", 42u);
    (void)toc.add("mapName", 50u);
    (void)toc.add("objectName", 51u);

    const auto wi_bytes = encode_dict(
        std::vector<MapDictEntry>{ { 50u, "mapName", MapDictValueType::AsciiString, std::string("Osgiliath") } },
        toc.name_to_id
    );
    const auto obj_dict = encode_dict(
        std::vector<MapDictEntry>{ { 51u, "objectName", MapDictValueType::AsciiString, std::string("Hero1") } },
        toc.name_to_id
    );
    const auto obj_payload = make_object_payload(12.5f, 34.0f, 5.0f, 1.0f, 0u, "GondorFighter", obj_dict);

    std::vector<std::uint8_t> objs_children;
    append_chunk(objs_children, id_obj, 3u, obj_payload);

    std::vector<std::uint8_t> psl_children;
    append_chunk(psl_children, id_sl, 1u, {}); // empty 0-byte pure container

    const auto hm_payload = make_heightmap_payload(8u, 8u, 1u, 5u, 2u);
    const std::vector<std::uint8_t> custom_payload = { 0xDEu, 0xADu, 0xBEu, 0xEFu };

    std::vector<std::uint8_t> body;
    append_chunk(body, id_wi, 1u, wi_bytes);
    append_chunk(body, id_hm, 5u, hm_payload);
    append_chunk(body, id_objs, 3u, objs_children);
    append_chunk(body, id_psl, 1u, psl_children);
    append_chunk(body, id_custom, 7u, custom_payload);

    const auto raw_ckmp = toc.build_ckmp(body);
    const auto compressed_ear = compress_ear_refpack(raw_ckmp);

    SECTION("Uncompressed and compressed roundtrips preserve bytes and TOC IDs verbatim") {
        const MapFile uncompressed = MapFile::from_bytes(raw_ckmp);
        CHECK_FALSE(uncompressed.was_compressed());
        CHECK(uncompressed.compressed_size() == raw_ckmp.size());
        CHECK(uncompressed.uncompressed_size() == raw_ckmp.size());
        CHECK(uncompressed.to_bytes(false) == raw_ckmp);

        const MapFile compressed = MapFile::from_bytes(compressed_ear);
        CHECK(compressed.was_compressed());
        CHECK(compressed.compressed_size() == compressed_ear.size());
        CHECK(compressed.to_bytes(false) == raw_ckmp);

        const auto recompressed = compressed.to_bytes(true);
        CHECK(is_ear_compressed(recompressed));
        CHECK(MapFile::from_bytes(recompressed).to_bytes(false) == raw_ckmp);

        // Verify container children, empty ScriptList container, and untouched custom chunk
        const auto* objs = compressed.find_chunk("ObjectsList");
        REQUIRE(objs != nullptr);
        CHECK(objs->is_container);
        REQUIRE(objs->children.size() == 1u);
        const auto preview = decode_object(objs->children[0], compressed.toc_map());
        REQUIRE(preview.has_value());
        CHECK(preview->type_name == "GondorFighter");
        CHECK(preview->x == 12.5f);

        const auto* psl = compressed.find_chunk("PlayerScriptsList");
        REQUIRE(psl != nullptr);
        REQUIRE(psl->children.size() == 1u);
        CHECK(psl->children[0].is_container);
        CHECK(psl->children[0].children.empty());

        const auto* hm_chunk = compressed.find_chunk("HeightMapData");
        REQUIRE(hm_chunk != nullptr);
        const auto hm = decode_heightmap(*hm_chunk);
        CHECK(hm.width == 8u);
        CHECK(hm.height == 8u);
        CHECK(hm.area_cells() == 64ULL);
        CHECK(hm.is_16bit);
        CHECK(hm.elevations.size() * hm.bytes_per_sample() == 128u);

        CHECK(compressed.find_chunk("MissingChunk") == nullptr);
    }

    SECTION("from_file releases OS handle immediately and supports UTF-8 paths and mutations") {
        const fs::path map_path = temp.write_bytes("gda\xC5\x84sk/osgiliath.map", compressed_ear);
        MapFile loaded = MapFile::from_file(map_path);

        // File must be removable while MapFile is alive (handle-free invariant on Windows)
        std::error_code ec;
        CHECK(fs::remove(map_path, ec));
        CHECK_FALSE(ec);
        CHECK_FALSE(fs::exists(map_path));

        // Mutating WorldInfo and registering a new TOC entry leaves CustomModChunk byte-identical
        const std::uint32_t new_key_id = loaded.ensure_toc_entry("customAuthor");
        CHECK(new_key_id == 52u);
        CHECK(loaded.ensure_toc_entry("customAuthor") == 52u);
        auto* wi_mut = loaded.find_chunk("WorldInfo");
        REQUIRE(wi_mut != nullptr);
        wi_mut->data = loaded.encode_dict_entries(std::vector<MapDictEntry>{
            { 0u, "customAuthor", MapDictValueType::AsciiString, std::string("Modder") }
        });

        const MapFile reparsed = MapFile::from_bytes(loaded.to_bytes(false));
        const auto* reparsed_custom = reparsed.find_chunk("CustomModChunk");
        REQUIRE(reparsed_custom != nullptr);
        CHECK(reparsed_custom->data == custom_payload);
    }

    SECTION("Enforces I/O errors, max_bytes, depth limits, TOC bounds, and 64-bit heightmap math") {
        CHECK_THROWS_AS((void)MapFile::from_file(temp.root() / "missing.map"), MapIoError);

        const fs::path locked_path = temp.write_bytes("locked.map", raw_ckmp);
        ScopedMapFileLock lock{ locked_path };
        REQUIRE(lock.is_locked());
        CHECK_THROWS_AS((void)MapFile::from_file(locked_path), MapIoError);

        const fs::path ok_path = temp.write_bytes("ok.map", raw_ckmp);
        CHECK_THROWS_AS((void)MapFile::from_file(ok_path, 0u), std::invalid_argument);
        CHECK_THROWS_AS((void)MapFile::from_file(ok_path, 16u), MapSecurityError);
        CHECK_THROWS_AS((void)MapFile::from_bytes(raw_ckmp, 16u), MapSecurityError);

        // Malformed CkMp cases
        CHECK_THROWS_AS((void)MapFile::from_bytes(std::vector<std::uint8_t>{ 'N', 'O', 'P', 'E', 0, 0, 0, 0 }), MapParseError);
        CHECK_THROWS_AS((void)MapFile::from_bytes(std::vector<std::uint8_t>{ 'E', 'A', 'R', 0x00u, 1 }), MapParseError);

        std::vector<std::uint8_t> toc_overflow = { 'C', 'k', 'M', 'p' };
        append_u32_le(toc_overflow, static_cast<std::uint32_t>(MAX_MAP_TOC_ENTRIES + 1u));
        CHECK_THROWS_AS((void)MapFile::from_bytes(toc_overflow), MapSecurityError);

        std::vector<std::uint8_t> trunc_chunk = { 'C', 'k', 'M', 'p', 0, 0, 0, 0, 1, 2, 3 };
        CHECK_THROWS_AS((void)MapFile::from_bytes(trunc_chunk), MapParseError);

        // Chunk payload exceeding enclosing buffer
        std::vector<std::uint8_t> bad_size = { 'C', 'k', 'M', 'p', 0, 0, 0, 0 };
        append_u32_le(bad_size, 1u);
        append_u16_le(bad_size, 1u);
        append_u32_le(bad_size, 999u);
        CHECK_THROWS_AS((void)MapFile::from_bytes(bad_size), MapParseError);

        // Nesting depth > MAX_MAP_CHUNK_DEPTH (33 nested ScriptList containers)
        SyntheticToc deep_toc;
        const std::uint32_t sl_id = deep_toc.add("ScriptList", 1u);
        std::vector<std::uint8_t> nested;
        for (std::size_t d = 0; d <= MAX_MAP_CHUNK_DEPTH + 1u; ++d) {
            std::vector<std::uint8_t> wrapper;
            append_chunk(wrapper, sl_id, 1u, nested);
            nested = std::move(wrapper);
        }
        CHECK_THROWS_AS((void)MapFile::from_bytes(deep_toc.build_ckmp(nested)), MapSecurityError);

        // Serialization guard: unregistered chunk with id == 0 throws MapParseError
        MapFile unreg = MapFile::from_bytes(raw_ckmp);
        unreg.chunks().push_back(MapChunk{ 0u, "UnregisteredChunk", 1u, 0u, 0u, false,{},{} });
        CHECK_THROWS_AS((void)unreg.serialize_ckmp(), MapParseError);
        CHECK_THROWS_AS((void)unreg.ensure_toc_entry(std::string(256u, 'a')), MapParseError);

        // Parsed pure containers must not duplicate raw child bytes in chunk.data
        const MapChunk* objects_container = unreg.find_chunk("ObjectsList");
        REQUIRE(objects_container != nullptr);
        CHECK(objects_container->is_container);
        CHECK_FALSE(objects_container->children.empty());
        CHECK(objects_container->data.empty());

        // Truncated TOC claiming MAX_MAP_TOC_ENTRIES fails cleanly without over-reserving
        std::vector<std::uint8_t> trunc_toc = { 'C', 'k', 'M', 'p' };
        append_u32_le(trunc_toc, static_cast<std::uint32_t>(MAX_MAP_TOC_ENTRIES));
        CHECK_THROWS_AS((void)MapFile::from_bytes(trunc_toc), MapParseError);

        // Serialization guard: nesting depth > MAX_MAP_CHUNK_DEPTH throws MapSecurityError
        MapFile too_deep = MapFile::from_bytes(raw_ckmp);
        const std::uint32_t root_sl_id = too_deep.ensure_toc_entry("ScriptList");
        std::vector<MapChunk> chain;
        chain.reserve(MAX_MAP_CHUNK_DEPTH + 2u);
        for (std::size_t d = 0; d <= MAX_MAP_CHUNK_DEPTH + 1u; ++d) {
            chain.push_back(MapChunk{ root_sl_id, "ScriptList", 1u, 0u, 0u, true,{},{} });
        }
        MapChunk built = std::move(chain.back());
        chain.pop_back();
        while (!chain.empty()) {
            chain.back().children.push_back(std::move(built));
            built = std::move(chain.back());
            chain.pop_back();
        }
        too_deep.chunks().push_back(std::move(built));
        CHECK_THROWS_AS((void)too_deep.serialize_ckmp(), MapSecurityError);

        // 64-bit area_cells overflow check (100000 * 100000 overflows 32-bit uint32_t and exceeds MAX_MAP_UNCOMPRESSED_SIZE)
        MapChunk huge_hm;
        huge_hm.version = 3u;
        append_u32_le(huge_hm.data, 100000u);
        append_u32_le(huge_hm.data, 100000u);
        append_u32_le(huge_hm.data, 0u);
        append_u32_le(huge_hm.data, 0u);
        CHECK_THROWS_AS((void)decode_heightmap(huge_hm), MapSecurityError);
    }
}

TEST_CASE("lotm::map extract_map_references scans all asset domains without MapChunk tree allocation", "[map][references]") {
    ScopedMapTempDir temp;

    auto build_full_map = [](std::uint16_t blend_version, std::uint16_t script_version) {
        SyntheticToc toc;
        const std::uint32_t id_hm = toc.add("HeightMapData");
        const std::uint32_t id_bt = toc.add("BlendTileData");
        const std::uint32_t id_objs = toc.add("ObjectsList");
        const std::uint32_t id_obj = toc.add("Object");
        const std::uint32_t id_sides = toc.add("SidesList");
        const std::uint32_t id_bl = toc.add("BuildLists");
        const std::uint32_t id_teams = toc.add("Teams");
        const std::uint32_t id_psl = toc.add("PlayerScriptsList");
        const std::uint32_t id_sl = toc.add("ScriptList");
        const std::uint32_t id_sg = toc.add("ScriptGroup");
        const std::uint32_t id_sc = toc.add("Script");
        const std::uint32_t id_or = toc.add("OrCondition");
        const std::uint32_t id_cond = toc.add("Condition");
        const std::uint32_t id_act = toc.add("ScriptAction");
        const std::uint32_t id_actf = toc.add("ScriptActionFalse");
        const std::uint32_t id_gl = toc.add("GlobalLighting");
        const std::uint32_t id_op = toc.add("TEST_OP");

        (void)toc.add("waypointName");
        (void)toc.add("objectName");
        (void)toc.add("originalOwner");
        (void)toc.add("objectUpgradesList");
        (void)toc.add("playerName");
        (void)toc.add("teamUnitType1");
        (void)toc.add("teamUnitUpgradeList1");

        // ObjectsList: 1 unit + 1 waypoint (excluded from objects)
        const auto unit_dict = encode_dict(
            std::vector<MapDictEntry>{
                { 0u, "objectName", MapDictValueType::AsciiString, std::string("GateGuard") },
                { 0u, "originalOwner", MapDictValueType::AsciiString, std::string("PlyrGondor") },
                { 0u, "objectUpgradesList", MapDictValueType::AsciiString, std::string("Upgrade_ForgedBlades Upgrade_HeavyArmor") }
        },
            toc.name_to_id
        );
        const auto wp_dict = encode_dict(
            std::vector<MapDictEntry>{
                { 0u, "waypointName", MapDictValueType::AsciiString, std::string("Player_1_Start") }
        },
            toc.name_to_id
        );
        std::vector<std::uint8_t> objs_body;
        append_chunk(
            objs_body, id_obj, 3u,
            make_object_payload(10.0f, 20.0f, 0.0f, 0.0f, 0u, "GondorTowerShieldGuard", unit_dict)
        );
        append_chunk(
            objs_body, id_obj, 3u,
            make_object_payload(5.0f, 5.0f, 0.0f, 0.0f, 0u, "*Waypoints/Waypoint", wp_dict)
        );

        // SidesList v6 with 1 build-list item
        std::vector<std::uint8_t> sides_body;
        sides_body.push_back(1u);
        append_u32_le(sides_body, 1u);
        const auto side_dict = encode_dict(
            std::vector<MapDictEntry>{
                { 0u, "playerName", MapDictValueType::AsciiString, std::string("PlyrGondor") }
        },
            toc.name_to_id
        );
        sides_body.insert(sides_body.end(), side_dict.begin(), side_dict.end());
        append_u32_le(sides_body, 1u);
        const auto side_build = make_build_item("Barracks1", "GondorBarracks", "");
        sides_body.insert(sides_body.end(), side_build.begin(), side_build.end());

        // BuildLists v1 with 1 build-list item
        std::vector<std::uint8_t> bl_body;
        append_u32_le(bl_body, 1u);
        append_u32_le(bl_body, (1u << 8u) | 3u);
        append_u32_le(bl_body, 1u);
        const auto bl_item = make_build_item("Farm1", "GondorFarm", "");
        bl_body.insert(bl_body.end(), bl_item.begin(), bl_item.end());

        // Teams v1
        std::vector<std::uint8_t> teams_body;
        append_u32_le(teams_body, 1u);
        const auto team_dict = encode_dict(
            std::vector<MapDictEntry>{
                { 0u, "teamUnitType1", MapDictValueType::AsciiString, std::string("RohanRohirrim") },
                { 0u, "teamUnitUpgradeList1", MapDictValueType::AsciiString, std::string("Upgrade_RohanHorseShields") }
        },
            toc.name_to_id
        );
        teams_body.insert(teams_body.end(), team_dict.begin(), team_dict.end());

        // Scripts (ScriptGroup v3 -> Script v2 or v4 -> OrCondition/Condition, ScriptAction, ScriptActionFalse)
        const std::size_t cond_tail = (script_version >= 4u) ? 8u : 0u;
        const std::size_t act_tail = (script_version >= 4u) ? 4u : 0u;
        const auto cond_leaf = make_script_leaf(
            3u, id_op,
            {
                { 16u, "" }, // COORD3D must be skipped as 12 bytes
                { 15u, "MordorTroll" },
                { 61u, "SingleTokenHero" },
                { 61u, "Player Heroes LIST" }
            },
            cond_tail
        );
        std::vector<std::uint8_t> or_body;
        append_chunk(or_body, id_cond, (script_version >= 4u) ? 6u : 4u, cond_leaf);

        const auto act_leaf = make_script_leaf(
            10u, id_op,
            {
                { 12u, "HornOfGondor" },
                { 22u, "Music_Erebor" },
                { 25u, "SCRIPT:Objective_01" },
                { 31u, "SpecialAbilityElvenWood" },
                { 32u, "SCIENCE_Heal" },
                { 33u, "Upgrade_BannerCarrier" }
            },
            act_tail
        );
        const auto actf_leaf = make_script_leaf(
            11u, id_op,
            {
                { 99u, "TOOLTIP:FallbackKey" },
                { 99u, "bad:colon:value" },
                { 99u, "123:InvalidCategory" }
            },
            act_tail
        );

        std::vector<std::uint8_t> script_body;
        append_ascii_u16(script_body, "IntroScript");
        append_ascii_u16(script_body, "");
        append_ascii_u16(script_body, "");
        append_ascii_u16(script_body, "");
        script_body.insert(script_body.end(), 6u, 1u);
        append_u32_le(script_body, 0u); // delay (v2+)
        if (script_version >= 4u) {
            script_body.insert(script_body.end(), 7u, 0u);
            append_ascii_u16(script_body, "");
            append_ascii_u16(script_body, "ALL");
        }
        append_chunk(script_body, id_or, 1u, or_body);
        append_chunk(script_body, id_act, (script_version >= 4u) ? 3u : 2u, act_leaf);
        append_chunk(script_body, id_actf, (script_version >= 4u) ? 3u : 2u, actf_leaf);

        std::vector<std::uint8_t> group_body;
        append_ascii_u16(group_body, "MainGroup");
        group_body.push_back(1u);
        group_body.push_back(0u);
        append_chunk(group_body, id_sc, script_version, script_body);

        std::vector<std::uint8_t> sl_body;
        append_chunk(sl_body, id_sg, 3u, group_body);

        std::vector<std::uint8_t> psl_body;
        append_chunk(psl_body, id_sl, 1u, sl_body);

        std::vector<std::uint8_t> map_body;
        append_chunk(map_body, id_hm, 5u, make_heightmap_payload(8u, 8u, 1u, 5u, 1u));
        append_chunk(
            map_body, id_bt, blend_version,
            make_blendtile_payload(8u, 8u, blend_version, { "GrassShire01", "CliffErebor02" })
        );
        append_chunk(map_body, id_objs, 3u, objs_body);
        append_chunk(map_body, id_sides, 6u, sides_body);
        append_chunk(map_body, id_bl, 1u, bl_body);
        append_chunk(map_body, id_teams, 1u, teams_body);
        append_chunk(map_body, id_psl, (script_version >= 4u) ? 1u : 5u, psl_body);
        append_chunk(map_body, id_gl, 8u, std::vector<std::uint8_t>(1360u, 0u)); // skipped in O(1)

        return toc.build_ckmp(map_body);
        };

    SECTION("Extracts full reference set across BlendTileData v14, v15, v18 and Script v2, v4") {
        for (const auto [bt_ver, sc_ver] : {
            std::pair<std::uint16_t, std::uint16_t>{ std::uint16_t{ 14 }, std::uint16_t{ 2 } },
            std::pair<std::uint16_t, std::uint16_t>{ std::uint16_t{ 15 }, std::uint16_t{ 2 } },
            std::pair<std::uint16_t, std::uint16_t>{ std::uint16_t{ 18 }, std::uint16_t{ 4 } }
            }) {
            const auto raw = build_full_map(bt_ver, sc_ver);
            const auto ear = compress_ear_refpack(raw);

            const MapReferenceSet refs = extract_map_references(ear, true);
            CHECK(contains(refs.objects, "GondorTowerShieldGuard"));
            CHECK(contains(refs.objects, "GondorBarracks"));
            CHECK(contains(refs.objects, "GondorFarm"));
            CHECK(contains(refs.objects, "RohanRohirrim"));
            CHECK(contains(refs.objects, "MordorTroll"));
            CHECK(contains(refs.objects, "SingleTokenHero"));
            CHECK_FALSE(contains(refs.objects, "*Waypoints/Waypoint"));
            CHECK_FALSE(contains(refs.objects, "Player Heroes LIST"));

            CHECK(contains(refs.audio_events, "HornOfGondor"));
            CHECK(contains(refs.audio_events, "Music_Erebor"));
            CHECK(contains(refs.upgrades, "Upgrade_ForgedBlades"));
            CHECK(contains(refs.upgrades, "Upgrade_HeavyArmor"));
            CHECK(contains(refs.upgrades, "Upgrade_RohanHorseShields"));
            CHECK(contains(refs.upgrades, "Upgrade_BannerCarrier"));
            CHECK(contains(refs.sciences, "SCIENCE_Heal"));
            CHECK(contains(refs.special_powers, "SpecialAbilityElvenWood"));
            CHECK(contains(refs.string_keys, "SCRIPT:Objective_01"));
            CHECK(contains(refs.string_keys, "TOOLTIP:FallbackKey"));
            CHECK_FALSE(contains(refs.string_keys, "bad:colon:value"));
            CHECK_FALSE(contains(refs.string_keys, "123:InvalidCategory"));
            CHECK(contains(refs.terrain_textures, "GrassShire01"));
            CHECK(contains(refs.terrain_textures, "CliffErebor02"));
            CHECK(contains(refs.waypoint_names, "Player_1_Start"));
            CHECK(contains(refs.object_names, "GateGuard"));
            CHECK(contains(refs.original_owners, "PlyrGondor"));

            // include_terrain = false skips BlendTileData TextureClass scanning
            const MapReferenceSet no_terrain = extract_map_references(raw, false);
            CHECK(no_terrain.terrain_textures.empty());
            CHECK(contains(no_terrain.objects, "GondorTowerShieldGuard"));
        }
    }

    SECTION("File overload releases handles and enforces I/O and security guards") {
        const auto raw = build_full_map(18u, 4u);
        const fs::path map_path = temp.write_bytes("gda\xC5\x84sk/ref_test.map", compress_ear_refpack(raw));

        const MapReferenceSet refs = extract_map_references(map_path, true);
        CHECK(contains(refs.objects, "GondorTowerShieldGuard"));

        CHECK_THROWS_AS((void)extract_map_references(temp.root() / "missing.map"), MapIoError);
        CHECK_THROWS_AS((void)extract_map_references(map_path, true, 0u), std::invalid_argument);
        CHECK_THROWS_AS((void)extract_map_references(map_path, true, 32u), MapSecurityError);

        ScopedMapFileLock lock{ map_path };
        REQUIRE(lock.is_locked());
        CHECK_THROWS_AS((void)extract_map_references(map_path), MapIoError);
    }

    SECTION("Enforces script nesting depth limit during reference extraction") {
        SyntheticToc toc;
        const std::uint32_t id_psl = toc.add("PlayerScriptsList");
        const std::uint32_t id_sg = toc.add("ScriptGroup");

        std::vector<std::uint8_t> nested;
        for (std::size_t d = 0; d <= MAX_MAP_CHUNK_DEPTH + 1u; ++d) {
            std::vector<std::uint8_t> group_payload;
            append_ascii_u16(group_payload, "G");
            group_payload.push_back(1u);
            group_payload.push_back(0u);
            group_payload.insert(group_payload.end(), nested.begin(), nested.end());

            std::vector<std::uint8_t> wrapped;
            append_chunk(wrapped, id_sg, 3u, group_payload);
            nested = std::move(wrapped);
        }

        std::vector<std::uint8_t> body;
        append_chunk(body, id_psl, 1u, nested);
        CHECK_THROWS_AS((void)extract_map_references(toc.build_ckmp(body)), MapSecurityError);
    }

    SECTION("Rejects wraparound BlendTileData dimensions without bogus texture names") {
        SyntheticToc toc;
        const std::uint32_t id_hm = toc.add("HeightMapData");
        const std::uint32_t id_bt = toc.add("BlendTileData");

        std::vector<std::uint8_t> hm_payload;
        append_u32_le(hm_payload, 0x40000000u);
        append_u32_le(hm_payload, 0x40000000u);
        append_u32_le(hm_payload, 0u);
        append_u32_le(hm_payload, 0u);

        std::vector<std::uint8_t> bt_payload;
        append_u32_le(bt_payload, 0u); // num_bitmap
        append_u32_le(bt_payload, 0u); // num_blended
        append_u32_le(bt_payload, 0u); // num_cliff
        append_u32_le(bt_payload, 1u); // class_count
        bt_payload.resize(bt_payload.size() + 16u, 0u);
        append_ascii_u16(bt_payload, "FakeWrappedTexture");

        std::vector<std::uint8_t> body;
        append_chunk(body, id_hm, 3u, hm_payload);
        append_chunk(body, id_bt, 14u, bt_payload);

        const MapReferenceSet refs = extract_map_references(toc.build_ckmp(body), true);
        CHECK(refs.terrain_textures.empty());
    }

    SECTION("Extracts WorldInfo str keys, aligns key grammar, handles DIALOG/direct Script, Blend-before-Height, and span errors") {
        // Direct span overload error branches
        CHECK_THROWS_AS((void)extract_map_references(std::vector<std::uint8_t>{ 'N', 'O', 'P', 'E', 0, 0, 0, 0 }), MapParseError);
        {
            std::vector<std::uint8_t> bad_toc = { 'C', 'k', 'M', 'p' };
            append_u32_le(bad_toc, MAX_MAP_TOC_ENTRIES + 1u);
            CHECK_THROWS_AS((void)extract_map_references(bad_toc), MapSecurityError);

            std::vector<std::uint8_t> trunc_toc_len = { 'C', 'k', 'M', 'p' };
            append_u32_le(trunc_toc_len, 1u);
            CHECK_THROWS_AS((void)extract_map_references(trunc_toc_len), MapParseError);

            std::vector<std::uint8_t> trunc_toc_name = { 'C', 'k', 'M', 'p' };
            append_u32_le(trunc_toc_name, 1u);
            trunc_toc_name.push_back(10u);
            trunc_toc_name.push_back('A');
            CHECK_THROWS_AS((void)extract_map_references(trunc_toc_name), MapParseError);

            std::vector<std::uint8_t> trunc_toc_id = { 'C', 'k', 'M', 'p' };
            append_u32_le(trunc_toc_id, 1u);
            trunc_toc_id.push_back(1u);
            trunc_toc_id.push_back('A');
            CHECK_THROWS_AS((void)extract_map_references(trunc_toc_id), MapParseError);

            SyntheticToc t;
            const std::uint32_t id_x = t.add("X");
            const std::vector<std::uint8_t> trunc_hdr_body = { 1u, 2u, 3u };
            std::vector<std::uint8_t> trunc_hdr = t.build_ckmp(trunc_hdr_body);
            CHECK_THROWS_AS((void)extract_map_references(trunc_hdr), MapParseError);

            std::vector<std::uint8_t> trunc_payload;
            append_u32_le(trunc_payload, id_x);
            append_u16_le(trunc_payload, 1u);
            append_u32_le(trunc_payload, 99u);
            CHECK_THROWS_AS((void)extract_map_references(t.build_ckmp(trunc_payload)), MapParseError);

            std::vector<std::uint8_t> small_raw = t.build_ckmp({});
            CHECK_THROWS_AS((void)extract_map_references(small_raw, true, 4u), MapSecurityError);
        }

        // WorldInfo .str keys, aligned str-key grammar, DIALOG param 21, direct ScriptList->Script, BlendTileData before HeightMapData
        SyntheticToc toc;
        const std::uint32_t id_wi = toc.add("WorldInfo");
        const std::uint32_t id_map_name = toc.add("mapName");
        const std::uint32_t id_map_desc = toc.add("mapDescription");
        const std::uint32_t id_bad_key = toc.add("badKey");
        const std::uint32_t id_hm = toc.add("HeightMapData");
        const std::uint32_t id_bt = toc.add("BlendTileData");
        const std::uint32_t id_psl = toc.add("PlayerScriptsList");
        const std::uint32_t id_sl = toc.add("ScriptList");
        const std::uint32_t id_sc = toc.add("Script");
        const std::uint32_t id_act = toc.add("ScriptAction");

        std::vector<MapDictEntry> wi_entries = {
            { id_map_name, "mapName", MapDictValueType::AsciiString, std::string("MAP:Good-Name.1") },
            { id_map_desc, "mapDescription", MapDictValueType::AsciiString, std::string("C:TooShort") },
            { id_bad_key, "badKey", MapDictValueType::AsciiString, std::string("MAP:TrailingDot.") },
        };
        const auto wi_payload = encode_dict(wi_entries, toc.name_to_id);

        // Minimal 2x2 BlendTileData v18 placed BEFORE HeightMapData
        std::vector<std::uint8_t> bt_payload;
        append_u32_le(bt_payload, 4u);
        bt_payload.resize(4u + 4u * 15u + 6u * 2u, 0u);
        append_u32_le(bt_payload, 1u);
        append_u32_le(bt_payload, 1u);
        append_u32_le(bt_payload, 1u);
        append_u32_le(bt_payload, 1u);
        bt_payload.resize(bt_payload.size() + 16u, 0u);
        append_ascii_u16(bt_payload, "BeforeHeightTex");

        std::vector<std::uint8_t> hm_payload;
        append_u32_le(hm_payload, 2u);
        append_u32_le(hm_payload, 2u);
        append_u32_le(hm_payload, 0u);
        append_u32_le(hm_payload, 0u);
        append_u32_le(hm_payload, 4u);
        hm_payload.resize(hm_payload.size() + 8u, 0u);

        // Direct ScriptList -> Script with DIALOG param (21) and key grammar check
        std::vector<std::uint8_t> act_payload;
        append_u32_le(act_payload, 7u); // opcode
        append_u32_le(act_payload, (id_act << 8u) | 3u);
        append_u32_le(act_payload, 2u); // param_count
        append_u32_le(act_payload, 21u); // DIALOG
        append_u32_le(act_payload, 0u);
        append_u32_le(act_payload, 0u);
        append_ascii_u16(act_payload, "VoiceIntro");
        append_u32_le(act_payload, 5u); // generic string
        append_u32_le(act_payload, 0u);
        append_u32_le(act_payload, 0u);
        append_ascii_u16(act_payload, "GUI:Sub-Key.2");

        std::vector<std::uint8_t> sc_payload;
        append_ascii_u16(sc_payload, "DirectScript");
        append_ascii_u16(sc_payload, "");
        append_ascii_u16(sc_payload, "");
        append_ascii_u16(sc_payload, "");
        sc_payload.insert(sc_payload.end(), 6u, 0u);
        append_u32_le(sc_payload, 0u); // v2 delay
        append_chunk(sc_payload, id_act, 2u, act_payload);

        std::vector<std::uint8_t> sl_payload;
        append_chunk(sl_payload, id_sc, 2u, sc_payload);
        std::vector<std::uint8_t> psl_payload;
        append_chunk(psl_payload, id_sl, 1u, sl_payload);

        std::vector<std::uint8_t> body;
        append_chunk(body, id_wi, 1u, wi_payload);
        append_chunk(body, id_bt, 18u, bt_payload);
        append_chunk(body, id_hm, 5u, hm_payload);
        append_chunk(body, id_psl, 5u, psl_payload);

        const MapReferenceSet refs = extract_map_references(toc.build_ckmp(body), true);
        CHECK(std::find(refs.string_keys.begin(), refs.string_keys.end(), "MAP:Good-Name.1") != refs.string_keys.end());
        CHECK(std::find(refs.string_keys.begin(), refs.string_keys.end(), "GUI:Sub-Key.2") != refs.string_keys.end());
        CHECK(std::find(refs.string_keys.begin(), refs.string_keys.end(), "C:TooShort") == refs.string_keys.end());
        CHECK(std::find(refs.string_keys.begin(), refs.string_keys.end(), "MAP:TrailingDot.") == refs.string_keys.end());
        CHECK(std::find(refs.audio_events.begin(), refs.audio_events.end(), "VoiceIntro") != refs.audio_events.end());
        CHECK(std::find(refs.terrain_textures.begin(), refs.terrain_textures.end(), "BeforeHeightTex") != refs.terrain_textures.end());
    }
}
