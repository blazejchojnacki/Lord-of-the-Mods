/**
 * @file include/ini/schema.hpp
 * @brief Compile-time .rodata delimiter group and level tables for SAGE .ini, .inc, and .str schemas.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include "ini/schema_rules.hpp"

#include <array>
#include <string_view>

namespace lotm::ini {

    namespace schema_tables {

        // Group 0 - Single Level
        inline constexpr auto G0_L0 = compile_static_rules(std::to_array<std::string_view>({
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
            }));
        inline constexpr auto G0 = std::to_array<SchemaLevel>({ G0_L0 });

        // Group 1 - armysummarydescription.ini
        inline constexpr auto G1_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ArmySummaryDescription"
            }));
        inline constexpr auto G1_L1 = compile_static_rules(std::to_array<std::string_view>({
            "UnitCategory"
            }));
        inline constexpr auto G1 = std::to_array<SchemaLevel>({ G1_L0, G1_L1 });

        // Group 2 - awardsystem.ini
        inline constexpr auto G2_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AwardSystem"
            }));
        inline constexpr auto G2_L1 = compile_static_rules(std::to_array<std::string_view>({
            "ObjectAward",
            "ThingStat"
            }));
        inline constexpr auto G2_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Trigger"
            }));
        inline constexpr auto G2 = std::to_array<SchemaLevel>({ G2_L0, G2_L1, G2_L2 });

        // Group 3 - controlbarscheme.ini, default/controlbarscheme.ini
        inline constexpr auto G3_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ControlBarScheme"
            }));
        inline constexpr auto G3_L1 = compile_static_rules(std::to_array<std::string_view>({
            "ImagePart"
            }));
        inline constexpr auto G3 = std::to_array<SchemaLevel>({ G3_L0, G3_L1 });

        // Group 4 - Object
        inline constexpr auto G4_L0 = compile_static_rules(std::to_array<std::string_view>({
            "Object",  // standard object - shadows L1
            "ChildObject",  // standard object
            "ObjectReskin",  // standard object
            "CrateData",  // specific to ini/crate.ini, ini/default/crate.ini
            "FXParticleSystem",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "FXList"  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G4_L1 = compile_static_rules(std::to_array<std::string_view>({
            "AddModule",  // specific to ini/object/civilian/civilianunit.ini
            "ReplaceModule",  // multiple - optional module wrapper level
            "InheritableModule"  // specific to ini/default/object.ini
            }));
        inline constexpr auto G4_L2 = compile_static_rules(std::to_array<std::string_view>({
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
            }));
        inline constexpr auto G4_L3 = compile_static_rules(std::to_array<std::string_view>({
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
            }));
        inline constexpr auto G4_L4 = compile_static_rules(std::to_array<std::string_view>({
            "Animation =",  // standard object - shadows single level delimiter
            "UnitSpecificSounds"  // few. Shadowed by L1 and crowdresonse L2
            }));
        inline constexpr auto G4 = std::to_array<SchemaLevel>({
            G4_L0,
            { G4_L1, true },
            G4_L2,
            G4_L3,
            G4_L4
            });

        // Group 5 - createaherosystem.ini
        inline constexpr auto G5_L0 = compile_static_rules(std::to_array<std::string_view>({
            "CreateAHeroSystem"
            }));
        inline constexpr auto G5_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CreateAHeroBlingBinder",
            "CreateAHeroBling",  // specific to ini/createaherosystemappearancebling.inc, ini/createaherosystemattributes.inc, ini/createaherosystemweapons.inc
            "CreateAHeroClass"
            }));
        inline constexpr auto G5_L2 = compile_static_rules(std::to_array<std::string_view>({
            "SubClass"
            }));
        inline constexpr auto G5_L3 = compile_static_rules(std::to_array<std::string_view>({
            "Attribute",
            "ViewInfo"
            }));
        inline constexpr auto G5 = std::to_array<SchemaLevel>({ G5_L0, G5_L1, G5_L2, G5_L3 });

        // Group 6 - crowdresponse.ini
        inline constexpr auto G6_L0 = compile_static_rules(std::to_array<std::string_view>({
            "CrowdResponse"
            }));
        inline constexpr auto G6_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Threshold"
            }));
        inline constexpr auto G6_L2 = compile_static_rules(std::to_array<std::string_view>({
            "UnitSpecificSounds"
            }));
        inline constexpr auto G6 = std::to_array<SchemaLevel>({ G6_L0, G6_L1, G6_L2 });

        // Group 7 - aidata (ini/aidata.ini, ini/default/aidata.ini)
        inline constexpr auto G7_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AIData"
            }));
        inline constexpr auto G7_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SideInfo",
            "SkirmishBuildList",
            "AttackPriority"
            }));
        inline constexpr auto G7_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Structure"
            }));
        inline constexpr auto G7 = std::to_array<SchemaLevel>({ G7_L0, G7_L1, G7_L2 });

        // Group 8 - eva (ini/default/eva.ini, ini/eva.ini)
        inline constexpr auto G8_L0 = compile_static_rules(std::to_array<std::string_view>({
            "PredefinedEvaEvent",
            "NewEvaEvent",
            "MiscEvaData"
            }));
        inline constexpr auto G8_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SideSound"
            }));
        inline constexpr auto G8 = std::to_array<SchemaLevel>({ G8_L0, G8_L1 });

        // Group 9 - experiencelevels
        inline constexpr auto G9_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ExperienceScalarTable",  // specific to ini/experiencelevels.ini
            "ExperienceLevel"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G9_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SelectionDecal"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G9 = std::to_array<SchemaLevel>({ G9_L0, G9_L1 });

        // Group 10 - firelogicsystem.ini
        inline constexpr auto G10_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FireLogicSystem"
            }));
        inline constexpr auto G10_L1 = compile_static_rules(std::to_array<std::string_view>({
            "TerrainCellType"
            }));
        inline constexpr auto G10 = std::to_array<SchemaLevel>({ G10_L0, G10_L1 });

        // Group 11 - formationassistant.ini
        inline constexpr auto G11_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FormationAssistant"
            }));
        inline constexpr auto G11_L1 = compile_static_rules(std::to_array<std::string_view>({
            "UnitDefinition",
            "FormationTemplate",
            "FormationSelection"
            }));
        inline constexpr auto G11_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Rows"
            }));
        inline constexpr auto G11 = std::to_array<SchemaLevel>({ G11_L0, G11_L1, G11_L2 });

        // Group 12 - ingamenotificationbox.ini
        inline constexpr auto G12_L0 = compile_static_rules(std::to_array<std::string_view>({
            "InGameNotificationBox"
            }));
        inline constexpr auto G12_L1 = compile_static_rules(std::to_array<std::string_view>({
            "NotificationType"
            }));
        inline constexpr auto G12 = std::to_array<SchemaLevel>({ G12_L0, G12_L1 });

        // Group 13 - GameUI (ini/includes/ingameui.inc, ini/ingameui.ini)
        inline constexpr auto G13_L0 = compile_static_rules(std::to_array<std::string_view>({
            "InGameUI"
            }));
        inline constexpr auto G13_L1 = compile_static_rules(std::to_array<std::string_view>({
            "RadiusCursorTemplate"
            }));
        inline constexpr auto G13 = std::to_array<SchemaLevel>({ G13_L0, G13_L1 });

        // Group 14 - ini/largegroupaudio.ini
        inline constexpr auto G14_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LargeGroupAudioMap",
            "LargeGroupAudioUnusedKnownKeys"
            }));
        inline constexpr auto G14_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Sound"  // specific to ini/fxlist.ini (shadow Object), ini/largegroupaudio.ini
            }));
        inline constexpr auto G14 = std::to_array<SchemaLevel>({ G14_L0, G14_L1 });

        // Group 15 - linearcampaignexpansion1.ini
        inline constexpr auto G15_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LinearCampaign"
            }));
        inline constexpr auto G15_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Mission"
            }));
        inline constexpr auto G15 = std::to_array<SchemaLevel>({ G15_L0, G15_L1 });

        // Group 16 - LivingWorld
        inline constexpr auto G16_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldMapInfo",  // specific to ini/livingworld.ini
            "LivingWorldArmyIcon",  // multiple
            "LivingWorldSound",  // specific to ini/livingworld.ini
            "LivingWorldObject",  // specific to ini/livingworld.ini
            "LivingWorldAnimObject",  // specific to ini/livingworld.ini, ini/livingworldteststructures.ini
            "LivingWorldAITemplate",  // 1 occurance - specific to ini/livingworldaitemplate.ini
            "LivingWorldBuildingIcon",  // specific to ini/livingworldbuildingicons.ini
            "LivingWorldBuildPlotIcon"  // specific to ini/livingworldbuildingicons.ini
            }));
        inline constexpr auto G16_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Object"  // LivingWorld specific - shadowing L0 Object
            }));
        inline constexpr auto G16 = std::to_array<SchemaLevel>({ G16_L0, G16_L1 });

        // Group 17 - ini/livingworldautoresolveleadership.ini
        inline constexpr auto G17_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AutoResolveLeadership"
            }));
        inline constexpr auto G17_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BonusForLevel"
            }));
        inline constexpr auto G17 = std::to_array<SchemaLevel>({ G17_L0, G17_L1 });

        // Group 18 - ini/livingworldautoresolve...
        inline constexpr auto G18_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldAutoResolveResourceBonus",  // ini/livingworldautoresolveresourcebonus.ini
            "LivingWorldAutoResolveSciencePurchasePointBonus"  // ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G18_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Bonus" // ini/livingworldautoresolveresourcebonus.ini, ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G18 = std::to_array<SchemaLevel>({ G18_L0, G18_L1 });

        // Group 19 - ini/livingworldbuildings.ini
        inline constexpr auto G19_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldBuilding"
            }));
        inline constexpr auto G19_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BuildingNugget"
            }));
        inline constexpr auto G19_L2 = compile_static_rules(std::to_array<std::string_view>({
            "ArmyToSpawn"
            }));
        inline constexpr auto G19 = std::to_array<SchemaLevel>({ G19_L0, G19_L1, G19_L2 });

        // Group 20 - ini/livingworldregioneffects.ini
        inline constexpr auto G20_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldRegionEffects"
            }));
        inline constexpr auto G20_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BordersEffect",
            "FilledOwnershipEffect",
            "MouseoverEffectFlareup",
            "MouseoutEffectFlareup",
            "HomeRegionHighlight",
            "RegionSelectionEffect",
            "UnifiedEffect"
            }));
        inline constexpr auto G20_L2 = compile_static_rules(std::to_array<std::string_view>({
            "ColorIntensityControlPoint"
            }));
        inline constexpr auto G20 = std::to_array<SchemaLevel>({ G20_L0, G20_L1, G20_L2 });

        // Group 21 - CreationList
        inline constexpr auto G21_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ObjectCreationList"  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            }));
        inline constexpr auto G21_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CreateObject",  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            "CreateDebris",  // specific to ini/objectcreationlist.ini
            "FireWeapon"  // specific to ini/objectcreationlist.ini
            }));
        inline constexpr auto G21 = std::to_array<SchemaLevel>({ G21_L0, G21_L1 });

        // Group 22 - ini/stances.ini
        inline constexpr auto G22_L0 = compile_static_rules(std::to_array<std::string_view>({
            "StanceTemplate"
            }));
        inline constexpr auto G22_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Stance"
            }));
        inline constexpr auto G22_L2 = compile_static_rules(std::to_array<std::string_view>({
            "MeleeBehavior ="  // multiple. Shadows L2 in Object group
            }));
        inline constexpr auto G22 = std::to_array<SchemaLevel>({ G22_L0, G22_L1, G22_L2 });

        // Group 23 - ini/strategichud.ini
        inline constexpr auto G23_L0 = compile_static_rules(std::to_array<std::string_view>({
            "StrategicHUD"
            }));
        inline constexpr auto G23_L1 = compile_static_rules(std::to_array<std::string_view>({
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
            }));
        inline constexpr auto G23 = std::to_array<SchemaLevel>({ G23_L0, G23_L1 });

        // Group 24 - Weapon
        inline constexpr auto G24_L0 = compile_static_rules(std::to_array<std::string_view>({
            "Weapon"  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            }));
        inline constexpr auto G24_L1 = compile_static_rules(std::to_array<std::string_view>({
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
            }));
        inline constexpr auto G24 = std::to_array<SchemaLevel>({ G24_L0, G24_L1 });

        // Group 25 - windowtransitions.ini
        inline constexpr auto G25_L0 = compile_static_rules(std::to_array<std::string_view>({
            "WindowTransition"
            }));
        inline constexpr auto G25_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Window"
            }));
        inline constexpr auto G25_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Transition"
            }));
        inline constexpr auto G25 = std::to_array<SchemaLevel>({ G25_L0, G25_L1, G25_L2 });

        // Group 26 - ini/default/skirmishaidata.ini
        inline constexpr auto G26_L0 = compile_static_rules(std::to_array<std::string_view>({
            "SkirmishAIData"
            }));
        inline constexpr auto G26_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CombatChainDefinition",
            "BrutalDifficultyCheats",
            "DifficultyTuning"
            }));
        inline constexpr auto G26 = std::to_array<SchemaLevel>({ G26_L0, G26_L1 });

        // Group 27 - also ini/default/skirmishaidata.ini
        inline constexpr auto G27_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ArmyDefinition"
            }));
        inline constexpr auto G27_L1 = compile_static_rules(std::to_array<std::string_view>({
            "AIEconomyAssigment",
            "AIWallNodeAssignment",
            "ArmyMemberDefinition"  // specific to ini/default/skirmishaidata.ini, ini/includes/innaiunitsevil.inc, ini/includes/innaiunitsgood.inc
            }));
        inline constexpr auto G27 = std::to_array<SchemaLevel>({ G27_L0, G27_L1 });

        // Group 28 - RegionCampaign
        inline constexpr auto G28_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldRegionCampaign",  // ini/campaigns/riskcampaign.ini, ini/campaigns/scenarios/wotrtutorial.inc
            "RegionCampain"  // ini/livingworldregions.ini
            }));
        inline constexpr auto G28_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Region",  // multiple
            "LivingWorldPlayerArmy",  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldcityarmies.inc, ini/campaigns/common/livingworldstartingunits.inc
            "ConcurrentRegionBonus"  // multiple
            }));
        inline constexpr auto G28_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Connection",  // multiple
            "RestrictBuildings",  // multiple
            "ArmyEntry"  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldstartingunits.inc
            }));
        inline constexpr auto G28 = std::to_array<SchemaLevel>({ G28_L0, G28_L1, G28_L2 });

        // Group 29 - LivingWorldCampaign
        inline constexpr auto G29_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldCampaign"
            }));
        inline constexpr auto G29_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Scenario",  // few
            "Act",  // few
            "AddPlayer",  // ini/campaigns/scenarios/wotrtutorial.inc
            "Tutorial",  // ini/campaigns/scenarios/wotrtutorial.inc
            "LivingWorldVictoryType"  // ini/campaigns/common/livingworldcapitalvictory.inc, ini/campaigns/common/livingworldvictorytypes.inc
            }));
        inline constexpr auto G29_L2 = compile_static_rules(std::to_array<std::string_view>({
            "PlayerDefeatCondition",  // few
            "TeamDefeatCondition",  // few
            "TeamVictoryCondition",  // few
            "EyeTowerPoints",  // few
            "OwnershipSet",  // few
            "Turn",  // ini/campaigns/scenarios/wotrtutorial.inc
            "SpawnArmy",  // multiple
            "StartingRestriction"  // few
            }));
        inline constexpr auto G29_L3 = compile_static_rules(std::to_array<std::string_view>({
            "SpawnBuildings",  // few
            "SpawnArmies",  // multiple
            "Phase"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G29_L4 = compile_static_rules(std::to_array<std::string_view>({
            "Session"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G29_L5 = compile_static_rules(std::to_array<std::string_view>({
            "TaskAfterAudio"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G29 = std::to_array<SchemaLevel>({
            G29_L0, G29_L1, G29_L2, G29_L3, G29_L4, G29_L5
            });

    } // namespace schema_tables

    /**
     * @brief Unified compile-time .rodata table of SAGE INI/INC structural delimiter rule groups.
     */
    inline constexpr auto BUILTIN_INI_DELIMITER_GROUPS = std::to_array<SchemaGroup>({
        schema_tables::G0,  schema_tables::G1,  schema_tables::G2,  schema_tables::G3,  schema_tables::G4,
        schema_tables::G5,  schema_tables::G6,  schema_tables::G7,  schema_tables::G8,  schema_tables::G9,
        schema_tables::G10, schema_tables::G11, schema_tables::G12, schema_tables::G13, schema_tables::G14,
        schema_tables::G15, schema_tables::G16, schema_tables::G17, schema_tables::G18, schema_tables::G19,
        schema_tables::G20, schema_tables::G21, schema_tables::G22, schema_tables::G23, schema_tables::G24,
        schema_tables::G25, schema_tables::G26, schema_tables::G27, schema_tables::G28, schema_tables::G29
        });

    inline constexpr std::array<SchemaGroup, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUPS =
        BUILTIN_INI_DELIMITER_GROUPS;

    /**
     * @brief Unified compile-time .rodata rule level for SAGE .str category delimiters.
     */
    inline constexpr auto STR_DELIMITER_LEVEL = compile_static_rules(std::to_array<std::string_view>({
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
        }));

    /**
     * @brief Single-level compile-time .rodata group wrapping STR_DELIMITER_LEVEL.
     */
    inline constexpr auto BUILTIN_STR_DELIMITER_GROUP = std::to_array<SchemaLevel>({ STR_DELIMITER_LEVEL });
    inline constexpr std::array<SchemaLevel, 1> STR_DELIMITER_GROUP = BUILTIN_STR_DELIMITER_GROUP;

    namespace detail {

        [[nodiscard]] constexpr bool validate_builtin_schemas() noexcept {
            for (const auto group : BUILTIN_INI_DELIMITER_GROUPS) {
                if (group.empty()) {
                    return false;
                }
                if (group.front().optional || group.back().optional) {
                    return false;
                }
                for (const auto& level : group) {
                    if (!validate_static_level(level)) {
                        return false;
                    }
                }
            }
            return validate_static_level(STR_DELIMITER_LEVEL);
        }

        static_assert(validate_builtin_schemas(), "All built-in schema tables must contain valid delimiter rules.");

    } // namespace detail

} // namespace lotm::ini
