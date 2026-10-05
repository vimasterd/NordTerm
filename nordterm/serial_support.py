"""Host-visible serial helper and read-only device discovery."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from .launch import prepare_launch

DEVICE_SCAN = """import glob,json,os
paths=[]
seen=set()
for pattern in ['/dev/serial/by-id/*','/dev/serial/by-path/*','/dev/ttyUSB*','/dev/ttyACM*','/dev/ttyS*','/dev/ttyAMA*','/dev/ttyTHS*','/dev/rfcomm*']:
 for path in sorted(glob.glob(pattern)):
  target=os.path.realpath(path)
  if target not in seen:
   seen.add(target);paths.append(path)
print(json.dumps(paths))
"""


def devices():
    argv, env = prepare_launch(['/usr/bin/python3', '-c', DEVICE_SCAN])
    result = subprocess.run(argv, env=env, capture_output=True, timeout=8, check=True)
    return json.loads(result.stdout)


def helper_path(module="serial_client.py"):
    source = Path(__file__).with_name(module).read_bytes()
    root = Path.home() / '.cache/nordterm/serial'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = root / ('client-' + hashlib.sha256(source).hexdigest()[:16] + '.py')
    if not destination.exists() or destination.read_bytes() != source:
        fd, temporary = tempfile.mkstemp(dir=root)
        try:
            with os.fdopen(fd, 'wb') as file:
                file.write(source)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return str(destination)
