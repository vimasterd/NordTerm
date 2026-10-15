"""Packaging keeps the portable and sandboxed launchers on the same configuration."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from nordterm import __version__

ROOT = Path(__file__).resolve().parents[1]

class PackagingTests(unittest.TestCase):
    def test_flatpak_uses_host_config_without_changing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            bin_dir = home / 'bin'; bin_dir.mkdir()
            python = bin_dir / 'python3'
            python.write_text('#!/bin/sh\nprintf "%s" "$XDG_CONFIG_HOME"\n')
            python.chmod(0o755)
            env = dict(os.environ, HOME=tmp, PATH=str(bin_dir),
                       XDG_CONFIG_HOME=str(home / 'sandbox'))
            env.pop('HOST_XDG_CONFIG_HOME', None)
            launcher = ROOT / 'packaging/flatpak-launcher'
            result = subprocess.check_output(['/bin/sh', str(launcher)], env=env, text=True)
            self.assertEqual(result, str(home / '.config'))
            env['HOST_XDG_CONFIG_HOME'] = str(home / 'custom')
            result = subprocess.check_output(['/bin/sh', str(launcher)], env=env, text=True)
            self.assertEqual(result, str(home / 'custom'))
            self.assertFalse((home / '.config').exists())

    def test_appstream_release_matches_application(self):
        tree = ET.parse(ROOT / 'packaging/io.github.vimasterd.NordTerm.metainfo.xml')
        self.assertEqual(tree.find('releases/release').get('version'), __version__)
        self.assertEqual(tree.findtext('launchable'), 'io.github.vimasterd.NordTerm.desktop')
