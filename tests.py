import ast
import os
import shutil
import tempfile
import unittest
import types
import sys

import parser
import writer


ROOT = os.path.dirname(os.path.abspath(__file__))


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="audit-tests-")
        self.legacy = os.path.join(self.work, "legacy201.py")
        self.openmv = os.path.join(self.work, "Openmv450.py")
        shutil.copy2(os.path.join(ROOT, "legacy201.py"), self.legacy)
        shutil.copy2(os.path.join(ROOT, "Openmv450.py"), self.openmv)

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def read(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def load_legacy_functions(self, names):
        tree = ast.parse(self.read(self.legacy))
        nodes = [
            node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        module = ast.Module(body=nodes, type_ignores=[])
        namespace = {}
        exec(compile(ast.fix_missing_locations(module), self.legacy, "exec"), namespace)
        return namespace

    def load_resolver(self):
        tree = ast.parse(self.read(os.path.join(ROOT, "configurator.py")))
        nodes = [
            node for node in tree.body
            if isinstance(node, (ast.Assign, ast.FunctionDef))
            and (
                isinstance(node, ast.FunctionDef) and node.name in ("normalize_choice_value", "resolve_firmware_files")
                or isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "CANONICAL_FIRMWARE_FILES" for target in node.targets)
            )
        ]
        ns = {"os": os}
        exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), "configurator.py", "exec"), ns)
        return ns["resolve_firmware_files"]

    def test_selected_folder_missing_legacy(self):
        resolve_firmware_files = self.load_resolver()
        selected = os.path.join(self.work, "only-openmv")
        os.makedirs(selected)
        shutil.copy2(os.path.join(ROOT, "Openmv450.py"), os.path.join(selected, "Openmv450.py"))
        resolved, missing = resolve_firmware_files(
            ROOT, selected_folder=selected
        )
        self.assertIsNone(resolved)
        self.assertIn("legacy201.py", missing)

    def test_selected_folder_missing_openmv(self):
        resolve_firmware_files = self.load_resolver()
        selected = os.path.join(self.work, "only-legacy")
        os.makedirs(selected)
        shutil.copy2(os.path.join(ROOT, "legacy201.py"), os.path.join(selected, "legacy201.py"))
        resolved, missing = resolve_firmware_files(
            ROOT, selected_folder=selected
        )
        self.assertIsNone(resolved)
        self.assertIn("Openmv450.py", missing)

    def test_selected_folder_ignores_old_copies(self):
        resolve_firmware_files = self.load_resolver()
        old = os.path.join(self.work, "old")
        selected = os.path.join(self.work, "selected")
        os.makedirs(old)
        os.makedirs(selected)
        shutil.copy2(os.path.join(ROOT, "legacy201.py"), os.path.join(old, "legacy201.py"))
        shutil.copy2(os.path.join(ROOT, "Openmv450.py"), os.path.join(old, "Openmv450.py"))
        shutil.copy2(os.path.join(ROOT, "legacy201.py"), os.path.join(selected, "legacy201.py"))
        shutil.copy2(os.path.join(ROOT, "Openmv450.py"), os.path.join(selected, "Openmv450.py"))
        resolved, missing = resolve_firmware_files(
            ROOT, selected_folder=selected
        )
        self.assertFalse(missing)
        self.assertEqual(os.path.dirname(resolved[0]), selected)
        self.assertEqual(os.path.dirname(resolved[1]), selected)

    def test_approach_stops_for_absence_invalid_and_unexpected_payload(self):
        ns = self.load_legacy_functions(["decode_payload_int", "stop_motors", "algorithm_approach"])
        class Motor:
            def __init__(self):
                self.commands = []
            def pwm(self, value):
                self.commands.append(value)
            def brake(self):
                self.commands.append("BRAKE")

        motor_e = Motor()
        motor_f = Motor()
        ns["motorE"] = motor_e
        ns["motorF"] = motor_f
        ns["openmv"] = types.SimpleNamespace(get=lambda: None)
        ns["NO_TAG_VALUE"] = 9999999
        ns["NO_TAG_TIMEOUT"] = 1.0
        ns["CENTER_X"] = 50
        ns["DIST_SLOW_THRESHOLD"] = 25
        ns["FWD_PWM_SLOW"] = 40
        ns["ARC_PWM_SLOW"] = 40
        ns["FWD_PWM_FAST"] = 60
        ns["ARC_PWM_FAST"] = 50
        ns["DEADBAND_X"] = 4
        ns["TAP_INTERVAL"] = 0.25
        ns["TAP_TIME"] = 0.10
        ns["time"] = types.SimpleNamespace(time=lambda: 1.0)
        ns["sleep"] = lambda seconds: None

        payloads = iter([
            "0315505",
            9999999,
            "BAD",
            "0515505",
            "0315105",
        ])
        ns["read_openmv_payload"] = lambda: next(payloads)

        def decode(raw):
            if raw == 9999999:
                return None
            try:
                s = str(int(raw)).zfill(7)
                return int(s[0:2]), int(s[2:4]), int(s[4:6]), int(s[6])
            except Exception:
                return None
        ns["decode_payload_int"] = decode

        result = ns["algorithm_approach"](3, 12)
        self.assertTrue(result)
        self.assertIn("BRAKE", motor_e.commands)
        self.assertIn("BRAKE", motor_f.commands)

    def test_parser_reads_configs(self):
        legacy_vars = parser.parse_config_file(self.legacy)
        openmv_vars = parser.parse_config_file(self.openmv)
        self.assertTrue(any(v.name == "LISTA_DE_TAGS" for v in legacy_vars))
        self.assertTrue(any(v.name == "LISTA_DE_RECENTER" for v in legacy_vars))
        self.assertTrue(any(v.name == "TAG_ALVO" for v in openmv_vars))
        self.assertTrue(any(v.name == "ALPHA" for v in openmv_vars))

    def test_isolated_alpha_update(self):
        before = self.read(self.openmv)
        writer.save_changes_transactionally({self.openmv: {"ALPHA": 0.21}})
        after = self.read(self.openmv)
        self.assertNotEqual(before, after)
        self.assertIn("ALPHA = 0.21", after)

    def test_isolated_dist_stop_update(self):
        text = self.read(self.legacy)
        self.assertIn("DIST_STOP_MAIN = 12", text)
        self.assertIn("DIST_STOP_RECENTER = 45", text)
        self.assertIn("DIST_STOP_RETURN = 12", text)
        self.assertNotIn("# @label: Distância final", text)

    def test_tag_sync_update(self):
        writer.save_changes_transactionally({
            self.legacy: {"LISTA_DE_TAGS": "[3]"},
            self.openmv: {"TAG_ALVO": 3},
        })
        writer.validate_synchronization([self.legacy, self.openmv])

    def test_isolated_tag_change_detects_mismatch(self):
        with self.assertRaises(ValueError):
            writer.save_changes_transactionally({
                self.legacy: {"LISTA_DE_TAGS": "[5]"},
            })

    def test_recenter_update_synchronizes_both_firmwares(self):
        writer.save_changes_transactionally({
            self.legacy: {"LISTA_DE_RECENTER": "[4]"},
            self.openmv: {"TAG_RECENTER": 4},
        })
        legacy_text = self.read(self.legacy)
        openmv_text = self.read(self.openmv)
        self.assertIn("LISTA_DE_RECENTER = [4]", legacy_text)
        self.assertIn("TAG_RECENTER = 4", openmv_text)
        self.assertNotIn("LISTA_DE_RECENTER = [[4]]", legacy_text)
        writer.validate_synchronization([self.legacy, self.openmv])

    def test_recenter_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "TAG_RECENTER"):
            writer.save_changes_transactionally({
                self.legacy: {"LISTA_DE_RECENTER": "[4]"}
            })

    def test_transaction_rolls_back_after_replacement_failure(self):
        before_legacy = self.read(self.legacy)
        before_openmv = self.read(self.openmv)
        real_replace = os.replace
        calls = {"count": 0}

        def failing_replace(src, dst):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("falha simulada")
            return real_replace(src, dst)

        os.replace = failing_replace
        try:
            with self.assertRaises(OSError):
                writer.save_changes_transactionally({
                    self.legacy: {"DIST_STOP": 13},
                    self.openmv: {"ALPHA": 0.21},
                })
        finally:
            os.replace = real_replace

        self.assertEqual(before_legacy, self.read(self.legacy))
        self.assertEqual(before_openmv, self.read(self.openmv))

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            parser.parse_config_file(os.path.join(self.work, "missing.py"))

    def test_imu_constants(self):
        text = self.read(self.legacy)
        tree = ast.parse(text)
        values = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id in ("PWM", "TAP", "TOL"):
                    values[target.id] = ast.literal_eval(node.value)
        self.assertEqual(values, {"PWM": 40, "TAP": 0.04, "TOL": 5})

    def test_openmv_dynamic_tag_compatibility(self):
        text = self.read(self.openmv)
        self.assertIn("def resolve_expected_id(current_mode, stage_targets=STAGE_TARGETS):", text)
        self.assertIn("def select_target_tag(tags, expected_id):", text)
        self.assertIn("if abs(tag.id) == expected_id:", text)
        self.assertIn("payload_str", text)
        self.assertIn("IIXXDDY", text)

    def test_openmv_tag_selection_scenarios(self):
        tree = ast.parse(self.read(self.openmv))
        nodes = [
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "select_target_tag"
        ]
        ns = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), self.openmv, "exec"), ns)
        select = ns["select_target_tag"]

        class Tag:
            def __init__(self, tag_id, rect=(0, 0, 20, 20)):
                self.id = tag_id
                self.rect = rect

        tags = [Tag(3), Tag(5), Tag(0)]
        self.assertEqual(select(tags, 3).id, 3)
        self.assertEqual(select(tags, 5).id, 5)
        self.assertEqual(select(tags, 0).id, 0)
        self.assertIsNone(select(tags, 4))
        self.assertIsNone(select(tags, None))
        self.assertIsNone(select([Tag(3, (0, 0, 1, 1))], 3))

        larger = Tag(3, (0, 0, 30, 30))
        self.assertIs(select([Tag(3), larger], 3), larger)

    def test_approach_persistent_loss_and_momentary_recovery(self):
        ns = self.load_legacy_functions(["decode_payload_int", "stop_motors", "algorithm_approach"])
        ns["NO_TAG_VALUE"] = 9999999
        ns["NO_TAG_TIMEOUT"] = 1.0
        ns["CENTER_X"] = 50
        ns["DIST_SLOW_THRESHOLD"] = 25
        ns["FWD_PWM_SLOW"] = 40
        ns["ARC_PWM_SLOW"] = 40
        ns["FWD_PWM_FAST"] = 60
        ns["ARC_PWM_FAST"] = 50
        ns["DEADBAND_X"] = 4
        ns["TAP_INTERVAL"] = 0.25
        ns["TAP_TIME"] = 0.10
        ns["sleep"] = lambda seconds: None
        ns["openmv"] = types.SimpleNamespace(get=lambda: None)

        class Motor:
            def __init__(self):
                self.commands = []
            def pwm(self, value):
                self.commands.append(value)
            def brake(self):
                self.commands.append("BRAKE")
        ns["motorE"] = Motor()
        ns["motorF"] = Motor()

        clock = {"now": 0.0}
        ns["time"] = types.SimpleNamespace(time=lambda: clock["now"])

        def decode(raw):
            if raw == 9999999:
                return None
            try:
                s = str(int(raw)).zfill(7)
                return int(s[0:2]), int(s[2:4]), int(s[4:6]), int(s[6])
            except Exception:
                return None
        ns["decode_payload_int"] = decode

        reads = iter([9999999, "0315105"])
        ns["read_openmv_payload"] = lambda: next(reads)
        clock["now"] = 0.5
        self.assertTrue(ns["algorithm_approach"](3, 12))

        reads = iter([9999999, 9999999])
        ns["read_openmv_payload"] = lambda: next(reads)
        clock["now"] = 0.0
        original_time = ns["time"]
        class PersistentTime:
            @staticmethod
            def time():
                clock["now"] += 1.1
                return clock["now"]
        ns["time"] = PersistentTime()
        self.assertFalse(ns["algorithm_approach"](3, 12))

    def test_circular_imu_boundary_and_positive_negative(self):
        ns = self.load_legacy_functions(["retorna_yaw", "stop_motors"])
        braked = []
        ns["stop_motors"] = lambda: braked.append(True)
        ns["sleep"] = lambda seconds: None
        ns["TOL"] = 5
        ns["PWM"] = 40
        ns["TAP"] = 0.04

        def run_sequence(sequence, target):
            values = iter(sequence)
            ns["get_yaw"] = lambda: next(values)
            left = []
            right = []
            ns["tapinha_yaw_esquerda"] = lambda: left.append(True)
            ns["tapinha_yaw_direita"] = lambda: right.append(True)
            return ns["retorna_yaw"](target), left, right

        result, left, right = run_sequence([179, -179], -179)
        self.assertTrue(result)

        result, left, right = run_sequence([-179, 179], 179)
        self.assertTrue(result)

        result, left, right = run_sequence([0, 90, 180, -179, -90, 0], 45)
        self.assertFalse(result)

        result, left, right = run_sequence([30, 30, 30], 45)
        self.assertFalse(result)

    def test_real_execute_mission_plan_success_and_align_failure(self):
        tree = ast.parse(self.read(self.legacy))
        names = (
            "LISTA_DE_TAGS", "LISTA_DE_RECENTER", "DIST_STOP_MAIN",
            "DIST_STOP_RECENTER", "DIST_STOP_RETURN", "STATE_MAIN",
            "STATE_TRANSITION_RECENTER", "STATE_RECENTER",
            "STATE_TRANSITION_RETURN", "STATE_RETURN", "STATE_END",
        )
        nodes = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = [
                    target.id for target in node.targets
                    if isinstance(target, ast.Name)
                ]
                if any(target in names for target in targets):
                    nodes.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name in (
                "execute_mission_plan", "state_scan", "state_center",
                "state_approach", "state_align_imu",
                "state_transition_recenter", "state_transition_return",
            ):
                nodes.append(node)

        ns = {}
        exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), self.legacy, "exec"), ns)

        events = []
        ns["stop_motors"] = lambda: events.append("STOP")
        ns["state_scan"] = lambda ids: events.append(("SCAN", tuple(ids))) or (
            3 if ids == [3] else (5 if ids == [5] else 0)
        )
        ns["state_center"] = lambda tag_id: events.append(("CENTER", tag_id)) or True
        ns["state_approach"] = lambda tag_id, dist: events.append(("APPROACH", tag_id, dist)) or True
        ns["state_align_imu"] = lambda yaw: events.append(("ALIGN", yaw)) or True
        ns["state_transition_recenter"] = lambda yaw0, yawr: events.append(("TRANSITION_RECENTER", yaw0, yawr)) or True
        ns["state_transition_return"] = lambda yawr: events.append(("TRANSITION_RETURN", yawr)) or True

        self.assertTrue(ns["execute_mission_plan"](0))
        stages = [event[0] if isinstance(event, tuple) else event for event in events]
        self.assertLess(stages.index("SCAN"), stages.index("ALIGN"))
        self.assertIn(("APPROACH", 3, 12), events)
        self.assertIn(("APPROACH", 5, 45), events)
        self.assertIn(("APPROACH", 0, 12), events)

        events.clear()
        ns["state_align_imu"] = lambda yaw: events.append(("ALIGN_FAIL", yaw)) or False
        self.assertFalse(ns["execute_mission_plan"](0))
        self.assertIn("STOP", events)
        self.assertFalse(any(isinstance(event, tuple) and event[0] == "TRANSITION_RECENTER" for event in events))

    def test_integrated_mission_mock(self):
        names = [
            "decode_payload_int", "read_openmv_payload", "stop_motors",
            "tapaogiro", "tapinha", "algorithm_scan", "algorithm_center",
            "algorithm_approach", "retorna_yaw",
        ]
        ns = self.load_legacy_functions(names)

        class Motor:
            def __init__(self):
                self.commands = []
            def pwm(self, value):
                self.commands.append(value)
            def brake(self):
                self.commands.append("BRAKE")

        ns["motorE"] = Motor()
        ns["motorF"] = Motor()
        ns["openmv"] = types.SimpleNamespace(get=lambda: None)
        ns["NO_TAG_VALUE"] = 9999999
        ns["EXPECTED_PAYLOAD_LEN"] = 7
        ns["CENTER_X"] = 50
        ns["CENTER_TOLERANCE"] = 3
        ns["DIST_SLOW_THRESHOLD"] = 25
        ns["FWD_PWM_SLOW"] = 40
        ns["ARC_PWM_SLOW"] = 40
        ns["FWD_PWM_FAST"] = 60
        ns["ARC_PWM_FAST"] = 50
        ns["DEADBAND_X"] = 4
        ns["TAP_INTERVAL"] = 0.25
        ns["TAP_TIME"] = 0.10
        ns["INTERVALO_TAPAO"] = 0.8
        ns["INTERVALO_TAPINHA"] = 0.50
        ns["TAPAO_TIMEOUT_MS"] = 30000
        ns["DUR_TAPAO"] = 50
        ns["DUR_TAPINHA"] = 20
        ns["PWM_TAPAO"] = 60
        ns["PWM_TAPINHA"] = 60
        ns["NO_TAG_TIMEOUT"] = 1.0
        ns["PWM"] = 40
        ns["TAP"] = 0.04
        ns["TOL"] = 5
        ns["sleep"] = lambda seconds: None
        ns["time"] = types.SimpleNamespace(
            ticks_ms=lambda: 0,
            ticks_diff=lambda now, start: 0,
            time=lambda: 1.0,
        )
        ns["tapaogiro"] = lambda: None
        ns["tapinha"] = lambda x: None

        def decode(raw):
            try:
                s = str(int(raw)).zfill(7)
                return int(s[0:2]), int(s[2:4]), int(s[4:6]), int(s[6])
            except Exception:
                return None
        ns["decode_payload_int"] = decode

        ns["read_openmv_payload"] = lambda: "0350505"
        ns["stop_motors"] = lambda: ns["motorE"].brake()
        self.assertEqual(ns["algorithm_scan"]([3]), 3)
        self.assertTrue(ns["algorithm_center"](3))

        payloads = iter(["0315505", "0315105"])
        ns["read_openmv_payload"] = lambda: next(payloads)
        self.assertTrue(ns["algorithm_approach"](3, 12))

        ns["get_yaw"] = iter([0, 0]).__next__
        ns["tapinha_yaw_esquerda"] = lambda: None
        ns["tapinha_yaw_direita"] = lambda: None
        ns["stop_motors"] = lambda: None
        ns["sleep"] = lambda seconds: None
        self.assertTrue(ns["retorna_yaw"](0))

    def test_selected_folder_priority(self):
        resolve_firmware_files = self.load_resolver()
        selected = os.path.join(self.work, "selected")
        os.makedirs(selected)
        shutil.copy2(os.path.join(ROOT, "legacy201.py"), os.path.join(selected, "legacy201.py"))
        shutil.copy2(os.path.join(ROOT, "Openmv450.py"), os.path.join(selected, "Openmv450.py"))
        resolved, missing = resolve_firmware_files(
            ROOT,
            selected_folder=selected,
            candidates=[os.path.join(selected, "legacy201.py"), os.path.join(selected, "Openmv450.py")],
        )
        self.assertFalse(missing)
        self.assertEqual(os.path.dirname(resolved[0]), selected)
        self.assertEqual(os.path.dirname(resolved[1]), selected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
