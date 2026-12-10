/**
 * @file include/ini/schema.hpp
 * @brief Compile-time .rodata delimiter group and level tables for SAGE .ini and .inc schemas.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include "ini/delimiter_group.hpp"

#include <array>
#include <cstddef>
#include <optional>
#include <string_view>

namespace lotm::ini {

    namespace schema_tables {

        // Group: Single Level
        inline constexpr auto G_SINGLE_LEVEL_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AudioEvent <arg>",  // multiple
            "Multisound <arg>",  // multiple
            "StreamedSound <arg>",  // specific to ini/soundeffects.ini
            "AmbientStream <arg>",  // specific to ini/ambientstream.ini, ini/default/ambientstream.ini
            "Animation <arg>",  // ini/animation2d.ini - shadows Object L4
            "Armor <arg>",  // specific to ini/armor.ini
            "AudioSettings",  // 1 occurance - specific to ini/audiosettings.ini
            "AnimationSoundClientBehaviorGlobalSetting",  // specific to ini/audiosettings.ini
            "ModifierList <arg>",  // specific to ini/attributemodifier.ini, ini/includes/campaignmodifier.inc
            "BannerType <arg>",  // specific to ini/bannerui.ini
            "ButtonSet <arg>",  // 1 occurance - specific to ini/default/buttonsets.ini
            "CommandButton <arg>",  // multiple
            "CommandMap <arg>",  // specific to ini/commandmap.ini
            "DebugCommandMap <arg>",  // specific to ini/commandmapdebug.ini
            "CommandSet <arg>",  // multiple
            "ControlBarResizer <arg> <arg>",  // specific to ini/controlbarresizer.ini
            "DamageFX <arg>",  // specific to ini/damagefx.ini
            "DrawGroupInfo",  // specific to ini/drawgroupinfo.ini
            "EmotionNugget <arg>",  // specific to ini/emotions.ini
            // environment.ini
            "SkyboxTextureSet <arg>",  // specific to ini/environment.ini
            "GlowEffect",  // 1 occurance - specific to ini/environment.ini
            "RingEffect",  // 1 occurance - specific to ini/environment.ini
            "FireEffect",  // 1 occurance - specific to ini/environment.ini
            "CloudEffect",  // 1 occurance - specific to ini/environment.ini
            "ShadowMap",  // specific to ini/environment.ini

            "Fire",  // specific to ini/fire.ini
            "FontDefaultSettings <arg>",  // specific to ini/fontsettings.ini
            "FontSubstitution <arg>",  // specific to ini/fontsubstitution.ini
            "GameData",  // 5 occurences - ini\default\gamedata.ini, ini\default\water.ini, ini\gamedatadebug.ini, ini\gamedata.ini, ini\object\gamedata.ini
            "StaticGameLOD = <arg>",  // specific to ini/gamelod.ini
            "DynamicGameLOD = <arg>",  // specific to ini/gamelod.ini
            "AudioLOD = <arg>",  // specific to ini/gamelod.ini
            "HouseColor",  // specific to ini/housecolor.ini
            "LightPointLevel <arg>",  // 1 occurance - specific to ini/lightpoints.ini
            // LivingWorld
            "AutoResolveArmor <arg>",  // shadowed by L2 in Object group. specific to ini/livingworldautoresolvearmor.ini
            "AutoResolveBody <arg>",  // specific to ini/livingworldautoresolvebody.ini
            "AutoResolveCombatChain <arg>",  // specific to ini/livingworldautoresolvecombatchain.ini
            "AutoResolveHandicapLevel",  // specific to ini/livingworldautoresolvehandicaps.ini
            "AutoResolveReinforcementSchedule <arg>",  // specific to ini/livingworldautoresolvereinforcementschedule.ini
            "AutoResolveWeapon <arg>",  // shadowed by L2 in Object group. specific to ini/includes/livingwordautoresolveweapons.inc, ini/livingworldautoresolveweapon.ini
            "LivingWorldPlayerTemplate <arg>",  // specific to ini/livingworldplayers.ini

            "Locomotor <arg>",  // specific to ini/locomotor.ini, ini/object/modcinematic/cinematiclocomotor.ini
            "MappedImage <arg>",  // multiple
            "MeshNameMatches <arg>",  // specific to ini/meshinstancingmanager.ini
            "MiscAudio",  // 1 occurance - specific to ini/miscaudio.ini
            "Mouse",  // 1 occurance - specific to ini/mouse.ini
            "MouseCursor <arg>",  // specific to ini/mouse.ini
            "OnlineChatColors",  // specific to ini/multiplayer.ini
            "MultiplayerSettings",  // specific to ini/default/multiplayer.ini, ini/multiplayer.ini
            "MultiplayerColor <arg>",  // specific to ini/multiplayer.ini
            "MusicTrack <arg>",  // specific to ini/default/music.ini, ini/music.ini
            "OptionGroup <arg>",  // specific to ini/optionregistry.ini
            "ParticleSystem <arg>",  // shadowing L1 in FXList - specific to ini/particlesystem.ini
            "Pathfinder",  // 1 occurance - specific to ini/pathfinder.ini
            "PlayerAIType <arg>",  // specific to ini/playeraitypes.ini
            "PlayerTemplate <arg>",  // specific to ini/playertemplate.ini
            "Rank <arg>",  // specific to ini/rank.ini
            "Bridge <arg>",  // specific to ini/roads.ini
            "Road <arg>",  // specific to ini/roads.ini
            "ShellMenuScheme <arg>",  // 1 occurance - specific to ini/shellmenuscheme.ini
            "Science <arg>",  // specific to ini/science.ini
            "ScoredKillEvaAnnouncer <arg>",  // specific to ini/scoredkillevaannouncer.ini
            "SpecialPower <arg>",  // specific to ini/createaherospecialpowers.ini, ini/default/specialpower.ini, ini/specialpower.ini
            "DialogEvent <arg>",  // specific to ini/default/speech.ini, ini/speech.ini
            "Terrain <arg>",  // specific to ini/default/terrain.ini, ini/terrain.ini
            "Upgrade <arg>",  // multiple
            "VictorySystemData <arg>",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "FactionVictoryData <arg>",  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            "Video <arg>",  // specific to ini/default/video.ini, ini/video.ini
            "WaterSet <arg>",  // specific to ini/water.ini
            "WaterTransparency",  // 1 occurance - specific to ini/water.ini
            "WaterTextureList <arg>",  // specific to ini/default/watertextures.ini, ini/watertextures.ini
            "Weather",  // 1 occurance - specific to ini/weather.ini
            "WeatherData <arg>",  // specific to ini/weather.ini
            "WebpageURL <arg>",  // specific to ini/webpages.ini
            "LoadSubsystem <arg>",  // specific to ini/default/subsystemlegend.ini, ini/default/subsystemlegendexpansion1.ini
            "Credits",  // supposed to be in ini/credits.ini
            "AptButtonTooltipMap",  // 1 occurance specific to ini/aptbuttontooltipmap.ini
            "CrateData <arg>"  // specific to ini/crate.ini, ini/default/crate.ini
            }));
        inline constexpr auto G_SINGLE_LEVEL = std::to_array<SchemaLevel>({ G_SINGLE_LEVEL_L0 });

        // Group: Object
        inline constexpr auto G_OBJECT_L0 = compile_static_rules(std::to_array<std::string_view>({
            "Object <arg>",  // shadows L1 LivingWorld
            "ChildObject <arg> <arg>",  //
            "ObjectReskin <arg> <arg>"  //
            }));
        inline constexpr auto G_OBJECT_L1 = compile_static_rules(std::to_array<std::string_view>({
            "AddModule",  // specific to ini/object/civilian/civilianunit.ini
            "ReplaceModule <arg>",  // multiple
            "InheritableModule"  // specific to ini/default/object.ini
            }));
        inline constexpr auto G_OBJECT_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Draw = <arg> <arg>",  //
            "Body = <arg> <arg>",  //
            "ArmorSet",  //
            "WeaponSet",  //
            "LocomotorSet",  //
            "UnitSpecificSounds",  // shadowing L2 Object and crowdresponse
            "Flammability",  //
            "ThreatBreakdown <arg>",  //
            "ClientUpdate = <arg> <arg>",  //
            "ClientBehavior = <arg> <arg>",  //
            "Behavior = <arg> <arg>",  //
            "AutoResolveArmor",  // - shadowed by L0 in some files
            "AutoResolveWeapon",  // - shadowed by L0 in some files
            "FormationPreviewDecal",  // few
            "FormationPreviewItemDecal"  // few
            }));
        inline constexpr auto G_OBJECT_L3 = compile_static_rules(std::to_array<std::string_view>({
            "LodOptions = <arg>",  //
            "DefaultModelConditionState",  //
            "ModelConditionState = <*>",  //
            "IdleAnimationState",  //
            "AnimationState = <*>",  //
            "TransitionState = <*>",  //
            "SoundState = <arg>",  //
            "ProductionModifier",  //
            "FireWeaponNugget",  //
            "InvisibilityNugget",  //
            "FloodMember",  //
            "SoundUpgrade = <*>",  //
            "Turret",  //
            "ReplaceObject",  // specific to ini/object/createahero/createaheropowers.inc
            "DecalTemplate",  // few
            "GridDecalTemplate",  // 1 occurance - specific to ini/object/system/system.ini
            "MeleeBehavior = <arg>",  // multiple. Shadows L2 in Stance group
            "= OVERRIDE <arg>",  // multiple - structured value delimiter (only: AddEmotion = OVERRIDE)
            "= FCurve"  // specific to ini/object/system/system.ini - structured value delimiter (among others: Angle = FCurve)
            }));
        inline constexpr auto G_OBJECT_L4 = compile_static_rules(std::to_array<std::string_view>({
            "Animation = <*>",  // shadows single level delimiter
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
            "FXParticleSystem <arg>"  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Draw = <arg>",
            "Alpha = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Update = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Physics = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "EmissionVelocity = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "EmissionVolume = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Event = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Emitter = <arg>",  // specific to ini/fxparticlesystemcustom.ini
            "Wind = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini
            "System",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            "Color = <arg>",  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM = std::to_array<SchemaLevel>({
            G_FX_PARTICLE_SYSTEM_L0, G_FX_PARTICLE_SYSTEM_L1
            });

        // Group: FXList
        inline constexpr auto G_FX_LIST_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FXList <arg>"  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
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
            "ControlBarScheme <arg>"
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
            "CrowdResponse <arg>"
            }));
        inline constexpr auto G_CROWD_RESPONSE_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Threshold <arg>"
            }));
        inline constexpr auto G_CROWD_RESPONSE_L2 = compile_static_rules(std::to_array<std::string_view>({
            "UnitSpecificSounds"  // shadowed by Object L2 and L4
            }));
        inline constexpr auto G_CROWD_RESPONSE = std::to_array<SchemaLevel>({
            G_CROWD_RESPONSE_L0, G_CROWD_RESPONSE_L1, G_CROWD_RESPONSE_L2
            });

        // Group: EVA (ini/default/eva.ini, ini/eva.ini)
        inline constexpr auto G_EVA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "PredefinedEvaEvent <arg>",
            "NewEvaEvent <arg>",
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
            "ExperienceScalarTable <arg>",  // specific to ini/experiencelevels.ini
            "ExperienceLevel <arg>"  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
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
            "TerrainCellType <arg>"
            }));
        inline constexpr auto G_FIRE_LOGIC_SYSTEM = std::to_array<SchemaLevel>({
            G_FIRE_LOGIC_SYSTEM_L0, G_FIRE_LOGIC_SYSTEM_L1
            });

        // Group: FormationAssistant (formationassistant.ini)
        inline constexpr auto G_FORMATION_ASSISTANT_L0 = compile_static_rules(std::to_array<std::string_view>({
            "FormationAssistant"
            }));
        inline constexpr auto G_FORMATION_ASSISTANT_L1 = compile_static_rules(std::to_array<std::string_view>({
            "UnitDefinition <arg>",
            "FormationTemplate <arg>",
            "FormationSelection <arg>"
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
            "NotificationType <arg>"
            }));
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX = std::to_array<SchemaLevel>({
            G_IN_GAME_NOTIFICATION_BOX_L0, G_IN_GAME_NOTIFICATION_BOX_L1
            });

        // Group: InGameUI (ini/includes/ingameui.inc, ini/ingameui.ini)
        inline constexpr auto G_IN_GAME_UI_L0 = compile_static_rules(std::to_array<std::string_view>({
            "InGameUI"
            }));
        inline constexpr auto G_IN_GAME_UI_L1 = compile_static_rules(std::to_array<std::string_view>({
            "RadiusCursorTemplate = <arg>"
            }));
        inline constexpr auto G_IN_GAME_UI = std::to_array<SchemaLevel>({
            G_IN_GAME_UI_L0, G_IN_GAME_UI_L1
            });

        // Group: LargeGroupAudio (ini/largegroupaudio.ini)
        inline constexpr auto G_LARGE_GROUP_AUDIO_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LargeGroupAudioMap <arg>",
            "LargeGroupAudioUnusedKnownKeys"
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Sound <*>"  // specific to ini/fxlist.ini (shadow FXList), ini/largegroupaudio.ini - most utterances: key-value in eva.ini
                                     // in largegroupaudio.ini is delimiter followed by key-value
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO = std::to_array<SchemaLevel>({
            G_LARGE_GROUP_AUDIO_L0, G_LARGE_GROUP_AUDIO_L1
            });

        // Group: ObjectCreationList
        inline constexpr auto G_OBJECT_CREATION_LIST_L0 = compile_static_rules(std::to_array<std::string_view>({
            "ObjectCreationList <arg>"  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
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
            "StanceTemplate <arg>"
            }));
        inline constexpr auto G_STANCES_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Stance <arg>"
            }));
        inline constexpr auto G_STANCES_L2 = compile_static_rules(std::to_array<std::string_view>({
            "MeleeBehavior = <arg>"  // multiple. Shadows L3 in Object group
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
            "Weapon <arg>"  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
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
            "WindowTransition <arg>"
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Window"
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Transition = <arg>"
            }));
        inline constexpr auto G_WINDOW_TRANSITION = std::to_array<SchemaLevel>({
            G_WINDOW_TRANSITION_L0, G_WINDOW_TRANSITION_L1, G_WINDOW_TRANSITION_L2
            });

        // Group: AIData (ini/aidata.ini, ini/default/aidata.ini)
        inline constexpr auto G_AI_DATA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AIData"
            }));
        inline constexpr auto G_AI_DATA_L1 = compile_static_rules(std::to_array<std::string_view>({
            "SideInfo <arg>",
            "SkirmishBuildList <arg>",
            "AttackPriority <arg>"
            }));
        inline constexpr auto G_AI_DATA_L2 = compile_static_rules(std::to_array<std::string_view>({
            "Structure <arg>"
            }));
        inline constexpr auto G_AI_DATA = std::to_array<SchemaLevel>({
            G_AI_DATA_L0, G_AI_DATA_L1, G_AI_DATA_L2
            });

        // Group: SkirmishAIData (ini/default/skirmishaidata.ini)
        inline constexpr auto G_SKIRMISH_AI_DATA_L0 = compile_static_rules(std::to_array<std::string_view>({
            "SkirmishAIData <arg>",
            "AIDozerAssignment <arg>",  // no sublevels
            "AIBase <arg>",  // no sublevels - also in multiple .inc
            "ArmyDefinition <arg>"
            }));
        inline constexpr auto G_SKIRMISH_AI_DATA_L1 = compile_static_rules(std::to_array<std::string_view>({
            "CombatChainDefinition <arg>",
            "BrutalDifficultyCheats <arg>",
            "DifficultyTuning <arg>",
            "AIEconomyAssigment <arg>",
            "AIWallNodeAssignment <arg>",
            "ArmyMemberDefinition <arg>"  // specific to ini/default/skirmishaidata.ini, ini/includes/innaiunitsevil.inc, ini/includes/innaiunitsgood.inc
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
            "LivingWorldArmyIcon <arg>",  // multiple
            "LivingWorldSound <arg>",  // specific to ini/livingworld.ini
            "LivingWorldObject <arg>",  // specific to ini/livingworld.ini
            "LivingWorldAnimObject <arg>",  // specific to ini/livingworld.ini, ini/livingworldteststructures.ini
            "LivingWorldAITemplate <arg>",  // 1 occurance - specific to ini/livingworldaitemplate.ini
            "LivingWorldBuildingIcon <arg>",  // specific to ini/livingworldbuildingicons.ini
            "LivingWorldBuildPlotIcon <arg>"  // specific to ini/livingworldbuildploticons.ini
            }));
        inline constexpr auto G_LIVING_WORLD_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Object <arg>"  // LivingWorld specific - shadowing L0 Object
            }));
        inline constexpr auto G_LIVING_WORLD = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_L0, G_LIVING_WORLD_L1
            });

        // Group: AutoResolveLeadership (ini/livingworldautoresolveleadership.ini)
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP_L0 = compile_static_rules(std::to_array<std::string_view>({
            "AutoResolveLeadership <arg>"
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
            "LivingWorldBuilding <arg>"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L1 = compile_static_rules(std::to_array<std::string_view>({
            "BuildingNugget <arg> <arg>"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L2 = compile_static_rules(std::to_array<std::string_view>({
            "ArmyToSpawn"
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_BUILDING_L0, G_LIVING_WORLD_BUILDING_L1, G_LIVING_WORLD_BUILDING_L2
            });

        // Group: LivingWorldRegionEffects (ini/livingworldregioneffects.ini)
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L0 = compile_static_rules(std::to_array<std::string_view>({
            "LivingWorldRegionEffects <arg>"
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
            "LivingWorldCampaign <arg>"
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Scenario",  // few
            "Act <arg>",  // few
            "AddPlayer <arg>",  // ini/campaigns/scenarios/wotrtutorial.inc
            "Tutorial",  // ini/campaigns/scenarios/wotrtutorial.inc
            "LivingWorldVictoryType"  // ini/campaigns/common/livingworldcapitalvictory.inc, ini/campaigns/common/livingworldvictorytypes.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L2 = compile_static_rules(std::to_array<std::string_view>({
            "PlayerDefeatCondition",  // few
            "TeamDefeatCondition",  // few
            "TeamVictoryCondition",  // few
            "EyeTowerPoints",  // few
            "OwnershipSet",  // few
            "Turn <arg>",  // ini/campaigns/scenarios/wotrtutorial.inc
            "SpawnArmy",  // multiple
            "StartingRestriction"  // few
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L3 = compile_static_rules(std::to_array<std::string_view>({
            "SpawnBuildings",  // few
            "SpawnArmies",  // multiple
            "Phase <arg>"  // ini/campaigns/scenarios/wotrtutorial.inc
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
            "LivingWorldRegionCampaign <arg>",  // ini/campaigns/riskcampaign.ini, ini/campaigns/scenarios/wotrtutorial.inc
            "RegionCampain <arg>"  // ini/livingworldregions.ini
            }));
        inline constexpr auto G_REGION_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Region <arg>",  // multiple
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
            "LinearCampaign <arg>"
            }));
        inline constexpr auto G_LINEAR_CAMPAIGN_L1 = compile_static_rules(std::to_array<std::string_view>({
            "Mission <arg>"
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
            return true;
        }

        static_assert(validate_builtin_schemas(), "All built-in schema tables must contain valid delimiter rules.");

    } // namespace detail

} // namespace lotm::ini
