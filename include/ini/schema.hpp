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
        inline constexpr auto G_SINGLE_LEVEL_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "AudioEvent", Arity::One },  // multiple
            { "Multisound", Arity::One },  // multiple
            { "StreamedSound", Arity::One },  // specific to ini/soundeffects.ini
            { "AmbientStream", Arity::One },  // specific to ini/ambientstream.ini, ini/default/ambientstream.ini
            { "Animation", Arity::One },  // ini/animation2d.ini - shadows Object L4
            { "Armor", Arity::One },  // specific to ini/armor.ini
            { "AudioSettings", Arity::Zero },  // 1 occurance - specific to ini/audiosettings.ini
            { "AnimationSoundClientBehaviorGlobalSetting", Arity::Zero },  // specific to ini/audiosettings.ini
            { "ModifierList", Arity::One },  // specific to ini/attributemodifier.ini, ini/includes/campaignmodifier.inc
            { "BannerType", Arity::One },  // specific to ini/bannerui.ini
            { "ButtonSet", Arity::One },  // 1 occurance - specific to ini/default/buttonsets.ini
            { "CommandButton", Arity::One },  // multiple
            { "CommandMap", Arity::One },  // specific to ini/commandmap.ini
            { "DebugCommandMap", Arity::One },  // specific to ini/commandmapdebug.ini
            { "CommandSet", Arity::One },  // multiple
            { "ControlBarResizer", Arity::Two },  // specific to ini/controlbarresizer.ini
            { "DamageFX", Arity::One },  // specific to ini/damagefx.ini
            { "DrawGroupInfo", Arity::Zero },  // specific to ini/drawgroupinfo.ini
            { "EmotionNugget", Arity::One },  // specific to ini/emotions.ini
            // environment.ini
            { "SkyboxTextureSet", Arity::One },  // specific to ini/environment.ini
            { "GlowEffect", Arity::Zero },  // 1 occurance - specific to ini/environment.ini
            { "RingEffect", Arity::Zero },  // 1 occurance - specific to ini/environment.ini
            { "FireEffect", Arity::Zero },  // 1 occurance - specific to ini/environment.ini
            { "CloudEffect", Arity::Zero },  // 1 occurance - specific to ini/environment.ini
            { "ShadowMap", Arity::Zero },  // specific to ini/environment.ini

            { "Fire", Arity::Zero },  // specific to ini/fire.ini
            { "FontDefaultSettings", Arity::One },  // specific to ini/fontsettings.ini
            { "FontSubstitution", Arity::One },  // specific to ini/fontsubstitution.ini
            { "GameData", Arity::Zero },  // 5 occurences - ini\default\gamedata.ini, ini\default\water.ini, ini\gamedatadebug.ini, ini\gamedata.ini, ini\object\gamedata.ini
            { "StaticGameLOD =", Arity::One },  // specific to ini/gamelod.ini
            { "DynamicGameLOD =", Arity::One },  // specific to ini/gamelod.ini
            { "AudioLOD =", Arity::One },  // specific to ini/gamelod.ini
            { "HouseColor", Arity::Zero },  // specific to ini/housecolor.ini
            { "LightPointLevel", Arity::One },  // 1 occurance - specific to ini/lightpoints.ini
            // LivingWorld
            { "AutoResolveArmor", Arity::One },  // shadowed by L2 in Object group. specific to ini/livingworldautoresolvearmor.ini
            { "AutoResolveBody", Arity::One },  // specific to ini/livingworldautoresolvebody.ini
            { "AutoResolveCombatChain", Arity::One },  // specific to ini/livingworldautoresolvecombatchain.ini
            { "AutoResolveHandicapLevel", Arity::Zero },  // specific to ini/livingworldautoresolvehandicaps.ini
            { "AutoResolveReinforcementSchedule", Arity::One },  // specific to ini/livingworldautoresolvereinforcementschedule.ini
            { "AutoResolveWeapon", Arity::One },  // shadowed by L2 in Object group. specific to ini/includes/livingwordautoresolveweapons.inc, ini/livingworldautoresolveweapon.ini
            { "LivingWorldPlayerTemplate", Arity::One },  // specific to ini/livingworldplayers.ini

            { "Locomotor", Arity::One },  // specific to ini/locomotor.ini, ini/object/modcinematic/cinematiclocomotor.ini
            { "MappedImage", Arity::One },  // multiple
            { "MeshNameMatches", Arity::One },  // specific to ini/meshinstancingmanager.ini
            { "MiscAudio", Arity::Zero },  // 1 occurance - specific to ini/miscaudio.ini
            { "Mouse", Arity::Zero },  // 1 occurance - specific to ini/mouse.ini
            { "MouseCursor", Arity::One },  // specific to ini/mouse.ini
            { "OnlineChatColors", Arity::Zero },  // specific to ini/multiplayer.ini
            { "MultiplayerSettings", Arity::Zero },  // specific to ini/default/multiplayer.ini, ini/multiplayer.ini
            { "MultiplayerColor", Arity::One },  // specific to ini/multiplayer.ini
            { "MusicTrack", Arity::One },  // specific to ini/default/music.ini, ini/music.ini
            { "OptionGroup", Arity::One },  // specific to ini/optionregistry.ini
            { "ParticleSystem", Arity::One },  // shadowing L1 in FXList - specific to ini/particlesystem.ini
            { "Pathfinder", Arity::Zero },  // 1 occurance - specific to ini/pathfinder.ini
            { "PlayerAIType", Arity::One },  // specific to ini/playeraitypes.ini
            { "PlayerTemplate", Arity::One },  // specific to ini/playertemplate.ini
            { "Rank", Arity::One },  // specific to ini/rank.ini
            { "Bridge", Arity::One },  // specific to ini/roads.ini
            { "Road", Arity::One },  // specific to ini/roads.ini
            { "ShellMenuScheme", Arity::One },  // 1 occurance - specific to ini/shellmenuscheme.ini
            { "Science", Arity::One },  // specific to ini/science.ini
            { "ScoredKillEvaAnnouncer", Arity::One },  // specific to ini/scoredkillevaannouncer.ini
            { "SpecialPower", Arity::One },  // specific to ini/createaherospecialpowers.ini, ini/default/specialpower.ini, ini/specialpower.ini
            { "DialogEvent", Arity::One },  // specific to ini/default/speech.ini, ini/speech.ini
            { "Terrain", Arity::One },  // specific to ini/default/terrain.ini, ini/terrain.ini
            { "Upgrade", Arity::One },  // multiple
            { "VictorySystemData", Arity::One },  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            { "FactionVictoryData", Arity::One },  // specific to ini/default/victorysystem.ini, ini/victorysystem.ini
            { "Video", Arity::One },  // specific to ini/default/video.ini, ini/video.ini
            { "WaterSet", Arity::One },  // specific to ini/water.ini
            { "WaterTransparency", Arity::Zero },  // 1 occurance - specific to ini/water.ini
            { "WaterTextureList", Arity::One },  // specific to ini/default/watertextures.ini, ini/watertextures.ini
            { "Weather", Arity::Zero },  // 1 occurance - specific to ini/weather.ini
            { "WeatherData", Arity::One },  // specific to ini/weather.ini
            { "WebpageURL", Arity::One },  // specific to ini/webpages.ini
            { "LoadSubsystem", Arity::One },  // specific to ini/default/subsystemlegend.ini, ini/default/subsystemlegendexpansion1.ini
            { "Credits", Arity::Zero },  // supposed to be in ini/credits.ini
            { "AptButtonTooltipMap", Arity::Zero },  // 1 occurance specific to ini/aptbuttontooltipmap.ini
            { "CrateData", Arity::One }  // specific to ini/crate.ini, ini/default/crate.ini
            }));
        inline constexpr auto G_SINGLE_LEVEL = std::to_array<SchemaLevel>({ G_SINGLE_LEVEL_L0 });

        // Group: Object
        inline constexpr auto G_OBJECT_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "Object", Arity::One },  // shadows L1 LivingWorld
            { "ChildObject", Arity::Two },  //
            { "ObjectReskin", Arity::Two }  //
            }));
        inline constexpr auto G_OBJECT_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "AddModule", Arity::Zero },  // specific to ini/object/civilian/civilianunit.ini
            { "ReplaceModule", Arity::One },  // multiple
            { "InheritableModule", Arity::Zero }  // specific to ini/default/object.ini
            }));
        inline constexpr auto G_OBJECT_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Draw =", Arity::Two },  //
            { "Body =", Arity::Two },  //
            { "ArmorSet", Arity::Zero },  //
            { "WeaponSet", Arity::Zero },  //
            { "LocomotorSet", Arity::Zero },  //
            { "UnitSpecificSounds", Arity::Zero },  // shadowing L2 Object and crowdresponse
            { "Flammability", Arity::Zero },  //
            { "ThreatBreakdown", Arity::One },  //
            { "ClientUpdate =", Arity::Two },  //
            { "ClientBehavior =", Arity::Two },  //
            { "Behavior =", Arity::Two },  //
            { "AutoResolveArmor", Arity::Zero },  // - shadowed by L0 in some files
            { "AutoResolveWeapon", Arity::Zero },  // - shadowed by L0 in some files
            { "FormationPreviewDecal", Arity::Zero },  // few
            { "FormationPreviewItemDecal", Arity::Zero }  // few
            }));
        inline constexpr auto G_OBJECT_L3 = compile_static_rules(std::to_array<RuleSpec>({
            { "LodOptions =", Arity::One },  //
            { "DefaultModelConditionState", Arity::Zero },  //
            { "ModelConditionState =", Arity::Any },  //
            { "IdleAnimationState", Arity::Zero },  //
            { "AnimationState =", Arity::Any },  //
            { "TransitionState =", Arity::Any },  //
            { "SoundState =", Arity::One },  //
            { "ProductionModifier", Arity::Zero },  //
            { "FireWeaponNugget", Arity::Zero },  //
            { "InvisibilityNugget", Arity::Zero },  //
            { "FloodMember", Arity::Zero },  //
            { "SoundUpgrade =", Arity::Any },  //
            { "Turret", Arity::Zero },  //
            { "ReplaceObject", Arity::Zero },  // specific to ini/object/createahero/createaheropowers.inc
            { "DecalTemplate", Arity::Zero },  // few
            { "GridDecalTemplate", Arity::Zero },  // 1 occurance - specific to ini/object/system/system.ini
            { "MeleeBehavior =", Arity::One },  // multiple. Shadows L2 in Stance group
            { "= OVERRIDE", Arity::One },  // multiple - structured value delimiter (only: AddEmotion = OVERRIDE)
            { "= FCurve", Arity::Zero }  // specific to ini/object/system/system.ini - structured value delimiter (among others: Angle = FCurve)
            }));
        inline constexpr auto G_OBJECT_L4 = compile_static_rules(std::to_array<RuleSpec>({
            { "Animation =", Arity::Any },  // shadows single level delimiter
            { "UnitSpecificSounds", Arity::Zero }  // few. Shadowed by Object L2 and crowdresonse L2
            }));
        inline constexpr auto G_OBJECT = std::to_array<SchemaLevel>({
            G_OBJECT_L0,
            { G_OBJECT_L1, true },
            G_OBJECT_L2,
            G_OBJECT_L3,
            G_OBJECT_L4
            });

        // Group: FXParticleSystem
        inline constexpr auto G_FX_PARTICLE_SYSTEM_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "FXParticleSystem", Arity::One }  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Draw =", Arity::One },
            { "Alpha =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "Update =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "Physics =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "EmissionVelocity =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "EmissionVolume =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "Event =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "Emitter =", Arity::One },  // specific to ini/fxparticlesystemcustom.ini
            { "Wind =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini
            { "System", Arity::Zero },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            { "Color =", Arity::One },  // specific to ini/fxparticlesystem.ini, ini/fxparticlesystemcustom.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_PARTICLE_SYSTEM = std::to_array<SchemaLevel>({
            G_FX_PARTICLE_SYSTEM_L0, G_FX_PARTICLE_SYSTEM_L1
            });

        // Group: FXList
        inline constexpr auto G_FX_LIST_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "FXList", Arity::One }  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            }));
        inline constexpr auto G_FX_LIST_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "ParticleSystem", Arity::Zero },  // shadowed by L0 in single level - specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            { "DynamicDecal", Arity::Zero },  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            { "TerrainScorch", Arity::Zero },  // specific to ini/fxlist.ini
            { "BuffNugget", Arity::Zero },  // specific to ini/fxlist.ini
            { "ViewShake", Arity::Zero },  // specific to ini/fxlist.ini
            { "CameraShakerVolume", Arity::Zero },  // specific to ini/fxlist.ini
            { "TintDrawable", Arity::Zero },  // specific to ini/fxlist.ini
            { "FXListAtBonePos", Arity::Zero },  // specific to ini/fxlist.ini, ini/object/modcinematic/cinematicobjects.ini
            { "LightPulse", Arity::Zero },  // specific to ini/fxlist.ini
            { "EvaEvent", Arity::Zero },  // specific to ini/fxlist.ini
            { "AttachedModel", Arity::Zero },  // specific to ini/fxlist.ini
            { "Sound", Arity::Zero }  // specific to ini/fxlist.ini, ini/largegroupaudio.ini (shadow G_LARGE_GROUP_AUDIO)
            }));
        inline constexpr auto G_FX_LIST = std::to_array<SchemaLevel>({
            G_FX_LIST_L0, G_FX_LIST_L1
            });

        // Group: AwardSystem (awardsystem.ini)
        inline constexpr auto G_AWARD_SYSTEM_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "AwardSystem", Arity::Zero }
            }));
        inline constexpr auto G_AWARD_SYSTEM_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "ObjectAward", Arity::Zero },
            { "ThingStat", Arity::Zero }
            }));
        inline constexpr auto G_AWARD_SYSTEM_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Trigger", Arity::Zero }
            }));
        inline constexpr auto G_AWARD_SYSTEM = std::to_array<SchemaLevel>({
            G_AWARD_SYSTEM_L0, G_AWARD_SYSTEM_L1, G_AWARD_SYSTEM_L2
            });

        // Group: ControlBarScheme (controlbarscheme.ini, default/controlbarscheme.ini)
        inline constexpr auto G_CONTROL_BAR_SCHEME_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "ControlBarScheme", Arity::One }
            }));
        inline constexpr auto G_CONTROL_BAR_SCHEME_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "ImagePart", Arity::Zero }
            }));
        inline constexpr auto G_CONTROL_BAR_SCHEME = std::to_array<SchemaLevel>({
            G_CONTROL_BAR_SCHEME_L0, G_CONTROL_BAR_SCHEME_L1
            });

        // Group: CreateAHeroSystem (createaherosystem.ini)
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "CreateAHeroSystem", Arity::Zero }
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "CreateAHeroBlingBinder", Arity::Zero },
            { "CreateAHeroBling", Arity::Zero },  // specific to ini/createaherosystemappearancebling.inc, ini/createaherosystemattributes.inc, ini/createaherosystemweapons.inc
            { "CreateAHeroClass", Arity::Zero }
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "SubClass", Arity::Zero }
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM_L3 = compile_static_rules(std::to_array<RuleSpec>({
            { "Attribute", Arity::Zero },
            { "ViewInfo", Arity::Zero }
            }));
        inline constexpr auto G_CREATE_A_HERO_SYSTEM = std::to_array<SchemaLevel>({
            G_CREATE_A_HERO_SYSTEM_L0, G_CREATE_A_HERO_SYSTEM_L1, G_CREATE_A_HERO_SYSTEM_L2, G_CREATE_A_HERO_SYSTEM_L3
            });

        // Group: CrowdResponse (crowdresponse.ini)
        inline constexpr auto G_CROWD_RESPONSE_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "CrowdResponse", Arity::One }
            }));
        inline constexpr auto G_CROWD_RESPONSE_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Threshold", Arity::One }
            }));
        inline constexpr auto G_CROWD_RESPONSE_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "UnitSpecificSounds", Arity::Zero }  // shadowed by Object L2 and L4
            }));
        inline constexpr auto G_CROWD_RESPONSE = std::to_array<SchemaLevel>({
            G_CROWD_RESPONSE_L0, G_CROWD_RESPONSE_L1, G_CROWD_RESPONSE_L2
            });

        // Group: EVA (ini/default/eva.ini, ini/eva.ini)
        inline constexpr auto G_EVA_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "PredefinedEvaEvent", Arity::One },
            { "NewEvaEvent", Arity::One },
            { "MiscEvaData", Arity::Zero }
            }));
        inline constexpr auto G_EVA_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "SideSound", Arity::Zero }
            }));
        inline constexpr auto G_EVA = std::to_array<SchemaLevel>({
            G_EVA_L0, G_EVA_L1
            });

        // Group: ExperienceLevels (experiencelevels)
        inline constexpr auto G_EXPERIENCE_LEVELS_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "ExperienceScalarTable", Arity::One },  // specific to ini/experiencelevels.ini
            { "ExperienceLevel", Arity::One }  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G_EXPERIENCE_LEVELS_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "SelectionDecal", Arity::Zero }  // specific to ini/experiencelevels.ini, ini/experiencelevels_createahero.inc
            }));
        inline constexpr auto G_EXPERIENCE_LEVELS = std::to_array<SchemaLevel>({
            G_EXPERIENCE_LEVELS_L0, G_EXPERIENCE_LEVELS_L1
            });

        // Group: FireLogicSystem (firelogicsystem.ini)
        inline constexpr auto G_FIRE_LOGIC_SYSTEM_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "FireLogicSystem", Arity::Zero }
            }));
        inline constexpr auto G_FIRE_LOGIC_SYSTEM_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "TerrainCellType", Arity::One }
            }));
        inline constexpr auto G_FIRE_LOGIC_SYSTEM = std::to_array<SchemaLevel>({
            G_FIRE_LOGIC_SYSTEM_L0, G_FIRE_LOGIC_SYSTEM_L1
            });

        // Group: FormationAssistant (formationassistant.ini)
        inline constexpr auto G_FORMATION_ASSISTANT_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "FormationAssistant", Arity::Zero }
            }));
        inline constexpr auto G_FORMATION_ASSISTANT_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "UnitDefinition", Arity::One },
            { "FormationTemplate", Arity::One },
            { "FormationSelection", Arity::One }
            }));
        inline constexpr auto G_FORMATION_ASSISTANT_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Rows", Arity::Zero }
            }));
        inline constexpr auto G_FORMATION_ASSISTANT = std::to_array<SchemaLevel>({
            G_FORMATION_ASSISTANT_L0, G_FORMATION_ASSISTANT_L1, G_FORMATION_ASSISTANT_L2
            });

        // Group: InGameNotificationBox (ingamenotificationbox.ini)
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "InGameNotificationBox", Arity::Zero }
            }));
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "NotificationType", Arity::One }
            }));
        inline constexpr auto G_IN_GAME_NOTIFICATION_BOX = std::to_array<SchemaLevel>({
            G_IN_GAME_NOTIFICATION_BOX_L0, G_IN_GAME_NOTIFICATION_BOX_L1
            });

        // Group: InGameUI (ini/includes/ingameui.inc, ini/ingameui.ini)
        inline constexpr auto G_IN_GAME_UI_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "InGameUI", Arity::Zero }
            }));
        inline constexpr auto G_IN_GAME_UI_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "RadiusCursorTemplate =", Arity::One }
            }));
        inline constexpr auto G_IN_GAME_UI = std::to_array<SchemaLevel>({
            G_IN_GAME_UI_L0, G_IN_GAME_UI_L1
            });

        // Group: LargeGroupAudio (ini/largegroupaudio.ini)
        inline constexpr auto G_LARGE_GROUP_AUDIO_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LargeGroupAudioMap", Arity::One },
            { "LargeGroupAudioUnusedKnownKeys", Arity::Zero }
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Sound", Arity::Any }  // specific to ini/fxlist.ini (shadow FXList), ini/largegroupaudio.ini - most utterances: key-value in eva.ini
                                     // in largegroupaudio.ini is delimiter followed by key-value
            }));
        inline constexpr auto G_LARGE_GROUP_AUDIO = std::to_array<SchemaLevel>({
            G_LARGE_GROUP_AUDIO_L0, G_LARGE_GROUP_AUDIO_L1
            });

        // Group: ObjectCreationList
        inline constexpr auto G_OBJECT_CREATION_LIST_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "ObjectCreationList", Arity::One }  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            }));
        inline constexpr auto G_OBJECT_CREATION_LIST_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "CreateObject", Arity::Zero },  // specific to ini/object/obsolete/obsolete.ini, ini/objectcreationlist.ini
            { "CreateDebris", Arity::Zero },  // specific to ini/objectcreationlist.ini
            { "FireWeapon", Arity::Zero }  // specific to ini/objectcreationlist.ini
            }));
        inline constexpr auto G_OBJECT_CREATION_LIST = std::to_array<SchemaLevel>({
            G_OBJECT_CREATION_LIST_L0, G_OBJECT_CREATION_LIST_L1
            });

        // Group: Stances (ini/stances.ini)
        inline constexpr auto G_STANCES_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "StanceTemplate", Arity::One }
            }));
        inline constexpr auto G_STANCES_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Stance", Arity::One }
            }));
        inline constexpr auto G_STANCES_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "MeleeBehavior =", Arity::One }  // multiple. Shadows L3 in Object group
            }));
        inline constexpr auto G_STANCES = std::to_array<SchemaLevel>({
            G_STANCES_L0, G_STANCES_L1, G_STANCES_L2
            });

        // Group: StrategicHUD (ini/strategichud.ini)
        inline constexpr auto G_STRATEGIC_HUD_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "StrategicHUD", Arity::Zero }
            }));
        inline constexpr auto G_STRATEGIC_HUD_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "ArmyDetailsPanel", Arity::Zero },
            { "BattleResolver", Arity::Zero },
            { "BuildQueueDetailsPanel", Arity::Zero },
            { "CancelArmyMemberMoveButton", Arity::Zero },
            { "CancelArmyMoveButton", Arity::Zero },
            { "Checklist", Arity::Zero },
            { "DestroyBuildingButton", Arity::Zero },
            { "CancelBuildingConstructionButton", Arity::Zero },
            { "DisbandArmyMemberButton", Arity::Zero },
            { "DynamicAutoResolveDialog", Arity::Zero },
            { "OptionsButton", Arity::Zero },
            { "ObjectivesButton", Arity::Zero },
            { "RegionDetailsPanelStructuresPage", Arity::Zero },
            { "RegionDisplay", Arity::Zero },
            { "StatsDisplay", Arity::Zero },
            { "ToggleSelectionDetailsButton", Arity::Zero },
            { "TypeImages", Arity::Zero },
            { "UpgradeUnitButton", Arity::Zero }
            }));
        inline constexpr auto G_STRATEGIC_HUD = std::to_array<SchemaLevel>({
            G_STRATEGIC_HUD_L0, G_STRATEGIC_HUD_L1
            });

        // Group: Weapon
        inline constexpr auto G_WEAPON_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "Weapon", Arity::One }  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            }));
        inline constexpr auto G_WEAPON_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "DamageNugget", Arity::Zero },  // multiple, probably INC
            { "DamageFieldNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "DOTNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "AttributeModifierNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "StealMoneyNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "ProjectileNugget", Arity::Zero },  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            { "MetaImpactNugget", Arity::Zero },  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            { "SlaveAttackNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "EmotionWeaponNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "FireLogicNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "WeaponOCLNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "HordeAttackNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "DamageContainedNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "LuaEventNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "ParalyzeNugget", Arity::Zero },  // specific to ini/object/modcinematic/cinematicweapon.ini, ini/weapon.ini
            { "SpawnAndFadeNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "GrabNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "SpecialModelConditionNugget", Arity::Zero },  // specific to ini/weapon.ini
            { "OpenGateNugget", Arity::Zero }  // specific to ini/weapon.ini
            }));
        inline constexpr auto G_WEAPON = std::to_array<SchemaLevel>({
            G_WEAPON_L0, G_WEAPON_L1
            });

        // Group: WindowTransition (windowtransitions.ini)
        inline constexpr auto G_WINDOW_TRANSITION_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "WindowTransition", Arity::One }
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Window", Arity::Zero }
            }));
        inline constexpr auto G_WINDOW_TRANSITION_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Transition =", Arity::One }
            }));
        inline constexpr auto G_WINDOW_TRANSITION = std::to_array<SchemaLevel>({
            G_WINDOW_TRANSITION_L0, G_WINDOW_TRANSITION_L1, G_WINDOW_TRANSITION_L2
            });

        // Group: AIData (ini/aidata.ini, ini/default/aidata.ini)
        inline constexpr auto G_AI_DATA_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "AIData", Arity::Zero }
            }));
        inline constexpr auto G_AI_DATA_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "SideInfo", Arity::One },
            { "SkirmishBuildList", Arity::One },
            { "AttackPriority", Arity::One }
            }));
        inline constexpr auto G_AI_DATA_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Structure", Arity::One }
            }));
        inline constexpr auto G_AI_DATA = std::to_array<SchemaLevel>({
            G_AI_DATA_L0, G_AI_DATA_L1, G_AI_DATA_L2
            });

        // Group: SkirmishAIData (ini/default/skirmishaidata.ini)
        inline constexpr auto G_SKIRMISH_AI_DATA_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "SkirmishAIData", Arity::One },
            { "AIDozerAssignment", Arity::One },  // no sublevels
            { "AIBase", Arity::One },  // no sublevels - also in multiple .inc
            { "ArmyDefinition", Arity::One }
            }));
        inline constexpr auto G_SKIRMISH_AI_DATA_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "CombatChainDefinition", Arity::One },
            { "BrutalDifficultyCheats", Arity::One },
            { "DifficultyTuning", Arity::One },
            { "AIEconomyAssigment", Arity::One },
            { "AIWallNodeAssignment", Arity::One },
            { "ArmyMemberDefinition", Arity::One }  // specific to ini/default/skirmishaidata.ini, ini/includes/innaiunitsevil.inc, ini/includes/innaiunitsgood.inc
            }));
        inline constexpr auto G_SKIRMISH_AI_DATA = std::to_array<SchemaLevel>({
            G_SKIRMISH_AI_DATA_L0, G_SKIRMISH_AI_DATA_L1
            });

        // Group: ArmySummaryDescription (armysummarydescription.ini)
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "ArmySummaryDescription", Arity::Zero }
            }));
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "UnitCategory", Arity::Zero }
            }));
        inline constexpr auto G_ARMY_SUMMARY_DESCRIPTION = std::to_array<SchemaLevel>({
            G_ARMY_SUMMARY_DESCRIPTION_L0, G_ARMY_SUMMARY_DESCRIPTION_L1
            });

        // Group: LivingWorld
        inline constexpr auto G_LIVING_WORLD_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldMapInfo", Arity::Zero },  // specific to ini/livingworld.ini
            { "LivingWorldArmyIcon", Arity::One },  // multiple
            { "LivingWorldSound", Arity::One },  // specific to ini/livingworld.ini
            { "LivingWorldObject", Arity::One },  // specific to ini/livingworld.ini
            { "LivingWorldAnimObject", Arity::One },  // specific to ini/livingworld.ini, ini/livingworldteststructures.ini
            { "LivingWorldAITemplate", Arity::One },  // 1 occurance - specific to ini/livingworldaitemplate.ini
            { "LivingWorldBuildingIcon", Arity::One },  // specific to ini/livingworldbuildingicons.ini
            { "LivingWorldBuildPlotIcon", Arity::One }  // specific to ini/livingworldbuildploticons.ini
            }));
        inline constexpr auto G_LIVING_WORLD_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Object", Arity::One }  // LivingWorld specific - shadowing L0 Object
            }));
        inline constexpr auto G_LIVING_WORLD = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_L0, G_LIVING_WORLD_L1
            });

        // Group: AutoResolveLeadership (ini/livingworldautoresolveleadership.ini)
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "AutoResolveLeadership", Arity::One }
            }));
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "BonusForLevel", Arity::Zero }
            }));
        inline constexpr auto G_AUTO_RESOLVE_LEADERSHIP = std::to_array<SchemaLevel>({
            G_AUTO_RESOLVE_LEADERSHIP_L0, G_AUTO_RESOLVE_LEADERSHIP_L1
            });

        // Group: LivingWorldAutoResolveBonus (ini/livingworldautoresolve...)
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldAutoResolveResourceBonus", Arity::Zero },  // ini/livingworldautoresolveresourcebonus.ini
            { "LivingWorldAutoResolveSciencePurchasePointBonus", Arity::Zero }  // ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Bonus", Arity::Zero }  // ini/livingworldautoresolveresourcebonus.ini, ini/livingworldautoresolvesciencepurchasepointbonus.ini
            }));
        inline constexpr auto G_LIVING_WORLD_AUTO_RESOLVE_BONUS = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L0, G_LIVING_WORLD_AUTO_RESOLVE_BONUS_L1
            });

        // Group: LivingWorldBuilding (ini/livingworldbuildings.ini)
        inline constexpr auto G_LIVING_WORLD_BUILDING_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldBuilding", Arity::One }
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "BuildingNugget", Arity::Two }
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "ArmyToSpawn", Arity::Zero }
            }));
        inline constexpr auto G_LIVING_WORLD_BUILDING = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_BUILDING_L0, G_LIVING_WORLD_BUILDING_L1, G_LIVING_WORLD_BUILDING_L2
            });

        // Group: LivingWorldRegionEffects (ini/livingworldregioneffects.ini)
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldRegionEffects", Arity::One }
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "BordersEffect", Arity::Zero },
            { "FilledOwnershipEffect", Arity::Zero },
            { "MouseoverEffectFlareup", Arity::Zero },
            { "MouseoutEffectFlareup", Arity::Zero },
            { "HomeRegionHighlight", Arity::Zero },
            { "RegionSelectionEffect", Arity::Zero },
            { "UnifiedEffect", Arity::Zero }
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "ColorIntensityControlPoint", Arity::Zero }
            }));
        inline constexpr auto G_LIVING_WORLD_REGION_EFFECTS = std::to_array<SchemaLevel>({
            G_LIVING_WORLD_REGION_EFFECTS_L0, G_LIVING_WORLD_REGION_EFFECTS_L1, G_LIVING_WORLD_REGION_EFFECTS_L2
            });

        // Group: LivingWorldCampaign
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldCampaign", Arity::One }
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Scenario", Arity::Zero },  // few
            { "Act", Arity::One },  // few
            { "AddPlayer", Arity::One },  // ini/campaigns/scenarios/wotrtutorial.inc
            { "Tutorial", Arity::Zero },  // ini/campaigns/scenarios/wotrtutorial.inc
            { "LivingWorldVictoryType", Arity::Zero }  // ini/campaigns/common/livingworldcapitalvictory.inc, ini/campaigns/common/livingworldvictorytypes.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "PlayerDefeatCondition", Arity::Zero },  // few
            { "TeamDefeatCondition", Arity::Zero },  // few
            { "TeamVictoryCondition", Arity::Zero },  // few
            { "EyeTowerPoints", Arity::Zero },  // few
            { "OwnershipSet", Arity::Zero },  // few
            { "Turn", Arity::One },  // ini/campaigns/scenarios/wotrtutorial.inc
            { "SpawnArmy", Arity::Zero },  // multiple
            { "StartingRestriction", Arity::Zero }  // few
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L3 = compile_static_rules(std::to_array<RuleSpec>({
            { "SpawnBuildings", Arity::Zero },  // few
            { "SpawnArmies", Arity::Zero },  // multiple
            { "Phase", Arity::One }  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L4 = compile_static_rules(std::to_array<RuleSpec>({
            { "Session", Arity::Zero }  // ini/campaigns/scenarios/wotrtutorial.inc
            }));
        inline constexpr auto G_LIVING_WORLD_CAMPAIGN_L5 = compile_static_rules(std::to_array<RuleSpec>({
            { "TaskAfterAudio", Arity::Zero }  // ini/campaigns/scenarios/wotrtutorial.inc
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
        inline constexpr auto G_REGION_CAMPAIGN_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LivingWorldRegionCampaign", Arity::One },  // ini/campaigns/riskcampaign.ini, ini/campaigns/scenarios/wotrtutorial.inc
            { "RegionCampain", Arity::One }  // ini/livingworldregions.ini
            }));
        inline constexpr auto G_REGION_CAMPAIGN_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Region", Arity::One },  // multiple
            { "LivingWorldPlayerArmy", Arity::Zero },  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldcityarmies.inc, ini/campaigns/common/livingworldstartingunits.inc
            { "ConcurrentRegionBonus", Arity::Zero }  // multiple
            }));
        inline constexpr auto G_REGION_CAMPAIGN_L2 = compile_static_rules(std::to_array<RuleSpec>({
            { "Connection", Arity::Zero },  // multiple
            { "RestrictBuildings", Arity::Zero },  // multiple
            { "ArmyEntry", Arity::Zero }  // specific to ini/campaigns/common/livingworldbuildableunits.inc, ini/campaigns/common/livingworldstartingunits.inc
            }));
        inline constexpr auto G_REGION_CAMPAIGN = std::to_array<SchemaLevel>({
            G_REGION_CAMPAIGN_L0, G_REGION_CAMPAIGN_L1, G_REGION_CAMPAIGN_L2
            });

        // Group: LinearCampaign (ini/linearcampaign.ini, ini/linearcampaignexpansion1.ini)
        inline constexpr auto G_LINEAR_CAMPAIGN_L0 = compile_static_rules(std::to_array<RuleSpec>({
            { "LinearCampaign", Arity::One }
            }));
        inline constexpr auto G_LINEAR_CAMPAIGN_L1 = compile_static_rules(std::to_array<RuleSpec>({
            { "Mission", Arity::One }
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
