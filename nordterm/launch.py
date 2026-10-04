"""Launch host tools in a PTY without inheriting a portable GUI runtime."""
import os
from pathlib import Path
import shutil
from .i18n import tr

SYSTEM_PATH = '/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin'


def terminal_environment(environ=None):
    env = dict(os.environ if environ is None else environ)
    appdir = env.get('APPDIR')
    if appdir:
        # AppRun's linker, Python and GTK paths belong to the GUI only.
        for key in list(env):
            if key.startswith(('APPDIR', 'APPIMAGE', 'APPRUN_', 'LD_')) or key in {
                'PYTHONHOME', 'PYTHONPATH', 'GI_TYPELIB_PATH', 'GTK_PATH',
                'GTK_EXE_PREFIX', 'GTK_DATA_PREFIX', 'GDK_PIXBUF_MODULEDIR',
                'GDK_PIXBUF_MODULE_FILE', 'GIO_MODULE_DIR', 'GSETTINGS_SCHEMA_DIR',
                'GCONV_PATH', 'ARGV0', 'OPENSSL_CONF', 'OPENSSL_MODULES', 'OPENSSL_ENGINES',
            }:
                env.pop(key, None)
        for key in ('PATH', 'XDG_DATA_DIRS', 'XDG_CONFIG_DIRS'):
            value = ':'.join(p for p in env.get(key, '').split(':')
                             if p and not (p == appdir or p.startswith(appdir.rstrip('/') + '/')))
            if value:
                env[key] = value
            else:
                env.pop(key, None)
    env.setdefault('PATH', SYSTEM_PATH)
    env['TERM'] = 'xterm-256color'
    # Authentication prompts belong to the controlling VTE terminal.
    env['SSH_ASKPASS_REQUIRE'] = 'never'
    return env


def prepare_launch(argv, environ=None, flatpak=None):
    argv = list(argv)
    env = terminal_environment(environ)
    if flatpak is None:
        flatpak = Path('/.flatpak-info').exists()
    if flatpak:
        return ['/usr/bin/flatpak-spawn', '--host', '--watch-bus',
                '--env=TERM=xterm-256color', '--env=SSH_ASKPASS_REQUIRE=never', *argv], env
    # Use the OS client with its matching crypto policies and system libraries.
    # Do not resolve an AppImage's bundled ssh, or a GUI launcher named ssh.
    if argv[0] in ('ssh', 'sftp'):
        executable = shutil.which(argv[0], path='/usr/bin:/bin')
        if not executable:
            raise ValueError(f'{argv[0]} is not installed on this Linux host. Install OpenSSH client tools.')
    elif os.path.isabs(argv[0]):
        executable = argv[0]
    else:
        executable = shutil.which(argv[0], path=env['PATH'])
        if not executable:
            raise ValueError(f'Command not found: {argv[0]}')
    argv[0] = executable
    return argv, env


def exit_description(wait_status):
    code = os.waitstatus_to_exitcode(wait_status)
    return tr('Process exited: {code}').format(code=code) if code >= 0 else tr('Process terminated by signal {signal}').format(signal=-code)
