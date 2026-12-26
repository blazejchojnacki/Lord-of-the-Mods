/**
 * @file src/bindings/bind_map.cpp
 * @brief Nanobind STABLE_ABI bindings for EA SAGE .map parsing, serialization, world data, scripts, and terrain.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/array.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/unordered_map.h>
#include <nanobind/stl/variant.h>
#include <nanobind/stl/vector.h>

#include "py_utils.hpp"
#include <map/chunk.hpp>
#include <map/dict.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/references.hpp>
#include <map/refpack.hpp>
#include <map/scripts.hpp>
#include <map/terrain.hpp>
#include <map/world.hpp>

#include <array>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace lotm::python {

    namespace {

        [[nodiscard]] nb::bytes to_py_bytes(std::span<const std::uint8_t> data) {
            if (data.empty()) {
                return nb::bytes("", 0);
            }
            return nb::bytes(reinterpret_cast<const char*>(data.data()), data.size());
        }

        [[nodiscard]] std::optional<std::size_t> parse_map_max_bytes(
            nb::handle max_bytes
        ) {
            if (max_bytes.is_none()) {
                return std::nullopt;
            }
            if (nb::isinstance<nb::bool_>(max_bytes) ||
                !nb::isinstance<nb::int_>(max_bytes)) {
                throw nb::type_error("max_bytes must be an integer or None.");
            }
            Py_ssize_t value = 0;
            try {
                value = nb::cast<Py_ssize_t>(max_bytes);
            }
            catch (const nb::cast_error&) {
                throw nb::value_error(
                    ("max_bytes must be between 1 and " +
                        std::to_string(lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) + ".").c_str()
                );
            }
            if (value < 1 ||
                static_cast<std::size_t>(value) > lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) {
                throw nb::value_error(
                    ("max_bytes must be between 1 and " +
                        std::to_string(lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) + ".").c_str()
                );
            }
            return static_cast<std::size_t>(value);
        }

        [[nodiscard]] lotm::map::MapDictValue coerce_dict_value(
            lotm::map::MapDictValueType type,
            nb::handle value
        ) {
            if (type == lotm::map::MapDictValueType::Real &&
                nb::isinstance<nb::int_>(value) &&
                !nb::isinstance<nb::bool_>(value)) {
                return static_cast<float>(nb::cast<double>(value));
            }
            return nb::cast<lotm::map::MapDictValue>(value);
        }

    } // namespace

    void register_map_bindings(nb::module_& m) {
        auto sub = m.def_submodule("map", "EA SAGE .map binary container, world data, scripts, and terrain");

        nb::exception<lotm::map::MapError> exc_map(sub, "MapError", PyExc_ValueError);
        nb::exception<lotm::map::MapParseError>(sub, "MapParseError", exc_map);
        nb::exception<lotm::map::MapIoError>(sub, "MapIoError", exc_map);
        nb::exception<lotm::map::MapSecurityError>(sub, "MapSecurityError", exc_map);
        nb::exception<lotm::map::MapValidationError>(sub, "MapValidationError", exc_map);

        sub.attr("MAX_MAP_COMPRESSED_SIZE") = lotm::map::MAX_MAP_COMPRESSED_SIZE;
        sub.attr("MAX_MAP_UNCOMPRESSED_SIZE") = lotm::map::MAX_MAP_UNCOMPRESSED_SIZE;
        sub.attr("MAX_MAP_AMPLIFICATION_RATIO") = lotm::map::MAX_MAP_AMPLIFICATION_RATIO;
        sub.attr("MAX_MAP_AMPLIFICATION_FLOOR") = lotm::map::MAX_MAP_AMPLIFICATION_FLOOR;
        sub.attr("MAX_MAP_CHUNK_DEPTH") = lotm::map::MAX_MAP_CHUNK_DEPTH;
        sub.attr("MAX_MAP_TOC_ENTRIES") = lotm::map::MAX_MAP_TOC_ENTRIES;
        sub.attr("MAX_MAP_TOC_ID") = lotm::map::MAX_MAP_TOC_ID;
        sub.attr("SCRIPT_PARAM_COORD3D") = lotm::map::SCRIPT_PARAM_COORD3D;
        sub.attr("MAX_BLEND_TEXTURE_CLASSES") = lotm::map::MAX_BLEND_TEXTURE_CLASSES;

        nb::enum_<lotm::map::MapDictValueType>(sub, "MapDictValueType", "SAGE binary Dict value type tag")
            .value("Bool", lotm::map::MapDictValueType::Bool)
            .value("Int", lotm::map::MapDictValueType::Int)
            .value("Real", lotm::map::MapDictValueType::Real)
            .value("AsciiString", lotm::map::MapDictValueType::AsciiString)
            .value("UnicodeString", lotm::map::MapDictValueType::UnicodeString);

        nb::enum_<lotm::map::MapProfile>(sub, "MapProfile", "Target game chunk profile for MapBuilder")
            .value("Bfme2", lotm::map::MapProfile::Bfme2)
            .value("Bfme1", lotm::map::MapProfile::Bfme1);

        nb::class_<lotm::map::TocEntry>(sub, "TocEntry", "CkMp string table entry mapping numeric ID to ASCII symbol")
            .def("__init__", [](lotm::map::TocEntry* t, std::uint32_t id, std::string name) {
            new (t) lotm::map::TocEntry{ id, std::move(name) };
                }, nb::arg("id") = 0u, nb::arg("name") = "")
            .def_rw("id", &lotm::map::TocEntry::id, "Numeric TOC symbol ID")
            .def_rw("name", &lotm::map::TocEntry::name, "ASCII symbol name")
            .def("__repr__", [](const lotm::map::TocEntry& self) {
            return "<TocEntry id=" + std::to_string(self.id) + " name='" + self.name + "'>";
                });

        nb::class_<lotm::map::MapDictEntry>(sub, "MapDictEntry", "Typed key-value entry in a SAGE binary Dict")
            .def("__init__", [](lotm::map::MapDictEntry* t,
                std::string key_name,
                lotm::map::MapDictValueType type,
                nb::object value,
                std::uint32_t key_id) {
                    new (t) lotm::map::MapDictEntry{
                        key_id,
                        std::move(key_name),
                        type,
                        coerce_dict_value(type, value)
                    };
                },
                nb::arg("key_name") = "",
                nb::arg("type") = lotm::map::MapDictValueType::Bool,
                nb::arg("value") = nb::bool_(false),
                nb::arg("key_id") = 0u)
            .def_rw("key_id", &lotm::map::MapDictEntry::key_id, "TOC key ID")
            .def_rw("key_name", &lotm::map::MapDictEntry::key_name, "Resolved TOC key name")
            .def_rw("type", &lotm::map::MapDictEntry::type, "SAGE Dict value type tag")
            .def_prop_rw("value",
                [](const lotm::map::MapDictEntry& self) { return self.value; },
                [](lotm::map::MapDictEntry& self, nb::handle value) {
                    self.value = coerce_dict_value(self.type, value);
                },
                "Typed Dict value (bool, int, float, or str)")
            .def("__repr__", [](const lotm::map::MapDictEntry& self) {
            return "<MapDictEntry key_name='" + self.key_name + "' key_id=" + std::to_string(self.key_id) + ">";
                });

        nb::class_<lotm::map::MapChunk>(sub, "MapChunk", "Versioned CkMp chunk node retaining raw payload or children")
            .def("__init__", [](lotm::map::MapChunk* t,
                std::string name,
                std::uint16_t version,
                nb::object data,
                std::vector<lotm::map::MapChunk> children,
                bool is_container,
                std::uint32_t id) {
                    std::vector<std::uint8_t> raw_data;
                    if (!data.is_none()) {
                        ScopedPyBuffer buf(data);
                        const auto span = buf.as_span();
                        if (span.size() > lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) {
                            throw lotm::map::MapSecurityError(
                                "MapChunk payload size exceeds MAX_MAP_UNCOMPRESSED_SIZE."
                            );
                        }
                        raw_data.assign(span.begin(), span.end());
                    }
                    const auto data_size = static_cast<std::uint32_t>(raw_data.size());
                    new (t) lotm::map::MapChunk{
                        id,
                        std::move(name),
                        version,
                        0u,
                        data_size,
                        is_container,
                        std::move(raw_data),
                        std::move(children)
                    };
                },
                nb::arg("name") = "",
                nb::arg("version") = 0u,
                nb::arg("data") = nb::none(),
                nb::arg("children") = std::vector<lotm::map::MapChunk>{},
                nb::arg("is_container") = false,
                nb::arg("id") = 0u)
            .def_rw("id", &lotm::map::MapChunk::id, "Numeric TOC ID")
            .def_rw("name", &lotm::map::MapChunk::name, "Resolved TOC chunk name")
            .def_rw("version", &lotm::map::MapChunk::version, "Chunk format revision")
            .def_ro("offset", &lotm::map::MapChunk::offset, "Byte offset in uncompressed CkMp stream")
            .def_ro("data_size", &lotm::map::MapChunk::data_size, "Payload byte size")
            .def_rw("is_container", &lotm::map::MapChunk::is_container, "True if chunk serializes from children")
            .def_prop_rw("data",
                [](const lotm::map::MapChunk& self) { return to_py_bytes(self.data); },
                [](lotm::map::MapChunk& self, nb::object data) {
                    ScopedPyBuffer buf(data);
                    const auto span = buf.as_span();
                    if (span.size() > lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) {
                        throw lotm::map::MapSecurityError(
                            "MapChunk payload size exceeds MAX_MAP_UNCOMPRESSED_SIZE."
                        );
                    }
                    self.data.assign(span.begin(), span.end());
                    self.data_size = static_cast<std::uint32_t>(self.data.size());
                },
                "Raw chunk payload bytes")
            .def_rw("children", &lotm::map::MapChunk::children, "Nested child chunks for pure container nodes")
            .def("__repr__", [](const lotm::map::MapChunk& self) {
            return "<MapChunk name='" + self.name + "' v" + std::to_string(self.version) +
                " size=" + std::to_string(self.data_size) +
                " children=" + std::to_string(self.children.size()) + ">";
                });

        nb::class_<lotm::map::MapReferenceSet>(
            sub, "MapReferenceSet", "Cross-file asset references extracted from a SAGE .map file"
        )
            .def(nb::init<>())
            .def_rw("objects", &lotm::map::MapReferenceSet::objects, "Referenced INI Object template names")
            .def_rw("audio_events", &lotm::map::MapReferenceSet::audio_events, "Referenced AudioEvent/Music names")
            .def_rw("upgrades", &lotm::map::MapReferenceSet::upgrades, "Referenced Upgrade names")
            .def_rw("sciences", &lotm::map::MapReferenceSet::sciences, "Referenced Science names")
            .def_rw("special_powers", &lotm::map::MapReferenceSet::special_powers, "Referenced SpecialPower names")
            .def_rw("terrain_textures", &lotm::map::MapReferenceSet::terrain_textures, "Referenced BlendTileData TextureClass names")
            .def_rw("string_keys", &lotm::map::MapReferenceSet::string_keys, "Referenced CATEGORY:Identifier .str keys")
            .def_rw("waypoint_names", &lotm::map::MapReferenceSet::waypoint_names, "Named waypoint identifiers")
            .def_rw("object_names", &lotm::map::MapReferenceSet::object_names, "Named map object instance identifiers")
            .def_rw("original_owners", &lotm::map::MapReferenceSet::original_owners, "Original owner side/team strings")
            .def("__repr__", [](const lotm::map::MapReferenceSet& self) {
            return "<MapReferenceSet objects=" + std::to_string(self.objects.size()) +
                " terrain=" + std::to_string(self.terrain_textures.size()) +
                " strings=" + std::to_string(self.string_keys.size()) + ">";
                });

        nb::class_<lotm::map::MapPoint3D>(sub, "MapPoint3D", "3D world-space coordinate")
            .def("__init__", [](lotm::map::MapPoint3D* t, float x, float y, float z) {
            new (t) lotm::map::MapPoint3D{ x, y, z };
                }, nb::arg("x") = 0.0f, nb::arg("y") = 0.0f, nb::arg("z") = 0.0f)
            .def_rw("x", &lotm::map::MapPoint3D::x)
            .def_rw("y", &lotm::map::MapPoint3D::y)
            .def_rw("z", &lotm::map::MapPoint3D::z)
            .def("__repr__", [](const lotm::map::MapPoint3D& self) {
            return "<MapPoint3D (" + std::to_string(self.x) + ", " +
                std::to_string(self.y) + ", " + std::to_string(self.z) + ")>";
                });

        nb::class_<lotm::map::MapObject>(sub, "MapObject", "Placed map object or waypoint inside ObjectsList")
            .def("__init__", [](lotm::map::MapObject* t,
                std::string type_name,
                float x,
                float y,
                float z,
                float angle,
                std::uint32_t road_options,
                std::vector<lotm::map::MapDictEntry> properties,
                std::uint16_t chunk_version) {
                    new (t) lotm::map::MapObject{
                        x, y, z, angle, road_options,
                        std::move(type_name), std::move(properties), chunk_version
                    };
                },
                nb::arg("type_name") = "",
                nb::arg("x") = 0.0f,
                nb::arg("y") = 0.0f,
                nb::arg("z") = 0.0f,
                nb::arg("angle") = 0.0f,
                nb::arg("road_options") = 0u,
                nb::arg("properties") = std::vector<lotm::map::MapDictEntry>{},
                nb::arg("chunk_version") = 3u)
            .def_rw("x", &lotm::map::MapObject::x)
            .def_rw("y", &lotm::map::MapObject::y)
            .def_rw("z", &lotm::map::MapObject::z)
            .def_rw("angle", &lotm::map::MapObject::angle)
            .def_rw("road_options", &lotm::map::MapObject::road_options)
            .def_rw("type_name", &lotm::map::MapObject::type_name)
            .def_rw("properties", &lotm::map::MapObject::properties)
            .def_rw("chunk_version", &lotm::map::MapObject::chunk_version)
            .def("__repr__", [](const lotm::map::MapObject& self) {
            return "<MapObject type_name='" + self.type_name + "'>";
                });

        nb::class_<lotm::map::MapBuildListItem>(sub, "MapBuildListItem", "Starting build-list structure entry")
            .def(nb::init<>())
            .def_rw("building_name", &lotm::map::MapBuildListItem::building_name)
            .def_rw("template_name", &lotm::map::MapBuildListItem::template_name)
            .def_rw("x", &lotm::map::MapBuildListItem::x)
            .def_rw("y", &lotm::map::MapBuildListItem::y)
            .def_rw("z", &lotm::map::MapBuildListItem::z)
            .def_rw("angle", &lotm::map::MapBuildListItem::angle)
            .def_rw("initially_built", &lotm::map::MapBuildListItem::initially_built)
            .def_rw("num_rebuilds", &lotm::map::MapBuildListItem::num_rebuilds)
            .def_rw("script_name", &lotm::map::MapBuildListItem::script_name)
            .def_rw("health", &lotm::map::MapBuildListItem::health)
            .def_rw("flags", &lotm::map::MapBuildListItem::flags);

        nb::class_<lotm::map::MapSide>(sub, "MapSide", "Player/AI side entry inside SidesList v6")
            .def("__init__", [](lotm::map::MapSide* t,
                std::vector<lotm::map::MapDictEntry> properties,
                std::vector<lotm::map::MapBuildListItem> build_list) {
                    new (t) lotm::map::MapSide{ std::move(properties), std::move(build_list) };
                },
                nb::arg("properties") = std::vector<lotm::map::MapDictEntry>{},
                nb::arg("build_list") = std::vector<lotm::map::MapBuildListItem>{})
            .def_rw("properties", &lotm::map::MapSide::properties)
            .def_rw("build_list", &lotm::map::MapSide::build_list);

        nb::class_<lotm::map::MapSidesList>(sub, "MapSidesList", "Top-level SidesList v6 payload")
            .def("__init__", [](lotm::map::MapSidesList* t,
                std::vector<lotm::map::MapSide> sides,
                std::uint8_t lead_byte) {
                    new (t) lotm::map::MapSidesList{ lead_byte, std::move(sides) };
                },
                nb::arg("sides") = std::vector<lotm::map::MapSide>{},
                nb::arg("lead_byte") = 1u)
            .def_rw("lead_byte", &lotm::map::MapSidesList::lead_byte)
            .def_rw("sides", &lotm::map::MapSidesList::sides);

        nb::class_<lotm::map::MapTeam>(sub, "MapTeam", "Team definition inside Teams v1")
            .def("__init__", [](lotm::map::MapTeam* t, std::vector<lotm::map::MapDictEntry> properties) {
            new (t) lotm::map::MapTeam{ std::move(properties) };
                }, nb::arg("properties") = std::vector<lotm::map::MapDictEntry>{})
            .def_rw("properties", &lotm::map::MapTeam::properties);

        nb::class_<lotm::map::MapBuildListEntry>(sub, "MapBuildListEntry", "Per-faction entry inside BuildLists v1")
            .def("__init__", [](lotm::map::MapBuildListEntry* t,
                std::string faction_name,
                std::vector<lotm::map::MapBuildListItem> items,
                std::uint32_t faction_key_id) {
                    new (t) lotm::map::MapBuildListEntry{
                        std::move(faction_name), faction_key_id, std::move(items)
                    };
                },
                nb::arg("faction_name") = "",
                nb::arg("items") = std::vector<lotm::map::MapBuildListItem>{},
                nb::arg("faction_key_id") = 0u)
            .def_rw("faction_name", &lotm::map::MapBuildListEntry::faction_name)
            .def_rw("faction_key_id", &lotm::map::MapBuildListEntry::faction_key_id)
            .def_rw("items", &lotm::map::MapBuildListEntry::items);

        nb::class_<lotm::map::MapTriggerPolygon>(
            sub, "MapTriggerPolygon", "TriggerArea (BFME2 v1) or PolygonTrigger (BFME1 v5) polygon"
        )
            .def(nb::init<>())
            .def_rw("name", &lotm::map::MapTriggerPolygon::name)
            .def_rw("layer", &lotm::map::MapTriggerPolygon::layer)
            .def_rw("id", &lotm::map::MapTriggerPolygon::id)
            .def_rw("is_water", &lotm::map::MapTriggerPolygon::is_water)
            .def_rw("is_river", &lotm::map::MapTriggerPolygon::is_river)
            .def_rw("river_start", &lotm::map::MapTriggerPolygon::river_start)
            .def_rw("flags", &lotm::map::MapTriggerPolygon::flags)
            .def_rw("water_textures", &lotm::map::MapTriggerPolygon::water_textures)
            .def_rw("water_unknown", &lotm::map::MapTriggerPolygon::water_unknown)
            .def_rw("water_color", &lotm::map::MapTriggerPolygon::water_color)
            .def_rw("water_uv_scroll_x", &lotm::map::MapTriggerPolygon::water_uv_scroll_x)
            .def_rw("water_uv_scroll_y", &lotm::map::MapTriggerPolygon::water_uv_scroll_y)
            .def_rw("water_alpha", &lotm::map::MapTriggerPolygon::water_alpha)
            .def_rw("points", &lotm::map::MapTriggerPolygon::points)
            .def("__repr__", [](const lotm::map::MapTriggerPolygon& self) {
            return "<MapTriggerPolygon name='" + self.name + "' points=" +
                std::to_string(self.points.size()) + ">";
                });

        nb::class_<lotm::map::MapWaypoint>(sub, "MapWaypoint", "Decoded waypoint object metadata")
            .def(nb::init<>())
            .def_rw("id", &lotm::map::MapWaypoint::id)
            .def_rw("name", &lotm::map::MapWaypoint::name)
            .def_rw("x", &lotm::map::MapWaypoint::x)
            .def_rw("y", &lotm::map::MapWaypoint::y)
            .def_rw("z", &lotm::map::MapWaypoint::z)
            .def_rw("path_label1", &lotm::map::MapWaypoint::path_label1)
            .def_rw("path_label2", &lotm::map::MapWaypoint::path_label2)
            .def_rw("path_label3", &lotm::map::MapWaypoint::path_label3)
            .def_rw("type_option", &lotm::map::MapWaypoint::type_option)
            .def("__repr__", [](const lotm::map::MapWaypoint& self) {
            return "<MapWaypoint id=" + std::to_string(self.id) + " name='" + self.name + "'>";
                });

        nb::class_<lotm::map::MapWaypointLink>(sub, "MapWaypointLink", "Directed link between two waypoint IDs")
            .def("__init__", [](lotm::map::MapWaypointLink* t, std::uint32_t start_id, std::uint32_t end_id) {
            new (t) lotm::map::MapWaypointLink{ start_id, end_id };
                }, nb::arg("start_id") = 0u, nb::arg("end_id") = 0u)
            .def_rw("start_id", &lotm::map::MapWaypointLink::start_id)
            .def_rw("end_id", &lotm::map::MapWaypointLink::end_id);

        nb::class_<lotm::map::MapMPPositionInfo>(sub, "MapMPPositionInfo", "Multiplayer start slot configuration")
            .def("__init__", [](lotm::map::MapMPPositionInfo* t,
                bool is_human,
                bool is_computer,
                bool load_ai_script,
                std::int32_t team,
                std::uint32_t extra) {
                    new (t) lotm::map::MapMPPositionInfo{
                        is_human, is_computer, load_ai_script, team, extra
                    };
                },
                nb::arg("is_human") = true,
                nb::arg("is_computer") = true,
                nb::arg("load_ai_script") = true,
                nb::arg("team") = -1,
                nb::arg("extra") = 0u)
            .def_rw("is_human", &lotm::map::MapMPPositionInfo::is_human)
            .def_rw("is_computer", &lotm::map::MapMPPositionInfo::is_computer)
            .def_rw("load_ai_script", &lotm::map::MapMPPositionInfo::load_ai_script)
            .def_rw("team", &lotm::map::MapMPPositionInfo::team)
            .def_rw("extra", &lotm::map::MapMPPositionInfo::extra);

        nb::class_<lotm::map::MapSkyboxSettings>(sub, "MapSkyboxSettings", "BFME1 SkyboxSettings v1 metadata")
            .def(nb::init<>())
            .def_rw("params", &lotm::map::MapSkyboxSettings::params)
            .def_rw("name", &lotm::map::MapSkyboxSettings::name);

        nb::class_<lotm::map::MapEnvironmentData>(sub, "MapEnvironmentData", "EnvironmentData v3 metadata")
            .def(nb::init<>())
            .def_rw("water_level", &lotm::map::MapEnvironmentData::water_level)
            .def_rw("cloud_speed", &lotm::map::MapEnvironmentData::cloud_speed)
            .def_rw("flags", &lotm::map::MapEnvironmentData::flags)
            .def_rw("macro_texture", &lotm::map::MapEnvironmentData::macro_texture)
            .def_rw("cloud_texture", &lotm::map::MapEnvironmentData::cloud_texture);

        nb::class_<lotm::map::MapGlobalLighting>(sub, "MapGlobalLighting", "GlobalLighting v7/v8 lighting block")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapGlobalLighting::version)
            .def_rw("time_of_day", &lotm::map::MapGlobalLighting::time_of_day)
            .def_rw("light_floats", &lotm::map::MapGlobalLighting::light_floats)
            .def_rw("shadow_color", &lotm::map::MapGlobalLighting::shadow_color)
            .def_rw("v8_tail", &lotm::map::MapGlobalLighting::v8_tail);

        nb::class_<lotm::map::MapScriptParam>(sub, "MapScriptParam", "Typed parameter inside a script condition or action")
            .def("__init__", [](lotm::map::MapScriptParam* t,
                std::uint32_t param_type,
                std::int32_t int_value,
                float real_value,
                std::string string_value,
                float coord_x,
                float coord_y,
                float coord_z) {
                    new (t) lotm::map::MapScriptParam{
                        param_type, int_value, real_value, std::move(string_value),
                        coord_x, coord_y, coord_z
                    };
                },
                nb::arg("param_type") = 0u,
                nb::arg("int_value") = 0,
                nb::arg("real_value") = 0.0f,
                nb::arg("string_value") = "",
                nb::arg("coord_x") = 0.0f,
                nb::arg("coord_y") = 0.0f,
                nb::arg("coord_z") = 0.0f)
            .def_rw("param_type", &lotm::map::MapScriptParam::param_type)
            .def_rw("int_value", &lotm::map::MapScriptParam::int_value)
            .def_rw("real_value", &lotm::map::MapScriptParam::real_value)
            .def_rw("string_value", &lotm::map::MapScriptParam::string_value)
            .def_rw("coord_x", &lotm::map::MapScriptParam::coord_x)
            .def_rw("coord_y", &lotm::map::MapScriptParam::coord_y)
            .def_rw("coord_z", &lotm::map::MapScriptParam::coord_z)
            .def_prop_ro("is_coord3d", &lotm::map::MapScriptParam::is_coord3d);

        nb::class_<lotm::map::MapCondition>(sub, "MapCondition", "Single script Condition leaf")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapCondition::version)
            .def_rw("opcode", &lotm::map::MapCondition::opcode)
            .def_rw("name", &lotm::map::MapCondition::name)
            .def_rw("params", &lotm::map::MapCondition::params)
            .def_rw("v6_enabled", &lotm::map::MapCondition::v6_enabled)
            .def_rw("is_inverted", &lotm::map::MapCondition::is_inverted)
            .def_rw("name_key_id", &lotm::map::MapCondition::name_key_id);

        nb::class_<lotm::map::MapAction>(sub, "MapAction", "Single ScriptAction or ScriptActionFalse leaf")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapAction::version)
            .def_rw("opcode", &lotm::map::MapAction::opcode)
            .def_rw("name", &lotm::map::MapAction::name)
            .def_rw("params", &lotm::map::MapAction::params)
            .def_rw("v3_enabled", &lotm::map::MapAction::v3_enabled)
            .def_rw("name_key_id", &lotm::map::MapAction::name_key_id);

        nb::class_<lotm::map::MapScript>(sub, "MapScript", "WorldBuilder Script node (v2/v4)")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapScript::version)
            .def_rw("name", &lotm::map::MapScript::name)
            .def_rw("comment", &lotm::map::MapScript::comment)
            .def_rw("condition_comment", &lotm::map::MapScript::condition_comment)
            .def_rw("action_comment", &lotm::map::MapScript::action_comment)
            .def_rw("is_active", &lotm::map::MapScript::is_active)
            .def_rw("is_one_shot", &lotm::map::MapScript::is_one_shot)
            .def_rw("easy", &lotm::map::MapScript::easy)
            .def_rw("normal", &lotm::map::MapScript::normal)
            .def_rw("hard", &lotm::map::MapScript::hard)
            .def_rw("is_subroutine", &lotm::map::MapScript::is_subroutine)
            .def_rw("delay_eval_seconds", &lotm::map::MapScript::delay_eval_seconds)
            .def_rw("v4_flags", &lotm::map::MapScript::v4_flags)
            .def_rw("v4_b1", &lotm::map::MapScript::v4_b1)
            .def_rw("v4_b2", &lotm::map::MapScript::v4_b2)
            .def_rw("v4_b3", &lotm::map::MapScript::v4_b3)
            .def_rw("v4_target", &lotm::map::MapScript::v4_target)
            .def_rw("v4_scope", &lotm::map::MapScript::v4_scope)
            .def_rw("or_conditions", &lotm::map::MapScript::or_conditions)
            .def_rw("actions", &lotm::map::MapScript::actions)
            .def_rw("false_actions", &lotm::map::MapScript::false_actions)
            .def("disassemble", [](const lotm::map::MapScript& self, std::size_t indent) {
            nb::gil_scoped_release release;
            return lotm::map::disassemble_script(self, indent);
                }, nb::arg("indent") = 0u, "Formats this script into a human-readable IF/THEN/ELSE listing")
            .def("__repr__", [](const lotm::map::MapScript& self) {
            return "<MapScript name='" + self.name + "' v" + std::to_string(self.version) + ">";
                });

        nb::class_<lotm::map::MapScriptGroup>(sub, "MapScriptGroup", "WorldBuilder ScriptGroup folder node")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapScriptGroup::version)
            .def_rw("name", &lotm::map::MapScriptGroup::name)
            .def_rw("is_active", &lotm::map::MapScriptGroup::is_active)
            .def_rw("is_subroutine", &lotm::map::MapScriptGroup::is_subroutine)
            .def_rw("scripts", &lotm::map::MapScriptGroup::scripts)
            .def_rw("groups", &lotm::map::MapScriptGroup::groups)
            .def_rw("child_order", &lotm::map::MapScriptGroup::child_order)
            .def("__repr__", [](const lotm::map::MapScriptGroup& self) {
            return "<MapScriptGroup name='" + self.name + "' scripts=" +
                std::to_string(self.scripts.size()) + " groups=" +
                std::to_string(self.groups.size()) + ">";
                });

        nb::class_<lotm::map::MapScriptList>(sub, "MapScriptList", "Per-side ScriptList container")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapScriptList::version)
            .def_rw("scripts", &lotm::map::MapScriptList::scripts)
            .def_rw("groups", &lotm::map::MapScriptList::groups)
            .def_rw("child_order", &lotm::map::MapScriptList::child_order)
            .def("__repr__", [](const lotm::map::MapScriptList& self) {
            return "<MapScriptList scripts=" + std::to_string(self.scripts.size()) +
                " groups=" + std::to_string(self.groups.size()) + ">";
                });

        nb::class_<lotm::map::MapBorderRect>(sub, "MapBorderRect", "HeightMapData v4+ border rectangle")
            .def("__init__", [](lotm::map::MapBorderRect* t, std::uint32_t x, std::uint32_t y) {
            new (t) lotm::map::MapBorderRect{ x, y };
                }, nb::arg("x") = 0u, nb::arg("y") = 0u)
            .def_rw("x", &lotm::map::MapBorderRect::x)
            .def_rw("y", &lotm::map::MapBorderRect::y);

        nb::class_<lotm::map::MapHeightData>(sub, "MapHeightData", "Decoded HeightMapData terrain grid")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapHeightData::version)
            .def_rw("width", &lotm::map::MapHeightData::width)
            .def_rw("height", &lotm::map::MapHeightData::height)
            .def_rw("border_size", &lotm::map::MapHeightData::border_size)
            .def_rw("borders", &lotm::map::MapHeightData::borders)
            .def_rw("elevation_count", &lotm::map::MapHeightData::elevation_count)
            .def_rw("is_16bit", &lotm::map::MapHeightData::is_16bit)
            .def_rw("elevations", &lotm::map::MapHeightData::elevations)
            .def_prop_ro("area_cells", &lotm::map::MapHeightData::area_cells)
            .def_prop_ro("bytes_per_sample", &lotm::map::MapHeightData::bytes_per_sample)
            .def_prop_ro("playable_width", &lotm::map::MapHeightData::playable_width)
            .def_prop_ro("playable_height", &lotm::map::MapHeightData::playable_height)
            .def("is_in_border", &lotm::map::MapHeightData::is_in_border, nb::arg("x"), nb::arg("y"))
            .def("elevation_at", &lotm::map::MapHeightData::elevation_at, nb::arg("x"), nb::arg("y"))
            .def("min_elevation", &lotm::map::MapHeightData::min_elevation)
            .def("max_elevation", &lotm::map::MapHeightData::max_elevation)
            .def("to_grayscale_u8", [](const lotm::map::MapHeightData& self, bool normalize, bool flip_y) {
            std::vector<std::uint8_t> buf;
            {
                nb::gil_scoped_release release;
                buf = self.to_grayscale_u8(normalize, flip_y);
            }
            return to_py_bytes(buf);
                }, nb::arg("normalize") = true, nb::arg("flip_y") = true,
                    "Converts elevations to an 8-bit grayscale bytes buffer (north-up when flip_y=True)")
            .def("to_rgba_u8", [](const lotm::map::MapHeightData& self, bool normalize, bool flip_y) {
            std::vector<std::uint8_t> buf;
            {
                nb::gil_scoped_release release;
                buf = self.to_rgba_u8(normalize, flip_y);
            }
            return to_py_bytes(buf);
                }, nb::arg("normalize") = true, nb::arg("flip_y") = true,
                    "Converts elevations to an opaque RGBA bytes buffer (north-up when flip_y=True)")
            .def("__repr__", [](const lotm::map::MapHeightData& self) {
            return "<MapHeightData " + std::to_string(self.width) + "x" +
                std::to_string(self.height) + " border=" + std::to_string(self.border_size) + ">";
                });

        nb::class_<lotm::map::MapTextureClass>(sub, "MapTextureClass", "BlendTileData TextureClass descriptor")
            .def(nb::init<>())
            .def_rw("first_tile", &lotm::map::MapTextureClass::first_tile)
            .def_rw("num_tiles", &lotm::map::MapTextureClass::num_tiles)
            .def_rw("tile_width", &lotm::map::MapTextureClass::tile_width)
            .def_rw("unknown", &lotm::map::MapTextureClass::unknown)
            .def_rw("name", &lotm::map::MapTextureClass::name)
            .def("__repr__", [](const lotm::map::MapTextureClass& self) {
            return "<MapTextureClass name='" + self.name + "' first_tile=" +
                std::to_string(self.first_tile) + ">";
                });

        nb::class_<lotm::map::MapBlendTileData>(sub, "MapBlendTileData", "Decoded BlendTileData (v14/v15/v18) grid and textures")
            .def(nb::init<>())
            .def_rw("version", &lotm::map::MapBlendTileData::version)
            .def_rw("width", &lotm::map::MapBlendTileData::width)
            .def_rw("height", &lotm::map::MapBlendTileData::height)
            .def_rw("cell_count", &lotm::map::MapBlendTileData::cell_count)
            .def_rw("tile_indices", &lotm::map::MapBlendTileData::tile_indices)
            .def_rw("blend_tile_indices", &lotm::map::MapBlendTileData::blend_tile_indices)
            .def_rw("single_edge_blend_indices", &lotm::map::MapBlendTileData::single_edge_blend_indices)
            .def_rw("cliff_info_indices", &lotm::map::MapBlendTileData::cliff_info_indices)
            .def_prop_ro("extra_byte_planes", [](const lotm::map::MapBlendTileData& self) {
            nb::list out;
            for (const auto& plane : self.extra_byte_planes) {
                out.append(to_py_bytes(plane));
            }
            return out;
                })
            .def_prop_ro("bitfields", [](const lotm::map::MapBlendTileData& self) {
            nb::list out;
            for (const auto& plane : self.bitfields) {
                out.append(to_py_bytes(plane));
            }
            return out;
                })
            .def_rw("num_bitmap_tiles", &lotm::map::MapBlendTileData::num_bitmap_tiles)
            .def_rw("num_blended_tiles", &lotm::map::MapBlendTileData::num_blended_tiles)
            .def_rw("num_cliff_info", &lotm::map::MapBlendTileData::num_cliff_info)
            .def_rw("texture_classes", &lotm::map::MapBlendTileData::texture_classes)
            .def_prop_rw("raw_tail",
                [](const lotm::map::MapBlendTileData& self) { return to_py_bytes(self.raw_tail); },
                [](lotm::map::MapBlendTileData& self, nb::object data) {
                    ScopedPyBuffer buf(data);
                    const auto span = buf.as_span();
                    if (span.size() > lotm::map::MAX_MAP_UNCOMPRESSED_SIZE) {
                        throw lotm::map::MapSecurityError(
                            "MapBlendTileData raw_tail size exceeds MAX_MAP_UNCOMPRESSED_SIZE."
                        );
                    }
                    self.raw_tail.assign(span.begin(), span.end());
                })
            .def("raw_tile_index_at", &lotm::map::MapBlendTileData::raw_tile_index_at, nb::arg("x"), nb::arg("y"))
            .def("bitmap_tile_index_at", &lotm::map::MapBlendTileData::bitmap_tile_index_at, nb::arg("x"), nb::arg("y"))
            .def("cliff_info_at", &lotm::map::MapBlendTileData::cliff_info_at, nb::arg("x"), nb::arg("y"))
            .def("texture_class_index_for_tile", &lotm::map::MapBlendTileData::texture_class_index_for_tile,
                nb::arg("raw_tile_index"))
            .def("texture_class_index_at", &lotm::map::MapBlendTileData::texture_class_index_at, nb::arg("x"), nb::arg("y"))
            .def("texture_name_at", [](const lotm::map::MapBlendTileData& self, std::uint32_t x, std::uint32_t y) {
            return std::string(self.texture_name_at(x, y));
                }, nb::arg("x"), nb::arg("y"))
            .def("bitfield_mask", [](const lotm::map::MapBlendTileData& self, std::size_t plane_index) {
            std::vector<std::uint8_t> mask;
            {
                nb::gil_scoped_release release;
                mask = self.bitfield_mask(plane_index);
            }
            return to_py_bytes(mask);
                }, nb::arg("plane_index"))
            .def("cliff_mask", [](const lotm::map::MapBlendTileData& self) {
            std::vector<std::uint8_t> mask;
            {
                nb::gil_scoped_release release;
                mask = self.cliff_mask();
            }
            return to_py_bytes(mask);
                })
            .def("passability_mask", [](const lotm::map::MapBlendTileData& self) {
            std::vector<std::uint8_t> mask;
            {
                nb::gil_scoped_release release;
                mask = self.passability_mask();
            }
            return to_py_bytes(mask);
                })
            .def("to_minimap_rgba_u8", [](const lotm::map::MapBlendTileData& self,
                const lotm::map::MapHeightData* heightmap,
                bool flip_y) {
                    std::vector<std::uint8_t> rgba;
                    {
                        nb::gil_scoped_release release;
                        rgba = self.to_minimap_rgba_u8(heightmap, flip_y);
                    }
                    return to_py_bytes(rgba);
                }, nb::arg("heightmap") = nb::none(), nb::arg("flip_y") = true)
            .def("__repr__", [](const lotm::map::MapBlendTileData& self) {
            return "<MapBlendTileData v" + std::to_string(self.version) + " " +
                std::to_string(self.width) + "x" + std::to_string(self.height) +
                " textures=" + std::to_string(self.texture_classes.size()) + ">";
                });

        nb::class_<lotm::map::MapFile>(sub, "MapFile", "Handle-free in-memory representation of an EA SAGE .map file")
            .def_static("from_file", [](const std::filesystem::path& file_path,
                nb::object max_bytes) {
                    const auto limit = parse_map_max_bytes(max_bytes);
                    nb::gil_scoped_release release;
                    return lotm::map::MapFile::from_file(file_path, limit);
                },
                nb::arg("file_path"),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Loads a SAGE .map file from disk and releases the OS file handle immediately")
            .def_static("from_bytes", [](nb::object raw_bytes,
                nb::object max_bytes) {
                    const auto limit = parse_map_max_bytes(max_bytes);
                    ScopedPyBuffer py_buf(raw_bytes);
                    nb::gil_scoped_release release;
                    return lotm::map::MapFile::from_bytes(py_buf.as_span(), limit);
                },
                nb::arg("raw_bytes"),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Parses a SAGE .map file directly from a Python bytes-like buffer")
            .def_prop_ro("was_compressed", &lotm::map::MapFile::was_compressed,
                "True if the loaded source was EAR\\0 RefPack-compressed")
            .def_prop_ro("compressed_size", &lotm::map::MapFile::compressed_size,
                "Raw input byte length")
            .def_prop_ro("uncompressed_size", &lotm::map::MapFile::uncompressed_size,
                "Uncompressed CkMp byte length")
            .def_prop_ro("raw_ckmp_bytes", [](const lotm::map::MapFile& self) {
            return to_py_bytes(self.raw_ckmp_bytes());
                }, "Original uncompressed CkMp bytes")
            .def_prop_ro("toc", &lotm::map::MapFile::toc, "Ordered CkMp TOC entries")
            .def_prop_ro("toc_map", &lotm::map::MapFile::toc_map, "Mapping of TOC numeric IDs to ASCII names")
            .def_prop_ro("name_to_id", &lotm::map::MapFile::name_to_id, "Mapping of TOC ASCII names to numeric IDs")
            .def_prop_rw("chunks",
                [](const lotm::map::MapFile& self) { return self.chunks(); },
                [](lotm::map::MapFile& self, std::vector<lotm::map::MapChunk> new_chunks) {
                    self.chunks() = std::move(new_chunks);
                },
                "Returns a copy of the top-level CkMp chunk list; assign back to persist edits")
            .def("find_chunk",
                static_cast<const lotm::map::MapChunk * (lotm::map::MapFile::*)(std::string_view) const noexcept>(
                    &lotm::map::MapFile::find_chunk
                    ),
                nb::arg("chunk_name"),
                nb::rv_policy::copy,
                "Returns a copy of the first matching top-level MapChunk or None")
            .def("ensure_toc_entry", &lotm::map::MapFile::ensure_toc_entry, nb::arg("name"),
                "Returns existing TOC ID for name or allocates max_id + 1")
            .def("encode_dict_entries", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapDictEntry>& entries) {
                    std::vector<std::uint8_t> out;
                    {
                        nb::gil_scoped_release release;
                        out = self.encode_dict_entries(entries);
                    }
                    return to_py_bytes(out);
                }, nb::arg("entries"))
            .def("serialize_ckmp", [](const lotm::map::MapFile& self) {
            std::vector<std::uint8_t> out;
            {
                nb::gil_scoped_release release;
                out = self.serialize_ckmp();
            }
            return to_py_bytes(out);
                }, "Serializes the map into uncompressed CkMp bytes")
            .def("to_bytes", [](const lotm::map::MapFile& self, bool compressed) {
            std::vector<std::uint8_t> out;
            {
                nb::gil_scoped_release release;
                out = self.to_bytes(compressed);
            }
            return to_py_bytes(out);
                }, nb::arg("compressed") = false, "Serializes the map to raw CkMp or EAR\\0 RefPack bytes")
            .def("world_info", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_world_info(self);
                })
            .def("set_world_info", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapDictEntry>& entries) {
                    nb::gil_scoped_release release;
                    lotm::map::set_world_info(self, entries);
                }, nb::arg("entries"))
            .def("objects", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_objects(self);
                })
            .def("set_objects", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapObject>& objects) {
                    nb::gil_scoped_release release;
                    lotm::map::set_objects(self, objects);
                }, nb::arg("objects"))
            .def("sides_list", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_sides_list(self);
                })
            .def("set_sides_list", [](lotm::map::MapFile& self,
                const lotm::map::MapSidesList& sides_list) {
                    nb::gil_scoped_release release;
                    lotm::map::set_sides_list(self, sides_list);
                }, nb::arg("sides_list"))
            .def("teams", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_teams(self);
                })
            .def("set_teams", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapTeam>& teams) {
                    nb::gil_scoped_release release;
                    lotm::map::set_teams(self, teams);
                }, nb::arg("teams"))
            .def("build_lists", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_build_lists(self);
                })
            .def("set_build_lists", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapBuildListEntry>& build_lists) {
                    nb::gil_scoped_release release;
                    lotm::map::set_build_lists(self, build_lists);
                }, nb::arg("build_lists"))
            .def("triggers", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_triggers(self);
                })
            .def("trigger_areas", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_trigger_areas(self);
                })
            .def("set_trigger_areas", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapTriggerPolygon>& triggers) {
                    nb::gil_scoped_release release;
                    lotm::map::set_trigger_areas(self, triggers);
                }, nb::arg("triggers"))
            .def("polygon_triggers", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_polygon_triggers(self);
                })
            .def("set_polygon_triggers", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapTriggerPolygon>& triggers) {
                    nb::gil_scoped_release release;
                    lotm::map::set_polygon_triggers(self, triggers);
                }, nb::arg("triggers"))
            .def("waypoints", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_waypoints(self);
                })
            .def("waypoint_links", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_waypoint_links(self);
                })
            .def("set_waypoint_links", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapWaypointLink>& links) {
                    nb::gil_scoped_release release;
                    lotm::map::set_waypoint_links(self, links);
                }, nb::arg("links"))
            .def("mp_positions", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_mp_positions(self);
                })
            .def("set_mp_positions", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapMPPositionInfo>& positions) {
                    nb::gil_scoped_release release;
                    lotm::map::set_mp_positions(self, positions);
                }, nb::arg("positions"))
            .def("skybox_settings", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_skybox_settings(self);
                })
            .def("set_skybox_settings", [](lotm::map::MapFile& self,
                const lotm::map::MapSkyboxSettings& skybox) {
                    nb::gil_scoped_release release;
                    lotm::map::set_skybox_settings(self, skybox);
                }, nb::arg("skybox"))
            .def("environment_data", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_environment_data(self);
                })
            .def("set_environment_data", [](lotm::map::MapFile& self,
                const lotm::map::MapEnvironmentData& env) {
                    nb::gil_scoped_release release;
                    lotm::map::set_environment_data(self, env);
                }, nb::arg("env"))
            .def("global_lighting", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_global_lighting(self);
                })
            .def("set_global_lighting", [](lotm::map::MapFile& self,
                const lotm::map::MapGlobalLighting& lighting) {
                    nb::gil_scoped_release release;
                    lotm::map::set_global_lighting(self, lighting);
                }, nb::arg("lighting"))
            .def("player_scripts", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_player_scripts(self);
                })
            .def("set_player_scripts", [](lotm::map::MapFile& self,
                const std::vector<lotm::map::MapScriptList>& script_lists,
                std::optional<std::uint16_t> list_chunk_version) {
                    nb::gil_scoped_release release;
                    lotm::map::set_player_scripts(self, script_lists, list_chunk_version);
                },
                nb::arg("script_lists"),
                nb::arg("list_chunk_version") = nb::none())
            .def("heightmap", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_heightmap(self);
                })
            .def("blend_tile_data", [](const lotm::map::MapFile& self) {
            nb::gil_scoped_release release;
            return lotm::map::decode_blend_tile_data(self);
                })
            .def("__repr__", [](const lotm::map::MapFile& self) {
            return "<MapFile compressed=" + std::string(self.was_compressed() ? "True" : "False") +
                " uncompressed_size=" + std::to_string(self.uncompressed_size()) +
                " chunks=" + std::to_string(self.chunks().size()) + ">";
                });

        nb::class_<lotm::map::MapBuilder>(
            sub, "MapBuilder", "Programmatic builder for playable BFME2 (default) and BFME1 SAGE .map files"
        )
            .def(nb::init<std::uint32_t, std::uint32_t, std::uint32_t, lotm::map::MapProfile>(),
                nb::arg("width"),
                nb::arg("height"),
                nb::arg("border") = 16u,
                nb::arg("profile") = lotm::map::MapProfile::Bfme2)
            .def_prop_ro("width", &lotm::map::MapBuilder::width)
            .def_prop_ro("height", &lotm::map::MapBuilder::height)
            .def_prop_ro("border", &lotm::map::MapBuilder::border)
            .def_prop_ro("profile", &lotm::map::MapBuilder::profile)
            .def("set_name", &lotm::map::MapBuilder::set_name, nb::arg("name"), nb::rv_policy::reference_internal)
            .def("set_description", &lotm::map::MapBuilder::set_description,
                nb::arg("description"), nb::rv_policy::reference_internal)
            .def("set_world_info", &lotm::map::MapBuilder::set_world_info,
                nb::arg("entries"), nb::rv_policy::reference_internal)
            .def("set_flat_elevation", &lotm::map::MapBuilder::set_flat_elevation,
                nb::arg("elevation"), nb::rv_policy::reference_internal)
            .def("set_elevations", [](lotm::map::MapBuilder& self,
                const std::vector<std::uint16_t>& elevations) -> lotm::map::MapBuilder& {
                    return self.set_elevations(elevations);
                }, nb::arg("elevations"), nb::rv_policy::reference_internal)
            .def("set_terrain_textures", &lotm::map::MapBuilder::set_terrain_textures,
                nb::arg("texture_names"), nb::rv_policy::reference_internal)
            .def("set_tile_indices", [](lotm::map::MapBuilder& self,
                const std::vector<std::uint16_t>& tile_indices) -> lotm::map::MapBuilder& {
                    return self.set_tile_indices(tile_indices);
                }, nb::arg("tile_indices"), nb::rv_policy::reference_internal)
            .def("add_player_start", &lotm::map::MapBuilder::add_player_start,
                nb::arg("player_index"), nb::arg("x"), nb::arg("y"), nb::arg("z") = 0.0f,
                nb::rv_policy::reference_internal)
            .def("add_object", &lotm::map::MapBuilder::add_object,
                nb::arg("obj"), nb::rv_policy::reference_internal)
            .def("add_side", &lotm::map::MapBuilder::add_side,
                nb::arg("side"), nb::rv_policy::reference_internal)
            .def("add_team", &lotm::map::MapBuilder::add_team,
                nb::arg("team"), nb::rv_policy::reference_internal)
            .def("add_trigger", &lotm::map::MapBuilder::add_trigger,
                nb::arg("trigger"), nb::rv_policy::reference_internal)
            .def("add_waypoint_link", &lotm::map::MapBuilder::add_waypoint_link,
                nb::arg("start_id"), nb::arg("end_id"), nb::rv_policy::reference_internal)
            .def("set_scripts", &lotm::map::MapBuilder::set_scripts,
                nb::arg("script_lists"), nb::rv_policy::reference_internal)
            .def("set_build_lists", &lotm::map::MapBuilder::set_build_lists,
                nb::arg("build_lists"), nb::rv_policy::reference_internal)
            .def("set_environment", &lotm::map::MapBuilder::set_environment,
                nb::arg("env"), nb::rv_policy::reference_internal)
            .def("set_skybox", &lotm::map::MapBuilder::set_skybox,
                nb::arg("skybox"), nb::rv_policy::reference_internal)
            .def("set_global_lighting", &lotm::map::MapBuilder::set_global_lighting,
                nb::arg("lighting"), nb::rv_policy::reference_internal)
            .def("build", [](const lotm::map::MapBuilder& self) {
            nb::gil_scoped_release release;
            return self.build();
                }, "Builds and returns a parsed MapFile")
            .def("build_bytes", [](const lotm::map::MapBuilder& self, bool compressed) {
            std::vector<std::uint8_t> out;
            {
                nb::gil_scoped_release release;
                out = self.build_bytes(compressed);
            }
            return to_py_bytes(out);
                }, nb::arg("compressed") = false, "Builds and serializes the map to raw CkMp or EAR\\0 bytes");

        sub.def("is_ear_compressed", [](nb::object data) {
            ScopedPyBuffer py_buf(data);
            return lotm::map::is_ear_compressed(py_buf.as_span());
            }, nb::arg("data"), "Returns True if data starts with the 4-byte EAR\\0 RefPack magic");

        sub.def("decompress_refpack", [](nb::object data, nb::object max_bytes) {
            const auto limit = parse_map_max_bytes(max_bytes);
            ScopedPyBuffer py_buf(data);
            std::vector<std::uint8_t> out;
            {
                nb::gil_scoped_release release;
                out = lotm::map::decompress_ear_refpack(py_buf.as_span(), limit);
            }
            return to_py_bytes(out);
            },
            nb::arg("data"),
            nb::kw_only(),
            nb::arg("max_bytes") = nb::none(),
            "Decompresses an EAR\\0-wrapped RefPack payload with security bounds enforcement");

        sub.def("compress_refpack", [](nb::object data) {
            ScopedPyBuffer py_buf(data);
            std::vector<std::uint8_t> out;
            {
                nb::gil_scoped_release release;
                out = lotm::map::compress_ear_refpack(py_buf.as_span());
            }
            return to_py_bytes(out);
            }, nb::arg("data"), "Compresses raw bytes into an EAR\\0-wrapped EA RefPack payload");

        sub.def("extract_map_references", [](nb::object source,
            bool include_terrain,
            nb::object max_bytes) {
                const auto limit = parse_map_max_bytes(max_bytes);
                if (nb::isinstance<nb::str>(source) || nb::hasattr(source, "__fspath__")) {
                    const std::filesystem::path file_path = nb::cast<std::filesystem::path>(source);
                    nb::gil_scoped_release release;
                    return lotm::map::extract_map_references(file_path, include_terrain, limit);
                }
                ScopedPyBuffer py_buf(source);
                nb::gil_scoped_release release;
                return lotm::map::extract_map_references(py_buf.as_span(), include_terrain, limit);
            },
            nb::arg("source"),
            nb::kw_only(),
            nb::arg("include_terrain") = true,
            nb::arg("max_bytes") = nb::none(),
            "Fast-path zero-copy reference extraction from a .map file path or bytes-like buffer");

        sub.def("decode_dict", [](nb::object payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            std::size_t offset) {
                ScopedPyBuffer py_buf(payload);
                nb::gil_scoped_release release;
                return lotm::map::decode_dict(py_buf.as_span(), toc_map, offset);
            },
            nb::arg("payload"),
            nb::arg("toc_map"),
            nb::arg("offset") = 0u,
            "Decodes a SAGE binary Dict from bytes using a TOC ID-to-name map");

        sub.def("disassemble_script", [](const lotm::map::MapScript& script, std::size_t indent) {
            nb::gil_scoped_release release;
            return lotm::map::disassemble_script(script, indent);
            }, nb::arg("script"), nb::arg("indent") = 0u);

        sub.def("disassemble_scripts", [](const std::vector<lotm::map::MapScriptList>& script_lists) {
            nb::gil_scoped_release release;
            return lotm::map::disassemble_scripts(script_lists);
            }, nb::arg("script_lists"));

        sub.def("decode_heightmap", [](const lotm::map::MapFile& map_file) {
            nb::gil_scoped_release release;
            return lotm::map::decode_heightmap(map_file);
            }, nb::arg("map_file"));

        sub.def("decode_blend_tile_data", [](const lotm::map::MapFile& map_file) {
            nb::gil_scoped_release release;
            return lotm::map::decode_blend_tile_data(map_file);
            }, nb::arg("map_file"));
    }

} // namespace lotm::python
