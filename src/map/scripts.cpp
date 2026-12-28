/**
 * @file src/map/scripts.cpp
 * @brief Implementation of SAGE PlayerScriptsList (v1/v5) AST decoding, encoding, and disassembly.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/scripts.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>

#include <core/endian.hpp>

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <locale>
#include <sstream>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace lotm::map {

    namespace {

        static_assert(sizeof(float) == sizeof(std::uint32_t), "IEEE-754 32-bit float required.");

        [[nodiscard]] bool read_u16_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint16_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 2u) {
                return false;
            }
            std::uint16_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 2u;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_u32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint32_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 4u) {
                return false;
            }
            std::uint32_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 4u;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_f32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            float& out
        ) noexcept {
            std::uint32_t bits = 0;
            if (!read_u32_le(buf, pos, bits)) {
                return false;
            }
            out = std::bit_cast<float>(bits);
            return true;
        }

        [[nodiscard]] bool read_ascii_u16(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::string& out
        ) {
            std::uint16_t len = 0;
            if (!read_u16_le(buf, pos, len) || len > buf.size() - pos) {
                return false;
            }
            out.assign(
                reinterpret_cast<const char*>(buf.data() + pos),
                static_cast<std::size_t>(len)
            );
            pos += len;
            return true;
        }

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
            if (text.size() > (std::numeric_limits<std::uint16_t>::max)()) {
                throw MapParseError("Script ASCII string exceeds 65535 bytes.");
            }
            append_u16_le(out, static_cast<std::uint16_t>(text.size()));
            out.insert(out.end(), text.begin(), text.end());
        }

        void append_inline_chunk(
            std::vector<std::uint8_t>& out,
            std::uint32_t id,
            std::uint16_t version,
            std::span<const std::uint8_t> payload
        ) {
            if (payload.size() > (std::numeric_limits<std::uint32_t>::max)()) {
                throw MapSecurityError("Encoded script child chunk exceeds 32-bit size limit.");
            }
            append_u32_le(out, id);
            append_u16_le(out, version);
            append_u32_le(out, static_cast<std::uint32_t>(payload.size()));
            out.insert(out.end(), payload.begin(), payload.end());
        }

        [[nodiscard]] bool parse_inline_chunk(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            std::string_view& name_out,
            std::uint16_t& version_out,
            std::span<const std::uint8_t>& payload_out
        ) noexcept {
            std::uint32_t id = 0;
            std::uint32_t data_size = 0;
            if (!read_u32_le(buf, pos, id) ||
                !read_u16_le(buf, pos, version_out) ||
                !read_u32_le(buf, pos, data_size) ||
                data_size > buf.size() - pos) {
                return false;
            }
            const auto it = toc_map.find(id);
            name_out = (it != toc_map.end()) ? std::string_view(it->second) : std::string_view{};
            payload_out = buf.subspan(pos, data_size);
            pos += data_size;
            return true;
        }

        [[nodiscard]] std::vector<MapScriptParam> decode_params(
            std::span<const std::uint8_t> payload,
            std::size_t& pos,
            std::uint32_t param_count
        ) {
            std::vector<MapScriptParam> params;
            params.reserve((std::min<std::size_t>)(param_count, (payload.size() - pos) / 14u));

            for (std::uint32_t i = 0; i < param_count; ++i) {
                MapScriptParam p;
                if (!read_u32_le(payload, pos, p.param_type)) {
                    throw MapParseError("Truncated script parameter type.");
                }
                if (p.param_type == SCRIPT_PARAM_COORD3D) {
                    if (!read_f32_le(payload, pos, p.coord_x) ||
                        !read_f32_le(payload, pos, p.coord_y) ||
                        !read_f32_le(payload, pos, p.coord_z)) {
                        throw MapParseError("Truncated COORD3D script parameter.");
                    }
                }
                else {
                    std::uint32_t raw_int = 0;
                    if (!read_u32_le(payload, pos, raw_int) ||
                        !read_f32_le(payload, pos, p.real_value) ||
                        !read_ascii_u16(payload, pos, p.string_value)) {
                        throw MapParseError("Truncated script parameter payload.");
                    }
                    p.int_value = static_cast<std::int32_t>(raw_int);
                }
                params.push_back(std::move(p));
            }
            return params;
        }

        void encode_params(std::span<const MapScriptParam> params, std::vector<std::uint8_t>& out) {
            append_u32_le(out, static_cast<std::uint32_t>(params.size()));
            for (const auto& p : params) {
                append_u32_le(out, p.param_type);
                if (p.param_type == SCRIPT_PARAM_COORD3D) {
                    append_f32_le(out, p.coord_x);
                    append_f32_le(out, p.coord_y);
                    append_f32_le(out, p.coord_z);
                }
                else {
                    append_u32_le(out, static_cast<std::uint32_t>(p.int_value));
                    append_f32_le(out, p.real_value);
                    append_ascii_u16(out, p.string_value);
                }
            }
        }

        struct TocRollbackGuard {
            MapFile& map_file;
            std::size_t saved_size;
            bool committed{ false };
            explicit TocRollbackGuard(MapFile& mf) noexcept
                : map_file(mf), saved_size(mf.toc().size()) {}
            ~TocRollbackGuard() {
                if (!committed) {
                    map_file.rollback_toc(saved_size);
                }
            }
        };

        [[nodiscard]] std::uint32_t compute_children_data_size(
            const std::vector<MapChunk>& children
        ) {
            constexpr std::uint64_t kMaxU32 = (std::numeric_limits<std::uint32_t>::max)();
            std::uint64_t total = 0;
            for (const auto& child : children) {
                const std::uint64_t entry_size = 10ULL + static_cast<std::uint64_t>(child.data_size);
                if (entry_size > kMaxU32 - total) {
                    throw MapSecurityError("Child chunk container size exceeds 32-bit chunk limit.");
                }
                total += entry_size;
            }
            return static_cast<std::uint32_t>(total);
        }

        [[nodiscard]] MapCondition decode_condition(
            std::span<const std::uint8_t> payload,
            std::uint16_t version,
            const std::unordered_map<std::uint32_t, std::string>& toc_map
        ) {
            std::size_t pos = 0;
            std::uint32_t name_key = 0;
            std::uint32_t param_count = 0;

            MapCondition cond;
            cond.version = version;
            if (!read_u32_le(payload, pos, cond.opcode) ||
                !read_u32_le(payload, pos, name_key) ||
                !read_u32_le(payload, pos, param_count)) {
                throw MapParseError("Truncated Condition chunk header.");
            }
            const std::uint32_t key_id = name_key >> 8u;
            cond.name_key_id = key_id;
            const auto it = toc_map.find(key_id);
            if (it != toc_map.end()) {
                cond.name = it->second;
            }

            cond.params = decode_params(payload, pos, param_count);
            if (version >= 6u) {
                if (payload.size() - pos < 8u) {
                    throw MapParseError("Truncated Condition v6+ tail.");
                }
                (void)read_u32_le(payload, pos, cond.v6_enabled);
                (void)read_u32_le(payload, pos, cond.is_inverted);
            }
            return cond;
        }

        [[nodiscard]] MapAction decode_action(
            std::span<const std::uint8_t> payload,
            std::uint16_t version,
            const std::unordered_map<std::uint32_t, std::string>& toc_map
        ) {
            std::size_t pos = 0;
            std::uint32_t name_key = 0;
            std::uint32_t param_count = 0;

            MapAction act;
            act.version = version;
            if (!read_u32_le(payload, pos, act.opcode) ||
                !read_u32_le(payload, pos, name_key) ||
                !read_u32_le(payload, pos, param_count)) {
                throw MapParseError("Truncated ScriptAction chunk header.");
            }
            const std::uint32_t key_id = name_key >> 8u;
            act.name_key_id = key_id;
            const auto it = toc_map.find(key_id);
            if (it != toc_map.end()) {
                act.name = it->second;
            }

            act.params = decode_params(payload, pos, param_count);
            if (version >= 3u) {
                if (payload.size() - pos < 4u) {
                    throw MapParseError("Truncated ScriptAction v3+ tail.");
                }
                (void)read_u32_le(payload, pos, act.v3_enabled);
            }
            return act;
        }

        [[nodiscard]] MapScript decode_script_payload(
            std::span<const std::uint8_t> payload,
            std::uint16_t version,
            const std::unordered_map<std::uint32_t, std::string>& toc_map
        ) {
            std::size_t pos = 0;
            MapScript script;
            script.version = version;

            if (!read_ascii_u16(payload, pos, script.name) ||
                !read_ascii_u16(payload, pos, script.comment) ||
                !read_ascii_u16(payload, pos, script.condition_comment) ||
                !read_ascii_u16(payload, pos, script.action_comment) ||
                payload.size() - pos < 6u) {
                throw MapParseError("Truncated Script chunk header.");
            }

            script.is_active = (payload[pos++] != 0u);
            script.is_one_shot = (payload[pos++] != 0u);
            script.easy = (payload[pos++] != 0u);
            script.normal = (payload[pos++] != 0u);
            script.hard = (payload[pos++] != 0u);
            script.is_subroutine = (payload[pos++] != 0u);

            if (version >= 2u) {
                if (!read_u32_le(payload, pos, script.delay_eval_seconds)) {
                    throw MapParseError("Truncated Script v2+ delay field.");
                }
            }
            if (version >= 4u) {
                if (!read_u32_le(payload, pos, script.v4_flags) || payload.size() - pos < 3u) {
                    throw MapParseError("Truncated Script v4 header flags.");
                }
                script.v4_b1 = payload[pos++];
                script.v4_b2 = payload[pos++];
                script.v4_b3 = payload[pos++];
                if (!read_ascii_u16(payload, pos, script.v4_target) ||
                    !read_ascii_u16(payload, pos, script.v4_scope)) {
                    throw MapParseError("Truncated Script v4 target/scope strings.");
                }
            }

            while (pos < payload.size()) {
                std::string_view child_name;
                std::uint16_t child_ver = 0;
                std::span<const std::uint8_t> child_payload;
                if (!parse_inline_chunk(payload, pos, toc_map, child_name, child_ver, child_payload)) {
                    throw MapParseError("Malformed child chunk inside Script '" + script.name + "'.");
                }

                if (child_name == "OrCondition") {
                    std::vector<MapCondition> and_clause;
                    std::size_t cpos = 0;
                    while (cpos < child_payload.size()) {
                        std::string_view cond_name;
                        std::uint16_t cond_ver = 0;
                        std::span<const std::uint8_t> cond_payload;
                        if (!parse_inline_chunk(
                            child_payload, cpos, toc_map, cond_name, cond_ver, cond_payload
                        )) {
                            throw MapParseError("Malformed Condition chunk inside OrCondition.");
                        }
                        if (cond_name == "Condition") {
                            and_clause.push_back(decode_condition(cond_payload, cond_ver, toc_map));
                        }
                    }
                    script.or_conditions.push_back(std::move(and_clause));
                }
                else if (child_name == "ScriptAction") {
                    script.actions.push_back(decode_action(child_payload, child_ver, toc_map));
                }
                else if (child_name == "ScriptActionFalse") {
                    script.false_actions.push_back(decode_action(child_payload, child_ver, toc_map));
                }
            }

            return script;
        }

        [[nodiscard]] MapScriptGroup decode_group_payload(
            std::span<const std::uint8_t> payload,
            std::uint16_t version,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            std::size_t initial_depth
        ) {
            struct GroupDecodeTask {
                MapScriptGroup* target{ nullptr };
                std::span<const std::uint8_t> children_span{};
                std::size_t depth{ 0 };
            };

            auto parse_group_header = [](
                std::span<const std::uint8_t> data,
                std::uint16_t ver,
                MapScriptGroup& out_group
                ) -> std::span<const std::uint8_t> {
                    std::size_t pos = 0;
                    out_group.version = ver;
                    if (!read_ascii_u16(data, pos, out_group.name) || data.size() - pos < 2u) {
                        throw MapParseError("Truncated ScriptGroup header.");
                    }
                    out_group.is_active = (data[pos++] != 0u);
                    out_group.is_subroutine = (data[pos++] != 0u);
                    return data.subspan(pos);
                };

            MapScriptGroup root;
            const auto root_children = parse_group_header(payload, version, root);

            std::vector<GroupDecodeTask> stack;
            stack.push_back(GroupDecodeTask{ &root, root_children, initial_depth });

            while (!stack.empty()) {
                const GroupDecodeTask task = stack.back();
                stack.pop_back();

                if (task.depth > MAX_MAP_CHUNK_DEPTH) {
                    throw MapSecurityError(
                        "Map ScriptGroup nesting depth exceeds maximum limit (" +
                        std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                    );
                }

                std::vector<std::size_t> child_group_indices;
                std::vector<std::span<const std::uint8_t>> child_group_spans;

                std::size_t pos = 0;
                while (pos < task.children_span.size()) {
                    std::string_view child_name;
                    std::uint16_t child_ver = 0;
                    std::span<const std::uint8_t> child_payload;
                    if (!parse_inline_chunk(
                        task.children_span, pos, toc_map, child_name, child_ver, child_payload
                    )) {
                        throw MapParseError(
                            "Malformed child chunk inside ScriptGroup '" + task.target->name + "'."
                        );
                    }

                    if (child_name == "Script") {
                        task.target->scripts.push_back(
                            decode_script_payload(child_payload, child_ver, toc_map)
                        );
                        task.target->child_order.push_back(0u);
                    }
                    else if (child_name == "ScriptGroup") {
                        MapScriptGroup child_group;
                        const auto nested_span = parse_group_header(child_payload, child_ver, child_group);
                        task.target->groups.push_back(std::move(child_group));
                        task.target->child_order.push_back(1u);
                        child_group_indices.push_back(task.target->groups.size() - 1u);
                        child_group_spans.push_back(nested_span);
                    }
                }

                // Push after task.target->groups stops resizing so pointers remain valid
                for (std::size_t i = child_group_indices.size(); i > 0u; --i) {
                    stack.push_back(GroupDecodeTask{
                        &task.target->groups[child_group_indices[i - 1u]],
                        child_group_spans[i - 1u],
                        task.depth + 1u
                        });
                }
            }

            return root;
        }

        [[nodiscard]] std::vector<std::uint8_t> encode_condition(
            const MapCondition& cond,
            MapFile& map_file
        ) {
            const std::uint32_t op_id = !cond.name.empty()
                ? map_file.ensure_toc_entry(cond.name)
                : cond.name_key_id;
            if (op_id > MAX_MAP_TOC_ID) {
                throw MapSecurityError("Condition TOC key ID exceeds 24-bit SAGE limit.");
            }
            std::vector<std::uint8_t> out;
            append_u32_le(out, cond.opcode);
            append_u32_le(out, (op_id << 8u) | 3u);
            encode_params(cond.params, out);
            if (cond.version >= 6u) {
                append_u32_le(out, cond.v6_enabled);
                append_u32_le(out, cond.is_inverted);
            }
            return out;
        }

        [[nodiscard]] std::vector<std::uint8_t> encode_action(
            const MapAction& act,
            MapFile& map_file
        ) {
            const std::uint32_t op_id = !act.name.empty()
                ? map_file.ensure_toc_entry(act.name)
                : act.name_key_id;
            if (op_id > MAX_MAP_TOC_ID) {
                throw MapSecurityError("ScriptAction TOC key ID exceeds 24-bit SAGE limit.");
            }
            std::vector<std::uint8_t> out;
            append_u32_le(out, act.opcode);
            append_u32_le(out, (op_id << 8u) | 3u);
            encode_params(act.params, out);
            if (act.version >= 3u) {
                append_u32_le(out, act.v3_enabled);
            }
            return out;
        }

        [[nodiscard]] std::vector<std::uint8_t> encode_script_payload(
            const MapScript& script,
            MapFile& map_file
        ) {
            const std::uint32_t id_or = map_file.ensure_toc_entry("OrCondition");
            const std::uint32_t id_cond = map_file.ensure_toc_entry("Condition");
            const std::uint32_t id_act = map_file.ensure_toc_entry("ScriptAction");
            const std::uint32_t id_actf = map_file.ensure_toc_entry("ScriptActionFalse");

            std::vector<std::uint8_t> out;
            append_ascii_u16(out, script.name);
            append_ascii_u16(out, script.comment);
            append_ascii_u16(out, script.condition_comment);
            append_ascii_u16(out, script.action_comment);
            out.push_back(script.is_active ? 1u : 0u);
            out.push_back(script.is_one_shot ? 1u : 0u);
            out.push_back(script.easy ? 1u : 0u);
            out.push_back(script.normal ? 1u : 0u);
            out.push_back(script.hard ? 1u : 0u);
            out.push_back(script.is_subroutine ? 1u : 0u);

            if (script.version >= 2u) {
                append_u32_le(out, script.delay_eval_seconds);
            }
            if (script.version >= 4u) {
                append_u32_le(out, script.v4_flags);
                out.push_back(script.v4_b1);
                out.push_back(script.v4_b2);
                out.push_back(script.v4_b3);
                append_ascii_u16(out, script.v4_target);
                append_ascii_u16(out, script.v4_scope);
            }

            for (const auto& and_clause : script.or_conditions) {
                std::vector<std::uint8_t> or_payload;
                for (const auto& cond : and_clause) {
                    const auto cond_bytes = encode_condition(cond, map_file);
                    append_inline_chunk(or_payload, id_cond, cond.version, cond_bytes);
                }
                append_inline_chunk(out, id_or, 1u, or_payload);
            }
            for (const auto& act : script.actions) {
                const auto act_bytes = encode_action(act, map_file);
                append_inline_chunk(out, id_act, act.version, act_bytes);
            }
            for (const auto& actf : script.false_actions) {
                const auto actf_bytes = encode_action(actf, map_file);
                append_inline_chunk(out, id_actf, actf.version, actf_bytes);
            }
            return out;
        }

        [[nodiscard]] bool has_valid_child_order(
            const std::vector<std::uint8_t>& order,
            std::size_t script_count,
            std::size_t group_count
        ) noexcept {
            if (order.size() != script_count + group_count) {
                return false;
            }
            std::size_t s = 0;
            std::size_t g = 0;
            for (const std::uint8_t tag : order) {
                if (tag == 0u) {
                    ++s;
                }
                else if (tag == 1u) {
                    ++g;
                }
                else {
                    return false;
                }
            }
            return s == script_count && g == group_count;
        }

        [[nodiscard]] std::vector<std::uint8_t> encode_group_payload(
            const MapScriptGroup& root_group,
            MapFile& map_file,
            std::size_t initial_depth
        ) {
            const std::uint32_t id_script = map_file.ensure_toc_entry("Script");
            const std::uint32_t id_group = map_file.ensure_toc_entry("ScriptGroup");

            struct GroupEncodeFrame {
                const MapScriptGroup* group{ nullptr };
                std::size_t depth{ 0 };
                std::size_t order_idx{ 0 };
                std::size_t script_idx{ 0 };
                std::size_t group_idx{ 0 };
                bool use_order{ false };
                std::vector<std::uint8_t> payload{};
            };

            auto make_frame = [](const MapScriptGroup* grp, std::size_t depth) {
                if (depth > MAX_MAP_CHUNK_DEPTH) {
                    throw MapSecurityError(
                        "Map ScriptGroup nesting depth exceeds maximum limit (" +
                        std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                    );
                }
                GroupEncodeFrame f;
                f.group = grp;
                f.depth = depth;
                f.use_order = has_valid_child_order(
                    grp->child_order, grp->scripts.size(), grp->groups.size()
                );
                append_ascii_u16(f.payload, grp->name);
                f.payload.push_back(grp->is_active ? 1u : 0u);
                f.payload.push_back(grp->is_subroutine ? 1u : 0u);
                return f;
                };

            std::vector<GroupEncodeFrame> stack;
            stack.push_back(make_frame(&root_group, initial_depth));

            while (!stack.empty()) {
                auto& frame = stack.back();
                const auto* grp = frame.group;

                if (frame.use_order) {
                    if (frame.order_idx < grp->child_order.size()) {
                        const std::uint8_t tag = grp->child_order[frame.order_idx++];
                        if (tag == 0u) {
                            const auto& sc = grp->scripts[frame.script_idx++];
                            const auto bytes = encode_script_payload(sc, map_file);
                            append_inline_chunk(frame.payload, id_script, sc.version, bytes);
                        }
                        else {
                            const auto& child_grp = grp->groups[frame.group_idx++];
                            stack.push_back(make_frame(&child_grp, frame.depth + 1u));
                        }
                        continue;
                    }
                }
                else {
                    if (frame.script_idx < grp->scripts.size()) {
                        const auto& sc = grp->scripts[frame.script_idx++];
                        const auto bytes = encode_script_payload(sc, map_file);
                        append_inline_chunk(frame.payload, id_script, sc.version, bytes);
                        continue;
                    }
                    if (frame.group_idx < grp->groups.size()) {
                        const auto& child_grp = grp->groups[frame.group_idx++];
                        stack.push_back(make_frame(&child_grp, frame.depth + 1u));
                        continue;
                    }
                }

                const std::uint16_t completed_ver = grp->version;
                std::vector<std::uint8_t> completed_payload = std::move(frame.payload);
                stack.pop_back();

                if (stack.empty()) {
                    return completed_payload;
                }
                append_inline_chunk(stack.back().payload, id_group, completed_ver, completed_payload);
            }

            return {};
        }

        [[nodiscard]] std::string format_param(const MapScriptParam& p) {
            std::ostringstream oss;
            oss.imbue(std::locale::classic());
            if (p.is_coord3d()) {
                oss << '(' << p.coord_x << ", " << p.coord_y << ", " << p.coord_z << ')';
            }
            else if (!p.string_value.empty()) {
                oss << '"' << p.string_value << '"';
            }
            else if (p.real_value != 0.0f && p.int_value == 0) {
                oss << p.real_value;
            }
            else {
                oss << p.int_value;
            }
            return oss.str();
        }

        [[nodiscard]] std::string format_call(
            std::string_view name,
            std::uint32_t name_key_id,
            std::span<const MapScriptParam> params
        ) {
            std::ostringstream oss;
            oss.imbue(std::locale::classic());
            if (name.empty()) {
                oss << "<op_id_" << name_key_id << ">";
            }
            else {
                oss << name;
            }
            oss << '(';
            for (std::size_t i = 0; i < params.size(); ++i) {
                if (i > 0u) {
                    oss << ", ";
                }
                oss << format_param(params[i]);
            }
            oss << ')';
            return oss.str();
        }

    } // namespace

    std::vector<MapScriptList> decode_player_scripts(const MapFile& map_file) {
        std::vector<MapScriptList> lists;
        const auto* psl = map_file.find_chunk("PlayerScriptsList");
        if (psl == nullptr) {
            return lists;
        }
        if (!psl->is_container && !psl->data.empty()) {
            throw MapParseError("Corrupted PlayerScriptsList container payload.");
        }

        lists.reserve(psl->children.size());
        for (const auto& sl_chunk : psl->children) {
            if (sl_chunk.name != "ScriptList") {
                continue;
            }
            if (!sl_chunk.is_container && !sl_chunk.data.empty()) {
                throw MapParseError("Corrupted ScriptList container payload.");
            }
            MapScriptList list;
            list.version = sl_chunk.version;
            for (const auto& child : sl_chunk.children) {
                if (child.name == "Script") {
                    list.scripts.push_back(
                        decode_script_payload(child.data, child.version, map_file.toc_map())
                    );
                    list.child_order.push_back(0u);
                }
                else if (child.name == "ScriptGroup") {
                    list.groups.push_back(
                        decode_group_payload(child.data, child.version, map_file.toc_map(), 1u)
                    );
                    list.child_order.push_back(1u);
                }
            }
            lists.push_back(std::move(list));
        }
        return lists;
    }

    void set_player_scripts(
        MapFile& map_file,
        std::span<const MapScriptList> script_lists,
        std::optional<std::uint16_t> list_chunk_version
    ) {
        TocRollbackGuard toc_guard(map_file);
        const std::uint32_t id_psl = map_file.ensure_toc_entry("PlayerScriptsList");
        const std::uint32_t id_sl = map_file.ensure_toc_entry("ScriptList");
        const std::uint32_t id_sc = map_file.ensure_toc_entry("Script");
        const std::uint32_t id_sg = map_file.ensure_toc_entry("ScriptGroup");

        std::vector<MapChunk> new_sl_chunks;
        new_sl_chunks.reserve(script_lists.size());

        for (const auto& list : script_lists) {
            MapChunk sl_chunk;
            sl_chunk.id = id_sl;
            sl_chunk.name = "ScriptList";
            sl_chunk.version = list.version;
            sl_chunk.is_container = true;

            auto push_script = [&](const MapScript& sc) {
                MapChunk chunk;
                chunk.id = id_sc;
                chunk.name = "Script";
                chunk.version = sc.version;
                chunk.data = encode_script_payload(sc, map_file);
                chunk.data_size = static_cast<std::uint32_t>(chunk.data.size());
                sl_chunk.children.push_back(std::move(chunk));
                };
            auto push_group = [&](const MapScriptGroup& grp) {
                MapChunk chunk;
                chunk.id = id_sg;
                chunk.name = "ScriptGroup";
                chunk.version = grp.version;
                chunk.data = encode_group_payload(grp, map_file, 1u);
                chunk.data_size = static_cast<std::uint32_t>(chunk.data.size());
                sl_chunk.children.push_back(std::move(chunk));
                };

            if (has_valid_child_order(list.child_order, list.scripts.size(), list.groups.size())) {
                std::size_t si = 0;
                std::size_t gi = 0;
                for (const std::uint8_t tag : list.child_order) {
                    if (tag == 0u) {
                        push_script(list.scripts[si++]);
                    }
                    else {
                        push_group(list.groups[gi++]);
                    }
                }
            }
            else {
                for (const auto& sc : list.scripts) {
                    push_script(sc);
                }
                for (const auto& grp : list.groups) {
                    push_group(grp);
                }
            }

            sl_chunk.data_size = compute_children_data_size(sl_chunk.children);
            new_sl_chunks.push_back(std::move(sl_chunk));
        }

        const std::uint32_t psl_size = compute_children_data_size(new_sl_chunks);
        if (auto* existing = map_file.find_chunk("PlayerScriptsList")) {
            existing->id = id_psl;
            if (list_chunk_version.has_value()) {
                existing->version = *list_chunk_version;
            }
            existing->is_container = true;
            existing->data.clear();
            existing->children = std::move(new_sl_chunks);
            existing->data_size = psl_size;
        }
        else {
            MapChunk psl;
            psl.id = id_psl;
            psl.name = "PlayerScriptsList";
            psl.version = list_chunk_version.value_or(1u);
            psl.is_container = true;
            psl.children = std::move(new_sl_chunks);
            psl.data_size = psl_size;
            map_file.chunks().push_back(std::move(psl));
        }
        toc_guard.committed = true;
    }

    std::string disassemble_script(const MapScript& script, std::size_t indent) {
        const std::string pad(indent, ' ');
        std::ostringstream oss;

        oss << pad << "Script \"" << script.name << "\" [";
        oss << (script.is_active ? "active" : "inactive");
        if (script.is_one_shot) {
            oss << ", one-shot";
        }
        if (script.is_subroutine) {
            oss << ", subroutine";
        }
        oss << "]:\n";

        if (!script.or_conditions.empty()) {
            oss << pad << "  IF\n";
            for (std::size_t oi = 0; oi < script.or_conditions.size(); ++oi) {
                if (oi > 0u) {
                    oss << pad << "  OR\n";
                }
                const auto& clause = script.or_conditions[oi];
                for (std::size_t ci = 0; ci < clause.size(); ++ci) {
                    const auto& c = clause[ci];
                    oss << pad << "    ";
                    if (ci > 0u) {
                        oss << "AND ";
                    }
                    if (c.is_inverted != 0u) {
                        oss << "NOT ";
                    }
                    oss << format_call(c.name, c.name_key_id, c.params) << '\n';
                }
            }
        }

        oss << pad << "  THEN\n";
        for (const auto& act : script.actions) {
            oss << pad << "    " << format_call(act.name, act.name_key_id, act.params) << '\n';
        }

        if (!script.false_actions.empty()) {
            oss << pad << "  ELSE\n";
            for (const auto& act : script.false_actions) {
                oss << pad << "    " << format_call(act.name, act.name_key_id, act.params) << '\n';
            }
        }

        return oss.str();
    }

    std::string disassemble_scripts(std::span<const MapScriptList> script_lists) {
        std::ostringstream oss;

        struct GroupPrintFrame {
            const MapScriptGroup* group{ nullptr };
            std::size_t indent{ 0 };
            bool header_printed{ false };
            bool use_order{ false };
            std::size_t order_idx{ 0 };
            std::size_t script_idx{ 0 };
            std::size_t group_idx{ 0 };
        };

        auto print_top_group = [&](const MapScriptGroup& top_group) {
            std::vector<GroupPrintFrame> stack;
            stack.push_back(GroupPrintFrame{
                &top_group,
                2u,
                false,
                has_valid_child_order(
                    top_group.child_order, top_group.scripts.size(), top_group.groups.size()
                ),
                0u,
                0u,
                0u
            });
            while (!stack.empty()) {
                auto& frame = stack.back();
                if (!frame.header_printed) {
                    frame.header_printed = true;
                    const std::string pad(frame.indent, ' ');
                    oss << pad << "Group \"" << frame.group->name << "\" ["
                        << (frame.group->is_active ? "active" : "inactive");
                    if (frame.group->is_subroutine) {
                        oss << ", subroutine";
                    }
                    oss << "]:\n";
                }
                if (frame.use_order) {
                    if (frame.order_idx >= frame.group->child_order.size()) {
                        stack.pop_back();
                        continue;
                    }
                    const std::uint8_t tag = frame.group->child_order[frame.order_idx++];
                    if (tag == 0u) {
                        oss << disassemble_script(
                            frame.group->scripts[frame.script_idx++],
                            frame.indent + 2u
                        );
                    }
                    else {
                        const auto* next_grp = &frame.group->groups[frame.group_idx++];
                        const std::size_t next_indent = frame.indent + 2u;
                        stack.push_back(GroupPrintFrame{
                            next_grp,
                            next_indent,
                            false,
                            has_valid_child_order(
                                next_grp->child_order,
                                next_grp->scripts.size(),
                                next_grp->groups.size()
                            ),
                            0u,
                            0u,
                            0u
                        });
                    }
                    continue;
                }
                if (frame.script_idx < frame.group->scripts.size()) {
                    oss << disassemble_script(
                        frame.group->scripts[frame.script_idx++],
                        frame.indent + 2u
                    );
                    continue;
                }
                if (frame.group_idx < frame.group->groups.size()) {
                    const auto* next_grp = &frame.group->groups[frame.group_idx++];
                    const std::size_t next_indent = frame.indent + 2u;
                    stack.push_back(GroupPrintFrame{
                        next_grp,
                        next_indent,
                        false,
                        has_valid_child_order(
                            next_grp->child_order,
                            next_grp->scripts.size(),
                            next_grp->groups.size()
                        ),
                        0u,
                        0u,
                        0u
                    });
                    continue;
                }
                stack.pop_back();
            }
        };

        for (std::size_t li = 0; li < script_lists.size(); ++li) {
            const auto& list = script_lists[li];
            oss << "ScriptList #" << li << ":\n";

            if (has_valid_child_order(list.child_order, list.scripts.size(), list.groups.size())) {
                std::size_t si = 0;
                std::size_t gi = 0;
                for (const std::uint8_t tag : list.child_order) {
                    if (tag == 0u) {
                        oss << disassemble_script(list.scripts[si++], 2u);
                    }
                    else {
                        print_top_group(list.groups[gi++]);
                    }
                }
            }
            else {
                for (const auto& sc : list.scripts) {
                    oss << disassemble_script(sc, 2u);
                }
                for (const auto& top_group : list.groups) {
                    print_top_group(top_group);
                }
            }
        }

        return oss.str();
    }

} // namespace lotm::map
