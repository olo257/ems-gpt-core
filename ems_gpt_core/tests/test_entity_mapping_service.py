import json
from pathlib import Path
import tempfile
import unittest

from entity_mapping_service import ENTITY_KEYS, load_entity_mapping


class EntityMappingTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "entity-map.json"
        self.data = {"schema_version": 1,
                     "entities": {key: f"sensor.example_{key}" for key in ENTITY_KEYS},
                     "pv_forecast_entities": {"today": ["sensor.example_a", "sensor.example_b"],
                                              "tomorrow": ["sensor.example_c", "sensor.example_d"]}}

    def load(self):
        self.path.write_text(json.dumps(self.data))
        return load_entity_mapping(self.path, "sensor.example_garden")

    def test_exact_mapping(self):
        entities, pv = self.load()
        self.assertEqual(entities, dict(self.data["entities"], outside_temperature="sensor.example_garden"))
        self.assertEqual(pv["today"], ("sensor.example_a", "sensor.example_b"))

    def test_missing_file(self):
        with self.assertRaisesRegex(RuntimeError, "ENTITY_MAP_REQUIRED"):
            load_entity_mapping(self.path, "sensor.example_garden")

    def test_missing_or_unexpected_keys(self):
        for entity_data in ({}, dict(self.data["entities"], extra="sensor.example_extra")):
            with self.subTest(entity_data=bool(entity_data)):
                self.data["entities"] = entity_data
                with self.assertRaisesRegex(RuntimeError, "ENTITY_MAP_REQUIRED"):
                    self.load()

    def test_bad_pv_pair(self):
        self.data["pv_forecast_entities"]["today"] = ["sensor.example_a"]
        with self.assertRaisesRegex(RuntimeError, "ENTITY_MAP_REQUIRED"):
            self.load()

    def test_invalid_identifier(self):
        self.data["entities"][next(iter(ENTITY_KEYS))] = "invalid"
        with self.assertRaisesRegex(RuntimeError, "ENTITY_MAP_REQUIRED"):
            self.load()

    def test_duplicate_json_key(self):
        self.path.write_text('{"schema_version": 1, "schema_version": 1}')
        with self.assertRaisesRegex(RuntimeError, "ENTITY_MAP_REQUIRED"):
            load_entity_mapping(self.path, "sensor.example_garden")
