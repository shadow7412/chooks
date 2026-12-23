import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.firmware_identity import ROOT, PACKAGE, IDENTITY, MANIFEST, DEPENDENCIES, fingerprint, refresh, previous


class FirmwareIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in (PACKAGE, IDENTITY, MANIFEST, DEPENDENCIES):
            dest = self.root/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/path,dest)

    def test_identical_source_ui_release_does_not_change_marker(self):
        initial = refresh(self.root,check=True)
        package = (self.root/PACKAGE).read_bytes()
        self.assertEqual(refresh(self.root,"0.2.0b7"),initial)
        self.assertEqual((self.root/PACKAGE).read_bytes(),package)
        self.assertEqual(json.loads((self.root/MANIFEST).read_text())["version"],"0.2.0b7")
        self.assertEqual(previous(self.root)["RELEASE_MARKERS"]["0.2.0b7"],initial)
        self.assertEqual(refresh(self.root,check=True),initial)

    def test_shared_code_and_pinned_dependency_changes_rotate_identity(self):
        initial = refresh(self.root,check=True)
        (self.root/PACKAGE).write_bytes((self.root/PACKAGE).read_bytes().replace(b'queue_capacity: "512"',b'queue_capacity: "513"'))
        with self.assertRaisesRegex(ValueError,"Stale"):
            refresh(self.root,check=True)
        next_marker = refresh(self.root,"0.2.0b7")
        self.assertNotEqual(initial,next_marker)
        self.assertTrue(next_marker.startswith("0.2.0b7+fw."))
        self.assertEqual(previous(self.root)["RELEASE_MARKERS"]["0.2.0b6"],initial)
        (self.root/DEPENDENCIES).write_text("esphome==2026.12.3\n")
        self.assertNotEqual(refresh(self.root,"0.2.0b8"), next_marker)
        self.assertEqual(refresh(self.root,check=True),previous(self.root)["TARGET_MARKER"])

    def test_per_reader_files_secrets_and_generated_marker_are_not_hashed(self):
        initial=fingerprint(self.root)
        (self.root/"firmware/secrets.yaml").write_text("wifi_password: this-is-not-read\n")
        (self.root/"firmware/chooks.yaml").write_text("substitutions: {bay_number: 9}\n")
        (self.root/PACKAGE).write_text((self.root/PACKAGE).read_text().replace(previous(self.root)["TARGET_MARKER"],"0.0.0"))
        self.assertEqual(fingerprint(self.root),initial)
        with self.assertRaisesRegex(ValueError,"Stale"):
            refresh(self.root,check=True)
        self.assertEqual(refresh(self.root),previous(self.root)["TARGET_MARKER"])

    def test_new_shared_file_is_hashed(self):
        initial=fingerprint(self.root)
        (self.root/"firmware/packages/helper.h").write_text("int helper();")
        self.assertNotEqual(fingerprint(self.root),initial)
