"""Read optional local Unity Editor status. Never accept an export target implicitly."""
import json
import os
from pathlib import Path
import time

def projects():
    if not os.environ.get('LOCALAPPDATA'):
        return []
    folder = Path(os.environ['LOCALAPPDATA']) / 'AssetBridge' / 'Suite' / 'Unity'
    result = {}
    now = time.time()
    try:
        files = list(folder.glob('*.json'))
    except OSError:
        return []
    for path in files:
        try:
            stat = path.stat()
            if not 0 <= now - stat.st_mtime < 20 or stat.st_size > 65536:
                continue
            record = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(record, dict) or record.get('online') is not True:
                continue
            project = Path(record['project'])
            if not project.is_absolute() or str(project).startswith(('//', '\\\\')):
                continue
            if (project / 'Assets').is_dir() and (project / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
                result[os.path.normcase(str(project))] = str(project)
        except (ValueError, KeyError, OSError, TypeError):
            continue
    return list(result.values())

def online(project_root):
    if not project_root:
        return False
    return os.path.normcase(os.path.normpath(str(project_root))) in {os.path.normcase(p) for p in projects()}
