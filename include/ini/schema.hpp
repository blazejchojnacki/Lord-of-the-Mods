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
#include <cstddef>
#include <optional>
#include <string_view>

namespace lotm::ini {

    namespace schema_tables {

        // Group: Single Level
        inline constexpr auto G_SINGLE_LEVEL_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AudioEvent",  // multiple
            "Multisound",  // multiple
            "StreamedSound",  // specific to ini/soundeffects.ini
            "AmbientStream",  // specific to ini/ambientstream.ini, ini/default/ambientstream.ini
            "Animation",  // ini/animation2d.ini - shadows Object L4
            "Armor",  // specific to ini/armor.ini
            "AudioSettings",  // 1 occurance - specific to ini/audiosettings.ini
            "AnimationSoundClientBehaviorGlobalSetting",  // specific to ini/audiosettings.ini
            "ModifierList",  // specific to ini/attributemodifier.ini, ini/includes/campaignmodifier.inc
            "BannerType",  // specific to ini/bannerui.ini
            "ButtonSet",  // 1 occurance - specific to ini/default/buttonsets.ini
            "CommandButton",  // multiple
            "CommandMap",  // specific to ini/commandmap.ini
            "DebugCommandMap",  // specific to ini/commandmapdebug.ini
            "CommandSet",  // multiple
            "ControlBarResizer",  // specific to ini/controlbarresizer.ini
            "DamageFX",  // specific to ini/damagefx.ini
            "DrawGroupInfo",  // specific to ini/drawgroupinfo.ini
            "EmotionNugget",  // specific to ini/emotions.ini
            // environment.ini
            "SkyboxTextureSet",  // specific to ini/environment.ini
            "GlowEffect",  // 1 occurance - specific to ini/environment.ini
            "RingEffect",  // 1 occurance - specific to ini/environment.ini
            "FireEffect",  // 1 occurance - specific to ini/environment.ini
            "CloudEffect",  // 1 occurance - specific to ini/environment.ini
            "ShadowMap",  // specific to ini/environment.ini

            "Fire",  // specific to ini/fire.ini
            "FontDefaultSettings",  // specific to ini/fontsettings.ini
            "FontSubstitution",  // specific to ini/fontsubstitution.ini
            "GameData",  // 5 occurences - ini\default\gamedata.ini, ini\default\water.ini, ini\gamedatadebug.ini, ini\gamedata.ini, ini\object\gamedata.ini
            "StaticGameLOD =",  // specific to ini/gamelod.ini
            "DynamicGameLOD =",  // specific to ini/gamelod.ini
            "AudioLOD =",  // specific to ini/gamelod.ini
            "HouseColor",  // specific to ini/housecolor.ini
            "LightPointLevel",  // 1 occurance - specific to ini/lightpoints.ini
            // LivingWorld
            "AutoResolveArmor",  // shadowed by L2 in Object group. specific to ini/livingworldautoresolvearmor.ini
            "AutoResolveBody",  // specific to ini/livingworldautoresolvebody.ini
            "AutoResolveCombatChain",  // specific to ini/livingworldautoresolvecombatchain.ini
            "AutoResolveHandicapLevel",  // specific to ini/livingworldautoresolvehandicaps.ini
            "AutoResolveReinforcementSchedule",  // specific to ini/livingworldautoresolvereinforcementschedule.ini
            "AutoResolveWeapon",  // shadowed by L2 in Object group. specific to ini/includes/livingwordautoresolveweapons.inc, ini/livingworldautoresolveweapon.ini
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
            "ParticleSystem",  // shadowing L1 in FXList - specific to ini/particlesystem.ini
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
            "Upgrade",  // multiple
            "VictorySystemData",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "FactionVictoryData",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "Video",  // specific to ini/default/video.ini, ini/video.ini
            "WaterSet",  // specific to ini/water.ini
            "WaterTransparency",  // 1 occurance - specific to ini/water.ini
            "WaterTextureList",  // specific to ini/default/watertextures.ini, ini/watertextures.ini
            "Weather",  // 1 occurance - specific to ini/weather.ini
            "WeatherData",  // specific to ini/weather.ini
            "WebpageURL",  // specific to ini/webpages.ini
            "LoadSubsystem",  // specific to ini/default/subsystemlegend.ini, ini/default/subsystemlegendexpansion1.ini
            "Credits",  // supposed to be in ini/credits.ini
            "AptButtonTooltipMap",  // 1 occurance specific to ini/aptbuttontooltipmap.ini
            "CrateData"  // specific to ini/crate.ini, ini/default/crate.ini
            }));
        inline constexpr auto G_SINGLE_LEVEL = std::to_array<SchemaLevel>({ G_SINGLE_LEVEL_L0 });

        // Group: Object
        inline constexpr auto G_OBJECT_L0 = compile_static_rules(std::to_array<std::string_view>({
            "Object",  // shadows L1 LivingWorld
            "ChildObject",  //
            "ObjectReskin"  //
            }));
        inline constexpr auto G_OBJECT_L1 = compile_static_rules(std::to_array<std::string_view>({
            "AddModule",  // specific to ini/object/civilian/civilianunit.ini
            "ReplaceModule",  // multiple
            "InheritableModule"  // specific to ini/default/object.ini
            }));
        inline constexpr auto G_OBJECT_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Draw =",  //
            "Body =",  //
            "ArmorSet",  //
            "WeaponSet",  //
            "LocomotorSet",  //
            "UnitSpecificSounds",  // shadowing L2 Object and crowdresponse
            "Flammability",  //
            "ThreatBreakdown",  //
            "ClientUpdate =",  //
            "ClientBehavior =",  //
            "Behavior =",  //
            "AutoResolveArmor",  // - shadowed by L0 in some files
            "AutoResolveWeapon",  // - shadowed by L0 in some files
            "FormationPreviewDecal",  // few
            "FormationPreviewItemDecal"  // few
            }));
        inline constexpr auto G_OBJECT_L3 = compile_static_rules(std::to_array<std::string_view>({
            "LodOptions =",  //
            "DefaultModelConditionState",  //
            "ModelConditionState =",  //
            "IdleAnimationState",  //
            "AnimationState =",  //
            "TransitionState =",  //
            "SoundState =",  //
            "ProductionModifier",  //
            "FireWeaponNugget",  //
            "InvisibilityNugget",  //
            "FloodMember",  //
            "SoundUpgrade =",  //
            "Turret",  //
            "ReplaceObject",  // specific to ini/object/createahero/createaheropowers.inc
            "DecalTemplate",  // few
            "GridDecalTemplate",  // 1 occurance - specific to ini/object/system/system.ini
            "MeleeBehavior =",  // multiple. Shadows L2 in Stance group
            "= OVERRIDE",  // multiple - structured value delimiter (only: AddEmotion = OVERRIDE)
            "= FCurve"  // specific to ini/object/system/system.ini - structured value delimiter (among others: Angle = FCurve)
            }));
        inline constexpr auto G_OBJECT_L4 = compile_static_rules(std::to_array<std::string_view>({
            "Animation =",  // shadows single level delimiter
            "UnitSpecificSounds"  // few. Shadowed by Object L2 and crowdresonse L2
            }));
        inline constexpr auto G_OBJECT = std::to_array<SchemaLevel>({
            G_OBJECT_L0,
            { G_OBJECT_L1, true },
            G_OBJECT_L2,
            G_OBJECT_L3,
            G_OBJECT_L4
            });

        // Group: FXParticleSystem
        inline constexpr auto G_FX_PARTICLE_SYSTEM_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FXParticleSystem"  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Draw =",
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
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM = std::to_array<SchemaLevel>({
            G_FX_PARTICLE_SYSTEM_L0, G_FX_PARTICLE_SYSTEM_L1
            });

        // Group: FXList
        inline constexpr auto G_FX_LIST_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FXList"  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_LIST_L1 = compile_static_rules(std::to_array<std::string_view>({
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
            "AttachedModel",  // specific to ini/fxlist.ini
            "Sound"  // specific to ini/fxlist.ini, ini/largegroupaudio.ini (shadow G_LARGE_GROUP_AUDIO)
            }));
        inline constexpr auto G_FX_LIST = std::to_array<SchemaLevel>({
            G_FX_LIST_L0, G_FX_LIST_L1
            });

        // Group: AwardSystem (awardsystem.ini)
        inline constexpr auto G_AWARD_SYSTEM_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AwardSystem"
            }));
        inline constexpr auto G_AWARD_SYSTEM_L1 = compile_static_rules(std::to_array<std::string_view>({
            "ObjectAward",
            "ThingStat"
            }));
        inline constexpr auto G_AWARD_SYSTEM_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Trigger"
            }));
        inline constexpr auto G_AWARD_SYSTEM = std::to_array<SchemaLevel>({
            G_AWARD_SYSTEM_L0, G_AWARD_SYSTEM_L1, G_AWARD_SYSTEM_L2
            });

        // Group: ControlBarScheme (controlbarscheme.ini, default/controlbarscheme.ini)
        inline constexpr auto G_CONTROL_BAR_SCHEME_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ControlBarScheme"
            }));
        inline constexpr auto G_CONTROL_BAR_SCHEME_L1 = compile_static_rules(std::to_array<std::string_view>({
            "ImagePart"
            }));
        inline constexpr auto G_CONTROL_BAR_SCHEME = std::to_array<SchemaLevel>({
            G_CONTROL_BAR_SCHEME_L0, G_CONTROL_BAR_SCHEME_L1
            });

        // Group: CreateAHeroSystem (createaherosystem.ini)
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L0 = compile_static_rules(std::to_array<std::string_view>({
            "CreateAHeroSystem"
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CreateAHeroBlingBinder",
            "CreateAHeroBling",  // specific to ini/createaherosystemappearancebling.inc, ini/createaherosystemattributes.inc, ini/createaherosystemweapons.inc
            "CreateAHeroClass"
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L2 = compile_static_rules(std::to_array<std::string_view>({
            "SubClass"
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L3 = compile_static_rules(std::to_array<std::string_view>({
            "Attribute",
            "ViewInfo"
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM = std::to_array<SchemaLevel>({
            G_CREATE_A_HERO_SYSTEM_L0, G_CREATE_A_HERO_SYSTEM_L1, G_CREATE_A_HERO_SYSTEM_L2, G_CREATE_A_HERO_SYSTEM_L3
            });

        // Group: CrowdResponse (crowdresponse.ini)
        inline constexpr auto G_CROWD_RESPONSE_L0 = compile_static_rules(std::to_array<std::string_view>({
            "CrowdResponse"
            }));
        inline constexpr auto G_CROWD_RESPONSE_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Threshold"
            }));
        inline constexpr auto G_CROWD_RESPONSE_L2 = compile_static_rules(std::to_array<std::string_view>({
            "UnitSpecificSounds"  // shadowed by Object L2 and L4
            }));
        inline constexpr auto G_CROWD_RESPONSE = std::to_array<SchemaLevel>({
            G_CROWD_RESPONSE_L0, G_CROWD_RESPONSE_L1, G_CROWD_RESPONSE_L2
            });

        // Group: EVA (ini/default/eva.ini, ini/eva.ini)
        inline constexpr auto G_EVA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "PredefinedEvaEvent",
            "NewEvaEvent",
            "MiscEvaData"
            }));
        inline constexpr auto G_EVA_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SideSound"
            }));
        inline constexpr auto G_EVA = std::to_array<SchemaLevel>({
            G_EVA_L0, G_EVA_L1
            });

        // Group: ExperienceLevels (experiencelevels)
        inline constexpr auto G_EXPERIENCE_LEVELS_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ExperienceScalarTable",  // specific to ini/experiencelevels.ini
            "ExperienceLevel"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G_EXPERIENCE_LEVELS_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SelectionDecal"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G_EXPERIENCE_LEVELS = std::to_array<SchemaLevel>({
            G_EXPERIENCE_LEVELS_L0, G_EXPERIENCE_LEVELS_L1
            });

        // Group: FireLogicSystem (firelogicsystem.ini)
        inline constexpr auto G_FIRE_LOGIC_SYSTEM_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FireLogicSystem"
            }));
        inline constexpr auto G_FIRE_LOGIC_SYSTEM_L1 = compile_static_rules(std::to_array<std::string_view>({
            "TerrainCellType"
            }));
        inline constexpr auto G_FIRE_LOGIC_SYSTEM = std::to_array<SchemaLevel>({
            G_FIRE_LOGIC_SYSTEM_L0, G_FIRE_LOGIC_SYSTEM_L1
            });

        // Group: FormationAssistant (formationassistant.ini)
        inline constexpr auto G_FORMATION_ASSISTANT_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FormationAssistant"
            }));
        inline constexpr auto G_FORMATION_ASSISTANT_L1 = compile_static_rules(std::to_array<std::string_view>({
            "UnitDefinition",
            "FormationTemplate",
            "FormationSelection"
            }));
        inline constexpr auto G_FORMATION_ASSISTANT_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Rows"
            }));
        inline constexpr auto G_FORMATION_ASSISTANT = std::to_array<SchemaLevel>({
            G_FORMATION_ASSISTANT_L0, G_FORMATION_ASSISTANT_L1, G_FORMATION_ASSISTANT_L2
            });

        // Group: InGameNotificationBox (ingamenotificationbox.ini)
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX_L0 = compile_static_rules(std::to_array<std::string_view>({
            "InGameNotificationBox"
            }));
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX_L1 = compile_static_rules(std::to_array<std::string_view>({
            "NotificationType"
            }));
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX = std::to_array<SchemaLevel>({
            G_IN_GAME_NOTIFICATION_BOX_L0, G_IN_GAME_NOTIFICATION_BOX_L1
            });

        // Group: InGameUI (ini/includes/ingameui.inc, ini/ingameui.ini)
        inline constexpr auto G_IN_GAME_UI_L0 = compile_static_rules(std::to_array<std::string_view>({
            "InGameUI"
            }));
        inline constexpr auto G_IN_GAME_UI_L1 = compile_static_rules(std::to_array<std::string_view>({
            "RadiusCursorTemplate ="
            }));
        inline constexpr auto G_IN_GAME_UI = std::to_array<SchemaLevel>({
            G_IN_GAME_UI_L0, G_IN_GAME_UI_L1
            });

        // Group: LargeGroupAudio (ini/largegroupaudio.ini)
        inline constexpr auto G_LARGE_GROUP_AUDIO_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LargeGroupAudioMap",
            "LargeGroupAudioUnusedKnownKeys"
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Sound"  // specific to ini/fxlist.ini (shadow FXList), ini/largegroupaudio.ini - most utterances: key-value in eva.ini
                     // in largegroupaudio.ini is delimiter followed by key-value
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO = std::to_array<SchemaLevel>({
            G_LARGE_GROUP_AUDIO_L0, G_LARGE_GROUP_AUDIO_L1
            });

        // Group: ObjectCreationList
        inline constexpr auto G_OBJECT_CREATION_LIST_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ObjectCreationList"  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            }));
        inline constexpr auto G_OBJECT_CREATION_LIST_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CreateObject",  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            "CreateDebris",  // specific to ini/objectcreationlist.ini
            "FireWeapon"  // specific to ini/objectcreationlist.ini
            }));
        inline constexpr auto G_OBJECT_CREATION_LIST = std::to_array<SchemaLevel>({
            G_OBJECT_CREATION_LIST_L0, G_OBJECT_CREATION_LIST_L1
            });

        // Group: Stances (ini/stances.ini)
        inline constexpr auto G_STANCES_L0 = compile_static_rules(std::to_array<std::string_view>({
            "StanceTemplate"
            }));
        inline constexpr auto G_STANCES_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Stance"
            }));
        inline constexpr auto G_STANCES_L2 = compile_static_rules(std::to_array<std::string_view>({
            "MeleeBehavior ="  // multiple. Shadows L3 in Object group
            }));
        inline constexpr auto G_STANCES = std::to_array<SchemaLevel>({
            G_STANCES_L0, G_STANCES_L1, G_STANCES_L2
            });

        // Group: StrategicHUD (ini/strategichud.ini)
        inline constexpr auto G_STRATEGIC_HUD_L0 = compile_static_rules(std::to_array<std::string_view>({
            "StrategicHUD"
            }));
        inline constexpr auto G_STRATEGIC_HUD_L1 = compile_static_rules(std::to_array<std::string_view>({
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
        inline constexpr auto G_STRATEGIC_HUD = std::to_array<SchemaLevel>({
            G_STRATEGIC_HUD_L0, G_STRATEGIC_HUD_L1
            });

        // Group: Weapon
        inline constexpr auto G_WEAPON_L0 = compile_static_rules(std::to_array<std::string_view>({
            "Weapon"  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            }));
        inline constexpr auto G_WEAPON_L1 = compile_static_rules(std::to_array<std::string_view>({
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
        inline constexpr auto G_WEAPON = std::to_array<SchemaLevel>({
            G_WEAPON_L0, G_WEAPON_L1
            });

        // Group: WindowTransition (windowtransitions.ini)
        inline constexpr auto G_WINDOW_TRANSITION_L0 = compile_static_rules(std::to_array<std::string_view>({
            "WindowTransition"
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Window"
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Transition ="
            }));
        inline constexpr auto G_WINDOW_TRANSITION = std::to_array<SchemaLevel>({
            G_WINDOW_TRANSITION_L0, G_WINDOW_TRANSITION_L1, G_WINDOW_TRANSITION_L2
            });

        // Group: AIData (ini/aidata.ini, ini/default/aidata.ini)
        inline constexpr auto G_AI_DATA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AIData"
            }));
        inline constexpr auto G_AI_DATA_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SideInfo",
            "SkirmishBuildList",
            "AttackPriority"
            }));
        inline constexpr auto G_AI_DATA_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Structure"
            }));
        inline constexpr auto G_AI_DATA = std::to_array<SchemaLevel>({
            G_AI_DATA_L0, G_AI_DATA_L1, G_AI_DATA_L2
            });

        // Group: SkirmishAIData (ini/default/skirmishaidata.ini)
        inline constexpr auto G_SKIRMISH_AI_DATA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "SkirmishAIData",
            "AIDozerAssignment",  // no sublevels
            "AIBase",  // no sublevels - also in multiple .inc
            "ArmyDefinition"
            }));
        inline constexpr auto G_SKIRMISH_AI_DATA_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CombatChainDefinition",
            "BrutalDifficultyCheats",
            "DifficultyTuning",
            "AIEconomyAssigment",
            "AIWallNodeAssignment",
            "ArmyMemberDefinition"  // specific to ini/default/skirmishaidata.ini, ini/includes/innaiunitsevil.inc, ini/includes/innaiunitsgood.inc
            }));
        inline constexpr auto G_SKIRMISH_AI_DATA = std::to_array<SchemaLevel>({
            G_SKIRMISH_AI_DATA_L0, G_SKIRMISH_AI_DATA_L1
            });

        // Group: ArmySummaryDescription (armysummarydescription.ini)
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ArmySummaryDescription"
            }));
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION_L1 = compile_static_rules(std::to_array<std::string_view>({
            "UnitCategory"
            }));
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION = std::to_array<SchemaLevel>({
            G_ARMY_SUMMARY_DESCRIPTION_L0, G_ARMY_SUMMARY_DESCRIPTION_L1
            });

        // Group: LivingWorld
        inline constexpr auto G_LIVING_WORLD_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldMapInfo",  // specific to ini/livingworld.ini
            "LivingWorldArmyIcon",  // multiple
            "LivingWorldSound",  // specific to ini/livingworld.ini
            "LivingWorldObject",  // specific to ini/livingworld.ini
            "LivingWorldAnimObject",  // specific to ini/livingworld.ini, ini/livingworldteststructures.ini
            "LivingWorldAITemplate",  // 1 occurance - specific to ini/livingworldaitemplate.ini
            "LivingWorldBuildingIcon",  // specific to ini/livingworldbuildingicons.ini
            "LivingWorldBuildPlotIcon"  // specific to ini/livingworldbuildploticons.ini
            }));
        inline constexpr auto G_LIVING_WORLD_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Object"  // LivingWorld specific - shadowing L0 Object
            }));
        inline constexpr auto G_LIVING_WORLD = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_L0, G_LIVING_WORLD_L1
            });

        // Group: AutoResolveLeadership (ini/livingworldautoresolveleadership.ini)
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AutoResolveLeadership"
            }));
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BonusForLevel"
            }));
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP = std::to_array<SchemaLevel>({
            G_AUTO_RESOLVE_LEADERSHIP_L0, G_AUTO_RESOLVE_LEADERSHIP_L1
            });

        // Group: LivingWorldAutoResolveBonus (ini/livingworldautoresolve...)
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldAutoResolveResourceBonus",  // ini/livingworldautoresolveresourcebonus.ini
            "LivingWorldAutoResolveSciencePurchasePointBonus"  // ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Bonus"  // ini/livingworldautoresolveresourcebonus.ini, ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L0, G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L1
            });

        // Group: LivingWorldBuilding (ini/livingworldbuildings.ini)
        inline constexpr auto G_LIVING_WORLD_BUILDING_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldBuilding"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BuildingNugget"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L2 = compile_static_rules(std::to_array<std::string_view>({
            "ArmyToSpawn"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_BUILDING_L0, G_LIVING_WORLD_BUILDING_L1, G_LIVING_WORLD_BUILDING_L2
            });

        // Group: LivingWorldRegionEffects (ini/livingworldregioneffects.ini)
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldRegionEffects"
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BordersEffect",
            "FilledOwnershipEffect",
            "MouseoverEffectFlareup",
            "MouseoutEffectFlareup",
            "HomeRegionHighlight",
            "RegionSelectionEffect",
            "UnifiedEffect"
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L2 = compile_static_rules(std::to_array<std::string_view>({
            "ColorIntensityControlPoint"
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_REGION_EFFECTS_L0, G_LIVING_WORLD_REGION_EFFECTS_L1, G_LIVING_WORLD_REGION_EFFECTS_L2
            });

        // Group: LivingWorldCampaign
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldCampaign"
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Scenario",  // few
            "Act",  // few
            "AddPlayer",  // ini/campaigns/scenarios/wotrtutorial.inc
            "Tutorial",  // ini/campaigns/scenarios/wotrtutorial.inc
            "LivingWorldVictoryType"  // ini/campaigns/common/livingworldcapitalvictory.inc, ini/campaigns/common/livingworldvictorytypes.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L2 = compile_static_rules(std::to_array<std::string_view>({
            "PlayerDefeatCondition",  // few
            "TeamDefeatCondition",  // few
            "TeamVictoryCondition",  // few
            "EyeTowerPoints",  // few
            "OwnershipSet",  // few
            "Turn",  // ini/campaigns/scenarios/wotrtutorial.inc
            "SpawnArmy",  // multiple
            "StartingRestriction"  // few
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L3 = compile_static_rules(std::to_array<std::string_view>({
            "SpawnBuildings",  // few
            "SpawnArmies",  // multiple
            "Phase"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L4 = compile_static_rules(std::to_array<std::string_view>({
            "Session"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L5 = compile_static_rules(std::to_array<std::string_view>({
            "TaskAfterAudio"  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_CAMPAIGN_L0,
            G_LIVING_WORLD_CAMPAIGN_L1,
            G_LIVING_WORLD_CAMPAIGN_L2,
            G_LIVING_WORLD_CAMPAIGN_L3,
            G_LIVING_WORLD_CAMPAIGN_L4,
            G_LIVING_WORLD_CAMPAIGN_L5
            });

        // Group: RegionCampaign
        inline constexpr auto G_REGION_CAMPAIGN_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldRegionCampaign",  // ini/campaigns/riskcampaign.ini, ini/campaigns/scenarios/wotrtutorial.inc
            "RegionCampain"  // ini/livingworldregions.ini
            }));
        inline constexpr auto G_REGION_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Region",  // multiple
            "LivingWorldPlayerArmy",  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldcityarmies.inc, ini/campaigns/common/livingworldstartingunits.inc
            "ConcurrentRegionBonus"  // multiple
            }));
        inline constexpr auto G_REGION_CAMPAIGN_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Connection",  // multiple
            "RestrictBuildings",  // multiple
            "ArmyEntry"  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldstartingunits.inc
            }));
        inline constexpr auto G_REGION_CAMPAIGN = std::to_array<SchemaLevel>({
            G_REGION_CAMPAIGN_L0, G_REGION_CAMPAIGN_L1, G_REGION_CAMPAIGN_L2
            });

        // Group: LinearCampaign (ini/linearcampaign.ini, ini/linearcampaignexpansion1.ini)
        inline constexpr auto G_LINEAR_CAMPAIGN_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LinearCampaign"
            }));
        inline constexpr auto G_LINEAR_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Mission"
            }));
        inline constexpr auto G_LINEAR_CAMPAIGN = std::to_array<SchemaLevel>({
            G_LINEAR_CAMPAIGN_L0, G_LINEAR_CAMPAIGN_L1
            });

    } // namespace schema_tables

    /**
     * @brief Unified compile-time .rodata table of SAGE INI/INC structural delimiter rule groups.
     */
    inline constexpr auto BUILTIN_INI_DELIMITER_GROUPS = std::to_array<SchemaGroup>({
        schema_tables::G_SINGLE_LEVEL,
        schema_tables::G_OBJECT,
        schema_tables::G_FX_PARTICLE_SYSTEM,
        schema_tables::G_FX_LIST,
        schema_tables::G_AWARD_SYSTEM,
        schema_tables::G_CONTROL_BAR_SCHEME,
        schema_tables::G_CREATE_A_HERO_SYSTEM,
        schema_tables::G_CROWD_RESPONSE,
        schema_tables::G_EVA,
        schema_tables::G_EXPERIENCE_LEVELS,
        schema_tables::G_FIRE_LOGIC_SYSTEM,
        schema_tables::G_FORMATION_ASSISTANT,
        schema_tables::G_IN_GAME_NOTIFICATION_BOX,
        schema_tables::G_IN_GAME_UI,
        schema_tables::G_LARGE_GROUP_AUDIO,
        schema_tables::G_OBJECT_CREATION_LIST,
        schema_tables::G_STANCES,
        schema_tables::G_STRATEGIC_HUD,
        schema_tables::G_WEAPON,
        schema_tables::G_WINDOW_TRANSITION,
        schema_tables::G_AI_DATA,
        schema_tables::G_SKIRMISH_AI_DATA,
        schema_tables::G_ARMY_SUMMARY_DESCRIPTION,
        schema_tables::G_LIVING_WORLD,
        schema_tables::G_AUTO_RESOLVE_LEADERSHIP,
        schema_tables::G_LIVING_WORLD_AUTO_RESOLVE_BONUS,
        schema_tables::G_LIVING_WORLD_BUILDING,
        schema_tables::G_LIVING_WORLD_REGION_EFFECTS,
        schema_tables::G_LIVING_WORLD_CAMPAIGN,
        schema_tables::G_REGION_CAMPAIGN,
        schema_tables::G_LINEAR_CAMPAIGN
        });

    inline constexpr std::array<SchemaGroup, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUPS =
        BUILTIN_INI_DELIMITER_GROUPS;

    /**
     * @brief Canonical PascalCase names corresponding 1-to-1 with BUILTIN_INI_DELIMITER_GROUPS.
     */
    inline constexpr std::array<std::string_view, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUP_NAMES = {
        "SingleLevel",
        "Object",
        "FXParticleSystem",
        "FXList",
        "AwardSystem",
        "ControlBarScheme",
        "CreateAHeroSystem",
        "CrowdResponse",
        "EVA",
        "ExperienceLevels",
        "FireLogicSystem",
        "FormationAssistant",
        "InGameNotificationBox",
        "InGameUI",
        "LargeGroupAudio",
        "ObjectCreationList",
        "Stances",
        "StrategicHUD",
        "Weapon",
        "WindowTransition",
        "AIData",
        "SkirmishAIData",
        "ArmySummaryDescription",
        "LivingWorld",
        "AutoResolveLeadership",
        "LivingWorldAutoResolveBonus",
        "LivingWorldBuilding",
        "LivingWorldRegionEffects",
        "LivingWorldCampaign",
        "RegionCampaign",
        "LinearCampaign"
    };

    static_assert([]() constexpr noexcept {
        for (std::size_t i = 0; i < INI_DELIMITER_GROUP_NAMES.size(); ++i) {
            if (INI_DELIMITER_GROUP_NAMES[i].empty()) {
                return false;
            }
            for (std::size_t j = i + 1; j < INI_DELIMITER_GROUP_NAMES.size(); ++j) {
                if (INI_DELIMITER_GROUP_NAMES[i] == INI_DELIMITER_GROUP_NAMES[j]) {
                    return false;
                }
            }
        }
        return true;
    }(), "All built-in INI schema group names must be non-empty and unique.");

    /**
     * @brief Resolves the built-in index of a compile-time schema group table without hardcoding numeric offsets.
     */
    [[nodiscard]] constexpr std::optional<std::size_t> find_builtin_group_index(SchemaGroup target) noexcept {
        for (std::size_t i = 0; i < BUILTIN_INI_DELIMITER_GROUPS.size(); ++i) {
            if (BUILTIN_INI_DELIMITER_GROUPS[i].data() == target.data() &&
                BUILTIN_INI_DELIMITER_GROUPS[i].size() == target.size()) {
                return i;
            }
        }
        return std::nullopt;
    }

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
        "CP",  // seems unused in AotR10
        "Award",
        "CLAN",
        "Version"
        }));

    /**
     * @brief Single-level compile-time .rodata group wrapping STR_DELIMITER_LEVEL.
     */
    inline constexpr auto BUILTIN_STR_DELIMITER_GROUP = std::to_array<SchemaLevel>({ STR_DELIMITER_LEVEL });
    inline constexpr std::array<SchemaLevel, 1> STR_DELIMITER_GROUP = BUILTIN_STR_DELIMITER_GROUP;
    inline constexpr std::string_view STR_DELIMITER_GROUP_NAME = "StrSchema";
    static_assert(!STR_DELIMITER_GROUP_NAME.empty(), "Built-in STR schema name must be non-empty.");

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
