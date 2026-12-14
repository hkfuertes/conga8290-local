"""YAML/profile checks only; no Home Assistant or LAN connection."""
from pathlib import Path
import ast
import asyncio
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock
import yaml

CONGA_PRODUCT = "kofl9ubyyyfznpxw"  # product id checked at cloud discovery


class ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = yaml.safe_load((Path(__file__).resolve().parents[1] /
                                      'cecotec_conga8290_vacuum.yaml').read_text())

    def test_reinstall_button_writes_the_filename_expected_by_tuya_local(self):
        root = Path(__file__).resolve().parents[1]
        source = root / 'custom_components/cecotec_conga/coordinator.py'
        # Execute the real installer without importing Home Assistant or robot code.
        method = next(node for node in ast.walk(ast.parse(source.read_text()))
                      if isinstance(node, ast.FunctionDef)
                      and node.name == 'install_tuya_local_profile')
        namespace = {'Path': Path, '__file__': str(source)}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), 'exec'), namespace)
        with tempfile.TemporaryDirectory() as tmp:
            config = SimpleNamespace(path=lambda path: str(Path(tmp) / path))
            coordinator = SimpleNamespace(hass=SimpleNamespace(config=config))
            install = namespace['install_tuya_local_profile']
            target = Path(install(coordinator))
            self.assertEqual(target, Path(tmp) / 'custom_components/tuya_local/devices/cecotec_conga8290_vacuum.yaml')
            expected = (root / 'cecotec_conga8290_vacuum.yaml').read_bytes()
            self.assertEqual(target.read_bytes(), expected)
            target.write_text('stale profile')
            self.assertEqual(Path(install(coordinator)).read_bytes(), expected)
            target.write_text('custom profile')
            install(coordinator, False)
            self.assertEqual(target.read_text(), 'custom profile')
            target.unlink()
            self.assertEqual(Path(install(coordinator, False)).read_bytes(), expected)

    def test_startup_retries_only_the_failed_matching_tuya_entry(self):
        source = (Path(__file__).resolve().parents[1] /
                  'custom_components/cecotec_conga/__init__.py')
        method = next(node for node in ast.walk(ast.parse(source.read_text()))
                      if isinstance(node, ast.AsyncFunctionDef)
                      and node.name == 'reload_failed_tuya_local')
        error = object()
        namespace = {'HomeAssistant': object,
                     'ConfigEntryState': SimpleNamespace(SETUP_ERROR=error)}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), 'exec'), namespace)
        entries = [
            SimpleNamespace(entry_id='failed-conga', data={'type': 'cecotec_conga8290_vacuum'}, state=error),
            SimpleNamespace(entry_id='loaded-conga', data={'type': 'cecotec_conga8290_vacuum'}, state=object()),
            SimpleNamespace(entry_id='other-device', data={'type': 'other'}, state=error),
        ]
        config_entries = SimpleNamespace(async_entries=Mock(return_value=entries),
                                         async_reload=AsyncMock())
        asyncio.run(namespace['reload_failed_tuya_local'](SimpleNamespace(config_entries=config_entries)))
        config_entries.async_entries.assert_called_once_with('tuya_local')
        config_entries.async_reload.assert_awaited_once_with('failed-conga')

    def test_profile_targets_the_same_supported_product_as_the_selector(self):
        profile = self.profile
        self.assertEqual(profile['products'][0]['id'], CONGA_PRODUCT)
        self.assertEqual(profile['products'][0]['manufacturer'], 'Cecotec')
        self.assertEqual([item['entity'] for item in profile['entities'][:5]],
                          ['vacuum', 'sensor', 'sensor', 'sensor', 'select'])

    def test_extension_primary_dp_names_match_entity_platforms(self):
        names = {'select': 'option', 'switch': 'switch', 'number': 'value',
                 'sensor': 'sensor', 'button': 'button'}
        for entity in self.profile['entities'][5:]:
            self.assertEqual(entity['dps'][0]['name'], names[entity['entity']])

    def test_extensions_are_optional_and_never_force_queries(self):
        for entity in self.profile['entities'][5:]:
            for dp in entity['dps']:
                self.assertIs(dp.get('optional'), True)
                self.assertFalse(dp.get('force', False))

    def test_selects_have_unique_display_options_and_wire_values(self):
        for entity in self.profile['entities']:
            if entity['entity'] != 'select':
                continue
            mapping = entity['dps'][0]['mapping']
            self.assertEqual(len(mapping), len({item['value'] for item in mapping}))
            self.assertEqual(len(mapping), len({item['dps_val'] for item in mapping}))

    def test_cleaning_dimensions_are_separate_and_wire_spellings_preserved(self):
        selects = {entity.get('name', entity.get('translation_key')): entity['dps'][0]
                   for entity in self.profile['entities'] if entity['entity'] == 'select'}
        self.assertEqual({name: selects[name]['id'] for name in
                          ['Work mode', 'Cleaning pattern', 'Mopping intensity', 'mopping']},
                         {'Work mode': 41, 'Cleaning pattern': 105,
                          'Mopping intensity': 53, 'mopping': 10})
        self.assertEqual({item['dps_val'] for item in selects['Cleaning pattern']['mapping']},
                         {'auto', 'clean_thoroughly', 'acrubbing', 'border', 'espiral', 'espiral_cuadrada'})

    def test_experimental_and_destructive_controls_disabled_by_default(self):
        guarded_ids = {4, 12, 13, 16, 18, 20, 22, 24, 36, 37, 38, 39, 42, 46, 47,
                       49, 50, 51, 52, 101, 103, 106, 109, 142, 143, 144, 145, 146}
        for entity in self.profile['entities']:
            if any(dp['id'] in guarded_ids for dp in entity['dps']):
                self.assertIs(entity.get('hidden'), True)
        ids = {dp['id'] for entity in self.profile['entities'] for dp in entity['dps']}
        self.assertTrue(guarded_ids <= ids)

    def test_telemetry_is_not_exposed_as_writable_controls(self):
        for entity in self.profile['entities']:
            for dp in entity['dps']:
                if dp['id'] in {17, 19, 21, 23, 29, 30, 31, 40, 43, 120, 128}:
                    self.assertEqual(entity['entity'], 'sensor')
                self.assertNotIn(dp['id'], {14, 15, 32, 33, 34, 35, 107, 110, 147})
        life = [dp for entity in self.profile['entities'] for dp in entity['dps']
                if dp['id'] in {17, 19, 21, 23}]
        self.assertEqual(len(life), 4)
        self.assertTrue(all(dp['unit'] == 'min' for dp in life))

    def test_sensor_enum_options_require_enum_device_class(self):
        # HA rejects these during registration, which can also break the
        # integration's receive loop if a failed entity stays registered.
        for entity in self.profile['entities']:
            if entity['entity'] != 'sensor':
                continue
            options = [item['value'] for dp in entity['dps']
                       for item in dp.get('mapping', []) if isinstance(item.get('value'), str)]
            if options:
                self.assertEqual(entity.get('class'), 'enum', entity.get('name'))
