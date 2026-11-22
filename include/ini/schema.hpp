/**
 * @file include/ini/schema.hpp
 * @brief Compile-time constexpr delimiter schemas and zero-allocation rule evaluation helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/string_utils.hpp>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::ini {

    inline constexpr std::size_t MAX_RULE_TOKENS = 8;

    /**
     * @brief Classifies whether a delimiter rule matches the opening class keyword(s)
     *        or a structured RHS delimiter token after an arbitrary key.
     */
    enum class DelimiterKind : std::uint8_t {
        ConstructClass,   ///< Matches `<delimiter> [=] <value...>`, e.g. "Object", "Draw ="
        StructuredValue   ///< Matches `<key> [=] <delimiter> [<arg...>]`, e.g. "= FCurve", "= OVERRIDE"
    };

    /**
     * @brief Pre-tokenized delimiter rule isomorphic to a constexpr table entry.
     *
     * Trailing or infix '=' in a `ConstructClass` rule (e.g. "Draw =") and leading '=' in a
     * `StructuredValue` rule (e.g. "= FCurve") are treated as optional separator tokens during
     * matching, while `expects_equals` and `equals_after_word` record the canonical '=' position
     * for style warnings and `FormatOptions::enforce_equals`.
     */
    struct DelimiterRule {
        std::string_view raw{};
        std::array<std::string_view, MAX_RULE_TOKENS> match_tokens{};
        std::size_t token_count{ 0 };
        std::size_t word_count{ 0 };
        std::size_t equals_after_word{ 0 };
        DelimiterKind kind{ DelimiterKind::ConstructClass };
        bool expects_equals{ false };

        [[nodiscard]] constexpr std::span<const std::string_view> tokens() const noexcept {
            return std::span<const std::string_view>{match_tokens.data(), token_count};
        }
    };

    namespace detail {

        using lotm::core::iequals_ascii;

        [[nodiscard]] constexpr bool is_delim_space(char c) noexcept {
            return lotm::core::is_ascii_space(c);
        }

        /**
         * @brief Validates whether the leading token of a line can act as the `<key>`
         *        of a `StructuredValue` delimiter (`<key> [=] <delimiter>`).
         */
        [[nodiscard]] constexpr bool is_valid_structured_key(std::string_view key) noexcept {
            if (key.empty() || key == "=" || key == ":") {
                return false;
            }
            const char first = key.front();
            if (first == '#' || first == '"' || first == ';' ||
                (first == '/' && key.size() >= 2 && key[1] == '/')) {
                return false;
            }
            if (iequals_ascii(key, "end") ||
                iequals_ascii(key, "beginscript") ||
                iequals_ascii(key, "endscript")) {
                return false;
            }
            return true;
        }

        /**
         * @brief Strict weak ordering prioritizing `ConstructClass` rules over `StructuredValue`
         *        rules, and descending matched token count within each kind.
         */
        [[nodiscard]] constexpr bool rule_precedes(
            const DelimiterRule& a,
            const DelimiterRule& b
        ) noexcept {
            if (a.kind != b.kind) {
                return a.kind == DelimiterKind::ConstructClass;
            }
            return a.token_count > b.token_count;
        }

    } // namespace detail

    /**
     * @brief Tokenizes a raw delimiter specification into a DelimiterRule at compile time or runtime without heap allocation.
     *
     * Note: For runtime usage, the backing memory of `delim` must outlive the returned DelimiterRule.
     */
    [[nodiscard]] constexpr DelimiterRule compile_delimiter_rule(std::string_view delim) noexcept {
        DelimiterRule rule{};
        rule.raw = delim;

        std::size_t pos = 0;
        const std::size_t len = delim.size();

        while (pos < len) {
            while (pos < len && detail::is_delim_space(delim[pos])) {
                ++pos;
            }
            if (pos >= len) {
                break;
            }

            if (delim[pos] == '=') {
                if (rule.token_count == 0 && !rule.expects_equals) {
                    rule.kind = DelimiterKind::StructuredValue;
                    rule.expects_equals = true;
                    rule.equals_after_word = 1;
                }
                else if (!rule.expects_equals) {
                    rule.expects_equals = true;
                    rule.equals_after_word = rule.word_count;
                }
                ++pos;
            }
            else if (delim[pos] == ':') {
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = ":";
                }
                ++pos;
            }
            else {
                const std::size_t start = pos;
                while (pos < len && !detail::is_delim_space(delim[pos]) && delim[pos] != '=' && delim[pos] != ':') {
                    ++pos;
                }
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = delim.substr(start, pos - start);
                }
                ++rule.word_count;
            }
        }

        return rule;
    }

    /**
     * @brief Compiles and stably sorts an array of raw delimiter strings at compile time by rule kind and descending token count.
     */
    template <std::size_t N>
    [[nodiscard]] constexpr std::array<DelimiterRule, N> compile_static_rules(
        const std::array<std::string_view, N>& raw_delims
    ) noexcept {
        std::array<DelimiterRule, N> rules{};
        for (std::size_t i = 0; i < N; ++i) {
            rules[i] = compile_delimiter_rule(raw_delims[i]);
        }
        for (std::size_t i = 1; i < N; ++i) {
            const DelimiterRule key = rules[i];
            std::size_t j = i;
            while (j > 0 && detail::rule_precedes(key, rules[j - 1])) {
                rules[j] = rules[j - 1];
                --j;
            }
            rules[j] = key;
        }
        return rules;
    }

    /**
     * @brief Compiles and stably sorts a dynamic list of delimiter strings by rule kind and descending token count.
     *
     * Note: The strings in `delimiter_list` must outlive the returned vector of `DelimiterRule` objects.
     */
    [[nodiscard]] inline std::vector<DelimiterRule> compile_delimiter_rules(
        std::span<const std::string> delimiter_list
    ) {
        std::vector<DelimiterRule> rules;
        rules.reserve(delimiter_list.size());
        for (const auto& delim : delimiter_list) {
            const auto rule = compile_delimiter_rule(delim);
            if (rule.token_count > 0) {
                rules.push_back(rule);
            }
        }
        std::ranges::stable_sort(rules, detail::rule_precedes);
        return rules;
    }

    /**
     * @brief Matches a tokenized line against pre-compiled delimiter rules without allocation.
     *
     * Optional '=' separators in the input line are skipped during token comparison so both
     * `ConstructClass` and `StructuredValue` rules match with or without '=' present.
     */
    [[nodiscard]] constexpr const DelimiterRule* match_delimiter_rule(
        std::span<const std::string_view> line_tokens,
        std::span<const DelimiterRule> rules
    ) noexcept {
        const std::size_t token_count = line_tokens.size();
        if (token_count == 0) {
            return nullptr;
        }

        const bool valid_structured_key = detail::is_valid_structured_key(line_tokens[0]);

        for (const auto& rule : rules) {
            const std::size_t k = rule.token_count;
            if (k == 0) {
                continue;
            }

            std::size_t line_idx = 0;
            if (rule.kind == DelimiterKind::StructuredValue) {
                if (!valid_structured_key || token_count < k + 1) {
                    continue;
                }
                line_idx = 1;
                if (line_tokens[line_idx] == "=") {
                    ++line_idx;
                }
                if (token_count - line_idx < k) {
                    continue;
                }
            }

            std::size_t rule_idx = 0;
            while (rule_idx < k && line_idx < token_count) {
                if (rule_idx > 0 && line_tokens[line_idx] == "=") {
                    ++line_idx;
                    continue;
                }
                if (!detail::iequals_ascii(line_tokens[line_idx], rule.match_tokens[rule_idx])) {
                    break;
                }
                ++rule_idx;
                ++line_idx;
            }
            if (rule_idx == k) {
                return &rule;
            }
        }
        return nullptr;
    }

    namespace schema_tables {

        // Group 0 - Single Level
        inline constexpr auto G0_L0 = std::to_array<std::string_view>({
            "AudioEvent",  // multiple
            "Multisound",  // multiple
            "StreamedSound",  // specific to ini/soundeffects.ini
            "AmbientStream",  // specific to ini/ambientstream.ini, ini/default/ambientstream.ini
            "Animation",  // ini/animation2d.ini - shadows Object L3
            "Armor",  // specific to ini/armor.ini
            "AudioSettings",  // 1 occurance - specific to ini/audiosettings.ini
            "AnimationSoundClientBehaviorGlobalSetting",  // specific to ini/audiosettings.ini
            "ModifierList",  // specific to ini/attributemodifier.ini, ini/includes/campaignmodifier.inc
            "BannerType",  // specific to ini/bannerui.ini
            "ButtonSet",  // 1 occurance - specific to ini/default/buttonsets.ini
            "CommandButton",  // standard
            "CommandMap",  // specific to ini/commandmap.ini
            "DebugCommandMap",  // specific to ini/commandmapdebug.ini
            "CommandSet",  // multiple
            "ControlBarResizer",  // specific to ini/controlbarresizer.ini
            "DamageFX",  // specific to ini/damagefx.ini
            "DrawGroupInfo",  // specific to ini/drawgroupinfo.ini
            "EmotionNugget",  // specific to ini/emotions.ini
            "SkyboxTextureSet",  // specific to ini/environment.ini
            "GlowEffect",  // 1 occurance - specific to ini/environment.ini
            "RingEffect",  // 1 occurance - specific to ini/environment.ini
            "FireEffect",  // 1 occurance - specific to ini/environment.ini
            "CloudEffect",  // 1 occurance - specific to ini/environment.ini
            "ShadowMap",  // specific to ini/environment.ini
            "Fire",  // specific to ini/fire.ini
            "FontDefaultSettings",  // specific to ini/fontsettings.ini
            "FontSubstitution",  // specific to ini/fontsubstitution.ini
            "GameData",  // 5 occurences
            "StaticGameLOD =",  // specific to ini/gamelod.ini
            "DynamicGameLOD",  // specific to ini/gamelod.ini
            "AudioLOD =",  // specific to ini/gamelod.ini
            "HouseColor",  // specific to ini/housecolor.in
            "LightPointLevel",  // 1 occurance - specific to ini/lightpoints.ini
            "AutoResolveArmor",  // shadowed by L1 in Object group. specific to ini/livingworldautoresolvearmor.ini
            "AutoResolveBody",  // specific to ini/livingworldautoresolvebody.ini
            "AutoResolveCombatChain",  // specific to ini/livingworldautoresolvecombatchain.ini
            "AutoResolveHandicapLevel",  // specific to ini/livingworldautoresolvehandicaps.ini
            "AutoResolveReinforcementSchedule",  // specific to ini/livingworldautoresolvereinforcementschedule.ini
            "AutoResolveWeapon",  // shadowed by L1 in Object group. specific to ini/includes/livingwordautoresolveweapons.inc, ini/livingworldautoresolveweapon.ini
            "LivingWorldPlayerTemplate",  // specific to ini/livingworldplayers.ini
            "Locomotor",  // specific to ini/locomotor.ini, ini/object/modcinematic/cinematiclocomotor.ini
            "MappedImage",  // multiple
            "MeshNameMatches",  // specific to ini/meshinstancingmanager.ini
            "MiscAudio",  // 1 occurance - specific to ini/miscaudio.ini
            "Mouse",  // 1 occurance - specific to ini/mouse.ini
            "MouseCursor",  // specific to ini/mouse.ini
            "OnlineChatColors",  // specific to ini/multiplayer.ini
            "MultiplayerSettings",  // specific to ini/default/multiplayer.ini, ini/multiplayer.ini
            "MultiplayerColor",  // specific to ini/multiplayer.ini
            "MusicTrack",  // specific to ini/default/music.ini, ini/music.ini
            "OptionGroup",  // specific to ini/optionregistry.ini
            "ParticleSystem",  // shadowing L1 in Object group - specific to ini/particlesystem.ini
            "Pathfinder",  // 1 occurance - specific to ini/pathfinder.ini
            "PlayerAIType",  // specific to ini/playeraitypes.ini
            "PlayerTemplate",  // specific to ini/playertemplate.ini
            "Rank",  // specific to ini/rank.ini
            "Bridge",  // specific to ini/roads.ini
            "Road",  // specific to ini/roads.ini
            "ShellMenuScheme",  // 1 occurance - specific to ini/shellmenuscheme.ini
            "Science",  // specific to ini/science.ini
            "ScoredKillEvaAnnouncer",  // specific to ini/scoredkillevaannouncer.ini
            "SpecialPower",  // specific to ini/createaherospecialpowers.ini, ini/default/specialpower.ini, ini/specialpower.ini
            "DialogEvent",  // specific to ini/default/speech.ini, ini/speech.ini
            "Terrain",  // specific to ini/default/terrain.ini, ini/terrain.ini
            "Upgrade",  // standard
            "VictorySystemData",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "FactionVictoryData",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "Video",  // specific to ini/default/video.ini, ini/video.ini
            "WaterSet",  // specific to ini/water.ini
            "WaterTransparency",  // 1 occurance - specific to ini/water.ini
            "WaterTextureList",  // specific to ini/default/watertextures.ini, ini/watertextures.ini
            "Weather",  // 1 occurance - specific to ini/weather.ini
            "WeatherData",  // specific to ini/weather.ini
            "WebpageURL",  // specific to ini/webpages.ini
            "AIBase",  // multiple
            "AIDozerAssignment",  // specific to ini/default/skirmishaidata.ini
            "LoadSubsystem",  // specific to ini/default/subsystemlegend.ini, ini/default/subsystemlegendexpansion1.ini
            "Credits",  // supposed to be in ini/credits.ini
            "AptButtonTooltipMap"  // 1 occurance specific to ini/aptbuttontooltipmap.ini
            });
        inline constexpr auto G0_L0_RULES = compile_static_rules(G0_L0);
        inline constexpr std::array<std::span<const std::string_view>, 1> G0 = { G0_L0 };
        inline constexpr std::array<std::span<const DelimiterRule>, 1> G0_RULES = { G0_L0_RULES };

        // Group 1 - armysummarydescription.ini
        inline constexpr auto G1_L0 = std::to_array<std::string_view>({
            "ArmySummaryDescription"
            });
        inline constexpr auto G1_L1 = std::to_array<std::string_view>({
            "UnitCategory"
            });
        inline constexpr auto G1_L0_RULES = compile_static_rules(G1_L0);
        inline constexpr auto G1_L1_RULES = compile_static_rules(G1_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G1 = { G1_L0, G1_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G1_RULES = { G1_L0_RULES, G1_L1_RULES };

        // Group 2 - awardsystem.ini
        inline constexpr auto G2_L0 = std::to_array<std::string_view>({
            "AwardSystem"
            });
        inline constexpr auto G2_L1 = std::to_array<std::string_view>({
            "ObjectAward",
            "ThingStat"
            });
        inline constexpr auto G2_L2 = std::to_array<std::string_view>({
            "Trigger"
            });
        inline constexpr auto G2_L0_RULES = compile_static_rules(G2_L0);
        inline constexpr auto G2_L1_RULES = compile_static_rules(G2_L1);
        inline constexpr auto G2_L2_RULES = compile_static_rules(G2_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G2 = { G2_L0, G2_L1, G2_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G2_RULES = { G2_L0_RULES, G2_L1_RULES, G2_L2_RULES };

        // Group 3 - controlbarscheme.ini, default/controlbarscheme.ini
        inline constexpr auto G3_L0 = std::to_array<std::string_view>({
            "ControlBarScheme"
            });
        inline constexpr auto G3_L1 = std::to_array<std::string_view>({
            "ImagePart"
            });
        inline constexpr auto G3_L0_RULES = compile_static_rules(G3_L0);
        inline constexpr auto G3_L1_RULES = compile_static_rules(G3_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G3 = { G3_L0, G3_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G3_RULES = { G3_L0_RULES, G3_L1_RULES };

        // Group 4 - Object
        inline constexpr auto G4_L0 = std::to_array<std::string_view>({
            "Object",  // standard object - shadows L1
            "ChildObject",  // standard object
            "ObjectReskin",  // standard object
            "CrateData",  // specific to ini/crate.ini, ini/default/crate.ini
            "FXParticleSystem",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "FXList"  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            });
        inline constexpr auto G4_L1 = std::to_array<std::string_view>({
            "Draw =",  // standard object
            "Body =",  // standard object
            "ArmorSet",  // standard object
            "WeaponSet",  // standard object
            "LocomotorSet",  // standard object
            "UnitSpecificSounds",  // standard object - shadowed by L2 and L3 in other groups
            "Flammability",  //
            "ThreatBreakdown",  // standard object
            "ClientUpdate =",  // multiple
            "ClientBehavior =",  // standard object
            "Behavior =",  // standard object - shadowed by L2 for some files
            "AutoResolveArmor",  // standard object - shadowed by L0 in some files
            "AutoResolveWeapon",  // standard object - shadowed by L0 in some files
            "AddModule",  // specific to ini/object/civilian/civilianunit.ini
            "ReplaceModule",  // multiple - special case with hardcoded behavior of shifting levels by one
            "InheritableModule",  // specific to ini/default/object.ini
            "FormationPreviewDecal",  // few
            "FormationPreviewItemDecal",  // few
            "Alpha =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Update =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Physics =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "EmissionVelocity =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "EmissionVolume =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Event =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Emitter =",  // specific to ini/fxparticlesystemcustom.ini
            "Wind =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini
            "System",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Color =",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Sound =",  // specific to ini/fxlist.ini, ini/largegroupaudio.ini (shadow G14)
            "ParticleSystem",  // shadowed by L0 in single level - specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            "DynamicDecal",  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            "TerrainScorch",  // specific to ini/fxlist.ini
            "BuffNugget",  // specific to ini/fxlist.ini
            "ViewShake",  // specific to ini/fxlist.ini
            "CameraShakerVolume",  // specific to ini/fxlist.ini
            "TintDrawable",  // specific to ini/fxlist.ini
            "FXListAtBonePos",  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            "LightPulse",  // specific to ini/fxlist.ini
            "EvaEvent",  // specific to ini/fxlist.ini
            "AttachedModel"  // specific to ini/fxlist.ini
            });
        inline constexpr auto G4_L2 = std::to_array<std::string_view>({
            "LodOptions =",  // standard object
            "DefaultModelConditionState",  // standard object
            "ModelConditionState =",  // standard object
            "IdleAnimationState",  // standard object
            "AnimationState =",  // standard object
            "TransitionState =",  // standard object
            "SoundState =",  //
            "ProductionModifier",  //
            "FireWeaponNugget",  // standard object
            "InvisibilityNugget",  //
            "FloodMember",  //
            "SoundUpgrade =",  //
            "Turret",  //
            "ReplaceObject",  // specific to ini/object/createahero/createaheropowers.inc
            "DecalTemplate",  // few
            "GridDecalTemplate",  // 1 occurance - specific to ini/object/system/system.ini
            "MeleeBehavior =",  // multiple. Shadows L2 in Stance group
            "Behavior =",  //shadows L1, but is on L2 in ini/default/object.ini, ini/object/civilian/civilianunit.ini, ini/object/createahero/createahero.ini
            "= OVERRIDE",  // multiple - structured value delimiter (only: AddEmotion = OVERRIDE)
            "= FCurve"  // specific to ini/object/system/system.ini - structured value delimiter (among others: Angle = FCurve)
            });
        inline constexpr auto G4_L3 = std::to_array<std::string_view>({
            "Animation =",  // standard object - shadows single level delimiter
            "UnitSpecificSounds"  // few. Shadowed by L1 and crowdresonse L2
            });
        inline constexpr auto G4_L0_RULES = compile_static_rules(G4_L0);
        inline constexpr auto G4_L1_RULES = compile_static_rules(G4_L1);
        inline constexpr auto G4_L2_RULES = compile_static_rules(G4_L2);
        inline constexpr auto G4_L3_RULES = compile_static_rules(G4_L3);
        inline constexpr std::array<std::span<const std::string_view>, 4> G4 = { G4_L0, G4_L1, G4_L2, G4_L3 };
        inline constexpr std::array<std::span<const DelimiterRule>, 4> G4_RULES = {
            G4_L0_RULES, G4_L1_RULES, G4_L2_RULES, G4_L3_RULES
        };

        // Group 5 - createaherosystem.ini
        inline constexpr auto G5_L0 = std::to_array<std::string_view>({
            "CreateAHeroSystem"
            });
        inline constexpr auto G5_L1 = std::to_array<std::string_view>({
            "CreateAHeroBlingBinder",
            "CreateAHeroBling",  // specific to ini/createaherosystemappearancebling.inc, ini/createaherosystemattributes.inc, ini/createaherosystemweapons.inc
            "CreateAHeroClass"
            });
        inline constexpr auto G5_L2 = std::to_array<std::string_view>({
            "SubClass"
            });
        inline constexpr auto G5_L3 = std::to_array<std::string_view>({
            "Attribute",
            "ViewInfo"
            });
        inline constexpr auto G5_L0_RULES = compile_static_rules(G5_L0);
        inline constexpr auto G5_L1_RULES = compile_static_rules(G5_L1);
        inline constexpr auto G5_L2_RULES = compile_static_rules(G5_L2);
        inline constexpr auto G5_L3_RULES = compile_static_rules(G5_L3);
        inline constexpr std::array<std::span<const std::string_view>, 4> G5 = { G5_L0, G5_L1, G5_L2, G5_L3 };
        inline constexpr std::array<std::span<const DelimiterRule>, 4> G5_RULES = {
            G5_L0_RULES, G5_L1_RULES, G5_L2_RULES, G5_L3_RULES
        };

        // Group 6 - crowdresponse.ini
        inline constexpr auto G6_L0 = std::to_array<std::string_view>({
            "CrowdResponse"
            });
        inline constexpr auto G6_L1 = std::to_array<std::string_view>({
            "Threshold"
            });
        inline constexpr auto G6_L2 = std::to_array<std::string_view>({
            "UnitSpecificSounds"
            });
        inline constexpr auto G6_L0_RULES = compile_static_rules(G6_L0);
        inline constexpr auto G6_L1_RULES = compile_static_rules(G6_L1);
        inline constexpr auto G6_L2_RULES = compile_static_rules(G6_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G6 = { G6_L0, G6_L1, G6_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G6_RULES = { G6_L0_RULES, G6_L1_RULES, G6_L2_RULES };

        // Group 7 - aidata (ini/aidata.ini, ini/default/aidata.ini)
        inline constexpr auto G7_L0 = std::to_array<std::string_view>({
            "AIData"
            });
        inline constexpr auto G7_L1 = std::to_array<std::string_view>({
            "SideInfo",
            "SkirmishBuildList",
            "AttackPriority"
            });
        inline constexpr auto G7_L2 = std::to_array<std::string_view>({
            "Structure"
            });
        inline constexpr auto G7_L0_RULES = compile_static_rules(G7_L0);
        inline constexpr auto G7_L1_RULES = compile_static_rules(G7_L1);
        inline constexpr auto G7_L2_RULES = compile_static_rules(G7_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G7 = { G7_L0, G7_L1, G7_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G7_RULES = { G7_L0_RULES, G7_L1_RULES, G7_L2_RULES };

        // Group 8 - eva (ini/default/eva.ini, ini/eva.ini)
        inline constexpr auto G8_L0 = std::to_array<std::string_view>({
            "PredefinedEvaEvent",
            "NewEvaEvent",
            "MiscEvaData"
            });
        inline constexpr auto G8_L1 = std::to_array<std::string_view>({
            "SideSound"
            });
        inline constexpr auto G8_L0_RULES = compile_static_rules(G8_L0);
        inline constexpr auto G8_L1_RULES = compile_static_rules(G8_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G8 = { G8_L0, G8_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G8_RULES = { G8_L0_RULES, G8_L1_RULES };

        // Group 9 - experiencelevels
        inline constexpr auto G9_L0 = std::to_array<std::string_view>({
            "ExperienceScalarTable",  // specific to ini/experiencelevels.ini
            "ExperienceLevel"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            });
        inline constexpr auto G9_L1 = std::to_array<std::string_view>({
            "SelectionDecal"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            });
        inline constexpr auto G9_L0_RULES = compile_static_rules(G9_L0);
        inline constexpr auto G9_L1_RULES = compile_static_rules(G9_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G9 = { G9_L0, G9_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G9_RULES = { G9_L0_RULES, G9_L1_RULES };

        // Group 10 - firelogicsystem.ini
        inline constexpr auto G10_L0 = std::to_array<std::string_view>({
            "FireLogicSystem"
            });
        inline constexpr auto G10_L1 = std::to_array<std::string_view>({
            "TerrainCellType"
            });
        inline constexpr auto G10_L0_RULES = compile_static_rules(G10_L0);
        inline constexpr auto G10_L1_RULES = compile_static_rules(G10_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G10 = { G10_L0, G10_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G10_RULES = { G10_L0_RULES, G10_L1_RULES };

        // Group 11 - formationassistant.ini
        inline constexpr auto G11_L0 = std::to_array<std::string_view>({
            "FormationAssistant"
            });
        inline constexpr auto G11_L1 = std::to_array<std::string_view>({
            "UnitDefinition",
            "FormationTemplate",
            "FormationSelection"
            });
        inline constexpr auto G11_L2 = std::to_array<std::string_view>({
            "Rows"
            });
        inline constexpr auto G11_L0_RULES = compile_static_rules(G11_L0);
        inline constexpr auto G11_L1_RULES = compile_static_rules(G11_L1);
        inline constexpr auto G11_L2_RULES = compile_static_rules(G11_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G11 = { G11_L0, G11_L1, G11_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G11_RULES = {
            G11_L0_RULES, G11_L1_RULES, G11_L2_RULES
        };

        // Group 12 - ingamenotificationbox.ini
        inline constexpr auto G12_L0 = std::to_array<std::string_view>({
            "InGameNotificationBox"
            });
        inline constexpr auto G12_L1 = std::to_array<std::string_view>({
            "NotificationType"
            });
        inline constexpr auto G12_L0_RULES = compile_static_rules(G12_L0);
        inline constexpr auto G12_L1_RULES = compile_static_rules(G12_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G12 = { G12_L0, G12_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G12_RULES = { G12_L0_RULES, G12_L1_RULES };

        // Group 13 - GameUI (ini/includes/ingameui.inc, ini/ingameui.ini)
        inline constexpr auto G13_L0 = std::to_array<std::string_view>({
            "InGameUI"
            });
        inline constexpr auto G13_L1 = std::to_array<std::string_view>({
            "RadiusCursorTemplate"
            });
        inline constexpr auto G13_L0_RULES = compile_static_rules(G13_L0);
        inline constexpr auto G13_L1_RULES = compile_static_rules(G13_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G13 = { G13_L0, G13_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G13_RULES = { G13_L0_RULES, G13_L1_RULES };

        // Group 14 - ini/largegroupaudio.ini
        inline constexpr auto G14_L0 = std::to_array<std::string_view>({
            "LargeGroupAudioMap",
            "LargeGroupAudioUnusedKnownKeys"
            });
        inline constexpr auto G14_L1 = std::to_array<std::string_view>({
            "Sound"  // specific to ini/fxlist.ini (shadow Object), ini/largegroupaudio.ini
            });
        inline constexpr auto G14_L0_RULES = compile_static_rules(G14_L0);
        inline constexpr auto G14_L1_RULES = compile_static_rules(G14_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G14 = { G14_L0, G14_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G14_RULES = { G14_L0_RULES, G14_L1_RULES };

        // Group 15 - linearcampaignexpansion1.ini
        inline constexpr auto G15_L0 = std::to_array<std::string_view>({
            "LinearCampaign"
            });
        inline constexpr auto G15_L1 = std::to_array<std::string_view>({
            "Mission"
            });
        inline constexpr auto G15_L0_RULES = compile_static_rules(G15_L0);
        inline constexpr auto G15_L1_RULES = compile_static_rules(G15_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G15 = { G15_L0, G15_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G15_RULES = { G15_L0_RULES, G15_L1_RULES };

        // Group 16 - LivingWorld
        inline constexpr auto G16_L0 = std::to_array<std::string_view>({
            "LivingWorldMapInfo",  // specific to ini/livingworld.ini
            "LivingWorldArmyIcon",  // multiple
            "LivingWorldSound",  // specific to ini/livingworld.ini
            "LivingWorldObject",  // specific to ini/livingworld.ini
            "LivingWorldAnimObject",  // specific to ini/livingworld.ini, ini/livingworldteststructures.ini
            "LivingWorldAITemplate",  // 1 occurance - specific to ini/livingworldaitemplate.ini
            "LivingWorldBuildingIcon",  // specific to ini/livingworldbuildingicons.ini
            "LivingWorldBuildPlotIcon"  // specific to ini/livingworldbuildingicons.ini
            });
        inline constexpr auto G16_L1 = std::to_array<std::string_view>({
            "Object"  // LivingWorld specific - shadowing L0 Object
            });
        inline constexpr auto G16_L0_RULES = compile_static_rules(G16_L0);
        inline constexpr auto G16_L1_RULES = compile_static_rules(G16_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G16 = { G16_L0, G16_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G16_RULES = { G16_L0_RULES, G16_L1_RULES };

        // Group 17 - ini/livingworldautoresolveleadership.ini
        inline constexpr auto G17_L0 = std::to_array<std::string_view>({
            "AutoResolveLeadership"
            });
        inline constexpr auto G17_L1 = std::to_array<std::string_view>({
            "BonusForLevel"
            });
        inline constexpr auto G17_L0_RULES = compile_static_rules(G17_L0);
        inline constexpr auto G17_L1_RULES = compile_static_rules(G17_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G17 = { G17_L0, G17_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G17_RULES = { G17_L0_RULES, G17_L1_RULES };

        // Group 18 - ini/livingworldautoresolve...
        inline constexpr auto G18_L0 = std::to_array<std::string_view>({
            "LivingWorldAutoResolveResourceBonus",  // ini/livingworldautoresolveresourcebonus.ini
            "LivingWorldAutoResolveSciencePurchasePointBonus"  // ini/livingworldautoresolvesciencepurchasepointbonus.ini
            });
        inline constexpr auto G18_L1 = std::to_array<std::string_view>({
            "Bonus" // ini/livingworldautoresolveresourcebonus.ini, ini/livingworldautoresolvesciencepurchasepointbonus.ini
            });
        inline constexpr auto G18_L0_RULES = compile_static_rules(G18_L0);
        inline constexpr auto G18_L1_RULES = compile_static_rules(G18_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G18 = { G18_L0, G18_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G18_RULES = { G18_L0_RULES, G18_L1_RULES };

        // Group 19 - ini/livingworldbuildings.ini
        inline constexpr auto G19_L0 = std::to_array<std::string_view>({
            "LivingWorldBuilding"
            });
        inline constexpr auto G19_L1 = std::to_array<std::string_view>({
            "BuildingNugget"
            });
        inline constexpr auto G19_L2 = std::to_array<std::string_view>({
            "ArmyToSpawn"
            });
        inline constexpr auto G19_L0_RULES = compile_static_rules(G19_L0);
        inline constexpr auto G19_L1_RULES = compile_static_rules(G19_L1);
        inline constexpr auto G19_L2_RULES = compile_static_rules(G19_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G19 = { G19_L0, G19_L1, G19_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G19_RULES = {
            G19_L0_RULES, G19_L1_RULES, G19_L2_RULES
        };

        // Group 20 - ini/livingworldregioneffects.ini
        inline constexpr auto G20_L0 = std::to_array<std::string_view>({
            "LivingWorldRegionEffects"
            });
        inline constexpr auto G20_L1 = std::to_array<std::string_view>({
            "BordersEffect",
            "FilledOwnershipEffect",
            "MouseoverEffectFlareup",
            "MouseoutEffectFlareup",
            "HomeRegionHighlight",
            "RegionSelectionEffect",
            "UnifiedEffect"
            });
        inline constexpr auto G20_L2 = std::to_array<std::string_view>({
            "ColorIntensityControlPoint"
            });
        inline constexpr auto G20_L0_RULES = compile_static_rules(G20_L0);
        inline constexpr auto G20_L1_RULES = compile_static_rules(G20_L1);
        inline constexpr auto G20_L2_RULES = compile_static_rules(G20_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G20 = { G20_L0, G20_L1, G20_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G20_RULES = {
            G20_L0_RULES, G20_L1_RULES, G20_L2_RULES
        };

        // Group 21 - CreationList
        inline constexpr auto G21_L0 = std::to_array<std::string_view>({
            "ObjectCreationList"  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            });
        inline constexpr auto G21_L1 = std::to_array<std::string_view>({
            "CreateObject",  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            "CreateDebris",  // specific to ini/objectcreationlist.ini
            "FireWeapon"  // specific to ini/objectcreationlist.ini
            });
        inline constexpr auto G21_L0_RULES = compile_static_rules(G21_L0);
        inline constexpr auto G21_L1_RULES = compile_static_rules(G21_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G21 = { G21_L0, G21_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G21_RULES = { G21_L0_RULES, G21_L1_RULES };

        // Group 22 - ini/stances.ini
        inline constexpr auto G22_L0 = std::to_array<std::string_view>({
            "StanceTemplate"
            });
        inline constexpr auto G22_L1 = std::to_array<std::string_view>({
            "Stance"
            });
        inline constexpr auto G22_L2 = std::to_array<std::string_view>({
            "MeleeBehavior ="  // multiple. Shadows L2 in Object group
            });
        inline constexpr auto G22_L0_RULES = compile_static_rules(G22_L0);
        inline constexpr auto G22_L1_RULES = compile_static_rules(G22_L1);
        inline constexpr auto G22_L2_RULES = compile_static_rules(G22_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G22 = { G22_L0, G22_L1, G22_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G22_RULES = {
            G22_L0_RULES, G22_L1_RULES, G22_L2_RULES
        };

        // Group 23 - ini/strategichud.ini
        inline constexpr auto G23_L0 = std::to_array<std::string_view>({
            "StrategicHUD"
            });
        inline constexpr auto G23_L1 = std::to_array<std::string_view>({
            "ArmyDetailsPanel",
            "BattleResolver",
            "BuildQueueDetailsPanel",
            "CancelArmyMemberMoveButton",
            "CancelArmyMoveButton",
            "Checklist",
            "DestroyBuildingButton",
            "CancelBuildingConstructionButton",
            "DisbandArmyMemberButton",
            "DynamicAutoResolveDialog",
            "OptionsButton",
            "ObjectivesButton",
            "RegionDetailsPanelStructuresPage",
            "RegionDisplay",
            "StatsDisplay",
            "ToggleSelectionDetailsButton",
            "TypeImages",
            "UpgradeUnitButton"
            });
        inline constexpr auto G23_L0_RULES = compile_static_rules(G23_L0);
        inline constexpr auto G23_L1_RULES = compile_static_rules(G23_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G23 = { G23_L0, G23_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G23_RULES = { G23_L0_RULES, G23_L1_RULES };

        // Group 24 - Weapon
        inline constexpr auto G24_L0 = std::to_array<std::string_view>({
            "Weapon"  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            });
        inline constexpr auto G24_L1 = std::to_array<std::string_view>({
            "DamageNugget",  // multiple, probably INC
            "DamageFieldNugget",  // specific to ini/weapon.ini
            "DOTNugget",  // specific to ini/weapon.ini
            "AttributeModifierNugget",  // specific to ini/weapon.ini
            "StealMoneyNugget",  // specific to ini/weapon.ini
            "ProjectileNugget",  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            "MetaImpactNugget",  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            "SlaveAttackNugget",  // specific to ini/weapon.ini
            "EmotionWeaponNugget",  // specific to ini/weapon.ini
            "FireLogicNugget",  // specific to ini/weapon.ini
            "WeaponOCLNugget",  // specific to ini/weapon.ini
            "HordeAttackNugget",  // specific to ini/weapon.ini
            "DamageContainedNugget",  // specific to ini/weapon.ini
            "LuaEventNugget",  // specific to ini/weapon.ini
            "ParalyzeNugget",  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            "SpawnAndFadeNugget",  // specific to ini/weapon.ini
            "GrabNugget",  // specific to ini/weapon.ini
            "SpecialModelConditionNugget",  // specific to ini/weapon.ini
            "OpenGateNugget"  // specific to ini/weapon.ini
            });
        inline constexpr auto G24_L0_RULES = compile_static_rules(G24_L0);
        inline constexpr auto G24_L1_RULES = compile_static_rules(G24_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G24 = { G24_L0, G24_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G24_RULES = { G24_L0_RULES, G24_L1_RULES };

        // Group 25 - windowtransitions.ini
        inline constexpr auto G25_L0 = std::to_array<std::string_view>({
            "WindowTransition"
            });
        inline constexpr auto G25_L1 = std::to_array<std::string_view>({
            "Window"
            });
        inline constexpr auto G25_L2 = std::to_array<std::string_view>({
            "Transition"
            });
        inline constexpr auto G25_L0_RULES = compile_static_rules(G25_L0);
        inline constexpr auto G25_L1_RULES = compile_static_rules(G25_L1);
        inline constexpr auto G25_L2_RULES = compile_static_rules(G25_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G25 = { G25_L0, G25_L1, G25_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G25_RULES = {
            G25_L0_RULES, G25_L1_RULES, G25_L2_RULES
        };

        // Group 26 - ini/default/skirmishaidata.ini
        inline constexpr auto G26_L0 = std::to_array<std::string_view>({
            "SkirmishAIData"
            });
        inline constexpr auto G26_L1 = std::to_array<std::string_view>({
            "CombatChainDefinition",
            "BrutalDifficultyCheats",
            "DifficultyTuning"
            });
        inline constexpr auto G26_L0_RULES = compile_static_rules(G26_L0);
        inline constexpr auto G26_L1_RULES = compile_static_rules(G26_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G26 = { G26_L0, G26_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G26_RULES = { G26_L0_RULES, G26_L1_RULES };

        // Group 27 - also ini/default/skirmishaidata.ini
        inline constexpr auto G27_L0 = std::to_array<std::string_view>({
            "ArmyDefinition"
            });
        inline constexpr auto G27_L1 = std::to_array<std::string_view>({
            "AIEconomyAssigment",
            "AIWallNodeAssignment",
            "ArmyMemberDefinition"  // specific to ini/default/skirmishaidata.ini, ini/includes/innaiunitsevil.inc, ini/includes/innaiunitsgood.inc
            });
        inline constexpr auto G27_L0_RULES = compile_static_rules(G27_L0);
        inline constexpr auto G27_L1_RULES = compile_static_rules(G27_L1);
        inline constexpr std::array<std::span<const std::string_view>, 2> G27 = { G27_L0, G27_L1 };
        inline constexpr std::array<std::span<const DelimiterRule>, 2> G27_RULES = { G27_L0_RULES, G27_L1_RULES };

        // Group 28 - RegionCampaign
        inline constexpr auto G28_L0 = std::to_array<std::string_view>({
            "LivingWorldRegionCampaign",  // ini/campaigns/riskcampaign.ini, ini/campaigns/scenarios/wotrtutorial.inc
            "RegionCampain"  // ini/livingworldregions.ini
            });
        inline constexpr auto G28_L1 = std::to_array<std::string_view>({
            "Region",  // multiple
            "LivingWorldPlayerArmy",  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldcityarmies.inc, ini/campaigns/common/livingworldstartingunits.inc
            "ConcurrentRegionBonus"  // multiple
            });
        inline constexpr auto G28_L2 = std::to_array<std::string_view>({
            "Connection",  // multiple
            "RestrictBuildings",  // multiple
            "ArmyEntry"  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldstartingunits.inc
            });
        inline constexpr auto G28_L0_RULES = compile_static_rules(G28_L0);
        inline constexpr auto G28_L1_RULES = compile_static_rules(G28_L1);
        inline constexpr auto G28_L2_RULES = compile_static_rules(G28_L2);
        inline constexpr std::array<std::span<const std::string_view>, 3> G28 = { G28_L0, G28_L1, G28_L2 };
        inline constexpr std::array<std::span<const DelimiterRule>, 3> G28_RULES = {
            G28_L0_RULES, G28_L1_RULES, G28_L2_RULES
        };

        // Group 29 - LivingWorldCampaign
        inline constexpr auto G29_L0 = std::to_array<std::string_view>({
            "LivingWorldCampaign"
            });
        inline constexpr auto G29_L1 = std::to_array<std::string_view>({
            "Scenario",  // few
            "Act",  // few
            "AddPlayer",  // ini/campaigns/scenarios/wotrtutorial.inc
            "Tutorial",  // ini/campaigns/scenarios/wotrtutorial.inc
            "LivingWorldVictoryType"  // ini/campaigns/common/livingworldcapitalvictory.inc, ini/campaigns/common/livingworldvictorytypes.inc
            });
        inline constexpr auto G29_L2 = std::to_array<std::string_view>({
            "PlayerDefeatCondition",  // few
            "TeamDefeatCondition",  // few
            "TeamVictoryCondition",  // few
            "EyeTowerPoints",  // few
            "OwnershipSet",  // few
            "Turn",  // ini/campaigns/scenarios/wotrtutorial.inc
            "SpawnArmy",  // multiple
            "StartingRestriction"  // few
            });
        inline constexpr auto G29_L3 = std::to_array<std::string_view>({
            "SpawnBuildings",  // few
            "SpawnArmies",  // multiple
            "Phase"  // ini/campaigns/scenarios/wotrtutorial.inc
            });
        inline constexpr auto G29_L4 = std::to_array<std::string_view>({
            "Session"  // ini/campaigns/scenarios/wotrtutorial.inc
            });
        inline constexpr auto G29_L5 = std::to_array<std::string_view>({
            "TaskAfterAudio"  // ini/campaigns/scenarios/wotrtutorial.inc
            });
        inline constexpr auto G29_L0_RULES = compile_static_rules(G29_L0);
        inline constexpr auto G29_L1_RULES = compile_static_rules(G29_L1);
        inline constexpr auto G29_L2_RULES = compile_static_rules(G29_L2);
        inline constexpr auto G29_L3_RULES = compile_static_rules(G29_L3);
        inline constexpr auto G29_L4_RULES = compile_static_rules(G29_L4);
        inline constexpr auto G29_L5_RULES = compile_static_rules(G29_L5);
        inline constexpr std::array<std::span<const std::string_view>, 6> G29 = {
            G29_L0, G29_L1, G29_L2, G29_L3, G29_L4, G29_L5
        };
        inline constexpr std::array<std::span<const DelimiterRule>, 6> G29_RULES = {
            G29_L0_RULES, G29_L1_RULES, G29_L2_RULES, G29_L3_RULES, G29_L4_RULES, G29_L5_RULES
        };

    } // namespace schema_tables

    /**
     * @brief Compile-time 3D table of SAGE INI/INC structural delimiter strings (Groups -> Levels -> Keywords).
     */
    inline constexpr std::array<std::span<const std::span<const std::string_view>>, 30> INI_DELIMITERS = {
        schema_tables::G0,  schema_tables::G1,  schema_tables::G2,  schema_tables::G3,  schema_tables::G4,
        schema_tables::G5,  schema_tables::G6,  schema_tables::G7,  schema_tables::G8,  schema_tables::G9,
        schema_tables::G10, schema_tables::G11, schema_tables::G12, schema_tables::G13, schema_tables::G14,
        schema_tables::G15, schema_tables::G16, schema_tables::G17, schema_tables::G18, schema_tables::G19,
        schema_tables::G20, schema_tables::G21, schema_tables::G22, schema_tables::G23, schema_tables::G24,
        schema_tables::G25, schema_tables::G26, schema_tables::G27, schema_tables::G28, schema_tables::G29
    };

    /**
     * @brief Pre-compiled and pre-sorted constexpr rule tables corresponding to INI_DELIMITERS.
     */
    inline constexpr std::array<std::span<const std::span<const DelimiterRule>>, 30> INI_DELIMITER_RULES = {
        schema_tables::G0_RULES,  schema_tables::G1_RULES,  schema_tables::G2_RULES,  schema_tables::G3_RULES,
        schema_tables::G4_RULES,  schema_tables::G5_RULES,  schema_tables::G6_RULES,  schema_tables::G7_RULES,
        schema_tables::G8_RULES,  schema_tables::G9_RULES,  schema_tables::G10_RULES, schema_tables::G11_RULES,
        schema_tables::G12_RULES, schema_tables::G13_RULES, schema_tables::G14_RULES, schema_tables::G15_RULES,
        schema_tables::G16_RULES, schema_tables::G17_RULES, schema_tables::G18_RULES, schema_tables::G19_RULES,
        schema_tables::G20_RULES, schema_tables::G21_RULES, schema_tables::G22_RULES, schema_tables::G23_RULES,
        schema_tables::G24_RULES, schema_tables::G25_RULES, schema_tables::G26_RULES, schema_tables::G27_RULES,
        schema_tables::G28_RULES, schema_tables::G29_RULES
    };

    /**
     * @brief Compile-time table of SAGE .str category delimiter strings.
     */
    inline constexpr auto STR_DELIMITERS = std::to_array<std::string_view>({
        "LETTER",
        "NUMBER",
        "TIME",
        "Color",
        "Team",
        "MSG",
        "GUI",
        "APT",
        "URL",
        "TOOLTIP",
        "MOTD",
        "ERROR",
        "Buddy",
        "QM",
        "FTP",
        "FtpError",
        "WOL",
        "CHAT",
        "LAN",
        "Network",
        "INI",
        "SIDE",
        "KEYBOARD",
        "MapTransfer",
        "CAMPAIGN",
        "DOZER",
        "UPGRADE",
        "Mouse",
        "SCRIPT",
        "SCIENCE",
        "CONTROLBAR",
        "RADAR",
        "OBJECT",
        "CampaignName",
        "MAP",
        "DIALOGEVENT",
        "Audio",
        "LABEL",
        "MESSAGE",
        "ThingTemplate",
        "CREDITS",
        "STAT",
        "LW",
        "LWScenario",
        "LWA",
        "WOTR",
        "WOTRTutorial",
        "WOTRSCRIPT",
        "BANNERUI",
        "SUBTITLE",
        "BONUSROUND",
        "FESL",
        "APPDATA",
        "RULE",
        "VALUE",
        "CAH",
        "CreateAHero",
        "WIZARD",
        "STRATEGICHUD",
        "HUD",
        "CP",
        "Award",
        "CLAN",
        "Version"
        });

    /**
     * @brief Pre-compiled and pre-sorted constexpr rule table corresponding to STR_DELIMITERS.
     */
    inline constexpr auto STR_DELIMITER_RULES = compile_static_rules(STR_DELIMITERS);

} // namespace lotm::ini
