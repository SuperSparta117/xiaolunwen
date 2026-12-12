import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from er import eval as ev
from er.experiments import FEATURES, vector
from er.features import (
    ALL_GROUPS,
    FIELD_GROUP,
    SCHEMA_16,
    SCHEMA_22,
    encode_pair,
    encode_row,
    pair_features,
)
from er.pipeline_config import load_config


class TestFeatureEncoder(unittest.TestCase):
    def test_base_features_match_legacy(self):
        self.assertEqual(list(SCHEMA_16), list(FEATURES))

    def test_encode_pair_matches_legacy_vector(self):
        query = {
            "id": "q",
            "name": "龙湖花园一期",
            "area": "渝北区",
            "street": "人和街道",
            "address": "",
            "type": "住宅",
            "lng": 106.5,
            "lat": 29.5,
            "coords_trust": True,
            "poi_district": "两江新区",
            "admin_resolved": True,
            "admin_lng": 106.5,
            "admin_lat": 29.5,
            "admin_unit_id": ("渝北区", "人和街道"),
        }
        candidate = {
            "id": "b",
            "name": "龙湖花园",
            "area": "渝北区",
            "street": "人和镇",
            "address": "重庆市渝北区人和街道龙湖花园",
            "type": "住宅",
            "lng": 106.51,
            "lat": 29.51,
            "coords_trust": True,
            "poi_district": "两江新区",
            "admin_resolved": True,
            "admin_lng": 106.5,
            "admin_lat": 29.5,
            "admin_unit_id": ("渝北区", "人和街道"),
        }
        raw = dict(pair_features(query, candidate))
        raw["poi_distance_m"] = 0.0 if raw["poi_distance_m"] is None else raw["poi_distance_m"]
        raw["admin_center_distance_m"] = -1.0 if raw["admin_center_distance_m"] is None else raw["admin_center_distance_m"]
        expected = vector({key: str(value) for key, value in raw.items()}, use_poi=True, use_text=True, use_admin_center=True)
        actual = encode_pair(query, candidate, schema=SCHEMA_16)
        self.assertEqual(len(expected), len(actual))
        for left, right in zip(expected, actual):
            self.assertAlmostEqual(float(left), float(right), places=9)

    def test_group_switches_zero_columns(self):
        row = {field: 1.0 for field in SCHEMA_16}
        row["poi_distance_m"] = 1000.0
        row["admin_center_distance_m"] = 1000.0
        full = encode_row(row)
        e1 = encode_row(row, groups=[group for group in ALL_GROUPS if group != "admin_center"])
        self.assertEqual(e1[-2:], [0.0, 0.0])
        self.assertEqual(full[-2:], [0.5, 1.0])
        e2 = encode_row(row, groups=[group for group in ALL_GROUPS if group != "poi"])
        poi_indices = [index for index, field in enumerate(SCHEMA_16) if FIELD_GROUP[field] == "poi"]
        self.assertTrue(all(e2[index] == 0.0 for index in poi_indices))
        all_off = encode_row(row, groups=[])
        self.assertTrue(all(value == 0.0 for value in all_off))

    def test_masking_zeroes_only_name_columns(self):
        row = {field: 1.0 for field in SCHEMA_16}
        masked = encode_row(row, masked=True)
        self.assertEqual(masked[0], 0.0)
        self.assertEqual(masked[1], 0.0)
        self.assertEqual(masked[2], 1.0)

    def test_schema_22_has_structure(self):
        self.assertEqual(len(SCHEMA_22), 22)
        row = {field: 1.0 for field in SCHEMA_22}
        encoded = encode_row(row, schema=SCHEMA_22)
        self.assertEqual(encoded[-6:], [1.0] * 6)
        disabled = encode_row(row, schema=SCHEMA_22, groups=[group for group in ALL_GROUPS if group != "structure"])
        self.assertEqual(disabled[-6:], [0.0] * 6)


class TestBaselineMasking(unittest.TestCase):
    def test_fellegi_sunter_masks_only_name(self):
        from er.baselines_classic import FellegiSunterScorer

        scorer = FellegiSunterScorer()
        query = {"name": "A小区", "address": "X路1号", "area": "X区", "street": "Y街道", "type": "住宅"}
        candidate = {"name": "A小区", "address": "X路1号", "area": "X区", "street": "Y街道", "type": "住宅"}
        vector = scorer._vector(query, candidate, True)
        self.assertEqual(vector["name"], "masked")
        for field in ("address", "area", "street", "type"):
            self.assertNotEqual(vector[field], "masked", field)


class TestEvalHelpers(unittest.TestCase):
    def test_mask_is_deterministic(self):
        first = ev.entity_is_masked("q1", 42, 0.5)
        second = ev.entity_is_masked("q1", 42, 0.5)
        self.assertEqual(first, second)
        self.assertIsInstance(first, bool)

    def test_threshold_on_separated_scores(self):
        scores = [0.1, 0.2, 0.9, 0.95]
        labels = [0, 0, 1, 1]
        positive, negative = ev.histogram_from_scores(scores, labels, bins=100)
        threshold = ev.threshold_from_histogram(positive, negative)
        self.assertGreater(threshold, 0.2)
        self.assertLessEqual(threshold, 0.9)

    def test_threshold_single_bin_predicts_none(self):
        positive, negative = ev.histogram_from_scores([0.0, 0.0, 0.0, 0.0], [0, 0, 1, 1], bins=100)
        self.assertEqual(ev.threshold_from_histogram(positive, negative), float("inf"))

    def test_threshold_all_answer_predicts_none(self):
        positive = np.zeros(100, dtype=np.int64)
        negative = np.zeros(100, dtype=np.int64)
        positive[10] = 10   # positives only at low score
        negative[50] = 100  # negatives at higher score
        self.assertEqual(ev.threshold_from_histogram(positive, negative), float("inf"))

    def test_aggregate_predictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "query_sets.csv"
            row = ev.aggregate_predictions(
                [("q1", {"a"}, ["a", "b"], [0.9, 0.1])],
                threshold=0.5,
                rho=0.0,
                method="Full Model",
                pool_sizes={"q1": 2},
                output_path=output,
                model_type="lightgbm",
                candidate_count_per_query=2,
                query_label_state="test",
                evaluation_label_caveat="caveat",
            )
            self.assertEqual((row["TP"], row["FP"], row["FN"], row["TN"]), (1, 0, 0, 1))
            self.assertEqual(row["precision"], 1.0)
            self.assertEqual(row["recall"], 1.0)
            self.assertTrue(output.exists())


class TestPipelineConfig(unittest.TestCase):
    def test_task_configs_load(self):
        root = Path(__file__).resolve().parents[2]
        cfg_a = load_config(root / "configs" / "task_a.yaml")
        self.assertEqual(cfg_a["task"], "A")
        self.assertEqual(cfg_a["candidates"]["mode"], "full")
        self.assertEqual(len(cfg_a["features"]["schema"]), 16)
        for model in cfg_a["models"]:
            self.assertNotIn("structure", model["groups"])

        cfg_b = load_config(root / "configs" / "task_b.yaml")
        self.assertEqual(cfg_b["task"], "B")
        self.assertEqual(cfg_b["candidates"]["mode"], "district")
        self.assertEqual(len(cfg_b["features"]["schema"]), 22)
        self.assertIn("structure", cfg_b["models"][0]["groups"])


class TestRunnerGolden(unittest.TestCase):
    def test_rule_exact_end_to_end(self):
        from er.runner import run_main
        from er.tasks import TaskData

        root = Path(__file__).resolve().parents[2]
        cfg = load_config(root / "configs" / "task_a.yaml")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            assets = tmp_path / "assets"
            assets.mkdir()
            header = "query_id,candidate_id,label,split," + ",".join(SCHEMA_16) + "\n"
            row = "q1,c1,1,validation," + ",".join(["0"] * len(SCHEMA_16)) + "\n"
            for name in ("pairs_train.csv", "pairs_validation.csv", "pairs_test.csv"):
                (assets / name).write_text(header + row, encoding="utf-8")
            (assets / "feature_manifest.json").write_text("{}", encoding="utf-8")

            queries = {
                "q1": {
                    "id": "q1", "name": "A小区", "area": "X区", "street": "Y街道",
                    "address": "", "type": "住宅", "coords_trust": False,
                    "poi_district": "", "admin_resolved": False,
                }
            }
            candidates = [
                {"id": "c1", "name": "A小区", "area": "X区", "street": "Y街道", "address": "", "type": "住宅", "coords_trust": False},
                {"id": "c2", "name": "B小区", "area": "X区", "street": "Y街道", "address": "", "type": "住宅", "coords_trust": False},
            ]
            task = TaskData(
                task_id="A",
                queries=queries,
                candidates=candidates,
                gold={"q1": {"c1"}},
                validation_ids=["q1"],
                test_ids=["q1"],
                query_splits={"q1": "test"},
                schema=SCHEMA_16,
                mask_fields=("name_exact", "name_similarity"),
                candidate_mode="full",
                stats={},
            )
            cfg["data"]["assets_dir"] = str(assets)
            cfg["models"] = [{"name": "rule", "rule": "exact", "groups": ["text"]}]
            cfg["output"]["dir"] = str(tmp_path / "out")
            cfg["output"]["comparison"] = "comparison.csv"
            cfg["output"]["manifest"] = "manifest.json"
            cfg["evaluation"]["candidate_pool"] = None
            result = run_main(dict(cfg), task, ratios=[0.0], models=["rule"])
            summary = result["rows"][0]
            self.assertEqual((summary["TP"], summary["FP"], summary["FN"], summary["TN"]), (1, 0, 0, 1))
            self.assertEqual(summary["precision"], 1.0)
            self.assertEqual(summary["recall"], 1.0)
            with (tmp_path / "out" / "rho_0_rule_query_sets.csv").open(encoding="utf-8") as handle:
                sets = list(csv.DictReader(handle))
            self.assertEqual(json.loads(sets[0]["predicted_candidate_ids"]), ["c1"])


if __name__ == "__main__":
    unittest.main()
