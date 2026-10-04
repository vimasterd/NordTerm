"""File operations over a POSIX SSH shell, including devices without SFTP."""
import hashlib
from pathlib import Path
import posixpath
import shlex
import subprocess
from .launch import prepare_launch
from .remote import SFTP

LIMIT = 2 * 1024 * 1024


def quote(path):
    # Treat a relative leading dash as a filename, never as a command option.
    return shlex.quote('./' + path if path.startswith('-') else path)


class SSHFiles:
    def __init__(self, connection, cancelled=lambda: False):
        self.connection, self.cancelled = connection, cancelled

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def run(self, script, data=None, source=None, destination=None, timeout=30):
        if self.cancelled():
            raise OSError('Operation cancelled')
        argv, env = prepare_launch(self.connection.command(['sh -c ' + shlex.quote(script)]))
        result = subprocess.run(argv, env=env, input=data, stdin=source,
                                stdout=destination or subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        if result.returncode:
            raise OSError(result.stderr.decode(errors='replace').strip() or 'SSH file operation failed')
        return result.stdout

    def listdir(self, path):
        script = '''set -e
cd %s
printf 'NORDTERM_FILES\\000%%s\\000' "$PWD"
for f in ./* ./.[!.]* ./..?*; do
    [ -e "$f" ] || [ -L "$f" ] || continue
    if [ -d "$f" ]; then kind=d; else kind=f; fi
    size=$(stat -Lc '%%s' "$f" 2>/dev/null) || size=0
    printf '%%s\\000%%s\\000%%s\\000' "${f#./}" "$kind" "$size"
done
''' % quote(path or '.')
        parts = self.run(script).split(b'\0')
        if parts[0] != b'NORDTERM_FILES' or (len(parts) - 3) % 3:
            raise OSError('Server does not support the SSH file browser')
        current = parts[1].decode('utf-8', 'surrogateescape')
        rows = []
        for index in range(2, len(parts) - 1, 3):
            name, kind, size = parts[index:index + 3]
            name = name.decode('utf-8', 'surrogateescape')
            if '/' in name or name in ('.', '..'):
                continue
            rows.append((name, int(size), kind == b'd', posixpath.join(current, name)))
        return current, sorted(rows, key=lambda row: (not row[2], row[0].casefold()))

    def download(self, remote, destination):
        with open(destination, 'xb') as out:
            try:
                self.run('cat ' + quote(remote), destination=out, timeout=120)
            except Exception:
                Path(destination).unlink(missing_ok=True)
                raise

    def upload(self, source, remote):
        script = 'umask 077; set -C; cat > ' + quote(remote)
        with open(source, 'rb') as inp:
            self.run(script, source=inp, timeout=120)

    def read(self, remote):
        content = self.run('head -c ' + str(LIMIT + 1) + ' ' + quote(remote))
        if len(content) > LIMIT:
            raise ValueError('Editor limit is 2 MiB')
        if b'\0' in content:
            raise ValueError('Binary files cannot be edited')
        content.decode('utf-8')
        return content, hashlib.sha256(content).hexdigest()

    def save(self, remote, content, expected):
        if len(content) > LIMIT:
            raise ValueError('Editor limit is 2 MiB')
        # Resolve symlinks, preserve POSIX metadata and replace only after rechecking.
        # A concurrent editor is detected instead of silently overwriting its changes.
        script = '''set -e
file=$(readlink -f %s)
[ -f "$file" ] || { echo 'Not a regular file' >&2; exit 1; }
expected=%s
check() { actual=$(sha256sum < "$file"); [ "${actual%%%% *}" = "$expected" ]; }
check || { echo 'File changed on server; reopen before saving' >&2; exit 1; }
dir=${file%%/*}
tmp=$(mktemp "$dir/.nordterm-edit.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
cp -p "$file" "$tmp"
cat > "$tmp"
check || { echo 'File changed on server; reopen before saving' >&2; exit 1; }
mv -f "$tmp" "$file"
trap - EXIT HUP INT TERM
''' % (quote(remote), shlex.quote(expected))
        self.run(script, data=content)
        return hashlib.sha256(content).hexdigest()


class RemoteFiles:
    """Try SFTP once per browser; remember the working transport."""
    def __init__(self, connection):
        self.connection = connection
        self.fallback = False

    def open(self, cancelled=lambda: False):
        if not self.fallback:
            try:
                return SFTP(self.connection, cancelled)
            except OSError:
                if not self.connection.ready:
                    raise
                self.fallback = True
        return SSHFiles(self.connection, cancelled)
