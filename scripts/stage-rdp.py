"""Copy the built FreeRDP and its non-glibc runtime closure into a portable prefix."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
stage, destination = map(Path, sys.argv[1:3])
binary = stage / 'usr/bin/xfreerdp'
lib = destination / 'lib/nordterm-rdp'
lib.mkdir(parents=True, exist_ok=True)
(destination / 'bin').mkdir(parents=True, exist_ok=True)
shutil.copy2(binary, destination / 'bin/xfreerdp')
env = dict(os.environ, LD_LIBRARY_PATH=str(stage / 'usr/lib'))
output = subprocess.check_output(['ldd', str(binary)], env=env, text=True)
if 'not found' in output:
    raise RuntimeError(output)
for path in re.findall(r'=> (/\S+)', output):
    source = Path(path)
    if source.name.startswith(('libc.so.', 'libm.so.', 'libpthread.so.', 'libdl.so.', 'librt.so.', 'libresolv.so.')):
        continue
    shutil.copy2(source.resolve(), lib / source.name)
license_dir = destination / 'share/licenses/nordterm-rdp'
license_dir.mkdir(parents=True, exist_ok=True)
source_root = stage.parent / 'freerdp-3.32.1'
for name in ('LICENSE', 'NOTICE'):
    if (source_root / name).exists():
        shutil.copy2(source_root / name, license_dir / name)
# Retain distro copyright notices for bundled dependency libraries.
for source in Path('/usr/share/doc').glob('*/copyright'):
    package = source.parent.name
    if package.startswith(('lib', 'krb5')):
        shutil.copy2(source, license_dir / (package + '.copyright'))
print('Staged FreeRDP with', len(list(lib.iterdir())), 'runtime libraries')
