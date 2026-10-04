import unittest
from unittest.mock import patch
from nordterm.launch import terminal_environment, prepare_launch, exit_description

class LaunchTests(unittest.TestCase):
    def test_portable_runtime_does_not_leak_into_host_tools(self):
        original = {'APPDIR': '/tmp/bundle', 'APPDIR_EXEC_PATH': '/tmp/bundle/usr/bin/python3',
                    'APPRUN_ORIGINAL_APPIMAGE': '/tmp/NordTerm.AppImage',
                    'APPRUN_STARTUP_APPIMAGE': '/tmp/NordTerm.AppImage',
                    'OPENSSL_CONF': '/tmp/bundle/openssl.cnf', 'OPENSSL_MODULES': '/tmp/bundle/modules',
                    'OPENSSL_ENGINES': '/tmp/bundle/engines',
                    'LD_LIBRARY_PATH': '/tmp/bundle/lib', 'LD_PRELOAD': '/tmp/bundle/hooks.so',
                    'PYTHONHOME': '/tmp/bundle/usr', 'PYTHONPATH': '/tmp/bundle/python',
                    'PATH': '/tmp/bundle/usr/bin:/usr/bin:/bin',
                    'XDG_DATA_DIRS': '/tmp/bundle/usr/share:/usr/share',
                    'SSH_AUTH_SOCK': '/run/user/1000/agent', 'SSH_ASKPASS_REQUIRE': 'force',
                    'DISPLAY': ':42', 'LANG': 'ru_RU.UTF-8'}
        env = terminal_environment(original)
        self.assertFalse(any(key.startswith(('APPDIR', 'APPRUN_', 'LD_', 'PYTHON', 'OPENSSL_')) for key in env))
        self.assertEqual(env['PATH'], '/usr/bin:/bin')
        self.assertEqual(env['XDG_DATA_DIRS'], '/usr/share')
        self.assertEqual(env['SSH_AUTH_SOCK'], original['SSH_AUTH_SOCK'])
        self.assertEqual(env['DISPLAY'], ':42')
        self.assertEqual(env['SSH_ASKPASS_REQUIRE'], 'never')
        self.assertIn('PYTHONHOME', original)

    def test_ssh_uses_system_client_not_path_wrapper(self):
        with patch('nordterm.launch.shutil.which', return_value='/usr/bin/ssh') as which:
            argv, env = prepare_launch(['ssh', '-p', '22', 'server'], {'PATH': '/custom/bin'}, flatpak=False)
            which.assert_called_once_with('ssh', path='/usr/bin:/bin')
            self.assertEqual(argv, ['/usr/bin/ssh', '-p', '22', 'server'])

    def test_flatpak_keeps_host_process_attached_to_terminal(self):
        argv, env = prepare_launch(['ssh', 'server'], {}, flatpak=True)
        self.assertIn('--host', argv)
        self.assertIn('--env=SSH_ASKPASS_REQUIRE=never', argv)
        self.assertEqual(argv[-2:], ['ssh', 'server'])
        self.assertNotIn('xdg-open', argv)

    def test_exit_code_is_not_raw_wait_status(self):
        self.assertEqual(exit_description(255 << 8), 'Process exited: 255')
        self.assertEqual(exit_description(0), 'Process exited: 0')
        self.assertEqual(exit_description(15), 'Process terminated by signal 15')
