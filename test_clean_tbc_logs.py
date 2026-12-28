import os
import subprocess
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from datetime import datetime

from publish_pages import clean_wcl_url, publish_to_pages, recent_award_titles
from raid_awards import awards, build_page as awards_page, collect, dry_spells, moments, odd_deaths, pick_cards
from raid_report import analyse, write_report
from clean_tbc_logs import (
    ACL_EVENT_BASE_INDEX,
    DAMAGE_AMOUNT_FIELD_INDEX,
    reconstruct_absorbs,
    build_output,
    build_output_path,
    raid_date,
    reconstruct_totem_summons,
    detect_encounters,
    find_companion_data,
    get_latest_combat_log,
    load_client_config,
    load_companion_players,
    load_companion_snapshots,
    load_definitions,
    merge_companion_acl_data,
    parse_log,
    reconstruct_overhealing,
)


class EncounterDefinitionsTests(unittest.TestCase):
    def test_encounters_ignore_realm_specific_zone_ids(self):
        combat_log = """\
11/12 13:15:00.000  ZONE_CHANGE,532,"Gruul's Lair",1
11/12 13:15:01.000  SPELL_DAMAGE,Player-1-00000001,"Tank",0x511,0x0,Creature-0-1-0-0-19044-000000000001,"Gruul the Dragonkiller",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
11/12 13:16:00.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,Creature-0-1-0-0-19044-000000000001,"Gruul the Dragonkiller",0x10a48,0x0
11/12 13:20:00.000  ZONE_CHANGE,530,"Zul'Aman",1
11/12 13:20:01.000  SPELL_DAMAGE,Player-1-00000001,"Tank",0x511,0x0,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
11/12 13:30:00.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, _ = parse_log(log_path, normalize_names=False)

        definitions = load_definitions(None)
        encounters = detect_encounters(events, definitions, confirm_window=8.0)

        self.assertEqual(
            [(encounter.encounter_id, encounter.status) for encounter in encounters],
            [(650, "completed"), (1194, "completed")],
        )


class PetOwnerAssignmentTests(unittest.TestCase):
    def test_summoned_pet_events_use_owner_source_identity(self):
        combat_log = """\
11/12 13:15:00.000  SPELL_SUMMON,Player-1-00000001,"Hunter",0x511,0x0,Pet-0-0-0-0-00000001,"Wolf",0xa48,0x0,123,1
11/12 13:15:01.000  SPELL_DAMAGE,Pet-0-0-0-0-00000001,"Wolf",0xa48,0x0,Creature-0-1-0-0-19044-000000000001,"Gruul the Dragonkiller",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=False)

        pet_attack = events[1]
        self.assertEqual(pet_attack.source_guid, "Player-1-00000001")
        self.assertEqual(pet_attack.source_name, "Hunter")
        self.assertIn('SPELL_DAMAGE,Player-1-00000001,"Hunter",', pet_attack.output_line)
        self.assertIn('Creature-0-1-0-0-19044-000000000001,"Gruul the Dragonkiller"', pet_attack.output_line)
        self.assertEqual(diagnostics["pet_event_rewrites"], 1)

    def test_spirit_bond_links_pet_to_hunter_without_summon_event(self):
        combat_log = """\
11/12 13:15:00.000  SPELL_PERIODIC_HEAL,Pet-0-1-0-0-1509702-0000000003,"Udon",0x1114,0x0,Player-1-00004216,"Caryoptera-",0x514,0x0,24529,"Spirit Bond",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,330,0.0000,0,160,160,0,0,nil
11/12 13:15:01.000  SPELL_DAMAGE,Pet-0-1-0-0-1509702-0000000003,"Udon",0x1114,0x0,Creature-0-1-0-0-19044-000000000001,"Gruul the Dragonkiller",0x10a48,0x0,25012,"Lightning Breath",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,330,0.0000,0,201,201,-1,8,0,0,0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=True)

        pet_attack = events[1]
        self.assertEqual(pet_attack.source_guid, "Player-1-00004216")
        self.assertEqual(pet_attack.source_name, "Caryoptera")
        self.assertIn('SPELL_DAMAGE,Player-1-00004216,"Caryoptera",', pet_attack.output_line)
        self.assertEqual(
            diagnostics["pet_owner_mappings"]["Pet-0-1-0-0-1509702-0000000003"],
            {"guid": "Player-1-00004216", "name": "Caryoptera"},
        )

    def test_hunter_pet_owner_events_link_hopi_to_wakinyan(self):
        combat_log = """\
11/14 16:06:21.510  SPELL_AURA_APPLIED,Player-1-0000470A,"Hopi-",0x512,0x0,Pet-0-1-0-0-1638196-0000000004,"Wakinyan",0x1112,0x0,19574,"Bestial Wrath",0x1,BUFF
11/14 16:06:21.638  SPELL_ENERGIZE,Player-1-0000470A,"Hopi-",0x512,0x0,Pet-0-1-0-0-1638196-0000000004,"Wakinyan",0x1112,0x0,34953,"Go for the Throat",0x1,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,50.0000,0.0000,2,0
11/14 16:06:21.700  SPELL_AURA_APPLIED,Player-1-0000470A,"Hopi-",0x512,0x0,Pet-0-1-0-0-1638196-0000000004,"Wakinyan",0x1112,0x0,27046,"Mend Pet",0x8,BUFF
11/14 16:06:21.752  SPELL_DAMAGE,Pet-0-1-0-0-1638196-0000000004,"Wakinyan",0x1112,0x0,Creature-0-1-0-0-23574-000056ABAA,"Akil'zon",0x10a48,0x0,25012,"Lightning Breath",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,212,212,-1,8,0,0,0,nil,nil,nil
11/14 16:06:21.800  SPELL_DAMAGE,Pet-0-1-0-0-1638196-000000000B,"Unknown",0x1112,0x0,Creature-0-1-0-0-23574-000056ABAA,"Akil'zon",0x10a48,0x0,25012,"Lightning Breath",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,212,212,-1,8,0,0,0,nil,nil,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=True)

        pet_attack = events[3]
        self.assertEqual(pet_attack.source_guid, "Player-1-0000470A")
        self.assertEqual(pet_attack.source_name, "Hopi")
        self.assertIn('SPELL_DAMAGE,Player-1-0000470A,"Hopi",', pet_attack.output_line)
        self.assertEqual(
            diagnostics["pet_owner_mappings"]["Pet-0-1-0-0-1638196-0000000004"],
            {"guid": "Player-1-0000470A", "name": "Hopi"},
        )
        self.assertEqual(events[4].source_guid, "Player-1-0000470A")

    def test_shadowfiend_and_sacrificed_demon_link_back_to_owners(self):
        combat_log = """\
11/14 16:07:25.010  SWING_DAMAGE,Pet-0-1-0-0-1720348-0000000005,"Shadowfiend",0x1111,0x0,Creature-0-1-0-0-23574-000056ABAA,"Akil'zon",0x10a48,0x0,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,116,116,-1,32,0,0,0,nil,1,nil
11/14 16:07:26.628  SPELL_ENERGIZE,Pet-0-1-0-0-1720348-0000000005,"Shadowfiend",0x1111,0x0,Player-1-000041CE,"Pfent-",0x511,0x0,34650,"Mana Leech",0x20,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,290.0000,0.0000,0,0
11/14 16:07:30.000  SPELL_DAMAGE,Pet-0-1-0-0-1555654-0000000002,"Heswena",0x1114,0x0,Creature-0-1-0-0-18836-0000895712,"Blindeye the Seer",0xa48,0x80,35298,"Gore",0x1,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,330,0.0000,0,74,74,-1,1,0,0,0,1,nil
11/14 16:07:31.000  SPELL_INSTAKILL,Pet-0-1-0-0-1555654-0000000002,"Heswena",0x1114,0x0,Player-1-000044DF,"Creeshu-",0x514,0x0,18788,"Demonic Sacrifice",0x20
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=True)

        self.assertEqual(events[0].source_name, "Pfent")
        self.assertIn('SWING_DAMAGE,Player-1-000041CE,"Pfent",', events[0].output_line)
        self.assertEqual(events[2].source_name, "Creeshu")
        self.assertIn('SPELL_DAMAGE,Player-1-000044DF,"Creeshu",', events[2].output_line)
        self.assertEqual(
            diagnostics["pet_owner_mappings"]["Pet-0-1-0-0-1720348-0000000005"],
            {"guid": "Player-1-000041CE", "name": "Pfent"},
        )
        self.assertEqual(
            diagnostics["pet_owner_mappings"]["Pet-0-1-0-0-1555654-0000000002"],
            {"guid": "Player-1-000044DF", "name": "Creeshu"},
        )

    def test_conflicting_owner_evidence_does_not_guess_for_sibling_pet_guid(self):
        combat_log = """\
11/14 16:06:21.510  SPELL_AURA_APPLIED,Player-1-0000470A,"Hopi",0x512,0x0,Pet-0-1-0-0-1638196-0000000004,"Wakinyan",0x1112,0x0,19574,"Bestial Wrath",0x1,BUFF
11/14 16:06:22.510  SPELL_AURA_APPLIED,Player-1-000041CE,"Pfent",0x511,0x0,Pet-0-1-0-0-1638196-0000000006,"Wakinyan",0x1112,0x0,19574,"Bestial Wrath",0x1,BUFF
11/14 16:06:23.510  SPELL_DAMAGE,Pet-0-1-0-0-1638196-000000000B,"Wakinyan",0x1112,0x0,Creature-0-1-0-0-23574-000056ABAA,"Akil'zon",0x10a48,0x0,25012,"Lightning Breath",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,212,212,-1,8,0,0,0,nil,nil,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=False)

        self.assertEqual(events[2].source_guid, "Pet-0-1-0-0-1638196-000000000B")
        self.assertEqual(diagnostics["unmapped_pet_guids"], [
            {"guid": "Pet-0-1-0-0-1638196-000000000B", "names": ["Wakinyan"]},
        ])


class OverhealingAndHpTrackingTests(unittest.TestCase):
    def test_overhealing_deficit_and_optional_max_hp_acl_fields(self):
        combat_log = """\
11/20 19:29:00.000  SWING_DAMAGE,Creature-0-1-0-0-23574-00000001,"Boss",0x10a48,0x0,Player-1-00000001,"Tank-",0x514,0x0,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1000,1000,-1,1,0,0,0,nil,nil,nil
11/20 19:29:01.000  SPELL_HEAL,Player-1-00000002,"Healer-",0x514,0x0,Player-1-00000001,"Tank-",0x514,0x0,25420,"Lesser Healing Wave",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1500,1500,0,0,nil
11/20 19:29:02.000  SPELL_PERIODIC_HEAL,Player-1-00000002,"Healer-",0x514,0x0,Player-1-00000001,"Tank-",0x514,0x0,33763,"Lifebloom",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,250,250,0,0,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, _ = parse_log(log_path, normalize_names=True)

        summary = reconstruct_overhealing(events, [], player_max_hp={"Tank": 15000})
        self.assertEqual(summary["total_raw_healing"], 1750)
        self.assertEqual(summary["total_effective_healing"], 1000)
        self.assertEqual(summary["total_overhealing"], 750)
        # First heal: 500 overheal, Tank back at 15000/15000
        self.assertEqual(events[1].fields[30], "500")
        self.assertEqual(events[1].fields[14], "15000")
        self.assertEqual(events[1].fields[15], "15000")
        # Second heal: 100% overheal (250)
        self.assertEqual(events[2].fields[30], "250")
        # SWING_DAMAGE describes the attacker, so the Tank's 14000 / 15000 goes on the LANDED line
        # (swing events have no spell columns, so their ACL block starts at 9, not 12)
        self.assertEqual(events[0].fields[9:13], ["0000000000000000", "0000000000000000", "0", "0"])
        landed = summary["swing_landed_lines"][0]
        self.assertIn('SWING_DAMAGE_LANDED,Creature-0-1-0-0-23574-00000001,"Boss",', landed)
        self.assertIn('"Tank",0x514,0x0,Player-1-00000001,0000000000000000,14000,15000,', landed)

    def test_life_tap_and_swd_heuristics_reduce_false_overheal(self):
        combat_log = """\
11/20 19:29:00.000  SPELL_ENERGIZE,Player-1-00000003,"Lock-",0x512,0x0,Player-1-00000003,"Lock-",0x512,0x0,31818,"Life Tap",0x20,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1200.0000,0.0000,0,0
11/20 19:29:01.000  SPELL_HEAL,Player-1-00000002,"Healer-",0x514,0x0,Player-1-00000003,"Lock-",0x512,0x0,25420,"Lesser Healing Wave",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1500,1500,0,0,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, _ = parse_log(log_path, normalize_names=True)

        summary = reconstruct_overhealing(events, [])
        # Life Tap 1200 mana / 1.2 = 1000 HP deficit -> 1000 effective, 500 overheal
        self.assertEqual(summary["total_effective_healing"], 1000)
        self.assertEqual(summary["total_overhealing"], 500)


class ProcAndClassAttributionTests(unittest.TestCase):
    def test_lifebloom_bloom_and_ilop_reattributed_to_druids(self):
        combat_log = """\
11/20 19:29:00.000  SPELL_AURA_APPLIED,Player-1-00000010,"Resto-",0x512,0x0,Player-1-00000020,"Pala-",0x514,0x0,33763,"Lifebloom",0x8,BUFF
11/20 19:29:01.000  SPELL_CAST_SUCCESS,Player-1-00000020,"Pala-",0x514,0x0,Player-1-00000020,"Pala-",0x514,0x0,27179,"Holy Shield",0x2,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0
11/20 19:29:07.000  SPELL_HEAL,Player-1-00000020,"Pala-",0x514,0x0,Player-1-00000020,"Pala-",0x514,0x0,33778,"Lifebloom",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1800,1800,0,0,nil
11/20 19:29:08.000  SPELL_DAMAGE,Player-1-00000030,"Bear-",0x514,0x0,Creature-0-1-0-0-23574-00000001,"Boss",0x10a48,0x0,33987,"Mangle (Bear)",0x1,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,500,500,-1,1,0,0,0,nil,nil,nil
11/20 19:29:09.000  SPELL_PERIODIC_HEAL,Player-1-00000020,"Pala-",0x514,0x0,Player-1-00000020,"Pala-",0x514,0x0,34299,"Improved Leader of the Pack",0x1,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,400,400,0,0,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=True)

        self.assertEqual(events[2].source_name, "Resto")
        self.assertEqual(events[4].source_name, "Bear")
        self.assertEqual(diagnostics["proc_attribution_rewrites"]["lifebloom_bloom_rewrites"], 1)
        self.assertEqual(diagnostics["proc_attribution_rewrites"]["ilop_rewrites"], 1)
        self.assertEqual(diagnostics["inferred_player_classes"]["Player-1-00000020"]["class"], "Paladin")
        self.assertEqual(diagnostics["inferred_player_classes"]["Player-1-00000020"]["cross_class_anomalies"], {})

    def test_earth_shield_heal_reattributed_to_shaman(self):
        combat_log = """\
11/20 19:29:00.000  SPELL_CAST_SUCCESS,Player-1-00000011,"Shamy-",0x514,0x0,Player-1-00000021,"Tank-",0x514,0x0,32594,"Earth Shield",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0
11/20 19:29:01.000  SPELL_AURA_APPLIED,Player-1-00000011,"Shamy-",0x514,0x0,Player-1-00000021,"Tank-",0x514,0x0,32594,"Earth Shield",0x8,BUFF
11/20 19:29:02.000  SPELL_CAST_SUCCESS,Player-1-00000021,"Tank-",0x514,0x0,Creature-0-1-0-0-23574-00000001,"Boss",0x10a48,0x0,23922,"Shield Slam",0x1,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0
11/20 19:29:05.000  SPELL_HEAL,Player-1-00000021,"Tank-",0x514,0x0,Player-1-00000021,"Tank-",0x514,0x0,379,"Earth Shield",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,790,790,0,0,nil
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, diagnostics = parse_log(log_path, normalize_names=True)

        self.assertEqual(events[3].source_name, "Shamy")
        self.assertEqual(events[3].source_guid, "Player-1-00000011")
        self.assertEqual(diagnostics["proc_attribution_rewrites"]["earth_shield_rewrites"], 1)


class WipeAndTotemTests(unittest.TestCase):
    def test_wipe_then_kill_splits_into_two_encounters_with_auto_group_size(self):
        combat_log = """\
11/12 13:15:00.000  ZONE_CHANGE,568,"Zul'Aman",1
11/12 13:15:01.000  SPELL_DAMAGE,Player-1-00000001,"Tank",0x511,0x0,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
11/12 13:15:10.000  SPELL_DAMAGE,Player-1-00000001,"Tank",0x511,0x0,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
11/12 13:16:00.000  SPELL_CAST_SUCCESS,Player-1-00000001,"Tank",0x511,0x0,Player-1-00000001,"Tank",0x511,0x0,1,"Buff",0x1
11/12 13:17:00.000  SPELL_DAMAGE,Player-1-00000001,"Tank",0x511,0x0,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0,1,"Hit",0x1,100,100,0,0,0,0
11/12 13:17:15.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,Creature-0-1-0-0-23863-000000000002,"Zul'jin",0x10a48,0x0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            log_path.write_text(combat_log, encoding="utf-8")
            events, _ = parse_log(log_path, normalize_names=False)

        definitions = load_definitions(None)
        encounters = detect_encounters(events, definitions, confirm_window=8.0, wipe_idle_seconds=30.0)
        self.assertEqual([(e.status, e.encounter_id) for e in encounters], [("wipe", 1194), ("completed", 1194)])
        out_lines, counts = build_output(events, encounters, purge=False, pre_pull=5.0, post_pull=5.0, difficulty=1, group_size=None)
        self.assertEqual(counts["synthetic_encounter_starts"], 2)
        self.assertEqual(counts["synthetic_encounter_ends"], 2)
        self.assertTrue(any('ENCOUNTER_END,1194,"Zul\'jin",1,10,0,' in line for line in out_lines))
        self.assertTrue(any('ENCOUNTER_END,1194,"Zul\'jin",1,10,1,' in line for line in out_lines))


class CompanionAclMergeTests(unittest.TestCase):
    def test_companion_lua_savedvariables_populates_acl_hp_and_resources(self):
        combat_log = """\
11/20 19:29:00.200  SPELL_CAST_SUCCESS,Player-1-00000002,"Healer-",0x514,0x0,Player-1-00000001,"Tank-",0x514,0x0,25420,"Lesser Healing Wave",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0
11/20 19:29:00.300  SPELL_HEAL,Player-1-00000002,"Healer-",0x514,0x0,Player-1-00000001,"Tank-",0x514,0x0,25420,"Lesser Healing Wave",0x8,0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0,1500,1500,0,0,nil
"""
        saved_vars = """\
CrusaderLogTrackerDB = {
    ["interval"] = 0.5,
    ["samples"] = {
        "11/20 19:29:00.000,Player-1-00000002,8200,8200,0,6400,10500",
        "11/20 19:29:00.000,Player-1-00000001,12100,15000,1,45,100",
    },
}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "tbc.log"
            lua_path = Path(temp_dir) / "CrusaderLogTracker.lua"
            log_path.write_text(combat_log, encoding="utf-8")
            lua_path.write_text(saved_vars, encoding="utf-8")
            events, _ = parse_log(log_path, normalize_names=True)
            snapshots = load_companion_snapshots(lua_path)

        summary = merge_companion_acl_data(events, snapshots, max_delta_seconds=2.0)
        self.assertEqual(summary["events_enriched"], 2)
        # SPELL_CAST_SUCCESS gets caster's (Healer) HP and Mana (resourceType=0)
        self.assertEqual(events[0].fields[12], "Player-1-00000002")
        self.assertEqual(events[0].fields[14], "8200")
        self.assertEqual(events[0].fields[15], "8200")
        self.assertEqual(events[0].fields[19], "0")
        self.assertEqual(events[0].fields[20], "6400")
        self.assertEqual(events[0].fields[21], "10500")
        # SPELL_HEAL gets target's (Tank) HP and Rage (resourceType=1)
        self.assertEqual(events[1].fields[12], "Player-1-00000001")
        self.assertEqual(events[1].fields[14], "12100")
        self.assertEqual(events[1].fields[15], "15000")
        self.assertEqual(events[1].fields[19], "1")
        self.assertEqual(events[1].fields[20], "45")
        self.assertEqual(events[1].fields[21], "100")


ACL = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,333,0.0000,0"


def cast(second, guid, name, spell_id, spell):
    return (f'11/20 19:29:{second:02d}.000  SPELL_CAST_SUCCESS,{guid},"{name}",0x512,0x0,'
            f'0000000000000000,nil,0x80000000,0x80000000,{spell_id},"{spell}",0x1,{ACL}\n')


def aura(second, kind, guid, name, spell_id, spell):
    unit = f'{guid},"{name}",0x512,0x0'
    return f'11/20 19:29:{second:02d}.000  SPELL_AURA_{kind},{unit},{unit},{spell_id},"{spell}",0x1,BUFF\n'


class ReportedIssueTests(unittest.TestCase):
    ROGUE, BEAR = "Player-1-000000A1", "Player-1-000000A2"
    PALA, PALB = "Player-1-000000B1", "Player-1-000000B2"
    HUNTER = "Player-1-000000C1"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def parse(self, text, **kwargs):
        path = self.dir / "tbc.log"
        path.write_text(text, encoding="utf-8")
        return parse_log(path, normalize_names=True, **kwargs)

    def test_self_sourced_area_aura_goes_to_its_provider(self):
        events, diagnostics = self.parse(
            cast(0, self.ROGUE, "Rogue", 26862, "Sinister Strike") + cast(0, self.BEAR, "Bear", 33987, "Mangle (Bear)")
            + aura(1, "APPLIED", self.ROGUE, "Rogue", 24932, "Leader of the Pack")
            + aura(2, "REMOVED", self.ROGUE, "Rogue", 24932, "Leader of the Pack"))
        self.assertEqual([e.source_name for e in events[2:]], ["Bear", "Bear"])
        self.assertEqual([e.dest_name for e in events[2:]], ["Rogue", "Rogue"])
        self.assertEqual(diagnostics["proc_attribution_rewrites"]["area_aura_rewrites"], 2)

    def test_ambiguous_area_aura_source_is_blanked_not_guessed(self):
        events, _ = self.parse(
            cast(0, self.ROGUE, "Rogue", 26862, "Sinister Strike") + cast(0, self.PALA, "Pala", 27137, "Flash of Light")
            + cast(0, self.PALB, "Palb", 27179, "Holy Shield")
            + aura(1, "APPLIED", self.ROGUE, "Rogue", 27149, "Devotion Aura"))
        self.assertIn("SPELL_AURA_APPLIED,0000000000000000,nil,0x80000000,0x80000000," + self.ROGUE, events[3].output_line)

    def test_blessing_a_pet_does_not_make_the_paladin_its_owner(self):
        pet = 'Pet-0-1-0-0-850447-0000000001,"Ravager",0x1112,0x0'
        bite = f'11/20 19:29:03.000  SPELL_DAMAGE,{pet},Creature-0-1-0-0-23574-000056ABAA,"Boss",0x10a48,0x0,35298,"Gore",0x1,{ACL},100,100,-1,1,0,0,0,nil,nil,nil\n'
        bless = f'11/20 19:29:01.000  SPELL_AURA_APPLIED,{self.PALA},"Pala",0x514,0x0,{pet},25895,"Greater Blessing of Salvation",0x2,BUFF\n'
        events, _ = self.parse(bless + bite)
        self.assertEqual(events[1].source_name, "Ravager")
        owner = {"Pet-0-1-0-0-850447-0000000001": {"guid": self.HUNTER, "name": "Hunter"}}
        events, _ = self.parse(bless + bite, companion_pets=owner)
        self.assertIn(f'SPELL_DAMAGE,{self.HUNTER},"Hunter",0x512,', events[1].output_line)

    def test_controlled_creature_goes_to_its_owner_only_while_controlled(self):
        guid = "Creature-0-1-0-0-17865-0000000001"
        def bite(second, flags):
            return (f'11/20 19:29:{second:02d}.000  SWING_DAMAGE,{guid},"Necromancer",{flags},0x0,'
                    f'Creature-0-1-0-0-23574-000056ABAA,"Boss",0x10a48,0x0,{ACL},100,100,-1,1,0,0,0,nil,nil,nil\n')
        lua = self.dir / "CrusaderLogTracker.lua"
        lua.write_text(f'x = {{ ["pets"] = {{ ["{guid}"] = "{self.PALA}~Pala-", }}, }}', encoding="utf-8")
        _, owners = load_companion_players(lua)
        self.assertEqual(owners[guid], {"guid": self.PALA, "name": "Pala"})
        events, _ = self.parse(bite(1, "0x1111") + bite(2, "0xa48"), companion_pets=owners)
        self.assertEqual([e.source_name for e in events], ["Pala", "Necromancer"])

    def test_swing_lines_carry_attacker_and_target_hp_separately(self):
        text = (f'11/20 19:29:01.000  SWING_DAMAGE,Pet-0-1-0-0-850447-0000000001,"Ravager",0x1112,0x0,'
                f'{self.PALA},"Pala-",0x514,0x0,{ACL},100,100,-1,1,0,0,0,nil,nil,nil\n')
        lua = self.dir / "CrusaderLogTracker.lua"
        lua.write_text(f'x = {{ "11/20 19:29:00.500,{self.PALA},8000,9000,0,7000,8000;'
                       f'11/20 19:29:00.500,{self.HUNTER},5000,6000,0,10,20", }}', encoding="utf-8")
        owner = {"Pet-0-1-0-0-850447-0000000001": {"guid": self.HUNTER, "name": "Hunter"}}
        events, _ = self.parse(text, companion_pets=owner)
        summary = merge_companion_acl_data(events, load_companion_snapshots(lua))
        reconstruct_overhealing(events, [], player_max_hp=summary["inferred_max_hp"])
        self.assertEqual(events[0].fields[9:13], [self.HUNTER, "0000000000000000", "5000", "6000"])
        landed = summary["swing_landed_lines"][0]
        # The copy keeps the cleaned names and pet owner of the original line.
        self.assertIn(f'SWING_DAMAGE_LANDED,{self.HUNTER},"Hunter",', landed)
        self.assertIn(f'"Pala",0x514,0x0,{self.PALA},0000000000000000,8000,9000,', landed)

    def test_unchanged_companion_values_stay_valid_until_the_next_sample(self):
        lua = self.dir / "CrusaderLogTracker.lua"
        lua.write_text(f'x = {{ "11/20 19:29:00.000,{self.PALA},9000,9000,0,8000,8000;11/20 19:29:10.500,{self.PALA},4000,9000,0,7000,8000", }}', encoding="utf-8")
        events, _ = self.parse(cast(9, self.PALA, "Pala", 1, "A") + cast(11, self.PALA, "Pala", 1, "A") + cast(40, self.PALA, "Pala", 1, "A"))
        merge_companion_acl_data(events, load_companion_snapshots(lua))
        self.assertEqual([e.fields[14] for e in events], ["9000", "4000", "0"])

    def test_companion_class_and_gear_are_used(self):
        lua = self.dir / "CrusaderLogTracker.lua"
        lua.write_text(f'x = {{ "P2~11/20 19:28:00.000~{self.PALA}~Pala-~PALADIN~BloodElf~70~Horde~0/49/12~1/2/3/4/5/6~1:29068:120:2999:25896.70,24033.70;16:28749:115:0:", }}', encoding="utf-8")
        players, _ = load_companion_players(lua)
        boss = 'Creature-0-1-0-0-23863-000000000002,"Zul\'jin",0x10a48,0x0'
        events, diagnostics = self.parse(
            f'11/20 19:29:01.000  SPELL_DAMAGE,{self.PALA},"Pala",0x511,0x0,{boss},1,"Hit",0x1,100,100,0,0,0,0\n'
            f'11/20 19:29:09.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{boss}\n', companion_players=players)
        info = diagnostics["inferred_player_classes"][self.PALA]
        self.assertEqual((info["class"], info["spec"], info["source"]), ("Paladin", "Protection", "companion"))
        encounters = detect_encounters(events, load_definitions(None), confirm_window=8.0)
        lines, counts = build_output(events, encounters, True, 5, 5, 1, None, companion_players=players)
        self.assertEqual((counts["combatant_info_lines"], counts["synthetic_encounter_starts"]), (1, 1))
        self.assertIn("ENCOUNTER_START", lines[0])
        self.assertIn(f"COMBATANT_INFO,{self.PALA},0,1,2,3,4,5,", lines[1])
        self.assertIn("(0,49,12),(),[(29068,120,(2999,0,0),(),(25896,70,24033,70)),(0,0,(),(),()),", lines[1])

    def test_latest_log_skips_processed_output_and_companion_is_discovered(self):
        logs = self.dir / "_classic_" / "Logs"
        saved = self.dir / "_classic_" / "WTF" / "Account" / "ME" / "SavedVariables"
        logs.mkdir(parents=True); saved.mkdir(parents=True)
        for age, name in ((100, "WoWCombatLog-1.txt"), (0, "WoWCombatLog-1_purged_norm_pets.txt")):
            (logs / name).write_text("x", encoding="utf-8")
            stamp = (logs / name).stat().st_mtime - age
            os.utime(logs / name, (stamp, stamp))
        (saved / "CrusaderLogTracker.lua").write_text("x", encoding="utf-8")
        self.assertEqual(get_latest_combat_log(logs).name, "WoWCombatLog-1.txt")
        self.assertEqual(find_companion_data([logs]), saved / "CrusaderLogTracker.lua")

    def test_results_go_into_one_folder_per_raid(self):
        log = self.dir / "WoWCombatLog-1.txt"
        log.write_text("x", encoding="utf-8")
        changed = datetime(2027, 1, 1, 0, 30).timestamp()
        os.utime(log, (changed, changed))
        day = raid_date(datetime(2026, 12, 31, 20, 0), log)  # parsed logs always say 2026
        self.assertEqual(day.year, 2026)
        self.assertEqual(raid_date(datetime(2026, 1, 1, 0, 10), log).year, 2027)
        name = "2026-12-31-200000.txt"
        def path(output, start=day):
            return build_output_path(log, output, True, True, 0, start)
        self.assertEqual(path(None), self.dir / "Raid 2026-12-31-200000" / name)
        self.assertEqual(path(self.dir / "new"), self.dir / "new" / "Raid 2026-12-31-200000" / name)
        self.assertNotEqual(path(None), path(None, day.replace(hour=22)))
        self.assertEqual(path(self.dir / "exact.txt"), self.dir / "exact.txt")

    def test_same_boss_killed_twice_in_one_log_gives_two_kills(self):
        def boss(spawn):
            return f'Creature-0-1-0-0-19044-00000000{spawn},"Gruul the Dragonkiller",0x10a48,0x0'
        def hit(at, spawn):
            return f'12/28 {at}.000  SPELL_DAMAGE,{self.PALA},"Pala",0x511,0x0,{boss(spawn)},1,"Hit",0x1,100,100,0,0,0,0\n'
        def died(at, spawn):
            return f"12/28 {at}.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{boss(spawn)}\n"
        text = (hit("19:00:00", "01") + died("19:00:20", "01") + hit("19:00:21", "01") + hit("19:10:00", "01")  # leftovers, no new pull
                + hit("21:00:00", "02") + hit("21:05:00", "02") + died("21:05:20", "02"))
        events, _ = self.parse(text)
        found = detect_encounters(events, load_definitions(None), confirm_window=8.0)
        self.assertEqual([(e.status, e.start_line_number) for e in found], [("completed", 1), ("wipe", 5), ("completed", 6)])

    def test_encounter_ids_match_the_game_table(self):
        found = {e["name"]: (e["encounter_id"], e["instance_id"]) for e in load_definitions(None)["encounters"]}
        expected = {
            "Attumen the Huntsman": (652, 532), "Prince Malchezaar": (661, 532), "Nightbane": (662, 532),
            "High King Maulgar": (649, 565), "Gruul the Dragonkiller": (650, 565), "Magtheridon": (651, 544),
            "Void Reaver": (731, 550), "High Astromancer Solarian": (732, 550), "Kael'thas Sunstrider": (733, 550),
            "Akil'zon": (1189, 568), "Nalorakk": (1190, 568),
        }
        self.assertEqual({name: found[name] for name in expected}, expected)
        self.assertEqual(len({v[0] for v in found.values()}), len(found))

    def test_kaelthas_phases_stay_one_fight(self):
        # Timings from the 23 December kill: 139 s of weapons and a 47 s break in the last phase.
        names = {"T": (20064, "Thaladred the Darkener"), "S": (20060, "Lord Sanguinar"), "C": (20062, "Grand Astromancer Capernian"),
                 "E": (20063, "Master Engineer Telonicus"), "K": (19622, "Kael'thas Sunstrider"), "W": (21271, "Infinity Blade")}
        def unit(key):
            return f'Creature-0-1-0-0-{names[key][0]}-0000000001,"{names[key][1]}",0x10a48,0x0'
        def line(at, key, died=False):
            stamp = f"12/23 23:{at // 60:02d}:{at % 60:02d}.000"
            if died:
                return f"{stamp}  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{unit(key)}\n"
            return f'{stamp}  SPELL_DAMAGE,{self.PALA},"Pala",0x511,0x0,{unit(key)},1,"Hit",0x1,100,100,0,0,0,0\n'
        hits = [(840 + i * 20, key) for i, key in enumerate("TTSSCCEEE")] + [(1030, "W"), (1115, "W")]
        hits += [(1159 + i * 20, key) for i, key in enumerate("CTESCTES")] + [(1300 + i * 20, "K") for i in range(5)]
        hits += [(1427 + i * 20, "K") for i in range(7)]
        text = "".join(line(*hit) for hit in hits[:-1])
        deaths = "".join(line(1548, key, True) for key in "TSCEK")
        for body, status in ((text + deaths, "completed"), (text + line(1900, "T"), "wipe")):
            events, _ = self.parse(body)
            found = [e for e in detect_encounters(events, load_definitions(None), confirm_window=8.0) if e.encounter_id == 733]
            self.assertEqual(found[0].status, status)
            self.assertEqual(found[0].start_line_number, 1)
            self.assertEqual(len(found), 1 if status == "completed" else 2)

    def test_lurker_dive_is_one_fight(self):
        # 23 December: 62 s without Lurker while his adds were fought.
        boss = 'Creature-0-1-0-0-21217-0000000001,"The Lurker Below",0x10a48,0x0'
        add = 'Creature-0-1-0-0-21873-0000000002,"Coilfang Guardian",0x10a48,0x0'
        def hit(at, target):
            return f'12/23 20:{at // 60:02d}:{at % 60:02d}.000  SPELL_DAMAGE,{self.PALA},"Pala",0x511,0x0,{target},1,"Hit",0x1,100,100,0,0,0,0\n'
        text = "".join(hit(at, boss) for at in (300, 302, 320, 400)) + hit(430, add) + "".join(hit(at, boss) for at in (462, 480))
        text += f"12/23 20:08:20.000  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{boss}\n"
        events, _ = self.parse(text)
        found = [e for e in detect_encounters(events, load_definitions(None), confirm_window=8.0) if e.encounter_id == 624]
        self.assertEqual([e.status for e in found], ["completed"])

    def test_absorbs_are_credited_to_the_shield_caster(self):
        mob = 'Creature-0-1-0-0-21246-0000000001,"Sporebat",0xa48,0x0'
        tank, priest = 'Player-1-00000001,"Tank-",0x514,0x0', 'Player-1-00000002,"Priest-",0x514,0x0'
        acl = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,332,0.0000,0"
        def aura(second, kind, who, spell):
            return f"12/23 20:00:{second:02d}.000  SPELL_AURA_{kind},{who},{tank},{spell},0x2,BUFF\n"
        miss = f'SPELL_MISSED,{mob},{tank},38924,"Spore Burst",0x8,ABSORB,nil,587,0\n'
        text = (f"12/23 20:00:01.000  {miss}" + aura(2, "APPLIED", priest, '25218,"Power Word: Shield"') + f"12/23 20:00:03.000  {miss}"
                + aura(4, "APPLIED", tank, '37515,"Blade Turning"')
                + f"12/23 20:00:05.000  SWING_DAMAGE,{mob},{tank},{acl},300,300,-1,1,0,0,500,nil,nil,nil\n"
                + aura(6, "REMOVED", priest, '25218,"Power Word: Shield"') + aura(6, "REMOVED", tank, '37515,"Blade Turning"')
                + f"12/23 20:00:07.000  {miss}")
        events, _ = self.parse(text)
        result = reconstruct_absorbs(events)
        self.assertEqual((result["casters"], result["uncredited"]), ({"Priest": 887, "Tank": 200}, 1174))
        spell, swing = result["lines"][2][0], result["lines"][4]
        self.assertTrue(spell.rstrip().endswith('38924,"Spore Burst",0x8,Player-1-00000002,"Priest",0x514,0x0,25218,"Power Word: Shield",0x2,587,587,nil'))
        self.assertEqual((len(spell.split(",")), len(swing), len(swing[0].split(","))), (22, 2, 19))
        self.assertTrue(swing[1].rstrip().endswith("300,800,nil"))

    def test_raid_report_recaps_deaths_breaks_and_potions(self):
        mob, boss = 'Creature-0-1-0-0-17899-0000000009,"Necromancer",0xa48,0x0', 'Creature-0-1-0-0-21217-0000000001,"The Lurker Below",0x10a48,0x0'
        mage, pala = 'Player-1-00000001,"<Mage>",0x514,0x0', f'{self.PALA},"Pala",0x511,0x0'
        acl = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,332,0.0000,0"
        nobody = "0000000000000000,nil,0x80000000,0x80000000"
        def hit(source, target, amount):
            return f'SPELL_DAMAGE,{source},{target},1,"Smite",0x1,{acl},{amount},{amount},-1,1,0,0,0,nil,nil,nil'
        def poly(kind, on):
            return f'SPELL_AURA_{kind},{mage},{on},12826,"Polymorph",0x40,DEBUFF'
        other = mob.replace("09,", "08,")
        rows = [(0, hit(pala, boss, 5)), (1, hit(pala, boss, 5)), (2, poly("APPLIED", mob)), (9, hit(pala, mob, 7)), (9, poly("REMOVED", mob)),
                (10, poly("APPLIED", other)), (12, hit(pala, other, 9)), (12, poly("REMOVED", other)), (12, f"UNIT_DIED,{nobody},{other}"),
                (13, f'SPELL_CAST_SUCCESS,{mage},{nobody},28499,"Restore Mana",0x1,{acl}'), (14, hit(boss, mage, 9000)),
                (15, f"UNIT_DIED,{nobody},{mage}"), (20, hit(pala, boss, 5)), (21, f"UNIT_DIED,{nobody},{boss}")]
        events, _ = self.parse("".join(f"12/23 20:00:{at:02d}.000  {row}\n" for at, row in rows))
        fights = [e for e in detect_encounters(events, load_definitions(None), confirm_window=8.0) if e.encounter_id == 624]
        path = self.dir / "raid.report.html"
        data = write_report(path, events, fights, {"Pala": "Paladin"}, "test", DAMAGE_AMOUNT_FIELD_INDEX, ACL_EVENT_BASE_INDEX)
        self.assertEqual([(b["who"], b["after"]) for b in data["breaks"]], [(["Pala"], 7.0)])  # the mob that just died is no break
        self.assertEqual([(d["who"], d["killer"]["amount"], d["fight"]) for d in data["deaths"]], [("<Mage>", 9000, 0)])
        self.assertEqual(data["consumables"]["<Mage>"]["in boss fights"], 1)
        self.assertEqual([(u["item"], u["fight"]) for u in data["used"]], [("Super Mana Potion", 0)])
        page = path.read_text(encoding="utf-8")
        self.assertIn("&lt;Mage&gt;", page)
        self.assertIn("<b>1x</b> Super Mana Potion", page)
        self.assertIn("""querySelectorAll('a[href^="#f"]').forEach""", page)  # one broken quote stops every button on the page
        self.assertNotIn("<Mage>", page)

    def test_raid_awards_count_presses_once_and_find_odd_deaths(self):
        a, b = 'Player-1-00000001,"Ann",0x514,0x0', 'Player-1-00000002,"<Bob>",0x514,0x0'
        mob, nobody = 'Creature-0-1-0-0-17899-0000000009,"Ghoul",0xa48,0x0', "0000000000000000,nil,0x80000000,0x80000000"
        acl = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,332,0.0000,0"
        def hit(source, target, spell, amount):
            return f'SPELL_DAMAGE,{source},{target},1,"{spell}",0x1,{acl},{amount},{amount},-1,1,0,0,0,nil,nil,nil'
        def cast(who, spell):
            return f'SPELL_CAST_SUCCESS,{who},{nobody},1,"{spell}",0x1,{acl}'
        rows = [(0, hit(a, mob, "Smite", 500)), (1, cast(a, "Life Tap")), (1, cast(a, "Life Tap"))]
        rows += [(at, cast(b, "Snowball")) for at in (3, 5, 7)]
        rows += [(9, f"ENVIRONMENTAL_DAMAGE,{nobody},{b},{acl},Falling,4000,4000,0,1,0,0,0,nil,nil,nil"), (9, f"UNIT_DIED,{nobody},{b}"),
                 (20, hit(b, a, "Static Charge", 3000)), (20, f"UNIT_DIED,{nobody},{a}")]
        events, _ = self.parse("".join(f"12/23 20:00:{at:02d}.000  {row}\n" for at, row in rows))
        data = analyse(events, [], DAMAGE_AMOUNT_FIELD_INDEX, ACL_EVENT_BASE_INDEX)
        stats = collect(events, data, DAMAGE_AMOUNT_FIELD_INDEX)
        self.assertEqual(stats["c"]["taps"]["Ann"], 1)
        self.assertEqual({t: (w, v) for t, w, v, *_ in awards(data, stats)}, {
            "Biggest hit": ("Ann", "500"), "With friends like these": ("<Bob>", "3,000"),
            "Gravity tester": ("<Bob>", "4,000"), "Snowball sniper": ("<Bob>", "3"),
        })
        odd = dict(odd_deaths(data, stats))
        self.assertIn("ground", odd["<Bob>"])
        self.assertIn("<Bob>'s Static Charge", odd["Ann"])
        page, _ = awards_page(data, stats, "test", {})
        self.assertNotIn("<Bob>", page)

    def test_stray_innervates_need_enough_casts_and_pfent_in_the_raid(self):
        ann, bob, pfent = ('Player-1-00000001,"Ann",0x514,0x0', 'Player-1-00000002,"Bob",0x514,0x0', 'Player-1-00000003,"Pfent",0x514,0x0')
        nobody = "0000000000000000,nil,0x80000000,0x80000000"
        acl = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,332,0.0000,0"

        def card(stray, with_pfent=True):
            casts = [(ann, bob)] * (stray - 3) + [(bob, ann)] * 2 + [(bob, nobody)] + ([(ann, pfent)] * 2 if with_pfent else [])
            rows = [f"12/23 20:{6 * i % 60:02d}:{i:02d}.000  SPELL_CAST_SUCCESS,{who},{on},29166,\"Innervate\",0x8,{acl}\n"
                    for i, (who, on) in enumerate(casts)]
            rows = [row.replace(" 20:", f" {10 + 6 * i // 60}:", 1) for i, row in enumerate(rows)]
            rows.insert(1, rows[0])  # logged twice, counted once
            if with_pfent:
                rows.append(f'12/23 13:00:00.000  SPELL_CAST_SUCCESS,{pfent},{nobody},1,"Shadowform",0x20,{acl}\n')
            events, _ = self.parse("".join(rows))
            data = analyse(events, [], DAMAGE_AMOUNT_FIELD_INDEX, ACL_EVENT_BASE_INDEX)
            found = awards(data, collect(events, data, DAMAGE_AMOUNT_FIELD_INDEX))
            return next((a[1:4] for a in found if a[0] == "Pfent was right there"), None)

        self.assertEqual(card(10), (
            "Pfent", "10", "Innervates went to others, 2 to Pfent. Main culprit: Ann (7)"))
        self.assertIsNone(card(9))
        self.assertIsNone(card(12, with_pfent=False))

    def test_dry_spell_needs_time_and_others_and_skips_being_dead(self):
        def spell(innervates, deaths=(), acted=(5, 100, 290, 390)):
            data = {"fights": [{"name": "Boss", "start": 0, "end": 400}], "deaths": [{"who": "Pfent", "t": t} for t in deaths]}
            found = dry_spells(data, {"acted": {"Pfent": list(acted)}, "innervates": [(t, "Ann", who) for t, who in innervates]})
            return [(since, until, others) for since, until, _, others in found]

        self.assertEqual(spell([(50, "Bob"), (60, "Ann")]), [(0, 400, 2)])
        self.assertEqual(spell([(50, "Bob"), (60, "Ann"), (190, "Pfent")]), [(0, 190, 2)])
        self.assertEqual(spell([(50, "Bob")]), [])
        self.assertEqual(spell([(50, "Bob"), (60, "Ann"), (170, "Pfent"), (300, "Pfent")]), [])
        self.assertEqual(spell([(150, "Bob"), (160, "Ann")], deaths=[120]), [])
        self.assertEqual(spell([(50, "Bob"), (60, "Ann")], acted=()), [])

    def test_boss_moments_find_the_story_of_a_fight(self):
        def death(who, t, spell="Toxic Spores"):
            return {"who": who, "t": t, "fight": 0, "killer": {"spell": spell, "source": "Vashj", "amount": 1}}
        fights = [{"name": "Vashj", "start": 0, "end": 500, "kill": True, "boss_hp": None, "phase": 1},
                  {"name": "Al'ar", "start": 600, "end": 800, "kill": False, "boss_hp": 4.0, "phase": 1},
                  {"name": "Kael", "start": 900, "end": 1100, "kill": False, "boss_hp": 5.0, "phase": 1}]
        data = {"fights": fights, "deaths": [death(n, t) for n, t in (("A", 369), ("B", 371), ("C", 372), ("D", 373), ("E", 450))],
                "used": [{"t": t, "who": "Pfent", "kind": "Mana potion", "item": "Super Mana Potion", "fight": 0} for t in (100, 230, 360)]}
        stats = {"acted": {"Pfent": [5, 400]}, "innervates": [(200, "X", "A"), (300, "Y", "B")],
                 "fight_damage": {0: Counter(A=60, B=10, C=10, D=10, E=10)}, "busy": {"F": [1, 100, 101], "A": [300, 450]}}
        found = {card[0]: card[1:4] for card, _ in moments(data, stats)}
        self.assertEqual(found[ "Dry spell"], ("Pfent", "8:20", "without an Innervate on Vashj, living on 3 mana potions or runes. Others got 2"))
        self.assertEqual(found["Domino effect"][:2], ("Vashj", "4 down"))
        self.assertEqual(found["Murder weapon"][:2], ("Toxic Spores", "5 kills"))
        self.assertEqual(found["One-man army"][:2], ("A", "60%"))
        self.assertEqual(found["Panic drinking"][:2], ("Pfent", "3"))
        self.assertEqual(found["Coffee break"][:2], ("F", "1:39"))  # A was dead during the longer gap
        self.assertEqual(found["So close"][:2], ("Kael", "5%"))  # 4% in the first of Al'ar's two phases is not close

    def test_cards_fill_whole_rows_and_rotate(self):
        steady = [(t, "Ann", "1", "", 0.1) for t in ("Potion sommelier", "Biggest hit", "Floor inspector", "Most dispels")]
        goofy = [(f"Goofy {i}", "Ann", "1", "", 1 + i / 10) for i in range(8)]
        bosses = [(("Domino effect", "V", "", "", 2.0), "V"), (("Murder weapon", "V", "", "", 1.9), "V"), (("Coffee break", "A", "", "", 1.0), "K")]
        titles = lambda *args: [card[0] for card in pick_cards(*args)]
        first = titles(steady + goofy, bosses)
        self.assertEqual(first[:3], ["Biggest hit", "Most dispels", "Potion sommelier"])  # the fourth would start a new row
        self.assertEqual(first[3:9], [f"Goofy {i}" for i in (7, 6, 5, 4, 3, 2)])
        self.assertEqual(first[9:], ["Domino effect", "Coffee break", "Murder weapon"])
        second = titles(steady + goofy, bosses, [set(first[3:9])])
        self.assertEqual(second[3:5], ["Goofy 1", "Goofy 7"])
        self.assertIn("Goofy 0", second)
        self.assertEqual(titles(goofy[:5], bosses[:2]), ["Goofy 4", "Goofy 3", "Goofy 2"])

    def test_warcraft_logs_link_is_added_later_and_survives_publishing(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout.decode("utf-8")
        repo, remote = self.dir / "repo", self.dir / "remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        git("config", "user.name", "t")
        git("config", "user.email", "t@example.com")
        git("remote", "add", "origin", str(remote))
        git("commit", "-q", "--allow-empty", "-m", "start")
        git("push", "-q", "origin", "HEAD:pages")
        awards_file = self.dir / "a.html"
        awards_file.write_text("<section class='card'><h2>Can&#x27;t touch this</h2></section>", encoding="utf-8")
        for day in ("2026-12-23", "2026-12-25"):
            publish_to_pages(repo, day, {"awards.html": awards_file}, title="Raid", summary="1 kills")
        link = clean_wcl_url("https://classic.warcraftlogs.com/reports/AbC123?fight=3#type=healing")
        self.assertEqual(link, "https://classic.warcraftlogs.com/reports/AbC123")
        self.assertTrue(publish_to_pages(repo, None, {}, wcl=link).endswith("/2026-12-25/"))
        publish_to_pages(repo, "2026-12-25", {"awards.html": awards_file}, title="Raid", summary="2 kills")
        page = git("show", "origin/pages:2026-12-25/index.html")
        self.assertIn(link, page)
        self.assertIn("2 kills", page)
        self.assertNotIn("warcraftlogs", git("show", "origin/pages:2026-12-23/index.html"))
        self.assertEqual(recent_award_titles(repo, "2026-12-25"), [{"Can't touch this"}])
        with self.assertRaises(ValueError):
            publish_to_pages(repo, "2026-01-01", {}, wcl=link)
        # Raids on one day get their own page and link; the older date-only page stays.
        early, late = "2026-12-28-193000", "2026-12-28-220500"
        for raid, title in ((early, "Zul'Aman"), (late, "Karazhan")):
            publish_to_pages(repo, raid, {"awards.html": awards_file}, title=title, summary="1 kills")
        publish_to_pages(repo, early, {}, wcl=link)
        self.assertIn(link, git("show", f"origin/pages:{early}/index.html"))
        self.assertNotIn(link, git("show", f"origin/pages:{late}/index.html"))
        index = git("show", "origin/pages:index.html")
        self.assertEqual([index.count(f'href="{raid}/"') for raid in (early, late, "2026-12-25")], [1, 1, 1])
        self.assertLess(index.index(late), index.index(early))
        self.assertIn("2026-12-28 22:05", index)
        self.assertEqual(len(recent_award_titles(repo, late)), 2)
        with self.assertRaisesRegex(ValueError, "Several raids"):
            publish_to_pages(repo, "2026-12-28", {}, wcl=link)
        for bad in ("https://evil.example/reports/AbC123", "https://notwarcraftlogs.com/reports/a", "https://classic.warcraftlogs.com/guild/1"):
            with self.assertRaises(ValueError):
                clean_wcl_url(bad)

    def test_grounding_totem_summon_and_report_outcome(self):
        shaman = 'Player-1-00002CA0,"Opilka",0x514,0x0'
        boss = 'Creature-0-1-0-0-21212-0000539F62,"Lady Vashj",0x10a48,0x0'
        totem = 'Creature-0-1-0-0-5925-0000896126,"Grounding Totem",0x2114,0x0'
        nobody = "0000000000000000,nil,0x80000000,0x80000000"
        acl = "0000000000000000,0000000000000000,0,0,0,0,0,-1,0,0,0,0.00,0.00,332,0.0000,0"
        rows = [
            (10, f'SPELL_CAST_SUCCESS,{shaman},{nobody},8177,"Grounding Totem",0x8,{acl}'),
            (12, f'SPELL_CAST_SUCCESS,{boss},{totem},38509,"Shock Blast",0x8,{acl}'),
            (12, f'SPELL_DAMAGE,{boss},{totem},38509,"Shock Blast",0x8,{acl},8855,8855,-1,8,0,0,0,nil,nil,nil'),
            (12, f'UNIT_DESTROYED,{nobody},{totem}'),
            (25, f'SPELL_CAST_SUCCESS,{shaman},{nobody},8177,"Grounding Totem",0x8,{acl}'),
            (35, f'SPELL_CAST_SUCCESS,{shaman},{nobody},10614,"Windfury Totem",0x8,{acl}'),
            (50, f'SPELL_CAST_SUCCESS,{shaman},{nobody},8177,"Grounding Totem",0x8,{acl}'),
        ]
        events, _ = self.parse("".join(f"12/23 21:22:{at:02d}.000  {row}\n" for at, row in rows))
        summons = reconstruct_totem_summons(events)
        self.assertEqual(summons["summoned"], 1)
        self.assertIn(f'SPELL_SUMMON,{shaman},{totem},8177,"Grounding Totem",0x8', summons["lines"][0][0])
        data = analyse(events, [], DAMAGE_AMOUNT_FIELD_INDEX, ACL_EVENT_BASE_INDEX)
        self.assertEqual(
            [(g["outcome"], g["spell"], g["amount"]) for g in data["groundings"]],
            [("consumed", "Shock Blast", 8855), ("replaced", None, None), ("expired", None, None)],
        )

    def test_broken_config_is_reported(self):
        config = self.dir / "config.json"
        config.write_text('{"wow_dir": "D:\\WoW"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_client_config(config)


if __name__ == "__main__":
    unittest.main()
