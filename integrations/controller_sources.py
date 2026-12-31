"""An initial read establishes a baseline. Never send earlier history to a model."""
from difflib import SequenceMatcher
import hashlib
import os
from pathlib import Path
import stat

from . import files, public_web
from .session_info import SHOWN_TURN


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def changes(previous, current):
    # Trim common edges before matching, including on highly repetitive pages.
    before, after = previous.split(), current.split()
    start, end = 0, min(len(before), len(after))
    while start < end and before[start] == after[start]:
        start += 1
    tail = 0
    while tail < end - start and before[-1-tail] == after[-1-tail]:
        tail += 1
    a, b = before[start:len(before)-tail], after[start:len(after)-tail]
    parts = []
    for op, i, j, k, l in SequenceMatcher(None, a, b).get_opcodes():
        if op == 'delete':
            parts.append('- ' + ' '.join(a[i:j]))
        elif op != 'equal':
            parts.append('+ ' + ' '.join(b[k:l]))
    return '\n'.join(parts)


def file_path(w, private_roots):
    return files._resolve(Path.home(), w['source']['path'], private_roots=private_roots)[1]


def read(w, talk, store, now, private_roots=()):
    kind, source, old = w['kind'], w['source'], w.get('cursor')
    if kind == 'telegram':
        return read_group(w, store, now, old)
    if kind == 'site':
        text = public_web.page(source['url'])
        # A legacy hash cannot describe the previous text. Establish a fresh baseline.
        delta = changes(old['text'], text) if isinstance(old, dict) and old['text'] != text else ''
        return {'text': text}, delta
    if kind == 'talk':
        return read_talk(w, talk(source), old)
    return read_files(w, file_path(w, private_roots), old)


def read_group(w, store, now, old):
    stream = w['stream']
    link = store.rows('SELECT * FROM group_links WHERE stream=?',stream)
    if not link or link[0]['seen'] < now-120:
        raise OSError('Telegram')
    rows = store.rows('SELECT * FROM group_inbox WHERE stream=? AND seq>? ORDER BY seq LIMIT 9',stream,old or 0)
    w['more'] = len(rows)>8
    rows = rows[:8]
    return (rows[-1]['seq'] if rows else old or 0), '\n'.join(r['text'] for r in rows)


def read_talk(w, turns, old):
    # Earlier replies shrink to SHOWN_TURN once a newer reply arrives.
    keys = [digest(t['role']+t['text'][:SHOWN_TURN]) for t in turns]
    start = len(keys) if old is None else 0
    if old:
        for n in range(min(len(keys),len(old)),0,-1):
            if keys[:n] == old[-n:]:
                start = n
                break
        if not start and keys:
            w['lost'] = True
    return keys, '\n'.join(t['role']+' '+t['text'] for t in turns[start:])


def read_files(w, path, old):
    if w['kind'] == 'folder':
        entries = {}
        with os.scandir(path) as items:
            for i, item in enumerate(items):
                if i>=2000:
                    raise ValueError('2000')
                if item.is_file(follow_symlinks=False):
                    info = item.stat(follow_symlinks=False)
                    entries[item.name] = [info.st_mtime_ns,info.st_size]
        return entries, '\n'.join(name for name,v in entries.items() if old is not None and old.get(name)!=v)
    if not path.is_file():
        raise ValueError('log')
    fd = os.open(path,os.O_RDONLY | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_NONBLOCK',0))
    with os.fdopen(fd,'rb') as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('log')
        key = [info.st_dev,info.st_ino]
        if old is None:
            return [key,info.st_size], ''
        if old[0]==key and old[1]<=info.st_size:
            f.seek(old[1])
        else:
            w['lost'] = True
        chunk = f.read(12000)
        w['more'] = f.tell() < info.st_size
        return [key,f.tell()],chunk.decode('utf-8','replace')
